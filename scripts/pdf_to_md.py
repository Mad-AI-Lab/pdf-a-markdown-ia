#!/usr/bin/env python3
"""
pdf_to_md.py (v2) - Convierte PDFs (digitales, escaneados o mixtos) en una
estructura Markdown optimizada para cualquier IA (Claude, ChatGPT, Gemini...)
gastando el minimo de tokens. Todo local y gratuito: PyMuPDF + Pillow + Tesseract.

Salida por documento (output/<nombre-pdf>/):
    INDICE.md        Punto de entrada ligero: capitulos con su rango de paginas
    paginas.md       Mapa pagina a pagina (tokens, figuras, tablas, tema)
    pages/p001.md    Texto literal de cada pagina, con tablas y figuras en su sitio
    images/          Imagenes y dibujos vectoriales en WebP (sin perdida para
                     planos/esquemas, con perdida solo para fotos)
    tables/          Cada tabla en .md y .csv
    refs.md          Referencias cruzadas: id -> pagina, posicion, seccion, texto ancla
    avisos.md        Avisos de seguridad (recuadros de color y avisos escritos): pagina, nivel y texto
    manifest.json    Metadatos completos (bbox, etiquetas, OCR, formato, avisos)
    _validacion.md   Cobertura de palabras PDF vs salida, orden de lectura, OCR y avisos

El texto nativo del PDF nunca se modifica. Lo leido por OCR se marca siempre
como ⟨ocr⟩ con su confianza, porque es una lectura de maquina, no texto original.

Uso:
    python scripts/pdf_to_md.py input/manual.pdf
    python scripts/pdf_to_md.py input/                    (todos los PDF)
    python scripts/pdf_to_md.py input/ --idiomas spa+eng+fra --ocr todo
    python scripts/pdf_to_md.py input/ --ocr no --dpi 200 --completo
"""
from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import io
import json
import math
import os
import re
import shutil
from types import SimpleNamespace
import subprocess
import sys
import tempfile
import urllib.request
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

if sys.version_info < (3, 11):
    raise SystemExit("Hace falta Python 3.11 o superior (este es " + sys.version.split()[0] + "). "
                     "Instalalo gratis desde https://www.python.org/downloads/")

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


# ----------------------------------------------------------------- dependencias
# Versiones probadas (las mismas que requirements.txt). El script NO instala nada por su
# cuenta: si falta algo, se para y dice el comando exacto para que lo instales tu.
PAQUETES = {"pillow": "pillow==13.0.0", "pymupdf": "pymupdf==2.1"}


def _falta(pkg, label):
    raise SystemExit(f"Falta {label}. Esta skill no instala nada por su cuenta. Instalalo con:\n"
                     f"    python -m pip install \"{PAQUETES[pkg]}\"\n"
                     "o todo junto: python -m pip install -r requirements.txt")


def _load_pymupdf():
    try:
        import pymupdf  # noqa
        return pymupdf
    except ImportError:
        pass
    try:
        import fitz  # noqa  (nombre antiguo)
        return fitz
    except ImportError:
        pass
    _falta("pymupdf", "PyMuPDF (solo para --motor pymupdf; licencia AGPL)")


def _load_pillow():
    try:
        from PIL import Image, features  # noqa
    except ImportError:
        _falta("pillow", "Pillow")
    if not features.check("webp"):
        raise SystemExit("Tu Pillow no tiene soporte WebP. Instala la version probada con: "
                         f"python -m pip install \"{PAQUETES['pillow']}\"")
    return Image


def _motor_elegido():
    """--motor libre|pymupdf (o variable PDF_MD_MOTOR). Se lee antes de argparse porque
    el motor se carga al importar."""
    m = os.environ.get("PDF_MD_MOTOR", "libre")
    for i, a in enumerate(sys.argv):
        if a == "--motor" and i + 1 < len(sys.argv):
            m = sys.argv[i + 1]
        elif a.startswith("--motor="):
            m = a.split("=", 1)[1]
    return m


MOTOR = _motor_elegido()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from revisor import revisar_pagina  # noqa: E402  segunda pasada sobre cada pagina
if MOTOR == "libre":
    # pdfplumber (MIT) + pypdfium2 (Apache/BSD): sin AGPL, apto para uso comercial
    import motor_libre as pymupdf  # noqa: E402
else:
    pymupdf = _load_pymupdf()
    # PyMuPDF conserva las ligaduras (ﬁ, ﬂ…): se pasan a letras normales para que grep las encuentre
    _LIG = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi",
                          "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"})
    _get_text_orig = pymupdf.Page.get_text

    def _get_text_sin_ligaduras(self, option="text", *a, **kw):
        r = _get_text_orig(self, option, *a, **kw)
        if option == "dict":
            for b in r.get("blocks", []):
                for ln in b.get("lines", []):
                    for sp in ln.get("spans", []):
                        sp["text"] = sp["text"].translate(_LIG)
        elif option == "words":
            r = [(*w[:4], w[4].translate(_LIG), *w[5:]) for w in r]
        elif isinstance(r, str):
            r = r.translate(_LIG)
        return r

    pymupdf.Page.get_text = _get_text_sin_ligaduras
Image = _load_pillow()
Image.MAX_IMAGE_PIXELS = None   # planos muy grandes son legitimos

# ----------------------------------------------------------------- parametros
MARGIN_RATIO = 0.07          # franja sup/inf donde buscar cabeceras y pies
FURNITURE_MIN_SHARE = 0.5    # % de paginas en que debe repetirse
FURNITURE_CONSTANT_SHARE = 0.8   # identica en >= 80 % de paginas: se omite (va una vez al INDICE)
SYMBOL_TOKEN = re.compile(r"[A-Za-z]{1,2}")   # lo unico que escribe una fuente de pictogramas
SYM_L, SYM_R = "⟦", "⟧"      # marca de glifo de fuente de simbolos: ⟦p⟧ no es la letra p
MIN_FIG_SIDE = 16            # pt: ignora iconos/puntos mas pequenos
MIN_VECTOR_SIDE = 30         # pt: lado largo minimo de un dibujo vectorial
SMALL_MARK_MAX = 40           # pt: tamano maximo de una marca ("12x", codigo) a unir a su figura
COL_GAP = 6                  # pt: hueco minimo entre columnas de texto
COL_MIN_CHARS = 150          # caracteres minimos para considerar columna de texto
MIN_VECTOR_THIN = 6          # pt: lado corto minimo (tornillos y muelles finos si cuentan)
BACKGROUND_RATIO = 0.85      # figura que cubre >85 % de la pagina = fondo
TEXT_HEAVY_CHARS = 250       # un "dibujo" con tanto texto es un recuadro, no figura...
MIN_DRAWING_ITEMS = 50       # ...salvo que tenga al menos tantos trazos: plano o paso con texto
NOTICE_BOX_RATIO = 0.5       # con titulo de aviso escrito basta la mitad de texto: es un recuadro de
                             # aviso y su texto sigue siendo texto y aviso, nunca solo etiquetas
NOTICE_BOX_FILL = 0.4        # ...o, con menos texto, si sus lineas ocupan al menos esta parte del
                             # recuadro: no hay sitio para un dibujo al lado, es solo el aviso
VECTOR_TEXT_ITEMS = 400      # trazos dentro de una tabla a partir de los cuales hay texto dibujado
REPEAT_MIN_PAGES = 4        # imagen identica en >= N paginas, en la mitad o mas y siempre en el mismo
REPEAT_SAME_SPOT = 12.0     # sitio (+- puntos) = decorativa (logo, banda). Un dibujo de paso repetido en
                            # cada idioma de un manual no lo es: se queda en sus paginas
REPEAT_MARGIN = 0.12        # franja de cabecera/pie: repetida ahi en >= REPEAT_MIN_PAGES = decorativa
TOC_MAX_REPEAT = 3           # titulos que se repiten mas (DANGER, NOTE...) no van al indice
LABEL_GAP = 24             # pt alrededor de una figura donde buscar llamadas
LABEL_MAX_CHARS = 15         # longitud maxima de una llamada/cota
INLINE_GAP = 8               # pt: una marca a menos de esto de una palabra de su linea es una vineta
HIDDEN_GAP = 12              # pt: trozo sin marco tan cerca de un dibujo con marco = parte escondida
PROSE_WORDS = 3              # palabras de una linea de texto corrido (no una llamada de dibujo)
SENTENCE_WORDS = 5           # desde aqui, una linea que sobresale de un dibujo es una frase y no su rotulo
INLINE_TABLE_MAX_ROWS = 40  # tablas mayores solo se referencian en la pagina
INDEX_INLINE_PAGES = 40      # hasta N paginas el mapa de paginas va tambien dentro del INDICE
VECTOR_RENDER_DPI = 200      # planos/esquemas vectoriales: nitidez para cotas y bornes
PHOTO_MAX_PX = 2000          # fotos: lado maximo (las IAs reducen a ~1500-2000 px igualmente)
LINEART_MAX_PX = 3200        # planos: lado maximo (no se reduce por debajo para no perder cotas)
WEBP_PHOTO_QUALITY = 80      # calidad WebP solo para fotos
OCR_DPI = 300                # resolucion para OCR de paginas escaneadas y celdas
OCR_MIN_CONF = 50            # palabras OCR por debajo se descartan como ruido
OCR_GIRO_CONF = 80           # pagina escaneada leida por debajo: se prueba girada (escaneos del reves)
OCR_GIRO_MEJORA = 1.2        # un giro se acepta si lee al menos un 20 % mas (suma de confianzas)
OCR_DOUBT_CONF = 75          # por debajo se listan como "dudosas"
OCR_FIG_MIN_MEAN = 70        # figura cuyo OCR tiene media inferior = foto/textura sin texto real
OCR_FIG_MIN_PX = 120        # no se hace OCR de imagenes mas pequenas
CALLOUT_BAR_MAX = 40         # pt: alto maximo de una barra de titulo de aviso
COLUMN_GAP_MAX = 40          # pt: hueco maximo entre dos columnas de texto
CALLOUT_MIN_W = 80           # pt: recuadro de aviso minimo (ancho)
CALLOUT_MIN_H = 14           # pt: ... y alto
CALLOUT_ICON_ZONE = 120      # pt: franja izquierda del recuadro donde va el icono (o 30 % del ancho)
CALLOUT_MIN_COLOR_PX = 25    # pixeles de color (a 96 ppp) para decir que el icono tiene color
CALLOUT_DPI = 96
# tono (0-255, como el canal H de Pillow) -> nombre del color
CALLOUT_HUES = (("rojo", 0, 11), ("naranja", 11, 28), ("amarillo", 28, 47), ("verde", 47, 120),
                ("azul", 120, 185), ("morado", 185, 244), ("rojo", 244, 256))
CALLOUT_SAFETY = ("rojo", "naranja", "amarillo")
# convencion habitual (ANSI Z535 / ISO 3864): solo orientativa, la manda la leyenda del PDF
CALLOUT_CONVENTION = {"rojo": "peligro (DANGER)", "naranja": "advertencia (WARNING)",
                      "amarillo": "precaución (CAUTION)", "azul": "aviso u obligación (NOTICE)",
                      "verde": "instrucciones de seguridad o primeros auxilios"}
# palabra con la que empieza un recuadro de la leyenda de avisos ("Danger: indica...")
LEVEL_WORDS = {
    "danger", "warning", "caution", "notice", "peligro", "advertencia", "precaución", "precaucion",
    "atención", "atencion", "aviso", "gefahr", "warnung", "vorsicht", "achtung", "avertissement",
    "attention", "pericolo", "avvertenza", "attenzione", "perigo", "cuidado", "gevaar",
    "waarschuwing", "voorzichtig", "perill", "advertència", "atenció", "precaució",
}
# palabra con la que empieza un aviso escrito en un parrafo normal ("WARNING: ...", "IMPORTANTE")
NOTICE_WORDS = LEVEL_WORDS | {
    "importante", "important", "wichtig", "belangrijk", "advertencias", "advertències", "warnings",
    "avisos", "avvertenze", "avertissements", "advertências", "precauciones",
    "hinweis", "advertência", "atenção", "avviso", "avís", "opgelet",                 # de, pt, it, ca, nl
    "ostrzeżenie", "uwaga", "niebezpieczeństwo", "ważne",                             # pl
    "upozornění", "varování", "nebezpečí", "pozor", "důležité",                       # cs
    "upozornenie", "varovanie", "nebezpečenstvo", "dôležité",                         # sk
    "varning", "viktigt", "fara", "försiktighet", "advarsel", "vigtigt", "viktig",    # sv, da, no
    "varoitus", "vaara", "huomio", "tärkeää", "figyelem", "figyelmeztetés", "veszély",  # fi, hu
    "atenție", "avertisment", "pericol", "dikkat", "uyarı", "tehlike", "önemli",      # ro, tr
    "внимание", "осторожно", "предупреждение", "опасность", "важно",                  # ru, bg
}
TESSDATA_COMMIT = "87416418657359cb625c412a48b6e1d6d41c29bd"   # tessdata_fast oficial, version fija (2024-08-01)
TESSDATA_URL = "https://github.com/tesseract-ocr/tessdata_fast/raw/" + TESSDATA_COMMIT + "/{}.traineddata"
TESSDATA_TIMEOUT = 60                    # segundos sin respuesta antes de rendirse
TESSDATA_MAX_BYTES = 100 * 1024 * 1024   # ningun idioma de tessdata_fast llega a esto
# Huella SHA-256 de cada idioma en esa version. Un idioma que no este aqui no se descarga solo.
TESSDATA_SHA256 = {
    "bul": "aebc9b0fcc8cfaf8a9f38a02bb7b85052bd850744696a2c11cf0081820e5b21e",
    "cat": "250db73cd5b380d2798581295dc12f20d0828cdb335a65d833d12dfdbf57117d",
    "ces": "934bcaf97ef3348413263331131c9fa7f55f30db333c711929c124fb635f7e1b",
    "dan": "acb1fd074487a31d1294fcdfd7d7c673467ffd8aeacb2ccd61ebcbf04eb4e2fa",
    "deu": "19d219bbb6672c869d20a9636c6816a81eb9a71796cb93ebe0cb1530e2cdb22d",
    "ell": "4fba8a0b461038d51f1c20d043d4f2ac38c4e778f1b90830847f7bd8fa3ba726",
    "eng": "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
    "eus": "40e7418296c355d9fd9ca843d115c51e740089e576e887443e61704823cd6624",
    "fin": "61a04cd62b507c3d9ae0e1cda399e6715ebf49dea9df47897c8acdcd3bd3e13c",
    "fra": "ced037562e8c80c13122dece28dd477d399af80911a28791a66a63ac1e3445ca",
    "glg": "7947619c5544d86849f563bd737ad90dbea9f5319fbd838c4747a7a1cd40b260",
    "hun": "35067e7cfe102dcdc953f9a758fdfaa6296b17a1ee6d874ee780fa306430b9fb",
    "ita": "b8f89e1e785118dac4d51ae042c029a64edb5c3ee42ef73027a6d412748d8827",
    "nld": "ced0e5e046a84c908a6aa7accbef9a232c4a5d9a8276691b81c6ee64d02963f6",
    "nor": "0451eb4f8049ae78196806bf878a389a2f40f1386fe038568cf4441226ba6ef2",
    "pol": "c4476cdbc0e33d898d32345122b7be1cbf85ace15f920f06c7714756e1ef79b2",
    "por": "c4932b937207a9514b7514d518b931a99938c02a28a5a5a553f8599ed58b7deb",
    "ron": "9adfde6b51ba4b97efd10ea37c3070fd3fc2bad7815e81f5c3c198cd96216cc9",
    "rus": "e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225",
    "slk": "fbcc400a9c74c6a13d922fcb1211b655d1b165387b675ed75cd2dbd756b974a5",
    "spa": "6f2e04d02774a18f01bed44b1111f2cd7f3ba7ac9dc4373cd3f898a40ea6b464",
    "swe": "f7304988d41f833efebcc2d529df54b1903ecebbc3da1faabd19a0fddd4fe586",
    "tur": "7393381111e1152420fc4092cb44eef4237580d21b92bf30d7d221aad192c6b7",
}
KIT_DIR = Path(__file__).resolve().parent.parent
WORKERS = max(1, min(8, os.cpu_count() or 1))   # hilos en paralelo para WebP y OCR de figuras
BULLETS = "•●▪■◦‣∙·"
ITEM_NUMBER = re.compile(r"^(\d{1,3})[.)]$")   # "3." o "3)": numero de un elemento de lista
POS_V = ("sup", "centro", "inf")
POS_H = ("izq", "centro", "dcha")


# ----------------------------------------------------------------- utilidades
def rect_tuple(r):
    return [round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)]


def position_label(r, page_rect):
    cx = (r.x0 + r.x1) / 2 / page_rect.width
    cy = (r.y0 + r.y1) / 2 / page_rect.height
    v = POS_V[min(2, int(cy * 3))]
    h = POS_H[min(2, int(cx * 3))]
    if v == "centro" and h == "centro":
        return "centro"
    return f"{v}-{h}" if h != "centro" else v


def overlap_ratio(inner, outer):
    """Fraccion del area de `inner` que cae dentro de `outer`."""
    inter = pymupdf.Rect(inner) & outer
    if inter.is_empty or inner.is_empty:
        return 0.0
    return inter.get_area() / max(inner.get_area(), 1e-6)


def center_in(r, outer):
    return outer.contains(pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2))


def drawing_items_in(drawings, rect):
    """Trazos con el centro dentro de `rect`. Cuenta tambien las lineas horizontales y
    verticales, cuyo rectangulo no tiene area (overlap_ratio las da como 0)."""
    return sum(len(d["items"]) for d in drawings if center_in(pymupdf.Rect(d["rect"]), rect))


def norm_furniture(s):
    return re.sub(r"\d+", "#", s.strip().lower())


VINETAS = "•·▪‣◦●○■□►▶–"   # vinetas que el PDF pega a la palabra y el .md escribe como "- "


def words_of(text):
    """Tokens comparables para la validacion (ignora signos sueltos, vinetas pegadas al
    principio y los escapes del Markdown, como "palabra\\." o "\\#3")."""
    text = text.replace("\xad", "")   # guion blando invisible: el .md lo quita al escribir
    text = text.replace(SYM_L, "").replace(SYM_R, "")   # "⟦?⟧" del motor: md_plain tambien las quita
    out = []
    for w in re.split(r"\s+", text):
        w = re.sub(r"\\(?=[^\w\s])", "", w).lstrip(VINETAS)
        if w and re.search(r"\w", w):
            out.append(w)
    return out


GUION_FIN = re.compile(r"[^\W\d_]-$")      # "in-" al final de una linea
# "pre- y postventa", "pre- and post-sale", "Ein- und Ausgang": prefijo suelto, no corte de linea
CONJUNCION = {"y", "o", "e", "u", "ni", "i", "and", "or", "und", "oder", "bis", "et", "ou", "en", "of"}
GUION_CELDA = re.compile(r"(\S*[^\W\d_])-\s+(\S+)")


def es_corte(siguiente):
    """Tras "pala-", la palabra que sigue completa el corte si va en minuscula y no es una conjuncion."""
    return siguiente[:1].islower() and siguiente not in CONJUNCION


def unir_guiones_celda(texto, unidas):
    """En una celda las lineas ya van unidas con espacio: "pul- sando" -> "pulsando"."""
    def junta(m):
        if not es_corte(m.group(2)):
            return m.group(0)
        wa, wc, wj = words_of(m.group(1) + "-"), words_of(m.group(2)), words_of(m.group(1) + m.group(2))
        if wa and wc and wj:
            unidas.append((wa[-1], wc[0], wj[0]))
        return m.group(1) + m.group(2)
    return GUION_CELDA.sub(junta, texto)


def unir_guiones(md, raw, rects):
    """Guionado: palabra cortada al final de una linea ("in-") que sigue en minuscula al principio
    de la siguiente ("tervenciones en...") -> "intervenciones" en la primera linea. Cambia `md` y
    `raw` (mismas lineas, en Markdown y en texto) y quita las lineas que se quedan vacias.
    Devuelve [(trozo 1, trozo 2, palabra unida)] para la validacion."""
    unidas = []
    for i in range(len(raw) - 1):
        a, c = raw[i].rstrip(), raw[i + 1].lstrip()
        ma, mc = md[i].rstrip(), md[i + 1].lstrip()
        cola = "**" if ma.endswith("**") else ""
        cabeza = "**" if mc.startswith("**") else ""
        ma2, mc2 = ma[:len(ma) - len(cola)], mc[len(cabeza):]
        primera, _, resto = c.partition(" ")
        if GUION_FIN.search(a) and es_corte(primera) and ma2.endswith("-") and mc2[:1].islower():
            mprimera, _, mresto = mc2.partition(" ")
            wa, wc = words_of(a), words_of(primera)
            if wa and wc:
                unidas.append((wa[-1], wc[0], wa[-1][:-1] + wc[0]))
            if mprimera.endswith("**"):          # la palabra era la ultima en negrita de su linea
                mprimera, cola = mprimera[:-2], "**"
            raw[i], raw[i + 1] = a[:-1] + primera, resto
            md[i] = ma2[:-1] + mprimera + cola
            md[i + 1] = (cabeza + mresto) if mresto.strip("* ") else ""
    keep = [k for k in range(len(raw)) if raw[k].strip()]
    md[:], raw[:], rects[:] = [md[k] for k in keep], [raw[k] for k in keep], [rects[k] for k in keep]
    return unidas


def md_escape_text(s):
    """Asteriscos literales del PDF (notas al pie "English*", "*Factory default"):
    sin escapar, el Markdown los toma por cursiva y desaparecen al visualizarlo."""
    return s.replace("*", "\\*")


def md_escape_line(s):
    s = s.replace("\u00ad", "")  # guion blando invisible
    if re.match(r"^\d+\.\s", s):
        s = re.sub(r"^(\d+)\.", r"\1\\.", s)       # "2. Paso" -> "2\. Paso" (no lista renumerada)
    elif re.match(r"^(#|>|\+\s|=+$|-{3,}$)", s):
        s = "\\" + s
    return s


def strip_ocr(text):
    """Quita de un .md generado todo lo leido por OCR (bloques, colas de etiquetas, celdas)."""
    out = []
    for l in text.split("\n"):
        if l.startswith(">") or l.startswith("*Lecturas dudosas"):
            continue
        l = re.sub(r" · ⟨ocr[^⟩]*⟩:.*$", "", l)        # cola OCR de la linea de una figura
        l = re.sub(r"⟨ocr[^⟩]*⟩[^|]*", "", l)          # celda de tabla completada por OCR
        out.append(l)
    return "\n".join(out)


SCAFFOLD = re.compile(r"^(# Página \d+|<!--.*-->|> \*\*Tabla .*|!\[.*\]\(.*\))$")


def strip_scaffold(text):
    """Quita las lineas que añade el conversor (titulo de pagina, ids de figura, enlaces):
    no son texto del PDF y en la validacion taparian palabras que faltan ("37" de "Página 37")."""
    out = []
    for l in text.split("\n"):
        s = l.strip()
        if SCAFFOLD.match(s):
            continue
        m_fig = re.match(r"^\*p\d+-[ft]\d+ · [^·*]*(.*)$", s)
        if m_fig:                                   # linea de figura: solo cuentan sus etiquetas
            rest = m_fig.group(1)
            l = rest.split("etiquetas:", 1)[1] if "etiquetas:" in rest else ""
        elif s.startswith("*Cabecera/pie:"):
            l = s[len("*Cabecera/pie:"):]
        elif s.startswith("*⚠ "):
            continue
        out.append(l)
    return "\n".join(out)


def md_plain(s):
    """Texto de un .md generado, sin marcas de formato, para validarlo contra el PDF."""
    s = re.sub(r"<!--.*?-->", " ", s)
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", s)                 # enlaces a imagenes
    s = s.replace(SYM_L, "").replace(SYM_R, "")
    s = s.replace("\\*", "\x00").replace("**", "").replace("*", " ").replace("\x00", "*")
    return re.sub(r"\\([\\|#>.+=\-])", r"\1", s)


def short(s, n=90):
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def est_tokens(text):
    return max(1, round(len(text) / 3.6))  # castellano ~3.6 caracteres/token


def merge_rects(rects, tol=4):
    rects = [pymupdf.Rect(r) for r in rects]
    changed = True
    while changed:
        changed = False
        out = []
        while rects:
            r = rects.pop()
            grown = pymupdf.Rect(r.x0 - tol, r.y0 - tol, r.x1 + tol, r.y1 + tol)
            i = 0
            while i < len(rects):
                if grown.intersects(rects[i]):
                    r |= rects.pop(i)
                    grown = pymupdf.Rect(r.x0 - tol, r.y0 - tol, r.x1 + tol, r.y1 + tol)
                    changed = True
                else:
                    i += 1
            out.append(r)
        rects = out
    return rects


