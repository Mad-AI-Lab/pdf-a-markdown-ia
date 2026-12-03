"""Tests v1.3.0: avisos de seguridad escritos con su palabra ("WARNING:", "PELIGRO", "CAUTION").

Antes solo se detectaban los recuadros con icono de color. Muchos manuales (muebles,
electrodomesticos) escriben el aviso en un parrafo normal que empieza por la palabra de aviso.
Ahora salen tambien en avisos.md, en el manifest y marcados en la pagina, con la palabra tal
como la escribe el PDF. El texto de la pagina no cambia. Textos inventados.

Ejecutar desde la raiz del repositorio:
    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pdf_sintetico as ps  # noqa: E402
from test_avisos_y_orden import ROJO, Base, caja_aviso  # noqa: E402


def pagina(*lineas, paso=40):
    """Una linea por bloque, separadas para que cada una sea un parrafo aparte."""
    pg = ps.Pagina()
    for k, t in enumerate(lineas):
        pg.texto(60, 100 + paso * k, t, size=10)
    return pg


class AvisosEscritos(Base):
    def test_parrafo_que_empieza_por_warning_se_marca_como_aviso(self):
        r = self.convertir([pagina("Read all the steps before you start.",
                                   "WARNING: Never use the heater near water.",
                                   "Store the heater in a dry place.")])
        self.assertRegex(r.pagina(1), r"Read all the steps before you start\.\n+"
                                      r"\*⚠ p001-a1 · aviso escrito «WARNING»\*\n+"
                                      r"WARNING: Never use the heater near water\.\n+"
                                      r"\*⚠ fin p001-a1\*\n+"
                                      r"Store the heater in a dry place\.")
        self.assertValidacionLimpia(r)

    def test_avisos_md_indice_y_manifest_listan_los_avisos_escritos(self):
        r = self.convertir([pagina("CAUTION: Let the motor cool down before cleaning.",
                                   "Peligro: no abras la tapa con el cable puesto.")])
        lista = (r.out / "avisos.md").read_text(encoding="utf-8")
        self.assertIn("p001-a1", lista)
        self.assertIn("«CAUTION»", lista)
        self.assertIn("Let the motor cool down before cleaning.", lista)
        self.assertIn("«Peligro»", lista)
        self.assertIn("## Avisos de seguridad", r.indice)
        self.assertIn("[avisos.md](avisos.md)", r.indice)
        cal = r.manifest["callouts"]
        self.assertEqual([c["kind"] for c in cal], ["texto", "texto"])
        self.assertEqual([c["word"] for c in cal], ["CAUTION", "Peligro"])
        self.assertIsNone(cal[0]["color"])
        self.assertIn("no abras la tapa", cal[1]["text"])
        self.assertIn("avisos escritos", r.validacion)
        self.assertValidacionLimpia(r)

    def test_palabra_sola_encima_del_parrafo_incluye_el_parrafo(self):
        pg = ps.Pagina()
        pg.texto(60, 100, "ATTENTION", size=12, negrita=True)
        pg.texto(60, 140, "Unplug the lamp before you change the bulb.")
        pg.texto(60, 200, "The lamp works with any standard bulb.")
        r = self.convertir([pg])
        cal = r.manifest["callouts"]
        self.assertEqual(len(cal), 1)
        self.assertIn("ATTENTION", cal[0]["text"])
        self.assertIn("Unplug the lamp before you change the bulb.", cal[0]["text"])
        self.assertNotIn("standard bulb", cal[0]["text"])
        self.assertValidacionLimpia(r)

    def test_aviso_en_medio_de_una_lista_de_frases_solo_toma_su_linea(self):
        """Lista de normas en un solo bloque (lineas juntas): el aviso es solo su linea."""
        r = self.convertir([pagina("Do not stand on the shelves or let children climb on them at any time.",
                                   "Keep the box away from the rain.",
                                   "IMPORTANT: Fix the shelf to the wall so it cannot fall.",
                                   "Open the doors slowly.",
                                   "Clean the boards with a dry cloth.", paso=14)])
        cal = r.manifest["callouts"]
        self.assertEqual([c["text"] for c in cal], ["IMPORTANT: Fix the shelf to the wall so it cannot fall."])
        self.assertRegex(r.pagina(1), r"Keep the box away from the rain\.\n+"
                                      r"\*⚠ p001-a1 · aviso escrito «IMPORTANT»\*\n+"
                                      r"IMPORTANT: Fix the shelf to the wall so it cannot fall\.\n+"
                                      r"\*⚠ fin p001-a1\*\n+"
                                      r"Open the doors slowly\.")
        self.assertValidacionLimpia(r)
        self.assertRegex(r.validacion, r"Texto desordenado: \*\*0\*\*")

    def test_aviso_de_varias_lineas_acaba_al_final_de_su_parrafo(self):
        r = self.convertir([pagina("WARNING: Unplug the fan before you clean the blades or take off",
                                   "the front grille.",
                                   "Wipe the base with a dry cloth.", paso=14)])
        cal = r.manifest["callouts"]
        self.assertEqual(len(cal), 1)
        self.assertEqual(cal[0]["text"], "WARNING: Unplug the fan before you clean the blades or take off "
                                         "the front grille.")
        self.assertValidacionLimpia(r)

    def test_titulo_con_la_palabra_y_dos_puntos_es_aviso_pero_un_titulo_de_seccion_no(self):
        pg = ps.Pagina()
        pg.texto(60, 100, "WARNINGS AND CAUTIONS", size=13, negrita=True)
        pg.texto(60, 140, "Read this part before you switch on the fan.")
        pg.texto(60, 180, "DANGER: Never put your fingers inside the grille.", size=13, negrita=True)
        pg.texto(60, 220, "The fan has three speeds and a timer.")
        r = self.convertir([pg])
        cal = r.manifest["callouts"]
        self.assertEqual([c["word"] for c in cal], ["DANGER"])
        self.assertEqual(cal[0]["text"], "DANGER: Never put your fingers inside the grille.")
        self.assertValidacionLimpia(r)

    def test_frases_normales_no_son_avisos(self):
        r = self.convertir([pagina("Important to know: the lamp gets hot after ten minutes.",
                                   "Warning lights blink twice when the battery is low.",
                                   "The WARNING label is on the back of the base.")])
        self.assertEqual(r.manifest["callouts"], [])
        self.assertFalse((r.out / "avisos.md").exists())
        self.assertNotIn("⚠", r.pagina(1))

    def test_aviso_escrito_dentro_de_un_recuadro_de_color_no_se_repite(self):
        pg = ps.Pagina()
        caja_aviso(pg, 71, 120, 453, 60, ROJO, ["WARNING: Hot surface, do not touch it."], icono="imagen")
        r = self.convertir([pg])
        cal = r.manifest["callouts"]
        self.assertEqual(len(cal), 1)
        self.assertEqual(cal[0]["color"], "rojo")
        self.assertEqual(cal[0]["kind"], "color")
        self.assertEqual(r.pagina(1).count("*⚠ fin"), 1)


if __name__ == "__main__":
    unittest.main()
