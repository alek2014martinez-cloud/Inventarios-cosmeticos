"""
Ticket de venta e impresión. Va en la misma carpeta que inventario_cosmeticos.py.

Formas de imprimir:
  * "windows": impresora térmica instalada en Windows (normalmente por USB). Envía ESC/POS directo.
  * "serie":   impresora térmica Bluetooth (o USB-serie) que aparece como puerto COM. ESC/POS.
  * "hoja":    cualquier impresora normal; se abre en el navegador con el diálogo de impresión.
"""

import html
import sys
import textwrap
import time
import unicodedata
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENTAVO = Decimal("0.01")
MAXIMO = Decimal("999999.99")        # un código de barras escrito por error no pasa como precio
COLUMNAS = {"58": 32, "80": 48}      # ancho del papel en mm -> caracteres por línea


# ----------------------------------------------------------------------------
# Dinero
# ----------------------------------------------------------------------------
def leer_monto(texto):
    """'1,250.50', '1250.5' o '12,50' -> Decimal con 2 decimales. ValueError si no es válido."""
    t = str(texto).strip().replace(" ", "")
    if "," in t:
        entero, _, cola = t.rpartition(",")
        if "." not in t and t.count(",") == 1 and len(cola) in (1, 2):
            t = entero + "." + cola                   # coma decimal
        else:
            grupos = t.split(".")[0].split(",")       # comas de millares
            if not all(len(g) == 3 for g in grupos[1:]) or "," in t.partition(".")[2]:
                raise ValueError("Monto inválido: %s" % texto)
            t = t.replace(",", "")
    try:
        v = Decimal(t)
    except InvalidOperation:
        raise ValueError("Monto inválido: %s" % texto)
    if not v.is_finite() or v < 0 or v > MAXIMO or v != v.quantize(CENTAVO):
        raise ValueError("Monto inválido: %s" % texto)
    return v.quantize(CENTAVO)


def dinero(valor, moneda):
    return "%s%s" % (moneda, format(valor, ",.2f"))


def totales(items, descuento=Decimal(0), iva_pct=Decimal(0), incluido=False):
    """items: (codigo, descripcion, cantidad, precio). Devuelve subtotal, iva y total.
    incluido=True: los precios ya traen el IVA (se muestra, pero no se suma)."""
    subtotal = sum((precio * cant for _c, _d, cant, precio in items), Decimal("0.00"))
    base = max(subtotal - descuento, Decimal("0.00"))
    if iva_pct and incluido:
        iva = (base - base / (1 + iva_pct / 100)).quantize(CENTAVO, ROUND_HALF_UP)
        return {"subtotal": subtotal, "iva": iva, "total": base}
    iva = (base * iva_pct / 100).quantize(CENTAVO, ROUND_HALF_UP)
    return {"subtotal": subtotal, "iva": iva, "total": base + iva}


# ----------------------------------------------------------------------------
# Contenido del ticket: lista de (texto, estilo)
# ----------------------------------------------------------------------------
def _partir(texto, ancho):
    return textwrap.wrap(texto, ancho) or [""]


def _lados(izq, der, ancho):
    """Texto a la izquierda y monto a la derecha; si no caben, el monto baja de línea."""
    if len(izq) + len(der) + 1 <= ancho:
        return [izq + " " * (ancho - len(izq) - len(der)) + der]
    return _partir(izq, ancho) + [der.rjust(ancho)]


