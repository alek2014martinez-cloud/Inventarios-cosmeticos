# -*- coding: utf-8 -*-
"""
Configuración y generación de comandos para stickers: TSPL, CPCL y ESC/POS.
Python puro (sin Kivy ni Android): se puede probar en la PC.
"""
import json
import os
import unicodedata

ARCHIVO_CONFIG = "impresora_stickers.json"
MAX_COPIAS = 100

LENGUAJES = ("TSPL", "CPCL", "ESCPOS")
CONEXIONES = ("SPP", "BLE")
SENSORES = ("GAP", "MARCA", "CONTINUO")
CODIFICACIONES = ("ASCII", "LATIN")
AVANCES = ("LINEAS", "ETIQUETA")

CONFIG_DEFECTO = {
    "lenguaje": "TSPL",
    "conexion": "SPP",
    "ancho_mm": 40.0,
    "alto_mm": 30.0,
    "gap_mm": 2.0,
    "sensor": "GAP",
    "dpi": 203,
    "offset_x_mm": 0.0,
    "offset_y_mm": 0.0,
    "densidad": 8,           # solo TSPL (0-15)
    "direccion": 1,          # solo TSPL (0 o 1: gira 180°)
    "codificacion": "ASCII",
    "papel_mm": 58,          # solo ESC/POS (58 u 80)
    "avance": "LINEAS",      # solo ESC/POS
    "lineas_avance": 3,      # solo ESC/POS
    "mac": "",
    "nombre_impresora": "",
}

# Son puntos de partida: el mismo fabricante vende modelos con lenguajes distintos.
PERFILES = {
    "Etiquetadora TSPL 40x30 (Xprinter, Rongta, Munbyn y compatibles)": {
        "lenguaje": "TSPL", "ancho_mm": 40.0, "alto_mm": 30.0, "gap_mm": 2.0,
        "sensor": "GAP"},
    "Etiquetadora TSPL 58x40 (rollo 60-80 mm)": {
        "lenguaje": "TSPL", "ancho_mm": 58.0, "alto_mm": 40.0, "gap_mm": 2.0,
        "sensor": "GAP"},
    "Mini 58 mm ESC/POS (genérica, ZJ/Zjiang, Goojprt)": {
        "lenguaje": "ESCPOS", "papel_mm": 58, "ancho_mm": 48.0, "alto_mm": 30.0,
        "avance": "LINEAS", "sensor": "CONTINUO"},
    "80 mm ESC/POS (genérica, ZJ/Zjiang, Rongta)": {
        "lenguaje": "ESCPOS", "papel_mm": 80, "ancho_mm": 72.0, "alto_mm": 40.0,
        "avance": "LINEAS", "sensor": "CONTINUO"},
    "Portátil CPCL 40x30 (Zebra y compatibles)": {
        "lenguaje": "CPCL", "ancho_mm": 40.0, "alto_mm": 30.0, "gap_mm": 2.0,
        "sensor": "GAP"},
}


# ---------------------------------------------------------------- Configuración
def validar_config(cfg):
    """Devuelve una copia saneada. Los valores inválidos vuelven al valor por defecto."""
    origen = cfg if isinstance(cfg, dict) else {}
    c = dict(CONFIG_DEFECTO)
    c.update({k: v for k, v in origen.items() if k in CONFIG_DEFECTO})

    for clave, opciones in (("lenguaje", LENGUAJES), ("conexion", CONEXIONES),
                            ("sensor", SENSORES), ("codificacion", CODIFICACIONES),
                            ("avance", AVANCES), ("dpi", (203, 300)),
                            ("papel_mm", (58, 80)), ("direccion", (0, 1))):
        if c[clave] not in opciones:
            c[clave] = CONFIG_DEFECTO[clave]

    rangos = {"ancho_mm": (20, 110), "alto_mm": (15, 150), "gap_mm": (0, 10),
              "offset_x_mm": (-20, 40), "offset_y_mm": (-10, 20),
              "densidad": (0, 15), "lineas_avance": (0, 15)}
    for clave, (minimo, maximo) in rangos.items():
        try:
            valor = float(str(c[clave]).replace(",", "."))
            if not minimo <= valor <= maximo:
                raise ValueError
        except (TypeError, ValueError):
            valor = CONFIG_DEFECTO[clave]
        entero = clave in ("densidad", "lineas_avance")
        c[clave] = int(valor) if entero else float(valor)

    c["mac"] = str(c["mac"] or "")
    c["nombre_impresora"] = str(c["nombre_impresora"] or "")
    return c


