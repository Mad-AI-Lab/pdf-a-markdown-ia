"""Tests v1.3.1: la skill no instala nada por su cuenta.

Antes, si faltaba algo, el script ejecutaba `pip install` (sin version fija) o instalaba
Tesseract con `winget`, y descargaba los idiomas del OCR sin comprobarlos. Ahora:
- si falta una libreria o Tesseract, se para o avisa con el comando exacto (versiones fijadas);
- los idiomas del OCR se bajan de una version fija del repositorio oficial y se comprueba
  su huella SHA-256 antes de usarlos;
- el codigo no lleva caracteres invisibles escritos tal cual;
- los SHA-1 (solo para la cache) se marcan como "no es de seguridad".

Ejecutar desde la raiz del repositorio:
    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import hashlib
import importlib
import re
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))

import pdf_to_md as conv  # noqa: E402


def _prohibido(*a, **k):
    raise AssertionError(f"no deberia ejecutar nada: {a!r}")


class SinInstalarSolo(unittest.TestCase):
    def test_motor_libre_sin_pdfplumber_para_con_el_comando_y_no_instala(self):
        guardado = {k: sys.modules.get(k) for k in ("motor_libre", "pdfplumber")}
        try:
            sys.modules.pop("motor_libre", None)
            sys.modules["pdfplumber"] = None            # import pdfplumber -> ImportError
            with mock.patch("subprocess.check_call", _prohibido), \
                    mock.patch("subprocess.run", _prohibido):
                with self.assertRaises(SystemExit) as cm:
                    importlib.import_module("motor_libre")
            msg = str(cm.exception.code)
            self.assertIn("pip install", msg)
            self.assertIn("pdfplumber==", msg)
        finally:
            for k, v in guardado.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v

    def test_sin_pymupdf_para_con_el_comando_y_no_instala(self):
        with mock.patch.dict(sys.modules, {"pymupdf": None, "fitz": None}), \
                mock.patch.object(conv.subprocess, "check_call", _prohibido):
            with self.assertRaises(SystemExit) as cm:
                conv._load_pymupdf()
        self.assertIn("pip install", str(cm.exception.code))
        self.assertIn("pymupdf==", str(cm.exception.code))

    def test_sin_pillow_para_con_el_comando_y_no_instala(self):
        with mock.patch.dict(sys.modules, {"PIL": None}), \
                mock.patch.object(conv.subprocess, "check_call", _prohibido):
            with self.assertRaises(SystemExit) as cm:
                conv._load_pillow()
        self.assertIn("pillow==", str(cm.exception.code))

    def test_sin_tesseract_avisa_con_el_comando_y_no_instala(self):
        with mock.patch.object(conv.OCR, "_find_exe", staticmethod(lambda: None)), \
                mock.patch.object(conv.subprocess, "run", _prohibido):
            avisos = []
            ocr = conv.OCR("spa+eng", "auto", avisos)
            self.assertFalse(ocr.ensure())
            self.assertFalse(ocr.ensure())               # segunda vez: sin repetir el aviso
        self.assertEqual(len(avisos), 1)
        self.assertIn("winget install -e --id UB-Mannheim.TesseractOCR", avisos[0])
        self.assertFalse(hasattr(conv.OCR, "_install"))

    def test_las_versiones_del_codigo_son_las_de_requirements(self):
        req = (RAIZ / "requirements.txt").read_text(encoding="utf-8")
        fijadas = set(re.findall(r"^([a-zA-Z0-9_.\-]+==[^\s#]+)", req, re.M))
        self.assertEqual({p.split("==")[0].lower() for p in fijadas},
                         {"pdfplumber", "pypdfium2", "pillow"})
        codigo = "".join(p.read_text(encoding="utf-8") for p in (RAIZ / "scripts").glob("*.py"))
        for p in fijadas:
            self.assertIn(p, codigo)
        self.assertRegex(req, r"pymupdf==[\d.]+")    # opcional, como comentario
        pym = re.search(r"pymupdf==[\d.]+", req).group(0)
        self.assertIn(pym, codigo)


class IdiomasOCR(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.avisos = []
        self.ocr = conv.OCR("spa", "no", self.avisos)   # "no": sin buscar Tesseract

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _bajar(self, contenido):
        import io

        class Respuesta(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.close()

        return mock.patch.object(conv.urllib.request, "urlopen",
                                 lambda url, timeout=None: Respuesta(contenido))

    def test_la_descarga_va_a_una_version_fija_del_repo_oficial(self):
        self.assertNotIn("/main/", conv.TESSDATA_URL)
        self.assertRegex(conv.TESSDATA_URL,
                         r"^https://github\.com/tesseract-ocr/tessdata_fast/raw/[0-9a-f]{40}/\{\}\.traineddata$")
        for lang in ("eng", "spa", "cat", "fra", "deu", "ita", "por"):
            self.assertRegex(conv.TESSDATA_SHA256[lang], r"^[0-9a-f]{64}$")

    def test_idioma_con_huella_correcta_se_guarda(self):
        datos = b"modelo inventado"
        with mock.patch.dict(conv.TESSDATA_SHA256, {"xyz": hashlib.sha256(datos).hexdigest()}), \
                self._bajar(datos):
            self.assertTrue(self.ocr._descargar_idioma("xyz", self.tmp))
        self.assertEqual((self.tmp / "xyz.traineddata").read_bytes(), datos)
        self.assertEqual(self.avisos, [])

    def test_idioma_con_huella_mala_no_se_guarda(self):
        with mock.patch.dict(conv.TESSDATA_SHA256, {"xyz": "0" * 64}), self._bajar(b"otra cosa"):
            self.assertFalse(self.ocr._descargar_idioma("xyz", self.tmp))
        self.assertEqual(list(self.tmp.iterdir()), [])
        self.assertIn("huella", self.avisos[0])

    def test_idioma_sin_huella_conocida_no_se_descarga(self):
        with mock.patch.object(conv.urllib.request, "urlopen", _prohibido), \
                mock.patch.object(conv.urllib.request, "urlretrieve", _prohibido):
            self.assertFalse(self.ocr._descargar_idioma("zzz", self.tmp))
        self.assertEqual(list(self.tmp.iterdir()), [])
        self.assertIn("zzz", self.avisos[0])


class CodigoLimpio(unittest.TestCase):
    def test_sin_caracteres_invisibles_escritos_tal_cual(self):
        for p in (RAIZ / "scripts").glob("*.py"):
            for n, linea in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                malos = [hex(ord(c)) for c in linea
                         if (unicodedata.category(c) in ("Cf", "Cc") and c != "\t")
                         or c in " ­  ﻿"
                         or " " <= c <= "​"]
                self.assertEqual(malos, [], f"{p.name}:{n}")

    def test_sha1_marcado_como_no_de_seguridad(self):
        for p in (RAIZ / "scripts").glob("*.py"):
            for n, linea in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if "hashlib.sha1(" in linea:
                    self.assertIn("usedforsecurity=False", linea, f"{p.name}:{n}")


if __name__ == "__main__":
    unittest.main()
