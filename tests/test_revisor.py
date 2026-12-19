"""v1.7.3: revisor automatico, segunda pasada sobre cada pagina.

Arregla juntando parrafos (sin cambiar palabras) las frases cortadas y los trozos sueltos que
cierran una frase; marca para revisar avisos dentro de dibujos, titulos raros, simbolos rotos y
trozos sueltos sin cerrar. Textos inventados.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import pdf_sintetico as ps  # noqa: E402
from revisor import revisar_pagina  # noqa: E402
from test_avisos_escritos import pagina  # noqa: E402
from test_avisos_y_orden import Base  # noqa: E402

CAB = "<!-- prueba.pdf · pagina 1/1 -->\n# Página 1\n\n"


def aviso(t):
    return "PRECAUCIÓN" if t.strip(":").upper() in ("PRECAUCIÓN", "CAUTION") else None


def palabras(md):
    return md.split()


class Arreglos(unittest.TestCase):
    def test_frase_cortada_se_junta_sin_cambiar_palabras(self):
        md = CAB + "Afloje la tuerca del soporte\n\ncon la llave pequeña.\n"
        nuevo, arr, dud = revisar_pagina(md, aviso)
        self.assertIn("Afloje la tuerca del soporte\ncon la llave pequeña.", nuevo)
        self.assertEqual(palabras(nuevo), palabras(md))
        self.assertEqual([a[0] for a in arr], ["frase_cortada"])
        self.assertEqual(dud, [])

    def test_frase_que_acaba_en_punto_no_se_junta(self):
        md = CAB + "Afloje la tuerca.\n\nluego gire la rueda.\n"
        nuevo, arr, _ = revisar_pagina(md, aviso)
        self.assertEqual(nuevo, md)
        self.assertEqual(arr, [])

    def test_trozos_sueltos_que_cierran_frase_se_juntan(self):
        md = CAB + "Elija el modo\n\nA\n\n/\n\nB\n\ncon el botón\n\nMENÚ.\n"
        nuevo, arr, dud = revisar_pagina(md, aviso)
        self.assertIn("Elija el modo\nA\n/\nB\ncon el botón\nMENÚ.", nuevo)
        self.assertEqual(palabras(nuevo), palabras(md))
        self.assertEqual([a[0] for a in arr], ["trozos_sueltos"])
        self.assertEqual(dud, [])

    def test_titulos_y_figuras_no_se_juntan(self):
        md = (CAB + "## Montaje del cajón\n\nfácil y rápido\n\n![p001-f1](../images/p001-f1.webp)\n"
              "*p001-f1 · sup · etiquetas: A*\n\nsegún el dibujo.\n")
        nuevo, arr, _ = revisar_pagina(md, aviso)
        self.assertEqual(nuevo, md)
        self.assertEqual(arr, [])


class Dudas(unittest.TestCase):
    def test_aviso_dentro_de_un_dibujo(self):
        md = CAB + ("![p001-f1](../images/p001-f1.webp)\n"
                    "*p001-f1 · sup-izq · etiquetas: PRECAUCIÓN | No apoye la tapa | sobre el suelo.*\n")
        _, _, dud = revisar_pagina(md, aviso)
        self.assertEqual([d[0] for d in dud], ["aviso_en_dibujo"])

    def test_etiquetas_normales_no_son_duda(self):
        md = CAB + "![p001-f1](../images/p001-f1.webp)\n*p001-f1 · sup · etiquetas: Tapa | Bisagra*\n"
        self.assertEqual(revisar_pagina(md, aviso)[2], [])

    def test_titulos_raros(self):
        md = CAB + "## • Para limpiar\n\n**con un trapo seco**\n\n### Piezas de la caja,\n"
        _, _, dud = revisar_pagina(md, aviso)
        self.assertEqual([d[0] for d in dud], ["titulo_raro"] * 3)

    def test_simbolo_roto(self):
        md = CAB + "(cid:129) Gire el mando.\n"
        self.assertEqual([d[0] for d in revisar_pagina(md, aviso)[2]], ["simbolo_roto"])

    def test_rotulos_de_piezas_no_son_duda(self):
        md = CAB + "Tapa\n\nBisagra\n\nTornillo largo\n"
        self.assertEqual(revisar_pagina(md, aviso)[1:], ([], []))

    def test_titulo_con_guion_no_es_duda(self):
        md = CAB + "### - Cambio del filtro\n\nQuite la tapa.\n"
        self.assertEqual(revisar_pagina(md, aviso)[2], [])

    def test_trozos_sueltos_sin_cerrar_frase(self):
        md = CAB + "Pulse\n\nla\n\ntecla\n\nMENÚ\n"
        nuevo, _, dud = revisar_pagina(md, aviso)
        self.assertEqual(palabras(nuevo), palabras(md))
        self.assertEqual([d[0] for d in dud], ["trozos_sueltos"])

    def test_pagina_limpia(self):
        md = CAB + "## Limpieza\n\nLimpie la tapa con un trapo seco.\n\n- Sin jabón.\n"
        nuevo, arr, dud = revisar_pagina(md, aviso)
        self.assertEqual((nuevo, arr, dud), (md, [], []))


class EnLaConversion(Base):
    def test_la_conversion_arregla_y_lo_cuenta(self):
        pg = pagina("Afloje la tuerca del soporte con la llave pequeña.")
        r = self.convertir([pg])
        self.assertIn("review", r.manifest)
        self.assertIn("Revisor automático", (r.out / "_validacion.md").read_text(encoding="utf-8"))
        self.assertValidacionLimpia(r)


if __name__ == "__main__":
    unittest.main()
