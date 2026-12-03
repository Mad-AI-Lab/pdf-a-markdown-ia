"""Tests v1.2.1: un dibujo vectorial con mucho texto dentro sigue siendo un dibujo.

Antes, cualquier "dibujo" con mas de TEXT_HEAVY_CHARS letras dentro se tomaba por un recuadro
de texto y se descartaba. Asi se perdian paginas de planos con muchas etiquetas y pasos de
montaje con un parrafo dentro del marco del dibujo. Un recuadro de texto (marco + parrafo) se
sigue descartando. Textos inventados.

Ejecutar desde la raiz del repositorio:
    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import contextlib
import io
import json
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

import pdf_sintetico as ps  # noqa: E402
import pdf_to_md as conv  # noqa: E402

PARRAFO = [
    "Before you fix the blue cabinet to the wall, check what kind of wall you have.",
    "The screws and plugs for the wall are not in the box because every wall is different.",
    "Ask in a hardware shop which ones you need for brick, concrete or plasterboard walls.",
    "Keep small children away while you drill the holes and tighten the brackets.",
]


def marco(pg, x, y, w, h):
    """Marco de un paso: rectangulo solo con borde, como los recuadros de los manuales."""
    pg.ops.append(b"0 0 0 RG 1 w %g %g %g %g re S" % (x, pg.alto - y - h, w, h))


def dibujo(pg, x, y, columnas, filas, paso=4.0, largo=3.0):
    """Dibujo de lineas cortas muy juntas (un mueble en perspectiva hecho de muchos trazos)."""
    partes = [b"0 0 0 RG 0.5 w"]
    for i in range(columnas):
        for j in range(filas):
            x0, y0 = x + i * paso, pg.alto - (y + j * paso)
            partes.append(b"%g %g m %g %g l S" % (x0, y0, x0 + largo, y0 - largo))
    pg.ops.append(b"\n".join(partes))


class Resultado:
    def __init__(self, out: Path):
        self.out = out
        self.validacion = (out / "_validacion.md").read_text(encoding="utf-8")
        self.manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))

    def pagina(self, n: int) -> str:
        return (self.out / "pages" / f"p{n:03d}.md").read_text(encoding="utf-8")

    def figuras(self):
        return [i for i in self.manifest["items"] if i["type"] == "figure"]


class Base(unittest.TestCase):
    def convertir(self, paginas) -> Resultado:
        tmp = Path(tempfile.mkdtemp(prefix="pdfmd-test-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        pdf = ps.guardar(paginas, tmp / "prueba.pdf")
        with contextlib.redirect_stdout(io.StringIO()):
            conv.convert(pdf, tmp / "out", 150, False, conv.OCR("eng", "no", []))
        return Resultado(tmp / "out" / "prueba")

    def assertValidacionLimpia(self, r: Resultado):
        self.assertIn("Cobertura de palabras: **100.00 %**", r.validacion)
        self.assertIn("Palabras duplicadas: **0**", r.validacion)


def pagina_paso_con_parrafo():
    """Paso de montaje: un marco con un parrafo arriba y el dibujo debajo, todo dentro."""
    pg = ps.Pagina()
    marco(pg, 40, 60, 515, 640)
    for k, linea in enumerate(PARRAFO):
        pg.texto(60, 100 + 14 * k, linea, size=10)
    dibujo(pg, 120, 220, columnas=60, filas=50)        # 3.000 trazos, ~240 x 200 pt
    return pg


IZQUIERDA = ["Left column: remove the four wheels first.", "Put every wheel in the small paper bag.",
             "Turn the frame over on a soft blanket.", "Unscrew the two long bolts by hand."]
DERECHA = ["Right column: open the top cover slowly.", "Lift the cover with both hands together.",
           "Keep the cover away from the hot lamp.", "Close the cover again when you finish."]


def pagina_dos_columnas(con_dibujo):
    """Plano con dos columnas de etiquetas sueltas dentro de su marco (con o sin el dibujo).
    Cada etiqueta es un bloque aparte y las de la derecha van un poco mas abajo: ordenadas solo
    por filas saldrian mezcladas (izquierda, derecha, izquierda...)."""
    pg = ps.Pagina()
    marco(pg, 40, 60, 515, 640)
    for k, (a, b) in enumerate(zip(IZQUIERDA, DERECHA)):
        pg.texto(60, 100 + 30 * k, a, size=10)
        pg.texto(320, 115 + 30 * k, b, size=10)
    if con_dibujo:
        dibujo(pg, 120, 260, columnas=60, filas=50)
    return pg


def pagina_recuadro_de_texto():
    """Recuadro de texto: solo un marco con un parrafo. No es un dibujo."""
    pg = ps.Pagina()
    marco(pg, 40, 60, 515, 120)
    for k, linea in enumerate(PARRAFO):
        pg.texto(60, 100 + 14 * k, linea, size=10)
    return pg


class TestDibujosConTexto(Base):
    def test_dibujo_con_un_parrafo_dentro_se_guarda_como_figura(self):
        r = self.convertir([pagina_paso_con_parrafo()])
        self.assertEqual(len(r.figuras()), 1, "el dibujo del paso se ha perdido")
        self.assertValidacionLimpia(r)

    def test_el_parrafo_sigue_como_texto_de_la_pagina_y_no_como_etiquetas(self):
        r = self.convertir([pagina_paso_con_parrafo()])
        md = r.pagina(1)
        for linea in PARRAFO:
            self.assertIn(linea.split(",")[0], md)
        linea_figura = next(l for l in md.splitlines() if l.startswith("*p001-f"))
        self.assertNotIn("etiquetas", linea_figura)
        self.assertEqual(r.figuras()[0]["labels"], [])

    def test_el_texto_sale_igual_que_sin_dibujo(self):
        """El dibujo solo anade su imagen: el texto de la pagina no cambia."""
        con = self.convertir([pagina_paso_con_parrafo()]).pagina(1)
        sin = self.convertir([pagina_recuadro_de_texto()]).pagina(1)
        texto = lambda md: [l for l in md.splitlines() if l and not l.startswith(("![", "*p001-f"))]
        self.assertEqual(texto(con), texto(sin))

    def test_el_dibujo_no_cambia_el_orden_de_lectura_de_su_texto(self):
        """Dos columnas dentro del dibujo: siguen saliendo por columnas, como sin dibujo."""
        r = self.convertir([pagina_dos_columnas(True)])
        self.assertEqual(len(r.figuras()), 1)
        con = r.pagina(1)
        sin = self.convertir([pagina_dos_columnas(False)]).pagina(1)
        texto = lambda md: [l for l in md.splitlines() if l and not l.startswith(("![", "*p001-f"))]
        self.assertEqual(texto(con), texto(sin))
        self.assertLess(con.index(IZQUIERDA[-1]), con.index(DERECHA[0]))   # columna a columna

    def test_recuadro_de_texto_sin_dibujo_no_se_convierte_en_figura(self):
        r = self.convertir([pagina_recuadro_de_texto()])
        self.assertEqual(r.figuras(), [])
        self.assertValidacionLimpia(r)


if __name__ == "__main__":
    unittest.main()
