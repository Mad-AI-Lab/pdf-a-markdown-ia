"""
motor_libre.py - Motor PDF con licencias permisivas para pdf_to_md.py.

Sustituye a PyMuPDF (AGPL) imitando SOLO la parte de su API que usa pdf_to_md.py:
    Rect, Point, Pixmap, csRGB, open() -> Document -> Page
    Page.rect, get_text("dict"|"words"), get_drawings(), cluster_drawings(),
    find_tables(), get_image_info(), get_pixmap()
    Document.extract_image(), metadata, needs_pass

Librerias (todas gratis y de uso comercial libre, sin obligacion de publicar codigo):
    pdfplumber / pdfminer.six  (MIT)          texto, fuentes, posiciones, dibujos, tablas
    pypdfium2 / PDFium         (Apache-2.0 / BSD-3)  renderizado y extraccion de imagenes
    opendataloader-pdf         (Apache-2.0, opcional, necesita Java 11+)  parrafos y titulos

Coordenadas: como PyMuPDF, origen arriba-izquierda de la CropBox, en puntos, pagina ya rotada.
"""
from __future__ import annotations

import importlib
import bisect
import io
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from collections import namedtuple
from pathlib import Path

# ----------------------------------------------------------------- dependencias
# Versiones probadas (las mismas que requirements.txt). El script NO instala nada por su
# cuenta: si falta algo, se para y dice el comando exacto para que lo instales tu.
PAQUETES = {"pdfplumber": "pdfplumber==0.11.10", "pypdfium2": "pypdfium2==5.15.2"}


def _ensure(mod, pkg):
    try:
        return importlib.import_module(mod)
    except ImportError:
        raise SystemExit(f"Falta {pkg}. Esta skill no instala nada por su cuenta. Instalalo con:\n"
                         f"    python -m pip install \"{PAQUETES[pkg]}\"\n"
                         "o todo junto: python -m pip install -r requirements.txt")


pdfplumber = _ensure("pdfplumber", "pdfplumber")
pdfium = _ensure("pypdfium2", "pypdfium2")
import pypdfium2.raw as pdfium_c                       # noqa: E402
from pdfminer.layout import (LTAnno, LTChar, LTCurve, LTFigure,  # noqa: E402
                             LTImage, LTTextBox, LTTextLine)
from PIL import Image                                  # noqa: E402

# Ligaduras tipográficas (ﬁ, ﬂ…) a letras normales: así "filtro" se encuentra con grep.
LIGADURAS = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi",
                           "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"})

NAME = "libre (pdfplumber + pypdfium2)"
# Objetos de pdfminer que se guardan entre el repaso del documento y la conversion, para no
# analizar dos veces la misma pagina (pdfminer es la parte lenta). Medido: ~1,4 KB por objeto.
# Lo que no cabe se vuelve a leer: mas lento, el resultado es el mismo.
KEEP_OBJECTS_BUDGET = 600000  # tope total en memoria (~850 MB)
KEEP_OBJECTS_MAX = 40000    # paginas con mas objetos no se guardan en memoria (planos enormes)
MAX_CELL_WORDS = 35        # mas palabras en una celda = recuadro de texto, no tabla
LAPARAMS = {"line_margin": 0.5, "char_margin": 2.0, "word_margin": 0.1,
            "boxes_flow": 0.5, "all_texts": True}
JUSTIFY_GAP_RATIO = 1.35    # trozos de una linea justificada: hueco <= 1.35 x hueco entre palabras
JUSTIFY_GAP_MAX = 1.2       # ... y nunca mas de 1.2 x la altura de la letra (columnas: no se unen)
JUSTIFY_GAP_LAST = 1.15     # entre dos palabras sueltas: <= 1.15 x el hueco anterior de esa linea
JUSTIFY_GAP_COLUMNA = 2.5   # trozos DENTRO de una columna justificada: hueco <= 2.5 x la altura
DIBUJO_MAX = 3.0            # dibujo pequeno dentro de una frase: ancho y alto <= 3 x la altura
DIBUJO_HUECO = 0.8          # ... y llena el hueco: deja <= 0.8 x la altura a cada lado
DIBUJOS_PLANO = 1000        # con mas trazos pequenos la pagina es un plano: no se buscan iconos
JUSTIFY_GAP_CRUZA = 2.0     # hueco a media frase que una linea de encima del mismo bloque cruza
JUSTIFY_GAP_LLENA = 5.0     # ... o <= 5 x la altura si los trozos llenan la columna hasta su borde
SANGRIA_MAX = 2.5           # continuacion sangrada de un elemento de lista: sangria <= 2.5 x la altura
SANGRIA_HUECO = 0.5         # ... y pegada a la linea de arriba (hueco <= 0.5 x la altura)
# OpenDataLoader PDF (opcional): reconstruye los parrafos como los maqueto el autor (lineas
# justificadas, sangrias, listas). Sus parrafos sirven de plano para juntar las lineas que
# pdfminer parte. Sin el paquete o sin Java, el motor sigue con sus propias reglas.
ODL_PAQUETE = "opendataloader-pdf==2.7.0"
ODL_TIEMPO = 60.0          # s: si Java no acaba (PDF raro), se para y siguen las reglas propias
                            # (un manual de 565 paginas tarda ~6 s; cambia con PDF_MD_ODL_TIMEOUT)
ODL_TIPOS = {"paragraph", "heading", "list item", "caption"}    # elementos con texto
ODL_SALTO = 0.8            # hueco vertical (x alto de letra) desde el que dos lineas son otro parrafo
ODL_MARGEN_X = 1.5          # pt: el rectangulo de OpenDataLoader es el de las letras, algo justo
ODL_MARGEN_Y = 0.35         # ... y en vertical, fraccion de la altura de la linea
ESPACIO_MAX = 1.35          # justificado: el hueco entre trozos no pasa de los espacios de su linea
                            # (uno menor es un espacio normal: "Para lavar" junto a "la   rueda   de")
FIN_DE_FRASE = re.compile(r"^[^\W\d_]{2,}[a-záéíóúñüàèìòùçßäëïöâêîôû]{2}\.$")  # "seco." pegado a "Guarde"
                            # (palabra de 4+ letras: no "Ref.ABC12", "Ajustes:Pantalla" ni "www.x.org")
VINETAS_LISTA = "•●▪■◦‣∙·-–"
MARCA_LISTA = re.compile(r"^(?:[%s]|\(?\d{1,3}[.)]|[a-z][.)])$" % re.escape(VINETAS_LISTA))
# lo que puede sobresalir a la izquierda de su columna: marca de lista, apartado ("1.1", "A.", "(a)") o signo
SALIENTE = re.compile(r"^(?:\d{1,2}(?:\.\d{1,2})+\.?|[A-Z][.)]|\([a-zA-Z]\)|[\u2190-\u21ff\u2500-\u27bf\ue000-\uf8ff])$")
LETRAS_SUELTAS = re.compile(r"(?<!\S)[^\W\d_](?:\s+[^\W\d_]){5,}(?!\S)")    # "l i s t o n"
NUMERO = re.compile(r"^\d+(?:[.,]\d+)?$")
CID = re.compile(r"\(cid:\d+\)")    # letra que pdfminer no sabe pasar a Unicode
GLIFO_DESCONOCIDO = "\u27e6?\u27e7"  # "⟦?⟧": dibujo de una fuente sin letra conocida (no se inventa)


# Un trozo de linea tal como lo da pdfminer. x0 y x1, de palabra a palabra; hueco, el mayor entre sus
# palabras; huecos, todos menos el fijo de detras de la vineta (que no es de justificado); letras, sus
# tamanos; marca, empieza un punto de lista; saliente, puede sobresalir de su columna; esp_ini y esp_fin,
# el PDF escribe un espacio antes o despues.
Trozo = namedtuple("Trozo", "bloque linea x0 x1 y0 y1 alto hueco huecos letras marca saliente esp_ini esp_fin texto")


def _juntar_letras(blocks, words):
    """"l i g e r o s": una palabra muy espaciada para llenar su linea, con espacios escritos entre sus
    letras, es una sola palabra. Seis o mas letras minusculas seguidas que no sean una lista (a b c d).
    Va al final, con las lineas ya unidas: pdfminer tambien parte la palabra por la mitad."""
    for b in blocks:
        for ln in b["lines"]:
            texto = "".join(s["text"] for s in ln["spans"])
            for m in reversed(list(LETRAS_SUELTAS.finditer(texto))):
                junta = re.sub(r"\s+", "", m.group())
                if not junta.islower() or list(junta) == sorted(set(junta)):
                    continue
                x0, y0, x1, y1 = ln["bbox"]
                ws = sorted((w for w in words if w[5] == b["number"] and y0 <= (w[1] + w[3]) / 2 <= y1
                             and x0 - 1 <= w[0] and w[2] <= x1 + 1), key=lambda w: w[0])
                n = len(junta)
                trozo = next((ws[k:k + n] for k in range(len(ws) - n + 1)
                              if [w[4] for w in ws[k:k + n]] == list(junta)), None)
                if not trozo:
                    continue
                nueva = (trozo[0][0], min(w[1] for w in trozo), trozo[-1][2], max(w[3] for w in trozo), junta, *trozo[0][5:])
                fuera = set(trozo)
                words = [nueva if w == trozo[0] else w for w in words if w == trozo[0] or w not in fuera]
                pos = 0
                for s in ln["spans"]:            # la palabra entera, en el tramo donde empieza
                    a, z = max(m.start() - pos, 0), m.end() - pos
                    pos += len(s["text"])
                    if z > 0 and a < len(s["text"]):
                        s["text"] = s["text"][:a] + (junta if pos - len(s["text"]) <= m.start() else "") + s["text"][z:]
    return blocks, words


