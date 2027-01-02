"""Tests v1.9.1: cada frase en su sitio (lineas justificadas, columnas vecinas y avisos entre rayas).
Textos inventados.

Ejecutar desde la raiz del repositorio:
    python -m unittest discover -s tests -v
"""
import copy
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
os.environ["PDF_MD_MOTOR"] = "libre"
import motor_libre as M
import pdf_to_md as K

if K.pymupdf is None:
    K.pymupdf = M


def pagina(*cajas, dibujos=()):
    """Cada caja es una lista de líneas (x0, y, x1, texto[, letra de la viñeta]); letra de 10 puntos.
    `dibujos`: rectángulos de los iconos y teclas de la página."""
    blocks, words = [], []
    for bno, lineas in enumerate(cajas):
        ls = []
        for lno, (x0, y, x1, texto, *vin) in enumerate(lineas):
            spans = [{"text": texto, "font": "F", "size": 10.0, "flags": 0, "bbox": (x0, y, x1, y + 10)}]
            if vin:
                spans = [dict(spans[0], text=texto[:2], size=vin[0]), dict(spans[0], text=texto[2:])]
            ls.append({"bbox": (x0, y, x1, y + 10), "spans": spans, "dir": (1, 0), "wmode": 0, "_lno": lno})
            ws = texto.split()
            n = sum(map(len, ws))
            hueco = 3.0 if len(ws) > 1 else 0.0
            ancho = (x1 - x0 - hueco * (len(ws) - 1)) / n
            x = x0
            for k, w in enumerate(ws):
                words.append((x, y, x + ancho * len(w), y + 10, w, bno, lno, k))
                x += ancho * len(w) + hueco
        blocks.append({"type": 0, "number": bno, "lines": ls, "bbox": (
            min(l["bbox"][0] for l in ls), min(l["bbox"][1] for l in ls),
            max(l["bbox"][2] for l in ls), max(l["bbox"][3] for l in ls))})
    dibujos = M._Dibujos(dibujos)
    out, _ = M._unir_lineas_justificadas(*M._unir_teclas(blocks, words, dibujos), dibujos)
    return ["|".join("".join(s["text"] for s in l["spans"]).strip() for l in b["lines"]) for b in out]


