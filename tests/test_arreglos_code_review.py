"""Arreglos de la revision de codigo (v1.3.2): Python 3.11 en el lanzador de Windows,
aviso correcto cuando falta un idioma del OCR, huella de los idiomas que ya estaban
en disco y descarga con tiempo limite."""
from __future__ import annotations

import hashlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))

import pdf_to_md as conv  # noqa: E402


class _Respuesta(io.BytesIO):
    """Imita lo que devuelve urllib.request.urlopen (se usa con 'with')."""
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class LanzadorWindows(unittest.TestCase):
    def test_pide_python_3_11_como_requirements(self):
        texto = (RAIZ / "scripts" / "ejecutar-python.cmd").read_text(encoding="ascii")
        self.assertIn("sys.version_info < (3, 11)", texto)
        self.assertNotIn("3.9", texto)
        self.assertIn("3.11", texto)


class DescargaConTiempoLimite(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.avisos = []
        self.ocr = conv.OCR("spa", "no", self.avisos)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_la_descarga_lleva_tiempo_limite(self):
        datos = b"modelo inventado"
        visto = {}

        def falsa(url, timeout=None):
            visto["timeout"] = timeout
            return _Respuesta(datos)

        with mock.patch.dict(conv.TESSDATA_SHA256, {"xyz": hashlib.sha256(datos).hexdigest()}), \
                mock.patch.object(conv.urllib.request, "urlopen", falsa), \
                mock.patch.object(conv.urllib.request, "urlretrieve",
                                  side_effect=AssertionError("urlretrieve no tiene tiempo limite")):
            self.assertTrue(self.ocr._descargar_idioma("xyz", self.tmp))
        self.assertIsNotNone(visto["timeout"])
        self.assertLessEqual(visto["timeout"], 120)
        self.assertEqual((self.tmp / "xyz.traineddata").read_bytes(), datos)

    def test_una_descarga_demasiado_grande_se_corta_y_no_se_guarda(self):
        with mock.patch.dict(conv.TESSDATA_SHA256, {"xyz": "0" * 64}), \
                mock.patch.object(conv, "TESSDATA_MAX_BYTES", 10), \
                mock.patch.object(conv.urllib.request, "urlopen",
                                  lambda url, timeout=None: _Respuesta(b"x" * 1000)):
            self.assertFalse(self.ocr._descargar_idioma("xyz", self.tmp))
        self.assertEqual(list(self.tmp.iterdir()), [])
        self.assertTrue(any("xyz" in a for a in self.avisos), self.avisos)


class IdiomaYaEnDisco(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.avisos = []
        self.ocr = conv.OCR("spa", "no", self.avisos)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_un_idioma_en_disco_con_huella_mala_se_vuelve_a_bajar(self):
        bueno = b"modelo bueno"
        (self.tmp / "xyz.traineddata").write_bytes(b"a medias")
        with mock.patch.dict(conv.TESSDATA_SHA256, {"xyz": hashlib.sha256(bueno).hexdigest()}), \
                mock.patch.object(conv.urllib.request, "urlopen", lambda url, timeout=None: _Respuesta(bueno)):
            self.assertTrue(self.ocr._preparar_idioma("xyz", self.tmp))
        self.assertEqual((self.tmp / "xyz.traineddata").read_bytes(), bueno)
        self.assertTrue(any("huella" in a for a in self.avisos), self.avisos)

    def test_un_idioma_en_disco_con_huella_mala_que_no_se_puede_bajar_se_quita(self):
        (self.tmp / "xyz.traineddata").write_bytes(b"a medias")
        def sin_red(url, timeout=None):
            raise OSError("sin red")
        with mock.patch.dict(conv.TESSDATA_SHA256, {"xyz": "0" * 64}), \
                mock.patch.object(conv.urllib.request, "urlopen", sin_red):
            self.assertFalse(self.ocr._preparar_idioma("xyz", self.tmp))
        self.assertFalse((self.tmp / "xyz.traineddata").exists())

    def test_un_idioma_en_disco_con_huella_buena_no_se_descarga(self):
        bueno = b"modelo bueno"
        (self.tmp / "xyz.traineddata").write_bytes(bueno)
        with mock.patch.dict(conv.TESSDATA_SHA256, {"xyz": hashlib.sha256(bueno).hexdigest()}), \
                mock.patch.object(conv.urllib.request, "urlopen",
                                  side_effect=AssertionError("no deberia descargar")):
            self.assertTrue(self.ocr._preparar_idioma("xyz", self.tmp))
        self.assertEqual(self.avisos, [])

    def test_un_idioma_fuera_de_la_lista_que_ya_esta_en_disco_se_respeta(self):
        (self.tmp / "zzz.traineddata").write_bytes(b"puesto a mano")
        with mock.patch.object(conv.urllib.request, "urlopen",
                               side_effect=AssertionError("no deberia descargar")):
            self.assertTrue(self.ocr._preparar_idioma("zzz", self.tmp))
        self.assertEqual((self.tmp / "zzz.traineddata").read_bytes(), b"puesto a mano")


class TesseractSinElIdioma(unittest.TestCase):
    def test_avisa_del_idioma_una_vez_y_no_dice_que_instales_tesseract(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        avisos = []
        ejecutado = mock.Mock(stdout=b"tesseract 5.4.0\n", stderr=b"")
        with mock.patch.object(conv, "KIT_DIR", tmp), \
                mock.patch.object(conv.OCR, "_find_exe", staticmethod(lambda: "tesseract")), \
                mock.patch.object(conv.OCR, "_run", lambda self, args, **kw: ejecutado), \
                mock.patch.object(conv.OCR, "_langs_available", lambda self, tessdata=None: set()), \
                mock.patch.object(conv.OCR, "_descargar_idioma", lambda self, lang, carpeta: False):
            ocr = conv.OCR("jpn", "auto", avisos)
            self.assertFalse(ocr.ensure())
            self.assertFalse(ocr.ensure())
        texto = "\n".join(avisos)
        self.assertNotIn("Instala Tesseract", texto)
        self.assertNotIn("winget", texto)
        self.assertEqual(sum("OCR desactivado" in a for a in avisos), 1, avisos)
        self.assertIn("idioma", texto)


def _ocr_sin_idiomas(tmp):
    """OCR con Tesseract 'instalado' pero sin ningun idioma (todo simulado)."""
    ejecutado = mock.Mock(stdout=b"tesseract 5.4.0\n", stderr=b"")
    with mock.patch.object(conv, "KIT_DIR", tmp), \
            mock.patch.object(conv.OCR, "_find_exe", staticmethod(lambda: "tesseract")), \
            mock.patch.object(conv.OCR, "_run", lambda self, args, **kw: ejecutado), \
            mock.patch.object(conv.OCR, "_langs_available", lambda self, tessdata=None: set()), \
            mock.patch.object(conv.OCR, "_descargar_idioma", lambda self, lang, carpeta: False):
        return conv.OCR("jpn", "auto", [])


class AvisosDeArranqueDelOCR(unittest.TestCase):
    def test_los_avisos_al_preparar_el_ocr_llegan_al_informe_de_cada_documento(self):
        sys.path.insert(0, str(RAIZ / "tests"))
        import contextlib
        import pdf_sintetico as ps
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        ocr = _ocr_sin_idiomas(tmp)
        pagina = ps.Pagina()
        pagina.texto(72, 700, "Texto de prueba inventado.")
        resultados = []
        for nombre in ("uno.pdf", "dos.pdf"):
            pdf = ps.guardar([pagina], tmp / nombre)
            with contextlib.redirect_stdout(io.StringIO()):
                resultados.append(conv.convert(pdf, tmp / "out", 150, False, ocr))
        for r in resultados:
            self.assertTrue(any("OCR desactivado" in w for w in r["warnings"]), r["warnings"])


class TesseractInstaladoDespues(unittest.TestCase):
    def test_si_se_instala_tesseract_a_mitad_de_un_lote_se_usa(self):
        with mock.patch.object(conv.OCR, "_find_exe", staticmethod(lambda: None)):
            ocr = conv.OCR("spa", "auto", [])
        self.assertFalse(ocr.ready)
        ejecutado = mock.Mock(stdout=b"tesseract 5.4.0\n", stderr=b"")
        with mock.patch.object(conv.OCR, "_find_exe", staticmethod(lambda: "tesseract")), \
                mock.patch.object(conv.OCR, "_run", lambda self, args, **kw: ejecutado), \
                mock.patch.object(conv.OCR, "_langs_available", lambda self, tessdata=None: {"spa", "eng"}):
            self.assertTrue(ocr.ensure())
        self.assertFalse(any("Instala" in a for a in ocr.warnings), ocr.warnings)


class VersionDePython(unittest.TestCase):
    def test_el_script_para_con_un_mensaje_claro_si_python_es_anterior_a_3_11(self):
        texto = (RAIZ / "scripts" / "pdf_to_md.py").read_text(encoding="utf-8")
        # tiene que estar antes de cargar las librerias, que ya fallan con Python antiguo
        self.assertIn("sys.version_info < (3, 11)", texto[:texto.index("def _motor_elegido")])

    def test_el_mensaje_de_arranque_no_promete_instalar_nada(self):
        texto = (RAIZ / "scripts" / "pdf_to_md.py").read_text(encoding="utf-8")
        self.assertNotIn("se intentara instalar", texto)


if __name__ == "__main__":
    unittest.main()
