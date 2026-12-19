"""v1.7.2: lineas que empiezan por vineta salian como titulos ("#### • Para").

1. Una linea en negrita (o mas grande) que empieza por vineta es un elemento de lista, no un titulo.
2. En una columna justificada, el primer trozo de una linea partida en tres ("• Para" | "lavar" |
   "la rueda de") se une aunque la columna que lo abarca sea el bloque del tercer trozo.
Textos inventados.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pdf_sintetico as ps  # noqa: E402
from test_avisos_y_orden import Base  # noqa: E402


def ancho(t, size=9):
    """Ancho real de un texto en Helvetica-Bold (metricas de pdfminer)."""
    from pdfminer.fontmetrics import FONT_METRICS
    w = FONT_METRICS["Helvetica-Bold"][1]
    return sum(w.get(c, 556) for c in t) * size / 1000


def justificada(pg, x, y, t, fin, size=9):
    """Linea en negrita que acaba justo en `fin` (espacio entre palabras ensanchado)."""
    tw = (fin - x - ancho(t, size)) / max(t.count(" "), 1)
    pg.texto(x, y, t, size=size, negrita=True, tw=tw)


class TitulosConVineta(Base):
    def test_linea_en_negrita_con_vineta_no_es_titulo(self):
        pg = ps.Pagina()
        pg.texto(72, 200, "Mantenimiento del cobertizo", size=14, negrita=True)
        pg.texto(72, 230, "• Barra la entrada cada semana", negrita=True)
        pg.texto(72, 250, "El suelo de tablas dura mas si se mantiene seco y limpio todo el ano.")
        r = self.convertir([pg])
        pag = r.pagina(1)
        self.assertNotRegex(pag, r"(?m)^#+ *[•\-]")
        self.assertIn("- **Barra la entrada cada semana**", pag)
        self.assertRegex(pag, r"(?m)^#+ Mantenimiento del cobertizo$")
        self.assertValidacionLimpia(r)

    def test_primer_trozo_con_vineta_se_une_a_su_linea(self):
        pg = ps.Pagina()
        x, paso = 236.2, 9.8
        filas = ["• Pinte las vigas del techo con una", "brocha ancha y deje secar la capa",
                 "antes de dar la segunda mano fina.", None,
                 "estructura de madera con un trapo", "suave y seco o uno humedecido en",
                 "agua templada sin jabon ninguno."]
        for i, t in enumerate(filas):
            y = 200 + paso * i
            if t is None:
                pg.texto(x, y, "• Para", size=9, negrita=True)
                pg.texto(x + 42.1, y, "lavar", size=9, negrita=True)
                justificada(pg, x + 42.1 + ancho("lavar") + 11, y, "la rueda de", 387.7)
            elif t.startswith("agua"):
                pg.texto(x + 8.5, y, t, size=9, negrita=True)        # ultima linea: sin justificar
            else:
                justificada(pg, x if t.startswith("•") else x + 8.5, y, t, 387.7)
        r = self.convertir([pg])
        pag = r.pagina(1)
        self.assertNotRegex(pag, r"(?m)^#+ *[•\-]")
        self.assertRegex(pag, r"- \**Para lavar la rueda de")
        self.assertValidacionLimpia(r)


if __name__ == "__main__":
    unittest.main()
