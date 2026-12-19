"""v1.7.1: vinetas que salian como "(cid:129)" y trozos de linea sueltos en columnas estrechas.

1. pdfminer no sabe pasar a letra algunos codigos (p. ej. el 129 en WinAnsiEncoding, que segun la
   norma PDF es la vineta) y escribe "(cid:129)". Ahora se pregunta a PDFium; si tampoco lo sabe,
   sale como glifo desconocido "⟦?⟧". Nunca debe llegar "(cid:N)" al texto.
2. En columnas estrechas y justificadas, la continuacion sangrada de un elemento de lista y las
   palabras separadas por un espacio muy ensanchado salian como parrafos sueltos.
Textos inventados.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pdf_sintetico as ps  # noqa: E402
from test_avisos_y_orden import Base  # noqa: E402


class GlifosSinLetra(Base):
    def test_codigo_129_de_winansi_sale_como_vineta(self):
        pg = ps.Pagina()
        pg.texto(72, 200, "Antes de salir compruebe lo siguiente:")
        pg.texto_crudo(72, 212, b"\x81 Revise las ruedas del remolque.")
        pg.texto_crudo(72, 224, b"\x81 Cierre bien la tapa del cofre.")
        r = self.convertir([pg])
        pag = r.pagina(1)
        self.assertNotIn("(cid:", pag)
        self.assertIn("- Revise las ruedas del remolque.", pag)
        self.assertIn("- Cierre bien la tapa del cofre.", pag)
        self.assertValidacionLimpia(r)

    def test_vineta_en_pagina_girada_no_estropea_las_demas_paginas(self):
        # en una pagina girada no se pregunta a PDFium; eso no debe valer para el resto del PDF
        girada = ps.Pagina(842, 595, giro=90)
        girada.texto_crudo(72, 200, b"\x81 Primera hoja apaisada del cuaderno.")
        normal = ps.Pagina()
        normal.texto_crudo(72, 200, b"\x81 Segunda hoja con la lista de tareas.")
        r = self.convertir([girada, normal])
        self.assertNotIn("(cid:", r.pagina(1) + r.pagina(2))
        self.assertIn("- Segunda hoja con la lista de tareas.", r.pagina(2))

    def test_glifo_sin_letra_conocida_sale_marcado(self):
        pg = ps.Pagina()
        pg.texto_crudo(72, 200, b"Pulse \x81 para abrir el cofre.", fuente=b"/F3")
        r = self.convertir([pg])
        pag = r.pagina(1)
        self.assertNotIn("(cid:", pag)
        self.assertIn("Pulse ⟦?⟧ para abrir el cofre.", pag)
        self.assertValidacionLimpia(r)


def columna(pg, x, base, lineas, size=9, paso=9.8):
    for i, (dx, t) in enumerate(lineas):
        if isinstance(t, tuple):                  # linea partida en trozos: (x, texto) cada uno
            for xt, tt in t:
                pg.texto(x + xt, base + paso * i, tt, size=size)
        else:
            pg.texto(x + dx, base + paso * i, t, size=size)


class TrozosSueltos(Base):
    def test_continuacion_sangrada_de_un_elemento_de_lista_va_con_su_frase(self):
        pg = ps.Pagina()
        columna(pg, 54, 100, [
            (0, "Se pueden usar piezas como;"),
            (0, "- Pieza de madera que lleve barniz"),
            (8.6, "(Bz),"),
            (0, "- Pieza de metal que lleve cromado"),
            (8.6, "(Cromo, Cr),"),
            (0, "- Otras piezas que lleven pintura"),
            (8.6, "o laca pueden rayar la mesa del"),
            (8.6, "taller si no se protegen antes."),
        ])
        r = self.convertir([pg])
        pag = r.pagina(1)
        self.assertIn("- Pieza de madera que lleve barniz\n(Bz),", pag)
        self.assertIn("- Pieza de metal que lleve cromado\n(Cromo, Cr),", pag)
        self.assertValidacionLimpia(r)

    def test_palabra_separada_por_hueco_ancho_en_columna_justificada_se_une(self):
        pg = ps.Pagina()
        columna(pg, 62.6, 100, [
            (0, "el cajon de abajo guarda las llaves"),
            (0, "de repuesto y los tornillos largos"),
            (0, ((0, "cuidado,"), (50, "humedad"), (95, "excesiva,"))),
            (0, "y tambien las arandelas pequenas"),
            (0, "que se usan para fijar el estante."),
        ])
        r = self.convertir([pg])
        pag = r.pagina(1)
        self.assertIn("cuidado, humedad excesiva,", pag)
        self.assertNotRegex(pag, r"(?m)^humedad")
        self.assertValidacionLimpia(r)


class RecuadroDeAviso(Base):
    def test_recuadro_gris_con_aviso_escrito_sale_como_texto_y_aviso(self):
        # recuadro de fondo gris con icono dibujado, titulo de aviso y ~200 letras de texto: con
        # menos de 250 letras salia como figura con el aviso metido en sus etiquetas
        pg = ps.Pagina()
        pg.rect(60, 280, 160, 115, (0.85, 0.85, 0.85))
        pg.poligono([(70, 292), (76, 282), (82, 292)], (0, 0, 0))
        pg.texto(86, 292, "PRECAUCIÓN", size=11, negrita=True)
        columna(pg, 64, 304, [
            (0, "• No guarde pinturas ni barnices"),
            (8, "dentro del armario del taller si"),
            (8, "la puerta no cierra del todo."),
            (0, "• No apoye herramientas pesadas"),
            (8, "sobre la tapa de cristal del cofre"),
            (8, "de las brocas."),
        ])
        r = self.convertir([pg])
        pag = r.pagina(1)
        self.assertNotIn("![", pag)
        self.assertIn("aviso escrito «PRECAUCIÓN»", pag)
        self.assertIn("- No guarde pinturas ni barnices", pag)
        self.assertValidacionLimpia(r)

    def test_recuadro_gris_con_aviso_escrito_corto_sale_como_texto_y_aviso(self):
        # mismo recuadro con solo ~90 letras: con menos de 125 seguia saliendo como figura
        pg = ps.Pagina()
        pg.rect(60, 280, 160, 70, (0.85, 0.85, 0.85))
        pg.poligono([(70, 292), (76, 282), (82, 292)], (0, 0, 0))
        pg.texto(86, 292, "PRECAUCIÓN", size=11, negrita=True)
        columna(pg, 64, 304, [
            (0, "Para no rayar la mesa del taller,"),
            (0, "apoye el cofre de las brocas"),
            (0, "sobre un trapo limpio."),
        ])
        r = self.convertir([pg])
        pag = r.pagina(1)
        self.assertNotIn("![", pag)
        self.assertIn("aviso escrito «PRECAUCIÓN»", pag)
        self.assertIn("apoye el cofre de las brocas", pag)
        self.assertValidacionLimpia(r)


if __name__ == "__main__":
    unittest.main()
