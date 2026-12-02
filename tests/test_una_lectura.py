"""Tests v1.2: cada pagina del PDF se analiza una sola vez (pdfminer es la parte lenta).
Los PDF se generan aqui mismo (pdf_sintetico.py) con textos inventados.

Ejecutar desde la raiz del repositorio:
    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import collections
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
sys.path.insert(0, str(RAIZ / "tests"))
os.environ["PDF_MD_MOTOR"] = "libre"

from pdfminer.pdfinterp import PDFPageInterpreter  # noqa: E402

import pdf_sintetico as ps  # noqa: E402
import pdf_to_md as conv  # noqa: E402


def analisis_por_pagina(paginas):
    """Convierte las paginas y devuelve cuantas veces analizo pdfminer cada una."""
    cuenta = collections.Counter()
    original = PDFPageInterpreter.process_page

    def contado(self, page):
        cuenta[page.pageid] += 1
        return original(self, page)

    tmp = Path(tempfile.mkdtemp(prefix="pdfmd-test-"))
    try:
        pdf = ps.guardar(paginas, tmp / "prueba.pdf")
        PDFPageInterpreter.process_page = contado
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                conv.convert(pdf, tmp / "out", 150, False, conv.OCR("eng", "no", []))
        finally:
            PDFPageInterpreter.process_page = original
    finally:
        shutil.rmtree(tmp, True)
    return cuenta


class UnaSolaLectura(unittest.TestCase):
    def test_pagina_de_texto_se_analiza_una_vez(self):
        paginas = []
        for n in range(3):
            pg = ps.Pagina()
            pg.texto(60, 100, f"Paso {n + 1}: coloque la pieza en su sitio y apriete los tornillos.")
            paginas.append(pg)
        cuenta = analisis_por_pagina(paginas)
        self.assertEqual(sorted(cuenta.values()), [1, 1, 1])

    def test_plano_con_20000_trazos_se_analiza_una_vez(self):
        plano = ps.Pagina()
        plano.texto(60, 830, "Esquema general de montaje")
        plano.trazos(20000)
        texto = ps.Pagina()
        texto.texto(60, 100, "Compruebe que todas las piezas encajan antes de seguir.")
        cuenta = analisis_por_pagina([plano, texto])
        self.assertEqual(sorted(cuenta.values()), [1, 1])


if __name__ == "__main__":
    unittest.main()
