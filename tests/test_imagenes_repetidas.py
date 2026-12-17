"""Tests: imagenes repetidas. Solo es decorativa (logo, banda) la imagen que sale en al menos
la mitad de las paginas y siempre en el mismo sitio. Un manual en varios idiomas repite el
mismo dibujo de cada paso en cada idioma: esos dibujos no se pueden quitar de sus paginas.
Textos e imagenes inventados.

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


def dibujo(semilla):
    """Imagen RGB de 100x60 con franjas, distinta segun la semilla."""
    colores = [(30, 30, 30), (200, 200, 200), (90, 140, 200), (220, 120, 40)]
    return b"".join(bytes(colores[(i // (5 + semilla) + j // 7) % 4]) for j in range(60) for i in range(100))


def pagina_de_texto(n, extra=None):
    pg = ps.Pagina()
    pg.texto(60, 100, f"Page {n}: read this part before you start the assembly.")
    if extra:
        extra(pg)
    return pg


class ImagenesRepetidas(Base):
    def visibles(self, r):
        return [i for i in r.manifest["items"] if i["type"] == "figure" and not i.get("repeated")]

    def test_dibujo_de_paso_repetido_en_cada_idioma_se_queda_en_su_pagina(self):
        paso = dibujo(1)
        pags = [pagina_de_texto(n, (lambda pg: pg.imagen(300, 300, 200, 120, 100, 60, paso))
                                if n in (2, 5, 8, 11) else None) for n in range(1, 13)]
        r = self.convertir(pags)
        self.assertEqual(sorted(i["page"] for i in self.visibles(r)), [2, 5, 8, 11])
        self.assertIn("![p002-f1]", r.pagina(2))
        self.assertIn("![p011-f1]", r.pagina(11))

    def test_logo_en_el_mismo_sitio_en_todas_las_paginas_se_quita(self):
        logo = dibujo(2)
        pags = [pagina_de_texto(n, lambda pg: pg.imagen(450, 30, 100, 60, 100, 60, logo)) for n in range(1, 13)]
        r = self.convertir(pags)
        self.assertEqual(self.visibles(r), [])
        self.assertNotIn("![p003-f1]", r.pagina(3))

    def test_banda_de_pie_de_pagina_en_algunas_paginas_se_quita(self):
        """Banda de color de un capitulo: en el margen de abajo, siempre en el mismo sitio."""
        banda = dibujo(4)
        pags = [pagina_de_texto(n, (lambda pg: pg.imagen(0, 790, 595, 40, 100, 60, banda))
                                if n in (3, 5, 7, 9) else None) for n in range(1, 13)]
        r = self.convertir(pags)
        self.assertEqual(self.visibles(r), [])

    def test_logo_de_cabecera_que_alterna_izquierda_y_derecha_se_quita(self):
        logo = dibujo(5)
        pags = [pagina_de_texto(n, lambda pg, n=n: pg.imagen(40 if n % 2 else 450, 20, 100, 60, 100, 60, logo))
                for n in range(1, 13)]
        r = self.convertir(pags)
        self.assertEqual(self.visibles(r), [])

    def test_imagen_en_muchas_paginas_pero_en_sitios_distintos_se_queda(self):
        icono = dibujo(3)
        pags = [pagina_de_texto(n, lambda pg, n=n: pg.imagen(60 + 30 * n, 200 + 40 * n, 100, 60, 100, 60, icono))
                for n in range(1, 13)]
        r = self.convertir(pags)
        self.assertEqual(len(self.visibles(r)), 12)


if __name__ == "__main__":
    unittest.main()