# ----------------------------------------------------------------- texto
def mark_symbol(t):
    """'p' de una fuente de pictogramas -> '⟦p⟧' (conserva los espacios de alrededor)."""
    return re.sub(r"\S+", lambda m: SYM_L + m.group() + SYM_R, t)


def line_text(line, bold_md=True, symbol_fonts=frozenset()):
    parts, raw = [], []
    for sp in line["spans"]:
        t = sp["text"]
        if sp["font"] in symbol_fonts:
            t = mark_symbol(t)
        raw.append(t)
        t = md_escape_text(t)
        is_bold = bool(sp["flags"] & 16) or "bold" in sp["font"].lower()
        parts.append((t, is_bold and t.strip() != ""))
    # fusiona tramos en negrita consecutivos
    md, buf, cur_bold = [], "", None
    for t, b in parts:
        if cur_bold is None or b == cur_bold or not t.strip():
            buf += t
            cur_bold = b if t.strip() else cur_bold
        else:
            md.append((buf, cur_bold))
            buf, cur_bold = t, b
    if buf:
        md.append((buf, cur_bold))
    out = ""
    for t, b in md:
        if b and bold_md and t.strip():
            lead = t[: len(t) - len(t.lstrip())]
            trail = t[len(t.rstrip()):]
            out += f"{lead}**{t.strip()}**{trail}"
        else:
            out += t
    return out.rstrip(), "".join(raw).strip()


def join_lines(lines_md):
    """Conserva cada linea tal cual (en Markdown un salto simple no cuesta
    mas que un espacio y asi nunca se fusionan pasos ni items de lista)."""
    out = []
    bullet_pending = False
    for ln in lines_md:
        s = re.sub(r"[ \t\u2000-\u200b]+", " ", ln).strip()
        if not s or s.replace("*", "").strip() == "":
            continue
        if s.replace("*", "").strip() in BULLETS + "-–":   # viñeta sola en su linea
            bullet_pending = True
            continue
        if s[0] in BULLETS:
            s = "- " + s[1:].lstrip()
        elif s.startswith("**") and s[2:3] and s[2:3] in BULLETS:   # "**• Texto en negrita**"
            s = "- **" + s[3:].lstrip()
        elif bullet_pending:
            s = "- " + s
        bullet_pending = False
        out.append(md_escape_line(s))
    # negrita partida entre lineas: "**a**\n**b**" se deja; "** **" dentro de linea se limpia
    return "\n".join(re.sub(r"\*\*\s+\*\*", " ", x) for x in out)


# ----------------------------------------------------------------- analisis global
def analyze_document(doc):
    """Tamano de letra del cuerpo y cabeceras/pies repetidos."""
    sizes = Counter()
    margin_lines = Counter()
    margin_raw = {}          # clave normalizada -> textos reales distintos
    font_spans = Counter()   # fuente -> tramos con texto
    font_texty = set()       # fuentes que escriben palabras de verdad
    n = len(doc)
    for page in doc:
        h = page.rect.height
        seen = set()
        for b in page.get_text("dict")["blocks"]:
            if b["type"] != 0:
                continue
            for ln in b["lines"]:
                txt = "".join(s["text"] for s in ln["spans"]).strip()
                for s in ln["spans"]:
                    sizes[round(s["size"], 1)] += len(s["text"].strip())
                    toks = s["text"].split()
                    if toks:
                        font_spans[s["font"]] += 1
                        if not all(SYMBOL_TOKEN.fullmatch(t) for t in toks):
                            font_texty.add(s["font"])
                y0, y1 = ln["bbox"][1], ln["bbox"][3]
                if txt and (y1 < h * MARGIN_RATIO or y0 > h * (1 - MARGIN_RATIO)):
                    key = norm_furniture(txt)
                    margin_raw.setdefault(key, set()).add(txt)
                    if key not in seen:
                        seen.add(key)
                        margin_lines[key] += 1
    body = sizes.most_common(1)[0][0] if sizes else 10.0
    furniture, constant = set(), set()
    if n >= 3:
        furniture = {k for k, c in margin_lines.items() if c / n >= FURNITURE_MIN_SHARE}
        # solo se omite la cabecera/pie IDENTICA en casi todo el documento (titulo, version).
        # Las que cambian (numero de prompt o capitulo, nombre de seccion) dicen a que parte
        # pertenece la pagina: se conservan en cada pagina.
        constant = {k for k in furniture
                    if len(margin_raw[k]) == 1 and margin_lines[k] / n >= FURNITURE_CONSTANT_SHARE}
    # fuente de simbolos/pictogramas (p. ej. "GraphSch", Wingdings): en todo el documento solo
    # escribe letras sueltas. Su "p" es un dibujo (punto, flecha, >=), no la letra p.
    symbol_fonts = {f for f in font_spans if f not in font_texty}
    return body, furniture, constant, symbol_fonts


def is_page_number(txt):
    return re.fullmatch(r"(p[aá]g(ina)?\.?\s*)?\d{1,4}(\s*(/|de|of)\s*\d{1,4})?", txt.strip().lower()) is not None


# ----------------------------------------------------------------- avisos de seguridad
def find_callouts(page, drawings, words, tables_rects):
    """Recuadros de aviso: fondo claro relleno (no blanco) con texto dentro. Las piezas pegadas
    del mismo color (celda del icono + celdas del texto) forman un solo recuadro. El color del
    icono se decide aparte (callout_color)."""
    pr = page.rect
    by_fill = {}
    for d in drawings:
        f = d.get("fill")
        items = d.get("items") or []
        if not f or len(f) != 3 or not items or any(it[0] not in ("re", "qu") for it in items):
            continue
        if min(f) < 0.75 or min(f) > 0.985:        # claro, pero no blanco
            continue
        r = pymupdf.Rect(d["rect"]) & pr
        if r.is_empty or r.width < 4 or r.height < 4:
            continue
        by_fill.setdefault(tuple(round(v, 2) for v in f), []).append(r)
    out = []
    for f, rs in by_fill.items():
        for box in merge_rects(rs, tol=1.5):
            if box.width < CALLOUT_MIN_W or box.height < CALLOUT_MIN_H or box.get_area() > pr.get_area() * 0.6:
                continue
            if any(overlap_ratio(box, t) > 0.3 or overlap_ratio(t, box) > 0.3 for t in tables_rects):
                continue
            if sum(1 for w in words if center_in(pymupdf.Rect(w[:4]), box)) < 3:
                continue
            zone = pymupdf.Rect(box.x0, box.y0, box.x0 + min(CALLOUT_ICON_ZONE, box.width * 0.3), box.y1)
            out.append({"rect": box, "fill": f, "zone": zone})
    out.sort(key=lambda c: (round(c["rect"].y0), c["rect"].x0))
    return out


def callout_color(page, c, image_rects, drawings=()):
    """Color dominante del icono (franja izquierda del recuadro). Solo cuenta lo que cabe ENTERO en
    la franja: una etiqueta amarilla que empieza ahi y sigue a la derecha no es el icono. Si en la
    franja no hay color, se mira el recuadro entero sin sus imagenes (franja de titulo o texto en
    color), pero solo cuentan los colores de seguridad: un enlace azul no convierte una nota en aviso."""
    from PIL import ImageChops, ImageDraw

    def dominant(rect, blank):
        pix = page.get_pixmap(clip=rect, dpi=CALLOUT_DPI, alpha=False)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        k = CALLOUT_DPI / 72
        if blank:
            dr = ImageDraw.Draw(img)
            for b in blank:
                dr.rectangle([(b.x0 - rect.x0) * k, (b.y0 - rect.y0) * k,
                              (b.x1 - rect.x0) * k, (b.y1 - rect.y0) * k], fill=(255, 255, 255))
        h, s, v = img.convert("HSV").split()
        mask = ImageChops.multiply(s.point(lambda x: 255 if x >= 115 else 0),
                                   v.point(lambda x: 255 if x >= 115 else 0))
        hist = h.histogram(mask=mask)
        counts = Counter()
        for name, lo, hi in CALLOUT_HUES:
            counts[name] += sum(hist[lo:hi])
        return counts.most_common(1)[0] if counts else (None, 0)

    box, zone = c["rect"], c["zone"]
    inside = [r for r in image_rects if center_in(r, box)]

    def contained(r):
        return r.x0 >= zone.x0 - 1 and r.y0 >= zone.y0 - 1 and r.x1 <= zone.x1 + 1 and r.y1 <= zone.y1 + 1

    # objetos que entran en la franja pero no caben en ella (sin contar el fondo del recuadro)
    spill = [r for r in inside if r.intersects(zone) and not contained(r)]
    for d in drawings:
        r = pymupdf.Rect(d["rect"])
        if r.intersects(zone) and not contained(r) and not is_callout_part(d, c):
            spill.append(r)
    name, n = dominant(zone, spill)
    if name and n >= CALLOUT_MIN_COLOR_PX:
        return name
    name, n = dominant(box, [r for r in inside if not center_in(r, zone)])
    if name in CALLOUT_SAFETY and n >= max(CALLOUT_MIN_COLOR_PX, box.get_area() * (CALLOUT_DPI / 72) ** 2 * 0.002):
        return name
    return None


def is_callout_part(d, c):
    """Dibujo que forma parte del recuadro de aviso (fondo, marco o icono): no es una figura."""
    r, box = pymupdf.Rect(d["rect"]), c["rect"]
    if not (r.x0 >= box.x0 - 1.5 and r.y0 >= box.y0 - 1.5 and r.x1 <= box.x1 + 1.5 and r.y1 <= box.y1 + 1.5):
        return False
    if center_in(r, c["zone"]) and max(r.width, r.height) <= CALLOUT_ICON_ZONE:
        return True                                  # icono vectorial
    if overlap_ratio(box, r) > 0.9:
        return True                                  # marco del recuadro
    f = d.get("fill")
    return bool(f) and len(f) == 3 and min(f) >= 0.75 and all(it[0] in ("re", "qu") for it in d.get("items") or [])


WORD_RE = re.compile(r"[^\W\d_]+")                         # palabra (solo letras)
FIRST_WORD_RE = re.compile(r"[^\w]*([^\W\d_]+)\s*(\S?)")   # primera palabra y el signo que la sigue
BANGS = ("!", "！")
COLON_BANG = (":", "!", "：")


def n_words(raw):
    return len(WORD_RE.findall(raw))


def ends_bang(raw):
    return raw.rstrip().endswith(BANGS)


# titulo de aviso de varias palabras: "Tenga cuidado" (solo) o "¡Riesgo de incendio!" (con "!")
NOTICE_PHRASE = re.compile(r"[^\w]*(tenga cuidado|tingui cura|take care|be careful)[^\w]*$", re.I)
RISK_PHRASE = re.compile(r"[^\w]*((?:riesgo|peligro|risc|perill|risk|danger|risque|rischio|pericolo|risco|perigo)"
                         r"\s+(?:of|de|di|d['’])\s*[^\W\d_]+)", re.I)


def notice_phrase(raw):
    """Titulo de aviso de varias palabras, tal como lo escribe el PDF, o None."""
    if m := NOTICE_PHRASE.match(raw):
        return m.group(1)
    m = RISK_PHRASE.match(raw)
    return m.group(1) if m and short_alarm(raw) else None


def lone_notice(raw):
    """El titulo es solo la palabra de aviso ("Atención", "ADVERTENCIA!", "Tenga cuidado")."""
    if NOTICE_PHRASE.match(raw):
        return True
    m = FIRST_WORD_RE.match(raw)
    return bool(m) and n_words(raw) == 1 and m.group(1).lower() in NOTICE_WORDS


def notice_word(raw):
    """Palabra de aviso con la que empieza un parrafo ("WARNING:", "PELIGRO", "Caution!"), tal
    como la escribe el PDF, o None. Tiene que ir en mayusculas o seguida de ":" o "!": "Warning
    lights blink" o "Important to know" son frases normales."""
    m = FIRST_WORD_RE.match(raw)
    if not m or m.group(1).lower() not in NOTICE_WORDS:
        return None
    w = m.group(1)
    return w if (w.isupper() and len(w) > 1) or m.group(2) in COLON_BANG else None


NOTICE_ITEM = re.compile(r"\s*(\d+(\.\d+)*[.)]?\s|[" + BULLETS + r"\-–]\s)")   # "2.1 ", "3) ", "• "


def notice_start(raw, head):
    """Palabra de aviso si `raw` empieza un aviso. Un titulo solo cuenta si es la palabra sola o
    va seguida de ":" o "!" ("ADVERTENCIA: Nunca..."): "ADVERTENCIAS DE SEGURIDAD" es una seccion."""
    w = notice_word(raw)
    if not head:
        return w
    if not w:
        # un titulo con solo la palabra ("Atención", o en versalitas) avisa aunque no vaya en
        # mayusculas; "Importante" o "Avisos" solos pueden ser una seccion
        m = FIRST_WORD_RE.match(raw)
        if lone_notice(raw) and m.group(1).lower() in LEVEL_WORDS and m.group(1)[0].isupper():
            return m.group(1)
        return notice_phrase(raw)
    nxt = FIRST_WORD_RE.match(raw).group(2)
    dash = nxt in DASHES and w.lower() in LEVEL_WORDS      # "WARNINGS – Safety…" es una seccion
    return w if n_words(raw) == 1 or nxt in COLON_BANG or dash or short_alarm(raw) else None


def short_alarm(raw):
    """"PELIGRO ¡Superficie caliente!": palabra de aviso + nombre del riesgo, corto y con "!"."""
    return n_words(raw) <= 6 and ends_bang(raw)


DASHES = "-‐‒–—―"
# nota o consejo que va despues de un aviso: ya no es parte del aviso
NOTE_START = re.compile(r"[^\w]*(nota|notas|consejo|note|notes|tip|hinweis|tipp|remarque|conseil|"
                        r"suggerimento|dica|opmerking)\s*([:：]|$)", re.I)
SECTION_HEAD = re.compile(r"^\s*\d+(\.\d+)*\.?\s+[^\W\d_]"         # "1.6 Uso seguro"
                          r"|(?<=[^\W\d_])\d+(\.\d+)*\s+[^\W\d_a-zß-ÿ]")  # "…xyz3 Montaje" (marca oculta pegada)


def notice_title(b):
    """Titulo de aviso con guion o que acaba en "!" ("PELIGRO ‒ ¡Superficie
    caliente!", "PELIGRO ¡Superficie caliente!"): el aviso es lo que va debajo, a veces con
    subtitulos, hasta el siguiente aviso o apartado numerado."""
    m = FIRST_WORD_RE.match(b["raw"])
    if not m or m.group(2) == ":":
        return False
    if m.group(2) in DASHES and m.group(1).lower() in LEVEL_WORDS and (b["kind"] == "head" or ends_bang(b["raw"])):
        return True
    return n_words(b["raw"]) > 1 and short_alarm(b["raw"])


def notice_spans(b):
    """Trozos del bloque (desde, hasta, palabra o None) por lineas. Un aviso empieza en una linea
    que empieza por su palabra (tras un final de frase) y acaba al final del parrafo: una linea
    corta que acaba en punto, un elemento numerado o con vineta, otro aviso o el final del bloque."""
    raws, rects = b.get("raws") or [], b.get("rects") or []
    n = len(raws)
    if b["kind"] == "head" or n <= 1:
        return [(0, len(b["md"]), notice_start(b["raw"], b["kind"] == "head"))]
    widest = max(r.width for r in rects) or 1.0

    def para_end(j):
        """La linea j cierra su parrafo: acaba en punto y la primera palabra de la siguiente
        habria cabido en ella (el salto de linea lo puso el autor, no el ajuste de linea)."""
        if not raws[j].rstrip().endswith((".", "!", "?")):
            return False
        nxt = raws[j + 1].split() if j + 1 < n else []
        if not nxt:
            return True
        char_w = rects[j].width / max(len(raws[j]), 1)
        return rects[j].width + (len(nxt[0]) + 1) * char_w < widest * 0.98

    starts = [j for j in range(n) if notice_start(raws[j], False)
              and (j == 0 or raws[j - 1].rstrip().endswith((".", "!", "?", ":", ")")) or para_end(j - 1))]
    if not starts:
        return [(0, n, None)]
    spans, pos = [], 0
    for s in starts:
        if s < pos:
            continue
        if s > pos:
            spans.append((pos, s, None))
        e = s + 1
        while e < n and e not in starts and not NOTICE_ITEM.match(raws[e]) and not para_end(e - 1):
            e += 1
        spans.append((s, e, notice_start(raws[s], False)))
        pos = e
    if pos < n:
        spans.append((pos, n, None))
    return spans


CONTINUES = re.compile(r"\s*\((?:contin|cont\.|suite|segue|fortsetzung)", re.I)     # "(continúa)"


def in_box(b, parts, slack=1.05):
    """El bloque esta en alguna de las zonas del recuadro (un dibujo mayor que el es el fondo)."""
    return any(center_in(b["rect"], r) for r in parts) and not (
        b["kind"] == "fig" and b["rect"].get_area() > parts[0].get_area() * slack)


def fig_notice(b):
    """Palabra de aviso con la que empieza el texto de un dibujo, o None."""
    labels = b["fig"].get("labels") if b["kind"] == "fig" else None
    return notice_start(labels[0], True) if labels else None


def holds_line(fig, line, raw):
    """La linea es un texto de dentro del dibujo. Un icono o una tecla en medio de una frase ("vea
    [icono] en la tapa") tambien puede tener el centro de la linea, pero la frase sale por los lados.
    De un dibujo alto solo se libra una frase: los codigos de tres fotos seguidas son sus etiquetas."""
    if not center_in(line, fig):
        return False
    if max(fig.x0 - line.x0, line.x1 - fig.x1) <= line.height:
        return True
    return fig.height > 3 * line.height and len(re.findall(r"\b[^\W\d_]{2,}\b", raw)) < SENTENCE_WORDS


def joined_rules(drawings):
    """Rayas horizontales de la pagina. Una raya puede venir dibujada en varios trozos pegados."""
    rows = []
    for q in sorted((pymupdf.Rect(d["rect"]) for d in drawings), key=lambda q: q.y0):
        if q.height >= 3:
            continue
        if rows and q.y0 - rows[-1][0].y0 < 1:
            rows[-1].append(q)
        else:
            rows.append([q])
    out = []
    for row in rows:
        last = None
        for q in sorted(row, key=lambda q: q.x0):
            if last and q.x0 - last.x1 <= 1:     # a mano: "|" no cuenta los rectangulos sin grosor
                last = out[-1] = pymupdf.Rect(last.x0, min(last.y0, q.y0), max(last.x1, q.x1), max(last.y1, q.y1))
            else:
                last = q
                out.append(q)
    return out


def boxes_with_title(page, drawings, blocks):
    """Zonas que un aviso puede ocupar sin fondo de color: marcos dibujados y barras de titulo con
    una raya de cierre del mismo ancho. Solo seran aviso si empiezan por su palabra."""
    limit = page.rect.get_area() * 0.6
    boxes, rules = [], []
    for d in drawings:
        r, items = pymupdf.Rect(d["rect"]), d.get("items") or []
        if r.height < 3 and r.width >= CALLOUT_MIN_W:
            rules.append(r)
        elif not d.get("fill") and len(items) == 1 and items[0][0] in ("re", "qu") \
                and r.width >= CALLOUT_MIN_W and r.height >= CALLOUT_MIN_H and r.get_area() <= limit:
            boxes.append({"rect": r, "fill": "marco"})
    for b in blocks:
        if not fig_notice(b):
            continue
        r = pymupdf.Rect(b["rect"])
        if r.height <= CALLOUT_BAR_MAX:
            below = [q for q in rules if q.y0 > r.y1 + 3 and abs(q.x0 - r.x0) < 4 and abs(q.x1 - r.x1) < 4]
            if not below:
                continue
            r.y1 = min(q.y1 for q in below)
            if any(o["kind"] == "head" and center_in(o["rect"], r) and SECTION_HEAD.search(o["raw"]) for o in blocks):
                continue                     # la raya cierra la pagina, no el aviso
        if r.get_area() <= limit:
            boxes.append({"rect": r, "fill": "marco"})
    # titulo escrito entre dos rayas ("IMPORTANTE") y raya de cierre del mismo ancho: el aviso son
    # todos los parrafos de en medio. Si la raya siguiente ya es la de otro aviso, no hay cierre.
    titles = [b["rect"] for b in blocks if b["kind"] in ("text", "head") and lone_notice(b["raw"])]
    if not titles:
        return boxes
    heads = titles + [b["rect"] for b in blocks if b["kind"] == "head" and not lone_notice(b["raw"])]
    foot = page.rect.y1 - page.rect.height * MARGIN_RATIO    # mas abajo, la raya es la del pie de pagina
    rules = [q for q in joined_rules(drawings) if q.width >= CALLOUT_MIN_W and q.y0 < foot]

    def opens(q, t):
        return 0 <= t.y0 - q.y1 + 2 <= t.height and q.x0 <= t.x0 and q.x1 >= t.x1

    for t in titles:
        top = [q for q in rules if opens(q, t)]
        below = sorted((q for q in rules if top and q.y0 >= t.y1 - 2 and abs(q.x0 - top[0].x0) < 4
                        and abs(q.x1 - top[0].x1) < 4), key=lambda q: q.y0)
        below = [q for i, q in enumerate(below) if not i or q.y0 - below[i - 1].y1 > 3]
        if len(below) < 2 or below[0].y0 - t.y1 > t.height or any(opens(below[1], o) for o in heads if o is not t):
            continue
        r = pymupdf.Rect(top[0].x0, top[0].y0, top[0].x1, below[1].y1)
        if r.get_area() <= limit and not any(center_in(o, r) for o in heads if o is not t):
            boxes.append({"rect": r, "fill": "marco"})
    return boxes


def join_boxes(blocks, boxes):
    """Junta cada recuadro que empieza por su palabra de aviso con su continuacion: el recuadro sin
    titulo del mismo color que abre la columna siguiente. Devuelve (bloques, recuadros): cada
    recuadro lleva "parts" (sus zonas) y sus bloques quedan seguidos, en orden de lectura."""
    text = [b for b in blocks if b["kind"] in ("text", "head")]

    def inside(box):
        return [b for b in blocks if in_box(b, [box["rect"]])]

    def first_raw(bs):
        return (bs[0].get("raw") or " ".join(bs[0]["fig"].get("labels") or [])) if bs and bs[0]["kind"] in (
            "text", "head", "fig") else ""

    def titled(bs):
        if bs and bs[0]["kind"] == "fig":
            return bool(fig_notice(bs[0]))
        return bool(bs) and bs[0]["kind"] in ("text", "head") and bool(notice_start(bs[0]["raw"], bs[0]["kind"] == "head"))

    def in_reading_order(bs, box):
        """Marco de una columna: por la altura y la posicion de su primera linea (el texto
        justificado suelta palabras en trozos aparte). Con varias columnas, como estaba."""
        if any(b["kind"] not in ("text", "head") for b in bs) or any(
                len(b.get("rects") or []) > 2 and b["rect"].width < box["rect"].width * 0.6 for b in bs):
            return bs
        body = [(r, b) for b in bs if not notice_start(b["raw"], True) and re.search(r"[^\W\d_]{3}", b["raw"])
                for r in b.get("rects") or [b["rect"]]]
        for x in {r.x0 for r, _ in body}:                # pasillo vertical con dos lineas o mas a cada lado
            left, right = [r for r, _ in body if r.x0 < x], [r for r, _ in body if r.x0 >= x]
            if min(len({round(r.y1 / 3) for r in side}) for side in (left or right[:1], right)) > 1 \
                    and max(r.x1 for r in left) + COL_GAP <= x:
                return bs
        rows = []
        for b in sorted(bs, key=lambda b: (b.get("rects") or [b["rect"]])[0].y1):
            r = (b.get("rects") or [b["rect"]])[0]
            if rows and abs(rows[-1][0] - r.y1) <= 3:
                rows[-1][1].append((r.x0, b))
            else:
                rows.append((r.y1, [(r.x0, b)]))
        return [b for _, row in rows for _, b in sorted(row, key=lambda t: t[0])]

    def alone(box, below):
        """No hay texto debajo (o encima) del recuadro en su columna, salvo la cabecera."""
        r = box["rect"]
        body = min([b["rect"].y0 for b in text if len(b.get("rects") or []) > 1] + [x["rect"].y0 for x in boxes])
        for b in text:
            if min(r.x1, b["rect"].x1) - max(r.x0, b["rect"].x0) > 5 and (b["rect"].y0 >= r.y1 - 1 if below else
                                       b["rect"].y1 <= r.y0 + 1 and b["rect"].y1 > body):
                return False
        return True

    for x in boxes:
        x["parts"], x["in"] = [x["rect"]], inside(x)
    for x in boxes:
        x["title"] = titled(x["in"]) or (x["fill"] == "marco" and titled(in_reading_order(x["in"], x)))
    used = set()
    for x in sorted(boxes, key=lambda x: x["rect"].x0):
        if not x["title"]:
            continue
        if x["fill"] == "marco":
            x["in"] = in_reading_order(x["in"], x)
        last = x
        while True:
            # acaba en palabra cortada ("des-"): su otra mitad esta en la columna siguiente, a la altura que sea
            cut = last["in"] and re.search(r"[^\W\d_]-$", (last["in"][-1].get("raw") or "").strip())
            if not (cut or alone(last, True)):
                break
            nxt = [y for y in boxes if id(y) not in used and not y["title"] and y["in"] and y["fill"] == x["fill"]
                   and -1 <= y["rect"].x0 - last["rect"].x1 < COLUMN_GAP_MAX
                   and (cut and first_raw(y["in"])[:1].islower() or alone(y, False)
                        and y["rect"].y0 <= last["rect"].y0 + 3)     # la continuacion empieza arriba, no mas abajo
                   and (y["fill"] != "marco" or CONTINUES.match(first_raw(y["in"])))]
            if not nxt:
                break
            last = min(nxt, key=lambda y: y["rect"].y0)
            used.add(id(last))
            x["parts"].append(last["rect"])
            x["in"] = x["in"] + last["in"]
        if x["in"]:
            ids = {id(b) for b in x["in"]}
            at = next(i for i, b in enumerate(blocks) if id(b) in ids)
            blocks = [b for b in blocks[:at] if id(b) not in ids] + x["in"] + [b for b in blocks[at:] if id(b) not in ids]
    return blocks, [x for x in boxes if id(x) not in used]