class _Dibujos:
    """Imagenes y trazos pequenos de la pagina (iconos, botones), buscables por la altura de su centro."""

    def __init__(self, rects=()):
        self.filas = {}
        rects = [r for r in rects if 2 <= r[2] - r[0] <= 90 and 2 <= r[3] - r[1] <= 45]  # ni rayas ni marcos grandes
        for r in rects if len(rects) <= DIBUJOS_PLANO else ():
            self.filas.setdefault(int((r[1] + r[3]) / 20), []).append(r)

    def cerca(self, y, h):
        """Dibujos con el centro a la altura `y` de una linea de alto `h`."""
        for k in range(int((y - 0.5 * h) / 10), int((y + 0.5 * h) / 10) + 1):
            for r in self.filas.get(k, ()):
                if abs((r[1] + r[3]) / 2 - y) <= 0.5 * h and r[3] - r[1] <= DIBUJO_MAX * h:
                    yield r

    def llenan(self, a, b):
        """Un dibujo pequeno ocupa el hueco entre dos trozos de una linea (sus bbox): "vea [icono] en la tapa"."""
        h = max(a[3] - a[1], 0.1)
        rs = [r for r in self.cerca((a[1] + a[3]) / 2, h) if a[2] - 1 <= r[0] and r[2] <= b[0] + 1]
        if not rs:
            return False
        x0, x1 = min(r[0] for r in rs), max(r[2] for r in rs)
        return x1 - x0 <= DIBUJO_MAX * h and max(x0 - a[2], b[0] - x1) <= DIBUJO_HUECO * h

    def marco(self, bb):
        """Marco ajustado alrededor de un texto corto (una tecla dibujada: "[7 ZZ]"), o None."""
        h = bb[3] - bb[1]
        rs = [r for r in self.cerca((bb[1] + bb[3]) / 2, h) if r[0] <= bb[0] and bb[2] <= r[2]
              and r[2] - r[0] <= bb[2] - bb[0] + 2 * h and r[3] - r[1] <= 2 * h]
        return max(rs, key=lambda r: r[2] - r[0], default=None)


def _unir_teclas(blocks, words, dibujos):
    """"Toque la tecla [7 ZZ] para": el rotulo de una tecla dibujada es un bloque suelto, con otra
    letra. Se mete en su frase si el texto de al lado esta pegado al marco. Las celdas de una tabla
    tienen todas su marco: el texto vecino con marco no cuenta. Una letra minuscula sola es un
    icono ("i" de informacion), no una tecla."""
    if not dibujos.filas:
        return blocks, words
    lineas = []                                 # (bloque, linea, bbox de palabra a palabra, marco, empieza por marca de lista)
    por_linea = {}
    for w in words:
        por_linea.setdefault((w[5], w[6]), []).append(w)
    for bi, b in enumerate(blocks):
        for li, ln in enumerate(b["lines"]):
            ws = por_linea.get((b["number"], ln["_lno"]))
            if ws:
                bb = (min(w[0] for w in ws), ln["bbox"][1], max(w[2] for w in ws), ln["bbox"][3])
                icono = len(ws) == 1 and len(ws[0][4]) == 1 and ws[0][4].islower()
                marca = MARCA_LISTA.match(min(ws, key=lambda w: w[0])[4])
                lineas.append((bi, li, bb, None if icono else dibujos.marco(bb), marca))
    lineas.sort(key=lambda t: t[2][1] + t[2][3])
    centros = [(t[2][1] + t[2][3]) / 2 for t in lineas]
    links = []
    for (bi, li, bb, m, _), y in zip(lineas, centros):
        if not m:
            continue
        h = bb[3] - bb[1]
        for bj, lj, o, mo, marca in lineas[bisect.bisect_left(centros, y - h):bisect.bisect_right(centros, y + h)]:
            if not mo and abs((o[1] + o[3]) / 2 - y) <= 0.3 * max(h, o[3] - o[1]) and (
                    -1 <= m[0] - o[2] <= DIBUJO_HUECO * h
                    # "(9) [SCAN]" junto a "(11) [MENU]": la marca de lista abre la otra columna
                    or -1 <= o[0] - m[2] <= DIBUJO_HUECO * h and not marca):
                links.append(((bi, li), (bj, lj)))
    return _fusionar(blocks, words, links, seguir=True) if links else (blocks, words)


def _unir_lineas_justificadas(blocks, words, dibujos=_Dibujos()):
    """pdfminer parte una linea JUSTIFICADA cuando el espacio ensanchado va seguido de una letra
    estrecha (t, f, i, l, I): "• Do not modify" | "the fuel system." | "Installation, and"
    acaban en bloques distintos y el orden de lectura los descoloca. Se vuelven a unir los trozos
    que estan en la misma linea base y separados como el resto de palabras de esa linea. Dos
    columnas no se unen: su hueco es mucho mayor que el que hay entre sus palabras."""
    by_line = {}
    for w in words:
        by_line.setdefault((w[5], w[6]), []).append(w)
    info = []
    for bi, b in enumerate(blocks):
        for li, ln in enumerate(b["lines"]):
            ws = sorted(by_line.get((b["number"], ln["_lno"]), []), key=lambda w: w[0])
            if not ws:
                continue
            gaps = [q[0] - p[2] for p, q in zip(ws, ws[1:]) if q[0] > p[2]]
            y0, y1 = ln["bbox"][1], ln["bbox"][3]
            texto = "".join(s["text"] for s in ln["spans"])
            marca = bool(MARCA_LISTA.match(ws[0][4]))
            info.append(Trozo(bi, li, ws[0][0], ws[-1][2], y0, y1, max(y1 - y0, 0.1), max(gaps, default=0.0),
                              gaps[1:] if marca else gaps, {s["size"] for s in ln["spans"] if s["text"].strip()},
                              marca, marca or bool(SALIENTE.match(texto.strip())),
                              texto[:1].isspace(), texto[-1:].isspace(), texto.strip()))
    info.sort(key=lambda t: ((t.y0 + t.y1) / 2, t.x0))
    links = []
    used = set()
    columnas = _columnas(blocks)
    vecinas = _columnas_de_lineas(blocks)
    bordes = columnas + _columnas_de_lineas(blocks, 2)
    for i, a in enumerate(info):
        if i in used:
            continue
        grupo = [a]
        for j in range(i + 1, len(info)):
            c = info[j]
            if (c.y0 + c.y1) / 2 - (a.y0 + a.y1) / 2 > 0.3 * a.alto:
                break
            if (abs(c.y0 - a.y0) <= 0.3 * a.alto and abs(c.y1 - a.y1) <= 0.3 * a.alto
                    and _misma_letra(a.letras, c.letras) and j not in used):
                grupo.append(c)
                used.add(j)
        if len(grupo) < 2:
            continue
        grupo.sort(key=lambda t: t.x0)
        ini = None           # primer trozo de la linea que se esta uniendo
        last = 0.0           # hueco del ultimo enlace de esta linea: en texto justificado son iguales
        for p, q in zip(grupo, grupo[1:]):
            gap = q.x0 - p.x1
            refs = [g for g in (p.hueco, q.hueco) if g > 0]
            if refs:
                limit = JUSTIFY_GAP_RATIO * min(refs)
            elif last:
                limit = JUSTIFY_GAP_LAST * last     # dos palabras sueltas: "lit" | "if"
            else:
                limit = JUSTIFY_GAP_RATIO * 0.35 * p.alto
            if p.esp_fin and q.esp_ini and not _empieza_otra(bordes, q):
                limit *= 2                          # un espacio escrito a cada lado del hueco
            dibujo = dibujos.llenan((p.x0, p.y0, p.x1, p.y1), (q.x0, q.y0, q.x1, q.y1)) and not _empieza_otra(bordes, q)
            if 0 < gap and (dibujo or gap <= min(limit, JUSTIFY_GAP_MAX * p.alto)
                            or gap <= JUSTIFY_GAP_COLUMNA * p.alto and _en_columna(columnas, p, q)
                            # mismo hueco que el anterior, y p no toca ya el borde derecho de su columna
                            or last and abs(gap - last) <= 0.6 and not _empieza_otra(bordes, q)
                            and not _acaba_columna(info, p)
                            or gap <= JUSTIFY_GAP_CRUZA * p.alto and _huecos_iguales(info, grupo, p, q)
                            and not _empieza_otra(bordes, q)
                            or gap <= JUSTIFY_GAP_CRUZA * p.alto and _sigue_la_frase(blocks, p, q)
                            and not _empieza_otra(bordes, q) and not _acaba_columna(info, p)
                            or gap <= JUSTIFY_GAP_LLENA * p.alto and (
                                _llena_columna(columnas, grupo, p, q) or _llena_columna(vecinas, grupo, p, q, info))):
                links.append(((p.bloque, p.linea), (q.bloque, q.linea)))
                last = 0.0 if dibujo else gap
                ini = ini or p
                # la linea ya recompuesta sirve de columna a las de debajo, que pueden venir igual de rotas
                vecinas.append((ini.x0, ini.y0 - 3 * p.alto, q.x1, q.y1 + 3 * p.alto))
            else:
                last, ini = 0.0, None
    return _fusionar(blocks, words, links)