class LineasJustificadas(unittest.TestCase):
    DERECHA = [(393, 100, 556, "No abra nunca la tapa de la"), (393, 110, 556, "caldera mientras el agua esté"),
               (393, 120, 556, "caliente porque puede salir vapor")]

    def test_la_ultima_palabra_de_una_columna_no_se_une_a_la_columna_de_al_lado(self):
        izq = [(217, 100, 379, "Si la bomba se para mientras"), (217, 110, 361, "gira, no mueva la palanca a"),
               (371, 110, 379, "la"), (217, 120, 379, "posición de trabajo sin avisar")]
        out = pagina(izq, self.DERECHA)
        self.assertEqual(len(out), 2, out)
        self.assertNotIn("bomba", out[1])

    def test_el_numero_que_sobresale_de_la_lista_si_se_une(self):
        out = pagina([(371, 100, 380, "1.")], self.DERECHA)
        self.assertEqual(len(out), 1, out)
        self.assertTrue(out[0].startswith("1."), out)

    def test_la_vineta_con_su_primera_palabra_si_se_une(self):
        out = pagina([(371, 110, 386, "• El")], self.DERECHA)
        self.assertEqual(len(out), 1, out)

    def test_una_vineta_de_otro_tamano_no_separa_la_frase(self):
        out = pagina([(45, 90, 197, "Calce las ruedas del remolque"), (118, 110, 197, "la palanca P"),
                      (54, 120, 197, "si el carro queda parado en una"), (54, 130, 197, "cuesta ni en una rampa mojada")],
                     [(45, 110, 111, "• No suelte", 11.0)])
        self.assertEqual(len(out), 1, out)
        self.assertIn("No suelte la palanca P|si el carro", out[0])

    def test_una_linea_de_pocas_palabras_con_huecos_iguales_es_una_sola(self):
        out = pagina([(270, 100, 299, "Como")], [(321, 100, 343, "que")], [(365, 100, 374, "el")],
                     [(270, 110, 374, "líquido del bote pesa y"), (270, 120, 374, "mancha si se vuelca,"),
                      (222, 130, 374, "abra el bote encima de una bandeja lisa")])
        self.assertIn("Como que el", " ".join(out), out)

    def test_el_punto_de_una_lista_con_huecos_iguales_es_una_sola_linea(self):
        out = pagina([(217, 100, 379, "• Usar gasolina o pintura en la")], [(225, 110, 379, "carcasa del aparato o cerca")],
                     [(217, 120, 266, "• Intentar")], [(298, 120, 332, "mover")], [(364, 120, 379, "los")])
        self.assertIn("• Intentar mover los", out, out)

    def test_basta_una_linea_llena_si_los_huecos_son_iguales(self):
        out = pagina([(217, 100, 379, "Guarde el aparato en su funda y")],
                     [(217, 110, 254, "objetos")], [(269, 110, 281, "de")], [(296, 110, 321, "valor")],
                     [(336, 110, 349, "en")], [(364, 110, 379, "los")])
        self.assertIn("objetos de valor en los", " ".join(out), out)

    def test_la_frase_sigue_al_otro_lado_de_un_hueco_que_la_linea_de_encima_cruza(self):
        caja = [(92, 100, 536, "Mueva el pomo despacio para que no se raye la caja del"),
                (92, 110, 406, "reloj. Ponga un paño en la bandeja"), (92, 120, 190, "debajo del pomo.")]
        out = pagina(caja, [(425, 110, 550, "que está justo")])
        self.assertIn("bandeja que está justo|debajo", out[0], out)
        self.assertEqual(len(pagina(caja, [(425, 110, 550, "Que está justo")])), 2)

    def test_si_dos_trozos_ya_son_una_linea_el_siguiente_con_el_mismo_hueco_tambien(self):
        titulo = [(217, 100, 349, "(4) Datos de la pieza"), (217, 110, 254, "Muestra"), (217, 120, 284, "pieza actual.")]
        out = pagina(titulo, [(266, 110, 359, "datos sobre")], [(371, 110, 379, "la")])
        self.assertIn("Muestra datos sobre la|pieza", out[0], out)

    def test_el_hueco_entre_columnas_puede_medir_lo_mismo_que_el_de_las_palabras(self):
        out = pagina([(270, 100, 299, "Como")], [(324, 100, 340, "que")], [(365, 100, 374, "el")],
                     [(270, 110, 374, "líquido del bote pesa y")], [(399, 100, 441, "R-99")])
        self.assertEqual(out[-1], "R-99", out)
        self.assertIn("Como que el", " ".join(out), out)

    def test_varias_lineas_rotas_seguidas_se_apoyan_en_la_anterior(self):
        rotas = []
        for k, v in enumerate([110, 120, 130, 140, 150, 160]):
            a = 24 + 6 * (k % 3)                 # cada linea reparte sus palabras de otra forma
            b = 20 + 4 * (k % 2)
            hueco = (162 - a - b - 30) / 2
            rotas += [[(217, v, 217 + a, "pieza")], [(217 + a + hueco, v, 217 + a + hueco + b, "roja")], [(349, v, 379, "lisa")]]
        out = pagina([(217, 100, 379, "Aparte del fuego cada una de las")], *rotas)
        self.assertEqual(" ".join(out).count("pieza roja lisa"), 6, out)

    def test_una_fila_de_tabla_con_huecos_iguales_no_se_une(self):
        linea = [(222, 100, 374, "Valores para cada rueda del carro")]
        out = pagina(linea, [(222, 110, 250, "Carga")], [(282, 110, 314, "Delante")], [(346, 110, 374, "Detrás")])
        self.assertEqual(len(out), 4, out)
        filas = [[(x, v, x + 28, t)] for v, ts in ((110, ("gris", "rojo", "azul")), (120, ("liso", "roto", "nuevo")),
                                                   (130, ("alto", "bajo", "medio"))) for x, t in zip((222, 284, 346), ts)]
        self.assertEqual(len(pagina(linea, *filas)), 10)

    def test_dos_celdas_con_espacios_escritos_no_se_unen(self):
        self.assertEqual(len(pagina([(100, 100, 140, "Color ")], [(155, 100, 190, " tamaño")])), 2)

    def test_el_numero_de_apartado_que_sobresale_se_une(self):
        for marca in ("1.1", "2.3.1", "A.", "(a)", "✓", "➢"):
            out = pagina([(371, 100, 380, marca)], self.DERECHA)
            self.assertEqual(len(out), 1, (marca, out))

    def test_dos_columnas_bajo_una_linea_ancha_no_se_mezclan(self):
        out = pagina([(100, 90, 420, "Estas son las dos formas de montar la caja que trae el juego"),
                      (100, 100, 250, "Con tapa: gire la bomba"), (100, 110, 250, "hasta que haga tope y luego")],
                     [(268, 100, 420, "conecte la manguera y abra"), (268, 110, 420, "el paso poco a poco sin soltar")])
        self.assertEqual(len(out), 2, out)

    def test_una_fila_de_tabla_bajo_un_parrafo_no_se_une(self):
        out = pagina([(222, 100, 374, "Presiones para cada rueda del"), (222, 110, 374, "remolque según la carga que lleve")],
                     [(222, 120, 250, "Carga")], [(270, 120, 300, "Delante")], [(345, 120, 374, "Detrás")])
        self.assertEqual(len(out), 4, out)

    def test_un_punto_de_lista_de_la_otra_columna_no_se_une(self):
        out = pagina([(213, 100, 385, "Limpie primero el motor y el hueco del ")], [(397, 100, 567, " - Luego conecte el cable a")])
        self.assertEqual(len(out), 2, out)

    def test_la_otra_columna_no_se_une_aunque_empiece_con_espacio(self):
        out = pagina([(213, 100, 385, "Limpie primero el motor y el hueco del ")],
                     [(397, 100, 567, " Luego conecte el cable a"), (397, 110, 567, "la toma de tierra del casco y"),
                      (397, 120, 567, "apriete la tuerca con la llave")])
        self.assertEqual(len(out), 2, out)

    def test_un_dibujo_pequeno_dentro_de_la_frase_no_la_parte(self):
        out = pagina([(323, 131, 448, "Mire antes la lista de piezas de la ca-"), (323, 139, 347, "ja azul »» "),
                      (323, 147, 392, "riba en la página 9.")], [(354, 139, 444, " en Tornillos y clavos de a-")], dibujos=[(347, 140, 353, 147)])
        self.assertEqual(len(out), 1, out)
        self.assertIn("ja azul »» en Tornillos y clavos de a-|riba", out[0].replace("  ", " "))

    def test_un_icono_que_llena_el_hueco_une_la_frase_sin_linea_que_lo_cruce(self):
        frase = [[(54, 100, 120, "Mueva el pomo")], [(139, 100, 217, "a la derecha y")]]
        self.assertEqual(pagina(*frase, dibujos=[(124, 99, 133, 109), (125, 101, 132, 107)]),
                         ["Mueva el pomo a la derecha y"])
        self.assertEqual(len(pagina(*frase)), 2)
        # un icono en medio de un hueco grande es la columna de iconos de una tabla
        lejos = [frase[0], [(190, 100, 268, "a la derecha y")]]
        self.assertEqual(len(pagina(*lejos, dibujos=[(150, 99, 160, 109)])), 2)

    def test_el_rotulo_de_una_tecla_dibujada_va_dentro_de_su_frase(self):
        frase = [[(54, 100, 169, "Toque otra vez la tecla "), (54, 110, 150, "volver al principio.")],
                 [(199, 100, 217, "para")], [(175, 100, 189, "7 ZZ")]]
        out = pagina(*frase, dibujos=[(171, 99, 194, 111)])
        self.assertEqual([o.replace("  ", " ") for o in out], ["Toque otra vez la tecla 7 ZZ para|volver al principio."])

    def test_tres_trozos_a_la_misma_distancia_son_una_linea_aunque_no_se_vea_la_columna(self):
        out = pagina([(399, 87, 447, "Carros")], [(464, 87, 516, "pintados")], [(533, 87, 551, "con")])
        self.assertEqual(out, ["Carros pintados con"])
        self.assertEqual(len(pagina([(399, 87, 447, "Carros")], [(464, 87, 516, "Ruedas")], [(533, 87, 551, "Ejes")])), 3)

    def test_tres_columnas_a_la_misma_distancia_no_se_mezclan(self):
        out = pagina(*[[(x, v, x + 160, t + " que no se mezcla") for v in (100, 110, 120)]
                       for x, t in ((40, "Texto uno"), (214, "sigue otro"), (388, "acaba aqui"))])
        self.assertEqual(len(out), 3, out)

    def test_una_palabra_con_sus_letras_separadas_se_junta(self):
        def letras(t):
            ws = t.split()
            b = [{"number": 0, "lines": [{"bbox": (0, 0, 10.0 * len(ws), 10), "spans": [
                {"text": t[:9]}, {"text": t[9:]}]}]}]           # pdfminer la parte en dos tramos
            b, w = M._juntar_letras(b, [(10.0 * k, 0, 10.0 * k + 5, 10, x, 0, 0, k) for k, x in enumerate(ws)])
            return "".join(s["text"] for s in b[0]["lines"][0]["spans"]), sorted(w, key=lambda w: w[0])
        t, w = letras("es l i s t o n e s fino")
        self.assertEqual((t, [x[4] for x in w]), ("es listones fino", ["es", "listones", "fino"]))
        self.assertEqual((w[1][0], w[1][2]), (10.0, 85.0))
        for igual in ("a b c d e f g", "A B R T S M", "y a o e"):
            self.assertEqual(letras(igual)[0], igual)

    def test_la_tecla_no_engancha_el_punto_de_lista_de_la_otra_columna(self):
        out = pagina([(54, 100, 68, "(9)")], [(74, 100, 100, "ZZ/Y")], [(110, 100, 128, "(11)")], [(134, 100, 160, "ZY")],
                     dibujos=[(70, 99, 104, 111), (130, 99, 164, 111)])
        self.assertEqual(out, ["(9) ZZ/Y", "(11) ZY"])

    def test_un_numero_de_lista_con_su_palabra_no_salta_a_la_otra_columna(self):
        def linea(x0, x1, ws):
            return {"bbox": (x0, 100, x1, 110), "spans": [{"text": " ".join(w[1] for w in ws), "size": 10.0}],
                    "dir": (1, 0), "wmode": 0, "_lno": 0}
        def une(a, b, dibujos=()):
            blocks, words = [], []
            for n, ws in enumerate((a, b)):
                blocks.append({"type": 0, "number": n, "bbox": (ws[0][0], 100, ws[-1][2], 110),
                               "lines": [linea(ws[0][0], ws[-1][2], ws)]})
                words += [(x, 100, x1, 110, t, n, 0, k) for k, (x, t, x1) in enumerate(ws)]
            return len(M._reagrupar_odl(blocks, words, [("paragraph", (50, 99, 560, 111))], M._Dibujos(dibujos))[0])
        otra = [(407, "(11)", 426), (431, "Menú", 454)]
        self.assertEqual(une([(231, "(9)", 245), (248, "Canal", 278)], otra), 2)
        self.assertEqual(une([(231, "(9)", 245)], [(260, "Canal", 290), (293, "uno", 310)]), 1)
        # un icono en medio de la frase, tambien con OpenDataLoader
        frase = [(50, "Toque", 80), (83, "aqui", 105)], [(122, "durante", 160), (163, "un", 175)]
        self.assertEqual((une(*frase), une(*frase, dibujos=[(108, 100, 119, 110)])), (2, 1))

    def test_la_i_de_informacion_no_es_una_tecla(self):
        caja = [[(64, 100, 130, "Consejo")], [(54, 100, 58, "i")]]
        self.assertEqual(len(pagina(*caja, dibujos=[(51, 99, 61, 111)])), 2)

    def test_en_un_plano_lleno_de_trazos_no_se_buscan_iconos(self):
        frase = [[(54, 100, 120, "Mueva el pomo")], [(139, 100, 217, "a la derecha y")]]
        trazos = [(300 + k % 50, 400, 310 + k % 50, 410) for k in range(1100)]
        self.assertEqual(len(pagina(*frase, dibujos=[(124, 99, 133, 109)] + trazos)), 2)

    def test_la_frase_con_un_icono_en_su_centro_no_es_etiqueta_del_icono(self):
        frase = M.Rect(54, 100, 217, 110)
        texto = "Mueva el pomo a la derecha hasta el tope"
        self.assertFalse(K.holds_line(M.Rect(130, 99, 141, 110), frase, texto))
        self.assertFalse(K.holds_line(M.Rect(74, 99, 120, 111), M.Rect(54, 100, 118, 110), "(2) RADIO"))
        self.assertFalse(K.holds_line(M.Rect(110, 50, 270, 150), frase, texto))       # sobresale de un dibujo alto
        self.assertTrue(K.holds_line(M.Rect(40, 50, 230, 150), frase, texto))
        self.assertTrue(K.holds_line(M.Rect(110, 50, 170, 150), frase, "ZQ012345 ZQ012346 ZQ012347"))   # tres fotos seguidas
        self.assertTrue(K.holds_line(M.Rect(110, 50, 170, 150), frase, "Pomo de la tapa"))      # rotulo que sobresale

    def test_las_celdas_con_marco_no_son_teclas(self):
        celdas = [[(x + 4, 100, x + 34, t)] for x, t in ((100, "Rojo"), (140, "Verde"), (180, "Azul"))]
        self.assertEqual(len(pagina(*celdas, dibujos=[(x, 98, x + 38, 112) for x in (100, 140, 180)])), 3)


