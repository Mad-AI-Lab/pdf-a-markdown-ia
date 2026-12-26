"""Tests v1.9.0: el texto no acaba dentro de un dibujo por trazos que no se ven, los titulos de
aviso sin mayusculas se marcan, las columnas con titulo se leen columna a columna y el revisor
avisa de las frases que solo estan dentro de un dibujo. Textos inventados.

Ejecutar desde la raiz del repositorio:
    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
sys.path.insert(0, str(RAIZ / "tests"))
os.environ["PDF_MD_MOTOR"] = "libre"

import pdf_sintetico as ps  # noqa: E402
import pdf_to_md as conv  # noqa: E402
from revisor import revisar_pagina  # noqa: E402
from test_avisos_y_orden import ROJO, Base, caja_aviso  # noqa: E402
from test_dibujos_con_texto import dibujo, marco  # noqa: E402

FRASES = ["Llene el bote azul con agua limpia del grifo.",
          "Cierre despacio la tapa verde con las dos manos.",
          "Deje el bote en la mesa hasta el lunes siguiente."]


def recorte(pg, x, y, w, h):
    """Lo que se dibuje despues solo se ve dentro de este rectangulo (hasta `fin_recorte`)."""
    pg.ops.append(b"q %g %g %g %g re W n" % (x, pg.alto - y - h, w, h))


def fin_recorte(pg):
    pg.ops.append(b"Q")


def pieza(pg, x, y, lado=40):
    """Triangulo gris: un trazo de tamano normal, como los de cualquier dibujo."""
    pg.poligono([(x, y + lado), (x + lado / 2, y), (x + lado, y + lado)], (.5, .5, .5))


def pie_de_figura(md):
    return [l for l in md.splitlines() if l.startswith("*p001-f")]


class TrazosQueNoSeVen(Base):
    def test_parrafo_bajo_trazos_escondidos_es_texto(self):
        pg = ps.Pagina()
        recorte(pg, 60, 60, 200, 100)
        dibujo(pg, 70, 70, columnas=40, filas=20)          # se ve
        pieza(pg, 80, 80)
        dibujo(pg, 100, 185, columnas=30, filas=12)        # queda fuera del recorte: no se ve
        pieza(pg, 110, 190)
        fin_recorte(pg)
        for k, f in enumerate(FRASES):
            pg.texto(60, 200 + 14 * k, f)
        r = self.convertir([pg])
        md = r.pagina(1)
        self.assertEqual(len(pie_de_figura(md)), 1, "sobra un dibujo o falta el bueno")
        self.assertNotIn("etiquetas", pie_de_figura(md)[0])
        for f in FRASES:
            self.assertIn(f, md)
        self.assertValidacionLimpia(r)

    def test_dibujo_unido_a_trazos_escondidos_suelta_el_parrafo(self):
        pg = ps.Pagina()
        recorte(pg, 60, 60, 200, 100)
        dibujo(pg, 70, 70, columnas=40, filas=45)          # un solo dibujo; se ve hasta y = 160
        pieza(pg, 80, 80)
        pieza(pg, 110, 190)
        fin_recorte(pg)
        for k, f in enumerate(FRASES):
            pg.texto(60, 190 + 14 * k, f)
        r = self.convertir([pg])
        md = r.pagina(1)
        self.assertEqual(len(pie_de_figura(md)), 1)
        self.assertNotIn("etiquetas", pie_de_figura(md)[0])
        self.assertLess(next(i for i in r.manifest["items"] if i["type"] == "figure")["bbox"][3], 178)
        self.assertValidacionLimpia(r)

    def test_titulo_sobre_un_rectangulo_blanco_es_texto(self):
        pg = ps.Pagina()
        pg.rect(50, 60, 300, 40, (1, 1, 1))
        pg.texto(60, 85, "1", size=14, negrita=True)
        pg.texto(90, 85, "Limpieza de la jarra azul", size=14, negrita=True)
        pg.texto(60, 130, FRASES[0])
        md = self.convertir([pg]).pagina(1)
        self.assertEqual(pie_de_figura(md), [])
        self.assertRegex(md, r"#+ (1 +)?Limpieza de la jarra azul")

    def test_dibujo_visible_con_su_explicacion_dentro_no_cambia(self):
        pg = ps.Pagina()
        dibujo(pg, 70, 70, columnas=60, filas=8)
        dibujo(pg, 70, 100, columnas=2, filas=20)
        dibujo(pg, 300, 100, columnas=2, filas=20)
        dibujo(pg, 70, 180, columnas=60, filas=8)
        pieza(pg, 240, 130)
        pg.texto(90, 140, "gire la rueda azul despacio")
        md = self.convertir([pg]).pagina(1)
        self.assertEqual(len(pie_de_figura(md)), 1)
        self.assertIn("gire la rueda azul despacio", pie_de_figura(md)[0])


class MarcoConTexto(Base):
    def test_marco_con_un_parrafo_corto_es_texto(self):
        pg = ps.Pagina()
        marco(pg, 60, 60, 200, 200)
        for k, f in enumerate(FRASES):
            pg.texto(70, 120 + 14 * k, f, size=8)
        md = self.convertir([pg]).pagina(1)
        self.assertEqual(pie_de_figura(md), [])
        for f in FRASES:
            self.assertIn(f, md)


    def test_marco_con_icono_y_parrafo_junto_a_un_dibujo_es_texto(self):
        pg = ps.Pagina()
        marco(pg, 60, 60, 220, 200)
        pieza(pg, 100, 70, lado=20)                        # icono del aviso
        pg.texto(140, 85, "Tenga cuidado", negrita=True)
        for k, f in enumerate(FRASES):
            pg.texto(70, 120 + 14 * k, f, size=8)
        marco(pg, 290, 60, 220, 200)
        pieza(pg, 330, 100, lado=100)
        recorte(pg, 290, 60, 220, 200)
        pieza(pg, 270, 150, lado=80)                       # se mete por debajo del recuadro de texto
        fin_recorte(pg)
        r = self.convertir([pg])
        md = r.pagina(1)
        self.assertEqual(len(pie_de_figura(md)), 1)
        self.assertNotIn("etiquetas", pie_de_figura(md)[0])
        self.assertGreater(next(i for i in r.manifest["items"] if i["type"] == "figure")["bbox"][0], 285)
        self.assertIn(FRASES[0], r.manifest["callouts"][0]["text"])


    def test_marco_con_columnas_conserva_su_imagen(self):
        pg = ps.Pagina()
        marco(pg, 60, 60, 300, 40)
        pg.texto(65, 74, "Tapa de la jarra", size=8)
        pg.texto(250, 74, "Dos piezas azules", size=8)
        pg.texto(65, 94, "Base de la jarra", size=8)
        pg.texto(250, 94, "Una pieza verde", size=8)
        r = self.convertir([pg])
        self.assertTrue(r.manifest["items"], "la tabla se queda sin imagen y sin tabla")


    def test_tabla_de_filas_con_rayas_conserva_su_imagen(self):
        pg = ps.Pagina()
        for y in (60, 100, 140):
            pg.rect(60, y, 200, .6, (0, 0, 0))
        for x in (60, 259.4):
            pg.rect(x, 60, .6, 80, (0, 0, 0))
        for k, f in enumerate(("Tapa de la jarra azul", "Base de la jarra verde")):
            pg.texto(65, 84 + 40 * k, f + " con su rueda", size=8)
        self.assertTrue(self.convertir([pg]).manifest["items"], "la tabla se queda sin imagen y sin tabla")


def pagina_aviso(titulo):
    pg = ps.Pagina()
    pg.texto(60, 100, "La jarra se guarda siempre vacía y seca.")
    pg.texto(110, 140, titulo, size=10, negrita=True)
    pg.texto(60, 160, "No meta la mano en la jarra encendida.")
    pg.texto(60, 220, "La jarra cabe en un armario normal.")
    return pg


class TitulosDeAviso(Base):
    def test_titulo_de_aviso_sin_mayusculas_se_marca(self):
        for t in ("Atención", "AdvertenciA", "tengA cuidAdo", "¡riesgo de incendio!", "Peligro de quemaduras!"):
            with self.subTest(t):
                cal = self.convertir([pagina_aviso(t)]).manifest["callouts"]
                self.assertEqual(len(cal), 1)
                self.assertIn("No meta la mano", cal[0]["text"])

    def test_tenga_cuidado_y_atencion_acaban_en_su_parrafo(self):
        for t in ("Atención", "Tenga cuidado"):
            with self.subTest(t):
                cal = self.convertir([pagina_aviso(t)]).manifest["callouts"]
                self.assertNotIn("armario", cal[0]["text"])

    def test_titulos_y_frases_normales_no_son_aviso(self):
        for t in ("Advertencias generales", "Riesgo de incendio en la cocina", "Atención al cliente",
                  "Importante", "Tenga cuidado con la jarra azul"):
            with self.subTest(t):
                self.assertEqual(self.convertir([pagina_aviso(t)]).manifest["callouts"], [])
        pg = ps.Pagina()
        pg.texto(60, 100, "Atención")                      # sin negrita: no es un titulo
        pg.texto(60, 160, "La jarra cabe en un armario normal.")
        self.assertEqual(self.convertir([pg]).manifest["callouts"], [])


class AvisoSobreUnFondo(Base):
    def test_la_imagen_de_fondo_no_adelanta_el_aviso(self):
        pg = ps.Pagina()
        marco(pg, 20, 20, 555, 800)
        dibujo(pg, 60, 600, columnas=60, filas=8)
        pieza(pg, 60, 560)
        pg.texto(60, 100, "Llene la jarra azul hasta la raya.")
        caja_aviso(pg, 60, 390, 480, 60, ROJO, ["No toque nunca la base caliente de la jarra.",
                                                "Espere diez minutos antes de guardarla."])
        md = self.convertir([pg]).pagina(1)
        self.assertLess(md.index("Llene la jarra azul"), md.index("*⚠ p001-a1"))


COLUMNAS = [["Lave la jarra azul con agua", "templada y un poco de jabón", "suave antes de usarla."],
            ["Ponga la base sobre una mesa", "firme, lejos del borde y de", "cualquier cortina larga."],
            ["Conecte el cable gris a la", "base y espere a que la luz", "verde deje de parpadear."]]
TITULOS = ["Limpiar la jarra", "Colocar la base", "Conectar el cable"]
AVISOS = ["No use nunca lejía ni estropajo.", "No la ponga encima de un mantel.", "No tire del cable para apagarla."]


def pagina_columnas():
    """Tres columnas con titulo, texto y aviso, cada fila a la misma altura, bajo un dibujo que
    ocupa dos columnas (no deja cortar la pagina entera en columnas)."""
    pg = ps.Pagina()
    dibujo(pg, 50, 70, columnas=80, filas=20)
    for c in range(3):
        x = 50 + 180 * c
        pg.texto(x, 200, TITULOS[c], negrita=True)
        for k, l in enumerate(COLUMNAS[c]):
            pg.texto(x, 230 + 12 * k, l)
        pg.texto(x + 30, 300, "Atención", negrita=True)
        pg.texto(x, 320, AVISOS[c])
    return pg


class ColumnasConTitulo(Base):
    def test_cada_columna_se_lee_entera(self):
        r = self.convertir([pagina_columnas()])
        md = r.pagina(1)
        orden = [md.index(t) for c in range(3) for t in (TITULOS[c], COLUMNAS[c][0], AVISOS[c])]
        self.assertEqual(orden, sorted(orden))
        cal = r.manifest["callouts"]
        self.assertEqual(len(cal), 3)
        for c, a in zip(cal, AVISOS):
            self.assertIn(a, c["text"])
        self.assertValidacionLimpia(r)

    def test_titulo_de_arriba_a_la_derecha_va_antes_que_las_columnas(self):
        pg = ps.Pagina()
        pg.texto(50, 80, "1 Uso de la jarra", size=12, negrita=True)
        pg.texto(430, 80, "Primeros pasos", size=12, negrita=True)
        for c in range(3):
            for k, l in enumerate(COLUMNAS[c] * 3):
                pg.texto(50 + 180 * c, 130 + 12 * k, l)
        md = self.convertir([pg]).pagina(1)
        orden = [md.index(t) for t in ("1 Uso de la jarra", "Primeros pasos",
                                       COLUMNAS[0][0], COLUMNAS[1][0], COLUMNAS[2][0])]
        self.assertEqual(orden, sorted(orden))


class RevisorFrases(unittest.TestCase):
    def tipos(self, etiquetas):
        md = f"![p001-f1](../images/p001-f1.webp)\n*p001-f1 · centro · etiquetas: {etiquetas}*\n"
        return [t for t, _ in revisar_pagina(md, conv.notice_word)[2]]

    def test_frase_dentro_de_un_dibujo_se_marca(self):
        self.assertIn("frase_en_dibujo", self.tipos("A | llene el bote azul con agua limpia del"))

    def test_titulo_de_aviso_en_minuscula_no_es_un_titulo_raro(self):
        for t, raro in (("tengA cuidAdo", False), ("la jarra azul", True)):
            dudas = [x for x, _ in revisar_pagina(f"#### {t}\n", lambda s: conv.notice_start(s, True))[2]]
            self.assertEqual("titulo_raro" in dudas, raro, t)

    def test_rotulos_normales_no_se_marcan(self):
        self.assertNotIn("frase_en_dibujo", self.tipos("Tapa verde | Rueda de la base | 12 mm | COOLANT"))


if __name__ == "__main__":
    unittest.main()
