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

    def test_titulo_con_la_palabra_y_guion_es_aviso_e_incluye_su_texto(self):
        """Estilo de algunos fabricantes: "WARNING – Risk of electric shock!" como titulo y
        el texto del aviso debajo, a veces con un subtitulo, hasta el siguiente apartado."""
        pg = ps.Pagina()
        pg.texto(60, 100, "1.5 Safe installation", size=13, negrita=True)
        pg.texto(60, 140, "WARNING \u2013 Risk of electric shock!", size=12, negrita=True)
        pg.texto(60, 180, "Connect the heater only to an earthed socket.")
        pg.texto(60, 220, "A damaged cable is dangerous.", size=12, negrita=True)
        pg.texto(60, 260, "Never bend or squeeze the cable.")
        pg.texto(60, 300, "1.6 Safe use", size=13, negrita=True)
        pg.texto(60, 340, "Keep small children away from the heater.")
        r = self.convertir([pg])
        cal = r.manifest["callouts"]
        self.assertEqual([c["word"] for c in cal], ["WARNING"])
        self.assertIn("Risk of electric shock!", cal[0]["text"])
        self.assertIn("earthed socket", cal[0]["text"])
        self.assertIn("Never bend or squeeze the cable.", cal[0]["text"])
        self.assertNotIn("Safe use", cal[0]["text"])
        self.assertNotIn("children", cal[0]["text"])
        self.assertValidacionLimpia(r)

    def test_dos_titulos_de_aviso_seguidos_son_dos_avisos(self):
        pg = ps.Pagina()
        pg.texto(60, 100, "WARNING - Risk of fire!", size=12, negrita=True)
        pg.texto(60, 140, "Do not use extension cables.")
        pg.texto(60, 180, "WARNING - Risk of injury!", size=12, negrita=True)
        pg.texto(60, 220, "The heater is heavy: lift it with two people.")
        r = self.convertir([pg])
        cal = r.manifest["callouts"]
        self.assertEqual(len(cal), 2)
        self.assertIn("extension cables", cal[0]["text"])
        self.assertNotIn("heavy", cal[0]["text"])
        self.assertIn("lift it with two people", cal[1]["text"])
        self.assertValidacionLimpia(r)

    def test_palabra_sola_con_titulo_de_riesgo_debajo_incluye_la_explicacion(self):
        pg = ps.Pagina()
        pg.texto(60, 100, "WARNING", size=12, negrita=True)
        pg.texto(60, 140, "Risk of injury!", size=12, negrita=True)
        pg.texto(60, 180, "The heater can tip over on a base.")
        pg.texto(60, 240, "The heater has two heat levels.")
        r = self.convertir([pg])
        cal = r.manifest["callouts"]
        self.assertEqual(len(cal), 1)
        self.assertIn("Risk of injury!", cal[0]["text"])
        self.assertIn("can tip over on a base", cal[0]["text"])
        self.assertNotIn("two heat levels", cal[0]["text"])
        self.assertValidacionLimpia(r)

    def test_titulo_de_aviso_que_acaba_en_exclamacion_incluye_su_texto_hasta_el_capitulo(self):
        pg = ps.Pagina()
        pg.texto(60, 100, "CAUTION Risk of burns!", size=12, negrita=True)
        pg.texto(60, 140, "The glass door gets very hot.")
        pg.texto(60, 180, "Do not touch the door while the oven is on.")
        pg.texto(60, 220, "2 Avoid damage", size=13, negrita=True)
        pg.texto(60, 260, "Do not sit on the open door.")
        r = self.convertir([pg])
        cal = r.manifest["callouts"]
        self.assertEqual(len(cal), 1)
        self.assertIn("Do not touch the door while the oven is on.", cal[0]["text"])
        self.assertNotIn("Avoid damage", cal[0]["text"])
        self.assertNotIn("sit on", cal[0]["text"])
        self.assertValidacionLimpia(r)

    def test_aviso_titulo_acaba_en_capitulo_con_marca_oculta_pegada_o_en_otro_aviso(self):
        """Algunos PDF pegan texto oculto delante del titulo ("Avoid dmg x2 Avoid damage")."""
        pg = ps.Pagina()
        pg.texto(60, 100, "WARNING - Risk of poisoning!", size=12, negrita=True)
        pg.texto(60, 140, "Do not use cleaners with solvents.")
        pg.texto(60, 180, "Avoid dmg x2 Avoid damage", size=13, negrita=True)
        pg.texto(60, 220, "Lift the lid with care.")
        r = self.convertir([pg])
        cal = r.manifest["callouts"]
        self.assertEqual(len(cal), 1)
        self.assertIn("solvents", cal[0]["text"])
        self.assertNotIn("Avoid damage", cal[0]["text"])
        self.assertNotIn("lid", cal[0]["text"])
        self.assertValidacionLimpia(r)

    def test_aviso_titulo_acaba_en_una_nota_o_consejo(self):
        pg = ps.Pagina()
        pg.texto(60, 100, "WARNING - Risk of injury!", size=12, negrita=True)
        pg.texto(60, 140, "Let the drum stop before you open the door.")
        pg.texto(60, 180, "Tip: you can buy cleaning tablets in our shop.")
        r = self.convertir([pg])
        cal = r.manifest["callouts"]
        self.assertEqual(len(cal), 1)
        self.assertIn("drum stop", cal[0]["text"])
        self.assertNotIn("tablets", cal[0]["text"])
        self.assertValidacionLimpia(r)

    def test_titulo_de_aviso_largo_en_el_mismo_bloque_que_su_texto(self):
        pg = ps.Pagina()
        pg.texto(60, 100, "1.5 Safe use", size=13, negrita=True)
        pg.texto(60, 140, "WARNING - Risk of serious damage to your health!", size=10, negrita=True)
        pg.texto(60, 154, "Read the safety notes printed on the detergent box.")
        pg.texto(60, 168, "Keep the detergent away from children.")
        pg.texto(60, 220, "1.6 Cleaning", size=13, negrita=True)
        r = self.convertir([pg])
        cal = r.manifest["callouts"]
        self.assertEqual(len(cal), 1)
        self.assertIn("detergent box", cal[0]["text"])
        self.assertIn("away from children", cal[0]["text"])
        self.assertNotIn("Cleaning", cal[0]["text"])
        self.assertValidacionLimpia(r)

    def test_titulo_de_capitulo_en_plural_con_guion_no_es_aviso(self):
        pg = ps.Pagina()
        pg.texto(60, 100, "WARNINGS - Safety instructions", size=13, negrita=True)
        pg.texto(60, 140, "Read this chapter before you use the heater.")
        r = self.convertir([pg])
        self.assertEqual(r.manifest["callouts"], [])

    def test_frase_que_empieza_por_tip_o_note_no_corta_el_aviso(self):
        pg = ps.Pagina()
        pg.texto(60, 100, "WARNING - Risk of injury!", size=12, negrita=True)
        pg.texto(60, 140, "Unplug the heater first.")
        pg.texto(60, 180, "Tip the heater over only when it is cold.")
        r = self.convertir([pg])
        self.assertIn("only when it is cold", r.manifest["callouts"][0]["text"])

    def test_subtitulo_con_un_numero_en_medio_no_corta_el_aviso(self):
        pg = ps.Pagina()
        pg.texto(60, 100, "WARNING - Risk of injury!", size=12, negrita=True)
        pg.texto(60, 140, "Lift with 2 people", size=12, negrita=True)
        pg.texto(60, 180, "The heater weighs a lot.")
        r = self.convertir([pg])
        self.assertIn("weighs a lot", r.manifest["callouts"][0]["text"])

    def test_palabra_sola_no_se_lleva_un_apartado_nuevo(self):
        pg = ps.Pagina()
        pg.texto(60, 100, "IMPORTANT", size=12, negrita=True)
        pg.texto(60, 170, "2 Installation", size=13, negrita=True)
        pg.texto(60, 240, "Place the heater on a flat floor.")
        r = self.convertir([pg])
        for c in r.manifest["callouts"]:
            self.assertNotIn("flat floor", c["text"])

    def test_aviso_dentro_de_un_recuadro_dibujado_junto_a_un_dibujo(self):
        """El texto del aviso queda dentro de la figura (como etiquetas): tambien es un aviso."""
        from test_dibujos_con_texto import dibujo, marco
        pg = ps.Pagina()
        pg.texto(60, 80, "Adjust the seat height with the knob.")
        marco(pg, 60, 120, 400, 140)
        dibujo(pg, 70, 130, 30, 30)
        pg.texto(260, 160, "CAUTION", size=10, negrita=True)
        pg.texto(260, 175, "Do not raise the seat above the")
        pg.texto(260, 190, "STOP mark, it could be dangerous.")
        r = self.convertir([pg])
        cal = r.manifest["callouts"]
        self.assertEqual([c["word"] for c in cal], ["CAUTION"])
        self.assertIn("STOP mark, it could be dangerous.", cal[0]["text"])
        self.assertRegex(r.pagina(1), r"\*⚠ p001-a1 · aviso escrito «CAUTION»\*\n+!\[p001-f1\]")
        self.assertValidacionLimpia(r)

    def test_figura_con_etiquetas_normales_no_es_aviso(self):
        from test_dibujos_con_texto import dibujo, marco
        pg = ps.Pagina()
        marco(pg, 60, 120, 400, 140)
        dibujo(pg, 70, 130, 30, 30)
        pg.texto(260, 160, "Seat")
        pg.texto(260, 175, "Warning lights on the screen")
        r = self.convertir([pg])
        self.assertEqual(r.manifest["callouts"], [])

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