def find_written_notices(blocks, color_callouts, plain_boxes=()):
    """Avisos escritos: parrafos o lineas que empiezan por su palabra de aviso ("WARNING:",
    "PELIGRO"). Parte los bloques de texto donde empieza y acaba cada aviso (el texto no cambia:
    solo se anaden las marcas entre los trozos). Si la palabra va sola ("WARNING"), el aviso
    incluye lo que sigue. Lo que ya esta dentro de un recuadro de color no se repite. Si el aviso
    abre un recuadro sin color de peligro (`plain_boxes`, p. ej. gris), es todo el recuadro.
    Devuelve (bloques, avisos); cada bloque de un aviso lleva "notice"."""
    out, found = [], []
    for b in blocks:
        w = fig_notice(b)
        if w and not any(center_in(b["rect"], c["rect"]) for c in color_callouts):
            # recuadro dibujado con el aviso dentro ("CUIDADO / No abra la tapa..."): su texto
            # queda como etiquetas de la figura, y la figura entera es el aviso
            b = dict(b, notice={"kind": "texto", "word": w, "meaning": w, "color": None})
            found.append(b["notice"])
            out.append(b)
            continue
        if b["kind"] not in ("text", "head") or any(center_in(b["rect"], c["rect"]) for c in color_callouts):
            out.append(b)
            continue
        spans = notice_spans(b)
        if len(spans) == 1 and spans[0][2] is None:
            out.append(b)
            continue
        for lo, hi, w in spans:
            if len(spans) == 1:
                nb = b
            else:
                nb = dict(b, md=b["md"][lo:hi], raws=b["raws"][lo:hi], rects=b["rects"][lo:hi],
                          raw=" ".join(b["raws"][lo:hi]))
                nb["rect"] = pymupdf.Rect(nb["rects"][0])
                for r in nb["rects"][1:]:
                    nb["rect"] |= r
            if w:
                nb["notice"] = {"kind": "texto", "word": w, "meaning": w, "color": None}
                found.append(nb["notice"])
            out.append(nb)
    def free(x):
        """Trozo de texto que aun no es de ningun aviso ni esta dentro de un recuadro de color."""
        return x["kind"] in ("text", "head") and not x.get("notice") \
            and not any(center_in(x["rect"], c["rect"]) for c in color_callouts)

    # palabra sola ("WARNING" en su linea o como titulo): el aviso sigue en el trozo siguiente
    for i, b in enumerate(out[:-1]):
        nxt = out[i + 1]
        if b["kind"] != "fig" and b.get("notice") and lone_notice(b["raw"]) and nxt["kind"] == "head" \
                and nxt.get("notice") and notice_phrase(nxt["raw"]) and not lone_notice(nxt["raw"]):
            old = nxt.pop("notice")                  # "WARNING" / "Risk of injury!": un solo aviso
            found[:] = [c for c in found if c is not old]
        if b["kind"] != "fig" and b.get("notice") and lone_notice(b["raw"]) and free(nxt) \
                and not SECTION_HEAD.search(nxt["raw"]):
            nxt["notice"] = b["notice"]
            # "WARNING" / "Hot surface!" (titulo) / explicacion: la explicacion tambien
            if nxt["kind"] == "head" and ends_bang(nxt["raw"]) and not SECTION_HEAD.search(nxt["raw"]) \
                    and i + 2 < len(out) and out[i + 2]["kind"] == "text" and free(out[i + 2]):
                out[i + 2]["notice"] = b["notice"]
    # titulo con guion: sigue hasta el siguiente aviso, apartado numerado, nota o recuadro de color
    for i, b in enumerate(out):
        if b["kind"] == "fig" or not (b.get("notice") and notice_title(b)):
            continue
        for j in range(i + 1, len(out)):
            nxt = out[j]
            if not free(nxt) \
                    or (nxt["kind"] == "head" and SECTION_HEAD.search(nxt["raw"])) \
                    or any(notice_start(x, True) for x in nxt.get("raws") or [nxt["raw"]]) \
                    or NOTE_START.match(nxt["raw"]):
                break
            nxt["notice"] = b["notice"]
    # recuadro gris o marco que empieza por su palabra ("Aviso" y varios puntos): es todo el aviso
    for parts in plain_boxes:
        inside = [b for b in out if b["kind"] in ("text", "head", "fig") and in_box(b, parts)]
        if not inside or not inside[0].get("notice"):
            continue
        for nxt in inside[1:]:
            if nxt["kind"] == "fig" or nxt.get("notice") is inside[0]["notice"]:
                continue
            if not free(nxt) or NOTE_START.match(nxt["raw"]):
                break
            nxt["notice"] = inside[0]["notice"]
    # el aviso acaba a media frase y el trozo que sigue empieza en minuscula: es su final
    for b, nxt in zip(out, out[1:]):
        if b["kind"] == "text" and b.get("notice") and nxt["kind"] == "text" and free(nxt) \
                and nxt["raw"][:1].islower() and not re.search(r"[.!?:;]\W*$", b["raw"]):
            nxt["notice"] = b["notice"]
    for c in found:
        parts = [b for b in out if b.get("notice") is c]
        c["rect"] = pymupdf.Rect(parts[0]["rect"])
        for b in parts[1:]:
            c["rect"] |= b["rect"]
    return out, found


def notice_lines(blocks):
    """Texto del aviso con cada punto en su linea. Un bloque empieza linea nueva, salvo que siga
    la frase del anterior (empieza en minuscula); dentro de un bloque, cada vineta."""
    lines, base = [], None
    for b in blocks:
        rs = b.get("rects") or [b["rect"]]
        same_row = base is not None and abs(rs[0].y1 - base[1]) <= 3 and rs[0].x0 >= base[0] - 1
        base = (rs[-1].x1, rs[-1].y1) if b["kind"] != "fig" else None
        if b["kind"] == "fig":
            raws = [" ".join(b["fig"].get("labels") or [])]
        else:
            raws = b.get("raws") or []
            if " ".join(" ".join(raws).split()) != " ".join(b["raw"].split()):
                raws = [b["raw"]]                    # el texto junto no es la suma de sus lineas
        for k, raw in enumerate(raws):
            raw = " ".join(raw.split())
            if not raw:
                continue
            if lines and (raw[0] not in BULLETS if k else raw[0].islower() or same_row):
                lines[-1] += " " + raw
            else:
                lines.append(raw)
    return lines


def callout_marker(c):
    if c.get("kind") == "texto":
        return f"*⚠ {c['id']} · aviso escrito «{c['word']}»*"
    if c.get("meaning"):
        return f"*⚠ {c['id']} · aviso de color {c['color']} → {c['meaning']} (leyenda p{c['legend_page']})*"
    return f"*⚠ {c['id']} · aviso de color {c['color']} (significado en INDICE)*"


# ----------------------------------------------------------------- figuras
def _inline_with_text(r, words):
    """Marca pequena en la misma linea que una palabra y pegada a ella: la vineta de una lista
    o un simbolo del texto, no una marca del dibujo."""
    for w in words:
        alto = min(r.height, w[3] - w[1]) or 1
        if min(r.y1, w[3]) - max(r.y0, w[1]) >= alto * 0.5 and -1 < w[0] - r.x1 < INLINE_GAP:
            return True
    return False


def _prose_lines(words, rect):
    """Lineas de texto corrido (al menos PROSE_WORDS palabras) con el centro dentro de `rect`."""
    lines = {}
    for w in words:
        if center_in(pymupdf.Rect(w[:4]), rect):
            # por renglon visto, no por bloque: un renglon puede venir partido en varios bloques
            lines.setdefault(round((w[1] + w[3]) / 6), []).append(pymupdf.Rect(w[:4]))
    out = []
    for ws in lines.values():
        ws.sort(key=lambda w: w.x0)
        run = [ws[0]]
        for w in ws[1:] + [None]:
            # palabras seguidas (hueco menor que el alto de la letra): etiquetas sueltas no cuentan
            if w is not None and w.x0 - run[-1].x1 < 1.5 * w.height:
                run.append(w)
                continue
            if len(run) >= PROSE_WORDS:
                out.append(pymupdf.Rect(run[0].x0, min(x.y0 for x in run), run[-1].x1, max(x.y1 for x in run)))
            run = [w]
    return out


def _grow(r, g):
    """`r` agrandado `g` pt por cada lado."""
    return pymupdf.Rect(r.x0 - g, r.y0 - g, r.x1 + g, r.y1 + g)


def _first_op(d):
    items = d.get("items") or []
    return items[0][0] if items else ""


def _is_frame(d):
    """Marco de un dibujo: un rectangulo (o rectangulo de esquinas redondeadas, 4-5 tramos)
    (los redondeados, rellenos de blanco), de al menos MIN_VECTOR_SIDE de lado."""
    r, op, fill = d["rect"], _first_op(d), d.get("fill")
    if min(r.width, r.height) < MIN_VECTOR_SIDE or op not in ("re", "c"):
        return False
    if op == "c" and not (len(d.get("items") or []) <= 5 and fill and min(fill) > 0.98
                          and abs(r.width - r.height) > 0.1 * max(r.width, r.height)):   # no un circulo
        return False
    return True


def _long_line(d):
    """Trazo de una sola raya recta y larga: une dibujos, no forma parte de ninguno."""
    if len(d.get("items") or []) != 1 or _first_op(d) != "l":
        return False
    r = d["rect"]                    # el motor libre no da los puntos: vale su diagonal
    return math.hypot(r.width, r.height) >= MIN_VECTOR_SIDE


def _split_joined(page, drawings, r, words):
    """Un grupo de dibujos puede salir unido por trazos que en la pagina no se ven: una raya larga
    (un cable, una flecha, las rayas de una tabla) o la parte de un dibujo que queda fuera de su
    marco y que el PDF recorta. Si dentro del grupo hay texto corrido fuera de los dibujos, se
    vuelve a agrupar sin las rayas largas y con cada trazo cortado a su marco: cada dibujo sale
    aparte y el recorte no se come el texto."""
    solid = [d for d in drawings if center_in(pymupdf.Rect(d["rect"]), r) and not _long_line(d)]
    framed_d = [d for d in solid if _is_frame(d)]
    boxes = [pymupdf.Rect(d["rect"]) for d in framed_d if _first_op(d) == "re"]
    # un marco redondeado que se monta a medias sobre un marco recto es una mancha del dibujo
    framed_d = [d for d in framed_d if _first_op(d) == "re" or not any(
        pymupdf.Rect(d["rect"]).intersects(b) and not b.contains(pymupdf.Rect(d["rect"]))
        and not pymupdf.Rect(d["rect"]).contains(b) for b in boxes)]
    frame_ids = {id(d) for d in framed_d}
    frames = [pymupdf.Rect(d["rect"]) for d in framed_d]
    # texto fuera de los marcos: un renglon corrido o una palabra de verdad
    inside = [w for w in words if center_in(pymupdf.Rect(w[:4]), r)]
    # cruz de registro de imprenta (dos rayas y un circulo pequeno) sobre el texto: no es un dibujo
    longs = {tuple(round(v) for v in d["rect"]) for d in drawings
             if center_in(pymupdf.Rect(d["rect"]), r) and _long_line(d)}
    if inside and len(longs) < 3 and all(max(d["rect"].width, d["rect"].height) < MIN_VECTOR_SIDE
                                          for d in solid):
        return []
    # texto fuera de los marcos: un renglon corrido, o con marcos, una palabra de verdad
    prose = _prose_lines(words, r)
    if frames:
        prose += [pymupdf.Rect(w[:4]) for w in inside if len(re.findall(r"[^\W\d_]", w[4])) >= 4
                  and not any(center_in(pymupdf.Rect(w[:4]), f) for f in frames)]
    if not prose:
        return [r]
    cut = []
    for d in solid:
        dr = pymupdf.Rect(d["rect"])
        over = [f for f in frames if not f.contains(dr) and not dr.contains(f)
                # un marco solo por otro mayor; lo demas siempre a su marco: lo que sobresale, el PDF
                # lo esconde (en estos manuales el trozo escondido puede ser mayor que el marco)
                and (id(d) not in frame_ids or f.get_area() > dr.get_area())
                and _grow(f, 3).intersects(dr)]
        if over:
            f = max(over, key=lambda f: (dr & f).get_area())
            c = pymupdf.Rect(max(dr.x0, f.x0), max(dr.y0, f.y0), min(dr.x1, f.x1), min(dr.y1, f.y1))
            if c.x0 > c.x1 or c.y0 > c.y1:
                continue                  # todo fuera de su marco: no se ve
            d = dict(d, rect=c)           # (una raya sin alto tambien se recorta, no se tira)
        cut.append(d)
    if not cut:
        return [r]
    groups = [pymupdf.Rect(c) for c in page.cluster_drawings(drawings=cut)]
    parts = merge_rects([c for c in groups if max(c.width, c.height) >= MIN_VECTOR_SIDE
                         and min(c.width, c.height) >= MIN_VECTOR_THIN])
    # trozo sin marco pegado a un dibujo con marco: es la parte que el PDF esconde fuera del marco
    framed = [p for p in parts if any(p.contains(f) for f in frames)]
    parts = [p for p in parts if p in framed or not any(_grow(q, HIDDEN_GAP).intersects(p) for q in framed)]
    if not parts:
        # solo rayas y marcas sueltas junto a un texto (una fila de leyenda): no es un dibujo.
        # Un plano hecho de rayas largas si lo es: se queda entero
        return [r] if len(longs) >= 3 and len(longs) > len(solid) else []
    # marcas pequenas pegadas a un dibujo (numeros de llamada) siguen con el
    for c in groups:
        if max(c.width, c.height) < MIN_VECTOR_SIDE and not _inline_with_text(c, words):
            inside = any(f.contains(c) for f in frames)
            for i, p in enumerate(parts):
                # un dibujo con marco no toma lo que queda fuera: el PDF no lo ensena
                if not inside and any(p is q for q in framed):
                    continue
                if _grow(p, LABEL_GAP).intersects(c):
                    parts[i] = p | c          # PyMuPDF no cambia el Rect con |=
                    break
    # solo si el texto corrido queda fuera de los dibujos: si no, es un dibujo con su texto
    if any(center_in(lr, p) for lr in prose for p in parts):
        return [r]
    return merge_rects(parts)


FRAME_MIN = 60               # pt: lado minimo de un recuadro con texto dentro de un dibujo
BOX_ICON_MAX = 36            # pt: icono de aviso o de consejo dentro de un recuadro de texto
TABLE_GUTTER = 10            # pt: pasillo entre dos columnas de una tabla sin detectar
INK_DPI = 100                # resolucion para mirar si un trazo se ve


class _Ink:
    """Lo que se ve en la pagina sin contar el texto. Sirve para saber si un trazo se ve: el PDF
    puede esconderlo (recorte) o pintarlo de blanco sobre blanco, y aun asi sale en la lista."""

    def __init__(self, page, words):
        self.page, self.words, self.im = page, words, None

    def _image(self):
        if self.im is None:
            pix = self.page.get_pixmap(dpi=INK_DPI)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("L")
            self.im = img.point([255] * 250 + [0] * 6)
            k = INK_DPI / 72
            for w in self.words:
                self.im.paste(0, (max(0, int((w[0] - 1) * k)), max(0, int((w[1] - 1) * k)),
                                  int((w[2] + 1) * k) + 1, int((w[3] + 1) * k) + 1))
        return self.im

    def only_icon(self, r):
        """Dentro de `r`, sin contar su borde, no se ve nada mas que un icono pequeno."""
        box = self.visible({"rect": _grow(r, -3)})
        return box is None or max(box["rect"].width, box["rect"].height) <= BOX_ICON_MAX

    def visible(self, d):
        """El trazo reducido a su parte visible, o None si no se ve nada."""
        im, k, r = self._image(), INK_DPI / 72, d["rect"]
        x0, y0 = max(0, int(r.x0 * k) - 1), max(0, int(r.y0 * k) - 1)
        x1, y1 = min(im.width, int(r.x1 * k) + 2), min(im.height, int(r.y1 * k) + 2)
        box = im.crop((x0, y0, x1, y1)).getbbox() if x1 > x0 and y1 > y0 else None
        if not box:
            return None
        return dict(d, rect=pymupdf.Rect(max(r.x0, (x0 + box[0]) / k), max(r.y0, (y0 + box[1]) / k),
                                         min(r.x1, (x0 + box[2]) / k), min(r.y1, (y0 + box[3]) / k)))


def _has_columns(words, r):
    """El texto de `r` va en columnas (una tabla): un pasillo vertical vacio con letras a los dos lados."""
    ws = sorted((w for w in words if center_in(pymupdf.Rect(w[:4]), r) and re.search(r"\w", w[4])), key=lambda w: w[0])
    edge = ws[0][2] if ws else 0
    for w in ws[1:]:
        if w[0] - edge >= TABLE_GUTTER:
            return True
        edge = max(edge, w[2])
    return False


def _is_border(d, r):
    """El trazo es el marco de `r` o uno de sus lados."""
    if overlap_ratio(r, d) > 0.9:
        return True
    if d.height < 2 and d.width >= 0.9 * r.width:
        return min(abs(d.y0 - r.y0), abs(d.y1 - r.y1)) < 2
    return d.width < 2 and d.height >= 0.9 * r.height and min(abs(d.x0 - r.x0), abs(d.x1 - r.x1)) < 2


def _drop_hidden(page, drawings, r, words, ink):
    """`r` es un dibujo con lineas de texto dentro. Si al contar solo los trazos que se ven alguna
    linea queda fuera, devuelve los dibujos que se ven de verdad; si no, `r` tal cual. Un marco
    con un parrafo y nada mas es texto, no un dibujo. Devuelve (dibujos, marcas pequenas)."""
    lines = {}
    for w in words:
        lines.setdefault((w[5], w[6]), []).append(w)
    prose = [pymupdf.Rect(min(w[0] for w in ws), min(w[1] for w in ws), max(w[2] for w in ws), max(w[3] for w in ws))
             for ws in lines.values() if len(ws) >= PROSE_WORDS]
    prose = [p for p in prose if center_in(p, r)]      # la linea entera, como la reparte `convert`
    if not prose:
        return [r], []
    seen = [v for v in (ink.visible(d) for d in drawings if center_in(pymupdf.Rect(d["rect"]), r)) if v]
    if not seen:
        return [], []
    # (un trazo que no es un rectangulo puede ser la silueta de un aparato: solo es un marco si dentro
    # no se ve nada mas que el texto)
    if all(_is_border(v["rect"], r) for v in seen) and (
            all(v.get("fill") or _first_op(v) in ("re", "qu") or min(v["rect"].width, v["rect"].height) < 2 for v in seen)
            or ink.only_icon(r)):
        return ([r], []) if _has_columns(words, r) else ([], [])
    # recuadro con un parrafo (y como mucho su icono) al lado de otros dibujos: tambien es texto
    frames = [v["rect"] for v in seen if _first_op(v) == "re" and min(v["rect"].width, v["rect"].height) >= FRAME_MIN]
    boxed = [f for f in frames if sum(center_in(p, f) for p in prose) > 1 and ink.only_icon(f)
             # una celda pegada a otra es de una tabla
             and not any(_first_op(v) in ("re", "l") and not _is_border(v["rect"], f) and not f.contains(v["rect"])
                         and not v["rect"].contains(f) and _grow(f, 1.5).intersects(v["rect"]) for v in seen)]
    if boxed:
        rest = []
        for v in seen:
            vr = v["rect"]
            if any(center_in(vr, f) for f in boxed):
                continue
            if any(vr.intersects(f) for f in boxed):       # se mete en el recuadro sin verse alli
                own = max((f for f in frames if f not in boxed and f.intersects(vr)),
                          key=lambda f: (f & vr).get_area(), default=None)
                if own is None:
                    continue
                v = dict(v, rect=vr & own)
            rest.append(v)
        seen = rest
    groups = [pymupdf.Rect(c) & r for c in page.cluster_drawings(drawings=seen)] if seen else []
    if all(any(center_in(p, g) for g in groups) for p in prose):
        return [r], []
    big = [g for g in groups if max(g.width, g.height) >= MIN_VECTOR_SIDE
           and min(g.width, g.height) >= MIN_VECTOR_THIN]
    # un dibujo con mucho texto no se queda el texto (text_heavy): si al recortarlo dejara de tener
    # "mucho" y aun tuviera un parrafo dentro, ese parrafo pasaria a etiquetas
    def chars(z):
        return sum(len(w[4]) for w in words if center_in(pymupdf.Rect(w[:4]), z))
    if chars(r) > TEXT_HEAVY_CHARS and any(sum(center_in(p, g) for p in prose) > 1
                                           and chars(g) <= TEXT_HEAVY_CHARS for g in big):
        return [r], []
    return merge_rects(big), [g for g in groups if g not in big]


def _notice_title_in(words):
    """Alguna linea de estas palabras es el titulo de un aviso escrito ("PRECAUCION", "WARNING:")."""
    lines = {}
    for w in sorted(words, key=lambda w: (w[5], w[6], w[0])):
        lines.setdefault((w[5], w[6]), []).append(w[4])
    return any(notice_start(" ".join(ws), True) for ws in lines.values())


def _text_fill(words, rect):
    """Parte del recuadro que ocupa el rectangulo que envuelve todas sus palabras."""
    if not words or rect.width <= 0 or rect.height <= 0:
        return 0.0
    x0, y0 = min(w[0] for w in words), min(w[1] for w in words)
    x1, y1 = max(w[2] for w in words), max(w[3] for w in words)
    return (x1 - x0) * (y1 - y0) / (rect.width * rect.height)


