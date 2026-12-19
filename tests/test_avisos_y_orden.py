"""Tests v1.1: lineas justificadas partidas, texto desordenado y avisos de seguridad por color.
Los PDF se generan aqui mismo (pdf_sintetico.py) con textos inventados.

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

AZUL_CLARO = (0.914, 0.93, 0.973)
ROJO, NARANJA, AMARILLO = (0.89, 0.0, 0.1), (0.95, 0.47, 0.0), (0.98, 0.75, 0.0)


class Resultado:
    def __init__(self, out: Path):
        self.out = out
        self.indice = (out / "INDICE.md").read_text(encoding="utf-8")
        self.validacion = (out / "_validacion.md").read_text(encoding="utf-8")
        self.manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))

    def pagina(self, n: int) -> str:
        return (self.out / "pages" / f"p{n:03d}.md").read_text(encoding="utf-8")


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


def caja_aviso(pg, x, y, w, h, color_icono, lineas, icono="vector", fondo=AZUL_CLARO):
    """Recuadro de aviso como los de los manuales: fondo claro, icono de color a la izquierda
    (dibujo vectorial o imagen) y el texto a la derecha."""
    pg.rect(x, y, w, h, fondo)
    ix, iy, lado = x + 8, y + (h - 40) / 2, 40
    if icono == "imagen":
        pg.imagen(ix, iy, lado, lado, 40, 40,
                  ps.triangulo_px(40, tuple(round(c * 255) for c in color_icono),
                                  fondo=tuple(round(c * 255) for c in fondo)))
    else:
        pg.poligono([(ix + lado / 2, iy), (ix + lado, iy + lado), (ix, iy + lado)], color_icono)
    for i, t in enumerate(lineas):
        pg.texto(x + 70, y + 18 + 12 * i, t)


def conv_ancho(s, size=10):
    """Ancho aproximado de un texto en Helvetica (para colocar columnas en los tests)."""
    return len(s) * size * 0.5


# ----------------------------------------------------------------------------------------------
class LineasJustificadas(Base):
    # en texto justificado, un espacio ensanchado seguido de letra estrecha (t, f, i, l, I) hace
    # que pdfminer parta la linea en trozos y los meta en bloques distintos

    def test_linea_justificada_partida_sale_entera_y_en_orden(self):
        pg = ps.Pagina(624, 870)
        pg.texto(170, 262, "• Do not modify the unit’s fuel system. Installation, filters and", tw=6.5)
        pg.texto(181, 273, "maintenance should be carried out by a qualified technician. Have the system", tw=1.2)
        pg.texto(181, 284, "checked at regular intervals as required by local regulations.")
        r = self.convertir([pg])
        self.assertRegex(r.pagina(1), r"- Do not modify the unit’s fuel system\. Installation, filters and\n+"
                                      r"maintenance should be carried out")
        self.assertRegex(r.validacion, r"Texto desordenado: \*\*0\*\*")
        self.assertValidacionLimpia(r)

    def test_palabra_corta_suelta_en_medio_de_la_linea_se_une(self):
        pg = ps.Pagina(624, 870)
        pg.texto(71, 168, "• When replacing components of the filter assembly, use only approved", tw=7.2)
        pg.texto(82, 179, "components of the same type or with an equivalent capacity.")
        r = self.convertir([pg])
        self.assertRegex(r.pagina(1), r"- When replacing components of the filter assembly, "
                                      r"use only approved\n+components of the same type")

    def test_palabra_suelta_al_final_de_la_linea_se_une(self):
        pg = ps.Pagina(624, 870)
        pg.texto(218, 306, "- Once the circuit is filled and stable, press the", tw=0.6)
        pg.texto(229, 317, "release button. The indicator is not lit if", tw=6.6)
        pg.texto(229, 328, "the water level is correct. If it lights up, there is", tw=1.2)
        pg.texto(229, 339, "a fault in the circuit.")
        r = self.convertir([pg])
        self.assertIn("release button. The indicator is not lit if\nthe water level is correct", r.pagina(1))
        self.assertRegex(r.validacion, r"Texto desordenado: \*\*0\*\*")

    def test_dos_columnas_en_la_misma_linea_no_se_unen(self):
        pg = ps.Pagina(624, 870)
        filas = [("1. Main power supply - display", "10. Radio"), ("2. Spare (not fitted)", "11. Tracker"),
                 ("3. Lighting unit (not fitted)", "12. Water pump")]
        for i, (a, b) in enumerate(filas):
            pg.texto(80, 300 + 20 * i, a)
            pg.texto(300, 300 + 20 * i, b)
        r = self.convertir([pg])
        for linea in r.pagina(1).splitlines():
            self.assertFalse("display" in linea and "Radio" in linea, linea)
            self.assertFalse("Tracker" in linea and "Spare" in linea, linea)

    def test_columna_justificada_junto_a_otra_columna_no_se_une(self):
        pg = ps.Pagina(624, 870)
        izq = ["the left column is justified", "with wide spaces between words"]
        for i, a in enumerate(izq):
            pg.texto(72, 300 + 12 * i, a, tw=5.5)
            pg.texto(72 + conv_ancho(a) + 5.5 * a.count(" ") + 16, 300 + 12 * i, "Index" if i == 0 else "item")
        r = self.convertir([pg])
        for linea in r.pagina(1).splitlines():
            self.assertFalse("justified" in linea and "Index" in linea, linea)
            self.assertFalse("words" in linea and "item" in linea, linea)

    def test_columnas_con_hueco_estrecho_no_se_unen(self):
        pg = ps.Pagina(624, 870)
        izq = ["The left column has normal word spacing", "and its lines end close to the gutter"]
        dch = ["Right column text starts here", "after a narrow gutter of a few points"]
        for i, (a, b) in enumerate(zip(izq, dch)):
            pg.texto(80, 300 + 12 * i, a)
            pg.texto(80 + conv_ancho(a) + 9, 300 + 12 * i, b)
        r = self.convertir([pg])
        for linea in r.pagina(1).splitlines():
            self.assertFalse("spacing" in linea and "Right" in linea, linea)


# ----------------------------------------------------------------------------------------------
class ValidacionDeOrden(Base):
    def test_texto_ordenado_da_cero(self):
        pg = ps.Pagina()
        pg.texto(72, 200, "First line of a normal paragraph that continues")
        pg.texto(72, 212, "on the second line without any problem at all.")
        r = self.convertir([pg])
        self.assertRegex(r.validacion, r"Texto desordenado: \*\*0\*\*")

    def test_indice_con_numeros_aparte_no_da_falsos_desordenes(self):
        # indice: el numero de apartado y su titulo son trozos separados de la misma fila, en el
        # mismo bloque; la "linea de debajo" de "5.1.1" es el numero siguiente, no su continuacion.
        # (Si pdfminer pone los numeros y los titulos en bloques distintos, siguen saliendo
        # separados: limitacion conocida.)
        pg = ps.Pagina(624, 870)
        pg.texto(127.4, 406, "5.1 Circuit diagram............................................................ 25")
        filas = [("5.1.1", "Control unit ........................................ 26"),
                 ("5.1.2", "Remote control unit ................................. 28"),
                 (None, "5.2 Electrical board ...................................... 30"),
                 ("5.2.1", "Main fuse ........................................... 31")]
        for i, (num, titulo) in enumerate(filas):
            y = 418 + 12 * i
            if num:
                pg.texto(127.4, y, num)
                pg.texto(173.3, y, titulo)
            else:
                pg.texto(127.4, y, titulo)
        r = self.convertir([pg])
        self.assertRegex(r.validacion, r"Texto desordenado: \*\*0\*\*")
        # y cada numero sale delante de su titulo, como en el PDF
        self.assertIn("5.1.1\nControl unit", r.pagina(1))
        self.assertIn("5.1.2\nRemote control unit", r.pagina(1))

    def test_bajo_un_elemento_numerado_solo_continua_el_numero_siguiente(self):
        def bloques(lineas):
            return [{"lines": [{"bbox": (x, y - 8, x + 5 * len(t), y + 2),
                                "spans": [{"text": t}]}]} for x, y, t in lineas]
        pr = conv.pymupdf.Rect(0, 0, 624, 870)
        # leyenda por filas (1 | 2 / 3 | 4): debajo del 1 esta el 3, que no es su continuacion
        por_filas = bloques([(110, 300, "1. Power cable"), (340, 300, "2. Water inlet"),
                             (110, 312, "3. Drain hose"), (340, 312, "4. Filter cover")])
        self.assertEqual(conv.continuation_pairs(por_filas, pr, set(), [], []), [])
        # leyenda por columnas: debajo del 1 esta el 2, y eso si debe seguir junto
        por_columnas = bloques([(110, 300, "1. Power cable"), (110, 312, "2. Water inlet")])
        self.assertEqual(conv.continuation_pairs(por_columnas, pr, set(), [], []), [("cable", "2.")])

    def test_listas_numeradas_en_orden_dan_cero(self):
        pg = ps.Pagina()
        for i, t in enumerate(["1. Switch off the unit", "2. Unplug the cable", "3. Remove the cover",
                               "1. Fit the new filter", "2. Close the cover"]):
            pg.texto(72, 200 + 14 * i + (20 if i >= 3 else 0), t)
        r = self.convertir([pg])
        self.assertRegex(r.validacion, r"Texto desordenado: \*\*0\*\*")

    def test_titulo_numerado_entre_listas_no_es_desorden(self):
        # "25. 26." (lista que viene de la pagina anterior), "3. Titulo de apartado", "1. 2. 3."
        pg = ps.Pagina()
        textos = ["25. Check the seals.", "26. Clean the outer case.", "3. Maintenance", "1. Daily checks",
                  "2. Weekly checks", "3. Monthly checks", "1. First step again", "2. Second step",
                  "2. Another numbered heading", "1. Item one"]
        for i, t in enumerate(textos):
            pg.texto(72, 150 + 22 * i, t)
        r = self.convertir([pg])
        self.assertRegex(r.validacion, r"Texto desordenado: \*\*0\*\*")

    def test_lista_numerada_mezclada_se_detecta(self):
        # 1, 2, 3 a la izquierda y 4, 5 a la derecha: la salida por filas da 1, 4, 2, 5, 3
        pg = ps.Pagina(624, 870)
        for x, y, t in [(110.9, 326, "1. Power cable"), (337.7, 326, "4. Control panel"),
                        (110.9, 347, "2. Water inlet"), (337.7, 347, "5. Drain hose"),
                        (110.9, 368, "3. Filter cover")]:
            pg.texto(x, y, t, size=12)
        r = self.convertir([pg])
        self.assertRegex(r.validacion, r"Texto desordenado: \*\*[1-9]\d*\*\*")
        self.assertIn("1, 4, 2, 5, 3", r.validacion)

    def test_leyenda_a_dos_columnas_mezclada_se_detecta(self):
        # leyenda a dos columnas: los elementos que ocupan dos lineas quedan a distinta altura en
        # cada columna y el orden de lectura los mezcla. "front cabinet)" sale bien en el 7 y roto
        # en el 13: la aparicion correcta no debe tapar la rota
        pg = ps.Pagina(624, 870)
        pg.texto(80, 480, "Each item below is connected to the main panel. If one of them fails, check")
        pg.texto(80, 492, "the corresponding protection first.")
        izq = [(80.6, 550, "1. Main power supply - display"), (80.6, 570, "2. Spare (not fitted)"),
               (80.6, 592, "3. Lighting unit (not fitted)"), (80.6, 612, "4. USB sockets"),
               (80.6, 634, "5. USB sockets"), (80.6, 654, "6. Drain pump (left rear"),
               (96.2, 667, "upper compartment)"), (80.6, 689, "7. Drain pump (left"),
               (96.2, 702, "front cabinet)")]
        dch = [(300.7, 550, "10. Radio"), (300.7, 570, "11. Tracker"),
               (300.7, 592, "12. Water pump (left rear"), (323, 605, "upper compartment)"),
               (300.7, 625, "13. Water pump (left front"), (323, 639, "cabinet)"),
               (300.7, 660, "14. Water pump (right rear"), (323, 672, "lower compartment)")]
        # el propio PDF escribe las lineas por filas (izquierda y derecha mezcladas): ni el corte
        # por columnas ni el orden del PDF lo arreglan, y el validador lo tiene que avisar
        for x, y, t in sorted(izq + dch, key=lambda e: (e[1], e[0])):
            pg.texto(x, y, t)
        r = self.convertir([pg])
        self.assertRegex(r.validacion, r"Texto desordenado: \*\*[1-9]\d*\*\*")
        self.assertIn("## Texto desordenado", r.validacion)
        # v1.7.1: la continuacion sangrada ("front cabinet)") ya va pegada a su elemento; lo que
        # queda mezclado es el orden de los elementos de las dos columnas
        self.assertIn("lista numerada fuera de orden", r.validacion)


LEYENDA_IZQ = [(80.6, 550, "1. Main power supply - display"), (80.6, 570, "2. Spare (not fitted)"),
               (80.6, 592, "3. Lighting unit (not fitted)"), (80.6, 612, "4. USB sockets"),
               (80.6, 634, "5. USB sockets"), (80.6, 654, "6. Drain pump (left rear"),
               (96.2, 667, "upper compartment)"), (80.6, 689, "7. Drain pump (left"),
               (96.2, 702, "front cabinet)")]
LEYENDA_DCH = [(300.7, 550, "10. Radio"), (300.7, 570, "11. Tracker"),
               (300.7, 592, "12. Water pump (left rear"), (323, 605, "upper compartment)"),
               (300.7, 625, "13. Water pump (left front"), (323, 639, "cabinet)"),
               (300.7, 660, "14. Water pump (right rear"), (323, 672, "lower compartment)")]


class OrdenDelPdf(Base):
    """v1.2: si el corte por columnas mezcla el texto y el PDF lo escribe en orden (manuales en
    varios idiomas a columnas), se usa el orden del PDF. Si no mejora, se deja el de siempre."""

    def test_columnas_mezcladas_por_el_corte_salen_en_el_orden_del_pdf(self):
        pg = ps.Pagina(624, 870)
        pg.texto(80, 480, "Each item below is connected to the main panel. If one of them fails, check")
        pg.texto(80, 492, "the corresponding protection first.")
        for x, y, t in LEYENDA_IZQ + LEYENDA_DCH:      # el PDF escribe una columna y luego la otra
            pg.texto(x, y, t)
        r = self.convertir([pg])
        self.assertRegex(r.validacion, r"Texto desordenado: \*\*0\*\*")
        self.assertValidacionLimpia(r)
        p = r.pagina(1).replace("\\.", ".")             # Markdown escapa "1." como "1\."
        orden = [p.index(t) for t in ("1. Main power", "6. Drain pump (left rear", "7. Drain pump (left\nfront",
                                      "10. Radio", "13. Water pump", "14. Water pump")]
        self.assertEqual(orden, sorted(orden))
        self.assertRegex(r.validacion, r"Orden de lectura tomado del PDF.*p1\b")

    def test_tambien_en_paginas_giradas(self):
        # manual apaisado guardado en vertical con /Rotate 90 (como el de los molinetes)
        pg = ps.Pagina(870, 624, giro=90)
        for x, y, t in LEYENDA_IZQ + LEYENDA_DCH:
            pg.texto(x, y - 300, t)
        r = self.convertir([pg])
        self.assertRegex(r.validacion, r"Texto desordenado: \*\*0\*\*")
        self.assertValidacionLimpia(r)
        p = r.pagina(1).replace("\\.", ".")
        orden = [p.index(t) for t in ("1. Main power", "7. Drain pump (left\nfront", "10. Radio", "14. Water pump")]
        self.assertEqual(orden, sorted(orden))

    def test_pagina_bien_ordenada_no_cambia_aunque_el_pdf_escriba_al_reves(self):
        pg = ps.Pagina()
        lineas = [(200, "First paragraph of an invented manual, written to test the order"),
                  (212, "of reading when the file stores its lines backwards."),
                  (240, "Second paragraph that must come after the first one in the"),
                  (252, "output because it is lower on the page."),
                  (280, "Third paragraph closes the page.")]
        for y, t in reversed(lineas):                  # el PDF las escribe de abajo arriba
            pg.texto(72, y, t)
        r = self.convertir([pg])
        p = r.pagina(1)
        orden = [p.index(t) for t in ("First paragraph", "Second paragraph", "Third paragraph")]
        self.assertEqual(orden, sorted(orden))
        self.assertRegex(r.validacion, r"Texto desordenado: \*\*0\*\*")
        self.assertNotIn("Orden de lectura tomado del PDF", r.validacion)


# ----------------------------------------------------------------------------------------------
class AvisosDeSeguridad(Base):
    def test_aviso_con_icono_rojo_se_marca_con_su_color(self):
        pg = ps.Pagina()
        caja_aviso(pg, 71, 120, 453, 60, ROJO, ["Do not touch the blade while it is moving."], icono="imagen")
        r = self.convertir([pg])
        self.assertRegex(r.pagina(1), r"\*⚠ p001-a1 · aviso de color rojo[^*\n]*\*\n+"
                                      r"Do not touch the blade while it is moving\.\n+"
                                      r"\*⚠ fin p001-a1\*")
        self.assertValidacionLimpia(r)

    def test_aviso_de_texto_corto_no_se_convierte_en_figura(self):
        pg = ps.Pagina()
        caja_aviso(pg, 71, 120, 453, 60, ROJO, ["Wear protective gloves."], icono="imagen")
        r = self.convertir([pg])
        self.assertEqual([i for i in r.manifest["items"] if i["type"] == "figure"], [])
        self.assertNotIn("etiquetas:", r.pagina(1))

    def test_indice_avisos_md_y_manifest_listan_los_avisos(self):
        pg = ps.Pagina()
        caja_aviso(pg, 71, 120, 453, 60, NARANJA, ["Never connect the unit to a damaged socket."])
        caja_aviso(pg, 71, 220, 453, 60, ROJO, ["Keep children away from the unit during operation."])
        r = self.convertir([pg])
        self.assertIn("## Avisos de seguridad", r.indice)
        self.assertRegex(r.indice, r"\| naranja \| [^|]+ \| 1 \| 1 \|")
        self.assertRegex(r.indice, r"\| rojo \| [^|]+ \| 1 \| 1 \|")
        self.assertIn("[avisos.md](avisos.md)", r.indice)
        lista = (r.out / "avisos.md").read_text(encoding="utf-8")
        self.assertIn("p001-a1", lista)
        self.assertIn("Never connect the unit to a damaged socket.", lista)
        cal = r.manifest["callouts"]
        self.assertEqual([c["color"] for c in cal], ["naranja", "rojo"])
        self.assertEqual(cal[1]["page"], 1)
        self.assertIn("Keep children away from the unit", cal[1]["text"])
        self.assertTrue((r.out / "images" / "aviso-rojo.webp").exists()
                        or (r.out / "images" / "aviso-rojo.png").exists())

    def test_la_leyenda_del_pdf_da_el_significado_de_cada_color(self):
        p1 = ps.Pagina()
        caja_aviso(p1, 99, 124, 454, 64, ROJO, ["Danger", "Indicates an imminent danger situation which,",
                                                "if not avoided, will lead to death or serious injury."])
        caja_aviso(p1, 99, 200, 454, 64, NARANJA, ["Warning", "Indicates a potentially dangerous situation",
                                                   "which may lead to death or serious injury."])
        caja_aviso(p1, 99, 276, 454, 64, AMARILLO, ["Caution", "Indicates a potentially dangerous situation",
                                                    "which may lead to minor or moderate injury."])
        p2 = ps.Pagina()
        caja_aviso(p2, 71, 120, 453, 60, ROJO, ["Wear protective gloves."])
        caja_aviso(p2, 71, 220, 453, 60, AMARILLO, ["Beware of hot surfaces."])
        r = self.convertir([p1, p2])
        self.assertRegex(r.pagina(2), r"\*⚠ p002-a1 · aviso de color rojo → Danger \(leyenda p1\)\*")
        self.assertRegex(r.pagina(2), r"\*⚠ p002-a2 · aviso de color amarillo → Caution \(leyenda p1\)\*")
        self.assertRegex(r.indice, r"\| rojo \| Danger \(leyenda del PDF, p1\) \| 2 \| 1 \|")
        self.assertRegex(r.indice, r"\| naranja \| Warning \(leyenda del PDF, p1\) \| 1 \| 1 \|")

    def test_texto_del_aviso_justificado_sale_sin_espacios_dobles(self):
        pg = ps.Pagina()
        pg.rect(71, 120, 453, 60, AZUL_CLARO)
        pg.poligono([(99, 128), (119, 168), (79, 168)], ROJO)
        pg.texto(141, 140, "Indicates a potentially dangerous situation which, if not avoided,", tw=3.0)
        pg.texto(141, 152, "may lead to death or serious injury.")
        r = self.convertir([pg])
        texto = r.manifest["callouts"][0]["text"]
        self.assertNotIn("  ", texto)
        self.assertNotIn("  ", (r.out / "avisos.md").read_text(encoding="utf-8"))

    def test_recuadro_sin_color_no_se_marca(self):
        pg = ps.Pagina()
        pg.rect(71, 120, 453, 50, AZUL_CLARO)
        pg.texto(80, 138, "Remark")
        pg.texto(80, 152, "The display shows the last value measured at the selected temperature.")
        r = self.convertir([pg])
        self.assertNotIn("⚠", r.pagina(1))
        self.assertNotIn("callouts", {k for k, v in r.manifest.items() if v})

    def test_pegatina_amarilla_dentro_de_un_aviso_naranja_no_cambia_su_color(self):
        # la etiqueta adhesiva (fondo amarillo) empieza dentro de la franja del icono:
        # solo cuenta lo que cabe entero en esa franja, el icono
        pg = ps.Pagina()
        caja_aviso(pg, 99, 200, 454, 175, NARANJA, ["Fix the unit to the wall before using it."])
        pg.rect(200, 255, 322, 112, (1.0, 1.0, 0.0))
        pg.texto(260, 275, "WARNING")
        pg.texto(210, 290, "Read all the instructions before using the unit.")
        r = self.convertir([pg])
        self.assertEqual([c["color"] for c in r.manifest["callouts"]], ["naranja"])

    def test_imagen_dentro_de_un_aviso_se_conserva(self):
        pg = ps.Pagina()
        caja_aviso(pg, 71, 120, 453, 80, NARANJA,
                   ["Replace fuses only with fuses of the same rating and colour code."])
        # tira de colores (codigos de fusible) en el centro del recuadro
        franjas = [(255, 230, 0), (0, 0, 255), (255, 0, 0), (180, 120, 60), (230, 0, 230)]
        px = b"".join(bytes(franjas[(i * 5) // 100]) for _ in range(20) for i in range(100))
        pg.imagen(220, 160, 200, 30, 100, 20, px)
        r = self.convertir([pg])
        figs = [i for i in r.manifest["items"] if i["type"] == "figure"]
        self.assertEqual(len(figs), 1)
        self.assertGreater(figs[0]["bbox"][2] - figs[0]["bbox"][0], 150)    # la tira, no el icono
        self.assertEqual(r.manifest["callouts"][0]["color"], "naranja")


if __name__ == "__main__":
    unittest.main()