def cargar_config(carpeta):
    try:
        with open(os.path.join(carpeta, ARCHIVO_CONFIG), encoding="utf-8") as f:
            return validar_config(json.load(f))
    except (OSError, ValueError):
        return dict(CONFIG_DEFECTO)


def guardar_config(carpeta, cfg):
    ruta = os.path.join(carpeta, ARCHIVO_CONFIG)
    with open(ruta + ".tmp", "w", encoding="utf-8") as f:
        json.dump(validar_config(cfg), f, ensure_ascii=False, indent=2)
    os.replace(ruta + ".tmp", ruta)


# ---------------------------------------------------------------- Texto
def limpiar_texto(texto, codificacion="ASCII"):
    """Quita saltos y caracteres de control (evita inyectar comandos a la impresora)."""
    t = "".join(" " if unicodedata.category(ch).startswith("C") else ch
                for ch in str(texto or ""))
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    t = t.replace("–", "-").replace("—", "-").replace("·", "-")
    if codificacion == "ASCII":
        t = unicodedata.normalize("NFKD", t)
        t = "".join(ch for ch in t if not unicodedata.combining(ch))
        t = t.encode("ascii", "replace").decode("ascii")
    else:
        t = unicodedata.normalize("NFC", t)
    return " ".join(t.split())


def partir_lineas(texto, ancho, max_lineas):
    """Ajuste por palabras; lo que no cabe se corta y termina en '.'."""
    if ancho < 1 or max_lineas < 1:
        return []
    lineas, actual = [], ""
    for palabra in texto.split():
        candidata = f"{actual} {palabra}".strip()
        if len(candidata) <= ancho:
            actual = candidata
            continue
        if actual:
            lineas.append(actual)
        while len(palabra) > ancho:
            lineas.append(palabra[:ancho])
            palabra = palabra[ancho:]
        actual = palabra
    if actual:
        lineas.append(actual)
    if len(lineas) > max_lineas:
        lineas = lineas[:max_lineas]
        lineas[-1] = lineas[-1][:ancho - 1].rstrip() + "."
    return lineas


# ---------------------------------------------------------------- Código de barras
def _digito_control_valido(codigo):
    """Valida el dígito de control de EAN-13 / UPC-A."""
    digitos = [int(x) for x in codigo]
    suma = sum(d * (3 if i % 2 == 0 else 1)
               for i, d in enumerate(reversed(digitos[:-1])))
    return (10 - suma % 10) % 10 == digitos[-1]


def analizar_codigo(codigo):
    """Devuelve (tipo, datos, módulos). tipo: EAN13, UPCA o 128."""
    c = str(codigo or "").strip()
    if not c:
        raise ValueError("El producto no tiene código de barras.")
    if any(not 32 <= ord(ch) <= 126 for ch in c) or '"' in c:
        raise ValueError("El código tiene caracteres que no se pueden imprimir en barras "
                         "(acentos, comillas o símbolos especiales).")
    solo_digitos = c.isdigit()
    # En EAN-13 y UPC-A se envía sin el último dígito: la impresora lo calcula.
    if solo_digitos and len(c) == 13 and _digito_control_valido(c):
        return "EAN13", c[:12], 95
    if solo_digitos and len(c) == 12 and _digito_control_valido(c):
        return "UPCA", c[:11], 95
    if solo_digitos and len(c) % 2 == 0:
        simbolos = len(c) // 2          # Code 128 subconjunto C
    else:
        simbolos = len(c)               # Peor caso: subconjunto B
    return "128", c, 11 * (simbolos + 2) + 13


def _ancho_barra(modulos, ancho_puntos, minimo, maximo):
    """Grosor de la barra fina, dejando margen blanco (10 módulos por lado)."""
    for n in range(maximo, minimo - 1, -1):
        if (modulos + 20) * n <= ancho_puntos:
            return n
    raise ValueError("El código de barras no cabe en el ancho de la etiqueta. "
                     "Usa una etiqueta más ancha o un código más corto.")


# ---------------------------------------------------------------- Diseño (TSPL / CPCL)
_FUENTES_TSPL = {"1": (8, 12), "2": (12, 20), "3": (16, 24), "4": (24, 32)}