def collect_figures(page, tables_rects, dpi, warnings, pno, drawings=None, skip_zones=()):
    pr = page.rect
    figs = []  # dict(rect, xrefs, kind)

    for info in page.get_image_info(xrefs=True):
        r = pymupdf.Rect(info["bbox"]) & pr
        if r.is_empty or r.width < MIN_FIG_SIDE or r.height < MIN_FIG_SIDE:
            continue
        if any(center_in(r, z) and max(r.width, r.height) <= CALLOUT_ICON_ZONE for z in skip_zones):
            continue                                 # icono de un recuadro de aviso
        figs.append({"rect": r, "xrefs": [info.get("xref", 0)], "kind": "raster",
                     "transform": info.get("transform")})

    vec = []
    small = []
    words = page.get_text("words")
    ink = _Ink(page, words)
    try:
        if drawings is None:
            drawings = page.get_drawings()
        if drawings:
            for r in page.cluster_drawings(drawings=drawings):
                r = pymupdf.Rect(r) & pr
                # pieza larga y estrecha (tornillo, muelle, varilla): cuenta si su lado largo
                # llega al minimo; las lineas sueltas (lado corto < MIN_VECTOR_THIN) no
                if max(r.width, r.height) < MIN_VECTOR_SIDE or min(r.width, r.height) < MIN_VECTOR_THIN:
                    if not r.is_empty or (r.width > 0 or r.height > 0):
                        small.append(r)        # cantidad "12x" o codigo dibujados como trazos
                    continue
                if r.get_area() > pr.get_area() * 0.95:      # marco de pagina
                    continue
                if any(overlap_ratio(r, t) > 0.5 for t in tables_rects):  # rejilla de tabla
                    continue
                vec.extend(_split_joined(page, drawings, r, words))
            parts, vec = vec, []
            for r in merge_rects(parts):
                try:
                    seen, marks = _drop_hidden(page, drawings, r, words, ink)
                except Exception as e:             # no se pudo mirar la pagina: el dibujo se queda
                    warnings.append(f"p{pno}: no se pudo comprobar si un dibujo se ve ({e})")
                    seen, marks = [r], []
                vec.extend([p for p in parts if r.contains(p)] if seen == [r] else seen)
                small.extend(marks)
    except Exception as e:  # versiones antiguas sin cluster_drawings
        warnings.append(f"p{pno}: no se pudieron agrupar dibujos vectoriales ({e})")

    if vec or figs:
        # trazos pequenos pegados a una figura (cantidad "12x", codigo de pieza, cota) se
        # dibujan como vectores y no son texto: se incluyen en el recorte de su figura para
        # que la imagen y el OCR los conserven. Un solo paso, sin encadenar.
        targets = vec + [f["rect"] for f in figs]
        for r in small:
            if max(r.width, r.height) > SMALL_MARK_MAX or _inline_with_text(r, words):
                continue
            near = [t for t in targets if pymupdf.Rect(t.x0 - LABEL_GAP, t.y0 - LABEL_GAP,
                                                          t.x1 + LABEL_GAP, t.y1 + LABEL_GAP).intersects(r)
                    or r.intersects(t)]
            if near:
                t = min(near, key=lambda t: abs((t.x0 + t.x1) / 2 - (r.x0 + r.x1) / 2)
                        + abs((t.y0 + t.y1) / 2 - (r.y0 + r.y1) / 2))
                t |= r
                if t not in vec:              # figura raster: pasa a recortarse como render
                    for f in figs:
                        if f["rect"] is t:
                            f["kind"], f["xrefs"] = "vector", []
    if vec:
        # si un raster cae dentro de un dibujo vectorial, forman una sola figura
        rects = vec + [f["rect"] for f in figs if any(f["rect"].intersects(v) for v in vec)]
        merged = merge_rects(rects)
        rasters_alone = [f for f in figs if not any(f["rect"].intersects(m) for m in merged)]
        figs = rasters_alone + [{"rect": m, "xrefs": [], "kind": "vector"} for m in merged]

    # descarta "figuras" que en realidad son recuadros de texto (un marco, un subrayado o un
    # icono alrededor de un parrafo). Si dentro hay un dibujo de verdad (un plano con muchas
    # etiquetas, un paso de montaje con un parrafo en su marco) se guarda la imagen, y su texto
    # sigue siendo texto de la pagina: no pasa a etiquetas ni a OCR (text_heavy).
    kept = []
    for f in figs:
        f["text_heavy"] = False
        if f["kind"] == "vector":
            dentro = [w for w in words if center_in(pymupdf.Rect(w[:4]), f["rect"])]
            chars = sum(len(w[4]) for w in dentro)
            if chars > TEXT_HEAVY_CHARS or (_notice_title_in(dentro) and (
                    chars > TEXT_HEAVY_CHARS * NOTICE_BOX_RATIO
                    or _text_fill(dentro, f["rect"]) >= NOTICE_BOX_FILL)):
                if drawing_items_in(drawings or [], f["rect"]) < MIN_DRAWING_ITEMS:
                    continue
                f["text_heavy"] = True
        kept.append(f)

    kept.sort(key=lambda f: (round(f["rect"].y0), f["rect"].x0))
    for f in kept:
        f["background"] = f["rect"].get_area() > pr.get_area() * BACKGROUND_RATIO
    return kept


# ----------------------------------------------------------------- OCR (Tesseract, local y gratis)
class OCR:
    """Envuelve el ejecutable de Tesseract. Si no esta, el OCR se desactiva
    con un aviso y la conversion sigue (nunca se bloquea)."""

    def __init__(self, langs, mode, warnings):
        self.langs, self.mode, self.warnings = langs, mode, warnings
        self.exe = None
        self.tessdata = None
        self.version = ""
        self.cache = {}
        self.avisado = False      # ya se aviso de que no hay OCR (falta Tesseract o los idiomas)
        antes = len(warnings)
        if mode != "no":
            self._setup()
        self.avisos_inicio = warnings[antes:]   # convert() los copia al informe de cada documento

    @staticmethod
    def _find_exe():
        exe = shutil.which("tesseract")
        if exe:
            return exe
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                     os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"),
                     "/usr/bin", "/usr/local/bin", "/opt/homebrew/bin"):
            for cand in (Path(base) / "Tesseract-OCR" / "tesseract.exe", Path(base) / "tesseract"):
                if cand.is_file():
                    return str(cand)
        return None

    def _run(self, args, **kw):
        flags = 0x08000000 if os.name == "nt" else 0          # sin ventana de consola
        # un hilo por Tesseract: el paralelismo lo pone el script (varias imagenes a la vez)
        env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
        return subprocess.run([self.exe] + args, capture_output=True, creationflags=flags, env=env, **kw)

    def _langs_available(self, tessdata=None):
        args = ["--list-langs"] + (["--tessdata-dir", str(tessdata)] if tessdata else [])
        r = self._run(args)
        out = (r.stdout + r.stderr).decode("utf-8", "replace").splitlines()
        return {x.strip() for x in out if x.strip() and " " not in x.strip()}

    def _setup(self):
        self.exe = self._find_exe()
        if not self.exe:
            return
        try:
            self.version = self._run(["--version"]).stdout.decode("utf-8", "replace").split("\n")[0].strip()
        except Exception:
            pass
        wanted = [x for x in self.langs.split("+") if x]
        if set(wanted) <= self._langs_available():
            return
        # faltan idiomas: se descargan gratis (repositorio oficial, version fija) a la carpeta
        # del kit y solo se guardan si su huella SHA-256 coincide
        local = KIT_DIR / "tessdata"
        local.mkdir(exist_ok=True)
        for lang in sorted(set(wanted + ["eng"])):
            self._preparar_idioma(lang, local)
        have = self._langs_available(local) & set(wanted)
        if have == set(wanted):
            self.tessdata = local
        elif have:
            self.tessdata, self.langs = local, "+".join(sorted(have))
            self.warnings.append(f"OCR: se usara solo '{self.langs}'.")
        else:
            self.warnings.append(f"OCR desactivado: Tesseract esta instalado, pero no hay ningun "
                                 f"idioma disponible de los pedidos ('{self.langs}').")
            self.exe = None
            self.avisado = True   # ya avisado: ensure() no debe decir que falta Tesseract

    def _preparar_idioma(self, lang, carpeta):
        """Deja el idioma listo en la carpeta. Si ya estaba y es de la lista comprobada, mira su
        huella: un archivo a medias o cambiado se quita y se vuelve a bajar."""
        dst = Path(carpeta) / f"{lang}.traineddata"
        esperado = TESSDATA_SHA256.get(lang)
        if dst.exists():
            if not esperado:
                return True        # puesto a mano por el usuario: se respeta
            with open(dst, "rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() == esperado:
                    return True
            self.warnings.append(f"OCR: el idioma '{lang}' que habia en disco no coincide con su "
                                 "huella SHA-256 (a medias o cambiado): se quita y se vuelve a bajar.")
            dst.unlink()
        return self._descargar_idioma(lang, carpeta)

    def _descargar_idioma(self, lang, carpeta):
        """Baja un idioma de Tesseract y lo guarda solo si su huella SHA-256 es la esperada."""
        esperado = TESSDATA_SHA256.get(lang)
        url = TESSDATA_URL.format(lang)
        if not esperado:
            self.warnings.append(f"OCR: el idioma '{lang}' no esta en la lista comprobada y no se "
                                 f"descarga solo. Si lo necesitas, bajalo de {url} a {carpeta}.")
            return False
        dst = Path(carpeta) / f"{lang}.traineddata"
        tmp = dst.with_name(dst.name + ".descarga")
        try:
            print(f"Descargando idioma OCR '{lang}' (gratis, solo la primera vez)...")
            # con tiempo limite y tope de tamano: si GitHub no responde, la conversion no se cuelga
            huella, total = hashlib.sha256(), 0
            with urllib.request.urlopen(url, timeout=TESSDATA_TIMEOUT) as r, open(tmp, "wb") as f:
                while trozo := r.read(1024 * 1024):
                    total += len(trozo)
                    if total > TESSDATA_MAX_BYTES:
                        raise ValueError("la descarga es demasiado grande")
                    huella.update(trozo)
                    f.write(trozo)
            if huella.hexdigest() != esperado:
                self.warnings.append(f"OCR: el idioma '{lang}' descargado no coincide con su huella "
                                     "SHA-256 y se ha descartado.")
                return False
            os.replace(tmp, dst)
            return True
        except Exception as e:
            self.warnings.append(f"OCR: no se pudo descargar el idioma '{lang}' ({e}).")
            return False
        finally:
            if tmp.exists():
                tmp.unlink()

    def ensure(self):
        """Llamado cuando el documento REALMENTE necesita OCR (escaneos, texto en trazos).
        No instala nada: si falta Tesseract, avisa una vez con el comando exacto."""
        if self.mode != "no" and not self.exe and not self.avisado:
            self.avisado = True
            self._setup()   # una sola vez mas: por si Tesseract se instalo despues de empezar
            if self.exe or self._find_exe():
                return self.exe is not None   # esta instalado: si falta idioma, _setup ya lo dijo
            self.warnings.append(
                "OCR no disponible: esta skill no instala programas por su cuenta. Instala "
                "Tesseract (gratis) con `winget install -e --id UB-Mannheim.TesseractOCR` (Windows), `brew install tesseract` (macOS) o el paquete `tesseract-ocr` de tu sistema (Linux) y vuelve a convertir. "
                "Mientras tanto esas zonas quedan solo como imagen.")
        return self.exe is not None

    @property
    def ready(self):
        return self.exe is not None

    def read_upright(self, img, psm=3):
        """Lee una pagina escaneada que puede estar girada. Si la lectura derecha sale floja,
        la prueba girada 90/180/270 y se queda el giro que lee claramente mejor.
        Devuelve (palabras, giro aplicado en grados, como Image.rotate)."""
        def nota(words):   # suma de confianzas: premia leer mas palabras y con mas seguridad
            return sum(w["conf"] for w in words)
        best = self.read(img, psm)
        conf, _ = ocr_summary(best)
        if conf >= OCR_GIRO_CONF:
            return best, 0
        giro = 0
        for g in (90, 180, 270):
            words = self.read(img.rotate(g, expand=True), psm)
            if nota(words) > nota(best) * OCR_GIRO_MEJORA and ocr_summary(words)[0] > conf:
                best, giro, conf = words, g, ocr_summary(words)[0]
        return best, giro

    def read(self, img, psm=3):
        """Devuelve lista de palabras: dict(text, conf, block, par, line, box)."""
        if not self.exe:
            return []
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        key = hashlib.sha1(img.tobytes(), usedforsecurity=False).hexdigest() + f"/{psm}"
        if key in self.cache:
            return self.cache[key]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "i.png"
            img.save(p)
            args = [str(p), "stdout", "-l", self.langs, "--psm", str(psm)]
            if self.tessdata:
                args += ["--tessdata-dir", str(self.tessdata)]
            try:
                # "-c tessedit_create_tsv=1" en vez del config "tsv": este ultimo vive en la
                # carpeta de instalacion y no se encuentra al usar el tessdata propio del kit
                r = self._run(args + ["-c", "tessedit_create_tsv=1"], timeout=180)
            except Exception as e:
                self.warnings.append(f"OCR: fallo en una imagen ({e}).")
                return []
        words = []
        for row in r.stdout.decode("utf-8", "replace").splitlines()[1:]:
            c = row.split("\t")
            if len(c) < 12 or not c[11].strip():
                continue
            try:
                conf = float(c[10])
            except ValueError:
                continue
            if conf < OCR_MIN_CONF or not re.search(r"\w", c[11]):
                continue
            words.append({"text": c[11].strip(), "conf": conf, "block": int(c[2]), "par": int(c[3]),
                          "line": int(c[4]), "box": (int(c[6]), int(c[7]), int(c[8]), int(c[9]))})
        self.cache[key] = words
        return words


def ocr_lines(words):
    """Agrupa palabras OCR en parrafos de lineas, respetando el orden de Tesseract."""
    paras, cur_key, cur_line, line_key = [], None, None, None
    for w in words:
        pk = (w["block"], w["par"])
        lk = pk + (w["line"],)
        if pk != cur_key:
            paras.append([])
            cur_key, line_key = pk, None
        if lk != line_key:
            paras[-1].append([])
            line_key = lk
        paras[-1][-1].append(w["text"])
    return ["\n".join(" ".join(l) for l in p) for p in paras if p]


def clean_figure_ocr(words):
    """Filtra el ruido tipico del OCR sobre fotos y dibujos: texturas y
    trazos leidos como letras ("Y =4 TR one Mos", "M", "ly,")."""
    if not words:
        return []
    raw_mean = sum(w["conf"] for w in words) / len(words)
    if raw_mean < OCR_FIG_MIN_MEAN:
        return []                                 # imagen sin texto real
    alnum = lambda s: len(re.sub(r"\W", "", s))
    line = lambda w: (w["block"], w["par"], w["line"])
    strong = [w for w in words if w["conf"] >= 80 or (w["conf"] >= 60 and alnum(w["text"]) >= 4)]
    strong_lines = {line(w) for w in strong}
    strong_ids = {id(w) for w in strong}
    # una palabra corta con confianza media se conserva si comparte linea con una lectura
    # fiable: prefijos de matricula/HIN ("IT" + "TSGLY16CD223"), unidades ("230 V"), etc.
    # Solo codigos en MAYUSCULAS (>= 2 letras) o con cifras: el ruido de texturas sale
    # casi siempre en minusculas ("ess", "vs", "ooo").
    kept = [w for w in words if id(w) in strong_ids or
            (w["conf"] >= 60 and line(w) in strong_lines and re.fullmatch(r"[\w°/.,:%~+-]+", w["text"])
             and (re.search(r"\d", w["text"]) or (w["text"].isupper() and alnum(w["text"]) >= 2)))]
    if sum(alnum(w["text"]) for w in kept) < 3:
        return []
    return kept


def ocr_compact(words):
    """Una linea: palabras de la misma linea con espacio, lineas con ' | '."""
    return " | ".join(" ".join(l.split()) for p in ocr_lines(words) for l in p.split("\n"))


def is_running_text(words):
    """Texto corrido (parrafos) frente a etiquetas sueltas de un plano."""
    lines = [l for p in ocr_lines(words) for l in p.split("\n")]
    return len(words) > 25 and len(words) / max(1, len(lines)) >= 4


def ocr_summary(words):
    if not words:
        return 0, []
    conf = round(sum(w["conf"] for w in words) / len(words))
    doubt = [w["text"] for w in words if w["conf"] < OCR_DOUBT_CONF]
    return conf, doubt


# ----------------------------------------------------------------- imagenes (WebP)
def flatten(img):
    """Transparencia -> fondo blanco (convertir a RGB sin mas la deja en negro
    y un esquema con fondo transparente desapareceria)."""
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.getchannel("A"))
        return bg
    if img.mode in ("CMYK", "P", "I", "F", "1", "I;16"):
        return img.convert("RGB")
    return img


def classify(img):
    """'lineart' (planos, esquemas, texto, iconos) o 'foto'. Y si es en grises."""
    small = img.convert("RGB").resize((min(200, img.width), min(200, img.height)), Image.NEAREST)
    colors = small.getcolors(maxcolors=50000) or []
    total = small.width * small.height
    gray = all(abs(r - g) < 10 and abs(g - b) < 10 for _, (r, g, b) in colors) if colors else False
    if not colors:
        return "foto", gray
    # en un plano/esquema/texto unos pocos colores (fondo + trazo + antialias) cubren casi todo;
    # en una foto (tambien en grises) los tonos estan repartidos
    top = sorted((c for c, _ in colors), reverse=True)
    concentration = sum(top[:16]) / total
    kind = "lineart" if concentration >= 0.80 else "foto"
    return kind, gray


def downscale(img, max_px):
    if max(img.size) <= max_px:
        return img
    k = max_px / max(img.size)
    return img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.LANCZOS)


def encode_best(img, original=None, original_ext=None):
    """Elige el archivo MAS PEQUENO que no pierda contenido:
    - planos/esquemas/texto: WebP SIN perdida (lineas finas y cotas intactas)
    - fotos: WebP con perdida (calidad 80)
    - si el original del PDF ya es mas pequeno (y valido para ese tipo), se conserva."""
    img = flatten(img)
    kind, gray = classify(img)
    if gray and img.mode != "L":
        img = img.convert("L")
    img = downscale(img, LINEART_MAX_PX if kind == "lineart" else PHOTO_MAX_PX)
    buf = io.BytesIO()
    if kind == "lineart":
        img.save(buf, "WEBP", lossless=True, quality=100, method=4)
    else:
        img.save(buf, "WEBP", quality=WEBP_PHOTO_QUALITY, method=4)
    data, ext = buf.getvalue(), "webp"
    # el original solo gana si es menor y no degrada: jpeg para fotos, png para lineart
    if original and len(original) < len(data):
        if (kind == "foto" and original_ext in ("jpeg", "jpg")) or (kind == "lineart" and original_ext == "png"):
            data, ext = original, ("jpg" if original_ext == "jpeg" else original_ext)
    if ext == "webp":
        fmt = "webp sin pérdida" if kind == "lineart" else f"webp calidad {WEBP_PHOTO_QUALITY}"
    else:
        fmt = f"{ext} original del PDF (era más pequeño)"
    return data, ext, kind, fmt, img.size


STEP_NUMBER = re.compile(r"\d{1,2}[a-wyz]?")   # numero de paso en la esquina de su recuadro: "7", "4a"
STEP_MIN = 3                                   # recuadros numerados para que sea una hoja de pasos
STEP_CORNER = 30.0                             # distancia maxima del numero a la esquina (pt)
STEP_BOX_MIN = 60.0                            # lado minimo de un recuadro de paso (pt)
STEP_SIZE_RATIO = 0.88                         # un subpaso (4a) puede ir algo mas pequeno que el numero de paso


def sub_steps(cand, numbers, frame, main):
    """Subpaso sin recuadro propio (4b debajo de 4a): algunos PDF dibujan su marco a trozos.
    Ocupa desde su numero hasta el borde derecho del subpaso de encima y el fondo de la fila."""
    acc = list(cand)
    for raw, nr, size in numbers:
        if (raw[-1].isdigit() or size < STEP_SIZE_RATIO * main or not center_in(nr, frame)
                or any(center_in(nr, b) for _, b in acc)):
            continue
        above = [b for r, b in acc if r[:-1] == raw[:-1] and r[-1].isalpha()
                 and abs(b.x0 - nr.x0) <= STEP_CORNER and b.y1 <= nr.y0]
        if not above:
            continue
        up = max(above, key=lambda b: b.y1)
        row = [b.y1 for _, b in cand if b.y0 <= up.y0 + STEP_CORNER and b.y1 > nr.y1]
        acc.append((raw, pymupdf.Rect(up.x0, nr.y0 - 2, up.x1, max(row) if row else 2 * up.y1 - up.y0)))
    return acc


def split_step_boxes(figs, drawings, text_blocks):
    """Hoja de montaje: un dibujo grande con varios pasos, cada uno en un recuadro con su numero
    en la esquina de arriba a la izquierda. Ademas de la vista general sale una figura por paso
    (primero, para que se quede las etiquetas de su recuadro)."""
    numbers = []
    for b in text_blocks:
        for ln in b["lines"]:
            raw = "".join(s["text"] for s in ln["spans"]).strip()
            if STEP_NUMBER.fullmatch(raw):
                size = round(max(s["size"] for s in ln["spans"]), 1)
                numbers.append((raw, pymupdf.Rect(ln["bbox"]), size))
    if len(numbers) < STEP_MIN:
        return figs
    boxes = None
    steps, split = [], set()
    for f in figs:
        if f["kind"] != "vector":
            continue
        inside = [n for n in numbers if center_in(n[1], f["rect"])]
        if len(inside) < STEP_MIN:
            continue
        if boxes is None:   # los dibujos solo se recorren si alguna figura puede ser hoja de pasos
            boxes = [pymupdf.Rect(d["rect"]) for d in drawings
                     if d["rect"].width >= STEP_BOX_MIN and d["rect"].height >= STEP_BOX_MIN]
        zone = pymupdf.Rect(f["rect"].x0 - 2, f["rect"].y0 - 2, f["rect"].x1 + 2, f["rect"].y1 + 2)
        limit = f["rect"].get_area() * 0.8
        inner = [r for r in boxes if r.get_area() < limit and zone.contains(r)]
        found = {}
        for raw, nr, size in inside:
            corner = [r for r in inner if center_in(nr, r)
                      and abs(nr.x0 - r.x0) <= STEP_CORNER and abs(nr.y0 - r.y0) <= STEP_CORNER]
            if corner:
                box = min(corner, key=lambda r: r.get_area())
                key = tuple(round(v) for v in box)
                if key not in found or size > found[key][2]:   # en la esquina, el numero mas grande
                    found[key] = (raw, box, size)
        if len(found) < STEP_MIN:
            continue
        # los numeros de paso tienen todos el mismo tamano (el mas repetido); un recuadro dentro
        # de otro paso es un detalle de ese paso, no un paso
        main = Counter(s for _, _, s in found.values()).most_common(1)[0][0]
        cand = [(raw, box) for raw, box, s in found.values() if s >= STEP_SIZE_RATIO * main]
        cand = [(raw, box) for raw, box in cand
                if not any(o is not box and o.contains(box) for _, o in cand)]
        if len(cand) < STEP_MIN:
            continue
        # los pasos de una misma fila empiezan a la misma altura (el orden de lectura los
        # ordena por y: un punto de diferencia ponia el paso 2 antes que el 1)
        rows, top = [], None
        for raw, box in sorted(sub_steps(cand, numbers, f["rect"], main), key=lambda x: x[1].y0):
            if top is None or box.y0 - top > STEP_CORNER:
                top = box.y0
            rows.append((raw, pymupdf.Rect(box.x0, top, box.x1, box.y1)))
        for raw, box in sorted(rows, key=lambda x: (x[1].y0, x[1].x0)):
            steps.append(dict(f, rect=box, step=raw, labels=[], background=False, text_heavy=False))
        split.add(id(f))
    # la vista general ya no lleva OCR: su texto esta en los pasos
    return steps + [dict(f, steps_split=True) if id(f) in split else f for f in figs]


def figure_image(doc, page, fig, dpi):
    """Devuelve (PIL.Image, bytes_originales|None, ext_original|None, origen)."""
    r = fig["rect"]
    if fig["kind"] == "raster" and fig["xrefs"] and fig["xrefs"][0]:
        xref = fig["xrefs"][0]
        t = fig.get("transform") or (1, 0, 0, 1, 0, 0)
        plain = abs(t[1]) < 1e-6 and abs(t[2]) < 1e-6 and t[0] > 0 and t[3] > 0
        if plain:
            try:
                info = doc.extract_image(xref)
                pix = pymupdf.Pixmap(doc, xref)
                if info.get("smask"):
                    pix = pymupdf.Pixmap(pix, pymupdf.Pixmap(doc, info["smask"]))   # conserva transparencia
                if pix.colorspace and pix.colorspace.n not in (1, 3):
                    pix = pymupdf.Pixmap(pymupdf.csRGB, pix)                        # CMYK -> RGB
                img = Image.open(io.BytesIO(pix.tobytes("png")))
                img.load()
                orig = info["image"] if not info.get("smask") else None
                return img, orig, info.get("ext"), "original"
            except Exception:
                pass
    clip = pymupdf.Rect(r.x0 - 2, r.y0 - 2, r.x1 + 2, r.y1 + 2) & page.rect
    rdpi = max(dpi, VECTOR_RENDER_DPI) if fig["kind"] == "vector" else dpi
    pix = page.get_pixmap(clip=clip, dpi=rdpi, alpha=False)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    return img, None, None, "render"


