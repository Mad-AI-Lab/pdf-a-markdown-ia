"""v1.8.0: reglas de maquetacion.

1. Guionado: "repara-" al final de una linea + "ciones" en minuscula en la siguiente = "reparaciones".
2. Despues de un punto de frase va espacio aunque el PDF no lo escriba ("seco.Guarde"); las
   abreviaturas y las webs en minuscula no se tocan.
3. La validacion dice si los parrafos se han reconstruido con OpenDataLoader o con las reglas
   propias del motor (y por que).
Textos inventados.
"""
from __future__ import annotations

import os
import shutil
import sys
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pdf_sintetico as ps  # noqa: E402
from test_avisos_y_orden import Base  # noqa: E402


def hay_odl():
    try:
        import opendataloader_pdf  # noqa: F401
    except ImportError:
        return False
    home = os.environ.get("JAVA_HOME", "")
    return bool(shutil.which("java") or (home and Path(home, "bin").is_dir()))


class Maquetacion(Base):
    def test_palabra_cortada_con_guion_se_une(self):
        pg = ps.Pagina()
        pg.texto(72, 200, "Solo una persona formada puede hacer repara-")
        pg.texto(72, 214, "ciones en el cobertizo y cambiar sus bisagras.")
        r = self.convertir([pg])
        pag = r.pagina(1)
        self.assertIn("hacer reparaciones", pag)
        self.assertNotIn("repara-", pag)
        self.assertValidacionLimpia(r)
        self.assertIn("Texto desordenado: **0**", r.validacion)   # la palabra unida no es desorden

    def test_guion_seguido_de_mayuscula_no_se_toca(self):
        """"Wi-" + "Fi" o "ver-" + "Anexo": la siguiente empieza en mayuscula, no es guionado."""
        pg = ps.Pagina()
        pg.texto(72, 200, "Conecte la lampara a la red Wi-")
        pg.texto(72, 214, "Fi del taller antes de encenderla.")
        r = self.convertir([pg])
        self.assertIn("Wi-", r.pagina(1))
        self.assertValidacionLimpia(r)

    def test_prefijo_suelto_con_conjuncion_no_se_une(self):
        """"pre-" al final de linea + "y postventa": prefijo suelto, no corte de palabra."""
        pg = ps.Pagina()
        pg.texto(72, 200, "El taller ofrece servicio de pre-")
        pg.texto(72, 214, "y postventa para todas las herramientas.")
        r = self.convertir([pg])
        self.assertNotIn("prey", r.pagina(1))
        self.assertValidacionLimpia(r)

    def test_prefijo_suelto_en_ingles_no_se_une(self):
        pg = ps.Pagina()
        pg.texto(72, 200, "The workshop offers pre-")
        pg.texto(72, 214, "and post-sale service for every tool.")
        r = self.convertir([pg])
        self.assertNotIn("preand", r.pagina(1))
        self.assertValidacionLimpia(r)

    def test_guion_dentro_de_una_celda(self):
        import pdf_to_md as conv
        unidas = []
        self.assertEqual(conv.unir_guiones_celda('Pulse "inte-\nligente", y la pieza de pre- y post', unidas),
                         'Pulse "inteligente", y la pieza de pre- y post')
        self.assertEqual(unidas, [('"inte-', 'ligente",', '"inteligente",')])

    def test_espacio_tras_punto_de_frase(self):
        pg = ps.Pagina()
        pg.texto(72, 200, "Deje la escalera en un sitio seco.Guarde las llaves en la caja.")
        r = self.convertir([pg])
        self.assertIn("seco. Guarde", r.pagina(1))
        self.assertValidacionLimpia(r)

    def test_abreviaturas_y_webs_no_se_separan(self):
        pg = ps.Pagina()
        pg.texto(72, 200, "Use herramientas sencillas, p.ej. un martillo, y mire www.ejemplo.org cada mes.")
        r = self.convertir([pg])
        pag = r.pagina(1)
        self.assertIn("p.ej.", pag)
        self.assertIn("www.ejemplo.org", pag)

    def test_codigos_y_rutas_de_menu_no_se_separan(self):
        pg = ps.Pagina()
        pg.texto(72, 200, "Abra Ajustes:Pantalla y anote la pieza Ref.ABC12 en la hoja.")
        r = self.convertir([pg])
        pag = r.pagina(1)
        self.assertIn("Ajustes:Pantalla", pag)
        self.assertIn("Ref.ABC12", pag)

    def test_titulo_de_una_palabra_con_mayuscula_acentuada(self):
        pg = ps.Pagina()
        pg.texto(72, 200, "Àrea", size=14, negrita=True)
        pg.texto(72, 230, "El banco de trabajo se limpia cada semana con un trapo seco.")
        r = self.convertir([pg])
        self.assertRegex(r.pagina(1), r"(?m)^#+ Àrea$")

    def test_validacion_sin_opendataloader_dice_por_que(self):
        pg = ps.Pagina()
        pg.texto(72, 200, "Texto corto de prueba para la validacion.")
        with mock.patch.dict(os.environ, {"PDF_MD_ODL": "0"}):
            r = self.convertir([pg])
        self.assertIn("reglas propias del motor (OpenDataLoader: desactivado", r.validacion)

    @unittest.skipUnless(hay_odl(), "sin OpenDataLoader o sin Java")
    def test_hueco_de_parrafo_separa_titulo_y_aviso(self):
        """v1.8.1: OpenDataLoader junta en un titulo "TALLER DE PINTURA" y, un parrafo mas abajo,
        "PRECAUCIÓN": el hueco vertical los separa y el aviso no se pierde."""
        pg = ps.Pagina()
        pg.texto(55, 57, "TALLER DE PINTURA", size=11, negrita=True)
        pg.texto(76, 82, "PRECAUCIÓN", size=11, negrita=True)
        for i, t in enumerate(["Para no rayar la mesa de trabajo,", "no use nunca cepillos de metal", "ni productos con arena."]):
            pg.texto(76, 100 + 12 * i, t, size=9, negrita=True)
        r = self.convertir([pg])
        pag = r.pagina(1)
        self.assertNotIn("PINTURA PRECAUCIÓN", pag)
        self.assertIn("aviso escrito «PRECAUCIÓN»", pag)
        self.assertValidacionLimpia(r)

    @unittest.skipUnless(hay_odl(), "sin OpenDataLoader o sin Java")
    def test_java_que_tarda_demasiado_se_para(self):
        """v1.8.2: si OpenDataLoader pasa del tiempo maximo, se para y siguen las reglas propias."""
        if os.environ.get("PDF_MD_ODL") == "0":
            self.skipTest("OpenDataLoader desactivado")
        pg = ps.Pagina()
        pg.texto(72, 200, "Texto corto de prueba para la validacion.")
        with mock.patch.dict(os.environ, {"PDF_MD_ODL_TIMEOUT": "0.01"}):
            r = self.convertir([pg])
        self.assertIn("reglas propias del motor (OpenDataLoader: tardaba mas de 0.01 s", r.validacion)
        self.assertValidacionLimpia(r)

    def test_tiempo_maximo_de_java(self):
        import motor_libre as ml
        for valor, esperado in (("30", 30.0), ("0", ml.ODL_TIEMPO), ("-5", ml.ODL_TIEMPO), ("mucho", ml.ODL_TIEMPO)):
            with mock.patch.dict(os.environ, {"PDF_MD_ODL_TIMEOUT": valor}):
                self.assertEqual(ml._odl_tiempo(), esperado)

    @unittest.skipUnless(hay_odl(), "sin OpenDataLoader o sin Java")
    def test_validacion_con_opendataloader(self):
        if os.environ.get("PDF_MD_ODL") == "0":
            self.skipTest("OpenDataLoader desactivado")
        pg = ps.Pagina()
        pg.texto(72, 200, "Texto corto de prueba para la validacion.")
        r = self.convertir([pg])
        self.assertIn("reconstruidos con OpenDataLoader", r.validacion)


if __name__ == "__main__":
    unittest.main()