def bloque(x0, y0, x1, y1, texto, kind="text"):
    return {"kind": kind, "rect": M.Rect(x0, y0, x1, y1), "raw": texto, "md": [texto], "raws": [texto],
            "rects": [M.Rect(x0, y0, x1, y1)]}


class AvisoEntreRayas(unittest.TestCase):
    BLOQUES = [bloque(289, 347, 380, 361, "IMPORTANTE", "head"), bloque(92, 372, 566, 397, "Limpie el filtro soplando."),
               bloque(92, 404, 572, 429, "No moje la caja."), bloque(92, 460, 400, 472, "Cierre la tapa.")]

    def zonas(self, rayas, bloques=None):
        class P:
            rect = M.Rect(0, 0, 612, 792)
        return K.boxes_with_title(P, [{"rect": M.Rect(92, y, 577, y + 0.5), "items": [("l",)]} for y in rayas],
                                  bloques or self.BLOQUES)

    def test_el_aviso_llega_hasta_la_raya_de_cierre(self):
        z = self.zonas([342, 363, 440])
        self.assertEqual(len(z), 1)
        dentro = [b["raw"] for b in self.BLOQUES if K.in_box(b, [z[0]["rect"]])]
        self.assertEqual(dentro, ["IMPORTANTE", "Limpie el filtro soplando.", "No moje la caja."])

    def test_una_raya_en_trozos_pegados_es_una_raya(self):
        class P:
            rect = M.Rect(0, 0, 612, 792)
        d = [{"rect": M.Rect(a, y, b, y + 1), "items": [("c",)]} for y in (341, 362) for a, b in ((92, 128), (128, 541), (541, 577))]
        z = K.boxes_with_title(P, d + [{"rect": M.Rect(92, 440, 577, 440.3), "items": [("c",)]}], self.BLOQUES)
        self.assertEqual(len(z), 1)
        self.assertGreater(z[0]["rect"].y1, 429)

    def test_una_raya_de_lineas_sin_grosor_o_con_trozos_a_distinta_altura(self):
        class P:
            rect = M.Rect(0, 0, 612, 792)
        cierre = [{"rect": M.Rect(92, 440, 577, 440.3), "items": [("c",)]}]
        trozos = ((92, 128, 0), (128, 541, 0.2), (541, 577, 0))
        for alto in (0, 1):
            d = [{"rect": M.Rect(a, y + 0.4 + v, b, y + 0.4 + v + alto), "items": [("l",)]}
                 for y in (341, 362) for a, b, v in trozos] * 2       # y dibujada dos veces
            self.assertEqual(len(K.boxes_with_title(P, d + cierre, self.BLOQUES)), 1, alto)

    def test_si_dentro_hay_otro_titulo_la_raya_no_cierra_el_aviso(self):
        otro = self.BLOQUES[:2] + [bloque(92, 404, 300, 420, "Mantenimiento", "head"), self.BLOQUES[3]]
        self.assertEqual(self.zonas([342, 363, 480], otro), [])

    def test_la_raya_del_pie_de_pagina_no_cierra_el_aviso(self):
        self.assertEqual(self.zonas([342, 363, 760]), [])

    def test_la_palabra_cortada_sigue_en_el_recuadro_de_la_columna_siguiente(self):
        rojo = lambda *r: {"rect": M.Rect(*r), "fill": "rojo"}
        def une(segundo):
            bl = [bloque(60, 300, 200, 312, "ADVERTENCIA", "head"), bloque(60, 320, 200, 380, "Si la luz no se apaga, desco-"),
                  bloque(210, 100, 350, 120, "Otro texto."), bloque(210, 320, 350, 360, segundo)]
            return K.join_boxes(bl, [rojo(55, 295, 205, 385), rojo(207, 315, 355, 365)])[1]
        self.assertEqual(len(une("necte el cable.")), 1)
        self.assertEqual(len(une("Necesita otro cable.")), 2)

    def test_sin_raya_de_cierre_no_hay_recuadro(self):
        self.assertEqual(self.zonas([342, 363]), [])

    def test_la_raya_de_arriba_del_aviso_siguiente_no_es_el_cierre(self):
        otro = self.BLOQUES + [bloque(289, 505, 380, 519, "IMPORTANTE", "head"), bloque(92, 530, 500, 542, "Use guantes.")]
        self.assertEqual(self.zonas([342, 363, 500, 521], otro), [])


