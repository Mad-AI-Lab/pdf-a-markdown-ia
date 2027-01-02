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


LARGA = ["Bomba de la fuente,", "luz del jardin, timbre", "de la puerta, motor de", "la persiana, riego de", "las macetas, reloj de",
         "la cocina, radio del", "taller, farol de la", "entrada, campana del", "patio, ventilador del", "desvan, lampara de la", "escalera, horno chico"]


def celda_larga(filas):
    """Tres columnas con rayas; la segunda fila trae una celda de mas de 35 palabras."""
    pg = ps.Pagina(ancho=420, alto=595)
    pg.texto(40, 40, "Lista de la caja de prueba")
    x, y, ys = [40, 80, 220, 270], 60, [60]
    for a, textos, c in filas:
        for k, t in enumerate(textos):
            pg.texto(84, y + 11 + 10 * k, t, size=8)
        medio = y + 6 + 5 * len(textos)
        pg.texto(50, medio, a, size=8)
        pg.texto(230, medio, c, size=8)
        y += 10 * len(textos) + 6
        ys.append(y)
    for yy in ys:
        raya(pg, x[0], yy, x[-1])
    for xx in x:
        vertical(pg, xx, ys[0], ys[-1])
    pg.texto(40, y + 30, "Las piezas de repuesto se guardan en el taller.")
    return pg


class CeldaLarga(Base):
    def tablas(self, filas):
        r = self.convertir([celda_larga(filas)])
        return [(r.out / "tables" / f"{i['id']}.md").read_text(encoding="utf-8")
                for i in r.manifest["items"] if i["type"] == "table"]

    def test_una_lista_numerada_con_sus_valores_es_tabla_aunque_una_celda_sea_larga(self):
        [md] = self.tablas([("1", ["Campana"], "10"), ("2", LARGA, "7,5"), ("3", ["Farol"], "15"),
                            ("4", ["Reloj"], "20"), ("5", ["Radio"], "25")])
        filas = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in md.splitlines() if ln.startswith("|")]
        self.assertIn(["3", "Farol", "15"], filas, md)
        self.assertTrue(any(f[0] == "2" and f[-1] == "7,5" for f in filas), md)

    def test_unos_pasos_con_un_parrafo_largo_siguen_siendo_texto(self):
        self.assertEqual(self.tablas([("1", ["Campana"], "ver"), ("2", LARGA, "ver"), ("3", ["Farol"], "ver"),
                                      ("4", ["Reloj"], "ver"), ("5", ["Radio"], "ver")]), [])


if __name__ == "__main__":
    unittest.main()
