"""Tests v1.9: aviso en un recuadro sin color de peligro (gris) y puntos del aviso por separado.
Los PDF se generan aqui mismo (pdf_sintetico.py) con textos inventados."""
from __future__ import annotations

import unittest

from test_avisos_y_orden import Base, ps

GRIS = (0.9, 0.9, 0.9)


def pagina_gris(titulo="Aviso", fondo=GRIS):
    pg = ps.Pagina()
    pg.texto(60, 60, "La jarra se guarda siempre seca en el armario de la cocina.")
    if fondo:
        pg.rect(60, 100, 260, 130, fondo)
    pg.texto(70, 116, titulo, negrita=True)
    pg.texto(66, 136, "\u2022 La jarra puede quedar templada durante unos")
    pg.texto(66, 148, "minutos. Espere antes de guardarla.")
    pg.texto(66, 172, "\u2022 Lavar la jarra a diario gasta la pintura de la")
    pg.texto(66, 184, "tapa y del asa.")
    pg.texto(60, 270, "El vaso se lava aparte con agua templada y un trapo.")
    return pg


class AvisoEnRecuadroGris(Base):
    def test_todos_los_puntos_del_recuadro_son_del_aviso(self):
        r = self.convertir([pagina_gris()])
        self.assertValidacionLimpia(r)
        [a] = r.manifest["callouts"]
        self.assertIn("Espere antes de guardarla.", a["text"])
        self.assertIn("gasta la pintura de la tapa y del asa.", a["text"])
        self.assertNotIn("El vaso se lava", a["text"])
        self.assertNotIn("se guarda siempre seca", a["text"])

    def test_sin_recuadro_no_se_alarga(self):
        [a] = self.convertir([pagina_gris(fondo=None)]).manifest["callouts"]
        self.assertNotIn("gasta la pintura", a["text"])

    def test_el_recuadro_que_salta_de_columna_a_media_palabra_no_se_corta(self):
        pg = ps.Pagina()
        for x in (40, 310):
            for i in range(20):
                pg.texto(x, 60 + 14 * i + (60 if x == 310 else 0), "La jarra se guarda siempre seca en el armario.")
        pg.rect(36, 360, 250, 60, GRIS)
        pg.texto(44, 376, "Aviso", negrita=True)
        pg.texto(40, 392, "\u2022 No meta la jarra caliente en el armario.")
        pg.texto(40, 408, "\u2022 Seque siempre la tapa y despu\u00e9s la empu-")
        pg.rect(306, 44, 250, 34, GRIS)
        pg.texto(310, 60, "\u00f1adura con un trapo limpio y seco.")
        [a] = self.convertir([pg]).manifest["callouts"]
        self.assertTrue(a["text"].endswith("\u00f1adura con un trapo limpio y seco."), a["text"])

    def test_un_recuadro_gris_que_no_empieza_por_aviso_no_es_un_aviso(self):
        self.assertEqual(self.convertir([pagina_gris("Limpieza")]).manifest["callouts"], [])


def columnas(pg, *cols):
    """Dos columnas de texto normal: (x, y de la primera linea, numero de lineas)."""
    for x, y, n in cols:
        for i in range(n):
            pg.texto(x, y + 14 * i, "La jarra se guarda siempre seca en el armario.")


def marco(pg, x, y, w, h):
    for r in ((x, y, w, 0.8), (x, y + h, w, 0.8)):
        pg.rect(*r, (0, 0, 0))
    pg.ops.append(b"0 0 0 RG 0.8 w %g %g %g %g re S" % (x, pg.alto - y - h, w, h))