class CodigosDeFoto(unittest.TestCase):
    """Tres fotos en fila con su código y su texto debajo: OpenDataLoader lo da todo como un párrafo."""

    def test_los_codigos_de_tres_fotos_no_juntan_sus_columnas(self):
        bloques, palabras = [], []
        for n, (x, frase) in enumerate([(40, ("Abra la tapa del filtro", "antes de la limpieza.")),
                                        (217, ("Cierre la llave del agua", "con la mano derecha.")),
                                        (393, ("Guarde la caja en un", "lugar seco y fresco."))]):
            lineas = []
            for lno, (x0, y, x1, texto) in enumerate([(x + 120, 100, x + 162, f"FOTO0{n}1"),
                                                      (x, 112, x + 162, frase[0]), (x, 122, x + 150, frase[1])]):
                lineas.append({"bbox": (x0, y, x1, y + 10), "dir": (1, 0), "wmode": 0, "_lno": lno,
                               "spans": [{"text": texto, "font": "F", "size": 10.0, "flags": 0, "bbox": (x0, y, x1, y + 10)}]})
                ws = texto.split()
                paso = (x1 - x0) / len(ws)
                palabras += [(x0 + k * paso, y, x0 + (k + 1) * paso - 3, y + 10, w, n, lno, k) for k, w in enumerate(ws)]
            bloques.append({"type": 0, "number": n, "lines": lineas, "bbox": (x, 100, x + 162, 132)})
        # todo en un parrafo, o los codigos en el suyo y el texto de cada columna en otro
        for elems in ([(39, 99, 556, 133)], [(39, 99, 556, 111), (39, 111, 203, 133), (216, 111, 380, 133), (392, 111, 556, 133)]):
            out, _ = M._reagrupar_odl(copy.deepcopy(bloques), palabras, [("paragraph", e) for e in elems])
            self.assertEqual(len(out), 3, [["".join(s["text"] for s in l["spans"]) for l in b["lines"]] for b in out])

    def junta(self, filas):
        """Cada fila es una lista de trozos (x0, x1, texto), cada uno en su bloque; todo un mismo parrafo."""
        bloques, palabras = [], []
        for f, trozos in enumerate(filas):
            y = 100 + 12 * f
            for x0, x1, texto in trozos:
                n = len(bloques)
                caja = (x0, y, x1, y + 10)
                bloques.append({"type": 0, "number": n, "bbox": caja, "lines": [
                    {"bbox": caja, "dir": (1, 0), "wmode": 0, "_lno": 0,
                     "spans": [{"text": texto, "font": "F", "size": 10.0, "flags": 0, "bbox": caja}]}]})
                palabras.append((x0, y, x1, y + 10, texto, n, 0, 0))
        out, _ = M._reagrupar_odl(bloques, palabras, [("paragraph", (30, 99, 560, 101 + 12 * len(filas)))])
        return [" ".join("".join(s["text"] for s in l["spans"]).strip() for l in b["lines"]) for b in out]

    def test_el_indice_no_pierde_la_pagina_al_pasar_de_la_9_a_la_10(self):
        # los puntos llegan como otro trozo: todos los huecos de la fila son iguales
        out = self.junta([[(40, 90, "Limpieza"), (160, 230, "general"), (300, 305, "9")],
                          [(40, 90, "Guardado"), (157, 227, "general"), (294, 305, "10")]])
        self.assertIn("Limpieza general 9", " ".join(out).replace("  ", " "), out)

    def test_dos_lineas_seguidas_muy_estiradas_no_se_parten(self):
        out = self.junta([[(40, 70, "Pulse"), (140, 150, "el"), (220, 250, "timbre")],
                          [(40, 65, "hasta"), (128, 138, "que"), (201, 250, "conteste")]])
        self.assertEqual(" ".join(" ".join(out).split()), "Pulse el timbre hasta que conteste", out)


if __name__ == "__main__":
    unittest.main()