def lineas_ticket(negocio, venta, ancho):
    L = []

    def poner(texto, estilo=""):
        L.append((texto, estilo))

    def centrado(texto, estilo=""):
        for parte in _partir(texto, ancho):
            poner(parte.center(ancho).rstrip(), estilo)

    def par(izq, der, estilo=""):
        for parte in _lados(izq, der, ancho):
            poner(parte, estilo)

    m = venta["moneda"]
    incluido = venta.get("iva_incluido", False)
    centrado(negocio["nombre"], "titulo")
    if negocio.get("ruc"):
        centrado("RUC: " + negocio["ruc"])
    if negocio.get("telefono"):
        centrado("Tel: " + negocio["telefono"])
    if negocio.get("direccion"):
        centrado(negocio["direccion"])
    poner("=" * ancho)
    centrado("FACTURA DE VENTA", "negrita")
    if venta.get("anulada"):
        centrado("*** ANULADA ***", "negrita")
    poner("Factura No. %s" % venta["numero"], "negrita")
    fecha = "/".join(reversed(venta["fecha"].split("-")))
    par("Fecha: " + fecha, venta.get("hora", ""))
    for parte in _partir("Cliente: " + (venta.get("cliente") or "Consumidor final"), ancho):
        poner(parte)
    if venta.get("vendedor"):
        for parte in _partir("Atendido por: " + venta["vendedor"], ancho):
            poner(parte)
    poner("-" * ancho)
    for codigo, desc, cant, precio in venta["items"]:
        for parte in _partir(desc, ancho):
            poner(parte)
        poner(("Cod: " + codigo)[:ancho])
        par("  %d x %s" % (cant, dinero(precio, m)), dinero(precio * cant, m))
    poner("-" * ancho)
    poner("Artículos: %d" % sum(i[2] for i in venta["items"]))
    t = totales(venta["items"], venta["descuento"], venta["iva_pct"], incluido)
    par("Subtotal", dinero(t["subtotal"], m))
    if venta["descuento"]:
        par("Descuento", "-" + dinero(venta["descuento"], m))
    if venta["iva_pct"]:
        par("IVA (%s%%)%s" % (format(venta["iva_pct"].normalize(), "f"), " incl." if incluido else ""),
            dinero(t["iva"], m))
    par("TOTAL", dinero(t["total"], m), "total")
    poner("-" * ancho)
    if venta.get("forma_pago"):
        par("Forma de pago", venta["forma_pago"])
    if venta.get("referencia"):
        for parte in _partir("Referencia: " + venta["referencia"], ancho):
            poner(parte)
    if venta.get("recibido") is not None:
        par("Recibido", dinero(venta["recibido"], m))
        par("Cambio", dinero(venta["recibido"] - t["total"], m))
    if venta.get("notas"):
        for parte in _partir("Notas: " + venta["notas"], ancho):
            poner(parte)
    poner("")
    if venta.get("gracias"):
        centrado(venta["gracias"], "negrita")
    if negocio.get("pie"):
        centrado(negocio["pie"])
    return L


def texto_plano(lineas):
    return "\n".join(t for t, _e in lineas)


def ancho_hoja_html(lineas, ancho, numero):
    """HTML para impresoras normales: conserva la forma del ticket."""
    cuerpo = "\n".join(
        "<b>%s</b>" % html.escape(t) if estilo else html.escape(t) for t, estilo in lineas)
    return ("<!DOCTYPE html><html lang='es'><head><meta charset='utf-8'><title>Factura %s</title>"
            "<style>@page{margin:8mm}body{margin:0}"
            "pre{font:12px/1.35 Consolas,'Courier New',monospace;width:%dch;margin:0 auto}"
            "</style></head><body><pre>%s</pre>"
            "<script>window.onload=function(){window.print();}</script></body></html>"
            % (html.escape(numero), ancho, cuerpo))


# ----------------------------------------------------------------------------
# ESC/POS
# ----------------------------------------------------------------------------
def _codificar(texto, acentos):
    texto = texto.replace("€", "EUR").replace("…", "...").replace("−", "-")
    if not acentos:
        texto = texto.replace("¡", "").replace("¿", "")
        texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    return texto.encode("cp850", "replace")


def escpos(lineas, acentos=True):
    d = bytearray(b"\x1b@")                 # reiniciar
    d += b"\x1c."                           # salir del modo chino (muchas térmicas genéricas)
    d += b"\x1bt\x02"                       # tabla de caracteres PC850
    for texto, estilo in lineas:
        negrita = bool(estilo)
        alto = estilo in ("titulo", "total")
        d += b"\x1bE" + (b"\x01" if negrita else b"\x00")
        d += b"\x1d!" + (b"\x01" if alto else b"\x00")
        d += _codificar(texto, acentos) + b"\n"
    d += b"\x1bE\x00\x1d!\x00"
    d += b"\n\n\n\n"                        # avanzar para poder arrancar el papel
    d += b"\x1dV\x42\x00"                   # corte (se ignora si no tiene cortador)
    return bytes(d)


