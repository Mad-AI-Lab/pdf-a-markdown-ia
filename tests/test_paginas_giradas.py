"""v1.3.3: paginas escaneadas del reves y validacion con vinetas pegadas.

1. Una pagina escaneada girada (90/180/270) se leia como basura con ~75 % de confianza.
   Ahora, si la lectura sale floja, se prueba girada y se queda el giro que lee claramente mejor.
2. El validador daba por perdidas las palabras con la vineta pegada en el PDF ("•Desarrollar")
   porque en el Markdown salen como "- Desarrollar", y las que llevan escape ("palabra\\.")."""
from __future__ import annotations

import sys
import unittest
from collections import Counter
from pathlib import Path

from PIL import Image

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))

import pdf_to_md as conv  # noqa: E402


def _imagen_con_marca(giro_real):
    """Imagen 60x40 con un pixel negro arriba-izquierda cuando esta derecha. `giro_real` es
    lo que hay que girarla (como Image.rotate) para dejarla derecha."""
    img = Image.new("L", (60, 40), 255)
    img.putpixel((0, 0), 0)
    return img.rotate(-giro_real, expand=True) if giro_real else img


class _OCRFalso(conv.OCR):
    """Lee bien solo si la imagen esta derecha (pixel negro arriba-izquierda)."""
    def __init__(self):
        super().__init__("eng", "no", [])
        self.exe = "falso"
        self.lecturas = 0

    def read(self, img, psm=3):
        self.lecturas += 1
        derecha = img.size == (60, 40) and img.getpixel((0, 0)) == 0
        conf = 95.0 if derecha else 60.0
        n = 30 if derecha else 8
        return [{"text": f"palabra{i}", "conf": conf, "block": 1, "par": 1, "line": i,
                 "box": (0, 0, 1, 1)} for i in range(n)]


class PaginasGiradas(unittest.TestCase):
    def test_pagina_del_reves_se_endereza(self):
        ocr = _OCRFalso()
        words, giro = ocr.read_upright(_imagen_con_marca(180))
        self.assertEqual(giro, 180)
        self.assertEqual(len(words), 30)

    def test_pagina_de_lado_se_endereza(self):
        for g in (90, 270):
            words, giro = _OCRFalso().read_upright(_imagen_con_marca(g))
            self.assertEqual(giro, g)

    def test_pagina_derecha_no_se_prueba_girar(self):
        ocr = _OCRFalso()
        words, giro = ocr.read_upright(_imagen_con_marca(0))
        self.assertEqual(giro, 0)
        self.assertEqual(ocr.lecturas, 1)   # buena a la primera: no gasta mas OCR

    def test_si_ningun_giro_mejora_se_queda_derecha(self):
        class Plano(_OCRFalso):
            def read(self, img, psm=3):
                self.lecturas += 1
                return [{"text": "x", "conf": 50.0, "block": 1, "par": 1, "line": 1,
                         "box": (0, 0, 1, 1)}]
        words, giro = Plano().read_upright(_imagen_con_marca(0))
        self.assertEqual(giro, 0)


class ValidacionVinetas(unittest.TestCase):
    def test_vineta_pegada_no_cuenta(self):
        pdf = Counter(conv.words_of("•Desarrollar ·quiera ▪Bomba de achique"))
        md = Counter(conv.words_of("- Desarrollar\n- quiera\n- Bomba de achique"))
        self.assertEqual(pdf - md, Counter())

    def test_escape_markdown_no_cuenta(self):
        pdf = Counter(conv.words_of("la Administracion. 2. Paso #3"))
        md = Counter(conv.words_of("la Administracion\\. 2\\. Paso \\#3"))
        self.assertEqual(pdf - md, Counter())

    def test_vineta_sola_sigue_ignorandose(self):
        self.assertEqual(conv.words_of("• - ·"), [])


if __name__ == "__main__":
    unittest.main()