def _fusionar(blocks, words, links, block_links=(), tipos=None, seguir=False):
    """Junta trozos: cada enlace de `links` une dos lineas (y sus bloques) en una; cada enlace de
    `block_links` solo pone dos bloques en uno. `tipos`: indice de bloque -> tipo de OpenDataLoader
    ("paragraph", "heading"...), que el bloque resultante guarda en "_odl". `seguir`: las lineas
    conservan su numero ("_lno") porque otra pasada las va a seguir juntando."""
    tipos = tipos or {}
    if not links and not block_links:
        for bi, b in enumerate(blocks):
            for ln in b["lines"]:
                ln.pop("_lno", None)
            b["lines"] = _orden_visual(b["lines"])
            if bi in tipos:
                b["_odl"] = tipos[bi]
        return blocks, words

    parent = {}

    def find(k):
        parent.setdefault(k, k)
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def union(a, b):
        parent[find(a)] = find(b)

    for (ba, la), (bb, lb) in links:
        union(("b", ba), ("b", bb))             # los bloques de los trozos pasan a ser uno
        union(("l", ba, la), ("l", bb, lb))     # y los trozos, una sola linea
    for ba, bb in block_links:
        union(("b", ba), ("b", bb))
    comp = {}
    for bi in range(len(blocks)):
        comp.setdefault(find(("b", bi)), []).append(bi)
    touched = {k[0] for link in links for k in link} | {i for link in block_links for i in link}
    remap = {}                                  # (bno, lno) viejos -> (bno, lno) nuevos
    out, done = [], set()
    for bi, b in enumerate(blocks):
        members = comp[find(("b", bi))]
        if len(members) == 1 and bi not in touched:
            for ln in b["lines"]:
                remap[(b["number"], ln["_lno"])] = (b["number"], ln["_lno"])
            if bi in tipos:
                b["_odl"] = tipos[bi]
            out.append(b)
            continue
        if bi in done:
            continue
        done.update(members)
        groups = {}
        for m in members:
            for li, ln in enumerate(blocks[m]["lines"]):
                groups.setdefault(find(("l", m, li)), []).append((blocks[m]["number"], ln))
        number = min(blocks[m]["number"] for m in members)
        new_lines = []
        for parts in groups.values():
            parts.sort(key=lambda t: t[1]["bbox"][0])
            spans, olds = [], []
            for _, ln in parts:
                if spans and not spans[-1]["text"].endswith((" ", "\t")) \
                        and not ln["spans"][0]["text"].startswith((" ", "\t")):
                    spans[-1] = dict(spans[-1], text=spans[-1]["text"] + " ")
                spans += [dict(s) for s in ln["spans"]]
            for bno, ln in parts:
                olds.append((bno, ln["_lno"]))
            bb = [min(ln["bbox"][0] for _, ln in parts), min(ln["bbox"][1] for _, ln in parts),
                  max(ln["bbox"][2] for _, ln in parts), max(ln["bbox"][3] for _, ln in parts)]
            new_lines.append({"bbox": tuple(bb), "spans": spans, "dir": parts[0][1]["dir"],
                              "wmode": parts[0][1]["wmode"], "_olds": olds})
        new_lines.sort(key=lambda ln: (round(ln["bbox"][1], 1), ln["bbox"][0]))
        for lno, ln in enumerate(new_lines):
            for old in ln.pop("_olds"):
                remap[old] = (number, lno)
            ln["_lno"] = lno
        bbox = (min(blocks[m]["bbox"][0] for m in members), min(blocks[m]["bbox"][1] for m in members),
                max(blocks[m]["bbox"][2] for m in members), max(blocks[m]["bbox"][3] for m in members))
        nb = {"type": 0, "number": number, "bbox": bbox, "lines": new_lines}
        tipo = next((tipos[m] for m in sorted(members) if m in tipos), None)
        if tipo:
            nb["_odl"] = tipo
        out.append(nb)
    new_words, per_line = [], {}
    for w in words:
        k = remap.get((w[5], w[6]), (w[5], w[6]))
        per_line.setdefault(k, []).append(w)
    for k, ws in per_line.items():
        for wno, w in enumerate(sorted(ws, key=lambda w: w[0])):
            new_words.append((*w[:5], k[0], k[1], wno))
    if seguir:
        return out, new_words
    for b in out:
        for ln in b["lines"]:
            ln.pop("_lno", None)
        b["lines"] = _orden_visual(b["lines"])
    return out, new_words


def _odl_tiempo():
    """Tiempo maximo de OpenDataLoader en segundos (PDF_MD_ODL_TIMEOUT si es un numero > 0)."""
    try:
        t = float(os.environ.get("PDF_MD_ODL_TIMEOUT", ODL_TIEMPO))
    except ValueError:
        return ODL_TIEMPO
    return t if t > 0 else ODL_TIEMPO


def _odl_estructura(path):
    """({pagina 0..: [(tipo, (x0, y0, x1, y1))]}, None) con los parrafos, titulos y elementos de
    lista de OpenDataLoader en coordenadas del PDF (y hacia arriba), o (None, motivo)."""
    if os.environ.get("PDF_MD_ODL", "1") == "0":
        return None, "desactivado (PDF_MD_ODL=0)"
    try:
        odl = importlib.import_module("opendataloader_pdf")
    except ImportError:
        return None, f"falta el paquete (python -m pip install \"{ODL_PAQUETE}\")"
    if not shutil.which("java"):
        home = os.environ.get("JAVA_HOME", "")
        exe = Path(home) / "bin" / ("java.exe" if os.name == "nt" else "java")
        if not (home and exe.is_file()):
            return None, "falta Java 11+ (en el PATH o en JAVA_HOME)"
        os.environ["PATH"] = str(exe.parent) + os.pathsep + os.environ.get("PATH", "")
    tiempo = _odl_tiempo()
    with tempfile.TemporaryDirectory(prefix="pdfmd-odl-") as tmp:
        entrada = Path(tmp) / "entrada.pdf"      # ruta ASCII: Java puede fallar con acentos o simbolos
        try:
            shutil.copyfile(path, entrada)
            odl.convert(input_path=str(entrada), output_dir=tmp, format="json", quiet=True,
                        image_output="off", timeout=tiempo)   # al pasarse, mata Java
            data = json.loads((Path(tmp) / "entrada.json").read_text(encoding="utf-8"))
        except subprocess.TimeoutExpired:
            return None, f"tardaba mas de {tiempo:g} s y se ha parado"
        except Exception as e:
            return None, f"no ha podido leer el PDF ({type(e).__name__})"
    out = {}

    def walk(e):
        t = e.get("type")
        if t in ODL_TIPOS and e.get("bounding box") and e.get("page number"):
            out.setdefault(e["page number"] - 1, []).append((t, tuple(e["bounding box"])))
        if t == "table":                         # las tablas las hace la skill
            return
        for k in ("kids", "list items"):
            for c in e.get(k) or ():
                walk(c)
    walk(data)
    return out, None


def _elemento(elems, bb):
    """Indice del elemento de OpenDataLoader mas pequeno que contiene el centro de `bb`, o None."""
    cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
    my = ODL_MARGEN_Y * max(bb[3] - bb[1], 0.1)
    best = None
    for i, (_, (x0, y0, x1, y1)) in enumerate(elems):
        if x0 - ODL_MARGEN_X <= cx <= x1 + ODL_MARGEN_X and y0 - my <= cy <= y1 + my:
            area = (x1 - x0) * (y1 - y0)
            if best is None or area < best[0]:
                best = (area, i)
    return None if best is None else best[1]


def _con_odl(blocks, words, elems, dibujos=_Dibujos()):
    """Bloques con OpenDataLoader (reagrupados por sus parrafos) y bloques que no tocan ningun
    elemento suyo (cabeceras, margenes, lo que no reconoce), que siguen las reglas propias."""
    fuera = {b["number"] for b in blocks
             if all(_elemento(elems, ln["bbox"]) is None for ln in b["lines"])}
    out, out_w = _reagrupar_odl([b for b in blocks if b["number"] not in fuera],
                                [w for w in words if w[5] not in fuera], elems, dibujos)
    if fuera:
        sin, sin_w = _unir_lineas_justificadas([b for b in blocks if b["number"] in fuera],
                                               [w for w in words if w[5] in fuera], dibujos)
        sin, sin_w = _unir_sangrias(sin, sin_w)
        out, out_w = sorted(out + sin, key=lambda b: b["number"]), out_w + sin_w
    return out, out_w