# ----------------------------------------------------------------------------
# Envío a la impresora
# ----------------------------------------------------------------------------
def impresoras_windows():
    """Nombres de las impresoras instaladas en Windows (lista vacía en otros sistemas)."""
    if not sys.platform.startswith("win"):
        return []
    import ctypes
    from ctypes import wintypes

    class Info4(ctypes.Structure):
        _fields_ = [("nombre", wintypes.LPWSTR), ("servidor", wintypes.LPWSTR),
                    ("atributos", wintypes.DWORD)]

    spool = ctypes.WinDLL("winspool.drv", use_last_error=True)
    necesarios, cuantas = wintypes.DWORD(0), wintypes.DWORD(0)
    banderas = 0x2 | 0x4                    # locales y conectadas
    spool.EnumPrintersW(banderas, None, 4, None, 0,
                        ctypes.byref(necesarios), ctypes.byref(cuantas))
    if not necesarios.value:
        return []
    buf = ctypes.create_string_buffer(necesarios.value)
    if not spool.EnumPrintersW(banderas, None, 4, buf, necesarios,
                               ctypes.byref(necesarios), ctypes.byref(cuantas)):
        return []
    filas = ctypes.cast(buf, ctypes.POINTER(Info4))
    return [filas[i].nombre for i in range(cuantas.value)]


def enviar_windows(nombre, datos):
    """Manda bytes sin procesar (RAW) a una impresora instalada en Windows."""
    if not sys.platform.startswith("win"):
        raise OSError("La impresión USB directa solo funciona en Windows.")
    import ctypes
    from ctypes import wintypes

    class DocInfo(ctypes.Structure):
        _fields_ = [("nombre", wintypes.LPWSTR), ("salida", wintypes.LPWSTR),
                    ("tipo", wintypes.LPWSTR)]

    spool = ctypes.WinDLL("winspool.drv", use_last_error=True)
    spool.OpenPrinterW.argtypes = [wintypes.LPWSTR, ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p]
    spool.StartDocPrinterW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(DocInfo)]
    spool.WritePrinter.argtypes = [wintypes.HANDLE, ctypes.c_char_p, wintypes.DWORD,
                                   ctypes.POINTER(wintypes.DWORD)]
    for funcion in (spool.StartPagePrinter, spool.EndPagePrinter,
                    spool.EndDocPrinter, spool.ClosePrinter):
        funcion.argtypes = [wintypes.HANDLE]

    def comprobar(ok):
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())

    h = wintypes.HANDLE()
    comprobar(spool.OpenPrinterW(nombre, ctypes.byref(h), None))
    try:
        comprobar(spool.StartDocPrinterW(h, 1, ctypes.byref(DocInfo("Factura", None, "RAW"))))
        try:
            comprobar(spool.StartPagePrinter(h))
            escritos = wintypes.DWORD(0)
            comprobar(spool.WritePrinter(h, datos, len(datos), ctypes.byref(escritos)))
            if escritos.value != len(datos):
                raise OSError("La impresora no recibió el ticket completo.")
            spool.EndPagePrinter(h)
        finally:
            spool.EndDocPrinter(h)
    finally:
        spool.ClosePrinter(h)


def enviar_serie(puerto, baudios, datos):
    """Impresora Bluetooth (o USB-serie) en un puerto COM. Requiere pyserial."""
    import serial
    with serial.serial_for_url(puerto, baudrate=baudios, timeout=2, write_timeout=15) as s:
        for i in range(0, len(datos), 256):          # en trozos: el búfer BT es pequeño
            s.write(datos[i:i + 256])
            time.sleep(0.03)
        s.flush()
        time.sleep(0.5)                              # no cerrar antes de que termine de salir
