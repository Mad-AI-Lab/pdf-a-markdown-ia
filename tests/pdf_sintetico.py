"""Genera PDFs minimos para los tests, sin dependencias: texto (Helvetica), rectangulos y
poligonos rellenos e imagenes RGB. Coordenadas con origen arriba-izquierda, en puntos."""
from __future__ import annotations

from pathlib import Path


def _esc(s: str) -> bytes:
    b = s.encode("cp1252")                       # WinAnsiEncoding: • = 0x95, ’ = 0x92
    return b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _rgb(c):
    return " ".join(f"{v:.3f}" for v in c).encode()


class Pagina:
    def __init__(self, ancho=595, alto=842, giro=0):
        """`ancho` y `alto` son los de la pagina tal como se ve. `giro=90`: la pagina se guarda en
        vertical con /Rotate 90 y el texto girado, como muchos manuales apaisados."""
        self.ancho, self.alto, self.giro = ancho, alto, giro
        self.ops: list[bytes] = []
        self.imagenes: list[tuple[int, int, bytes]] = []
        self.grupos: list[tuple[float, float, float, float, int]] = []

    def texto(self, x, base, s, size=10, negrita=False, tw=0.0, color=(0, 0, 0)):
        """`base` = linea base medida desde arriba. `tw` = espacio extra entre palabras
        (operador Tw), como el texto justificado. Solo `texto` admite paginas giradas."""
        f = b"/F2" if negrita else b"/F1"
        tm = b"0 1 -1 0 %g %g" % (base, x) if self.giro == 90 else b"1 0 0 1 %g %g" % (x, self.alto - base)
        self.ops.append(b"BT " + _rgb(color) + b" rg " + f + b" %g Tf %g Tw " % (size, tw) + tm
                        + b" Tm (" + _esc(s) + b") Tj ET")

    def texto_crudo(self, x, base, codigos: bytes, size=10, fuente=b"/F1"):
        """Texto con los codigos de letra tal cual (sin pasar por cp1252): para probar codigos que
        la codificacion no define. `fuente=b"/F3"`: Helvetica con un glifo de nombre desconocido
        en el codigo 129."""
        tm = b"0 1 -1 0 %g %g" % (base, x) if self.giro == 90 else b"1 0 0 1 %g %g" % (x, self.alto - base)
        self.ops.append(b"BT 0 0 0 rg " + fuente + b" %g Tf " % size + tm + b" Tm (" + codigos + b") Tj ET")

    def rect(self, x, y, w, h, color):
        self.ops.append(_rgb(color) + b" rg %g %g %g %g re f" % (x, self.alto - y - h, w, h))

    def poligono(self, puntos, color):
        p = [(x, self.alto - y) for x, y in puntos]
        path = b"%g %g m " % p[0] + b" ".join(b"%g %g l" % q for q in p[1:]) + b" h f"
        self.ops.append(_rgb(color) + b" rg " + path)

    def trazos(self, n, largo=1.0, paso_x=2.9, paso_y=8.0, margen=10):
        """`n` trazos rectos cortos en rejilla, como las lineas de un plano dibujado con CAD."""
        cols = max(1, int((self.ancho - 2 * margen) // paso_x))
        partes = [b"0 0 0 RG 0.2 w"]
        for k in range(n):
            x = margen + (k % cols) * paso_x
            y = self.alto - (margen + (k // cols) * paso_y)
            partes.append(b"%g %g m %g %g l S" % (x, y, x + largo, y))
        self.ops.append(b"\n".join(partes))

    def imagen(self, x, y, w, h, ancho_px, alto_px, pixeles_rgb: bytes):
        self.imagenes.append((ancho_px, alto_px, pixeles_rgb))
        n = len(self.imagenes)
        self.ops.append(b"q %g 0 0 %g %g %g cm /Im%d Do Q" % (w, h, x, self.alto - y - h, n))


    def imagen_en_grupo(self, x, y, escala, dx, dy, lado, ancho_px, alto_px, pixeles_rgb: bytes):
        """Imagen dentro de un grupo (form XObject) movido a (x, y) y ampliado `escala` veces;
        dentro del grupo la imagen esta en (dx, dy) y mide `lado`. Asi vienen algunos QR."""
        self.imagenes.append((ancho_px, alto_px, pixeles_rgb))
        n_img = len(self.imagenes)
        self.grupos.append((escala, dx, dy, lado, n_img))
        alto_grupo = (dy + lado) * escala
        self.ops.append(b"q 1 0 0 1 %g %g cm /Fm%d Do Q" % (x, self.alto - y - alto_grupo, len(self.grupos)))


def triangulo_px(lado, color, fondo=(255, 255, 255)):
    """Imagen RGB cuadrada con un triangulo relleno (icono de aviso)."""
    out = bytearray()
    for j in range(lado):
        for i in range(lado):
            dentro = abs(i - lado / 2) <= j / 2
            out += bytes(color if dentro else fondo)
    return bytes(out)


def guardar(paginas: list[Pagina], ruta: Path) -> Path:
    objs: list[bytes] = []

    def nuevo(contenido: bytes) -> int:
        objs.append(contenido)
        return len(objs)

    f1 = nuevo(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    f2 = nuevo(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    f3 = nuevo(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
               b"/Encoding << /Type /Encoding /BaseEncoding /WinAnsiEncoding /Differences [129 /glifoRaro] >> >>")
    raiz = nuevo(b"")            # catalogo y arbol de paginas: se rellenan al final
    arbol = nuevo(b"")
    kids = []
    for pg in paginas:
        xobj = b""
        ids = {}
        for k, (w, h, px) in enumerate(pg.imagenes, start=1):
            io = nuevo(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB "
                       b"/BitsPerComponent 8 /Length %d >>\nstream\n" % (w, h, len(px)) + px + b"\nendstream")
            xobj += b"/Im%d %d 0 R " % (k, io)
            ids[k] = io
        for k, (esc, dx, dy, lado, n_img) in enumerate(pg.grupos, start=1):
            dentro = b"q %g 0 0 %g %g %g cm /Im%d Do Q" % (lado, lado, dx, dy, n_img)
            fm = nuevo(b"<< /Type /XObject /Subtype /Form /BBox [0 0 %g %g] /Matrix [%g 0 0 %g 0 0] "
                       b"/Resources << /XObject << /Im%d %d 0 R >> >> /Length %d >>\nstream\n"
                       % (dx + lado, dy + lado, esc, esc, n_img, ids[n_img], len(dentro))
                       + dentro + b"\nendstream")
            xobj += b"/Fm%d %d 0 R " % (k, fm)
        flujo = b"\n".join(pg.ops)
        c = nuevo(b"<< /Length %d >>\nstream\n" % len(flujo) + flujo + b"\nendstream")
        recursos = b"<< /Font << /F1 %d 0 R /F2 %d 0 R /F3 %d 0 R >>" % (f1, f2, f3)
        if xobj:
            recursos += b" /XObject << " + xobj + b">>"
        recursos += b" >>"
        caja = (pg.alto, pg.ancho) if pg.giro == 90 else (pg.ancho, pg.alto)
        giro = b" /Rotate 90" if pg.giro == 90 else b""
        kids.append(nuevo(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %g %g]" % ((arbol,) + caja)
                          + giro + b" /Resources " + recursos + b" /Contents %d 0 R >>" % c))
    objs[raiz - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % arbol
    objs[arbol - 1] = (b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids)
                       + b"] /Count %d >>" % len(kids))
    data = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, o in enumerate(objs, start=1):
        offsets.append(len(data))
        data += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(data)
    data += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    data += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    data += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, raiz, xref)
    ruta = Path(ruta)
    ruta.write_bytes(bytes(data))
    return ruta
