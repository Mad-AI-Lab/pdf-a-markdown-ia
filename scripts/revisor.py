"""Revisor automatico: segunda pasada sobre el Markdown de cada pagina.

Busca las senales de los fallos de lectura conocidos. Lo que se puede arreglar sin cambiar
ninguna palabra (solo juntando parrafos) lo arregla; el resto lo marca para revisar.

Arregla:
  frase_cortada    un parrafo que no acaba en signo y el siguiente empieza en minuscula
  trozos_sueltos   varios trozos cortos seguidos que acaban cerrando una frase con "."
Marca:
  aviso_en_dibujo  un aviso escrito (PRECAUCION, WARNING...) que solo esta en las etiquetas de una figura
  frase_en_dibujo  una frase (6 palabras o mas) que solo esta en las etiquetas de una figura
  titulo_raro      titulo que empieza por vineta o minuscula, o que acaba en coma
  simbolo_roto     "(cid:N)" o un simbolo desconocido sin leer
  trozos_sueltos   3 o mas trozos cortos seguidos, alguno en minuscula, que no cierran ninguna frase
                   (los rotulos de una lista de piezas van en mayuscula y no son duda)
"""
from __future__ import annotations

import re

FIN = ".:;!?)]»\"'…"
CORTO_MAX_PALABRAS = 3
CORTO_MAX_LETRAS = 25
TROZOS_MIN = 3
FRASE_MIN_PALABRAS = 6
CAPTION = re.compile(r"^\*p\d+-f\d+ · .*? · etiquetas: (.+?)(?: · ⟨ocr.*)?\*$")
NEGRITA = re.compile(r"^\*\*.+\*\*$")


def _plano(par):
    """Parrafo de texto normal: ni titulo, ni figura, ni marca, ni tabla, ni lista, ni negrita."""
    s = par.lstrip()
    if not s or s.startswith(("#", "!", "*", "|", ">", "<", "- ", "`")):
        return False
    return True


def _corto(par):
    return ("\n" not in par.strip() and len(par.split()) <= CORTO_MAX_PALABRAS
            and len(par.strip()) <= CORTO_MAX_LETRAS)


def _acaba_frase(par):
    return par.rstrip()[-1:] in FIN


def _empieza_minuscula(par):
    c = par.lstrip()[:1]
    return c.isalpha() and c.islower()


def _titulos(par):
    """Textos de titulo de un parrafo: "# ..." o todas sus lineas en negrita."""
    lineas = [l.strip() for l in par.strip().split("\n")]
    if len(lineas) == 1 and lineas[0].startswith("#"):
        return [lineas[0].lstrip("#").strip()]
    if lineas and all(NEGRITA.match(l) for l in lineas):
        return [" ".join(l[2:-2] for l in lineas)]
    return []


def revisar_pagina(md, palabra_aviso=None):
    """Devuelve (md_revisado, arreglos, dudas). arreglos y dudas: listas de (tipo, detalle).
    Nunca cambia, quita ni anade palabras: solo junta parrafos."""
    cabeza, sep, cuerpo = md.partition("\n\n") if md.startswith("<!--") else ("", "", md)
    pars = [p for p in re.split(r"\n\s*\n", cuerpo.strip("\n")) if p.strip()]
    arreglos, dudas = [], []

    # 1) trozos sueltos que cierran una frase: se juntan entre si y con el parrafo de antes
    out, i = [], 0
    while i < len(pars):
        j = i
        while j < len(pars) and _plano(pars[j]) and _corto(pars[j]):
            j += 1
        run = pars[i:j]
        if len(run) >= 2 and _acaba_frase(run[-1]) and not any(_acaba_frase(p) for p in run[:-1]):
            if out and _plano(out[-1]) and not _acaba_frase(out[-1]):
                run = [out.pop()] + run
            out.append("\n".join(p.strip("\n") for p in run))
            arreglos.append(("trozos_sueltos", " ".join(" ".join(p.split()) for p in run)[:80]))
            i = j
            continue
        if len(run) >= TROZOS_MIN and any(_empieza_minuscula(p) for p in run):
            dudas.append(("trozos_sueltos", " / ".join(p.strip() for p in run)[:80]))
        if j > i:
            out += run
            i = j
        else:
            out.append(pars[i])
            i += 1
    pars = out

    # 2) frase cortada: parrafo sin signo final + parrafo que sigue en minuscula
    out = []
    for p in pars:
        if out and _plano(out[-1]) and _plano(p) and not _acaba_frase(out[-1]) and _empieza_minuscula(p):
            arreglos.append(("frase_cortada", (out[-1].split("\n")[-1].strip() + " ‖ "
                                               + p.split("\n")[0].strip())[:80]))
            out[-1] = out[-1].rstrip("\n") + "\n" + p.lstrip("\n")
        else:
            out.append(p)
    pars = out

    # 3) senales que no se arreglan solas
    for p in pars:
        for linea in p.split("\n"):
            m = CAPTION.match(linea.strip())
            if m and palabra_aviso:
                primera = m.group(1).split(" | ")[0]
                if palabra_aviso(primera):
                    dudas.append(("aviso_en_dibujo", m.group(1)[:80]))
            for et in m.group(1).split(" | ") if m else ():
                if len(re.findall(r"[^\W\d_]{2,}", et)) >= FRASE_MIN_PALABRAS:
                    dudas.append(("frase_en_dibujo", et[:80]))
                    break
        for t in _titulos(p):
            if palabra_aviso and palabra_aviso(t):
                continue
            if t[:1] in "•·▪●○" or _empieza_minuscula(t) or t.endswith(","):
                dudas.append(("titulo_raro", t[:80]))
        if "(cid:" in p or "⟦?⟧" in p:
            dudas.append(("simbolo_roto", " ".join(p.split())[:80]))

    nuevo = (cabeza + sep if cabeza else "") + "\n\n".join(pars) + "\n"
    return nuevo, arreglos, dudas
