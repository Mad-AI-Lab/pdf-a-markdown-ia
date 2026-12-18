"""Tests v1.6.1: el recorte de un dibujo no se come el texto de alrededor.

Tres fallos vistos en un manual real:
- la vineta de una lista (un triangulo pequeno dibujado) se pegaba al dibujo de encima como si
  fuera una marca del dibujo, y el recorte crecia hasta la linea de texto;
- la ultima linea corta de un parrafo ("de transporte.") se tomaba por una llamada del dibujo;
- dos dibujos separados, unidos por una raya fina que los toca, salian como un solo recorte con
  un parrafo dentro.
Textos inventados.

Ejecutar desde la raiz del repositorio:
    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import unittest

import pdf_sintetico as ps
from test_dibujos_con_texto import Base, dibujo, marco

GRIS = bytes([120, 160, 200]) * (60 * 50)


def pagina_vineta_bajo_foto():
    pg = ps.Pagina()
    pg.imagen(300, 100, 200, 150, 60, 50, GRIS)                       # foto: y 100-250
    pg.poligono([(300, 258), (305, 261), (300, 264)], (0, 0, 0))     # vineta a 8 pt de la foto
    pg.texto(312, 264, "Put the blue caps in the four round holes now.", size=10)
    pg.texto(312, 276, "Keep the old caps for a later move of the machine.", size=10)
    return pg


def pagina_final_de_parrafo_sobre_foto():
    pg = ps.Pagina()
    pg.texto(300, 80, "Fit the small plastic cover over the lower left", size=10)
    pg.texto(300, 92, "safety bolt.", size=10)                         # linea corta del parrafo
    pg.imagen(300, 100, 200, 150, 60, 50, GRIS)
    return pg


def pagina_dos_dibujos_unidos_por_raya():
    pg = ps.Pagina()
    for k, linea in enumerate(["Tighten the hose by hand on the water tap now.",
                               "Do not use pliers on the plastic nut please.",
                               "Open the tap slowly and look for small leaks."]):
        pg.texto(40, 130 + 14 * k, linea, size=10)
    marco(pg, 40, 300, 160, 120)
    dibujo(pg, 60, 320, columnas=30, filas=20)
    dibujo(pg, 330, 120, columnas=40, filas=60)                       # x 330-490, y 120-360
    pg.ops.append(b"0 0 0 RG 0.5 w %g %g m %g %g l S" % (199, pg.alto - 380, 340, pg.alto - 340))
    return pg


def pagina_dibujo_con_trozo_fuera_del_marco():
    """Dibujo en su marco; parte del trazo sale por arriba (el PDF real lo esconde con un recorte)
    y llega hasta un parrafo y hasta un segundo dibujo."""
    pg = ps.Pagina()
    for k, linea in enumerate(["Check the drain hose before the first wash cycle.",
                               "The hose must not be bent or squeezed anywhere."]):
        pg.texto(40, 80 + 14 * k, linea, size=10)
    pg.rect(40, 120, 160, 120, (1, 1, 1))      # marco relleno, como en los manuales
    dibujo(pg, 60, 140, columnas=30, filas=20)
    pg.poligono([(80, 70), (180, 70), (180, 130), (130, 140), (80, 130)], (0.4, 0.6, 0.8))   # sale del marco
    pg.rect(300, 60, 160, 120, (1, 1, 1))
    dibujo(pg, 320, 80, columnas=30, filas=20)
    pg.ops.append(b"0 0 0 RG 0.5 w %g %g m %g %g l S" % (180, pg.alto - 72, 302, pg.alto - 72))
    return pg


def pagina_numero_de_paso_bajo_dibujo():
    """Dibujo y, justo debajo, el numero del paso siguiente ("7.") en su propio bloque."""
    pg = ps.Pagina()
    pg.rect(40, 100, 160, 120, (1, 1, 1))
    dibujo(pg, 60, 120, columnas=30, filas=20)
    pg.texto(40, 236, "7.", size=10)
    pg.texto(300, 236, "Pull the small blue lever towards you.", size=10)
    return pg


def pagina_cruz_de_imprenta():
    """Cruz de registro de imprenta (dos rayas y un circulo) impresa encima del texto."""
    pg = ps.Pagina()
    for k, linea in enumerate(["Use only water and a soft cloth for", "the outside of the machine and the door."]):
        pg.texto(240, 90 + 12 * k, linea, size=10)
    pg.ops.append(b"0 0 0 RG 0.25 w 237 %g m 285 %g l S 261 %g m 261 %g l S"
                  % (pg.alto - 95, pg.alto - 95, pg.alto - 83, pg.alto - 107))
    pg.poligono([(255, 89), (267, 89), (267, 101), (261, 103), (255, 101)], (1, 1, 1))
    return pg


class TestRecortesSinTexto(Base):
    def test_la_vineta_de_la_lista_no_estira_la_foto(self):
        r = self.convertir([pagina_vineta_bajo_foto()])
        figs = r.figuras()
        self.assertEqual(len(figs), 1)
        self.assertLessEqual(figs[0]["bbox"][3], 252, "el recorte ha crecido hasta la vineta")
        self.assertEqual(figs[0]["labels"], [])
        self.assertIn("Put the blue caps", r.pagina(1))
        self.assertValidacionLimpia(r)

    def test_el_final_de_un_parrafo_no_es_una_llamada(self):
        r = self.convertir([pagina_final_de_parrafo_sobre_foto()])
        figs = r.figuras()
        self.assertEqual(figs[0]["labels"], [])
        self.assertIn("safety bolt.", r.pagina(1))
        self.assertValidacionLimpia(r)

    def test_dos_dibujos_unidos_por_una_raya_salen_separados(self):
        r = self.convertir([pagina_dos_dibujos_unidos_por_raya()])
        figs = r.figuras()
        self.assertEqual(len(figs), 2, [f["bbox"] for f in figs])
        for f in figs:
            self.assertEqual(f["labels"], [])
        self.assertIn("Tighten the hose", r.pagina(1))
        self.assertValidacionLimpia(r)

    def test_el_trozo_fuera_del_marco_no_estira_el_recorte(self):
        r = self.convertir([pagina_dibujo_con_trozo_fuera_del_marco()])
        cajas = sorted(f["bbox"] for f in r.figuras())
        self.assertEqual(len(cajas), 2, cajas)
        self.assertGreaterEqual(cajas[0][1], 119, "el recorte ha subido hasta el parrafo")
        self.assertIn("Check the drain hose", r.pagina(1))
        self.assertValidacionLimpia(r)

    def test_el_numero_de_paso_no_es_una_llamada(self):
        r = self.convertir([pagina_numero_de_paso_bajo_dibujo()])
        f = r.figuras()[0]
        self.assertLessEqual(f["bbox"][3], 222, f["bbox"])
        self.assertEqual(f["labels"], [])
        self.assertValidacionLimpia(r)

    def test_la_cruz_de_imprenta_no_es_un_dibujo(self):
        r = self.convertir([pagina_cruz_de_imprenta()])
        self.assertEqual(r.figuras(), [])
        self.assertIn("soft cloth", r.pagina(1))
        self.assertValidacionLimpia(r)


if __name__ == "__main__":
    unittest.main()