def figure_job(img, orig, oext, ocr, want_ocr, native):
    """Trabajo de un hilo: codifica la figura y, si procede, lee su texto por OCR.
    Pillow (WebP) y Tesseract (proceso externo) trabajan en paralelo de verdad."""
    data, ext, kind, fmt, size = encode_best(img, orig, oext)
    words = []
    if want_ocr:
        oimg = flatten(img)
        if max(oimg.size) < 1000:
            oimg = oimg.resize((oimg.width * 2, oimg.height * 2), Image.LANCZOS)
        words = clean_figure_ocr([w for w in ocr.read(oimg, psm=11) if w["text"].lower() not in native])
    return {"data": data, "ext": ext, "kind_img": kind, "format": fmt, "px": list(size), "ocr_words": words}


# ----------------------------------------------------------------- tablas
def cell(s):
    if s is None:
        return ""
    return md_escape_text(" ".join(str(s).split("\n")).replace("|", "\\|").strip())


def _nearest(intervals, v):
    """Indice del intervalo (a, b) que contiene v o, si ninguno, el mas cercano.
    Si varios lo contienen (filas con celdas fusionadas en vertical), el mas estrecho."""
    best, bkey = None, None
    for i, iv in enumerate(intervals):
        if iv is None:
            continue
        a, b = iv
        d = 0 if a <= v <= b else min(abs(v - a), abs(v - b))
        key = (d, b - a)
        if bkey is None or key < bkey:
            best, bkey = i, key
    return best


def table_rows(page, tab, page_words=None):
    """Relee cada celda desde su zona del PDF: t.extract() puede perder
    espacios ("M4 x 16" -> "M4x16"), y eso altera medidas y codigos.
    NINGUNA palabra dentro de la tabla se pierde: si la rejilla detectada esta
    incompleta (ultima columna sin borde, cabecera fusionada, filas sin linea),
    la palabra va a la fila y columna que le corresponden por posicion."""
    try:
        tr = pymupdf.Rect(tab.bbox)
        if page_words is None:
            page_words = page.get_text("words")
        # cada PALABRA completa va a la celda que contiene su centro: asi no se
        # parten palabras que sobresalen del borde ("TANK" -> "TAN" + "NK")
        words = [w for w in page_words if center_in(pymupdf.Rect(w[:4]), tr)]
        grid = [list(row.cells) for row in tab.rows]
        if not grid:
            return tab.extract()
        ncol = max(len(r) for r in grid)
        for r in grid:
            r += [None] * (ncol - len(r))
        # ancho real de cada columna = su celda mas estrecha (las celdas fusionadas que
        # abarcan varias columnas, p. ej. una fila de titulo, harian creer que una columna
        # ocupa toda la tabla)
        col_x = []
        for ci in range(ncol):
            xs = [r[ci] for r in grid if r[ci]]
            c = min(xs, key=lambda c: c[2] - c[0]) if xs else None
            col_x.append((c[0], c[2]) if c else None)
        row_y = [(row.bbox[1], row.bbox[3]) for row in tab.rows]
        buckets = {}
        prev = None           # (palabra, celda) anterior en orden de lectura
        for w in sorted(words, key=lambda w: (w[5], w[6], w[7])):
            wr = pymupdf.Rect(w[:4])
            hit = next(((ri, ci) for ri, r in enumerate(grid) for ci, c in enumerate(r)
                        if c and center_in(wr, pymupdf.Rect(c))), None)
            if hit is None:   # fuera de toda celda detectada: se ubica por posicion
                ri = _nearest(row_y, (wr.y0 + wr.y1) / 2)
                ci = _nearest(col_x, (wr.x0 + wr.x1) / 2)
                hit = (ri or 0, ci or 0)
            # misma linea del PDF y separadas solo por un espacio normal: es una sola expresion
            # ("500 V") que el borde de una columna detectada no debe partir
            if prev and prev[1] != hit and (prev[0][5], prev[0][6]) == (w[5], w[6]):
                gap = w[0] - prev[0][2]
                if -1 <= gap < 0.5 * (w[3] - w[1]):
                    hit = prev[1]
                elif hit[0] != prev[1][0]:
                    # misma linea = misma linea base: nunca pueden ir a filas distintas
                    # ("WH: blanco" de una leyenda de colores no debe separarse de fila)
                    hit = (prev[1][0], hit[1])
            buckets.setdefault(hit, []).append(w)
            prev = (w, hit)
        # celda combinada que la rejilla parte en filas (hojas de calculo exportadas: sin lineas
        # entre filas): si un mismo parrafo del PDF continua en la fila siguiente de una columna,
        # es una sola celda. Se une en la primera; las demas quedan como fusionadas (None).
        # bloque del PDF -> columnas en que aparece, por fila: un bloque repartido en varias
        # columnas de la misma fila es una tabla/leyenda dentro de un bloque, no un parrafo
        row_block_cols = {}
        for (ri, ci), ws in buckets.items():
            for w in ws:
                row_block_cols.setdefault((ri, w[5]), set()).add(ci)
        merged = set()
        hlines = None         # rayas horizontales de la pagina, solo si hace falta mirarlas

        def raya_entre(ri, ci):
            """El PDF dibuja una raya entre la fila ri y la de encima, en la columna ci:
            entonces son celdas distintas aunque el texto sea un solo bloque del PDF."""
            nonlocal hlines
            if hlines is None:
                hlines = []
                for d in page.get_drawings():
                    if not d["items"] or d["items"][0][0] not in ("l", "re"):
                        continue  # curvas: el borde de un dibujo no es una raya de la tabla
                    q = d["rect"]
                    if q.height <= 2:
                        hlines.append(((q.y0 + q.y1) / 2, q.x0, q.x1))
                    else:     # recuadro de una celda: su borde de arriba y el de abajo
                        hlines += [(q.y0, q.x0, q.x1), (q.y1, q.x0, q.x1)]
            if not col_x[ci]:
                return False
            c = grid[ri][ci]
            y = c[1] if c else row_y[ri][0]
            x0, x1 = col_x[ci]
            return any(abs(hy - y) <= 2 and min(hx1, x1) - max(hx0, x0) >= 0.6 * (x1 - x0)
                       for hy, hx0, hx1 in hlines)

        for ci in range(ncol):
            anchor, prev_blocks = None, set()
            for ri in range(len(grid)):
                ws = buckets.get((ri, ci))
                if not ws:
                    anchor, prev_blocks = None, set()
                    continue
                blocks = {w[5] for w in ws}
                shared = blocks & prev_blocks
                if (anchor is not None and shared and all(row_block_cols[(ri, b)] == {ci} for b in shared)
                        and not raya_entre(ri, ci)):
                    buckets[(anchor, ci)].extend(buckets.pop((ri, ci)))
                    merged.add((ri, ci))
                else:
                    anchor = ri
                prev_blocks = blocks
        rows = []
        for ri, r in enumerate(grid):
            out = []
            for ci, c in enumerate(r):
                ws = sorted(buckets.get((ri, ci), []), key=lambda w: (w[5], w[6], w[7]))
                if (c is None and not ws) or (ri, ci) in merged:
                    out.append(None)          # celda fusionada con otra
                    continue
                lines, key = [], None
                for w in ws:
                    k = (w[5], w[6])
                    if k != key:
                        lines.append(w[4])
                        key = k
                    else:
                        lines[-1] += " " + w[4]
                out.append("\n".join(lines))
            rows.append(out)
        return rows
    except Exception:
        return tab.extract()


def _rows_and_score(page, tab, page_words=None):
    try:
        rows = table_rows(page, tab, page_words)
        return rows, sum(1 for r in rows for c in r if c)
    except Exception:
        return None, -1


def split_nested_tables(page, tables):
    """PyMuPDF a veces devuelve una "tabla" que CONTIENE otras: un falso agrupamiento de
    varias tablas (p. ej. dos columnas de tablas en un indice). Su texto saldria dos veces.
    Se quita la contenedora, se conservan las de dentro y se buscan tablas en las franjas
    que quedan libres (lo que no forme tabla sale como texto: nunca se pierde)."""
    inside = lambda i, o: i is not o and overlap_ratio(pymupdf.Rect(i.bbox), pymupdf.Rect(o.bbox)) > 0.9
    containers = [t for t in tables if any(inside(u, t) for u in tables)]
    if not containers:
        return tables
    kept = [t for t in tables if t not in containers]
    for c in containers:
        cr = pymupdf.Rect(c.bbox)
        inner = [pymupdf.Rect(u.bbox) for u in tables if inside(u, c)]
        ux0, ux1 = min(r.x0 for r in inner), max(r.x1 for r in inner)
        uy0, uy1 = min(r.y0 for r in inner), max(r.y1 for r in inner)
        strips = [pymupdf.Rect(cr.x0, cr.y0, ux0 - 1, cr.y1), pymupdf.Rect(ux1 + 1, cr.y0, cr.x1, cr.y1),
                  pymupdf.Rect(ux0, cr.y0, ux1, uy0 - 1), pymupdf.Rect(ux0, uy1 + 1, ux1, cr.y1)]
        for s in strips:
            if s.width < 40 or s.height < 20:
                continue
            # el analisis de maquetacion de PyMuPDF ignora el recorte: se desactiva y las
            # columnas se deducen del texto (estas tablas solo suelen tener lineas horizontales)
            found = []
            for kw in ({"use_layout": False}, {"use_layout": False, "vertical_strategy": "text"}):
                try:
                    found = [t for t in page.find_tables(clip=s, **kw).tables
                             if t.row_count >= 2 and t.col_count >= 2]
                except Exception:
                    found = []
                if found:
                    break
            for t in found:
                tr = pymupdf.Rect(t.bbox)
                if (t.row_count >= 2 and t.col_count >= 2
                        and not any(overlap_ratio(tr, pymupdf.Rect(k.bbox)) > 0.1 for k in kept)):
                    kept.append(t)
    return kept


RULE_MAX_H = 1.5      # pt: una "raya" es un trazo casi sin alto
RULE_MIN_W = 20       # pt: y con algo de largo
RULE_MAX_SEGS = 5000  # mas rayas que esto en una pagina: es un plano, no una tabla
RULE_SNAP = 2.0       # pt: dos rayas se tocan (union de columnas) si sus extremos estan a esta distancia
RULE_TABLE_GAP = 400  # pt: rayas mas separadas que esto son de tablas distintas (una fila de averias
                      # con foto puede medir 300 pt; un parrafo entre dos tablas ya las corta aparte)
RULE_PLAN_STROKE = 15 # pt: trazo de un plano (contorno, cota); las vinetas, flechas e iconos son menores
RULE_HIDDEN_GAP = 12  # pt: hueco vertical dentro de una celda que la parte en dos columnas


def _cluster(items, tol, key=lambda v: v):
    """Agrupa valores ya ordenados: uno entra en el grupo si esta a <= tol del ultimo."""
    groups = []
    for it in items:
        if groups and key(it) - key(groups[-1][-1]) <= tol:
            groups[-1].append(it)
        else:
            groups.append([it])
    return groups


def _hidden_column(ws):
    """Una celda con dos columnas de texto sin raya entre ellas (etiqueta | valor de una ficha
    tecnica): un hueco vertical que ninguna palabra cruza, con 2+ lineas a cada lado. No cuenta si
    a la izquierda solo hay marcadores cortos («1.», «•»): es una lista con sangria."""
    ws = sorted(ws, key=lambda w: w[0])
    right = [set() for _ in ws] + [set()]  # lineas de las palabras desde i hasta el final
    for i in range(len(ws) - 1, -1, -1):
        right[i] = right[i + 1] | {round(ws[i][3])}
    edge, left, texto = float("-inf"), set(), False
    for i, w in enumerate(ws):
        if (i and texto and w[0] - edge >= RULE_HIDDEN_GAP and len(left) >= 2 and len(right[i]) >= 2):
            return True
        edge = max(edge, w[2])
        left.add(round(w[3]))
        texto = texto or len(w[4]) > 3
    return False


class _RuledTable:
    """Tabla hecha con ruled_tables: misma forma que las de find_tables (bbox, rows[].cells, extract)."""
    def __init__(self, bbox, grid):
        self.bbox = bbox
        self._grid = grid  # [[(bbox_celda, texto), ...], ...]
        self.rows = [SimpleNamespace(cells=[c for c, _ in r]) for r in grid]
        self.row_count, self.col_count = len(grid), len(grid[0])

    def extract(self):
        return [[t for _, t in r] for r in self._grid]


def _rule_segments(page):
    """Rayas horizontales (x0, x1, y). Un trazado puede llevar varias lineas: se toman una a una."""
    segs = []
    for d in page.get_drawings():
        parts = []
        for it in d.get("items") or ():
            if it[0] == "l" and len(it) >= 3:
                (a, b) = it[1], it[2]
                parts.append((min(a.x, b.x), max(a.x, b.x), min(a.y, b.y), max(a.y, b.y)))
            elif it[0] == "re" and len(it) >= 2:
                q = it[1]
                parts.append((q.x0, q.x1, q.y0, q.y1))
        if not parts:
            r = d["rect"]
            parts = [(r.x0, r.x1, r.y0, r.y1)]
        segs += [(x0, x1, (y0 + y1) / 2) for x0, x1, y0, y1 in parts
                 if y1 - y0 <= RULE_MAX_H and x1 - x0 >= RULE_MIN_W]
    return segs


def near(v, cs):
    """v esta a RULE_SNAP de alguno de los valores cs."""
    return any(abs(v - c) <= RULE_SNAP for c in cs)


def _rule_groups(segs):
    """Reparte las rayas en tablas. Cada renglon de rayas se parte en tramos seguidos (rayas que se
    tocan); un tramo sigue una tabla si esta a menos de RULE_TABLE_GAP de su ultimo renglon y ocupa
    su mismo ancho, o si es una fila parcial que empieza y acaba en columnas de esa tabla (una celda
    de la izquierda que abarca varias filas). Asi dos tablas lado a lado, una en cada columna de la
    pagina, no se mezclan."""
    tramos = []
    for fila in _cluster(sorted(segs, key=lambda s: s[2]), 1, key=lambda s: s[2]):
        cur = []
        for sg in sorted(fila):
            if cur and sg[0] > max(x[1] for x in cur) + RULE_SNAP:
                tramos.append(cur)
                cur = []
            cur.append(sg)
        tramos.append(cur)
    tramos.sort(key=lambda t: t[0][2])
    groups = []          # [rayas, x0, x1, bordes, y_ultimo]
    for t in tramos:
        tx0, tx1, ty = min(x[0] for x in t), max(x[1] for x in t), t[0][2]
        for g in reversed(groups):
            if ty - g[4] > RULE_TABLE_GAP:
                continue
            same = abs(tx0 - g[1]) <= RULE_SNAP and abs(tx1 - g[2]) <= RULE_SNAP
            part = g[1] - RULE_SNAP <= tx0 and tx1 <= g[2] + RULE_SNAP and near(tx0, g[3]) and near(tx1, g[3])
            if same or part:
                g[0].extend(t)
                g[3] |= {x[0] for x in t} | {x[1] for x in t}
                g[4] = ty
                break
        else:
            groups.append([list(t), tx0, tx1, {x[0] for x in t} | {x[1] for x in t}, ty])
    return [g[0] for g in groups]


def _open_bottom(page, page_words, y, x0, x1, inner, segs, solo_cabecera=False):
    """Una tabla que sigue en la pagina siguiente no lleva raya de cierre: las lineas de texto
    pegadas debajo de su ultima raya que respetan sus columnas (ninguna palabra cruza un corte) y
    llegan sin hueco hasta el pie son su ultima fila. Si solo la cabecera lleva rayas
    (solo_cabecera), el cuerpo acaba en el primer hueco o en la raya siguiente. Devuelve [y_final] o []."""
    if not inner:
        return []
    pie = page.rect.height * (1 - MARGIN_RATIO)
    if solo_cabecera:
        pie = min([s[2] for s in segs if y < s[2] < pie and s[0] < x1 and s[1] > x0], default=pie)
    lineas = _cluster(sorted((w for w in page_words if x0 <= (w[0] + w[2]) / 2 <= x1
                              and y < (w[1] + w[3]) / 2 < pie), key=lambda w: w[3]), 2, key=lambda w: w[3])
    if not lineas or any(y < s[2] < pie and s[0] < x1 and s[1] > x0 for s in segs):
        return []
    fin, alto = y, 0
    for ln in lineas:
        top, bot = min(w[1] for w in ln), max(w[3] for w in ln)
        alto = max(alto, bot - top)
        cruza = any(w[0] < c - RULE_SNAP and w[2] > c + RULE_SNAP for c in inner for w in ln)
        if top - fin > max(6, alto * 0.8) or cruza:   # hueco o parrafo: ya no es de la tabla
            return [fin + 1] if solo_cabecera and fin > y else []
        fin = bot
    # sin rayas debajo, la ultima fila tiene que llegar al pie (si no, es una nota bajo la tabla)
    if not solo_cabecera and pie - fin > max(12, 2 * alto):
        return []
    return [fin + 1]


def _joints(fila):
    """x donde una raya acaba y otra empieza a la misma altura."""
    starts = sorted(s[0] for s in fila)
    out = []
    for s in fila:
        k = bisect.bisect_left(starts, s[1] - RULE_SNAP)
        if k < len(starts) and starts[k] <= s[1] + RULE_SNAP:
            out.append((s[1] + starts[k]) / 2)
    return out


def _cell_text(ws):
    lines = _cluster(sorted(ws, key=lambda w: w[3]), 2, key=lambda w: w[3])
    return "\n".join(" ".join(w[4] for w in sorted(l, key=lambda w: w[0])) for l in lines)


def ruled_tables(page, page_words, taken=()):
    """Tablas dibujadas solo con rayas horizontales (tabla de averias de muchos manuales).
    No hay lineas verticales: cada raya va partida justo donde empieza la columna siguiente, y
    esas UNIONES dan las columnas. Las rayas dan las filas; las rayas enteras de arriba y abajo
    tambien cuentan. Cada columna usa solo las rayas que la cruzan: una celda de la izquierda
    que abarca varias filas de la derecha va entera a su primera fila (aunque este centrada).
    Un separador de pagina es una raya entera, sin uniones: nunca forma tabla. Una franja con
    texto que cruza una columna (un parrafo entre dos tablas) corta la tabla en dos.
    Hacen falta 3 rayas (2 filas) y 2 filas con texto en 2 columnas. Las celdas pueden tener
    parrafos largos: aqui no se aplica el limite de palabras por celda, porque las uniones ya
    prueban que es una tabla."""
    segs = _rule_segments(page)
    if not 3 <= len(segs) <= RULE_MAX_SEGS:
        return []
    taken = [pymupdf.Rect(t.bbox) for t in taken]
    out = []
    drawings = page.get_drawings()
    marks = [d["rect"] for d in drawings if d["rect"].height > RULE_MAX_H
             and max(d["rect"].width, d["rect"].height) <= SMALL_MARK_MAX]
    # trazos que cuentan para el freno de planos: ni las casillas pequenas de una leyenda (numeros
    # sobre fondo de color) ni los de una foto enmarcada que cabe en una fila de la tabla
    fotos = [pymupdf.Rect(d["rect"]) for d in drawings if _first_op(d) == "re"
             and min(d["rect"].width, d["rect"].height) >= MIN_VECTOR_SIDE]
    strokes = [pymupdf.Rect(d["rect"]) for d in drawings if d["rect"].height > RULE_MAX_H
               and max(d["rect"].width, d["rect"].height) > RULE_PLAN_STROKE
               and not (_first_op(d) == "re" and max(d["rect"].width, d["rect"].height) <= 25)]

    def plano(t, ry):
        caja = pymupdf.Rect(t.bbox)
        en_fila = [f for f in fotos if any(a - 1 <= f.y0 and f.y1 <= b + 1 for a, b in zip(ry, ry[1:]))]
        return sum(1 for r in strokes if center_in(r, caja)
                   and not any(center_in(r, f) for f in en_fila)) > max(10, len(ry))

    for g in _rule_groups(segs):
        filas = _cluster(g, 1, key=lambda s: s[2])
        cuts = [sum(c) / len(c) for c in _cluster(sorted(x for f in filas for x in _joints(f)), RULE_SNAP)
                if len(c) >= 2]
        touch = [s for s in g if near(s[0], cuts) or near(s[1], cuts)]
        if not touch:
            continue
        x0, x1 = min(s[0] for s in touch), max(s[1] for s in touch)
        keep = [s for s in g if s in touch or (s[0] <= x0 + RULE_SNAP and s[1] >= x1 - RULE_SNAP)]
        ys = [f[0][2] for f in _cluster(keep, 1, key=lambda s: s[2])]
        # rayas a menos de 3 pt (raya doble, cables de un dibujo) son una sola: ninguna fila es tan fina
        ys = [y for i, y in enumerate(ys) if i == 0 or y - ys[i - 1] >= 3]
        inner = [c for c in cuts if x0 + RULE_SNAP < c < x1 - RULE_SNAP]
        ys = ys + _open_bottom(page, page_words, ys[-1], x0, x1, inner, segs, len(ys) == 2)
        words = [w for w in page_words if x0 <= (w[0] + w[2]) / 2 <= x1 and ys[0] <= (w[1] + w[3]) / 2 <= ys[-1]]
        # una franja con texto que cruza un corte no es fila de tabla: corta la tabla ahi
        runs, cur = [], [ys[0]]
        for ya, yb in zip(ys, ys[1:]):
            if any(w[0] < c - RULE_SNAP and w[2] > c + RULE_SNAP for c in inner
                   for w in words if ya <= (w[1] + w[3]) / 2 <= yb):
                runs.append(cur)
                cur = [yb]
            else:
                cur.append(yb)
        runs.append(cur)
        for ry in runs:
            t = _ruled_grid(ry, keep, inner, x0, x1, words, marks)
            # dentro de un plano (lineas de cota partidas y cifras) hay muchos mas trazos grandes que
            # rayas. Si la tabla empieza o acaba pegada a un dibujo (la raya de abajo de un panel),
            # se prueba quitando esas filas del borde antes de descartarla
            # (como mucho una fila de cada borde: recortar mas acabaria cuadrando un plano entero)
            if t and plano(t, ry) and len(ry) > 3:
                for borde in (ry[1:], ry[:-1]):
                    otra = _ruled_grid(borde, keep, inner, x0, x1, words, marks)
                    if otra and not plano(otra, borde):
                        ry, t = borde, otra
                        break
            if t and plano(t, ry):
                continue
            if t and not any(overlap_ratio(pymupdf.Rect(t.bbox), k) > 0.1 or overlap_ratio(k, pymupdf.Rect(t.bbox)) > 0.1
                             for k in taken):
                out.append(t)
                taken.append(pymupdf.Rect(t.bbox))
    return out


def _ruled_grid(ys, keep, inner, x0, x1, words, marks=()):
    """Rejilla de una tabla de rayas (ver ruled_tables), o None si en la duda no es tabla."""
    if len(ys) < 3:
        return None
    # columnas: solo los cortes que de verdad parten rayas de esta tabla
    rayas = [s for s in keep if ys[0] - 1 <= s[2] <= ys[-1] + 1]
    cols = [x0] + [c for c in inner if sum(1 for s in rayas if abs(s[1] - c) <= RULE_SNAP) >= 2] + [x1]
    if len(cols) < 3:
        return None
    grid = [[[(ca, ya, cb, yb), []] for ca, cb in zip(cols, cols[1:])] for ya, yb in zip(ys, ys[1:])]
    for ci, (ca, cb) in enumerate(zip(cols, cols[1:])):
        # filas de esta columna: las rayas que la cruzan; cada palabra va a la primera fila de su celda
        propias = [i for i, y in enumerate(ys) if any(abs(s[2] - y) <= 1 and s[0] <= ca + RULE_SNAP
                                                     and s[1] >= cb - RULE_SNAP for s in rayas)]
        for w in words:
            cy = (w[1] + w[3]) / 2
            if ca <= (w[0] + w[2]) / 2 <= cb and ys[0] <= cy <= ys[-1]:
                k = max((i for i in propias if ys[i] <= cy), default=None)
                if k is not None and k < len(grid):
                    grid[k][ci][1].append(w)
    if any(_hidden_column(ws) for r in grid for _, ws in r):
        return None
    grid = [[(bb, _cell_text(ws)) for bb, ws in r] for r in grid]
    # En la duda, no es tabla y sale como texto (como antes): rejilla casi vacia (plano con cotas).
    # Hace falta texto en la mitad de las celdas, en cada columna en 2+ filas, y 2+ filas con
    # texto en 2+ columnas.
    # una celda sin texto pero con un dibujo pequeno (numero de leyenda o simbolo dibujado) cuenta
    # como llena: en muchas leyendas la primera columna son numeros o iconos dibujados
    filled = [[bool(t) or any(bb[0] <= (m.x0 + m.x1) / 2 <= bb[2] and bb[1] <= (m.y0 + m.y1) / 2 <= bb[3]
                              for m in marks) for bb, t in r] for r in grid]
    if (sum(map(sum, filled)) * 2 < len(grid) * len(grid[0])
            or any(sum(r[c] for r in filled) < 2 for c in range(len(grid[0])))
            or sum(1 for r in filled if sum(r) >= 2) < 2):
        return None
    return _RuledTable((x0, ys[0], x1, ys[-1]), grid)


