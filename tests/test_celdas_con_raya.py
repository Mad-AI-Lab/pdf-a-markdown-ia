"""Tests: una columna que el PDF escribe como un solo bloque de texto (valores muy juntos)
no se junta en una celda si entre las filas hay una raya dibujada.
La regla de juntar celdas es para hojas de calculo sin rayas entre filas. Textos inventados.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pdf_sintetico as ps  # noqa: E402
from test_avisos_y_orden import Base  # noqa: E402
from test_tablas_de_rayas import raya  # noqa: E402

FILAS = [("Lamp", "Power"), ("Front glow", "7W"), ("Side blink", "18W"), ("Rear mist", "23W"),
         ("Boot spot", "4W"), ("Desk lamp", "9W")]


def vertical(pg, x, y0, y1):
    pg.ops.append(b"0 0 0 RG 0.6 w %g %g m %g %g l S" % (x, pg.alto - y0, x, pg.alto - y1))


def rejilla(alto_fila, con_rayas_entre_filas=True):
    pg = ps.Pagina(ancho=420, alto=595)
    pg.texto(40, 50, "Bulb list for the test car")
    x = [40, 160, 260]
    y0 = 70
    ys = [y0 + alto_fila * k for k in range(len(FILAS) + 1)]
    for k, y in enumerate(ys):
        if con_rayas_entre_filas or k in (0, 1, len(ys) - 1):
            raya(pg, x[0], y, x[-1])
    for xx in x:
        vertical(pg, xx, ys[0], ys[-1])
    for k, (a, b) in enumerate(FILAS):
        base = ys[k] + alto_fila - 3
        pg.texto(44, base, a, size=8)
        pg.texto(164, base, b, size=8)
    pg.texto(40, ys[-1] + 30, "Spare bulbs are sold by the dealer in small boxes.")
    return pg


class CeldasConRaya(Base):
    def tabla_md(self, pg):
        r = self.convertir([pg])
        tablas = [i for i in r.manifest["items"] if i["type"] == "table"]
        self.assertEqual(len(tablas), 1)
        return (r.out / "tables" / f"{tablas[0]['id']}.md").read_text(encoding="utf-8")

    def test_valores_juntos_con_rayas_quedan_en_su_fila(self):
        md = self.tabla_md(rejilla(alto_fila=10))
        filas = [[c.strip() for c in ln.strip().strip("|").split("|")]
                 for ln in md.splitlines() if ln.startswith("|")]
        for a, b in FILAS:
            self.assertIn([a, b], filas, f"{a!r} sin su valor {b!r} en su fila:\n{md}")


if __name__ == "__main__":
    unittest.main()
