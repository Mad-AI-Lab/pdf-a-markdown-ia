"""Tests: arreglos de tablas y figuras vistos en un manual de lavavajillas.

- Una imagen dentro de un grupo (form XObject) movido y ampliado sale en su sitio (un QR salia
  en una esquina, con otro trozo de la pagina).
- Una tabla con solo la cabecera rayada: el cuerpo, sin rayas, acaba en el primer hueco.
- Cada tabla guarda tambien su imagen, para verla tal como esta en el PDF.
- Un dibujo que se mete en la primera fila de una tabla acaba donde empieza la tabla.
Textos inventados.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pdf_sintetico as ps  # noqa: E402
from test_avisos_y_orden import Base  # noqa: E402
from test_tablas_de_rayas import raya, raya_partida, tabla_de_rayas  # noqa: E402


def cuadros_px(lado):
    out = bytearray()
    for j in range(lado):
        for i in range(lado):
            out += bytes((0, 0, 0) if (i // 5 + j // 5) % 2 else (255, 255, 255))
    return bytes(out)


class TablasLavavajillas(Base):
    def items(self, r, tipo):
        return [i for i in r.manifest["items"] if i["type"] == tipo]

    def test_imagen_dentro_de_un_grupo_sale_en_su_sitio(self):
        pg = ps.Pagina(ancho=420, alto=595)
        pg.texto(40, 60, "Scan the square code below to install the helper app.")
        # grupo en (40, 100) ampliado 2 veces; dentro, la imagen en (5, 5) y de 40 de lado
        pg.imagen_en_grupo(40, 100, 2, 5, 5, 40, 60, 60, cuadros_px(60))
        pg.texto(40, 300, "After that the machine is linked to the phone.")
        r = self.convertir([pg])
        figs = self.items(r, "figure")
        self.assertEqual(len(figs), 1)
        x0, y0, x1, y1 = figs[0]["bbox"]
        self.assertAlmostEqual(x0, 50, delta=3)
        self.assertAlmostEqual(y0, 100, delta=3)
        self.assertAlmostEqual(x1, 130, delta=3)
        self.assertAlmostEqual(y1, 180, delta=3)

    def test_tabla_con_solo_la_cabecera_rayada(self):
        pg = ps.Pagina(ancho=420, alto=595)
        cortes = [30, 120, 210]
        raya_partida(pg, 80, cortes)
        pg.texto(34, 92, "Step", negrita=True)
        pg.texto(124, 92, "Benefit", negrita=True)
        raya_partida(pg, 96, cortes)
        for k in range(3):
            pg.texto(34, 108 + 11 * k, f"rinse tray {k}")
            pg.texto(124, 108 + 11 * k, f"keeps it fresh {k}")
        pg.texto(30, 180, "Cleaning the machine removes old grease from the pipes inside.")
        r = self.convertir([pg])
        tablas = self.items(r, "table")
        self.assertEqual(len(tablas), 1)
        md = (r.out / "tables" / f"{tablas[0]['id']}.md").read_text(encoding="utf-8")
        self.assertIn("rinse tray 2", md)
        self.assertIn("keeps it fresh 2", md)
        self.assertNotIn("old grease", md)
        self.assertValidacionLimpia(r)

    def test_dos_rayas_sin_cuerpo_debajo_siguen_sin_ser_tabla(self):
        pg = ps.Pagina(ancho=595, alto=842)
        raya_partida(pg, 80, [40, 200, 550])
        pg.texto(44, 93, "Note")
        pg.texto(204, 93, "Keep the lid closed while the program runs")
        raya_partida(pg, 100, [40, 200, 550])
        pg.texto(40, 160, "A paragraph far below the two rules, with plenty of words in it.")
        r = self.convertir([pg])
        self.assertEqual(self.items(r, "table"), [])

    def test_cada_tabla_guarda_su_imagen(self):
        r = self.convertir([tabla_de_rayas()])
        tablas = self.items(r, "table")
        self.assertEqual(len(tablas), 1)
        img = tablas[0].get("image")
        self.assertTrue(img)
        self.assertTrue((r.out / img).is_file())

    def test_dibujo_que_entra_en_la_tabla_acaba_donde_empieza(self):
        pg = ps.Pagina(ancho=595, alto=842)
        # panel dibujado: un marco con muchos trazos dentro, de y=40 a y=130
        pg.ops.append(b"0 0 0 RG 1 w 40 %g 260 90 re S" % (842 - 130))
        for k in range(12):
            raya(pg, 50, 50 + 6 * k, 250)
        cortes = [40, 200, 550]
        y = 120
        for i in range(4):
            raya_partida(pg, y, cortes)
            pg.texto(44, y + 13, f"Key {i}")
            pg.texto(204, y + 13, f"Turns the machine part number {i} on")
            y += 20
        raya_partida(pg, y, cortes)
        r = self.convertir([pg])
        tablas = self.items(r, "table")
        self.assertEqual(len(tablas), 1)
        top = tablas[0]["bbox"][1]
        for f in self.items(r, "figure"):
            self.assertLessEqual(f["bbox"][3], top + 1)

    def test_primera_columna_con_numeros_dibujados(self):
        # leyenda: la primera columna son numeros dibujados (cuadritos), no texto
        pg = ps.Pagina(ancho=420, alto=595)
        cortes = [30, 70, 390]
        y = 60
        for i in range(5):
            raya_partida(pg, y, cortes)
            pg.rect(36, y + 4, 10, 10, (0.1, 0.4, 0.8))
            pg.texto(74, y + 13, f"Button for the program number {i}")
            y += 20
        raya_partida(pg, y, cortes)
        r = self.convertir([pg])
        tablas = self.items(r, "table")
        self.assertEqual(len(tablas), 1)
        md = (r.out / "tables" / f"{tablas[0]['id']}.md").read_text(encoding="utf-8")
        self.assertIn("program number 4", md)

    def test_dos_tablas_lado_a_lado(self):
        pg = ps.Pagina(ancho=420, alto=595)
        for cortes, nombre in (([26, 112, 198], "left"), ([218, 305, 391], "right")):
            y = 60
            for i in range(3):
                raya_partida(pg, y, cortes)
                pg.texto(cortes[0] + 3, y + 13, f"{nombre} a{i}")
                pg.texto(cortes[1] + 3, y + 13, f"{nombre} b{i}")
                y += 20
            raya_partida(pg, y, cortes)
        r = self.convertir([pg])
        tablas = self.items(r, "table")
        self.assertEqual(len(tablas), 2)
        textos = [(r.out / "tables" / f"{t['id']}.md").read_text(encoding="utf-8") for t in tablas]
        self.assertTrue(any("left b2" in t and "right" not in t for t in textos))
        self.assertTrue(any("right b2" in t and "left" not in t for t in textos))

    def test_ultima_fila_sin_raya_que_sigue_hasta_el_pie(self):
        # la tabla sigue en la pagina siguiente: su ultima fila no lleva raya de cierre
        pg = ps.Pagina(ancho=420, alto=595)
        cortes = [30, 150, 390]
        y = 455
        for i in range(3):
            raya_partida(pg, y, cortes)
            pg.texto(34, y + 13, f"Fault E{i}")
            pg.texto(154, y + 13, f"Check the filter number {i}")
            y += 20
        raya_partida(pg, y, cortes)
        pg.texto(34, y + 13, "Fault E9")
        pg.texto(154, y + 13, "Call the service team")
        pg.texto(154, y + 24, "with the model code")
        r = self.convertir([pg])
        tablas = self.items(r, "table")
        self.assertEqual(len(tablas), 1)
        md = (r.out / "tables" / f"{tablas[0]['id']}.md").read_text(encoding="utf-8")
        self.assertIn("Fault E9", md)
        self.assertIn("model code", md)

    def test_cables_dobles_de_un_dibujo_no_son_tabla(self):
        # dibujo de mandos con cables: rayas partidas a 1 pt unas de otras, arriba y abajo
        pg = ps.Pagina(ancho=420, alto=595)
        for y0 in (200, 420):
            for dy in (0, 1, 2):
                raya_partida(pg, y0 + dy, [60, 105, 145])
            pg.texto(62, y0 - 6, "BLUE")
            pg.texto(108, y0 - 6, "HRC")
            pg.texto(62, y0 + 14, "BLACK")
        r = self.convertir([pg])
        self.assertEqual(self.items(r, "table"), [])

    def test_plano_con_marcos_grandes_no_es_tabla(self):
        # plano de medidas: rayas partidas dentro de un marco grande lleno de trazos
        pg = ps.Pagina(ancho=595, alto=842)
        pg.ops.append(b"0 0 0 RG 0.5 w 40 %g 500 300 re S" % (842 - 400))
        for k in range(40):
            x, y = 60 + (k % 10) * 45, 842 - 130 - (k // 10) * 60
            pg.ops.append(b"0 0 0 RG 0.3 w %g %g m %g %g l S" % (x, y, x + 20, y - 20))
        for y in (120, 180, 240, 300):
            raya_partida(pg, y, [40, 300, 540])
        pg.texto(44, 135, "663")
        pg.texto(304, 135, "217")
        pg.texto(44, 195, "794")
        pg.texto(304, 255, "290")
        r = self.convertir([pg])
        self.assertEqual(self.items(r, "table"), [])

    def test_nota_bajo_una_tabla_cerrada_no_es_fila(self):
        pg = ps.Pagina(ancho=420, alto=595)
        cortes = [30, 150, 390]
        y = 100
        for i in range(3):
            raya_partida(pg, y, cortes)
            pg.texto(34, y + 13, f"Fault E{i}")
            pg.texto(154, y + 13, f"Check the filter number {i}")
            y += 20
        raya_partida(pg, y, cortes)
        pg.texto(34, y + 11, "* model")
        r = self.convertir([pg])
        tablas = self.items(r, "table")
        self.assertEqual(len(tablas), 1)
        md = (r.out / "tables" / f"{tablas[0]['id']}.md").read_text(encoding="utf-8")
        self.assertNotIn("model", md)

    def test_cabecera_rayada_con_parrafo_pegado_debajo(self):
        pg = ps.Pagina(ancho=420, alto=595)
        cortes = [30, 120, 210]
        raya_partida(pg, 80, cortes)
        pg.texto(34, 92, "Step", negrita=True)
        pg.texto(124, 92, "Benefit", negrita=True)
        raya_partida(pg, 96, cortes)
        for k in range(3):
            pg.texto(34, 108 + 11 * k, f"rinse tray {k}")
            pg.texto(124, 108 + 11 * k, f"keeps it fresh {k}")
        pg.texto(30, 141, "Cleaning the machine removes old grease from the pipes inside.")
        r = self.convertir([pg])
        tablas = self.items(r, "table")
        self.assertEqual(len(tablas), 1)
        md = (r.out / "tables" / f"{tablas[0]['id']}.md").read_text(encoding="utf-8")
        self.assertIn("keeps it fresh 2", md)
        self.assertNotIn("old grease", md)


if __name__ == "__main__":
    unittest.main()
