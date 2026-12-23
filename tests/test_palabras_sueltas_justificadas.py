"""v1.7.5: en una columna estrecha justificada, una linea de solo tres palabras ("enciende   la
   luz") tiene huecos enormes. La palabra del centro quedaba en un bloque suelto y salia como
   titulo ("#### la") fuera de su frase. Si los trozos de la linea llenan la columna de borde a
   borde, son una sola linea aunque el hueco sea grande.
Textos inventados.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pdf_sintetico as ps  # noqa: E402
from test_avisos_y_orden import Base  # noqa: E402
from test_titulos_con_vineta import ancho, justificada  # noqa: E402

X0, X1, PASO = 67.1, 213.0, 9.8    # columna y huecos (> 2,5 x la letra) como en el PDF real


def columna(pg, y, filas):
    """Filas en negrita justificadas entre X0 y X1; tupla = linea de tres palabras partida a mano
    (cada palabra en su sitio, como la escribe el PDF); la ultima fila sin justificar."""
    for i, t in enumerate(filas):
        yy = y + PASO * i
        if isinstance(t, tuple):
            a, b, c = t
            pg.texto(X0, yy, a, size=9, negrita=True)
            pg.texto(X1 - ancho(c) - ancho(b) - (X1 - X0 - ancho(a) - ancho(b) - ancho(c)) / 2, yy, b,
                     size=9, negrita=True)
            pg.texto(X1 - ancho(c), yy, c, size=9, negrita=True)
        elif i == len(filas) - 1:
            pg.texto(X0, yy, t, size=9, negrita=True)
        else:
            justificada(pg, X0, yy, t, X1)


class PalabrasSueltasJustificadas(Base):
    def test_palabra_del_centro_no_es_titulo(self):
        pg = ps.Pagina()
        columna(pg, 200, ["Si deja la linterna encendida", "toda la noche en el cobertizo,",
                          "las pilas se gastan y se", ("enciende", "la", "luz"),
                          "roja del cargador. Lleve la", "linterna a un sitio seco y deje",
                          "que se enfrie."])
        r = self.convertir([pg])
        pag = r.pagina(1)
        self.assertNotRegex(pag, r"(?m)^#+ +la *$")
        self.assertRegex(pag, r"enciende\**\s+\**la\**\s+\**luz")
        self.assertValidacionLimpia(r)

    def test_linea_con_numero_de_lista_que_sobresale(self):
        """"1. Pongase   el   casco": el numero sobresale a la izquierda de la columna (sangria
        francesa) y la palabra del centro tampoco es un titulo."""
        pg = ps.Pagina()
        x, sangria = 236.7, 9.9
        pg.texto(x, 200, "1. Pongase", size=9, negrita=True)
        pg.texto(318.6, 200, "el", size=9, negrita=True)
        pg.texto(388.2 - ancho("casco"), 200, "casco", size=9, negrita=True)
        for i, t in enumerate(["bien sujeto y abroche la correa", "debajo de la barbilla antes de",
                               "salir con la bicicleta."]):
            if i == 2:
                pg.texto(x + sangria, 200 + PASO * (i + 1), t, size=9, negrita=True)
            else:
                justificada(pg, x + sangria, 200 + PASO * (i + 1), t, 388.2)
        r = self.convertir([pg])
        pag = r.pagina(1)
        self.assertNotRegex(pag, r"(?m)^#+ +el *$")
        self.assertRegex(pag, r"Pongase\**\s+\**el\**\s+\**casco")
        self.assertValidacionLimpia(r)

    def test_dos_columnas_no_se_unen(self):
        """Freno: una palabra de otra columna en la misma linea base no entra en la frase."""
        pg = ps.Pagina()
        columna(pg, 200, ["Si deja la linterna encendida", "toda la noche en el cobertizo,",
                          "las pilas se gastan pronto."])
        pg.texto(320, 200 + PASO, "Cuidado", size=9, negrita=True)
        r = self.convertir([pg])
        pag = r.pagina(1)
        self.assertNotRegex(pag, r"cobertizo,\**\s+\**Cuidado")
        self.assertValidacionLimpia(r)


if __name__ == "__main__":
    unittest.main()