class AvisoQueSigueEnOtraColumna(Base):
    def pagina(self, titulo_segundo=None, fondo_segundo=GRIS, texto_debajo=False):
        pg = ps.Pagina()
        columnas(pg, (40, 60, 40), (310, 150, 40))
        pg.rect(36, 640, 250, 70, GRIS)
        pg.texto(44, 656, "Aviso", negrita=True)
        pg.texto(40, 674, "\u2022 No meta la jarra caliente en el armario.")
        pg.texto(40, 692, "\u2022 Seque siempre la tapa con un trapo limpio.")
        if texto_debajo:
            columnas(pg, (40, 740, 2))
        pg.rect(306, 44, 250, 60, fondo_segundo)
        if titulo_segundo:
            pg.texto(314, 60, titulo_segundo, negrita=True)
        pg.texto(310, 78, "\u2022 Guarde la tapa al lado de la jarra.")
        pg.texto(310, 94, "\u2022 No ponga peso encima de la tapa.")
        return pg

    def test_el_recuadro_sin_titulo_de_la_columna_siguiente_es_del_aviso(self):
        r = self.convertir([self.pagina()])
        self.assertValidacionLimpia(r)
        [a] = r.manifest["callouts"]
        self.assertEqual([x.lstrip("\u2022 ") for x in a["lines"]], [
            "Aviso", "No meta la jarra caliente en el armario.", "Seque siempre la tapa con un trapo limpio.",
            "Guarde la tapa al lado de la jarra.", "No ponga peso encima de la tapa."])

    def test_un_recuadro_con_su_titulo_es_otro_aviso(self):
        a, b = self.convertir([self.pagina("CUIDADO")]).manifest["callouts"]
        self.assertNotIn("Guarde la tapa", a["text"])
        self.assertIn("No ponga peso", b["text"])

    def test_no_se_juntan_si_el_primero_no_acaba_su_columna_o_es_de_otro_color(self):
        for pg in (self.pagina(texto_debajo=True), self.pagina(fondo_segundo=(0.8, 0.9, 0.8))):
            [a] = self.convertir([pg]).manifest["callouts"]
            self.assertNotIn("Guarde la tapa", a["text"])


class AvisoEnUnMarco(Base):
    def test_todo_lo_de_dentro_del_marco_es_del_aviso_y_en_orden(self):
        pg = ps.Pagina()
        columnas(pg, (40, 60, 5))
        marco(pg, 36, 150, 260, 130)
        pg.texto(120, 170, "ADVERTENCIA", negrita=True)
        pg.texto(42, 195, "\u2022 Lave")
        pg.texto(150, 195, "siempre")
        pg.texto(250, 195, "la tapa")
        pg.texto(51, 207, "con agua templada antes de guardarla.")
        pg.texto(42, 235, "\u2022 No meta la jarra caliente en el armario.")
        columnas(pg, (40, 310, 5))
        r = self.convertir([pg])
        self.assertValidacionLimpia(r)
        [a] = r.manifest["callouts"]
        self.assertEqual([x.lstrip("\u2022 ") for x in a["lines"]], [
            "ADVERTENCIA", "Lave siempre la tapa con agua templada antes de guardarla.",
            "No meta la jarra caliente en el armario."])

    def test_un_marco_sin_titulo_de_aviso_no_es_un_aviso(self):
        pg = ps.Pagina()
        marco(pg, 36, 150, 260, 90)
        pg.texto(120, 170, "LIMPIEZA", negrita=True)
        pg.texto(42, 195, "Lave la tapa con agua templada.")
        self.assertEqual(self.convertir([pg]).manifest["callouts"], [])


class AvisoConBarraYRaya(Base):
    def pagina(self, raya=True):
        pg = ps.Pagina()
        columnas(pg, (60, 60, 3))
        pg.rect(60, 120, 470, 22, (0, 0, 0))
        pg.texto(250, 135, "ADVERTENCIA", negrita=True, color=(1, 1, 1))
        pg.texto(60, 165, "La jarra pesa mucho cuando esta llena de agua.")
        pg.texto(62, 190, "\u2022 No la levante por la tapa.")
        pg.texto(62, 210, "\u2022 Vac\u00ede el agua antes de moverla.")
        if raya:
            pg.rect(60, 230, 470, 0.8, (0.6, 0.6, 0.6))
        pg.texto(60, 260, "El vaso se lava aparte con agua templada y un trapo.")
        return pg

    def test_el_aviso_llega_hasta_la_raya(self):
        r = self.convertir([self.pagina()])
        self.assertValidacionLimpia(r)
        [a] = r.manifest["callouts"]
        self.assertIn("antes de moverla.", a["text"])
        self.assertNotIn("El vaso", a["text"])

    def test_sin_raya_no_se_traga_el_resto_de_la_pagina(self):
        for a in self.convertir([self.pagina(raya=False)]).manifest["callouts"]:
            self.assertNotIn("El vaso", a["text"])


class PuntosDelAviso(Base):
    def test_cada_punto_en_su_linea_y_las_frases_partidas_juntas(self):
        [a] = self.convertir([pagina_gris()]).manifest["callouts"]
        self.assertEqual([x.lstrip("\u2022 ") for x in a["lines"]], [
            "Aviso",
            "La jarra puede quedar templada durante unos minutos. Espere antes de guardarla.",
            "Lavar la jarra a diario gasta la pintura de la tapa y del asa."])
        self.assertEqual(" ".join(a["lines"]), a["text"])


if __name__ == "__main__":
    unittest.main()