def find_tables_best(page, page_words=None):
    """Detecta tablas con la rejilla normal y con una fina; para cada tabla se
    queda con la version que separa mas celdas (evita filas fusionadas, que
    mezclan p. ej. la cantidad de una pieza con la de otra).
    Devuelve [(tabla, filas)]: las filas ya leidas no se vuelven a leer."""
    base = [t for t in page.find_tables().tables if t.row_count >= 2 and t.col_count >= 2]
    if page_words is None:
        page_words = page.get_text("words")
    if not base:
        return [(t, t.extract()) for t in ruled_tables(page, page_words)]
    base = split_nested_tables(page, base)
    try:
        fine = [t for t in page.find_tables(snap_tolerance=1, join_tolerance=1).tables
                if t.row_count >= 2 and t.col_count >= 2]
    except Exception:
        fine = []
    out = []
    for t in base:
        r = pymupdf.Rect(t.bbox)
        best = (t, *_rows_and_score(page, t, page_words))
        for u in fine:
            ur = pymupdf.Rect(u.bbox)
            if overlap_ratio(ur, r) > 0.8 and overlap_ratio(r, ur) > 0.8:
                cand = (u, *_rows_and_score(page, u, page_words))
                if cand[2] > best[2]:
                    best = cand
        tab, rows, _ = best
        out.append((tab, rows if rows is not None else tab.extract()))
    out += [(t, t.extract()) for t in ruled_tables(page, page_words, [t for t, _ in out])]
    return out


def page_tables(page, page_words=None):
    """Tablas de una pagina como datos simples (se pueden pasar entre procesos)."""
    res = []
    for t, rows in find_tables_best(page, page_words):
        try:
            cells = [[None if c is None else tuple(c) for c in r.cells] for r in t.rows]
        except Exception:
            cells = None
        res.append({"bbox": tuple(t.bbox), "rows": [list(r) for r in rows], "cells": cells})
    return res
# Nota: la deteccion de tablas NO se reparte entre procesos. Medido con un manual de
# 368 paginas en un i5 de 10 nucleos: con 2 procesos solo gana un 15 % y con 8 tarda MAS
# que en serie (las paginas con 100.000 trazos saturan memoria). En serie es lo mas fiable.


def vector_items_inside(drawings, rect):
    return sum(len(d["items"]) for d in drawings if overlap_ratio(pymupdf.Rect(d["rect"]), rect) > 0.8)


def reading_order(blocks, por_grupos=False):
    """Orden de lectura por columnas (corte XY). Antes se ordenaba por filas (y, x) y en una
    pagina a 3 columnas (avisos de seguridad en 20 idiomas) mezclaba un idioma con otro.
    - Primero se intenta separar en COLUMNAS, pero solo si cada columna tiene texto de verdad
      (>= COL_MIN_CHARS): asi los numeros de paso de IKEA no se separan de su dibujo.
    - Si no, en FRANJAS horizontales sin solape, y cada una se vuelve a analizar.
    - Si no se puede cortar, el orden de siempre: filas (y, x).
    `por_grupos`: al cortar en franjas, las seguidas que juntas forman columnas se leen columna a
    columna (titulo, texto y aviso de cada una), no franja a franja."""
    def chars(group):
        return sum(len(b.get("raw", "")) for b in group if b["kind"] in ("text", "head"))

    def split(items, axis):
        lo, hi = ("x0", "x1") if axis == "x" else ("y0", "y1")
        gap = COL_GAP if axis == "x" else 0.5
        items = sorted(items, key=lambda b: getattr(b["rect"], lo))
        groups, cur, edge = [], [items[0]], getattr(items[0]["rect"], hi)
        for b in items[1:]:
            if getattr(b["rect"], lo) >= edge + gap:
                groups.append(cur)
                cur = []
            cur.append(b)
            edge = max(edge, getattr(b["rect"], hi))
        groups.append(cur)
        return groups

    def cut(items, depth=0):
        if len(items) <= 1 or depth > 30:
            return sorted(items, key=lambda x: (round(x["rect"].y0 / 3), x["rect"].x0))
        cols = split(items, "x")
        if len(cols) > 1 and all(chars(c) >= COL_MIN_CHARS for c in cols):
            return [b for c in cols for b in cut(c, depth + 1)]
        rows = split(items, "y")
        if por_grupos and len(rows) > 2:
            # franjas seguidas de "nombre  dato", de una linea cada uno: una lista, no dos columnas
            # (dos puntos o dos numeros de una leyenda, uno al lado del otro, si son columnas)
            pair = [len(r) > 1 and all(b["kind"] == "text" and len(b.get("raws") or []) == 1 for b in r)
                    and not all(re.match(r"\s*(?:\d+\b|[^\w\s])", b["raw"]) for b in r) for r in rows]
            listed = [p and (pair[k - 1:k] == [True] or pair[k + 1:k + 2] == [True]) for k, p in enumerate(pair)]
            out, i = [], 0
            while i < len(rows):
                for j in range(next((k for k in range(i, len(rows)) if listed[k]), len(rows)), i + 1, -1):
                    cols = split([b for r in rows[i:j] for b in r], "x")
                    if len(cols) > 1 and all(chars(c) >= COL_MIN_CHARS / 2 for c in cols):
                        out += [b for c in cols for b in cut(c, depth + 1)]
                        i = j
                        break
                else:
                    out += cut(rows[i], depth + 1)
                    i += 1
            return out
        if len(rows) > 1:
            return [b for r in rows for b in cut(r, depth + 1)]
        return sorted(items, key=lambda x: (round(x["rect"].y0 / 3), x["rect"].x0))

    # banda de titulos de la hoja (capitulo a la izquierda, apartado a la derecha) sobre las
    # columnas: menos titulos que columnas, asi que no son los titulos de cada una
    rows = split(blocks, "y") if len(blocks) > 1 else []
    if len(rows) > 1 and len(rows[0]) > 1 and all(b["kind"] == "head" for b in rows[0]):
        rest = [b for r in rows[1:] for b in r]
        cols = split(rest, "x")
        height = max(b["rect"].height for b in rows[0])
        if (len(cols) > len(rows[0]) and all(chars(c) >= COL_MIN_CHARS for c in cols)
                and min(b["rect"].y0 for b in rest) - max(b["rect"].y1 for b in rows[0]) >= height):
            return sorted(rows[0], key=lambda b: b["rect"].x0) + cut(rest)
    return cut(blocks)


def loose_titles(blocks):
    """Titulos a los que no sigue el texto que tienen justo debajo, en su misma columna."""
    out, texts = 0, [b for b in blocks if b["kind"] in ("text", "head")]
    for i, b in enumerate(texts):
        if b["kind"] != "head":
            continue
        r = b["rect"]
        below = [o for o in texts if o is not b and 0 <= o["rect"].y0 - r.y1 + 1 <= 3 * r.height
                 and min(r.x1, o["rect"].x1) - max(r.x0, o["rect"].x0) >= 0.5 * r.width]
        if below and (i + 1 == len(texts) or texts[i + 1] is not min(below, key=lambda o: o["rect"].y0)):
            out += 1
    return out


def continuation_pairs(text_blocks, pr, furniture_constant, tables_rects, figs):
    """Pares (ultima palabra de una linea, primera de la linea que va JUSTO debajo en la misma
    columna). En la salida deben seguir juntos: si no, el orden de lectura ha mezclado el texto
    (leyenda a dos columnas, trozo de parrafo descolocado). Solo cuenta si hay un unico candidato
    debajo: con dos (p. ej. dos columnas bajo un titulo ancho) no se adivina."""
    lines = []
    for b in text_blocks:
        for ln in b["lines"]:
            raw = "".join(s["text"] for s in ln["spans"]).strip()
            ws = words_of(raw)
            if not ws:
                continue
            lr = pymupdf.Rect(ln["bbox"])
            in_margin = lr.y1 < pr.height * MARGIN_RATIO or lr.y0 > pr.height * (1 - MARGIN_RATIO)
            if in_margin and (is_page_number(raw) or norm_furniture(raw) in furniture_constant):
                continue
            if any(center_in(lr, t) for t in tables_rects) or any(center_in(lr, f["rect"]) for f in figs):
                continue
            lines.append((lr, ws))
    if not lines:
        return []
    # busqueda por ventana vertical (bisect): una pagina de plano con miles de textos no se
    # compara todo con todo
    by_y = sorted(lines, key=lambda t: t[0].y0)
    ys = [t[0].y0 for t in by_y]
    hmax = max(t[0].height for t in lines)

    def window(lo, hi):
        return by_y[bisect.bisect_left(ys, lo):bisect.bisect_right(ys, hi)]

    def same_row(p, q):
        h = max(min(p.height, q.height), 0.1)
        return abs((p.y0 + p.y1) - (q.y0 + q.y1)) / 2 <= 0.3 * h

    def neighbour(r, side):
        """Otro trozo en la misma fila, pegado por la izquierda o la derecha (indice: el numero
        de apartado y su titulo). Entonces la linea no sigue debajo, sigue al lado."""
        h = max(r.height, 0.1)
        for q, _ in window(r.y0 - hmax, r.y0 + hmax):
            if q is r or not same_row(q, r):
                continue
            gap = (q.x0 - r.x1) if side == "dcha" else (r.x0 - q.x1)
            if -1 <= gap <= 3 * h:
                return True
        return False

    out = []
    for a, wa in lines:
        h = max(a.height, 0.1)
        below = [(b, wb) for b, wb in window(a.y1 - 0.5 * h, a.y1 + 0.6 * h)
                 if b.y0 > a.y0 + 0.5 * h and -0.5 * h <= b.y0 - a.y1 <= 0.6 * h
                 and a.x0 - 2 <= b.x0 < a.x1 and abs(b.height - h) <= 0.35 * h]
        if len(below) != 1 or neighbour(a, "dcha") or neighbour(below[0][0], "izq"):
            continue
        wb = below[0][1]
        # si debajo empieza otro elemento numerado, solo es continuacion si es el numero siguiente
        # (en una leyenda por filas, debajo del 1 esta el 3 y lo que sigue al 1 es el 2)
        nb = ITEM_NUMBER.match(wb[0])
        if nb:
            na = ITEM_NUMBER.match(wa[0])
            if not na or int(nb.group(1)) != int(na.group(1)) + 1:
                continue
        out.append((wa[-1], wb[0]))
    return out


def item_numbers(plain):
    """Numeros de los elementos de lista ("3. Texto", "- 3) Texto") en el orden en que quedan
    escritos, sin contar las filas de tablas."""
    out = []
    for ln in plain.split("\n"):
        s = ln.strip()
        if s.startswith("|"):
            continue
        m = re.match(r"^(?:-\s+)?(\d{1,3})[.)]\s", s)
        if m:
            out.append(int(m.group(1)))
    return out


def list_drops(seq):
    """Veces que una lista numerada baja sin volver a empezar en 0/1 y el numero al que baja
    continua un elemento anterior que aun no tenia siguiente (1, 4, 2: el 2 sigue al 1). Asi un
    titulo numerado entre dos listas ("26. ...", "3. Apartado", "1. ...") no cuenta como desorden."""
    drops, last = 0, {}
    for i, y in enumerate(seq):
        if i and y < seq[i - 1] and y > 1 and (y - 1) in last and last[y - 1] > last.get(y, -1):
            drops += 1
        last[y] = i
    return drops


def expandir_guiones(tokens, guiones):
    """Vuelve a partir las palabras unidas por guionado ("reparaciones" -> "repara-", "ciones")
    para comparar con los pares de palabras del PDF, que las tiene cortadas."""
    pend = {}
    for a, c, junta in guiones:
        pend.setdefault(junta, []).append((a, c))
    out = []
    for t in tokens:
        out += pend[t].pop(0) if pend.get(t) else (t,)
    return out


def order_score(blocks, cont_pairs, guiones=()):
    """Desorden de un orden de bloques, medido como en la validacion: lineas que deberian seguir
    juntas y no lo hacen + listas numeradas que bajan (1, 10, 2, 11...)."""
    flat, nums = [], []
    for b in blocks:
        if b["kind"] in ("text", "head"):
            flat += words_of(b["raw"])
            nums += item_numbers(md_plain("\n".join(b["md"])))
        else:
            flat.append("\0")            # tabla o figura en medio: corta la continuidad
    flat = expandir_guiones(flat, guiones)
    have = Counter(zip(flat, flat[1:]))
    return sum(max(0, n - have[p]) for p, n in Counter(cont_pairs).items()) + list_drops(nums)


def stream_positions(pdfium_doc, index):
    """Centros de las letras en el orden en que el PDF las escribe (flujo de contenido), en
    coordenadas de la pagina tal como se ve (girada, origen arriba-izquierda de la CropBox).
    None si no se puede."""
    try:
        import ctypes
        import pypdfium2.raw as pdfium_raw
        pg = pdfium_doc[index]
        w, h = pg.get_size()
        k = 100              # FPDF_PageToDevice da enteros: se trabaja en centesimas de punto

        def dev(px, py):
            dx, dy = ctypes.c_int(), ctypes.c_int()
            pdfium_raw.FPDF_PageToDevice(pg.raw, 0, 0, round(w * k), round(h * k), 0, px, py,
                                         ctypes.byref(dx), ctypes.byref(dy))
            return dx.value / k, dy.value / k
        # la transformacion (giro /Rotate + CropBox) es afin: basta con tres puntos
        o, ex, ey = dev(0, 0), dev(1000, 0), dev(0, 1000)
        a, b = (ex[0] - o[0]) / 1000, (ex[1] - o[1]) / 1000
        c, e = (ey[0] - o[0]) / 1000, (ey[1] - o[1]) / 1000
        tp = pg.get_textpage()
        pts = []
        for i in range(tp.count_chars()):
            left, bottom, right, top = tp.get_charbox(i)
            if right > left and top > bottom:
                cx, cy = (left + right) / 2, (bottom + top) / 2
                pts.append((o[0] + a * cx + c * cy, o[1] + b * cx + e * cy))
        return pts
    except Exception:
        return None


def stream_order(blocks, pts):
    """Los mismos bloques en el orden del PDF: cada uno en la posicion de su primera letra.
    Figuras y bloques sin letras siguen al bloque que tenian delante."""
    keys = [None] * len(blocks)
    pend = [i for i, b in enumerate(blocks) if b["kind"] in ("text", "head", "table")]
    for n, (cx, cy) in enumerate(pts):
        hit = [i for i in pend if blocks[i]["rect"].x0 - 1 <= cx <= blocks[i]["rect"].x1 + 1
               and blocks[i]["rect"].y0 - 1 <= cy <= blocks[i]["rect"].y1 + 1]
        if hit:
            for i in hit:
                keys[i] = n
            pend = [i for i in pend if keys[i] is None]
            if not pend:
                break
    last = -1
    for i, k in enumerate(keys):
        if k is None:
            keys[i] = last
        last = keys[i]
    return [blocks[i] for i in sorted(range(len(blocks)), key=lambda i: (keys[i], i))]


def table_markdown(rows):
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [list(r) + [""] * (width - len(r)) for r in rows]
    head = [cell(c) for c in rows[0]]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * width]
    for r in rows[1:]:
        lines.append("| " + " | ".join(cell(c) for c in r) + " |")
    return "\n".join(lines)


