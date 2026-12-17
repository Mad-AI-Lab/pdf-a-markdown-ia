"""Tests: hojas de montaje con varios pasos en recuadros numerados.

Algunos fabricantes ponen todo el montaje en una sola hoja de dibujos: cada paso en un recuadro
con su numero en la esquina de arriba a la izquierda. Antes salia como 1-4 figuras enormes; ahora
sale ademas una figura por paso, con sus etiquetas. Textos inventados.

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
from test_dibujos_con_texto import dibujo, marco  # noqa: E402


def hoja(pasos, ancho=260, alto=220, columnas=2, hueco=4, detalle=False, bajar=0, sub=False):
    """Recuadros casi pegados dentro de un marco comun, como las hojas de montaje reales."""
    pg = ps.Pagina(ancho=595, alto=842)
    filas = (pasos + columnas - 1) // columnas
    marco(pg, 24, 54, columnas * (ancho + hueco) + 8, filas * (alto + hueco) + 8)
    for k in range(pasos):
        x = 30 + (k % columnas) * (ancho + hueco)
        y = 60 + (k // columnas) * (alto + hueco) + (bajar if k == 0 else 0)
        if sub and k == pasos - 1:  # ultimo paso partido en 4a (con marco) y 4b (sin marco)
            marco(pg, x, y, ancho, alto // 2 - 4)
            pg.texto(x + 4, y + 16, f"{k + 1}a", size=15)
            pg.texto(x + 4, y + alto // 2 + 16, f"{k + 1}b", size=15)
            dibujo(pg, x + 40, y + alto // 2 + 40, 25, 25)
            continue
        marco(pg, x, y, ancho, alto)
        pg.texto(x + 4, y + 16, str(k + 1), size=16)
        dibujo(pg, x + 40, y + 40, 25, 25)
        pg.texto(x + 150, y + 120, f"Part {k + 11}")
        if detalle:  # detalle dentro del paso con un numero de accion mas pequeno en su esquina
            marco(pg, x + 120, y + 140, 110, 70)
            pg.texto(x + 124, y + 152, "7", size=11)
    return pg


class HojasDeMontaje(Base):
    def figuras(self, r):
        return [i for i in r.manifest["items"] if i["type"] == "figure"]

    def test_cada_paso_numerado_sale_como_figura_propia_con_sus_etiquetas(self):
        r = self.convertir([hoja(6)])
        pasos = [f for f in self.figuras(r) if f.get("step")]
        self.assertEqual([f["step"] for f in pasos], ["1", "2", "3", "4", "5", "6"])
        self.assertIn("Part 13", " ".join(pasos[2]["labels"]))
        self.assertNotIn("Part 14", " ".join(pasos[2]["labels"]))
        self.assertIn("paso 3", r.pagina(1))
        self.assertValidacionLimpia(r)

    def test_numeros_de_accion_en_detalles_no_son_pasos(self):
        r = self.convertir([hoja(4, detalle=True)])
        pasos = [f["step"] for f in self.figuras(r) if f.get("step")]
        self.assertEqual(pasos, ["1", "2", "3", "4"])
        self.assertValidacionLimpia(r)

    def test_pasos_de_una_fila_salen_en_orden_aunque_no_esten_a_la_misma_altura(self):
        r = self.convertir([hoja(4, bajar=2.5)])
        pag = r.pagina(1)
        self.assertLess(pag.index("paso 1"), pag.index("paso 2"))
        self.assertLess(pag.index("paso 2"), pag.index("paso 3"))

    def test_subpaso_sin_marco_propio_sale_debajo_del_anterior(self):
        r = self.convertir([hoja(4, sub=True)])
        pasos = [f["step"] for f in self.figuras(r) if f.get("step")]
        self.assertEqual(pasos, ["1", "2", "3", "4a", "4b"])
        self.assertValidacionLimpia(r)

    def test_cantidad_en_la_esquina_no_es_numero_de_paso(self):
        pg = hoja(4)
        pg.texto(30 + 264 + 30, 60 + 18, "4x", size=18)   # cantidad de piezas junto al numero del paso 2
        r = self.convertir([pg])
        pasos = [f["step"] for f in self.figuras(r) if f.get("step")]
        self.assertEqual(pasos, ["1", "2", "3", "4"])

    def test_dos_recuadros_no_son_una_hoja_de_montaje(self):
        r = self.convertir([hoja(2)])
        self.assertEqual([f for f in self.figuras(r) if f.get("step")], [])


if __name__ == "__main__":
    unittest.main()
