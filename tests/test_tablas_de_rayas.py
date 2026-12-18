"""Tests: tablas dibujadas solo con rayas horizontales (sin lineas verticales).

Muchos manuales ponen la tabla de averias asi: una raya bajo cada fila y nada entre columnas.
Cada raya va partida justo donde empieza la columna siguiente, y esas uniones marcan las
columnas. Antes la tabla salia como texto suelto con las dos columnas mezcladas.
Textos inventados.

Ejecutar desde la raiz del repositorio:
    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pdf_sintetico as ps  # noqa: E402
from test_avisos_y_orden import Base  # noqa: E402

LARGO = ("The blue lever is stuck because the small spring behind the cover has moved out of its "
         "place and now presses against the frame when the door closes")


def raya(pg, x0, y, x1):
    """Raya horizontal como las de los PDF reales: un trazo, no un rectangulo relleno."""
    pg.ops.append(b"0 0 0 RG 0.6 w %g %g m %g %g l S" % (x0, pg.alto - y, x1, pg.alto - y))


def raya_partida(pg, y, cortes):
    """Una raya por columna, unidas en los cortes (asi dibujan la tabla muchos fabricantes)."""
    for a, b in zip(cortes, cortes[1:]):
        raya(pg, a, y, b)


def tabla_de_rayas(filas_derecha_por_izquierda=(1, 3, 1)):
    pg = ps.Pagina(ancho=595, alto=842)
    cortes = [40, 200, 550]
    pg.texto(40, 60, "Small faults")
    y = 80
    raya_partida(pg, y, cortes)
    pg.texto(44, y + 13, "Fault", negrita=True)
    pg.texto(204, y + 13, "Cause and remedy", negrita=True)
    y += 20
    raya_partida(pg, y, cortes)
    n = 0
    for i, subfilas in enumerate(filas_derecha_por_izquierda):
        pg.texto(44, y + 13, f"Code F{i + 1}0")
        for k in range(subfilas):
            n += 1
            pg.texto(204, y + 13, f"Cause {n}: the drum turns too slowly")
            alto = 22
            if n == 2:  # una celda con un parrafo largo (mas de 35 palabras)
                palabras = (LARGO + " " + LARGO).split()
                for j in range(0, len(palabras), 9):
                    pg.texto(204, y + 26 + 12 * (j // 9), " ".join(palabras[j:j + 9]))
                alto = 26 + 12 * ((len(palabras) + 8) // 9)
            y += alto
            if k < subfilas - 1:
                raya(pg, cortes[1], y, cortes[2])  # solo la columna derecha: la izquierda abarca varias
        raya_partida(pg, y, cortes)
    pg.texto(40, y + 30, "Contact the service if the fault persists.")
    return pg


class TablasDeRayas(Base):
    def tablas(self, r):
        return [i for i in r.manifest["items"] if i["type"] == "table"]

    def test_tabla_de_rayas_partidas_sale_como_tabla(self):
        r = self.convertir([tabla_de_rayas()])
        tablas = self.tablas(r)
        self.assertEqual(len(tablas), 1)
        md = (r.out / "tables" / f"{tablas[0]['id']}.md").read_text(encoding="utf-8")
        self.assertIn("Fault", md)
        self.assertIn("Cause and remedy", md)
        # cada causa en su fila, junto a su codigo; el parrafo largo entero en su celda
        filas = [l for l in md.splitlines() if l.startswith("|")]
        self.assertTrue(any("Code F10" in l and "Cause 1:" in l for l in filas))
        self.assertTrue(any("Code F20" in l and "Cause 2:" in l and "frame when the door closes" in l
                            for l in filas))
        self.assertTrue(any("Cause 4:" in l for l in filas))
        self.assertNotIn("Small faults", md)
        self.assertNotIn("Contact the service", md)
        self.assertValidacionLimpia(r)

    def test_separadores_enteros_en_texto_a_dos_columnas_no_son_tabla(self):
        pg = ps.Pagina(ancho=595, alto=842)
        for k, y in enumerate((80, 200, 320)):
            raya(pg, 40, y, 550)
            for j in range(6):
                pg.texto(44, y + 16 + 12 * j, f"Left column text line {j} of part {k}")
                pg.texto(304, y + 16 + 12 * j, f"Right column text line {j} of part {k}")
        r = self.convertir([pg])
        self.assertEqual(self.tablas(r), [])

    def test_dos_rayas_partidas_no_son_tabla(self):
        pg = ps.Pagina(ancho=595, alto=842)
        raya_partida(pg, 80, [40, 200, 550])
        pg.texto(44, 93, "Note")
        pg.texto(204, 93, "Keep the lid closed while the program runs")
        raya_partida(pg, 100, [40, 200, 550])
        r = self.convertir([pg])
        self.assertEqual(self.tablas(r), [])

    def test_celdas_con_columnas_escondidas_no_son_tabla(self):
        # ficha tecnica: la celda derecha tiene etiqueta y valor en dos columnas sin raya entre ellas;
        # leida como una sola celda se mezclarian. En la duda se queda como texto, como antes.
        pg = ps.Pagina(ancho=595, alto=842)
        cortes, y = [40, 160, 550], 80
        raya_partida(pg, y, cortes)
        for i in range(3):
            pg.texto(44, y + 14, f"Group {i}")
            for j in range(3):
                pg.texto(164, y + 14 + 12 * j, f"Label {i}{j} long")
                pg.texto(330, y + 14 + 12 * j, f"Value {i}{j} units")
            y += 44
            raya_partida(pg, y, cortes)
        r = self.convertir([pg])
        self.assertEqual(self.tablas(r), [])

    def test_rejilla_casi_vacia_de_un_plano_no_es_tabla(self):
        # plano con cotas: rayas partidas pero casi sin texto
        pg = ps.Pagina(ancho=595, alto=842)
        cortes = [40, 150, 260, 370, 480]
        for k, y in enumerate((80, 120, 160, 200, 240)):
            raya_partida(pg, y, cortes)
        pg.texto(44, 95, "541")
        pg.texto(154, 95, "148")
        pg.texto(264, 175, "15,5")
        r = self.convertir([pg])
        self.assertEqual(self.tablas(r), [])


if __name__ == "__main__":
    unittest.main()
