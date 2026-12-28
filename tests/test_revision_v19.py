"""Tests v1.9: casos encontrados al revisar el codigo (textos inventados)."""
from __future__ import annotations

import unittest
from unittest import mock

from test_avisos_por_puntos import GRIS, columnas, marco
from test_avisos_y_orden import Base, conv, ps


class TitulosIguales(Base):
    def test_la_misma_palabra_en_dos_titulos_seguidos_no_rompe_la_conversion(self):
        pg = ps.Pagina()
        columnas(pg, (60, 60, 4))
        pg.texto(60, 150, "PELIGRO", size=14, negrita=True)
        pg.texto(60, 175, "\u00a1PELIGRO DE INCENDIO!", size=14, negrita=True)
        pg.texto(60, 195, "No acerque la jarra al fuego de la cocina.")
        r = self.convertir([pg])
        [a] = r.manifest["callouts"]
        self.assertIn("No acerque la jarra", a["text"])


class RecuadrosUnoAlLadoDelOtro(Base):
    def test_no_se_juntan(self):
        pg = ps.Pagina()
        for y in (60, 74, 88, 300, 314, 328):
            pg.texto(40, y, "La jarra se guarda siempre seca en el armario de la cocina, lejos del fuego y de la ventana grande.")
        for x in (36, 306):
            pg.rect(x, 120, 250, 70, GRIS)
        pg.texto(44, 136, "Aviso", negrita=True)
        pg.texto(40, 154, "\u2022 No meta la jarra caliente en el armario.")
        pg.texto(310, 136, "Datos de la jarra", negrita=True)
        pg.texto(310, 154, "Cabe un litro de agua en la jarra azul.")
        [a] = self.convertir([pg]).manifest["callouts"]
        self.assertNotIn("Cabe un litro", a["text"])


    def test_un_aviso_que_llena_la_columna_sigue_en_la_de_al_lado(self):
        pg = ps.Pagina()
        for x in (36, 306):
            pg.rect(x, 50, 250, 700 if x == 36 else 60, GRIS)
        pg.texto(44, 66, "Aviso", negrita=True)
        for i in range(45):
            pg.texto(40, 84 + 14 * i, "Seque siempre la tapa con un trapo limpio" + ("." if i < 44 else " y"))
        pg.texto(310, 66, "guarde la jarra en el armario de la cocina.")
        [a] = self.convertir([pg]).manifest["callouts"]
        self.assertTrue(a["text"].endswith("limpio y guarde la jarra en el armario de la cocina."), a["text"][-120:])


class BarraConRayaLejos(Base):
    def test_el_aviso_no_se_traga_el_apartado_siguiente(self):
        pg = ps.Pagina()
        columnas(pg, (60, 60, 20))
        pg.rect(60, 420, 470, 22, (0, 0, 0))
        pg.texto(250, 435, "ADVERTENCIA", negrita=True, color=(1, 1, 1))
        pg.texto(60, 465, "La jarra pesa mucho cuando esta llena de agua.")
        pg.texto(60, 510, "3.2 Limpieza", size=14, negrita=True)
        pg.texto(60, 535, "El vaso se lava aparte con agua templada y un trapo.")
        pg.rect(60, 770, 470, 0.8, (0, 0, 0))
        for a in self.convertir([pg]).manifest["callouts"]:
            self.assertNotIn("El vaso", a["text"])


class MarcoConDosColumnas(Base):
    def test_se_lee_columna_a_columna(self):
        pg = ps.Pagina()
        columnas(pg, (40, 60, 4))
        marco(pg, 36, 150, 520, 130)
        pg.texto(250, 170, "ADVERTENCIA", negrita=True)
        izq = ["No meta la jarra caliente en el armario.", "Seque siempre la tapa con un trapo.", "Guarde la tapa al lado de la jarra.", "Lave el vaso con agua muy templada."]
        der = ["No ponga peso encima de la tapa azul.", "Vac\u00ede el agua antes de mover la jarra.", "Lave la tapa solo con agua templada.", "Deje el asa siempre hacia la pared."]
        for i in range(4):
            pg.texto(42, 195 + 20 * i, "\u2022 " + izq[i])
            pg.texto(310, 205 + 20 * i, "\u2022 " + der[i])
        [a] = self.convertir([pg]).manifest["callouts"]
        self.assertEqual([x.lstrip("\u2022 ") for x in a["lines"]], ["ADVERTENCIA", *izq, *der])


class DibujoDeUnSoloTrazo(Base):
    def pagina(self):
        pg = ps.Pagina()
        columnas(pg, (60, 60, 4))
        y = pg.alto - 300                                # un ovalo de cuatro curvas, en un solo trazo
        pg.ops.append(b"0 0 0 RG 1.5 w 150 %g m 150 %g 195 %g 250 %g c 305 %g 350 %g 350 %g c "
                      b"350 %g 305 %g 250 %g c 195 %g 150 %g 150 %g c S"
                      % (y, y + 55, y + 100, y + 100, y + 100, y + 55, y, y - 55, y - 100, y - 100, y - 100, y - 55, y))
        pg.texto(200, 303, "gire la rueda azul")
        return pg

    def test_la_silueta_con_una_frase_dentro_se_guarda(self):
        self.assertTrue(list((self.convertir([self.pagina()]).out / "images").iterdir()))

    def test_si_no_se_puede_mirar_la_pagina_los_dibujos_se_quedan(self):
        with mock.patch.object(conv._Ink, "_image", side_effect=RuntimeError("sin memoria")):
            self.assertTrue(list((self.convertir([self.pagina()]).out / "images").iterdir()))


class ListaDeDatosYTituloSuelto(Base):
    def test_cada_dato_sigue_con_su_nombre(self):
        pg = ps.Pagina()
        pg.texto(40, 34, "La jarra se guarda siempre seca en el armario de la cocina, lejos del fuego y de la ventana grande.")
        datos = [("Peso de la jarra", "Dos kilos con la tapa"), ("Agua que cabe", "Un litro y medio"),
                 ("Color de la tapa", "Azul claro con raya"), ("Largo del asa", "Doce dedos de ancho"),
                 ("Forma del vaso", "Redondo y sin asa")]
        for i, (k, v) in enumerate(datos):
            pg.texto(40, 60 + 30 * i, k)
            pg.texto(310, 60 + 30 * i, v)
        pg.texto(40, 260, "Lavado", size=14, negrita=True)
        pg.texto(310, 260, "Secado", size=14, negrita=True)
        columnas(pg, (40, 282, 3), (310, 282, 3))
        t = self.convertir([pg]).pagina(1)
        for k, v in datos:
            self.assertLess(t.index(v) - t.index(k), len(k) + 8, t)


if __name__ == "__main__":
    unittest.main()