# ----------------------------------------------------------------- conversion
def convert(pdf_path: Path, out_root: Path, dpi: int, completo: bool, ocr: "OCR"):
    ocr_stats = {"pages": [], "figures": 0, "cells": 0}
    warnings = list(ocr.avisos_inicio)   # los de preparar el OCR salen en el informe de cada documento
    ocr.warnings = warnings              # avisos del OCR van al informe de este documento
    doc = pymupdf.open(pdf_path)
    if doc.needs_pass:
        raise SystemExit(f"'{pdf_path.name}' esta protegido con contrasena.")
    # carpeta = nombre original del PDF (solo se sustituyen caracteres prohibidos en Windows)
    slug = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", pdf_path.stem).rstrip(" .") or "documento"
    out = out_root / slug
    for sub in ("pages", "images", "tables"):
        (out / sub).mkdir(parents=True, exist_ok=True)
        for old in (out / sub).glob("*"):
            old.unlink()
    (out / "avisos.md").unlink(missing_ok=True)      # se vuelve a crear solo si hay avisos

    body_size, furniture_keys, furniture_constant, symbol_fonts = analyze_document(doc)
    symbols = {}             # (fuente, glifo) -> {"count", "page", "bbox"} para la leyenda
    all_callouts = []        # avisos (recuadros de color y escritos), en orden de lectura
    running_by_page = {}     # pno -> cabeceras/pies que cambian (seccion, n.º de prompt...)
    furniture_seen = {}
    heading_sizes = set()
    pages_data = []
    hashes = {}
    items = []          # manifest de elementos no textuales
    headings = []
    validation = []
    npages = len(doc)
    pad = max(3, len(str(npages)))
    stream_pages = []        # paginas ordenadas segun el orden en que el PDF escribe el texto
    try:                     # PDFium da ese orden con la posicion de cada letra
        import pypdfium2
        pdfium_doc = pypdfium2.PdfDocument(str(pdf_path))
    except Exception:
        pdfium_doc = None

    # ------- primera pasada: recoge bloques por pagina
    for pno, page in enumerate(doc, start=1):
        pr = page.rect
        d = page.get_text("dict", sort=True)
        text_blocks = [b for b in d["blocks"] if b["type"] == 0]
        page_words = page.get_text("words")
        # glifos de fuentes de pictogramas: se marcan ⟦p⟧ tambien en las tablas
        sym_rects = []
        for b in text_blocks:
            for ln in b["lines"]:
                for s in ln["spans"]:
                    if s["font"] in symbol_fonts and s["text"].strip():
                        sym_rects.append((pymupdf.Rect(s["bbox"]), s["font"]))
        words_marked = page_words
        if sym_rects:
            words_marked = []
            for w in page_words:
                wr = pymupdf.Rect(w[:4])
                font = next((f for r, f in sym_rects if center_in(wr, r)), None)
                if font is None:
                    words_marked.append(w)
                    continue
                e = symbols.setdefault((font, w[4]), {"count": 0, "page": pno, "bbox": tuple(wr)})
                e["count"] += 1
                words_marked.append(w[:4] + (mark_symbol(w[4]),) + tuple(w[5:]))

        try:
            tabs = page_tables(page, words_marked)
        except Exception as e:
            tabs = []
            warnings.append(f"p{pno}: fallo detectando tablas ({e})")
        tables_rects = [pymupdf.Rect(t["bbox"]) for t in tabs]

        try:
            page_drawings = page.get_drawings()
        except Exception:
            page_drawings = []
        # recuadros de aviso cuyo nivel solo lo dice el color del icono
        callouts, plain_boxes = [], []
        try:
            cands = find_callouts(page, page_drawings, page_words, tables_rects)
            if cands:
                image_rects = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
                for c in cands:
                    c["color"] = callout_color(page, c, image_rects, page_drawings)
                    if c["color"]:
                        callouts.append(c)
                    else:
                        plain_boxes.append(c)
        except Exception as e:
            warnings.append(f"p{pno}: fallo detectando recuadros de aviso ({e})")
            callouts, plain_boxes = [], []
        fig_drawings = ([d for d in page_drawings if not any(is_callout_part(d, c) for c in callouts)]
                        if callouts else page_drawings)
        figs = collect_figures(page, tables_rects, dpi, warnings, pno, fig_drawings,
                               skip_zones=[c["zone"] for c in callouts])
        figs = split_step_boxes(figs, fig_drawings, text_blocks)
        # un dibujo que se mete por arriba en una tabla (un icono de la primera fila pegado al
        # dibujo) acaba donde empieza la tabla: la fila ya sale en la tabla y en su imagen
        for f in figs:
            for t in tables_rects:
                r = f["rect"]
                if (f["kind"] == "vector" and r.y0 < t.y0 < r.y1 <= t.y1
                        and min(r.x1, t.x1) - max(r.x0, t.x0) >= 0.9 * r.width and t.y0 - r.y0 >= MIN_VECTOR_SIDE):
                    f["rect"] = pymupdf.Rect(r.x0, r.y0, r.x1, t.y0)
        # un fondo de pagina o un dibujo con mucho texto no se quedan el texto como etiquetas
        fig_label_zones = [f for f in figs if not f["background"] and not f["text_heavy"]]
        for f in figs:
            f["labels"] = []

        page_chars = sum(len(s["text"].strip()) for b in text_blocks for ln in b["lines"] for s in ln["spans"])
        img_area = sum(f["rect"].get_area() for f in figs if f["kind"] == "raster")
        scanned = page_chars < 10 and img_area > pr.get_area() * 0.3

        blocks = []
        out_words = []
        running = []
        guiones = []             # palabras cortadas con guion que el .md escribe unidas
        for b in text_blocks:
            kept_md, kept_raw, kept_rect, sizes, all_bold = [], [], [], [], True
            # una linea corta que cierra un parrafo no es una llamada del dibujo
            n_lines = sum(1 for ln in b["lines"] if any(s["text"].strip() for s in ln["spans"]))
            for ln in b["lines"]:
                md, raw = line_text(ln, symbol_fonts=symbol_fonts)
                if not raw:
                    continue
                lr = pymupdf.Rect(ln["bbox"])
                # cabecera / pie / numero de pagina
                in_margin = lr.y1 < pr.height * MARGIN_RATIO or lr.y0 > pr.height * (1 - MARGIN_RATIO)
                # dentro de una tabla (p. ej. el cajetin de un plano) la linea es de la tabla:
                # si se tratara ademas como cabecera/pie saldria dos veces
                in_table = any(center_in(lr, t) for t in tables_rects)
                if in_margin and not in_table and (norm_furniture(raw) in furniture_keys or is_page_number(raw)):
                    if is_page_number(raw):
                        pass
                    elif norm_furniture(raw) in furniture_constant:
                        furniture_seen.setdefault(norm_furniture(raw), raw)
                    else:
                        running.append(raw)      # cabecera que cambia: se conserva en la pagina
                    out_words += words_of(raw)
                    continue
                # cada palabra va a UN solo sitio: a la tabla si su centro cae dentro (table_rows
                # la recoge), al texto si no. Asi no se pierde ni se duplica nada en los bordes.
                if any(lr.intersects(t) for t in tables_rects):
                    in_line = [w for w in words_marked if center_in(pymupdf.Rect(w[:4]), lr)]
                    rest = [w[4] for w in in_line
                            if not any(center_in(pymupdf.Rect(w[:4]), t) for t in tables_rects)]
                    if in_line and not rest:
                        continue
                    if rest and len(rest) < len(in_line):      # linea partida por el borde de la tabla
                        raw = " ".join(rest)
                        md = md_escape_text(raw)
                # dentro de una figura: pasa a ser etiqueta de la figura
                host = next((f for f in fig_label_zones if holds_line(f["rect"], lr, raw)), None)
                # solo numeros o codigos ("C", "4x", "12x"): una palabra suelta es texto o tabla
                if (host is None and len(raw) <= LABEL_MAX_CHARS and n_lines == 1
                        and not re.search(r"[^\W\d_]{4}", raw)
                        and not re.fullmatch(r"\d+\.", raw.strip())):     # "7." = numero de paso
                    # cota/llamada corta pegada al dibujo (p. ej. "C", "4x", "12x")
                    host = next((f for f in fig_label_zones
                                 if center_in(lr, pymupdf.Rect(f["rect"].x0 - LABEL_GAP, f["rect"].y0 - LABEL_GAP,
                                                               f["rect"].x1 + LABEL_GAP, f["rect"].y1 + LABEL_GAP))),
                                None)
                    if host is not None and host["kind"] == "vector":
                        host["rect"] |= lr      # la imagen renderizada incluira la llamada
                if host is not None:
                    host["labels"].append(raw)
                    out_words += words_of(raw)
                    continue
                kept_md.append(md)
                kept_raw.append(raw)
                kept_rect.append(lr)
                for s in ln["spans"]:
                    if s["text"].strip():
                        sizes.append(s["size"])
                        if not (s["flags"] & 16 or "bold" in s["font"].lower()):
                            all_bold = False
            if not kept_md:
                continue
            guiones += unir_guiones(kept_md, kept_raw, kept_rect)
            for raw in kept_raw:
                out_words += words_of(raw)
            avg = sum(sizes) / len(sizes) if sizes else body_size
            raw_all = " ".join(kept_raw)
            # una linea que empieza por vineta es un elemento de lista, nunca un titulo; ni una
            # palabra suelta en minuscula (trozo de una frase: "el", "que"). Un titulo que solo
            # se deduce por la negrita no lo es si OpenDataLoader lo lee como parrafo o lista;
            # con letra mas grande que el texto si lo es (OpenDataLoader no siempre lo ve)
            # (salvo que tenga forma de titulo: todo en mayusculas o con numero de apartado)
            n_letras, mayus = len(re.findall(r"[^\W\d_]", raw_all)), raw_all.upper() == raw_all
            forma_titulo = (mayus and n_letras >= 3
                            or (m := re.match(r"\d{1,2}(\.\d{1,2})*\.?\s+([^\W\d_])", raw_all)) and m.group(2).isupper())
            texto_odl = b.get("_odl") in ("paragraph", "list item", "caption") and not forma_titulo
            # "ADVERTENCIA Lea estas instrucciones...": palabra de aviso + frase = un aviso
            # escrito, no un titulo ("ADVERTENCIAS DE SEGURIDAD", en mayusculas, si es seccion)
            frase_aviso = (notice_word(raw_all) and n_words(raw_all) > 1 and not mayus
                           and notice_start(raw_all, True) is None
                           and FIRST_WORD_RE.match(raw_all).group(2) not in DASHES)   # "WARNINGS – Safety…"
            is_head = (len(raw_all) <= 120 and not frase_aviso
                       and not (raw_all.strip().isalpha() and raw_all.strip().islower()) and n_letras >= 2
                       and raw_all.lstrip()[:1] not in BULLETS + VINETAS + "-"
                       and not re.search(r"\.{5,}|…{2,}", raw_all)) and (   # no lineas de indice con puntos
                avg >= body_size * 1.18 or (all_bold and len(kept_raw) == 1 and notice_start(raw_all, True))
                or (all_bold and len(kept_raw) == 1 and avg >= body_size * 0.98
                                            and not raw_all.endswith((".", ":", ",")) and not texto_odl)
            )
            size_key = round(avg) if avg >= body_size * 1.18 else 0
            if is_head:
                heading_sizes.add(size_key)
            r = pymupdf.Rect(b["bbox"])
            blocks.append({"kind": "head" if is_head else "text", "rect": r, "md": kept_md,
                           "raw": raw_all, "size_key": size_key, "raws": kept_raw, "rects": kept_rect})

        for t in tabs:
            rows = t["rows"]
            for row in rows:
                for k, c in enumerate(row):
                    if c:
                        if isinstance(c, str):
                            c = row[k] = unir_guiones_celda(c, guiones)
                        out_words += words_of(str(c))
            trect = pymupdf.Rect(t["bbox"])
            vtext = vector_items_inside(page_drawings, trect) > VECTOR_TEXT_ITEMS
            blocks.append({"kind": "table", "rect": trect, "rows": rows, "vector_text": vtext,
                           "cells": t["cells"]})
        # un dibujo con mucho texto (plano, paso de montaje) no entra en el orden de lectura: es
        # tan grande que impediria separar las columnas de su texto. Se coloca despues, delante
        # del primer texto que cubre, y el texto sale en el mismo orden que sin el dibujo.
        overlays = sorted((f for f in figs if f["text_heavy"]), key=lambda f: (f["rect"].y0, f["rect"].x0))
        for f in figs:
            if not f["text_heavy"]:
                blocks.append({"kind": "fig", "rect": f["rect"], "fig": f})

        unordered, blocks = blocks, reading_order(blocks)
        cont_pairs = continuation_pairs(text_blocks, pr, furniture_constant, tables_rects, fig_label_zones)
        # el corte por columnas mezcla a veces columnas de bloques cortos (avisos en varios idiomas):
        # si el orden en que el PDF escribe el texto deja menos desorden, se usa ese
        if pdfium_doc is not None and len(blocks) > 1:
            score = order_score(blocks, cont_pairs, guiones)
            pts = stream_positions(pdfium_doc, pno - 1) if score else None
            if pts:
                alt = stream_order(blocks, pts)
                if order_score(alt, cont_pairs, guiones) < score:
                    blocks = alt
                    stream_pages.append(pno)
        # franjas con el titulo, el texto y el aviso de varias columnas: columna a columna si asi
        # cada titulo queda con su texto y no hay mas desorden
        if mess := order_score(blocks, cont_pairs, guiones) + loose_titles(blocks):
            by_groups = reading_order(unordered, por_grupos=True)
            if order_score(by_groups, cont_pairs, guiones) + loose_titles(by_groups) < mess:
                blocks = by_groups
                if pno in stream_pages:
                    stream_pages.remove(pno)
        for f in overlays:
            at = next((i for i, b in enumerate(blocks) if center_in(b["rect"], f["rect"])), None)
            if at is None:
                at = next((i for i, b in enumerate(blocks) if b["rect"].y0 >= f["rect"].y0), len(blocks))
            blocks.insert(at, {"kind": "fig", "rect": f["rect"], "fig": f})
        # avisos escritos con su palabra ("WARNING:", "PELIGRO"), fuera de los recuadros de color
        boxes = [{"rect": c["rect"], "fill": c["fill"], "c": c} for c in callouts] + plain_boxes
        try:
            boxes += boxes_with_title(page, page_drawings, blocks)
            blocks, boxes = join_boxes(blocks, boxes)
        except Exception as e:
            warnings.append(f"p{pno}: fallo juntando recuadros de aviso ({e})")
            boxes = [dict(x, parts=[x["rect"]]) for x in boxes]
        for x in boxes:
            if "c" in x:
                x["c"]["parts"] = x["parts"]
        callouts = [x["c"] for x in boxes if "c" in x]
        blocks, written = find_written_notices(blocks, [{"rect": r} for c in callouts for r in c["parts"]],
                                               [x["parts"] for x in boxes if "c" not in x])
        for c in callouts:
            c["kind"] = "color"
            # (un dibujo mayor que el recuadro es el fondo de la pagina, no parte del aviso)
            c["blocks"] = [i for i, b in enumerate(blocks) if in_box(b, c["parts"], 1)]
        for c in written:
            c["blocks"] = [i for i, b in enumerate(blocks) if b.get("notice") is c]
        callouts = callouts + written
        if callouts:
            # marca de inicio antes del primer elemento del aviso y de fin tras el ultimo
            starts, ends = {}, {}
            for c in callouts:
                idx = c["blocks"]
                if not idx:
                    continue
                c["lines"] = notice_lines([blocks[i] for i in idx if blocks[i]["kind"] in ("text", "head", "fig")])
                c["text"] = " ".join(c["lines"])
                starts.setdefault(idx[0], []).append(c)
                ends.setdefault(idx[-1], []).append(c)
            marked = []
            for i, b in enumerate(blocks):
                for c in starts.get(i, []):
                    c["page"] = pno
                    c["id"] = f"p{pno:0{pad}d}-a{sum(1 for x in all_callouts if x['page'] == pno) + 1}"
                    all_callouts.append(c)
                    marked.append({"kind": "callout", "c": c})
                marked.append(b)
                marked += [{"kind": "callout_end", "c": c} for c in reversed(ends.get(i, []))]
            blocks = marked

        # la validacion final se hace contra los ARCHIVOS escritos (ver mas abajo); aqui solo se
        # guardan las palabras del PDF y las de cabecera/pie/numero de pagina (omitidas a proposito)
        pdf_words = [w[4] for w in page_words]
        omitted = Counter()
        for b in text_blocks:
            for ln in b["lines"]:
                raw = "".join(s["text"] for s in ln["spans"]).strip()
                lr = pymupdf.Rect(ln["bbox"])
                in_margin = lr.y1 < pr.height * MARGIN_RATIO or lr.y0 > pr.height * (1 - MARGIN_RATIO)
                if raw and in_margin and (is_page_number(raw) or norm_furniture(raw) in furniture_constant):
                    omitted.update(words_of(raw))
        # pares de palabras contiguas de cada linea del PDF: deben seguir juntas en la salida
        # (detecta celdas que separan "500" de "V" o un codigo de su valor)
        pairs = []
        for b in text_blocks:
            for ln in b["lines"]:
                raw = "".join(s["text"] for s in ln["spans"]).strip()
                lr = pymupdf.Rect(ln["bbox"])
                in_margin = lr.y1 < pr.height * MARGIN_RATIO or lr.y0 > pr.height * (1 - MARGIN_RATIO)
                if in_margin and (is_page_number(raw) or norm_furniture(raw) in furniture_constant):
                    continue
                ws = words_of(raw)
                pairs += list(zip(ws, ws[1:]))
        validation.append((pno, Counter(words_of(" ".join(pdf_words))), omitted, pairs, cont_pairs, guiones))
        pages_data.append((pno, page, blocks, scanned))
        running_by_page[pno] = running
    if pdfium_doc is not None:
        pdfium_doc.close()

    # leyenda de avisos del propio PDF: recuadro de color que empieza por "Danger", "Warning"...
    legend = {}              # color -> (palabra tal como la escribe el PDF, pagina)
    votes = {}
    color_callouts = [c for c in all_callouts if c["kind"] == "color"]
    written_notices = [c for c in all_callouts if c["kind"] == "texto"]
    for c in color_callouts:
        m = re.match(r"[^\W\d_]+", c.get("text", ""))
        if m and m.group().lower() in LEVEL_WORDS:
            votes.setdefault(c["color"], Counter())[m.group().lower()] += 1
            legend.setdefault((c["color"], m.group().lower()), (m.group(), c["page"]))
    legend = {col: legend[(col, v.most_common(1)[0][0])] for col, v in votes.items()}
    for c in color_callouts:
        if c["color"] in legend:
            c["meaning"], c["legend_page"] = legend[c["color"]]

    # niveles de titulo: tamanos grandes -> ##, siguiente -> ###, negrita -> ####
    big = sorted((s for s in heading_sizes if s), reverse=True)
    level_of = {s: min(2 + i, 4) for i, s in enumerate(big)}
    level_of[0] = 4

    # ------- segunda pasada: escribe paginas
    section = ""
    page_rows = []
    review = []              # revisor automatico: arreglos y dudas por pagina
    full_doc = []
    pages_lines = []
    needs_ocr = any(s for *_, s in pages_data) or any(
        b["kind"] == "table" and b.get("vector_text") for _, _, bl, _ in pages_data for b in bl)
    if needs_ocr:
        ocr.ensure()
    written_words = {}       # pno -> palabras realmente escritas (para la validacion)
    written_flat = {}        # pno -> texto escrito en una linea (para comprobar el orden)
    list_seq = {}            # pno -> numeros de los elementos de lista, en el orden escrito
    external_tables = {}     # pno -> tablas grandes enlazadas en tables/ (no van dentro de la pagina)
    pool = ThreadPoolExecutor(WORKERS)
    jobs, inflight = [], deque()
    for pno, page, blocks, scanned in pages_data:
        pr = page.rect
        pid = f"p{pno:0{pad}d}"
        lines = [f"<!-- {pdf_path.name} · pagina {pno}/{npages} -->", f"# Página {pno}", ""]
        if running_by_page.get(pno):
            lines += ["*Cabecera/pie: " + md_escape_text(" · ".join(running_by_page[pno])) + "*", ""]
        nfig = ntab = 0
        prev_text = ""
        pending = []  # figuras/tablas esperando texto posterior como ancla
        page_heads = []
        if scanned:
            if ocr.ready:
                pix = page.get_pixmap(dpi=OCR_DPI, alpha=False)
                words, giro = ocr.read_upright(
                    Image.frombytes("RGB", (pix.width, pix.height), pix.samples), psm=3)
                conf, doubt = ocr_summary(words)
                ocr_stats["pages"].append((pno, conf, len(words)))
                girada = f" Estaba escaneada girada: se ha leído girándola {giro}°." if giro else ""
                lines += [f"> ⟨ocr · confianza {conf} %⟩ Página escaneada: texto leído por OCR, "
                          f"puede contener errores. La imagen de la página es la referencia.{girada}", ""]
                for para in ocr_lines(words):
                    lines += [join_lines(para.split("\n")), ""]
                if doubt:
                    lines += ["*Lecturas dudosas: " + ", ".join(f"`{d}`" for d in doubt[:40]) + "*", ""]
                prev_text = " ".join(w["text"] for w in words[:20])
            else:
                warnings.append(f"p{pno}: página escaneada sin OCR; queda solo como imagen.")
        for blk in blocks:
            k = blk["kind"]
            if k in ("text", "head"):
                body = join_lines(blk["md"])
                if k == "head":
                    lvl = level_of.get(blk["size_key"], 4)
                    title = re.sub(r"\s+", " ", " ".join(blk["md"]).replace("**", "")).strip()
                    lines += ["#" * lvl + " " + title, ""]
                    section = title
                    headings.append({"page": pno, "level": lvl, "text": title})
                    page_heads.append(title)
                else:
                    lines += [body, ""]
                for it in pending:
                    it["anchor_after"] = short(blk["raw"])
                pending = []
                prev_text = blk["raw"]
            elif k == "callout":
                lines += [callout_marker(blk["c"]), ""]
            elif k == "callout_end":
                lines += [f"*⚠ fin {blk['c']['id']}*", ""]
            elif k == "table":
                ntab += 1
                tid = f"{pid}-t{ntab}"
                rows = blk["rows"]
                ocr_cells = 0
                if blk.get("vector_text") and ocr.ready and blk.get("cells"):
                    # texto dibujado como trazos: OCR de la tabla ENTERA y cada palabra a la celda
                    # donde cae su centro (en CAD el texto suele salirse del borde de la fila y
                    # recortar celda a celda partiria lineas por la mitad)
                    tclip = blk["rect"] & pr
                    pix = page.get_pixmap(clip=tclip, dpi=OCR_DPI, alpha=False)
                    k = 72 / OCR_DPI
                    ows = ocr.read(Image.frombytes("RGB", (pix.width, pix.height), pix.samples), psm=11)
                    for w in ows:
                        x0, y0, bw, bh = w["box"]
                        w["rect"] = pymupdf.Rect(tclip.x0 + x0 * k, tclip.y0 + y0 * k,
                                                 tclip.x0 + (x0 + bw) * k, tclip.y0 + (y0 + bh) * k)
                    for ri, row in enumerate(rows):
                        for ci, val in enumerate(row):
                            try:
                                cr = blk["cells"][ri][ci]
                            except IndexError:
                                continue
                            if val or val is None or cr is None:   # con texto, o fusionada con otra
                                continue
                            cr = pymupdf.Rect(cr)
                            ws = [w for w in ows if center_in(w["rect"], cr)]
                            if not ws:
                                continue
                            lh = max(1.0, sorted(w["rect"].height for w in ws)[len(ws) // 2] * 0.6)
                            ws.sort(key=lambda w: (round(w["rect"].y0 / lh), w["rect"].x0))
                            conf, _ = ocr_summary(ws)
                            if len(re.sub(r"\W", "", "".join(w["text"] for w in ws))) <= 2 and conf < 95:
                                continue        # simbolo grafico leido como letras ("CO", "T"): no es texto
                            txt = " ".join(w["text"] if w["conf"] >= OCR_DOUBT_CONF else f"{w['text']}(?)"
                                           for w in ws)
                            row[ci] = f"⟨ocr {conf} %⟩{txt}"
                            ocr_cells += 1
                    ocr_stats["cells"] += ocr_cells
                md_tab = table_markdown(rows)
                (out / "tables" / f"{tid}.md").write_text(
                    f"<!-- {tid} · {pdf_path.name} · pagina {pno} · seccion: {section or '-'} -->\n\n{md_tab}\n",
                    encoding="utf-8")
                with open(out / "tables" / f"{tid}.csv", "w", newline="", encoding="utf-8-sig") as fh:
                    csv.writer(fh).writerows([[("" if c is None else str(c)) for c in r] for r in rows])
                pos = position_label(blk["rect"], pr)
                # imagen de la tabla tal como esta en el PDF (siempre): si la lectura sale mal, el
                # original se puede consultar y ampliar. Solo se cita en el .md si es imprescindible
                clip = pymupdf.Rect(blk["rect"].x0 - 2, blk["rect"].y0 - 2,
                                    blk["rect"].x1 + 2, blk["rect"].y1 + 2) & pr
                pix = page.get_pixmap(clip=clip, dpi=max(dpi, VECTOR_RENDER_DPI), alpha=False)
                data, ext, *_ = encode_best(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
                timg = f"images/{tid}.{ext}"
                (out / timg).write_bytes(data)
                if blk.get("vector_text"):
                    # parte del texto es trazo vectorial (CAD): la imagen es la referencia fiel
                    if ocr_cells:
                        note = (f"{ocr_cells} celdas completadas por OCR (marcadas ⟨ocr⟩, verifícalas "
                                f"con la imagen)")
                    else:
                        note = "las celdas vacías pueden tener contenido: consulta la imagen"
                    lines += [f"![{tid}](../{timg})",
                              f"*⚠ {tid}: parte del texto de esta tabla está dibujado como trazos, "
                              f"no como texto; {note}.*"]
                    warnings.append(f"p{pno}: tabla {tid} con texto en trazos vectoriales; imagen en {timg}"
                                    + (f", {ocr_cells} celdas por OCR." if ocr_cells else ", sin OCR."))
                if len(rows) <= INLINE_TABLE_MAX_ROWS:
                    lines += [f"<!-- {tid} · {pos} -->", md_tab, ""]
                else:
                    lines += [f"> **Tabla {tid}** ({len(rows)} filas) → [tables/{tid}.md](../tables/{tid}.md)", ""]
                    external_tables.setdefault(pno, []).append(md_tab)
                it = {"id": tid, "type": "table", "page": pno, "bbox": rect_tuple(blk["rect"]),
                      "position": pos, "section": section, "anchor_before": short(prev_text),
                      "anchor_after": "", "file": f"tables/{tid}.md", "csv": f"tables/{tid}.csv",
                      "rows": len(rows), "cols": max((len(r) for r in rows), default=0),
                      "md": f"pages/{pid}.md", "image": timg}
                items.append(it)
                pending.append(it)
            else:
                f = blk["fig"]
                nfig += 1
                fid = f"{pid}-f{nfig}"
                pos = "pagina completa" if f["background"] else position_label(f["rect"], pr)
                labels = [re.sub(r"\s+", " ", x).strip() for x in f["labels"]]
                # el render se hace aqui (PyMuPDF no admite hilos); WebP y OCR van al pool
                img, orig, oext, origin = figure_image(doc, page, f, dpi)
                # OCR de la imagen: texto dentro de fotos/planos raster o dibujos sin texto nativo
                want = (ocr.ready and not scanned and min(img.size) >= OCR_FIG_MIN_PX and not f["background"]
                        and not f["text_heavy"]       # su texto ya es texto nativo de la pagina
                        and not f.get("steps_split")  # hoja de montaje: su texto ya esta en los pasos
                        and (f["kind"] == "raster" or ocr.mode == "todo" or not labels))
                native = {w.lower() for x in labels for w in x.split()}
                it = {"id": fid, "type": "figure", "page": pno, "bbox": rect_tuple(f["rect"]),
                      "position": pos, "kind": f["kind"], "origin": origin, "px": None,
                      "image_type": None, "format": None, "bytes": None,
                      "section": section, "anchor_before": short(prev_text), "anchor_after": "",
                      "labels": labels, "file": None, "md": f"pages/{pid}.md", "step": f.get("step"),
                      "ocr_text": "", "ocr_conf": 0, "ocr_doubtful": [], "ocr_paragraphs": [],
                      "description": "", "repeated": False}
                fu = pool.submit(figure_job, img, orig, oext, ocr, want, native)
                jobs.append((it, fu))
                inflight.append(fu)
                del img, orig
                # no acumular mas imagenes en memoria de las que el pool puede procesar
                while len(inflight) > WORKERS * 3:
                    inflight.popleft().result()
                lines += [it, ""]          # se resuelve al final (puede ser decorativa repetida)
                items.append(it)
                pending.append(it)
        first = next((b["raw"] for b in blocks if b["kind"] in ("text", "head")), "")
        pages_lines.append((pno, pid, lines))
        page_rows.append({"pno": pno, "pid": pid, "tokens": 0, "figs": nfig,
                          "tabs": ntab, "heads": page_heads, "first": short(first, 60)})

    # ------- figuras: recoge WebP + OCR del pool EN ORDEN (nombres y duplicados deterministas)
    file_pages = {}
    try:
        for it, fu in jobs:
            res = fu.result()
            h = hashlib.sha1(res["data"], usedforsecurity=False).hexdigest()
            if h in hashes:
                name = hashes[h]
                it["origin"] += " (repetida)"
            else:
                name = f"{it['id']}.{res['ext']}"
                (out / "images" / name).write_bytes(res["data"])
                hashes[h] = name
            words = res["ocr_words"]
            if words:
                ocr_stats["figures"] += 1
            conf, doubt = ocr_summary(words)
            it.update({"file": f"images/{name}", "px": res["px"], "image_type": res["kind_img"],
                       "format": res["format"], "bytes": len(res["data"]),
                       "ocr_text": ocr_compact(words), "ocr_conf": conf, "ocr_doubtful": doubt,
                       "ocr_paragraphs": ocr_lines(words) if is_running_text(words) else []})
            file_pages.setdefault(it["file"], set()).add(it["page"])
    finally:
        pool.shutdown(wait=True)

    # ------- imagenes decorativas repetidas (logos, bandas): una vez en el INDICE
    rep_min = max(REPEAT_MIN_PAGES, (npages + 1) // 2)
    heights = [pg.rect.height for pg in doc]
    spots = {}          # archivo -> [(x0, y0, y1, alto de su pagina)]
    for it in items:
        if it["type"] == "figure" and it.get("file"):
            x0, y0, _, y1 = it["bbox"]
            spots.setdefault(it["file"], []).append((x0, y0, y1, heights[it["page"] - 1]))

    def decorative(f, npag):
        """Misma imagen, siempre en el mismo sitio, y en la mitad de las paginas o en la franja de
        cabecera/pie (logos, bandas). Un dibujo de paso repetido en cada idioma no lo es."""
        pts = spots[f]
        if npag >= REPEAT_MIN_PAGES and all(y0 >= h * (1 - REPEAT_MARGIN) or y1 <= h * REPEAT_MARGIN
                                            for _, y0, y1, h in pts):
            return True     # cabecera/pie: el logo puede alternar izquierda y derecha
        return npag >= rep_min and all(abs(x - pts[0][0]) <= REPEAT_SAME_SPOT and abs(y - pts[0][1]) <= REPEAT_SAME_SPOT
                                       for x, y, _, _ in pts)

    repeated_files = {f for f, ps in file_pages.items() if decorative(f, len(ps))}
    for it in items:
        if it["type"] == "figure" and it["file"] in repeated_files and not it["labels"]:
            it["repeated"] = True
    for (pno, pid, lines), row in zip(pages_lines, page_rows):
        txt_lines = []
        for x in lines:
            if isinstance(x, dict):
                if x["repeated"]:
                    continue
                lab = (" · etiquetas: " + md_escape_text(" | ".join(x["labels"]))) if x["labels"] else ""
                if x["ocr_text"] and not x["ocr_paragraphs"]:
                    lab += f" · ⟨ocr {x['ocr_conf']} %⟩: {md_escape_text(x['ocr_text'])}"
                step = f" · paso {x['step']}" if x.get("step") else ""
                txt_lines += [f"![{x['id']}](../{x['file']})", f"*{x['id']} · {x['position']}{step}{lab}*"]
                if x["ocr_paragraphs"]:
                    txt_lines += ["", f"> ⟨ocr · confianza {x['ocr_conf']} %⟩ Texto leído de la imagen {x['id']}:"]
                    for para in x["ocr_paragraphs"]:
                        txt_lines += [">", "> " + para.replace("\n", "\n> ")]
                if x["ocr_doubtful"]:
                    txt_lines.append("*Lecturas dudosas: " + ", ".join(f"`{d}`" for d in x["ocr_doubtful"][:30]) + "*")
            else:
                txt_lines.append(x)
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(txt_lines)).rstrip() + "\n"
        text, arreglos, dudas = revisar_pagina(text, lambda t: notice_start(t, True))
        if arreglos or dudas:
            review.append({"page": pno, "fixed": [{"type": t, "detail": d} for t, d in arreglos],
                           "check": [{"type": t, "detail": d} for t, d in dudas]})
        (out / "pages" / f"{pid}.md").write_text(text, encoding="utf-8")
        # lo que de verdad queda escrito para esta pagina: su .md + sus tablas enlazadas aparte
        # (lo leido por OCR no cuenta: no es texto original del PDF)
        plain = strip_scaffold(strip_ocr(text + "\n" + "\n".join(external_tables.get(pno, []))))
        written_words[pno] = Counter(words_of(md_plain(plain)))
        written_flat[pno] = " " + " ".join(words_of(md_plain(plain).replace("|", " "))) + " "
        list_seq[pno] = item_numbers(md_plain(plain))
        full_doc.append(text)
        row["tokens"] = est_tokens(text)
        row["figs"] = sum(1 for x in lines if isinstance(x, dict) and not x["repeated"])

    # ------- validacion
    total = missing_total = 0
    dup_total, dup_lines = 0, []
    val_lines = []
    pair_total = pair_bad = 0
    pair_lines = []
    cont_total = cont_bad = list_bad = 0
    cont_lines = []
    for pno, pdf_c, omitted_c, pairs, cont_pairs, guiones in validation:
        escritas = written_words.setdefault(pno, Counter())
        for a, c, junta in guiones:                # "intervenciones" escrita = "in-" + "tervenciones"
            if escritas[junta] > 0 and escritas[a] < pdf_c[a]:
                escritas[junta] -= 1
                escritas[a] += 1
                escritas[c] += 1
        # se cuentan las veces: si el mismo par sale dos veces en el PDF ("left front cabinet"
        # en dos elementos de una leyenda), una aparicion correcta no debe tapar la otra rota
        fw = expandir_guiones(written_flat.get(pno, "").split(), guiones)
        have = Counter(zip(fw, fw[1:]))
        cont_need, line_need = Counter(cont_pairs), Counter(pairs)
        cont_miss, line_miss = Counter(), Counter()
        for p in dict.fromkeys(cont_pairs + pairs):        # orden del PDF: salida reproducible
            falta = max(0, cont_need[p] + line_need[p] - have[p])
            cont_miss[p] = min(falta, cont_need[p])
            line_miss[p] = falta - cont_miss[p]
        bad = [f"{a} {c}" for (a, c), n in line_miss.items() for _ in range(n)]
        pair_total += len(pairs)
        pair_bad += len(bad)
        if bad:
            pair_lines.append(f"- p{pno}: " + ", ".join(f"`{x}`" for x in bad[:10]))
        bad = [f"{a} {c}" for (a, c), n in cont_miss.items() for _ in range(n)]
        cont_total += len(cont_pairs)
        cont_bad += len(bad)
        if bad:
            cont_lines.append(f"- p{pno}: " + ", ".join(f"`{x}`" for x in bad[:10]))
        # lista numerada que baja sin volver a empezar (1, 4, 2...): leyenda mezclada
        seq = list_seq.get(pno, [])
        drops = list_drops(seq)
        if drops:
            list_bad += drops
            cont_lines.append(f"- p{pno}: lista numerada fuera de orden: "
                              + ", ".join(map(str, seq[:24])) + (" …" if len(seq) > 24 else ""))
        miss = pdf_c - (written_words.get(pno, Counter()) + omitted_c)
        t = sum(pdf_c.values())
        m = sum(miss.values())
        total += t
        missing_total += m
        if m:
            val_lines.append(f"- p{pno}: {m} de {t} palabras no localizadas → "
                             + ", ".join(f"`{w}`×{c}" if c > 1 else f"`{w}`" for w, c in miss.most_common(15)))
        # palabras del PDF que salen MAS veces que en el PDF: texto duplicado
        extra = written_words.get(pno, Counter()) - pdf_c
        extra = Counter({w: c for w, c in extra.items() if w in pdf_c})
        if extra:
            dup_total += sum(extra.values())
            dup_lines.append(f"- p{pno}: " + ", ".join(f"`{w}`×{c}" if c > 1 else f"`{w}`"
                                                      for w, c in extra.most_common(15)))
    coverage = 100.0 if total == 0 else 100 * (total - missing_total) / total

    broken = [it["file"] for it in items if not (out / it["file"]).exists()]
    estructura = getattr(doc, "estructura", None)
    val = [f"# Validación · {pdf_path.name}", "",
           f"- Cobertura de palabras: **{coverage:.2f} %** ({total - missing_total}/{total})",
           f"- Palabras duplicadas: **{dup_total}**",
           f"- Orden: pares de palabras contiguas que se separan: **{pair_bad}** de {pair_total}",
           f"- Texto desordenado: **{cont_bad + list_bad}** · saltos de línea rotos: {cont_bad} de {cont_total}"
           f" · listas numeradas fuera de orden: {list_bad}",
           f"- Párrafos y títulos: "
           + ("reconstruidos con OpenDataLoader" if estructura == "OpenDataLoader"
              else f"reglas propias del motor (OpenDataLoader: {estructura})"
              if estructura else "reglas propias del motor"),
           *([f"- Orden de lectura tomado del PDF (el corte por columnas mezclaba el texto): "
              + ", ".join(f"p{p}" for p in stream_pages)] if stream_pages else []),
           f"- Referencias rotas: **{len(broken)}**" + (": " + ", ".join(broken) if broken else ""),
           f"- Figuras: {sum(1 for i in items if i['type'] == 'figure')} · "
           f"Tablas: {sum(1 for i in items if i['type'] == 'table')}", ""]
    img_files = list((out / "images").glob("*"))
    img_bytes = sum(p.stat().st_size for p in img_files)
    fmt_count = Counter(it.get("format", "") for it in items if it["type"] == "figure" and "(repetida)" not in it.get("origin", ""))
    val += [f"- Imágenes: {len(img_files)} archivos · {img_bytes / 1048576:.1f} MB · "
            + " · ".join(f"{k}: {v}" for k, v in fmt_count.most_common() if k), ""]
    val += ["## OCR", ""]
    if ocr.mode == "no":
        val += ["- Desactivado (`--ocr no`).", ""]
    elif not ocr.ready:
        val += ["- Tesseract no disponible: no se ha hecho OCR.", ""]
    else:
        val += [f"- Motor: {ocr.version} · idiomas: `{ocr.langs}` · modo: {ocr.mode}",
                f"- Páginas escaneadas leídas: {len(ocr_stats['pages'])}"
                + (" (" + ", ".join(f"p{p} {c} %" for p, c, _ in ocr_stats["pages"]) + ")" if ocr_stats["pages"] else ""),
                f"- Figuras con texto leído por OCR: {ocr_stats['figures']}",
                f"- Celdas de tabla completadas por OCR: {ocr_stats['cells']}",
                "- Todo lo leído por OCR va marcado `⟨ocr⟩` con su confianza: no es texto original del PDF.", ""]
    if cont_lines:
        val += ["## Texto desordenado", "",
                "Cada par es el final de una línea y el principio de la que va justo debajo, en la misma "
                "columna del PDF; en la salida no van seguidos. «Lista numerada fuera de orden» son los "
                "números de los elementos tal como quedan escritos. Suele ser una leyenda o lista a dos "
                "columnas mezclada, o un trozo de párrafo descolocado. Abre la página en el PDF y pon el "
                "texto en su orden, sin cambiar ninguna palabra.", ""] + cont_lines + [""]
    if pair_lines:
        val += ["## Palabras contiguas que se separan", "",
                "Iban seguidas en una línea del PDF y en la salida no (suele ser una tabla que reparte una "
                "expresión en dos celdas: un valor y su unidad, un código y su significado). Comprueba en el "
                "PDF que la asociación se entiende; si es una columna real de la tabla, es correcto.", ""] + pair_lines + [""]
    if dup_lines:
        val += ["## Palabras duplicadas por página", "",
                "Salen en la salida más veces que en el PDF (texto repetido en el texto y en una tabla, "
                "o dos veces en una tabla). Revisa la página y deja cada texto una sola vez.", ""] + dup_lines + [""]
    if val_lines:
        val += ["## Palabras no localizadas por página", "",
                "Se comparan las palabras del PDF con lo que de verdad queda escrito en `pages/` y "
                "`tables/` (cabeceras, pies y números de página se omiten a propósito y no cuentan). "
                "Cada palabra listada falta en la salida: revisa la página contra el PDF.", ""] + val_lines + [""]
    n_fix = sum(len(r["fixed"]) for r in review)
    revisar = [r for r in review if r["check"]]
    val += ["## Revisor automático", "",
            f"- Arreglos hechos solo (párrafos juntados, sin cambiar palabras): **{n_fix}**",
            f"- Páginas a revisar: **{len(revisar)}**"
            + (": " + ", ".join(f"p{r['page']}" for r in revisar[:40]) + (" …" if len(revisar) > 40 else "")
               if revisar else ""), ""]
    for r in revisar:
        val.append(f"- p{r['page']}: " + "; ".join(f"{c['type']} «{c['detail']}»" for c in r["check"][:6]))
    if revisar:
        val.append("")
    if warnings:
        val += ["## Avisos", ""] + [f"- {w}" for w in warnings] + [""]
    (out / "_validacion.md").write_text("\n".join(val), encoding="utf-8")

    # ------- leyenda de glifos de fuentes de pictogramas: una imagen de cada uno
    sym_items = []
    for (font, g), e in sorted(symbols.items(), key=lambda kv: -kv[1]["count"]):
        r = pymupdf.Rect(e["bbox"])
        clip = pymupdf.Rect(r.x0 - 1.5, r.y0 - 1.5, r.x1 + 1.5, r.y1 + 1.5) & doc[e["page"] - 1].rect
        name = f"images/glifo-{re.sub(r'[^A-Za-z0-9]+', '', font)[:24]}-{'-'.join(str(ord(c)) for c in g)}"
        try:
            pix = doc[e["page"] - 1].get_pixmap(clip=clip, dpi=600, alpha=False)
            data, ext, *_ = encode_best(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
            (out / f"{name}.{ext}").write_bytes(data)
            img = f"{name}.{ext}"
        except Exception:
            img = None
        sym_items.append({"mark": f"{SYM_L}{g}{SYM_R}", "font": font, "count": e["count"],
                          "first_page": e["page"], "image": img, "meaning": ""})
    if sym_items:
        with open(out / "_validacion.md", "a", encoding="utf-8") as fh:
            fh.write("## Símbolos gráficos\n\n"
                     f"- {len(sym_items)} glifos de fuentes de símbolos ({', '.join(sorted(symbol_fonts))}) "
                     "marcados `⟦x⟧`: no son letras. Leyenda e imágenes en INDICE.md (sin describir).\n")

    # ------- avisos de seguridad: un icono de ejemplo por color + lista completa en avisos.md
    callout_colors = {}      # color -> {"count", "page", "image"} en orden de aparicion
    for c in color_callouts:
        e = callout_colors.setdefault(c["color"], {"count": 0, "page": c["page"], "image": None})
        e["count"] += 1
        if e["image"] is None:
            try:
                pix = doc[c["page"] - 1].get_pixmap(clip=c["zone"] & doc[c["page"] - 1].rect, dpi=200, alpha=False)
                data, ext, *_ = encode_best(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
                e["image"] = f"images/aviso-{c['color']}.{ext}"
                (out / e["image"]).write_bytes(data)
            except Exception:
                e["image"] = ""
    callout_items = [{"id": c["id"], "page": c["page"], "kind": c["kind"], "bbox": rect_tuple(c["rect"]),
                      "color": c["color"], "word": c.get("word", ""), "meaning": c.get("meaning", ""),
                      "legend_page": c.get("legend_page"), "text": c.get("text", ""),
                      "lines": c.get("lines") or []} for c in all_callouts]
    written_words = Counter(c["word"] for c in written_notices)

    def callout_meaning(color):
        if color in legend:
            return f"{legend[color][0]} (leyenda del PDF, p{legend[color][1]})"
        return f"(sin confirmar; convención habitual: {CALLOUT_CONVENTION.get(color, '—')})"

    if all_callouts:
        av = [f"# Avisos de seguridad · {pdf_path.name}", "", "Texto literal del PDF."]
        if color_callouts:
            av.append("- **Recuadros de color:** su nivel solo se ve por el color del icono. Significado de "
                      "cada color: tabla «Avisos de seguridad» de [INDICE.md](INDICE.md).")
        if written_notices:
            av.append("- **Avisos escritos:** párrafos que empiezan por su palabra de aviso (WARNING, PELIGRO…). "
                      "El nivel es esa palabra, tal como la escribe el PDF.")
        av.append("")
        for c in callout_items:
            if c["kind"] == "texto":
                av.append(f"- **{c['id']}** · p{c['page']} · escrito «{c['word']}»: «{md_escape_text(c['text'])}»")
                continue
            sig = f" → {c['meaning']}" if c["meaning"] else ""
            av.append(f"- **{c['id']}** · p{c['page']} · {c['color']}{sig}: «{md_escape_text(c['text'])}»")
        (out / "avisos.md").write_text("\n".join(av) + "\n", encoding="utf-8")
        with open(out / "_validacion.md", "a", encoding="utf-8") as fh:
            fh.write("## Avisos de seguridad\n\n")
            if color_callouts:
                sin = [col for col in callout_colors if col not in legend]
                fh.write(f"- {len(color_callouts)} recuadros de aviso con color: "
                         + ", ".join(f"{col} ×{e['count']}" for col, e in callout_colors.items()) + ".\n"
                         + (f"- Significado sin confirmar: {', '.join(sin)}. Búscalo en la leyenda del PDF y "
                            "rellénalo en la tabla «Avisos de seguridad» de INDICE.md.\n" if sin else
                            "- Significado de todos los colores tomado de la leyenda del propio PDF.\n"))
            if written_notices:
                fh.write(f"- {len(written_notices)} avisos escritos: "
                         + ", ".join(f"{w} ×{n}" for w, n in written_words.items()) + ".\n"
                         "- Límite: los avisos que solo están dibujados o que no empiezan por su palabra "
                         "(PELIGRO, WARNING…) no se detectan.\n")

    # ------- refs.md
    refs = [f"# Referencias cruzadas · {pdf_path.name}", "",
            "| id | tipo | pág | posición | sección | texto anterior | archivo |",
            "|---|---|---:|---|---|---|---|"]
    for it in items:
        if it.get("repeated"):
            continue
        refs.append(f"| {it['id']} | {'figura' if it['type'] == 'figure' else 'tabla'} | {it['page']} | "
                    f"{it['position']} | {cell(short(it['section'], 40)) or '-'} | "
                    f"{cell(short(it['anchor_before'], 50)) or '-'} | [{it['file']}]({it['file']}) |")
    (out / "refs.md").write_text("\n".join(refs) + "\n", encoding="utf-8")

    # ------- manifest.json
    meta = doc.metadata or {}
    manifest = {
        "source": pdf_path.name,
        "generated": datetime.now().isoformat(timespec="seconds"),
        "pages": npages,
        "page_size_pt": [round(doc[0].rect.width, 1), round(doc[0].rect.height, 1)] if npages else None,
        "pdf_metadata": {k: v for k, v in meta.items() if v},
        "body_font_size": body_size,
        "furniture": sorted(furniture_seen.values()),
        "symbols": sym_items,
        "callouts": callout_items,
        "headings": headings,
        "items": items,
        "coverage_pct": round(coverage, 2),
        "ocr": {"engine": ocr.version if ocr.ready else None, "languages": ocr.langs, "mode": ocr.mode,
                "scanned_pages": [{"page": p, "conf": c, "words": n} for p, c, n in ocr_stats["pages"]],
                "figures": ocr_stats["figures"], "table_cells": ocr_stats["cells"],
                "marker": "⟨ocr⟩ = texto leido por OCR (no original); conf = confianza media %"},
        "warnings": warnings,
        "review": review,
        "coords": "bbox en puntos PDF [x0,y0,x1,y1], origen arriba-izquierda",
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    # ------- INDICE.md
    title = meta.get("title") or (headings[0]["text"] if headings else pdf_path.stem)
    total_tokens = sum(r["tokens"] for r in page_rows)
    idx = [f"# {title}", "",
           f"Fuente: `{pdf_path.name}` · {npages} páginas · "
           f"{sum(r['figs'] for r in page_rows)} figuras · {sum(r['tabs'] for r in page_rows)} tablas · "
           f"~{total_tokens:,} tokens de texto en total · cobertura {coverage:.2f} %".replace(",", "."),
           "",
           "> **Para la IA:** elige las páginas con el *Contenido* (cada capítulo indica su rango) y lee "
           "solo esas `pages/pNNN.md`. Si no basta, `paginas.md` resume cada página en una línea, o busca "
           "con grep en `pages/`: primero las páginas con coincidencias en texto nativo y después las que "
           "solo coinciden en líneas `⟨ocr⟩`. Texto literal del PDF: no lo reescribas. `⟨ocr N %⟩` = leído por OCR, puede tener "
           "errores. Abre una imagen solo si hace falta. Cita siempre página e id.",
           ""]
    if sym_items:
        idx += ["## Símbolos gráficos", "",
                "`⟦x⟧` es un dibujo de una fuente de símbolos (punto, flecha, ≥, ≤…), **no la letra x**. "
                "Su significado está en la imagen del glifo y en la leyenda del propio PDF.", "",
                "| marca | significado | veces | 1.ª pág. | imagen |", "|---|---|---:|---:|---|"]
        for s in sym_items:
            im = f"[{Path(s['image']).name}]({s['image']})" if s["image"] else "—"
            idx.append(f"| `{s['mark']}` | (sin describir) | {s['count']} | {s['first_page']} | {im} |")
        idx.append("")
    if color_callouts:
        idx += ["## Avisos de seguridad", "",
                "Recuadros de aviso cuyo nivel (peligro, advertencia, precaución…) solo se ve por el color "
                "del icono. En las páginas van entre `*⚠ pNNN-aN · aviso de color …*` y `*⚠ fin pNNN-aN*`. "
                "Texto de cada uno: [avisos.md](avisos.md).", "",
                "| color | significado | avisos | 1.ª pág. | ejemplo |", "|---|---|---:|---:|---|"]
        for col, e in callout_colors.items():
            im = f"[{Path(e['image']).name}]({e['image']})" if e["image"] else "—"
            idx.append(f"| {col} | {callout_meaning(col)} | {e['count']} | {e['page']} | {im} |")
        idx.append("")
    if written_notices:
        if not color_callouts:
            idx += ["## Avisos de seguridad", ""]
        idx += ["**Avisos escritos** (párrafos que empiezan por su palabra de aviso; el nivel es esa palabra): "
                + ", ".join(f"«{w}» ×{n}" for w, n in written_words.items())
                + ". En las páginas van entre `*⚠ pNNN-aN · aviso escrito «…»*` y `*⚠ fin pNNN-aN*`. "
                "Texto de cada uno: [avisos.md](avisos.md).", ""]
    if furniture_seen:
        idx += ["**Cabecera/pie repetido (omitido en las páginas):** "
                + " · ".join(f"«{v}»" for v in sorted(furniture_seen.values())), ""]
    rep_imgs = Counter(it["file"] for it in items if it.get("repeated"))
    if rep_imgs:
        idx += ["**Imágenes decorativas repetidas (omitidas en las páginas, ver manifest):** "
                + " · ".join(f"[{Path(f).name}]({f}) ×{c}" for f, c in rep_imgs.most_common()), ""]
    # indice: solo titulos de verdad (no DANGER/NOTE repetidos ni negritas sueltas)
    freq = Counter(h["text"].lower() for h in headings)
    toc_levels = {2, 3} if any(h["level"] <= 3 for h in headings) else {4}
    toc, last = [], None
    for h in headings:
        # capitulos numerados ("8 Equipo", "8.1 Panel") entran aunque usen la letra del cuerpo
        num = re.match(r"^(\d{1,3}(?:\.\d{1,3})?)\s+[^\W\d_]", h["text"])
        if not (h["level"] in toc_levels or num) or freq[h["text"].lower()] > TOC_MAX_REPEAT:
            continue
        if (h["text"], h["page"]) == last:
            continue
        last = (h["text"], h["page"])
        h = dict(h, depth=(1 + num.group(1).count(".")) if num else h["level"] - min(toc_levels))
        toc.append(h)
    if toc:
        # rango de cada capitulo: hasta la pagina anterior al siguiente del mismo nivel o superior
        idx += ["## Contenido", ""]
        for i, h in enumerate(toc):
            nxt = next((g["page"] for g in toc[i + 1:] if g["depth"] <= h["depth"] and g["page"] > h["page"]),
                       npages + 1)
            end = max(h["page"], nxt - 1)
            rng = f"p{h['page']}" if end == h["page"] else f"p{h['page']}–{end}"
            idx.append(f"{'  ' * h['depth']}- {short(h['text'], 70)} → {rng}")
        idx.append("")
    # mapa de paginas (una linea por pagina) en archivo aparte: en un manual grande es
    # ~70 % del indice y casi nunca hace falta entero
    first_toc = {}
    for h in toc:
        first_toc.setdefault(h["page"], h["text"])
    ptab = [f"Archivo: `pages/p{'N' * pad}.md`. fig/tab = figuras y tablas propias de la página.",
            "", "| pág | ~tok | fig | tab | contenido |", "|---:|---:|---:|---:|---|"]
    for r in page_rows:
        topic = first_toc.get(r["pno"]) or r["first"]
        ptab.append(f"| {r['pno']} | {r['tokens']} | {r['figs'] or ''} | {r['tabs'] or ''} | "
                    f"{cell(short(topic, 50)) or '—'} |")
    (out / "paginas.md").write_text("\n".join([f"# Páginas · {pdf_path.name}", ""] + ptab) + "\n",
                                    encoding="utf-8")
    if not toc or npages <= INDEX_INLINE_PAGES:
        idx += ["## Páginas", ""] + ptab + [""]
    else:
        idx += [f"Mapa página a página ({npages} líneas): [paginas.md](paginas.md)", ""]
    if warnings:
        idx += [f"**Avisos de la conversión:** {len(warnings)}, ver [_validacion.md](_validacion.md).", ""]
    (out / "INDICE.md").write_text("\n".join(idx), encoding="utf-8")

    if completo:
        (out / "documento-completo.md").write_text("\n---\n\n".join(full_doc), encoding="utf-8")

    doc.close()
    return {"out": out, "pages": npages, "figs": sum(r["figs"] for r in page_rows),
            "tabs": sum(r["tabs"] for r in page_rows), "coverage": coverage,
            "tokens": total_tokens, "warnings": warnings, "broken": broken}


def main():
    ap = argparse.ArgumentParser(description="PDF (digital, escaneado o mixto) -> Markdown optimizado para cualquier IA")
    ap.add_argument("ruta", help="PDF o carpeta con PDFs")
    ap.add_argument("--out", default=None, help="carpeta de salida (por defecto ./output junto a input)")
    ap.add_argument("--dpi", type=int, default=150, help="resolucion de figuras renderizadas (150; planos vectoriales min. 200)")
    ap.add_argument("--completo", action="store_true", help="genera tambien documento-completo.md")
    ap.add_argument("--ocr", choices=("auto", "no", "todo"), default="auto",
                    help="auto: paginas escaneadas, imagenes y texto en trazos; todo: tambien dibujos con texto; no: sin OCR")
    ap.add_argument("--idiomas", default="spa+eng",
                    help="idiomas OCR de Tesseract unidos por + (spa, eng, fra, deu, ita, por...). Por defecto spa+eng")
    ap.add_argument("--motor", choices=("pymupdf", "libre"), default=MOTOR,
                    help="pymupdf (AGPL) o libre: pdfplumber + pypdfium2 (MIT/Apache, uso comercial sin publicar codigo)")
    a = ap.parse_args()

    src = Path(a.ruta)
    pdfs = sorted(src.glob("*.pdf")) + sorted(src.glob("*.PDF")) if src.is_dir() else [src]
    pdfs = list(dict.fromkeys(pdfs))
    if not pdfs or not all(p.exists() for p in pdfs):
        raise SystemExit(f"No encuentro PDFs en: {src}")
    out_root = Path(a.out) if a.out else (src if src.is_dir() else src.parent).parent / "output"

    if not re.fullmatch(r"[a-z_]{3,}(\+[a-z_]{3,})*", a.idiomas):
        raise SystemExit("--idiomas debe ser como 'spa+eng' (codigos de Tesseract unidos por +)")
    ocr = OCR(a.idiomas, a.ocr, [])
    if a.ocr != "no":
        print(f"OCR: {ocr.version or 'Tesseract no encontrado'} · idiomas {ocr.langs}")
    for p in pdfs:
        print(f"→ {p.name}")
        r = convert(p, out_root, a.dpi, a.completo, ocr)
        print(f"  {r['pages']} págs · {r['figs']} figuras · {r['tabs']} tablas · "
              f"~{r['tokens']} tokens · cobertura {r['coverage']:.2f} %")
        print(f"  salida: {r['out']}")
        for w in r["warnings"]:
            print(f"  aviso: {w}")
        if r["broken"]:
            print(f"  REFERENCIAS ROTAS: {r['broken']}")


if __name__ == "__main__":
    main()