def _reagrupar_odl(blocks, words, elems, dibujos=_Dibujos()):
    """Junta las lineas segun los parrafos de OpenDataLoader (`elems`: [(tipo, rect de pagina)]).
    Lineas del mismo elemento son un bloque. Trozos de la misma linea (misma altura) del mismo
    elemento son una linea si cumplen la regla del texto justificado: en una linea todos los
    espacios miden lo mismo ("enciende   la   luz": 24,9 y 24,9 pt), por grandes que sean.
    Un hueco mucho mayor que los espacios de su linea es otra columna ("pantalla     10. Ajustes");
    uno menor es un espacio normal entre trozos con espaciado distinto.
    El hueco tras un numero de lista o una vineta no cuenta (es sangria, no espacio estirado).
    Cada linea va al elemento mas pequeno que contiene su centro (un elemento de lista dentro de
    su lista)."""
    por_linea = {}
    for w in words:
        por_linea.setdefault((w[5], w[6]), []).append(w)

    def espacios(bi, li):
        """Huecos entre las palabras de un trozo (sin el que sigue a una marca de lista)."""
        ws = sorted(por_linea.get((blocks[bi]["number"], blocks[bi]["lines"][li]["_lno"]), ()),
                    key=lambda w: w[0])
        return [q[0] - p[2] for k, (p, q) in enumerate(zip(ws, ws[1:]))
                if q[0] > p[2] and not (k == 0 and MARCA_LISTA.match(p[4]))], ws

    lineas = [ln["bbox"] for b in blocks for ln in b["lines"]]
    por_elem = {}                                # elemento -> [(bloque, linea, bbox, tamano)]
    for bi, b in enumerate(blocks):
        for li, ln in enumerate(b["lines"]):
            e = _elemento(elems, ln["bbox"])
            if e is not None:
                por_elem.setdefault(e, []).append((bi, li, ln["bbox"], max(s["size"] for s in ln["spans"])))
    links, block_links, tipos = [], [], {}
    for e, ls in por_elem.items():
        for bi, *_ in ls:
            tipos.setdefault(bi, elems[e][0])
        # las lineas de un parrafo van una debajo de otra, seguidas y solapadas en horizontal: si
        # OpenDataLoader junta lineas de dos columnas, cada columna queda en su bloque, y un hueco
        # de parrafo ("TITULO" / 15 pt / "PRECAUCION") separa dos bloques aunque los junte
        for i in range(len(ls)):
            for j in range(i + 1, len(ls)):
                a, c = ls[i][2], ls[j][2]
                if (ls[i][0] != ls[j][0]
                        and min(a[2], c[2]) - max(a[0], c[0]) >= 0.5 * min(a[2] - a[0], c[2] - c[0])
                        and max(c[1] - a[3], a[1] - c[3]) <= ODL_SALTO * min(a[3] - a[1], c[3] - c[1])):
                    block_links.append((ls[i][0], ls[j][0]))
        ls = sorted(ls, key=lambda t: ((t[2][1] + t[2][3]) / 2, t[2][0]))
        filas, fila = [], [ls[0]]
        for a, c in zip(ls, ls[1:]):
            h = max(min(a[2][3] - a[2][1], c[2][3] - c[2][1]), 0.1)
            if abs((a[2][1] + a[2][3]) - (c[2][1] + c[2][3])) / 2 <= 0.3 * h and abs(a[3] - c[3]) <= 0.6:
                fila.append(c)
            else:
                filas.append(fila)
                fila = [c]
        filas.append(fila)
        for fila in filas:
            if len(fila) < 2:
                continue
            fila.sort(key=lambda t: t[2][0])
            internos, bordes, puntos = [], [], []
            for t in fila:
                g, ws = espacios(t[0], t[1])
                internos += g
                # de palabra a palabra: la caja de la linea incluye el espacio final ("palabra ")
                x0, x1 = (ws[0][0], ws[-1][2]) if ws else (t[2][0], t[2][2])
                bordes.append((x0, t[2][1], x1, t[2][3]))
                puntos.append(bool(ws and MARCA_LISTA.match(ws[0][4])))
                if t is fila[0]:                 # primer trozo que es solo una marca de lista
                    marca0 = puntos[0] and not g
            # si lo de al lado es otro punto de lista, es otra columna: "(9) Canal     (11) Menu"
            entre = [(bordes[k + 1][0] - bordes[k][2], k == 0 and marca0 and not puntos[1]) for k in range(len(fila) - 1)]
            ref = sorted(internos + [g for g, m in entre if not m])
            med = ref[len(ref) // 2] if ref else 0
            h = max(fila[0][2][3] - fila[0][2][1], 0.1)
            tope = ESPACIO_MAX * med if len(ref) > 1 else JUSTIFY_GAP_LLENA * h
            for k, ((gap, marca), a, c) in enumerate(zip(entre, fila, fila[1:])):
                if gap < -1:
                    continue
                # los codigos de tres fotos en fila tambien estan a la misma distancia, y unirlos juntaba las tres
                # columnas de debajo: si una linea cercana empieza en medio de un hueco enorme y pasa por debajo del
                # trozo siguiente, es otra columna (no el "10" bajo el "9" de un indice ni otra palabra estirada)
                otra = gap > JUSTIFY_GAP_LLENA * h and any(
                    bordes[k][2] < x0 < bordes[k + 1][0] - 2 * h and x1 > bordes[k + 1][0]
                    and 0.5 * h < abs(y0 - a[2][1]) <= 4 * h for x0, y0, x1, _ in lineas)
                if marca or dibujos.llenan(bordes[k], bordes[k + 1]) or ref and gap <= tope and not otra:
                    links.append(((a[0], a[1]), (c[0], c[1])))
    return _fusionar(blocks, words, links, block_links, tipos)


def _columnas(blocks):
    """Rectangulos de los bloques que son columna justificada: al menos dos lineas de todo su ancho."""
    out = []
    for b in blocks:
        x0, _, x1, _ = b["bbox"]
        if sum(1 for ln in b["lines"] if ln["bbox"][2] - ln["bbox"][0] >= 0.9 * (x1 - x0)) >= 2:
            out.append(b["bbox"])
    return out


def _misma_letra(a, b):
    """Los dos trozos tienen texto del mismo tamano. Se miran todos sus tamanos: una vineta ("•" de
    11 con texto de 10) o un signo ("›››") de otra letra no separa la frase."""
    return any(abs(x - y) <= 0.6 for x in a for y in b)


def _empieza_otra(columnas, q):
    """q empieza un punto de lista o esta en el borde izquierdo de una columna."""
    return q.marca or any(abs(c[0] - q.x0) <= 0.5 * q.alto and c[1] <= (q.y0 + q.y1) / 2 <= c[3] for c in columnas)


def _acaba_columna(info, p):
    """Otra linea cercana acaba en el mismo borde derecho que p: p ya es el final de su linea."""
    return any(abs(o.x1 - p.x1) <= 1 and 0.5 * p.alto < abs(o.y0 - p.y0) <= 4 * p.alto for o in info)


def _fila_de_tabla(info, trozos):
    """Los trozos de la linea son celdas: todos los siguientes al primero empiezan en mayuscula o
    numero, o en la misma x que los de otra linea cercana que no dice lo mismo."""
    a, resto = trozos[0], trozos[1:]
    if all(t.texto[0].isupper() or t.texto[0].isdigit() for t in resto):
        return True
    filas = {}
    for o in info:
        if 0.5 * a.alto < abs(o.y0 - a.y0) <= 4 * a.alto:
            filas.setdefault(round(o.y0), []).append(o)
    return any(all(any(abs(o.x0 - t.x0) <= 1 and o.texto != t.texto for o in f) for t in resto) for f in filas.values())


def _huecos_iguales(info, grupo, p, q):
    """p y q son parte de tres palabras sueltas seguidas a la misma distancia exacta, que siguen en minuscula y no
    son una tabla: es una linea justificada aunque no se vea su columna ("Carros   pintados   con")."""
    i = grupo.index(p)
    return any(len(t) == 3 and abs((t[1].x0 - t[0].x1) - (t[2].x0 - t[1].x1)) <= 0.3
               and not any(c.hueco for c in t) and t[1].texto[0].islower() and t[2].texto[0].islower() and not _fila_de_tabla(info, t)
               for t in (grupo[max(i - 1, 0):i + 2], grupo[i:i + 3]))


def _sigue_la_frase(blocks, p, q):
    """q sigue la frase de p (p no acaba en signo y q empieza en minuscula) y la linea de encima, del
    mismo bloque que p, pasa de largo por el hueco: no es la separacion entre dos columnas."""
    if not (p.texto[-1].isalpha() and q.texto[0].islower()):
        return False
    return any(0 <= p.y0 - ln["bbox"][3] <= 0.6 * p.alto and ln["bbox"][0] <= p.x1
               and ln["bbox"][2] >= (q.x0 + q.x1) / 2 for ln in blocks[p.bloque]["lines"])


def _columnas_de_lineas(blocks, minimo=1):
    """Columnas vistas por sus lineas, de cualquier bloque: lineas cercanas que acaban en el mismo
    borde derecho y empiezan en el mismo izquierdo (o con la sangria de una lista: el punto sale mas a
    la izquierda que su continuacion). Sirve cuando pdfminer reparte un parrafo en varios bloques o el
    texto rodea un dibujo. Incluye tres lineas por encima y por debajo. Puede salir de una sola linea:
    por eso solo vale si ademas todos los huecos son iguales (`iguales` en _llena_columna)."""
    lineas = sorted((ln["bbox"] for b in blocks for ln in b["lines"]), key=lambda r: r[1])
    abiertas, out = [], []                      # [x0, y0, x1, y1, altura, lineas]
    for x0, y0, x1, y1 in lineas:
        h = y1 - y0
        if x1 - x0 < 6 * h:
            continue
        for c in [c for c in abiertas if y0 - c[3] > 3 * h]:
            abiertas.remove(c)
            out.append(c)
        c = next((c for c in abiertas if abs(c[2] - x1) <= 1 and abs(c[0] - x0) <= SANGRIA_MAX * h), None)
        if c:
            c[0], c[3], c[5] = min(c[0], x0), max(c[3], y1), c[5] + 1
        else:
            abiertas.append([x0, y0, x1, y1, h, 1])
    return [(c[0], c[1] - 3 * c[4], c[2], c[3] + 3 * c[4]) for c in out + abiertas if c[5] >= minimo]


def _en_columna(columnas, p, q):
    """Los trozos p y q (misma linea base) caben dentro de una columna justificada (de cualquier
    bloque: en "• Para   lavar   la rueda de" la columna es el bloque del tercer trozo). Asi, en
    columnas estrechas, una palabra separada por un espacio muy ensanchado se une aunque el hueco
    sea grande; dos columnas no se unen (la otra queda fuera del ancho)."""
    y = (p.y0 + p.y1) / 2
    return any(x0 - 1 <= p.x0 and q.x1 <= x1 + 1 and y0 <= y <= y1 for x0, y0, x1, y1 in columnas)


def _llena_columna(columnas, grupo, p, q, iguales=None):
    """Los trozos de la linea que caben en la columna de p y q la llenan: el primero empieza en su
    borde izquierdo (con la sangria de una lista, o sobresaliendo como el numero "1." de una
    sangria francesa) y el ultimo acaba en el derecho. Es una linea justificada con muy pocas
    palabras ("enciende   la   luz"): sus huecos son enormes, pero no son dos columnas. Solo
    sobresale una marca de lista: la ultima palabra de la columna vecina ("gire   la") tambien
    queda a esa distancia, y unirla mezclaba las dos columnas. `iguales` (las lineas de la pagina):
    ademas, todos los huecos de la linea miden lo mismo (como minimo dos), que es lo que hace el
    justificado, y los trozos no son las celdas de una tabla."""
    y = (p.y0 + p.y1) / 2
    margen = SANGRIA_MAX * p.alto
    borde = 0.5 * p.alto if iguales else 1
    for x0, y0, x1, y1 in columnas:
        dentro = [g for g in grupo if x0 - (margen if g.saliente else 1) <= g.x0 and g.x1 <= x1 + borde]
        if not (p in dentro and q in dentro and y0 <= y <= y1):
            continue
        huecos = [b.x0 - a.x1 for a, b in zip(dentro, dentro[1:])] + [h for g in dentro for h in g.huecos]
        if iguales and (len(huecos) < 2 or max(huecos) - min(huecos) > 0.6):
            continue
        if abs(dentro[0].x0 - x0) <= margen and dentro[-1].x1 >= x1 - 1.5 and not (
                iguales and _fila_de_tabla(iguales, dentro)):
            return True
    return False


def _unir_sangrias(blocks, words):
    """pdfminer separa en otro bloque la continuacion sangrada de un elemento de lista
    ("- Pieza que lleve barniz" / "(Bz),"): no esta alineada a la izquierda con la linea de arriba.
    Se vuelve a pegar al bloque de arriba si esta justo debajo (sin hueco de parrafo), algo mas
    a la derecha, dentro de su ancho, con la misma letra y sin empezar por vineta o numero."""
    if len(blocks) < 2:
        return blocks, words
    def size(ln):
        return max(s["size"] for s in ln["spans"])
    def ultima(b):
        return max(b["lines"], key=lambda ln: ln["bbox"][3])
    def primera(b):
        return min(b["lines"], key=lambda ln: (ln["bbox"][1], ln["bbox"][0]))
    raiz = {}
    def find(i):
        while raiz.get(i, i) != i:
            i = raiz[i]
        return i
    orden = sorted(range(len(blocks)), key=lambda i: blocks[i]["bbox"][1])
    fondos = sorted(range(len(blocks)), key=lambda i: blocks[i]["bbox"][3])
    claves = [blocks[i]["bbox"][3] for i in fondos]
    ultimo_lno = {}                             # bno -> mayor numero de linea de sus palabras
    for w in words:
        ultimo_lno[w[5]] = max(ultimo_lno.get(w[5], 0), w[6])
    movidas = {}                                # bno del bloque pegado -> (bno destino, desplazamiento)
    for ci in orden:
        c = blocks[ci]
        ln0 = primera(c)
        h = max(ln0["bbox"][3] - ln0["bbox"][1], 0.1)
        t0 = "".join(s["text"] for s in ln0["spans"]).lstrip()
        if not t0 or t0[0] in VINETAS_LISTA or re.match(r"\d+[.)]\s", t0):
            continue
        ini = bisect.bisect_left(claves, c["bbox"][1] - SANGRIA_HUECO * h - 0.3 * h)
        fin = bisect.bisect_right(claves, c["bbox"][1] + 0.3 * h)
        for k in range(ini, fin):
            ai = find(fondos[k])
            if ai == ci or find(ci) == ai:
                continue
            a = blocks[ai]
            al = ultima(a)
            hueco = c["bbox"][1] - al["bbox"][3]
            if (-0.3 * h <= hueco <= SANGRIA_HUECO * h
                    and al["bbox"][0] + 2 <= c["bbox"][0] <= al["bbox"][0] + SANGRIA_MAX * h
                    and c["bbox"][2] <= a["bbox"][2] + 1
                    and al["bbox"][2] >= a["bbox"][2] - 0.5 * h
                    and abs(size(al) - size(ln0)) <= 0.6):
                base = 1 + max(ultimo_lno.get(a["number"], 0), len(a["lines"]))
                movidas[c["number"]] = (a["number"], base)
                ultimo_lno[a["number"]] = base + ultimo_lno.get(c["number"], 0)
                for bno, (dst, off) in list(movidas.items()):   # lo ya pegado a c va ahora a a
                    if dst == c["number"]:
                        movidas[bno] = (a["number"], base + off)
                a["lines"] = _orden_visual(a["lines"] + c["lines"])
                a["bbox"] = (min(a["bbox"][0], c["bbox"][0]), min(a["bbox"][1], c["bbox"][1]),
                             max(a["bbox"][2], c["bbox"][2]), max(a["bbox"][3], c["bbox"][3]))
                c["lines"] = []
                raiz[ci] = ai
                break
    if movidas:      # una sola pasada: las palabras del bloque pegado pasan a su destino
        words = [(*w[:5], movidas[w[5]][0], movidas[w[5]][1] + w[6], w[7]) if w[5] in movidas else w
                 for w in words]
    return [b for b in blocks if b["lines"]], words


def _orden_visual(lines):
    """Lineas de un bloque en orden de lectura: de arriba abajo y, en la misma fila, de izquierda
    a derecha. pdfminer ordena por el borde superior y en un indice deja "Front panel ... 26"
    delante de su numero "5.1.1" (los digitos son un poco mas bajos que las mayusculas)."""
    if len(lines) < 2:
        return lines
    ls = sorted(lines, key=lambda ln: (ln["bbox"][1] + ln["bbox"][3]) / 2)
    filas, fila, ref = [], [ls[0]], ls[0]
    for ln in ls[1:]:
        h = min(ref["bbox"][3] - ref["bbox"][1], ln["bbox"][3] - ln["bbox"][1])
        if abs((ln["bbox"][1] + ln["bbox"][3]) - (ref["bbox"][1] + ref["bbox"][3])) / 2 <= 0.3 * max(h, 0.1):
            fila.append(ln)
        else:
            filas.append(fila)
            fila, ref = [ln], ln
    filas.append(fila)
    return [ln for f in filas for ln in sorted(f, key=lambda ln: ln["bbox"][0])]


# ----------------------------------------------------------------- geometria
class Point:
    __slots__ = ("x", "y")

    def __init__(self, x, y):
        self.x, self.y = float(x), float(y)


class Rect:
    __slots__ = ("x0", "y0", "x1", "y1")

    def __init__(self, *a):
        if len(a) == 1:
            a = tuple(a[0])
        if len(a) == 0:
            a = (0, 0, 0, 0)
        self.x0, self.y0, self.x1, self.y1 = (float(v) for v in a[:4])

    # --- como PyMuPDF
    width = property(lambda s: max(0.0, s.x1 - s.x0))
    height = property(lambda s: max(0.0, s.y1 - s.y0))
    is_empty = property(lambda s: s.x0 >= s.x1 or s.y0 >= s.y1)
    tl = property(lambda s: Point(s.x0, s.y0))
    br = property(lambda s: Point(s.x1, s.y1))

    def get_area(self):
        return 0.0 if self.is_empty else (self.x1 - self.x0) * (self.y1 - self.y0)

    def __iter__(self):
        return iter((self.x0, self.y0, self.x1, self.y1))

    def __len__(self):
        return 4

    def __getitem__(self, i):
        return (self.x0, self.y0, self.x1, self.y1)[i]

    def __repr__(self):
        return f"Rect({self.x0:.1f}, {self.y0:.1f}, {self.x1:.1f}, {self.y1:.1f})"

    def __eq__(self, o):
        try:
            return tuple(self) == tuple(o)
        except TypeError:
            return False

    def __pos__(self):
        return Rect(self)

    def __and__(self, o):
        o = o if isinstance(o, Rect) else Rect(o)
        return Rect(max(self.x0, o.x0), max(self.y0, o.y0), min(self.x1, o.x1), min(self.y1, o.y1))

    def __or__(self, o):
        if isinstance(o, Point):
            return Rect(min(self.x0, o.x), min(self.y0, o.y), max(self.x1, o.x), max(self.y1, o.y))
        o = o if isinstance(o, Rect) else Rect(o)
        if o.is_empty:
            return Rect(self)
        if self.is_empty:
            return Rect(o)
        return Rect(min(self.x0, o.x0), min(self.y0, o.y0), max(self.x1, o.x1), max(self.y1, o.y1))

    def __ior__(self, o):
        """r |= otro: en el sitio, como PyMuPDF (el script cuenta con que la figura crezca)."""
        u = self | o
        self.x0, self.y0, self.x1, self.y1 = u.x0, u.y0, u.x1, u.y1
        return self

    def __hash__(self):
        return id(self)

    def intersects(self, o):
        o = o if isinstance(o, Rect) else Rect(o)
        if self.is_empty or o.is_empty:
            return False
        return self.x0 < o.x1 and o.x0 < self.x1 and self.y0 < o.y1 and o.y0 < self.y1

    def contains(self, p):
        if isinstance(p, Point):
            return self.x0 <= p.x <= self.x1 and self.y0 <= p.y <= self.y1
        r = p if isinstance(p, Rect) else Rect(p)
        return self.x0 <= r.x0 and self.y0 <= r.y0 and r.x1 <= self.x1 and r.y1 <= self.y1


# ----------------------------------------------------------------- imagenes
class _Colorspace:
    def __init__(self, n):
        self.n = n


csRGB = _Colorspace(3)


class Pixmap:
    """Pixmap minimo: Pixmap(doc, xref) | Pixmap(csRGB, pix) | page.get_pixmap()."""

    def __init__(self, a, b=None):
        if isinstance(a, Document):
            img = a._image_pil(b)
        elif isinstance(a, _Colorspace):
            img = b.img.convert("RGB")
        elif isinstance(a, Pixmap):              # Pixmap(pix, mask): sin smask en este motor
            img = a.img
        else:
            img = a
        self._set(img)

    def _set(self, img):
        self.img = img
        self.width, self.height = img.size
        n = {"L": 1, "1": 1, "RGB": 3, "RGBA": 3, "P": 3, "CMYK": 4}.get(img.mode, 3)
        self.colorspace = _Colorspace(n)

    @property
    def samples(self):
        return self.img.convert("RGB").tobytes()

    def tobytes(self, fmt="png"):
        buf = io.BytesIO()
        self.img.save(buf, "PNG")
        return buf.getvalue()


# ----------------------------------------------------------------- tablas
class _Row:
    def __init__(self, row, off):
        ox, oy = off
        self.cells = [None if c is None else (c[0] - ox, c[1] - oy, c[2] - ox, c[3] - oy) for c in row.cells]
        b = row.bbox
        self.bbox = (b[0] - ox, b[1] - oy, b[2] - ox, b[3] - oy)


class _Table:
    def __init__(self, t, off, cids=None):
        ox, oy = off
        self._t = t
        self._cids = cids or {}
        b = t.bbox
        self.bbox = (b[0] - ox, b[1] - oy, b[2] - ox, b[3] - oy)
        self.rows = [_Row(r, off) for r in t.rows]
        self.row_count = len(self.rows)
        self.col_count = max((len(r.cells) for r in self.rows), default=0)

    def extract(self):
        """Si una celda trae "(cid:N)" (pagina releida sin pasar por el texto), se usa la letra ya
        averiguada para ese codigo si es la misma en todas las fuentes; si no, GLIFO_DESCONOCIDO."""
        def letra(m):
            vals = {v for (_, t), v in self._cids.items() if t == m.group()}
            return vals.pop() if len(vals) == 1 and None not in vals else GLIFO_DESCONOCIDO
        return [[CID.sub(letra, c) if c else c for c in fila] for fila in self._t.extract()]


class _TableFinder:
    def __init__(self, tables):
        self.tables = tables


# ----------------------------------------------------------------- pagina
def _fill_rgb(o):
    """Color de relleno de un dibujo de pdfplumber como RGB 0-1 (igual que "fill" en PyMuPDF).
    None si no esta relleno o si es un patron/degradado."""
    if not o.get("fill"):
        return None
    c = o.get("non_stroking_color")
    if c is None:
        return (0.0, 0.0, 0.0)                       # color por defecto del PDF: negro
    if isinstance(c, (int, float)):
        c = (c,)
    try:
        c = tuple(float(v) for v in c)
    except (TypeError, ValueError):
        return None
    if len(c) == 1:
        return (c[0],) * 3
    if len(c) == 3:
        return c
    if len(c) == 4:                                  # CMYK
        k = 1 - c[3]
        return ((1 - c[0]) * k, (1 - c[1]) * k, (1 - c[2]) * k)
    return None


def _clean_font(name):
    if isinstance(name, bytes):
        name = name.decode("latin-1", "replace")
    return re.sub(r"^[A-Z]{6}\+", "", name or "")


class Page:
    def __init__(self, doc, index):
        self.parent = doc
        self.number = index
        self._pl = doc._pl.pages[index]
        cb = self._pl.cropbox
        self._off = (cb[0], cb[1])
        self.rect = Rect(0, 0, cb[2] - cb[0], cb[3] - cb[1])
        self._text = None        # (blocks, words) en cache
        self._drawings = None
        self._keep_objects = False   # objetos de pdfplumber guardados tras el 1.er analisis
        self._n_obj = 0
        self._used = False           # ya se buscaron tablas/dibujos: se puede soltar

    # --- conversion de coordenadas de pdfplumber a las de la pagina
    def _r(self, x0, top, x1, bottom):
        ox, oy = self._off
        return (x0 - ox, top - oy, x1 - ox, bottom - oy)

    def _heavy(self):
        """El documento solo guarda en memoria el analisis de la ultima pagina usada."""
        self.parent._touch(self.number)
        return self._pl

    # --- texto
    def _build_text(self):
        pl = self._heavy()
        layout = pl.layout
        H = pl.mediabox[3] - pl.mediabox[1]      # pdfminer: y hacia arriba sobre la MediaBox rotada
        mx0, my0 = pl.mediabox[0], pl.mediabox[1]

        def box(o):
            return self._r(o.x0 + mx0, H - o.y1 + my0, o.x1 + mx0, H - o.y0 + my0)

        boxes, trazos = [], []

        def walk(obj):
            for o in obj:
                if isinstance(o, LTTextBox):
                    boxes.append(o)
                elif isinstance(o, (LTImage, LTCurve)):
                    trazos.append(box(o))
                elif isinstance(o, LTFigure):
                    walk(o)
        walk(layout)

        blocks, words = [], []
        seen = {}        # (letra, x, y) -> posiciones: la "falsa negrita" dibuja cada letra
                         # dos veces casi en el mismo sitio (desplazada < 1/4 de su anchura)

        W, Hp = self.rect.width, self.rect.height

        def dup(t, bb):
            # fuera de la hoja (texto colocado mas alla del borde): no se ve, como en PyMuPDF
            cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
            if not (0 <= cx <= W and 0 <= cy <= Hp):
                return True
            if t.isspace():
                return False
            x, y = round(bb[0]), round(bb[1])
            tol_x = max(0.05, 0.25 * (bb[2] - bb[0]))
            tol_y = max(0.05, 0.25 * (bb[3] - bb[1]))
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for px, py in seen.get((t, x + dx, y + dy), ()):
                        if abs(px - bb[0]) <= tol_x and abs(py - bb[1]) <= tol_y:
                            return True
            seen.setdefault((t, x, y), []).append((bb[0], bb[1]))
            return False

        # texto girado: se recoge de TODA la pagina (pdfminer deja sus espacios fuera de los
        # bloques de texto y sin ellos "4 x 81,5 = 326" se leeria "4x81,5=326")
        rotated = []

        def walk_rot(obj):
            for o in obj:
                if isinstance(o, LTChar):
                    if not o.upright:
                        rotated.append(o)
                elif isinstance(o, (LTTextBox, LTTextLine, LTFigure)) or type(o).__name__ in (
                        "LTTextGroupLRTB", "LTTextGroupTBRL"):
                    walk_rot(o)
        walk_rot(layout)

        for bno, tb in enumerate(boxes):
            lines = []
            for lno, tl in enumerate(x for x in tb if isinstance(x, LTTextLine)):
                spans, cur = [], None
                wcur, wno = None, 0
                for ch in tl:
                    if isinstance(ch, LTChar):
                        if not ch.upright:          # texto girado (cotas de planos): aparte
                            continue
                        t = ch.get_text().translate(LIGADURAS)
                        if CID.fullmatch(t):
                            t = ch._text = self._letra_de_cid(ch)
                        bb = box(ch)
                        if dup(t, bb):
                            continue
                        # despues de un punto de frase siempre va espacio, aunque el PDF no lo
                        # escriba ("seco.Guarde"): minuscula + punto + mayuscula
                        if wcur and t[:1].isupper() and FIN_DE_FRASE.search(wcur["t"]):
                            words.append((*wcur["bb"], wcur["t"], bno, lno, wno))
                            wno += 1
                            wcur = None
                            if cur is not None:
                                cur["text"] += " "
                        font = _clean_font(ch.fontname)
                        size = round(ch.size, 2)
                        if cur is None or cur["font"] != font or abs(cur["size"] - size) > 0.05:
                            bold = "bold" in font.lower() or "black" in font.lower() or "heavy" in font.lower()
                            cur = {"text": "", "font": font, "size": size, "flags": 16 if bold else 0,
                                   "bbox": list(bb)}
                            spans.append(cur)
                        cur["text"] += t
                        b = cur["bbox"]
                        cur["bbox"] = [min(b[0], bb[0]), min(b[1], bb[1]), max(b[2], bb[2]), max(b[3], bb[3])]
                        if t.isspace():
                            if wcur:
                                words.append((*wcur["bb"], wcur["t"], bno, lno, wno))
                                wno += 1
                            wcur = None
                        else:
                            if wcur is None:
                                wcur = {"t": "", "bb": list(bb)}
                            wcur["t"] += t
                            w = wcur["bb"]
                            wcur["bb"] = [min(w[0], bb[0]), min(w[1], bb[1]), max(w[2], bb[2]), max(w[3], bb[3])]
                    elif isinstance(ch, LTAnno):
                        t = ch.get_text()
                        if t == "\n":
                            continue
                        if cur is not None:
                            cur["text"] += t
                        if t.isspace() and wcur:
                            words.append((*wcur["bb"], wcur["t"], bno, lno, wno))
                            wno += 1
                            wcur = None
                if wcur:
                    words.append((*wcur["bb"], wcur["t"], bno, lno, wno))
                for s in spans:
                    s["bbox"] = tuple(s["bbox"])
                if spans:
                    lines.append({"bbox": box(tl), "spans": spans, "dir": (1, 0), "wmode": 0, "_lno": lno})
            if lines:
                blocks.append({"type": 0, "number": bno, "bbox": box(tb), "lines": lines})
        dibujos = _Dibujos(trazos)
        blocks, words = _unir_teclas(blocks, words, dibujos)
        elems = self.parent._odl_pagina(self.number, pl, H, mx0, my0, self._off) if blocks else None
        if elems:
            blocks, words = _con_odl(blocks, words, elems, dibujos)
        else:
            blocks, words = _unir_lineas_justificadas(blocks, words, dibujos)
            blocks, words = _unir_sangrias(blocks, words)
        blocks, words = _juntar_letras(blocks, words)
        self._rotated_lines(rotated, blocks, words, box, dup, len(boxes))
        self._text = (blocks, words)
        # tablas y dibujos usaran los objetos de la pagina: se sacan ya del analisis hecho
        # (si no, pdfminer volveria a leer la pagina entera) y se suelta el arbol de layout
        self._keep_objects = False
        try:
            n_obj = sum(len(v) for v in pl.objects.values())
            d = self.parent
            if n_obj <= KEEP_OBJECTS_MAX and d._kept_objects + n_obj <= KEEP_OBJECTS_BUDGET:
                self._keep_objects, self._n_obj = True, n_obj
                d._kept_objects += n_obj
        except Exception:
            pass
        if hasattr(pl, "_layout"):
            del pl._layout

    @staticmethod
    def _rotated_lines(chars, blocks, words, box, dup, bno):
        """pdfminer parte el texto girado (p. ej. cotas a 90 grados) en letras sueltas.
        Se agrupa como PyMuPDF: misma direccion y misma linea base, en orden de lectura
        a lo largo de su direccion. Cada linea girada es un bloque propio."""
        groups = {}
        for ch in chars:
            a, b = ch.matrix[0], ch.matrix[1]
            n = math.hypot(a, b) or 1.0
            ux, uy = a / n, b / n                       # direccion de escritura (pdfminer: y arriba)
            ox, oy = ch.matrix[4], ch.matrix[5]          # origen de la letra
            along = ox * ux + oy * uy
            perp = -ox * uy + oy * ux
            ang = round(math.degrees(math.atan2(uy, ux)))
            size = max(n, 0.1)                          # tamano real = escala de la matriz
            groups.setdefault((ang, round(perp / (0.3 * size))), []).append((along, ch, size, (ux, uy)))
        for (ang, _), items in sorted(groups.items(), key=lambda kv: kv[0]):
            items.sort(key=lambda it: it[0])
            runs, run, end = [], [], None
            for along, ch, size, u in items:
                adv = abs(ch.adv) * size if ch.adv else size * 0.5   # adv viene en unidades de fuente
                if run and along - end > 3 * size:          # hueco grande: otra linea
                    runs.append(run)
                    run = []
                run.append((along, ch, size, adv, end))
                end = along + adv
            if run:
                runs.append(run)
            for run in runs:
                text, wds, wcur, bbl = "", [], None, None
                for along, ch, size, adv, prev_end in run:
                    t = CID.sub(GLIFO_DESCONOCIDO, ch.get_text().translate(LIGADURAS))
                    bb = box(ch)
                    if dup(t, bb):
                        continue
                    if prev_end is not None and along - prev_end > 0.25 * size and wcur:
                        wds.append(wcur)
                        wcur = None
                        text += " "
                    if t.isspace():
                        if wcur:
                            wds.append(wcur)
                        wcur = None
                        text += " "
                        continue
                    text += t
                    if wcur is None:
                        wcur = {"t": "", "bb": list(bb)}
                    wcur["t"] += t
                    w = wcur["bb"]
                    wcur["bb"] = [min(w[0], bb[0]), min(w[1], bb[1]), max(w[2], bb[2]), max(w[3], bb[3])]
                    bbl = bb if bbl is None else (min(bbl[0], bb[0]), min(bbl[1], bb[1]),
                                                  max(bbl[2], bb[2]), max(bbl[3], bb[3]))
                if wcur:
                    wds.append(wcur)
                text = " ".join(text.split())
                if not text or bbl is None:
                    continue
                ch0 = run[0][1]
                font = _clean_font(ch0.fontname)
                bold = "bold" in font.lower()
                na = math.hypot(ch0.matrix[0], ch0.matrix[1]) or 1.0
                u = (ch0.matrix[0] / na, ch0.matrix[1] / na)
                span = {"text": text, "font": font, "size": round(run[0][2], 2), "flags": 16 if bold else 0,
                        "bbox": tuple(bbl)}
                blocks.append({"type": 0, "number": bno, "bbox": tuple(bbl),
                               "lines": [{"bbox": tuple(bbl), "spans": [span], "dir": (u[0], -u[1]), "wmode": 0}]})
                for wno, w in enumerate(wds):
                    words.append((*w["bb"], w["t"], bno, 0, wno))
                bno += 1

    def _letra_de_cid(self, ch):
        """Letra de un codigo que pdfminer da como "(cid:N)". Se pregunta a PDFium, que sigue la
        norma (en WinAnsiEncoding los codigos sin asignar son la vineta) y la codificacion propia
        de la fuente incrustada. Si tampoco lo sabe: GLIFO_DESCONOCIDO. Se recuerda por fuente."""
        d = self.parent
        key = (ch.fontname, ch.get_text())
        if key not in d._cids:
            c = None
            pl = self._pl
            if (pl.rotation or 0) % 360:      # pagina girada: no se pregunta ni se recuerda
                return GLIFO_DESCONOCIDO
            try:
                tp = d._pdfium_page(self.number).get_textpage()
                try:
                    tol = max(ch.size, 1.0) / 2
                    i = tp.get_index((ch.x0 + ch.x1) / 2 + pl.mediabox[0],
                                     (ch.y0 + ch.y1) / 2 + pl.mediabox[1], tol, tol)
                    if i is not None and i >= 0:
                        l, _, r, _ = tp.get_charbox(i, loose=True)
                        if l - 1 <= (ch.x0 + ch.x1) / 2 + pl.mediabox[0] <= r + 1:
                            c = tp.get_text_range(i, 1)
                finally:
                    tp.close()
            except Exception:
                c = None
            n = int(ch.get_text()[5:-1])
            # PDFium devuelve el propio codigo (chr(N)) cuando tampoco sabe la letra: no se inventa
            if not c or len(c) != 1 or not c.isprintable() or c.isspace() or c == "\ufffd" or ord(c) == n:
                c = None
            d._cids[key] = c
        return d._cids[key] or GLIFO_DESCONOCIDO

    def get_text(self, kind="text", sort=False, **kw):
        if self._text is None:
            self._build_text()
        blocks, words = self._text
        if kind == "dict":
            bl = sorted(blocks, key=lambda b: (round(b["bbox"][1], 1), b["bbox"][0])) if sort else blocks
            return {"width": self.rect.width, "height": self.rect.height, "blocks": bl}
        if kind == "words":
            return list(words)
        return "\n".join("".join(s["text"] for s in ln["spans"]) for b in blocks for ln in b["lines"])

    # --- dibujos vectoriales
    def get_drawings(self):
        self._used = True
        if self._drawings is None:
            pl = self._heavy()
            out = []
            for o in pl.rects:
                out.append({"rect": Rect(self._r(o["x0"], o["top"], o["x1"], o["bottom"])), "items": [("re",)],
                            "fill": _fill_rgb(o)})
            for o in pl.lines:
                out.append({"rect": Rect(self._r(o["x0"], o["top"], o["x1"], o["bottom"])), "items": [("l",)],
                            "fill": None})
            for o in pl.curves:
                n = max(1, len(o.get("pts") or ()) - 1)
                out.append({"rect": Rect(self._r(o["x0"], o["top"], o["x1"], o["bottom"])), "items": [("c",)] * n,
                            "fill": _fill_rgb(o)})
            self._drawings = out
        return self._drawings

    def cluster_drawings(self, clip=None, drawings=None, x_tolerance=3, y_tolerance=3, final_filter=True):
        """Misma idea que PyMuPDF: une los trazos vecinos (a <= 3 pt) en un rectangulo.
        Union-find con rejilla espacial: lineal aunque haya 100.000 trazos."""
        area = Rect(clip) if clip is not None else self.rect
        if drawings is None:
            drawings = self.get_drawings()
        rs = [d["rect"] for d in drawings
              if d["rect"].x0 >= area.x0 and d["rect"].x1 <= area.x1
              and d["rect"].y0 >= area.y0 and d["rect"].y1 <= area.y1]
        if not rs:
            return []
        # Igual que PyMuPDF: un grupo crece con todo trazo que toque (a <= 3 pt) su rectangulo.
        # Barrido ordenado por x: casi lineal aunque haya decenas de miles de trazos juntos.
        boxes = sorted({(r.x0, r.y0, r.x1, r.y1) for r in rs})
        tx, ty = x_tolerance, y_tolerance
        changed = True
        while changed:
            changed = False
            boxes.sort()
            out, active = [], []
            for b in boxes:
                active = [k for k in active if out[k][2] + tx >= b[0]]
                hit = None
                for k in active:
                    o = out[k]
                    if not (o[2] < b[0] - tx or o[0] > b[2] + tx or o[3] < b[1] - ty or o[1] > b[3] + ty):
                        hit = k
                        break
                if hit is None:
                    out.append(b)
                    active.append(len(out) - 1)
                else:
                    o = out[hit]
                    out[hit] = (min(o[0], b[0]), min(o[1], b[1]), max(o[2], b[2]), max(o[3], b[3]))
                    changed = True
            boxes = out
        groups = {i: b for i, b in enumerate(boxes)}
        out = sorted((Rect(b) for b in set(groups.values())), key=lambda r: (r.y1, r.x0))
        if final_filter:
            out = [r for r in out if r.width > x_tolerance and r.height > y_tolerance]
        return out

    # --- tablas
    def find_tables(self, clip=None, vertical_strategy="lines", horizontal_strategy="lines",
                    snap_tolerance=3, join_tolerance=3, **kw):
        self._used = True
        pl = self._heavy()
        target = pl
        if clip is not None:
            c = Rect(clip) & self.rect
            if c.is_empty:
                return _TableFinder([])
            ox, oy = self._off
            target = pl.crop((c.x0 + ox, c.y0 + oy, c.x1 + ox, c.y1 + oy))
        settings = {"vertical_strategy": vertical_strategy, "horizontal_strategy": horizontal_strategy,
                    "snap_tolerance": snap_tolerance, "join_tolerance": join_tolerance}
        try:
            found = [_Table(t, self._off, self.parent._cids) for t in target.find_tables(settings)]
        except Exception:
            found = []
        return _TableFinder([t for t in found if self._real_table(t)])

    def _real_table(self, t):
        """Descarta rejillas sin contenido (recuadros de un plano, marcos de aviso): una tabla
        de verdad tiene texto en >= 2 filas y >= 2 columnas y en al menos un tercio de sus celdas.
        Lo descartado no se pierde: sale como texto normal."""
        x0, y0, x1, y1 = t.bbox
        words = [w for w in self.get_text("words")
                 if x0 <= (w[0] + w[2]) / 2 <= x1 and y0 <= (w[1] + w[3]) / 2 <= y1]
        cells =[(ri, ci, c) for ri, r in enumerate(t.rows) for ci, c in enumerate(r.cells) if c]
        if not cells:
            return False
        filled = {}
        for w in words:
            cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
            for ri, ci, c in cells:
                if c[0] <= cx <= c[2] and c[1] <= cy <= c[3]:
                    filled.setdefault((ri, ci), []).append(w[4])
                    break
        rows = {r for r, _ in filled}
        cols = {c for _, c in filled}
        # una "celda" con un parrafo entero es un recuadro de texto (aviso, pasos con vinetas):
        # como tabla perderia su estructura; como texto queda igual que en el PDF. Una lista de fusibles
        # ("2 | Valvula..., bomba... | 7,5") si es tabla: sus filas empiezan y acaban en un numero
        if max(map(len, filled.values()), default=0) > MAX_CELL_WORDS:
            filas = [[filled[k] for k in sorted(filled) if k[0] == r] for r in rows]
            if sum(len(f) >= 3 and all(len(c) == 1 and NUMERO.match(c[0]) for c in (f[0], f[-1])) for f in filas) < 4:
                return False
        return len(rows) >= 2 and len(cols) >= 2 and len(filled) >= len(cells) / 3

    # --- imagenes
    def get_image_info(self, xrefs=False, **kw):
        """Imagenes Y sombreados (degradados) segun PDFium, como hace PyMuPDF: los iconos de
        aviso (triangulo ⚠) suelen ser sombreados y pdfplumber no los ve."""
        return [{"bbox": bb, "xref": key, "transform": tr}
                for key, bb, tr in self.parent._pdfium_images(self.number)]

    # --- renderizado (PDFium)
    def get_pixmap(self, clip=None, dpi=72, alpha=False, **kw):
        p = self.parent._pdfium_page(self.number)
        W, H = self.rect.width, self.rect.height
        scale = dpi / 72.0
        crop = (0, 0, 0, 0)
        if clip is not None:
            c = Rect(clip) & self.rect
            crop = (max(0.0, c.x0), max(0.0, H - c.y1), max(0.0, W - c.x1), max(0.0, c.y0))
        bm = p.render(scale=scale, crop=crop, draw_annots=True)
        return Pixmap(bm.to_pil().convert("RGB"))


# ----------------------------------------------------------------- documento
class Document:
    def __init__(self, path):
        self.name = str(path)
        self.needs_pass = False
        try:
            self._pl = pdfplumber.open(path, laparams=LAPARAMS)
            self._pdfium = pdfium.PdfDocument(str(path))
        except Exception as e:
            if "password" in str(e).lower() or "encrypt" in str(e).lower() or type(e).__name__ == "PDFPasswordIncorrect":
                self.needs_pass = True
                self._pl, self._pdfium, self._pages = None, None, []
                return
            raise
        self._pages = [None] * len(self._pl.pages)
        self._img_cache = {}       # pagina -> {clave: (bbox, matriz)}
        self._img_objs = {}        # clave -> objeto imagen de PDFium
        self._img_last = None      # (clave, PIL) ultima imagen decodificada
        self._pdfium_pages = {}
        self._last = None
        self._kept_objects = 0     # objetos guardados entre pasadas (tope KEEP_OBJECTS_BUDGET)
        self._cids = {}            # (fuente, "(cid:N)") -> letra segun PDFium (None: desconocida)
        self._odl = None           # parrafos de OpenDataLoader por pagina (se leen una vez)
        self.estructura = None     # "OpenDataLoader" o por que no se ha usado

    def _odl_pagina(self, i, pl, H, mx0, my0, off):
        """Elementos de OpenDataLoader de la pagina i en coordenadas de la pagina, o None (sin
        OpenDataLoader, pagina girada u origen distinto de (0, 0): sus coordenadas no se han
        comprobado)."""
        if (pl.rotation or 0) % 360 or any(pl.mediabox[:2]):   # coordenadas no comprobadas
            return None
        if self._odl is None:                   # solo al llegar a la primera pagina con texto
            odl, motivo = _odl_estructura(self.name)
            self.estructura = motivo or "OpenDataLoader"
            self._odl = odl or {}
        ox, oy = off
        return [(t, (x0 + mx0 - ox, H - y1 + my0 - oy, x1 + mx0 - ox, H - y0 + my0 - oy))
                for t, (x0, y0, x1, y1) in self._odl.get(i, ())] or None

    def _touch(self, i):
        """Libera el analisis (pdfminer) y el render de la pagina anterior: memoria plana
        aunque el manual tenga cientos de paginas."""
        if self._last is not None and self._last != i:
            pg = self._pages[self._last]
            try:
                pp = self._pl.pages[self._last]
                keep = pg is not None and pg._keep_objects and not pg._used
                if not keep:                    # ya usada (o enorme): se suelta
                    pp.flush_cache()
                    if pg is not None and pg._keep_objects:
                        self._kept_objects -= pg._n_obj
                        pg._keep_objects = False
                if hasattr(pp, "_layout"):
                    del pp._layout
            except Exception:
                pass
            if pg is not None:
                pg._drawings = None
        self._last = i

    def _pdfium_page(self, i):
        p = self._pdfium_pages.get(i)
        if p is None:
            if len(self._pdfium_pages) > 4:
                for k in list(self._pdfium_pages)[:-2]:
                    self._pdfium_pages.pop(k)
            p = self._pdfium_pages[i] = self._pdfium[i]
        return p

    def _pdfium_images(self, i):
        """[(clave, bbox, matriz)] de imagenes y sombreados, en coordenadas de la pagina girada
        (las mismas que pdfplumber). Solo las imagenes de paginas sin giro se extraen tal cual
        (clave != 0); el resto se renderiza, que tambien es fiel."""
        if i in self._img_cache:
            return self._img_cache[i]
        res = []
        try:
            p = self._pdfium_page(i)
            rot = p.get_rotation() % 360
            l, b, r, t = p.get_cropbox()
            conv = {0: lambda x, y: (x - l, t - y), 90: lambda x, y: (y - b, x - l),
                    180: lambda x, y: (r - x, y - b), 270: lambda x, y: (t - y, r - x)}[rot]
            kinds = (pdfium_c.FPDF_PAGEOBJ_IMAGE, pdfium_c.FPDF_PAGEOBJ_SHADING)
            for n, obj in enumerate(p.get_objects(filter=kinds, max_depth=15)):
                x0, y0, x1, y1 = obj.get_bounds()
                pts = [(x0, y0), (x1, y0), (x0, y1), (x1, y1)]
                # dentro de un grupo (form XObject) PDFium da la posicion relativa al grupo:
                # se aplican las matrices de los grupos que lo contienen hasta llegar a la pagina
                box = getattr(obj, "container", None)
                while box is not None:
                    m = box.get_matrix()
                    pts = [(m.a * x + m.c * y + m.e, m.b * x + m.d * y + m.f) for x, y in pts]
                    box = getattr(box, "container", None)
                pts = [conv(x, y) for x, y in pts]
                bb = (min(x for x, _ in pts), min(y for _, y in pts),
                      max(x for x, _ in pts), max(y for _, y in pts))
                key, tr = 0, (1, 0, 0, 1, 0, 0)
                if obj.type == pdfium_c.FPDF_PAGEOBJ_IMAGE and rot == 0 and obj.level == 0:
                    m = obj.get_matrix()
                    key, tr = f"{i}:{n}", (m.a, m.b, m.c, m.d, m.e, m.f)
                    self._img_objs[key] = obj
                res.append((key, bb, tr))
        except Exception:
            res = []
        self._img_cache[i] = res
        return res

    def _image_pil(self, key):
        """Imagen a su resolucion original CON su mascara de transparencia aplicada
        (sin ella, un esquema con fondo transparente saldria negro)."""
        hit = self._img_last
        if hit and hit[0] == key:
            return hit[1]
        obj = self._img_objs[key]
        img = obj.get_bitmap(render=True, scale_to_original=True).to_pil()
        if img.mode == "RGBA" and img.getchannel("A").getextrema()[0] == 255:
            img = img.convert("RGB")             # opaca: el canal alfa sobra
        self._img_last = (key, img)
        return img

    def extract_image(self, key):
        obj = self._img_objs[key]
        if self._image_pil(key).mode == "RGBA":  # con transparencia: el original sin mascara no vale
            return {"image": None, "ext": "png", "smask": 0}
        filters = obj.get_filters()
        if filters and filters[-1] == "DCTDecode":
            buf = io.BytesIO()
            obj.extract(buf, fb_format="png")
            return {"image": buf.getvalue(), "ext": "jpeg", "smask": 0}
        # resto (JBIG2, CCITT, Flate...): PNG del mapa de bits; en escaneos de 1 bit,
        # PNG de 1 bit (muy pequeno). encode_best se queda con el menor sin perdida.
        try:
            img = self._image_pil(key)
            if obj.get_metadata().bits_per_pixel == 1:
                img = img.convert("1")
            buf = io.BytesIO()
            img.save(buf, "PNG", optimize=True)
            return {"image": buf.getvalue(), "ext": "png", "smask": 0}
        except Exception:
            return {"image": None, "ext": "png", "smask": 0}

    def __len__(self):
        return len(self._pages)

    def __getitem__(self, i):
        if i < 0:
            i += len(self._pages)
        if self._pages[i] is None:
            self._pages[i] = Page(self, i)
        return self._pages[i]

    def __iter__(self):
        for i in range(len(self._pages)):
            yield self[i]

    @property
    def metadata(self):
        meta = {}
        for k, v in (self._pl.metadata or {}).items():
            if isinstance(v, bytes):
                v = v.decode("utf-8", "replace")
            if isinstance(v, (str, int, float)) and str(v).strip():
                meta[str(k).lower()] = str(v)
        return meta

    def close(self):
        try:
            self._pl.close()
            self._pdfium.close()
        except Exception:
            pass


def open(path):  # noqa: A001  (mismo nombre que pymupdf.open)
    return Document(path)