def disenar(prod, cfg):
    """
    Calcula posiciones en puntos. prod: dict con nombre, tono, precio (texto) y codigo.
    Devuelve (ancho, alto, textos, barras).
    """
    ppmm = 8 if cfg["dpi"] == 203 else 12
    ancho = int(round(cfg["ancho_mm"] * ppmm))
    alto = int(round(cfg["alto_mm"] * ppmm))
    margen = ppmm
    util_w, util_h = ancho - 2 * margen, alto - 2 * margen
    cod = "ASCII" if cfg["lenguaje"] == "CPCL" else cfg["codificacion"]

    nombre = limpiar_texto(prod.get("nombre"), cod)
    tono = limpiar_texto(prod.get("tono"), cod)
    precio = limpiar_texto(prod.get("precio"), cod)
    tipo, datos, modulos = analizar_codigo(prod.get("codigo"))
    fino = _ancho_barra(modulos, ancho, 1, 3 if cfg["dpi"] == 203 else 4)

    if cfg["lenguaje"] == "CPCL":
        chica = ("1", 12, 24)                       # (magnificación, ancho, alto)
        mag = 2 if util_h >= 180 and len(precio) * 24 <= util_w else 1
        grande = (str(mag), 12 * mag, 24 * mag)
    else:
        f = "2" if util_w >= 280 else "1"
        chica = (f,) + _FUENTES_TSPL[f]
        opciones = ["4", "3", "2", "1"] if util_h >= 200 else ["3", "2", "1"]
        f = next((o for o in opciones if len(precio) * _FUENTES_TSPL[o][0] <= util_w), "1")
        grande = (f,) + _FUENTES_TSPL[f]

    sep, alto_legible, min_barras = 4, 26, 32
    linea = chica[2] + sep
    fijo = linea + grande[2] + sep + min_barras + alto_legible
    if fijo > util_h:
        raise ValueError("La etiqueta es muy baja para estos datos. Aumenta el alto.")
    libre = util_h - fijo
    con_tono = bool(tono) and libre >= linea
    if con_tono:
        libre -= linea
    por_linea = util_w // chica[1]
    max_nombre = 2 if libre >= linea else 1
    lineas_nombre = partir_lineas(nombre, por_linea, max_nombre)
    if len(lineas_nombre) == 2:
        libre -= linea
    alto_barras = min(min_barras + libre, 12 * ppmm)

    dx = int(round(cfg["offset_x_mm"] * ppmm))
    dy = int(round(cfg["offset_y_mm"] * ppmm))
    textos = []
    y = margen

    def agregar(texto, fuente, y_pos):
        x = margen + max(0, (util_w - len(texto) * fuente[1]) // 2)
        textos.append({"x": max(0, x + dx), "y": max(0, y_pos + dy), "fuente": fuente[0],
                       "w": len(texto) * fuente[1], "h": fuente[2], "texto": texto})

    for t in lineas_nombre:
        agregar(t, chica, y)
        y += linea
    if con_tono:
        agregar(partir_lineas(tono, por_linea, 1)[0], chica, y)
        y += linea
    if precio:
        agregar(precio[:util_w // grande[1]], grande, y)
    y += grande[2] + sep

    barras = {"x": max(0, (ancho - modulos * fino) // 2 + dx), "y": max(0, y + dy),
              "tipo": tipo, "datos": datos, "fino": fino, "alto": alto_barras,
              "w": modulos * fino, "alto_total": alto_barras + alto_legible}
    return ancho, alto, textos, barras


def _num(v):
    return f"{v:g}"


def generar_tspl(prod, cfg, copias):
    _, _, textos, b = disenar(prod, cfg)
    cab = [f"SIZE {_num(cfg['ancho_mm'])} mm,{_num(cfg['alto_mm'])} mm"]
    if cfg["sensor"] == "MARCA":
        cab.append(f"BLINE {_num(cfg['gap_mm'])} mm,0 mm")
    elif cfg["sensor"] == "CONTINUO":
        cab.append("GAP 0 mm,0 mm")
    else:
        cab.append(f"GAP {_num(cfg['gap_mm'])} mm,0 mm")
    cab += [f"DIRECTION {cfg['direccion']}", f"DENSITY {cfg['densidad']}"]
    if cfg["codificacion"] == "LATIN":
        cab.append("CODEPAGE 1252")
    cab.append("CLS")
    for t in textos:
        contenido = t["texto"].replace('"', "'")
        cab.append(f'TEXT {t["x"]},{t["y"]},"{t["fuente"]}",0,1,1,"{contenido}"')
    cab.append(f'BARCODE {b["x"]},{b["y"]},"{b["tipo"]}",{b["alto"]},1,0,'
               f'{b["fino"]},{b["fino"]},"{b["datos"]}"')
    cab.append(f"PRINT 1,{copias}")
    codec = "cp1252" if cfg["codificacion"] == "LATIN" else "ascii"
    return ("\r\n".join(cab) + "\r\n").encode(codec, "replace")


def generar_cpcl(prod, cfg, copias):
    ancho, alto, textos, b = disenar(prod, cfg)
    dpi = 200 if cfg["dpi"] == 203 else 300
    out = [f"! 0 {dpi} {dpi} {alto} {copias}", f"PAGE-WIDTH {ancho}"]
    if cfg["sensor"] == "GAP":
        out.append("GAP-SENSE")
    elif cfg["sensor"] == "MARCA":
        out.append("BAR-SENSE")
    mag_actual = "1"
    for t in textos:
        if t["fuente"] != mag_actual:
            mag_actual = t["fuente"]
            out.append(f"SETMAG {mag_actual} {mag_actual}")
        out.append(f"TEXT 7 0 {t['x']} {t['y']} {t['texto']}")
    out.append("SETMAG 0 0")
    out.append("BARCODE-TEXT 7 0 2")
    out.append(f"BARCODE {b['tipo']} {b['fino']} 1 {b['alto']} {b['x']} {b['y']} {b['datos']}")
    out.append("BARCODE-TEXT OFF")
    if cfg["sensor"] != "CONTINUO":
        out.append("FORM")
    out.append("PRINT")
    return ("\r\n".join(out) + "\r\n").encode("ascii", "replace")


def generar_escpos(prod, cfg, copias):
    """Para impresoras de recibos / mini: texto centrado, sin posiciones absolutas."""
    ancho = 384 if cfg["papel_mm"] == 58 else 576
    columnas = ancho // 12
    cod = cfg["codificacion"]
    codec = "cp850" if cod == "LATIN" else "ascii"
    tipo, datos, modulos = analizar_codigo(prod.get("codigo"))
    fino = _ancho_barra(modulos, ancho, 2, 3)     # ESC/POS no admite grosor 1

    if tipo == "128":
        if datos.isdigit() and len(datos) % 2 == 0:
            carga = b"{C" + bytes(int(datos[i:i + 2]) for i in range(0, len(datos), 2))
        else:
            carga = b"{B" + datos.replace("{", "{{").encode("ascii")
        m = 73
    else:
        carga = datos.encode("ascii")
        m = 67 if tipo == "EAN13" else 65
    alto_barras = int(max(40, min(90, cfg["alto_mm"] * 8 - 150)))

    def texto(t):
        return t.encode(codec, "replace") + b"\n"

    uno = bytearray()
    uno += b"\x1b\x40"                       # inicializar
    uno += b"\x1c\x2e"                       # salir del modo de caracteres chinos
    if cod == "LATIN":
        uno += b"\x1b\x74\x02"               # página de códigos PC850
    uno += b"\x1b\x61\x01"                   # centrar
    uno += b"\x1b\x45\x01"                   # negrita
    for t in partir_lineas(limpiar_texto(prod.get("nombre"), cod), columnas, 2):
        uno += texto(t)
    uno += b"\x1b\x45\x00"
    for t in partir_lineas(limpiar_texto(prod.get("tono"), cod), columnas, 1):
        uno += texto(t)
    precio = limpiar_texto(prod.get("precio"), cod)
    if precio:
        doble = len(precio) <= columnas // 2
        uno += b"\x1d\x21" + (b"\x11" if doble else b"\x01")
        uno += texto(precio[:columnas])
        uno += b"\x1d\x21\x00"
    uno += b"\x1d\x68" + bytes([alto_barras])    # alto de barras
    uno += b"\x1d\x77" + bytes([fino])           # grosor
    uno += b"\x1d\x48\x02"                       # número debajo
    uno += b"\x1d\x6b" + bytes([m, len(carga)]) + carga
    uno += b"\n"
    if cfg["avance"] == "ETIQUETA":
        uno += b"\x1d\x0c"                       # saltar a la siguiente etiqueta
    elif cfg["lineas_avance"]:
        uno += b"\x1b\x64" + bytes([cfg["lineas_avance"]])
    uno += b"\x1b\x61\x00"
    return bytes(uno) * copias


def generar(prod, cfg, copias=1):
    """Punto de entrada: devuelve los bytes a enviar a la impresora."""
    try:
        copias = int(copias)
    except (TypeError, ValueError):
        raise ValueError("La cantidad de copias debe ser un número entero.")
    if not 1 <= copias <= MAX_COPIAS:
        raise ValueError(f"Las copias deben estar entre 1 y {MAX_COPIAS}.")
    cfg = validar_config(cfg)
    funcion = {"TSPL": generar_tspl, "CPCL": generar_cpcl,
               "ESCPOS": generar_escpos}[cfg["lenguaje"]]
    return funcion(prod, cfg, copias)
