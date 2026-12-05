# -*- coding: utf-8 -*-
"""
Control de Inventario de COSMÉTICOS - versión ANDROID (Kivy)
- Interfaz táctil con Kivy
- Base de datos: sqlite3 (se guarda en la carpeta privada de la app)
- Botones + / - junto a cada producto: un toque suma o resta 1 al stock
- Escáner por emulación de teclado (lector Bluetooth/USB) o escribiendo el código
- Precio de costo, precio público y ganancia total del inventario

- Facturas: carrito, descuento de stock automático e impresión (diálogo de Android)

Estilo y funciones tomados de inventario_pro.exe / inventario_cosmeticos.exe:
- Paleta ciruela/rosa, encabezado con logo y barra de pestañas
- Facturas de COMPRA (entrada) y VENTA (salida): número, fecha, notas, forma de pago,
  descuento, IVA, recibido/cambio, historial, vista previa y anulación (revierte stock)
- Filtros del inventario (por vencer, vencidos, sin stock) y exportación a CSV
- Cantidad por lectura en el escáner, pestaña de prueba del escáner Bluetooth
- Pestaña "Negocio e impresión" con los datos que salen en la factura
- Pestaña "Contraseña": para modificar el inventario se pide la contraseña (o la huella)

Compilar APK:  buildozer -v android debug
"""

import csv
import hashlib
import hmac
import io
import os
import sqlite3
import time
from datetime import date, datetime
from html import escape as h_esc

from kivy.app import App
from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from kivy.core.window import Window
from kivy.lang import Builder
from kivy.metrics import dp
from kivy.resources import resource_find
from kivy.properties import ListProperty, NumericProperty, StringProperty
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.uix.togglebutton import ToggleButton
from kivy.utils import escape_markup as esc
from kivy.utils import get_color_from_hex as hexc

from impresion import ui as stickers   # impresoras térmicas Bluetooth de etiquetas

DB_NAME = "inventario_cosmeticos.db"
DIAS_ALERTA = 30
MAX_LOG = 10
# Datos que salen impresos en la factura (cámbialos a los de tu negocio)
NEGOCIO = "Mi Tienda de Cosméticos"
DIRECCION = ""          # Ej. "Managua, Nicaragua"
TELEFONO = ""           # Ej. "8888-8888"
MONEDA = "C$"   # Cambia aquí el símbolo de moneda (ej. "$", "US$", "C$")
CATEGORIAS = ["Labiales", "Bases", "Sombras", "Rubores", "Delineadores",
              "Máscaras de pestañas", "Correctores", "Polvos", "Skincare", "Otros"]

RUC = ""                # Ej. "J0310000000000"
MENSAJE_FINAL = "¡Gracias por su compra!"
FORMAS_PAGO = ["Efectivo", "Tarjeta de débito", "Tarjeta de crédito", "Transferencia",
               "Billetera móvil", "Crédito (por cobrar)", "Mixto", "Otro"]
FILTROS_INV = ["Todos", "Por vencer", "Vencidos", "Sin stock"]

COLOR_ENTRADA = "#2e9e5b"
COLOR_SALIDA = "#d9534f"
COLOR_AZUL = "#1f4e9c"
COLOR_NEUTRO = "#efe8ed"

# Paleta "pro" (la misma de inventario_pro.exe)
PLUM = "#3b1f3a"
ROSE = "#8e2c5e"
ROSE_D = "#6f1f48"
BG_APP = "#f7f4f6"
TXT = "#271c27"
MUTED = "#6e6270"
BORDER = "#ddd3da"
SOFT = "#efe8ed"
DANGER = "#a8272f"
OK_VERDE = "#1f7a4d"
FILA_VENCIDO = ("#fbe3e5", "#8a1f2b")      # (fondo, texto)
FILA_PRONTO = ("#fdf0d2", "#6b4a00")
FILA_SINSTOCK = ("#ece6ea", "#6e6270")

# Ajustes que se guardan en la base (pestaña "Negocio e impresión")
CFG_DEFECTO = {
    "negocio": NEGOCIO, "ruc": RUC, "direccion": DIRECCION, "telefono": TELEFONO,
    "mensaje": MENSAJE_FINAL, "moneda": MONEDA, "iva": "0", "iva_incluido": "1",
    "prefijo": "V-", "siguiente": "1",
}


def fmt_dinero(valor):
    return f"{MONEDA}{valor:,.2f}"


def limpiar_codigo(texto):
    """Quita espacios y caracteres de control que algunos escáneres añaden."""
    return "".join(c for c in (texto or "") if c.isprintable()).strip()


def calcular_totales(lineas, descuento=0.0, iva_porc=0.0, iva_incluido=True):
    """lineas: lista de (cantidad, precio). Devuelve dict con subtotal, descuento, iva, total."""
    subtotal = round(sum(c * p for c, p in lineas), 2)
    if descuento < 0 or descuento > subtotal + 1e-9:
        raise ValueError("El descuento no puede ser mayor que el subtotal.")
    base = round(subtotal - descuento, 2)
    if iva_porc > 0:
        if iva_incluido:
            iva = round(base - base / (1 + iva_porc / 100.0), 2)
            total = base
        else:
            iva = round(base * iva_porc / 100.0, 2)
            total = round(base + iva, 2)
    else:
        iva, total = 0.0, base
    return {"subtotal": subtotal, "descuento": round(descuento, 2), "iva": iva, "total": total}


def guardar_archivo_texto(nombre, contenido, carpeta_app):
    """Guarda un archivo de texto (Descargas si se puede, si no la carpeta de la app).
    Devuelve la ruta o None."""
    destinos = []
    if os.path.isdir("/storage/emulated/0/Download"):
        destinos.append("/storage/emulated/0/Download")
    destinos.append(os.path.join(carpeta_app, "exportaciones"))
    for carpeta in destinos:
        try:
            os.makedirs(carpeta, exist_ok=True)
            ruta = os.path.join(carpeta, nombre)
            with open(ruta, "w", encoding="utf-8-sig", newline="") as f:
                f.write(contenido)
            return ruta
        except Exception:
            continue
    return None


def compartir_texto(titulo, texto):
    """Abre el menú 'Compartir' de Android (WhatsApp, correo, Drive...). En PC copia el texto."""
    try:
        from jnius import autoclass
        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        Intent = autoclass("android.content.Intent")
        String = autoclass("java.lang.String")
        it = Intent()
        it.setAction(Intent.ACTION_SEND)
        it.setType("text/plain")
        it.putExtra(Intent.EXTRA_SUBJECT, String(titulo))
        it.putExtra(Intent.EXTRA_TEXT, String(texto))
        PythonActivity.mActivity.startActivity(Intent.createChooser(it, String(titulo)))
        return True
    except Exception:
        try:
            Clipboard.copy(texto)
        except Exception:
            pass
        return False


def parsear_precio(texto):
    """Convierte texto a float >= 0 (acepta coma o punto decimal). Lanza ValueError."""
    t = texto.strip().replace(",", ".")
    if t == "":
        return 0.0
    v = float(t)
    if v < 0:
        raise ValueError
    return round(v, 2)


def _color(c):
    """Acepta '#rrggbb', 'white'/'black' o una tupla RGBA (hexc no entiende nombres)."""
    if isinstance(c, str):
        nombres = {"white": "#ffffff", "black": "#000000"}
        return hexc(nombres.get(c.lower(), c))
    return c


# --------------------------------------------------------------------------
# Facturas: HTML / texto e impresión (diálogo de impresión de Android)
# --------------------------------------------------------------------------
FACTURA_CSS = """
body{font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#111;margin:16px;}
h1{font-size:20px;margin:0;text-align:center;}
.sub{text-align:center;color:#555;margin-bottom:10px;}
table{width:100%;border-collapse:collapse;margin-top:10px;}
th{border-bottom:2px solid #111;text-align:left;padding:4px 2px;}
td{border-bottom:1px solid #ddd;padding:5px 2px;vertical-align:top;}
.c{text-align:center;}
.r{text-align:right;}
.total{font-size:18px;font-weight:bold;text-align:right;margin-top:12px;}
.pie{text-align:center;margin-top:18px;color:#555;}
"""


TIEMPO_DESBLOQUEO = 300      # segundos que dura el desbloqueo tras poner la contraseña


def hash_clave(clave, salt=None):
    """PBKDF2-SHA256 con sal. Devuelve (salt_hex, hash_hex). Nunca se guarda la clave en claro."""
    salt = salt or os.urandom(16).hex()
    h = hashlib.pbkdf2_hmac("sha256", clave.encode("utf-8"), bytes.fromhex(salt), 120000)
    return salt, h.hex()


def verificar_clave(clave, salt, hash_guardado):
    try:
        return hmac.compare_digest(hash_clave(clave, salt)[1], hash_guardado)
    except Exception:
        return False


def autenticar_dispositivo(on_ok, on_fail):
    """Pide la huella (o el PIN/patrón) del teléfono con la pantalla de seguridad de Android.
    Lanza RuntimeError si no es posible (PC o teléfono sin bloqueo de pantalla)."""
    if not ANDROID:
        raise RuntimeError("La huella solo funciona en el teléfono (Android).")
    from android import activity
    from jnius import autoclass
    PythonActivity = autoclass("org.kivy.android.PythonActivity")
    Context = autoclass("android.content.Context")
    km = PythonActivity.mActivity.getSystemService(Context.KEYGUARD_SERVICE)
    if not km.isDeviceSecure():
        raise RuntimeError("Configura una huella o bloqueo de pantalla en Ajustes del teléfono.")
    intent = km.createConfirmDeviceCredentialIntent("Inventario de Cosméticos",
                                                    "Confirma tu identidad")
    if intent is None:
        raise RuntimeError("No se pudo abrir la verificación del teléfono.")
    REQ = 4721

    def al_volver(request, result, data):
        if request != REQ:
            return
        activity.unbind(on_activity_result=al_volver)
        Clock.schedule_once(lambda dt: on_ok() if result == -1 else on_fail(), 0)

    activity.bind(on_activity_result=al_volver)
    PythonActivity.mActivity.startActivityForResult(intent, REQ)


def _v(fac, clave, defecto=""):
    """Lee un campo de la factura (Row o dict) aunque la columna no exista."""
    try:
        v = fac[clave]
    except (KeyError, IndexError):
        return defecto
    return defecto if v is None else v


def _numero_factura(fac):
    n = _v(fac, "numero", "")
    return n if n else f"{fac['id']:06d}"


def _titulo_factura(fac):
    return ("COMPROBANTE DE COMPRA" if _v(fac, "tipo", "VENTA") == "COMPRA"
            else "FACTURA DE VENTA")


def _lineas_totales(fac, items):
    """[(etiqueta, valor)] con subtotal / descuento / IVA (si los hay)."""
    subtotal = sum(i["subtotal"] for i in items)
    desc = _v(fac, "descuento", 0.0) or 0.0
    iva = _v(fac, "iva", 0.0) or 0.0
    porc = _v(fac, "iva_porc", 0.0) or 0.0
    filas = []
    if desc or iva:
        filas.append(("Subtotal:", fmt_dinero(subtotal)))
    if desc:
        filas.append(("Descuento:", "-" + fmt_dinero(desc)))
    if iva:
        incl = " (incluido)" if _v(fac, "iva_incluido", 1) else ""
        filas.append((f"IVA {porc:g}%{incl}:", fmt_dinero(iva)))
    return filas


def _lineas_pago(fac):
    """[(etiqueta, valor)] con forma de pago, referencia, recibido y cambio."""
    filas = []
    if _v(fac, "numero", "") or _v(fac, "forma_pago", ""):
        filas.append(("Forma de pago:", _v(fac, "forma_pago", "Efectivo")))
    if _v(fac, "referencia", ""):
        filas.append(("Referencia:", _v(fac, "referencia")))
    recibido = _v(fac, "recibido", 0.0) or 0.0
    if recibido > 0:
        filas.append(("Recibido:", fmt_dinero(recibido)))
        filas.append(("Cambio:", fmt_dinero(max(0.0, recibido - fac["total"]))))
    return filas


def factura_html(fac, items):
    filas = "".join(
        f"<tr><td>{h_esc(i['descripcion'])}</td>"
        f"<td class='c'>{i['cantidad']}</td>"
        f"<td class='r'>{fmt_dinero(i['precio'])}</td>"
        f"<td class='r'>{fmt_dinero(i['subtotal'])}</td></tr>"
        for i in items)
    contacto = " | ".join(x for x in (DIRECCION, TELEFONO) if x)
    compra = _v(fac, "tipo", "VENTA") == "COMPRA"
    extra = "".join(f"<div class='r'>{h_esc(a)} {h_esc(str(b))}</div>"
                    for a, b in _lineas_totales(fac, items) + _lineas_pago(fac))
    anulada = ("<div class='total' style='color:#a8272f;text-align:center'>*** ANULADA ***</div>"
               if _v(fac, "estado", "ACTIVA") == "ANULADA" else "")
    notas = (f"<div><b>Notas:</b> {h_esc(_v(fac, 'notas'))}</div>" if _v(fac, "notas") else "")
    return (
        "<html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<style>" + FACTURA_CSS + "</style></head><body>"
        f"<h1>{h_esc(NEGOCIO)}</h1>"
        f"<div class='sub'>{h_esc(contacto)}</div>"
        + (f"<div class='sub'>RUC: {h_esc(RUC)}</div>" if RUC else "")
        + f"<div class='sub'><b>{_titulo_factura(fac)}</b></div>" + anulada
        + f"<div><b>Factura No.:</b> {h_esc(_numero_factura(fac))}</div>"
        f"<div><b>Fecha:</b> {h_esc(fac['fecha'])}</div>"
        f"<div><b>{'Proveedor' if compra else 'Cliente'}:</b> {h_esc(fac['cliente'])}</div>"
        + notas
        + "<table><tr><th>Producto</th><th class='c'>Cant.</th>"
        "<th class='r'>Precio</th><th class='r'>Subtotal</th></tr>"
        f"{filas}</table>"
        f"{extra}"
        f"<div class='total'>TOTAL: {fmt_dinero(fac['total'])}</div>"
        f"<div class='pie'>{h_esc(MENSAJE_FINAL)}</div>"
        "</body></html>"
    )


def factura_texto(fac, items):
    """Versión en texto plano (vista previa, compartir y portapapeles si falla la impresión)."""
    compra = _v(fac, "tipo", "VENTA") == "COMPRA"
    lineas = [NEGOCIO]
    if RUC:
        lineas.append(f"RUC: {RUC}")
    if DIRECCION:
        lineas.append(DIRECCION)
    if TELEFONO:
        lineas.append(f"Tel: {TELEFONO}")
    lineas += ["=" * 30, _titulo_factura(fac)]
    if _v(fac, "estado", "ACTIVA") == "ANULADA":
        lineas.append("*** ANULADA ***")
    lineas += [f"Factura No. {_numero_factura(fac)}", f"Fecha: {fac['fecha']}",
               f"{'Proveedor' if compra else 'Cliente'}: {fac['cliente']}"]
    if _v(fac, "vendedor", ""):
        lineas.append(f"Atendido por: {_v(fac, 'vendedor')}")
    lineas.append("-" * 30)
    for i in items:
        lineas.append(f"{i['descripcion']}")
        lineas.append(f"   {i['cantidad']} x {fmt_dinero(i['precio'])} = {fmt_dinero(i['subtotal'])}")
    lineas.append("-" * 30)
    lineas.append(f"Articulos: {sum(i['cantidad'] for i in items)}")
    for a, b in _lineas_totales(fac, items):
        lineas.append(f"{a} {b}")
    lineas.append(f"TOTAL: {fmt_dinero(fac['total'])}")
    for a, b in _lineas_pago(fac):
        lineas.append(f"{a} {b}")
    if _v(fac, "notas", ""):
        lineas.append(f"Notas: {_v(fac, 'notas')}")
    lineas += ["-" * 30, MENSAJE_FINAL]
    return "\n".join(lineas)


try:
    from android.runnable import run_on_ui_thread
    ANDROID = True
except Exception:          # en PC no existe el módulo android
    ANDROID = False

_webviews = []             # se guarda el WebView para que no lo borre el recolector


if ANDROID:
    @run_on_ui_thread
    def _cargar_webview(html):
        from jnius import autoclass
        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        WebView = autoclass("android.webkit.WebView")
        WebViewClient = autoclass("android.webkit.WebViewClient")
        wv = WebView(PythonActivity.mActivity)
        wv.setWebViewClient(WebViewClient())
        wv.loadDataWithBaseURL(None, html, "text/html", "UTF-8", None)
        _webviews.append(wv)
        del _webviews[:-1]

    @run_on_ui_thread
    def _abrir_impresion(titulo, on_error):
        try:
            from jnius import autoclass
            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Context = autoclass("android.content.Context")
            AttrBuilder = autoclass("android.print.PrintAttributes$Builder")
            pm = PythonActivity.mActivity.getSystemService(Context.PRINT_SERVICE)
            adaptador = _webviews[-1].createPrintDocumentAdapter(titulo)
            pm.print(titulo, adaptador, AttrBuilder().build())
        except Exception as e:
            msg = str(e)
            Clock.schedule_once(lambda dt: on_error(msg), 0)


def imprimir_html(html, titulo, on_error):
    """Abre el diálogo de impresión de Android: impresoras, 'Guardar como PDF', etc."""
    if not ANDROID:
        raise RuntimeError("La impresión solo funciona en el teléfono (Android).")
    _cargar_webview(html)
    Clock.schedule_once(lambda dt: _abrir_impresion(titulo, on_error), 1.5)


def vibrar(ms=60):
    """Vibración corta como retroalimentación (solo Android; ignora errores)."""
    try:
        from jnius import autoclass
        activity = autoclass("org.kivy.android.PythonActivity").mActivity
        context = autoclass("android.content.Context")
        activity.getSystemService(context.VIBRATOR_SERVICE).vibrate(ms)
    except Exception:
        pass


# --------------------------------------------------------------------------
# Capa de datos
# --------------------------------------------------------------------------
class Database:
    def __init__(self, path):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self._crear_tabla()
        self._migrar()
        self._datos_muestra()

    def _crear_tabla(self):
        with self.conn:
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS productos (
                    codigo_barras     TEXT PRIMARY KEY,
                    marca             TEXT NOT NULL,
                    nombre_producto   TEXT NOT NULL,
                    tono_color        TEXT,
                    categoria         TEXT,
                    cantidad_stock    INTEGER NOT NULL DEFAULT 0,
                    fecha_vencimiento TEXT,
                    precio_costo      REAL NOT NULL DEFAULT 0,
                    precio_publico    REAL NOT NULL DEFAULT 0
                )
            """)
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS facturas (
                    id      INTEGER PRIMARY KEY AUTOINCREMENT,
                    fecha   TEXT NOT NULL,
                    cliente TEXT NOT NULL,
                    total   REAL NOT NULL DEFAULT 0
                )
            """)
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS factura_items (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    factura_id  INTEGER NOT NULL,
                    codigo      TEXT NOT NULL,
                    descripcion TEXT NOT NULL,
                    cantidad    INTEGER NOT NULL,
                    precio      REAL NOT NULL,
                    subtotal    REAL NOT NULL
                )
            """)
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS config (clave TEXT PRIMARY KEY, valor TEXT)")

    def _migrar(self):
        cols = [r["name"] for r in self.conn.execute("PRAGMA table_info(productos)")]
        cols_f = [r["name"] for r in self.conn.execute("PRAGMA table_info(facturas)")]
        nuevas = {
            "tipo": "TEXT NOT NULL DEFAULT 'VENTA'",
            "numero": "TEXT NOT NULL DEFAULT ''",
            "notas": "TEXT NOT NULL DEFAULT ''",
            "estado": "TEXT NOT NULL DEFAULT 'ACTIVA'",
            "forma_pago": "TEXT NOT NULL DEFAULT 'Efectivo'",
            "referencia": "TEXT NOT NULL DEFAULT ''",
            "vendedor": "TEXT NOT NULL DEFAULT ''",
            "descuento": "REAL NOT NULL DEFAULT 0",
            "iva_porc": "REAL NOT NULL DEFAULT 0",
            "iva_incluido": "INTEGER NOT NULL DEFAULT 1",
            "iva": "REAL NOT NULL DEFAULT 0",
            "recibido": "REAL NOT NULL DEFAULT 0",
        }
        with self.conn:
            for nombre, definicion in nuevas.items():
                if nombre not in cols_f:
                    self.conn.execute(f"ALTER TABLE facturas ADD COLUMN {nombre} {definicion}")
            if "precio_costo" not in cols:
                self.conn.execute(
                    "ALTER TABLE productos ADD COLUMN precio_costo REAL NOT NULL DEFAULT 0")
            if "precio_publico" not in cols:
                self.conn.execute(
                    "ALTER TABLE productos ADD COLUMN precio_publico REAL NOT NULL DEFAULT 0")

    def _datos_muestra(self):
        n = self.conn.execute("SELECT COUNT(*) FROM productos").fetchone()[0]
        if n > 0:
            return
        hoy = date.today()
        muestras = [
            ("041554561227", "Maybelline", "Fit Me Matte + Poreless", "120 Classic Ivory",
             "Bases", 24, hoy.replace(year=hoy.year + 2).isoformat(), 180.0, 280.0),
            ("773602453028", "MAC", "Retro Matte Lipstick", "Ruby Woo",
             "Labiales", 8, date.fromordinal(hoy.toordinal() + 20).isoformat(),
             600.0, 950.0),
            ("3614272049529", "L'Oréal Paris", "Lash Paradise Mascara", "Negro Intenso",
             "Máscaras de pestañas", 15, hoy.replace(year=hoy.year + 1).isoformat(), 250.0, 390.0),
        ]
        with self.conn:
            self.conn.executemany("""
                INSERT INTO productos (codigo_barras, marca, nombre_producto, tono_color,
                                       categoria, cantidad_stock, fecha_vencimiento,
                                       precio_costo, precio_publico)
                VALUES (?,?,?,?,?,?,?,?,?)
            """, muestras)

    def obtener(self, codigo):
        return self.conn.execute(
            "SELECT * FROM productos WHERE codigo_barras = ?", (codigo,)).fetchone()

    def buscar(self, texto=""):
        like = f"%{texto.strip()}%"
        return self.conn.execute("""
            SELECT * FROM productos
            WHERE codigo_barras LIKE ? OR marca LIKE ? OR nombre_producto LIKE ?
                  OR tono_color LIKE ? OR categoria LIKE ?
            ORDER BY marca COLLATE NOCASE, nombre_producto COLLATE NOCASE
        """, (like, like, like, like, like)).fetchall()

    def insertar(self, d):
        with self.conn:
            self.conn.execute("""
                INSERT INTO productos (codigo_barras, marca, nombre_producto, tono_color,
                                       categoria, cantidad_stock, fecha_vencimiento,
                                       precio_costo, precio_publico)
                VALUES (:codigo, :marca, :nombre, :tono, :categoria, :stock, :vencimiento,
                        :costo, :publico)
            """, d)

    def actualizar(self, d):
        with self.conn:
            self.conn.execute("""
                UPDATE productos SET marca=:marca, nombre_producto=:nombre, tono_color=:tono,
                       categoria=:categoria, cantidad_stock=:stock, fecha_vencimiento=:vencimiento,
                       precio_costo=:costo, precio_publico=:publico
                WHERE codigo_barras=:codigo
            """, d)

    def set_stock(self, codigo, stock):
        with self.conn:
            self.conn.execute(
                "UPDATE productos SET cantidad_stock=? WHERE codigo_barras=?", (stock, codigo))

    def eliminar(self, codigo):
        with self.conn:
            self.conn.execute("DELETE FROM productos WHERE codigo_barras=?", (codigo,))

    # ---------------- Facturas ----------------
    def crear_factura(self, cliente, items):
        """Guarda la factura y descuenta el stock en una sola transacción.
        Lanza ValueError si algún producto no tiene stock suficiente."""
        total = round(sum(i["precio"] * i["cantidad"] for i in items), 2)
        with self.conn:
            for i in items:
                r = self.conn.execute(
                    "SELECT cantidad_stock FROM productos WHERE codigo_barras=?",
                    (i["codigo"],)).fetchone()
                if r is None:
                    raise ValueError(f"El producto {i['descripcion']} ya no existe.")
                if r["cantidad_stock"] < i["cantidad"]:
                    raise ValueError(f"Stock insuficiente de {i['descripcion']} "
                                     f"(hay {r['cantidad_stock']}).")
            cur = self.conn.execute(
                "INSERT INTO facturas (fecha, cliente, total) VALUES (?,?,?)",
                (datetime.now().strftime("%Y-%m-%d %H:%M"), cliente, total))
            fid = cur.lastrowid
            for i in items:
                self.conn.execute("""
                    INSERT INTO factura_items (factura_id, codigo, descripcion,
                                               cantidad, precio, subtotal)
                    VALUES (?,?,?,?,?,?)
                """, (fid, i["codigo"], i["descripcion"], i["cantidad"], i["precio"],
                      round(i["precio"] * i["cantidad"], 2)))
                self.conn.execute(
                    "UPDATE productos SET cantidad_stock = cantidad_stock - ? "
                    "WHERE codigo_barras=?", (i["cantidad"], i["codigo"]))
        return fid

    def obtener_factura(self, fid):
        fac = self.conn.execute("SELECT * FROM facturas WHERE id=?", (fid,)).fetchone()
        items = self.conn.execute(
            "SELECT * FROM factura_items WHERE factura_id=? ORDER BY id", (fid,)).fetchall()
        return fac, items

    def listar_facturas(self, limite=25, texto=""):
        like = f"%{texto.strip()}%"
        return self.conn.execute("""
            SELECT f.*, COALESCE((SELECT SUM(cantidad) FROM factura_items
                                  WHERE factura_id = f.id), 0) AS unidades
            FROM facturas f
            WHERE f.numero LIKE ? OR f.cliente LIKE ? OR f.notas LIKE ?
                  OR CAST(f.id AS TEXT) LIKE ?
            ORDER BY f.id DESC LIMIT ?
        """, (like, like, like, like, limite)).fetchall()

    # ---------------- Facturas de COMPRA / VENTA ----------------
    def leer_config(self):
        cfg = dict(CFG_DEFECTO)
        for r in self.conn.execute("SELECT clave, valor FROM config"):
            cfg[r["clave"]] = r["valor"]
        return cfg

    def guardar_config(self, datos):
        with self.conn:
            self.conn.executemany(
                "INSERT OR REPLACE INTO config (clave, valor) VALUES (?,?)",
                [(k, str(v)) for k, v in datos.items()])

    def numero_venta_libre(self):
        """Siguiente consecutivo de venta que no se haya usado."""
        cfg = self.leer_config()
        prefijo = cfg.get("prefijo", "V-")
        try:
            n = max(1, int(cfg.get("siguiente", "1")))
        except ValueError:
            n = 1
        while True:
            num = f"{prefijo}{n:06d}"
            if not self.conn.execute(
                    "SELECT 1 FROM facturas WHERE tipo='VENTA' AND numero=?", (num,)).fetchone():
                return num
            n += 1

    def factura_duplicada(self, tipo, numero, tercero):
        return self.conn.execute(
            "SELECT 1 FROM facturas WHERE tipo=? AND numero=? AND cliente=? AND estado='ACTIVA'",
            (tipo, numero, tercero)).fetchone() is not None

    def guardar_factura(self, tipo, numero, tercero, fecha, notas, items, pago):
        """COMPRA suma stock, VENTA lo resta; todo en una sola transacción.
        items: dicts con codigo, descripcion, cantidad, precio. pago: dict con forma_pago,
        referencia, vendedor, iva_porc, iva_incluido, recibido y totales (calcular_totales)."""
        t = pago["totales"]
        with self.conn:
            for i in items:
                r = self.conn.execute(
                    "SELECT cantidad_stock FROM productos WHERE codigo_barras=?",
                    (i["codigo"],)).fetchone()
                if r is None:
                    raise ValueError(f"El producto {i['descripcion']} ya no existe.")
                if tipo == "VENTA" and r["cantidad_stock"] < i["cantidad"]:
                    raise ValueError(f"Stock insuficiente de {i['descripcion']} "
                                     f"(hay {r['cantidad_stock']}, se piden {i['cantidad']}).")
            cur = self.conn.execute("""
                INSERT INTO facturas (fecha, cliente, total, tipo, numero, notas, estado,
                                      forma_pago, referencia, vendedor, descuento, iva_porc,
                                      iva_incluido, iva, recibido)
                VALUES (?,?,?,?,?,?, 'ACTIVA', ?,?,?,?,?,?,?,?)
            """, (fecha, tercero, t["total"], tipo, numero, notas, pago["forma_pago"],
                  pago["referencia"], pago["vendedor"], t["descuento"], pago["iva_porc"],
                  1 if pago["iva_incluido"] else 0, t["iva"], pago["recibido"]))
            fid = cur.lastrowid
            signo = 1 if tipo == "COMPRA" else -1
            for i in items:
                self.conn.execute("""
                    INSERT INTO factura_items (factura_id, codigo, descripcion,
                                               cantidad, precio, subtotal)
                    VALUES (?,?,?,?,?,?)
                """, (fid, i["codigo"], i["descripcion"], i["cantidad"], i["precio"],
                      round(i["precio"] * i["cantidad"], 2)))
                self.conn.execute(
                    "UPDATE productos SET cantidad_stock = cantidad_stock + ? "
                    "WHERE codigo_barras=?", (signo * i["cantidad"], i["codigo"]))
        return fid

    def anular_factura(self, fid):
        """Marca la factura como ANULADA y revierte su movimiento de stock."""
        with self.conn:
            fac = self.conn.execute("SELECT * FROM facturas WHERE id=?", (fid,)).fetchone()
            if fac is None:
                raise ValueError("Factura no encontrada.")
            if fac["estado"] != "ACTIVA":
                raise ValueError("La factura ya está anulada.")
            filas = self.conn.execute(
                "SELECT codigo, descripcion, SUM(cantidad) c FROM factura_items "
                "WHERE factura_id=? GROUP BY codigo", (fid,)).fetchall()
            compra = fac["tipo"] == "COMPRA"
            for f in filas:
                if compra:      # al anular una compra hay que poder devolver esas unidades
                    r = self.conn.execute(
                        "SELECT cantidad_stock FROM productos WHERE codigo_barras=?",
                        (f["codigo"],)).fetchone()
                    if r is not None and r["cantidad_stock"] < f["c"]:
                        raise ValueError(
                            f"No se puede anular: {f['descripcion']} ya tiene menos stock "
                            f"({r['cantidad_stock']}) que lo ingresado ({f['c']}).")
            for f in filas:
                delta = -f["c"] if compra else f["c"]
                self.conn.execute(
                    "UPDATE productos SET cantidad_stock = cantidad_stock + ? "
                    "WHERE codigo_barras=?", (delta, f["codigo"]))
            self.conn.execute("UPDATE facturas SET estado='ANULADA' WHERE id=?", (fid,))


# --------------------------------------------------------------------------
# Utilidades
# --------------------------------------------------------------------------
def dias_para_vencer(fecha_txt):
    """Devuelve días restantes (negativo = vencido) o None si no hay fecha válida."""
    if not fecha_txt:
        return None
    try:
        f = datetime.strptime(fecha_txt, "%Y-%m-%d").date()
    except ValueError:
        return None
    return (f - date.today()).days


def estado_vencimiento(fecha_txt):
    d = dias_para_vencer(fecha_txt)
    if d is None:
        return "Sin fecha"
    if d < 0:
        return f"VENCIDO (hace {-d} d)"
    if d <= DIAS_ALERTA:
        return f"Vence en {d} d"
    return "OK"


def etiqueta_producto(row):
    tono = f" [Tono {row['tono_color']}]" if row["tono_color"] else ""
    return f"{row['marca']} {row['nombre_producto']}{tono}"


def etiqueta_dict(d):
    tono = f" [Tono {d['tono']}]" if d["tono"] else ""
    return f"{d['marca']} {d['nombre']}{tono}"


# --------------------------------------------------------------------------
# Widgets personalizados
# --------------------------------------------------------------------------
class ColorLabel(Label):
    bg_color = ListProperty(hexc(COLOR_NEUTRO))


class InfoArea(ButtonBehavior, Label):
    """Zona de texto del producto: al tocarla se abre la edición."""


class ProductoRow(BoxLayout):
    codigo = StringProperty("")
    texto = StringProperty("")
    stock = NumericProperty(0)
    bg = ListProperty([1, 1, 1, 1])
    fg = ListProperty(hexc(TXT))


class Titulo(Label):
    """Encabezado de sección (estilo del .exe)."""


class Ayuda(Label):
    """Texto de ayuda que se ajusta al ancho."""


def _wrap(label):
    label.bind(size=lambda w, s: setattr(w, "text_size", (s[0], None)))


def confirmar(titulo, mensaje, on_si, texto_si="Sí, eliminar", color_si=None):
    box = BoxLayout(orientation="vertical", spacing=dp(10), padding=dp(10))
    lbl = Label(text=mensaje, halign="center", valign="middle")
    lbl.bind(size=lambda w, s: setattr(w, "text_size", s))
    box.add_widget(lbl)
    fila = BoxLayout(size_hint_y=None, height=dp(54), spacing=dp(10))
    pop = Popup(title=titulo, content=box, size_hint=(0.9, 0.38), auto_dismiss=False)

    def si(*_):
        pop.dismiss()
        on_si()

    b_no = Button(text="No", font_size="16sp", on_release=lambda *_: pop.dismiss())
    b_si = Button(text=texto_si, font_size="16sp", bold=True, background_normal="",
                  color=(1, 1, 1, 1), background_color=hexc(color_si or COLOR_SALIDA),
                  on_release=si)
    fila.add_widget(b_no)
    fila.add_widget(b_si)
    box.add_widget(fila)
    pop.open()


# --------------------------------------------------------------------------
# Formulario flotante (alta / edición)
# --------------------------------------------------------------------------
class ProductoPopup(Popup):
    def __init__(self, app, titulo, datos=None, codigo_bloqueado=False,
                 on_save=None, on_delete=None, on_cancel=None):
        super().__init__(title=titulo, size_hint=(0.96, 0.94), auto_dismiss=False)
        self.app = app
        self.on_save = on_save
        self.on_delete = on_delete
        self.on_cancel = on_cancel
        self._aviso_neg = False
        self.campos = {}
        app.dialogos += 1

        datos = datos or {}
        grid = GridLayout(cols=1, spacing=dp(4), size_hint_y=None, padding=(0, 0, 0, dp(8)))
        grid.bind(minimum_height=grid.setter("height"))

        def etiqueta(texto):
            lbl = Label(text=texto, size_hint_y=None, height=dp(24), halign="left",
                        valign="middle", font_size="13sp")
            lbl.bind(size=lambda w, s: setattr(w, "text_size", s))
            grid.add_widget(lbl)

        def entrada(valor="", **kw):
            return TextInput(text=str(valor), multiline=False, size_hint_y=None,
                             height=dp(46), write_tab=False, font_size="16sp", **kw)

        etiqueta("Código de barras:")
        self.campos["codigo"] = entrada(datos.get("codigo", ""), disabled=codigo_bloqueado)
        grid.add_widget(self.campos["codigo"])

        etiqueta("Marca *:")
        self.campos["marca"] = entrada(datos.get("marca", ""))
        grid.add_widget(self.campos["marca"])

        etiqueta("Nombre del producto *:")
        self.campos["nombre"] = entrada(datos.get("nombre", ""))
        grid.add_widget(self.campos["nombre"])

        etiqueta("Tono / Color:")
        self.campos["tono"] = entrada(datos.get("tono", ""))
        grid.add_widget(self.campos["tono"])

        etiqueta("Categoría:")
        cat = datos.get("categoria", CATEGORIAS[0])
        valores = list(CATEGORIAS) + ([cat] if cat not in CATEGORIAS else [])
        self.campos["categoria"] = Spinner(text=cat, values=valores, size_hint_y=None,
                                           height=dp(46), font_size="16sp")
        grid.add_widget(self.campos["categoria"])

        etiqueta("Stock (usa + / - o escribe):")
        fila_stock = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(6))
        fila_stock.add_widget(Button(text="-", font_size="28sp", bold=True, size_hint_x=None,
                                     width=dp(64), background_normal="", color=(1, 1, 1, 1),
                                     background_color=hexc(COLOR_SALIDA),
                                     on_release=lambda *_: self._ajustar_stock(-1)))
        self.campos["stock"] = entrada(datos.get("stock", 1), input_filter="int",
                                       input_type="number", halign="center")
        fila_stock.add_widget(self.campos["stock"])
        fila_stock.add_widget(Button(text="+", font_size="28sp", bold=True, size_hint_x=None,
                                     width=dp(64), background_normal="", color=(1, 1, 1, 1),
                                     background_color=hexc(COLOR_ENTRADA),
                                     on_release=lambda *_: self._ajustar_stock(1)))
        grid.add_widget(fila_stock)

        etiqueta(f"Precio de costo ({MONEDA}):")
        self.campos["costo"] = entrada(f"{datos.get('costo', 0):.2f}", input_type="number")
        grid.add_widget(self.campos["costo"])

        etiqueta(f"Precio público ({MONEDA}):")
        self.campos["publico"] = entrada(f"{datos.get('publico', 0):.2f}", input_type="number")
        grid.add_widget(self.campos["publico"])

        etiqueta("Vencimiento (AAAA-MM-DD):")
        self.campos["vencimiento"] = entrada(datos.get("vencimiento", ""),
                                             hint_text="Ej. 2027-05-31")
        grid.add_widget(self.campos["vencimiento"])

        scroll = ScrollView()
        scroll.add_widget(grid)

        self.lbl_ganancia = Label(text="", size_hint_y=None, height=dp(28), bold=True,
                                  font_size="14sp")
        self.lbl_error = Label(text="", size_hint_y=None, height=dp(40), halign="center",
                               valign="middle", color=hexc(DANGER), font_size="13sp")
        self.lbl_error.bind(size=lambda w, s: setattr(w, "text_size", s))

        for k in ("costo", "publico"):
            self.campos[k].bind(text=lambda *_: self._calc_ganancia())
        self._calc_ganancia()

        botones = BoxLayout(size_hint_y=None, height=dp(56), spacing=dp(8))
        botones.add_widget(Button(text="Cancelar", font_size="16sp",
                                  on_release=lambda *_: self._cancelar()))
        if on_delete:
            botones.add_widget(Button(text="Eliminar", font_size="16sp", bold=True,
                                      background_normal="", color=(1, 1, 1, 1),
                                      background_color=hexc(COLOR_SALIDA),
                                      on_release=lambda *_: self._eliminar()))
        botones.add_widget(Button(text="Guardar", font_size="16sp", bold=True,
                                  background_normal="", color=(1, 1, 1, 1),
                                  background_color=hexc(COLOR_ENTRADA),
                                  on_release=lambda *_: self._guardar()))

        raiz = BoxLayout(orientation="vertical", spacing=dp(6))
        raiz.add_widget(scroll)
        raiz.add_widget(self.lbl_ganancia)
        raiz.add_widget(self.lbl_error)
        raiz.add_widget(botones)
        self.content = raiz

    def _ajustar_stock(self, delta):
        try:
            n = int(self.campos["stock"].text or 0)
        except ValueError:
            n = 0
        self.campos["stock"].text = str(max(0, n + delta))

    def _calc_ganancia(self):
        try:
            costo = parsear_precio(self.campos["costo"].text)
            publico = parsear_precio(self.campos["publico"].text)
        except ValueError:
            self.lbl_ganancia.text = "Ganancia por unidad: —"
            self.lbl_ganancia.color = (0.7, 0.7, 0.7, 1)
            return
        g = publico - costo
        pct = f" ({g / costo * 100:.0f}% sobre costo)" if costo > 0 else ""
        self.lbl_ganancia.text = f"Ganancia por unidad: {fmt_dinero(g)}{pct}"
        self.lbl_ganancia.color = hexc(OK_VERDE) if g >= 0 else hexc(DANGER)

    def _error(self, msg):
        self.lbl_error.text = msg

    def _cerrar(self):
        self.app.dialogos -= 1
        self.dismiss()
        Clock.schedule_once(self.app.reenfocar, 0.2)

    def _cancelar(self):
        if self.on_cancel:
            self.on_cancel()
        self._cerrar()

    def _eliminar(self):
        def hacer():
            self.on_delete()
            self._cerrar()
        confirmar("Eliminar", "¿Eliminar definitivamente este producto?", hacer)

    def _guardar(self):
        v = {k: w.text.strip() for k, w in self.campos.items()}
        if not v["codigo"]:
            return self._error("Ingresa el código de barras.")
        if not v["marca"] or not v["nombre"]:
            return self._error("Marca y nombre son obligatorios.")
        try:
            v["stock"] = int(v["stock"] or 0)
            if v["stock"] < 0:
                raise ValueError
        except ValueError:
            return self._error("El stock debe ser un entero ≥ 0.")
        try:
            v["costo"] = parsear_precio(v["costo"])
            v["publico"] = parsear_precio(v["publico"])
        except ValueError:
            return self._error("Los precios deben ser números ≥ 0 (ej. 125.50).")
        if v["publico"] < v["costo"] and not self._aviso_neg:
            self._aviso_neg = True
            return self._error("El precio público es menor al costo (ganancia negativa).\n"
                               "Pulsa Guardar otra vez para confirmar.")
        if v["vencimiento"]:
            try:
                datetime.strptime(v["vencimiento"], "%Y-%m-%d")
            except ValueError:
                return self._error("Fecha inválida. Usa AAAA-MM-DD (ej. 2027-05-31).")
        err = self.on_save(v)
        if err:
            return self._error(err)
        self._cerrar()


# --------------------------------------------------------------------------
# Datos de la factura y pago (número, fecha, notas, forma de pago, descuento...)
# --------------------------------------------------------------------------
class FacturaDatosPopup(Popup):
    def __init__(self, app, tipo, datos, on_apply):
        super().__init__(title="Datos de la factura y pago", size_hint=(0.96, 0.94),
                         auto_dismiss=False)
        self.app = app
        self.on_apply = on_apply
        self.campos = {}
        app.dialogos += 1
        venta = tipo == "VENTA"

        grid = GridLayout(cols=1, spacing=dp(4), size_hint_y=None, padding=(0, 0, 0, dp(8)))
        grid.bind(minimum_height=grid.setter("height"))

        def etiqueta(texto):
            lbl = Label(text=texto, size_hint_y=None, height=dp(24), halign="left",
                        valign="middle", font_size="13sp")
            lbl.bind(size=lambda w, s: setattr(w, "text_size", s))
            grid.add_widget(lbl)

        def entrada(clave, hint="", **kw):
            w = TextInput(text=str(datos.get(clave, "")), multiline=False, size_hint_y=None,
                          height=dp(46), write_tab=False, font_size="16sp",
                          hint_text=hint, **kw)
            self.campos[clave] = w
            grid.add_widget(w)

        etiqueta("Nº de factura (vacío = automático):" if venta else "Nº de la factura *:")
        entrada("numero")
        etiqueta("Fecha (AAAA-MM-DD):")
        entrada("fecha", f"Hoy: {date.today().isoformat()}")
        etiqueta("Notas:")
        entrada("notas")
        etiqueta("Forma de pago:")
        self.campos["forma_pago"] = Spinner(text=datos.get("forma_pago") or FORMAS_PAGO[0],
                                            values=FORMAS_PAGO, size_hint_y=None,
                                            height=dp(46), font_size="16sp")
        grid.add_widget(self.campos["forma_pago"])
        etiqueta(f"Descuento ({MONEDA}):")
        entrada("descuento", "0.00", input_type="number")
        if venta:
            etiqueta(f"Recibido ({MONEDA}) - para calcular el cambio:")
            entrada("recibido", "0.00", input_type="number")
        etiqueta("Referencia (voucher / transferencia):")
        entrada("referencia")
        etiqueta("Atendió:")
        entrada("vendedor")

        scroll = ScrollView()
        scroll.add_widget(grid)
        self.lbl_error = Label(text="", size_hint_y=None, height=dp(34), halign="center",
                               valign="middle", color=hexc(DANGER), font_size="13sp")
        self.lbl_error.bind(size=lambda w, s: setattr(w, "text_size", s))
        botones = BoxLayout(size_hint_y=None, height=dp(56), spacing=dp(8))
        botones.add_widget(Button(text="Cancelar", font_size="16sp",
                                  on_release=lambda *_: self._cerrar()))
        botones.add_widget(Button(text="Aplicar", font_size="16sp", bold=True,
                                  color=(1, 1, 1, 1), background_color=hexc(ROSE),
                                  on_release=lambda *_: self._aplicar()))
        raiz = BoxLayout(orientation="vertical", spacing=dp(6))
        raiz.add_widget(scroll)
        raiz.add_widget(self.lbl_error)
        raiz.add_widget(botones)
        self.content = raiz

    def _cerrar(self):
        self.app.dialogos -= 1
        self.dismiss()
        Clock.schedule_once(self.app.reenfocar, 0.2)

    def _aplicar(self):
        v = {k: w.text.strip() for k, w in self.campos.items()}
        if v.get("fecha"):
            try:
                datetime.strptime(v["fecha"], "%Y-%m-%d")
            except ValueError:
                self.lbl_error.text = "Fecha inválida. Usa AAAA-MM-DD (ej. 2026-12-04)."
                return
        try:
            parsear_precio(v.get("descuento", ""))
            parsear_precio(v.get("recibido", ""))
        except ValueError:
            self.lbl_error.text = "Descuento y recibido deben ser números ≥ 0."
            return
        self.on_apply(v)
        self._cerrar()


# --------------------------------------------------------------------------
# Interfaz (KV)
# --------------------------------------------------------------------------
KV = """
#:import dp kivy.metrics.dp
#:import gc kivy.utils.get_color_from_hex
#:import FadeTransition kivy.uix.screenmanager.FadeTransition
#:set PLUM gc('#3b1f3a')
#:set ROSE gc('#8e2c5e')
#:set ROSE_D gc('#6f1f48')
#:set BG gc('#f7f4f6')
#:set CARD gc('#ffffff')
#:set TXT gc('#271c27')
#:set MUTED gc('#6e6270')
#:set BORDER gc('#ddd3da')
#:set SOFT gc('#efe8ed')
#:set DANGER gc('#a8272f')
#:set OKV gc('#1f7a4d')
#:set GRN gc('#2e9e5b')
#:set RED gc('#d9534f')
#:set CREMA gc('#e8c3a8')

# ---------------- Estilo "pro" (mismo look de inventario_pro.exe) ----------------
<Label>:
    color: TXT

<Button>:
    background_normal: ''
    background_color: SOFT
    color: TXT

<TextInput>:
    foreground_color: TXT
    cursor_color: ROSE
    background_color: CARD
    hint_text_color: MUTED
    selection_color: 0.557, 0.173, 0.369, 0.35

<Popup>:
    background: ''
    background_color: CARD
    title_color: PLUM
    title_size: '16sp'
    separator_color: ROSE

<BtnRose@Button>:
    background_color: ROSE
    color: 1, 1, 1, 1
    bold: True

<BtnOk@Button>:
    background_color: OKV
    color: 1, 1, 1, 1
    bold: True

<BtnDanger@Button>:
    background_color: DANGER
    color: 1, 1, 1, 1
    bold: True

<NavBtn@Button>:
    key: ''
    font_size: '9sp'
    bold: True
    color: 1, 1, 1, 1
    halign: 'center'
    text_size: self.width, None
    background_color: ROSE if app.pantalla == self.key else PLUM
    on_release: app.ir(self.key)

<ColorLabel>:
    size_hint_y: None
    text_size: self.width - dp(16), None
    height: max(self.texture_size[1] + dp(20), dp(48))
    halign: 'center'
    valign: 'middle'
    bold: True
    color: 0.2, 0.2, 0.2, 1
    canvas.before:
        Color:
            rgba: self.bg_color
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [dp(8)]

<Titulo>:
    size_hint_y: None
    height: dp(32)
    bold: True
    font_size: '15sp'
    color: PLUM
    halign: 'left'
    valign: 'middle'
    text_size: self.width, self.height

<Ayuda>:
    size_hint_y: None
    text_size: self.width, None
    height: self.texture_size[1] + dp(10)
    halign: 'left'
    valign: 'top'
    font_size: '13sp'
    color: MUTED

<ProductoRow>:
    orientation: 'horizontal'
    padding: dp(6)
    spacing: dp(6)
    canvas.before:
        Color:
            rgba: root.bg
        RoundedRectangle:
            pos: self.x, self.y + dp(2)
            size: self.width, self.height - dp(4)
            radius: [dp(8)]
        Color:
            rgba: BORDER
        Line:
            rounded_rectangle: self.x, self.y + dp(2), self.width, self.height - dp(4), dp(8)
            width: 1
    InfoArea:
        text: root.texto
        markup: True
        font_size: '13sp'
        color: root.fg
        halign: 'left'
        valign: 'middle'
        text_size: self.size
        on_release: app.editar_producto(root.codigo)
    Button:
        text: '-'
        font_size: '34sp'
        bold: True
        size_hint: None, None
        size: dp(58), dp(58)
        pos_hint: {'center_y': 0.5}
        background_color: RED
        color: 1, 1, 1, 1
        on_release: app.cambiar_stock(root.codigo, -1)
    Label:
        text: str(int(root.stock))
        font_size: '24sp'
        bold: True
        size_hint_x: None
        width: dp(46)
        color: root.fg
    Button:
        text: '+'
        font_size: '34sp'
        bold: True
        size_hint: None, None
        size: dp(58), dp(58)
        pos_hint: {'center_y': 0.5}
        background_color: GRN
        color: 1, 1, 1, 1
        on_release: app.cambiar_stock(root.codigo, 1)

<Root>:
    orientation: 'vertical'
    canvas.before:
        Color:
            rgba: BG
        Rectangle:
            pos: self.pos
            size: self.size
    # ---------- Encabezado ----------
    BoxLayout:
        size_hint_y: None
        height: dp(58)
        padding: dp(14), dp(6)
        spacing: dp(8)
        canvas.before:
            Color:
                rgba: PLUM
            Rectangle:
                pos: self.pos
                size: self.size
        BoxLayout:
            orientation: 'vertical'
            Label:
                text: app.negocio_titulo
                font_size: '19sp'
                bold: True
                color: 1, 1, 1, 1
                halign: 'left'
                valign: 'bottom'
                text_size: self.size
            Label:
                text: app.subtitulo
                font_size: '11sp'
                color: CREMA
                halign: 'left'
                valign: 'top'
                text_size: self.size
        Widget:
            size_hint_x: None
            width: dp(86)
            canvas:
                Color:
                    rgba: gc('#e8c3a8')
                Ellipse:
                    pos: self.x, self.center_y - dp(8)
                    size: dp(16), dp(16)
                Color:
                    rgba: gc('#d99a86')
                Ellipse:
                    pos: self.x + dp(17), self.center_y - dp(8)
                    size: dp(16), dp(16)
                Color:
                    rgba: gc('#c4566a')
                Ellipse:
                    pos: self.x + dp(34), self.center_y - dp(8)
                    size: dp(16), dp(16)
                Color:
                    rgba: gc('#a3294f')
                Ellipse:
                    pos: self.x + dp(51), self.center_y - dp(8)
                    size: dp(16), dp(16)
                Color:
                    rgba: gc('#7b2d5e')
                Ellipse:
                    pos: self.x + dp(68), self.center_y - dp(8)
                    size: dp(16), dp(16)
    Widget:
        size_hint_y: None
        height: dp(3)
        canvas:
            Color:
                rgba: ROSE
            Rectangle:
                pos: self.pos
                size: self.size
    BoxLayout:
        orientation: 'vertical'
        ScreenManager:
            id: sm
            transition: FadeTransition(duration=0.12)
            # ================= ESCÁNER =================
            Screen:
                name: 'scan'
                BoxLayout:
                    orientation: 'vertical'
                    padding: dp(10)
                    spacing: dp(8)
                    BoxLayout:
                        size_hint_y: None
                        height: dp(64)
                        spacing: dp(8)
                        ToggleButton:
                            id: btn_entrada
                            text: 'ENTRADA DE MERCANCÍA  (+)'
                            group: 'modo'
                            state: 'down'
                            allow_no_selection: False
                            font_size: '14sp'
                            bold: True
                            halign: 'center'
                            text_size: self.width - dp(10), None
                            background_down: ''
                            color: (1, 1, 1, 1) if self.state == 'down' else TXT
                            background_color: GRN if self.state == 'down' else BORDER
                            on_state: app.actualizar_modo()
                        ToggleButton:
                            id: btn_salida
                            text: 'SALIDA / USO / VENTA  (-)'
                            group: 'modo'
                            allow_no_selection: False
                            font_size: '14sp'
                            bold: True
                            halign: 'center'
                            text_size: self.width - dp(10), None
                            background_down: ''
                            color: (1, 1, 1, 1) if self.state == 'down' else TXT
                            background_color: RED if self.state == 'down' else BORDER
                            on_state: app.actualizar_modo()
                    ColorLabel:
                        id: lbl_modo
                        font_size: '14sp'
                    BoxLayout:
                        size_hint_y: None
                        height: dp(46)
                        spacing: dp(6)
                        Label:
                            text: 'Cantidad por lectura:'
                            font_size: '14sp'
                            halign: 'left'
                            valign: 'middle'
                            text_size: self.size
                        Button:
                            text: '-'
                            font_size: '24sp'
                            bold: True
                            size_hint_x: None
                            width: dp(52)
                            on_release: app.cant_scan_delta(-1)
                        TextInput:
                            id: cant_scan
                            text: '1'
                            multiline: False
                            input_filter: 'int'
                            input_type: 'number'
                            halign: 'center'
                            font_size: '18sp'
                            size_hint_x: None
                            width: dp(64)
                            write_tab: False
                        Button:
                            text: '+'
                            font_size: '24sp'
                            bold: True
                            size_hint_x: None
                            width: dp(52)
                            on_release: app.cant_scan_delta(1)
                    BoxLayout:
                        size_hint_y: None
                        height: dp(56)
                        spacing: dp(6)
                        TextInput:
                            id: entry
                            hint_text: 'Escanea el código de barras o escríbelo'
                            multiline: False
                            font_size: '18sp'
                            halign: 'center'
                            write_tab: False
                            text_validate_unfocus: False
                            on_text_validate: app.al_escanear()
                        BtnRose:
                            text: 'OK'
                            font_size: '18sp'
                            size_hint_x: None
                            width: dp(74)
                            on_release: app.al_escanear()
                    ColorLabel:
                        id: lbl_resultado
                        text: 'Listo para escanear'
                        font_size: '15sp'
                    ColorLabel:
                        id: lbl_alerta
                        text: 'Sin alertas de vencimiento'
                        font_size: '16sp'
                        color: 0.45, 0.45, 0.45, 1
                    Label:
                        text: 'Últimas acciones'
                        size_hint_y: None
                        height: dp(24)
                        bold: True
                        halign: 'left'
                        text_size: self.size
                        color: PLUM
                    ScrollView:
                        GridLayout:
                            id: log_box
                            cols: 1
                            size_hint_y: None
                            height: self.minimum_height
                            spacing: dp(2)
            # ================= INVENTARIO =================
            Screen:
                name: 'inv'
                BoxLayout:
                    orientation: 'vertical'
                    padding: dp(10)
                    spacing: dp(6)
                    BoxLayout:
                        size_hint_y: None
                        height: dp(46)
                        spacing: dp(6)
                        TextInput:
                            id: busqueda
                            hint_text: 'Buscar nombre, marca, tono, categoría o código'
                            multiline: False
                            font_size: '15sp'
                            write_tab: False
                            on_text: app.refrescar_inventario()
                        Button:
                            text: 'Limpiar'
                            size_hint_x: None
                            width: dp(80)
                            on_release: root.ids.busqueda.text = ''
                    BoxLayout:
                        size_hint_y: None
                        height: dp(44)
                        spacing: dp(6)
                        Label:
                            text: 'Mostrar:'
                            size_hint_x: None
                            width: dp(64)
                            font_size: '14sp'
                        Spinner:
                            id: filtro
                            text: 'Todos'
                            values: ['Todos', 'Por vencer', 'Vencidos', 'Sin stock']
                            font_size: '14sp'
                            on_text: app.refrescar_inventario()
                        BtnRose:
                            text: '+ NUEVO COSMÉTICO'
                            font_size: '13sp'
                            size_hint_x: 1.3
                            on_release: app.nuevo_producto()
                    RecycleView:
                        id: rv
                        viewclass: 'ProductoRow'
                        RecycleBoxLayout:
                            default_size: None, dp(100)
                            default_size_hint: 1, None
                            size_hint_y: None
                            height: self.minimum_height
                            orientation: 'vertical'
                            spacing: dp(4)
                    ColorLabel:
                        id: lbl_estado
                        font_size: '12sp'
                    GridLayout:
                        cols: 2
                        size_hint_y: None
                        height: dp(84)
                        spacing: dp(4)
                        canvas.before:
                            Color:
                                rgba: CARD
                            RoundedRectangle:
                                pos: self.pos
                                size: self.size
                                radius: [dp(8)]
                        Label:
                            id: tot_unidades
                            markup: True
                            halign: 'center'
                            font_size: '12sp'
                            color: TXT
                        Label:
                            id: tot_inversion
                            markup: True
                            halign: 'center'
                            font_size: '12sp'
                            color: TXT
                        Label:
                            id: tot_venta
                            markup: True
                            halign: 'center'
                            font_size: '12sp'
                            color: TXT
                        Label:
                            id: tot_ganancia
                            markup: True
                            halign: 'center'
                            font_size: '12sp'
                            color: OKV
                    BoxLayout:
                        size_hint_y: None
                        height: dp(42)
                        spacing: dp(6)
                        Button:
                            text: 'EXPORTAR CSV'
                            font_size: '13sp'
                            bold: True
                            on_release: app.exportar_csv()
                        Button:
                            text: 'IMPRESORA DE STICKERS'
                            font_size: '13sp'
                            bold: True
                            on_release: app.configurar_stickers()
            # ================= FACTURAS =================
            Screen:
                name: 'fac'
                BoxLayout:
                    orientation: 'vertical'
                    padding: dp(10)
                    spacing: dp(6)
                    BoxLayout:
                        size_hint_y: None
                        height: dp(46)
                        spacing: dp(6)
                        ToggleButton:
                            id: fac_venta
                            text: 'VENTA  (salida)'
                            group: 'tipo_fac'
                            state: 'down'
                            allow_no_selection: False
                            font_size: '14sp'
                            bold: True
                            background_down: ''
                            color: (1, 1, 1, 1) if self.state == 'down' else TXT
                            background_color: RED if self.state == 'down' else BORDER
                            on_state: app.fac_cambiar_tipo()
                        ToggleButton:
                            id: fac_compra
                            text: 'COMPRA  (entrada)'
                            group: 'tipo_fac'
                            allow_no_selection: False
                            font_size: '14sp'
                            bold: True
                            background_down: ''
                            color: (1, 1, 1, 1) if self.state == 'down' else TXT
                            background_color: GRN if self.state == 'down' else BORDER
                            on_state: app.fac_cambiar_tipo()
                    TextInput:
                        id: fac_cliente
                        hint_text: 'Cliente (opcional)'
                        multiline: False
                        size_hint_y: None
                        height: dp(44)
                        font_size: '16sp'
                        write_tab: False
                    BoxLayout:
                        size_hint_y: None
                        height: dp(50)
                        spacing: dp(6)
                        TextInput:
                            id: fac_entry
                            hint_text: 'Escanea el código o escribe el nombre'
                            multiline: False
                            font_size: '16sp'
                            write_tab: False
                            text_validate_unfocus: False
                            on_text_validate: app.fac_agregar()
                        BtnRose:
                            text: 'AGREGAR'
                            font_size: '14sp'
                            size_hint_x: None
                            width: dp(96)
                            on_release: app.fac_agregar()
                    ColorLabel:
                        id: fac_msg
                        text: 'Agrega productos a la factura'
                        font_size: '13sp'
                    ScrollView:
                        GridLayout:
                            id: fac_items
                            cols: 1
                            size_hint_y: None
                            height: self.minimum_height
                            spacing: dp(4)
                    ColorLabel:
                        id: fac_total
                        text: 'TOTAL: C$0.00'
                        font_size: '18sp'
                    BoxLayout:
                        size_hint_y: None
                        height: dp(54)
                        spacing: dp(5)
                        Button:
                            text: 'VACIAR'
                            font_size: '12sp'
                            bold: True
                            size_hint_x: 0.7
                            on_release: app.fac_vaciar()
                        Button:
                            text: 'HISTORIAL'
                            font_size: '12sp'
                            bold: True
                            on_release: app.fac_historial()
                        Button:
                            text: 'DATOS Y PAGO'
                            font_size: '12sp'
                            bold: True
                            on_release: app.fac_datos_popup()
                        BtnOk:
                            text: 'GUARDAR'
                            font_size: '13sp'
                            on_release: app.fac_facturar()
            # ================= ESCÁNER BLUETOOTH =================
            Screen:
                name: 'bt'
                ScrollView:
                    do_scroll_x: False
                    GridLayout:
                        cols: 1
                        size_hint_y: None
                        height: self.minimum_height
                        padding: dp(12)
                        spacing: dp(6)
                        ColorLabel:
                            text: 'Escáner HID (teclado): listo'
                            bg_color: OKV
                            color: 1, 1, 1, 1
                            font_size: '14sp'
                        Titulo:
                            text: '1) Probar el escáner (no modifica el inventario)'
                        Ayuda:
                            text: 'Escanea cualquier código:'
                        TextInput:
                            id: bt_entry
                            hint_text: 'Escanea o escribe aquí'
                            multiline: False
                            size_hint_y: None
                            height: dp(52)
                            font_size: '18sp'
                            write_tab: False
                            text_validate_unfocus: False
                            on_text_validate: app.bt_probar()
                        ColorLabel:
                            id: bt_result
                            text: 'Aún no se ha leído nada.'
                            font_size: '15sp'
                        Ayuda:
                            text: 'Si al escanear no aparece nada: el escáner no está emparejado/conectado por Bluetooth en Android o está en un modo distinto al de teclado. Si aparecen caracteres raros o letras cambiadas: revisa el idioma del teclado del teléfono y que no esté activa la tecla Bloq Mayús.'
                        Titulo:
                            text: '2) Cómo emparejar el escáner en Android'
                        Ayuda:
                            text: 'Ajustes > Bluetooth > Buscar dispositivos. Pon el escáner en modo emparejamiento (suele parpadear en azul) y elígelo en la lista. En modo HID el teléfono lo trata como un teclado y esta aplicación lo detecta sola. Conviene configurar el escáner para que añada Enter al final de cada lectura (es lo habitual).'
                        Titulo:
                            text: '3) Modos del escáner'
                        Ayuda:
                            text: 'HID (teclado): modo recomendado. Funciona con cualquier escáner Bluetooth o USB (con adaptador OTG). Nota: en Android el modo serie (SPP) no se usa; configura el escáner como teclado.'
                        Ayuda:
                            text: 'Los códigos de configuración exactos están en el manual de cada escáner; varían según el modelo y el firmware.'
            # ================= IMPRESORA Y NEGOCIO =================
            Screen:
                name: 'cfg'
                ScrollView:
                    do_scroll_x: False
                    GridLayout:
                        id: cfg_box
                        cols: 1
                        size_hint_y: None
                        height: self.minimum_height
                        padding: dp(12)
                        spacing: dp(6)
            # ================= CONTRASEÑA =================
            Screen:
                name: 'pw'
                ScrollView:
                    do_scroll_x: False
                    GridLayout:
                        id: pw_box
                        cols: 1
                        size_hint_y: None
                        height: self.minimum_height
                        padding: dp(12)
                        spacing: dp(8)
        # ---------- Barra de navegación ----------
        BoxLayout:
            size_hint_y: None
            height: dp(58)
            canvas.before:
                Color:
                    rgba: PLUM
                Rectangle:
                    pos: self.pos
                    size: self.size
            NavBtn:
                text: 'ESCÁNER'
                key: 'scan'
            NavBtn:
                text: 'INVENTARIO'
                key: 'inv'
            NavBtn:
                text: 'FACTURAS'
                key: 'fac'
            NavBtn:
                text: 'ESCÁNER BLUETOOTH'
                key: 'bt'
            NavBtn:
                text: 'NEGOCIO E IMPRESIÓN'
                key: 'cfg'
            NavBtn:
                text: 'CONTRASEÑA'
                key: 'pw'
"""


class Root(BoxLayout):
    pass


# --------------------------------------------------------------------------
# Aplicación principal
# --------------------------------------------------------------------------
class InventarioApp(App):
    title = "Inventario de Cosméticos"
    pantalla = StringProperty("scan")                       # pestaña activa (resalta la barra)
    negocio_titulo = StringProperty("Inventario de Cosméticos")
    subtitulo = StringProperty("Control de inventario · facturas · escáner")

    def build(self):
        Window.clearcolor = hexc(BG_APP)
        Window.softinput_mode = "resize"
        self.db = Database(os.path.join(self.user_data_dir, DB_NAME))
        self.cfg = self.db.leer_config()
        self._aplicar_config()
        self.dialogos = 0
        self._flash_ev = None
        self.carrito = []
        self._desbloqueo_hasta = 0.0
        self.fac_datos = self._datos_factura_vacios()
        Builder.load_string(KV)
        return Root()

    def on_start(self):
        self.actualizar_modo()
        self.refrescar_inventario()
        self._construir_cfg()
        self._construir_pw()
        self._fac_refrescar()
        Clock.schedule_once(self.reenfocar, 0.3)

    def _aplicar_config(self):
        """Pasa los ajustes guardados a las variables que usan las facturas."""
        global NEGOCIO, DIRECCION, TELEFONO, MONEDA, RUC, MENSAJE_FINAL
        c = self.cfg
        NEGOCIO = c.get("negocio") or "Mi Tienda de Cosméticos"
        DIRECCION = c.get("direccion", "")
        TELEFONO = c.get("telefono", "")
        RUC = c.get("ruc", "")
        MONEDA = c.get("moneda") or "C$"
        MENSAJE_FINAL = c.get("mensaje") or "¡Gracias por su compra!"
        self.negocio_titulo = NEGOCIO

    # ---------------- Navegación ----------------
    def ir(self, pantalla):
        self.pantalla = pantalla
        self.root.ids.sm.current = pantalla
        if pantalla == "inv":
            self.refrescar_inventario()
        elif pantalla == "pw":
            self._construir_pw()
        elif pantalla == "fac":
            self._fac_refrescar()
            Clock.schedule_once(self.reenfocar, 0.1)
        else:
            Clock.schedule_once(self.reenfocar, 0.1)

    def reenfocar(self, *_):
        if self.root is None or self.dialogos > 0:
            return
        if self.root.ids.sm.current == "scan":
            self.root.ids.entry.focus = True
        elif self.root.ids.sm.current == "fac":
            self.root.ids.fac_entry.focus = True
        elif self.root.ids.sm.current == "bt":
            self.root.ids.bt_entry.focus = True

    # ---------------- Pestaña Escáner ----------------
    @property
    def modo(self):
        return "entrada" if self.root.ids.btn_entrada.state == "down" else "salida"

    def actualizar_modo(self):
        if self.root is None or "lbl_modo" not in self.root.ids:
            return
        lbl = self.root.ids.lbl_modo
        if self.modo == "entrada":
            lbl.text = "MODO ACTIVO: ENTRADA — cada lectura SUMA al stock"
            lbl.bg_color = hexc(COLOR_ENTRADA)
        else:
            lbl.text = "MODO ACTIVO: SALIDA — cada lectura RESTA del stock"
            lbl.bg_color = hexc(COLOR_SALIDA)
        lbl.color = (1, 1, 1, 1)
        Clock.schedule_once(self.reenfocar, 0.1)

    def _cantidad(self):
        """Cantidad por lectura (mínimo 1)."""
        try:
            n = int(self.root.ids.cant_scan.text or 1)
        except ValueError:
            n = 1
        return max(1, n)

    def cant_scan_delta(self, delta):
        self.root.ids.cant_scan.text = str(max(1, self._cantidad() + delta))

    def al_escanear(self, *_):
        entry = self.root.ids.entry
        codigo = limpiar_codigo(entry.text)
        entry.text = ""
        if codigo:
            self.procesar_codigo(codigo)
        Clock.schedule_once(self.reenfocar, 0.15)

    def procesar_codigo(self, codigo):
        if not self._autorizado(lambda: self.procesar_codigo(codigo)):
            return
        cant = self._cantidad()
        row = self.db.obtener(codigo)
        if row is None:
            if self.modo == "entrada":
                self._alta_desde_escaner(codigo, cant)
            else:
                msg = f"Código no registrado: {codigo} (cambia a ENTRADA para darlo de alta)"
                self.registrar(msg, "error")
                self._resultado(f"NO REGISTRADO: {codigo}", "#a30000", "white")
                vibrar(250)
            return

        stock = row["cantidad_stock"]
        etiqueta = etiqueta_producto(row)
        self._mostrar_alerta_vencimiento(etiqueta, row["fecha_vencimiento"])

        if self.modo == "entrada":
            nuevo = stock + cant
            self.db.set_stock(codigo, nuevo)
            self.registrar(f"{etiqueta} - Entrada +{cant} - Stock actual: {nuevo}", "entrada")
            self._resultado(f"{etiqueta}\nENTRADA +{cant}  ->  Stock actual: {nuevo}",
                            COLOR_ENTRADA, "white")
            vibrar(50)
        else:
            if stock < cant:
                self.registrar(f"SIN STOCK: {etiqueta} - No se puede restar {cant} "
                               f"(Stock actual: {stock})", "error")
                self._resultado(f"SIN STOCK SUFICIENTE: {etiqueta}\nStock actual: {stock}",
                                "#a30000", "white")
                vibrar(250)
            else:
                nuevo = stock - cant
                self.db.set_stock(codigo, nuevo)
                self.registrar(f"{etiqueta} - Salida -{cant} - Stock actual: {nuevo}", "salida")
                self._resultado(f"{etiqueta}\nSALIDA -{cant}  ->  Stock actual: {nuevo}",
                                COLOR_SALIDA, "white")
                vibrar(50)
        self.refrescar_inventario()

    def _alta_desde_escaner(self, codigo, cant=1):
        vibrar(150)
        self._resultado(f"Código nuevo: {codigo} - completa el registro", COLOR_AZUL, "white")

        def guardar(d):
            d["codigo"] = codigo
            self.db.insertar(d)
            etiqueta = etiqueta_dict(d)
            msg = f"Alta nueva: {etiqueta} - Stock inicial: {d['stock']}"
            self.registrar(msg, "alta")
            self._resultado(f"ALTA NUEVA: {etiqueta}\nStock inicial: {d['stock']}",
                            COLOR_AZUL, "white")
            self._mostrar_alerta_vencimiento(etiqueta, d["vencimiento"])
            self.refrescar_inventario()
            return None

        def cancelar():
            self._resultado(f"Alta cancelada para el código {codigo}", COLOR_NEUTRO, "#333333")

        ProductoPopup(self, "Cosmético no registrado - Alta nueva",
                      {"codigo": codigo, "stock": cant}, True, guardar, None, cancelar).open()

    # ---------------- Avisos visuales ----------------
    def _resultado(self, texto, bg, fg):
        lbl = self.root.ids.lbl_resultado
        lbl.text = texto
        lbl.bg_color = hexc(bg)
        lbl.color = _color(fg)

    def _mostrar_alerta_vencimiento(self, etiqueta, fecha):
        if self._flash_ev:
            self._flash_ev.cancel()
            self._flash_ev = None
        lbl = self.root.ids.lbl_alerta
        d = dias_para_vencer(fecha)
        if d is None or d > DIAS_ALERTA:
            lbl.text = "Sin alertas de vencimiento"
            lbl.bg_color = hexc(COLOR_NEUTRO)
            lbl.color = (0.45, 0.45, 0.45, 1)
            return
        if d < 0:
            texto = f"¡PRODUCTO VENCIDO! Venció el {fecha} (hace {-d} días)\n{etiqueta}"
            c1, c2 = hexc("#b00020"), hexc("#ff5c5c")
        elif d == 0:
            texto = f"¡VENCE HOY! ({fecha})\n{etiqueta}"
            c1, c2 = hexc("#e65100"), hexc("#ffb347")
        else:
            texto = f"PRÓXIMO A VENCER: faltan {d} días ({fecha})\n{etiqueta}"
            c1, c2 = hexc("#e65100"), hexc("#ffb347")
        lbl.text = texto
        lbl.color = (1, 1, 1, 1)
        vibrar(300)
        estado = {"n": 8}

        def parpadeo(dt):
            lbl.bg_color = c1 if estado["n"] % 2 == 0 else c2
            estado["n"] -= 1
            if estado["n"] < 0:
                lbl.bg_color = c1
                self._flash_ev = None
                return False

        lbl.bg_color = c1
        self._flash_ev = Clock.schedule_interval(parpadeo, 0.25)

    def registrar(self, texto, tag):
        colores = {"entrada": "#1e7a45", "salida": "#b23a36", "error": "#d00000",
                   "alta": COLOR_AZUL}
        hora = datetime.now().strftime("%H:%M:%S")
        lbl = Label(text=f"[b]{hora}[/b]  {esc(texto)}", markup=True, size_hint_y=None,
                    halign="left", valign="middle", font_size="12sp",
                    color=hexc(colores.get(tag, "#333333")))
        lbl.bind(width=lambda w, v: setattr(w, "text_size", (v, None)))
        lbl.bind(texture_size=lambda w, s: setattr(w, "height", s[1] + dp(8)))
        caja = self.root.ids.log_box
        caja.add_widget(lbl, index=len(caja.children))   # el más nuevo arriba
        while len(caja.children) > MAX_LOG:
            caja.remove_widget(caja.children[0])

    # ---------------- Pestaña Inventario ----------------
    def _fila(self, r):
        stock = r["cantidad_stock"]
        costo = r["precio_costo"] or 0.0
        publico = r["precio_publico"] or 0.0
        d = dias_para_vencer(r["fecha_vencimiento"])
        fg = hexc(TXT)
        if d is not None and d < 0:
            bg, fg = hexc(FILA_VENCIDO[0]), hexc(FILA_VENCIDO[1])
        elif d is not None and d <= DIAS_ALERTA:
            bg, fg = hexc(FILA_PRONTO[0]), hexc(FILA_PRONTO[1])
        elif stock == 0:
            bg, fg = hexc(FILA_SINSTOCK[0]), hexc(FILA_SINSTOCK[1])
        else:
            bg = [1, 1, 1, 1]
        sub = "  ·  ".join(x for x in (r["tono_color"], r["categoria"]) if x)
        texto = (f"[b]{esc(r['marca'] + ' ' + r['nombre_producto'])}[/b]\n"
                 f"{esc(sub)}\n"
                 f"Público {fmt_dinero(publico)}  |  Ganancia {fmt_dinero((publico - costo) * stock)}\n"
                 f"{esc(estado_vencimiento(r['fecha_vencimiento']))}  |  {esc(r['codigo_barras'])}")
        return {"codigo": r["codigo_barras"], "texto": texto, "stock": stock, "bg": bg,
                "fg": fg}

    def _filas_filtradas(self):
        """Productos que coinciden con la búsqueda y con el filtro (Todos / Por vencer...)."""
        ids = self.root.ids
        filas = self.db.buscar(ids.busqueda.text)
        filtro = ids.filtro.text
        if filtro == "Todos":
            return filas
        salida = []
        for r in filas:
            d = dias_para_vencer(r["fecha_vencimiento"])
            if filtro == "Por vencer" and d is not None and 0 <= d <= DIAS_ALERTA:
                salida.append(r)
            elif filtro == "Vencidos" and d is not None and d < 0:
                salida.append(r)
            elif filtro == "Sin stock" and r["cantidad_stock"] == 0:
                salida.append(r)
        return salida

    def refrescar_inventario(self, *_):
        if self.root is None or "rv" not in self.root.ids:
            return
        ids = self.root.ids
        filas = self._filas_filtradas()
        ids.rv.data = [self._fila(r) for r in filas]
        self._totales(filas)
        por_vencer = vencidos = sin_stock = 0
        for r in filas:
            d = dias_para_vencer(r["fecha_vencimiento"])
            if d is not None and d < 0:
                vencidos += 1
            elif d is not None and d <= DIAS_ALERTA:
                por_vencer += 1
            if r["cantidad_stock"] == 0:
                sin_stock += 1
        unidades = sum(r["cantidad_stock"] for r in filas)
        self._estado(f"Productos: {len(filas)}  |  Unidades: {unidades}  |  Por vencer: "
                     f"{por_vencer}  |  Vencidos: {vencidos}  |  Sin stock: {sin_stock}",
                     COLOR_NEUTRO, "#333333")

    # ---------------- Exportar inventario a CSV ----------------
    def exportar_csv(self):
        filas = self._filas_filtradas()
        if not filas:
            self._popup_info("Exportar", "No hay productos para exportar.")
            return
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["Código", "Marca", "Producto", "Tono/Color", "Categoría", "Stock",
                    "Vencimiento", "Estado", "Precio de venta", "Precio de costo"])
        for r in filas:
            w.writerow([r["codigo_barras"], r["marca"], r["nombre_producto"],
                        r["tono_color"] or "", r["categoria"] or "", r["cantidad_stock"],
                        r["fecha_vencimiento"] or "", estado_vencimiento(r["fecha_vencimiento"]),
                        f"{(r['precio_publico'] or 0.0):.2f}", f"{(r['precio_costo'] or 0.0):.2f}"])
        contenido = buf.getvalue()
        ruta = guardar_archivo_texto(f"inventario_{date.today().isoformat()}.csv",
                                     contenido, self.user_data_dir)
        donde = f"Inventario guardado en:\n{ruta}" if ruta else "No se pudo guardar el archivo."
        self._popup_info("Exportado" if ruta else "No se pudo guardar",
                         f"{donde}\n\nPuedes compartirlo (WhatsApp, correo, Drive...).",
                         [("Compartir", lambda: compartir_texto("Inventario", contenido))])

    def _totales(self, filas):
        ids = self.root.ids
        unidades = inversion = venta = 0
        for r in filas:
            s = r["cantidad_stock"]
            unidades += s
            inversion += (r["precio_costo"] or 0.0) * s
            venta += (r["precio_publico"] or 0.0) * s
        ganancia = venta - inversion
        ids.tot_unidades.text = f"Unidades\n[b][size=17sp]{unidades:,}[/size][/b]"
        ids.tot_inversion.text = f"Inversión (costo)\n[b][size=17sp]{fmt_dinero(inversion)}[/size][/b]"
        ids.tot_venta.text = f"Valor de venta\n[b][size=17sp]{fmt_dinero(venta)}[/size][/b]"
        ids.tot_ganancia.text = f"GANANCIA TOTAL\n[b][size=17sp]{fmt_dinero(ganancia)}[/size][/b]"
        ids.tot_ganancia.color = hexc(OK_VERDE) if ganancia >= 0 else hexc("#b23a36")

    def _estado(self, texto, bg, fg):
        lbl = self.root.ids.lbl_estado
        lbl.text = texto
        lbl.bg_color = hexc(bg)
        lbl.color = hexc(fg)

    def cambiar_stock(self, codigo, delta):
        """Botones + / - de cada producto: un toque suma o resta 1."""
        if not self._autorizado(lambda: self.cambiar_stock(codigo, delta)):
            return
        row = self.db.obtener(codigo)
        if row is None:
            return
        etiqueta = etiqueta_producto(row)
        stock = row["cantidad_stock"]
        if delta < 0 and stock <= 0:
            msg = f"SIN STOCK: {etiqueta} - No se puede restar"
            self.registrar(msg, "error")
            self._estado(msg, "#a30000", "#ffffff")
            vibrar(250)
            return
        nuevo = stock + delta
        self.db.set_stock(codigo, nuevo)
        tipo = "entrada" if delta > 0 else "salida"
        msg = f"Manual: {etiqueta} - {'Entrada' if delta > 0 else 'Salida'} - Stock Actual: {nuevo}"
        self.registrar(msg, tipo)
        self._estado(msg, COLOR_ENTRADA if delta > 0 else COLOR_SALIDA, "#ffffff")
        vibrar(30)

        # Actualiza solo esa fila (no mueve el scroll) y los totales
        rv = self.root.ids.rv
        fila = self._fila(self.db.obtener(codigo))
        for item in rv.data:
            if item["codigo"] == codigo:
                item.update(fila)
                break
        rv.refresh_from_data()
        self._totales(self._filas_filtradas())

    @staticmethod
    def _datos_dialogo(r):
        return {"codigo": r["codigo_barras"], "marca": r["marca"], "nombre": r["nombre_producto"],
                "tono": r["tono_color"] or "", "categoria": r["categoria"] or CATEGORIAS[0],
                "stock": r["cantidad_stock"], "vencimiento": r["fecha_vencimiento"] or "",
                "costo": r["precio_costo"] or 0.0, "publico": r["precio_publico"] or 0.0}

    def nuevo_producto(self):
        if not self._autorizado(self.nuevo_producto):
            return
        def guardar(d):
            if self.db.obtener(d["codigo"]):
                return "Ya existe un producto con ese código de barras."
            self.db.insertar(d)
            self.registrar(f"Alta manual: {etiqueta_dict(d)} - Stock inicial: {d['stock']}", "alta")
            self.refrescar_inventario()
            return None

        ProductoPopup(self, "Nuevo cosmético", None, False, guardar).open()

    def editar_producto(self, codigo):
        if not self._autorizado(lambda: self.editar_producto(codigo)):
            return
        r = self.db.obtener(codigo)
        if r is None:
            return

        def guardar(d):
            d["codigo"] = codigo
            self.db.actualizar(d)
            self.registrar(f"Editado: {etiqueta_dict(d)} - Stock: {d['stock']}", "alta")
            self.refrescar_inventario()
            return None

        def borrar():
            self.db.eliminar(codigo)
            self.registrar(f"Eliminado: {etiqueta_producto(r)}", "error")
            self.refrescar_inventario()

        pop = ProductoPopup(self, "Editar cosmético", self._datos_dialogo(r), True,
                            guardar, borrar)
        stickers.agregar_boton_sticker(pop, self, codigo)
        pop.open()

    # ---------------- Stickers (impresora térmica Bluetooth) ----------------
    def configurar_stickers(self):
        stickers.abrir_configuracion(self)

    @staticmethod
    def formatear_precio(valor):
        return fmt_dinero(valor)

    def on_pause(self):
        self._desbloqueo_hasta = 0.0     # al salir de la app se vuelve a pedir la contraseña
        stickers.cerrar_conexion()     # libera la impresora al salir de la app
        return True

    def on_stop(self):
        stickers.cerrar_conexion(forzar=True)

    # ---------------- Pestaña Factura ----------------
    def _fac_msg(self, texto, error=False):
        lbl = self.root.ids.fac_msg
        lbl.text = texto
        lbl.bg_color = hexc("#f8d7da") if error else hexc(COLOR_NEUTRO)
        lbl.color = (0.2, 0.2, 0.2, 1)

    def _popup_info(self, titulo, mensaje, extras=None):
        """Aviso con botón OK. extras: lista de (texto, función) con botones adicionales."""
        box = BoxLayout(orientation="vertical", spacing=dp(10), padding=dp(10))
        lbl = Label(text=mensaje, halign="center", valign="middle")
        lbl.bind(size=lambda w, s: setattr(w, "text_size", s))
        box.add_widget(lbl)
        pop = Popup(title=titulo, content=box, size_hint=(0.9, 0.45))
        fila = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(8))
        for texto, fn in (extras or []):
            fila.add_widget(Button(text=texto, font_size="16sp", bold=True,
                                   color=(1, 1, 1, 1), background_color=hexc(ROSE),
                                   on_release=lambda *_, f=fn: f()))
        fila.add_widget(Button(text="OK", font_size="16sp",
                               on_release=lambda *_: pop.dismiss()))
        box.add_widget(fila)
        pop.open()

    def fac_agregar(self, *_):
        entry = self.root.ids.fac_entry
        texto = entry.text.strip()
        entry.text = ""
        if texto:
            row = self.db.obtener(texto)            # primero por código de barras
            if row is not None:
                self._fac_poner(row)
            else:                                   # si no, por nombre / marca / tono
                coincidencias = self.db.buscar(texto)
                if len(coincidencias) == 1:
                    self._fac_poner(coincidencias[0])
                elif not coincidencias:
                    if self.fac_tipo == "COMPRA" and " " not in texto and len(texto) >= 4:
                        self._fac_crear_y_agregar(texto)
                    else:
                        self._fac_msg(f"No se encontró: {texto}", True)
                        vibrar(250)
                else:
                    self._fac_elegir(coincidencias[:8])
        Clock.schedule_once(self.reenfocar, 0.15)

    def _fac_elegir(self, rows):
        caja = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(8))
        pop = Popup(title="Elige el producto", content=caja, size_hint=(0.94, 0.75))
        for r in rows:
            btn = Button(text=f"{etiqueta_producto(r)}  (stock {r['cantidad_stock']})",
                         font_size="14sp", halign="center", valign="middle",
                         on_release=lambda *_, row=r: (pop.dismiss(), self._fac_poner(row)))
            btn.bind(size=lambda w, s: setattr(w, "text_size", (s[0] - dp(12), None)))
            caja.add_widget(btn)
        caja.add_widget(Button(text="Cancelar", size_hint_y=None, height=dp(48),
                               on_release=lambda *_: pop.dismiss()))
        pop.open()

    def _fac_poner(self, row):
        codigo = row["codigo_barras"]
        stock = row["cantidad_stock"]
        venta = self.fac_tipo == "VENTA"      # solo la venta está limitada por el stock
        for it in self.carrito:
            if it["codigo"] == codigo:
                if venta and it["cantidad"] + 1 > stock:
                    self._fac_msg(f"Stock insuficiente: solo hay {stock}", True)
                    vibrar(250)
                    return
                it["cantidad"] += 1
                break
        else:
            if venta and stock <= 0:
                self._fac_msg(f"SIN STOCK: {etiqueta_producto(row)}", True)
                vibrar(250)
                return
            self.carrito.append({"codigo": codigo,
                                 "descripcion": etiqueta_producto(row),
                                 "precio": self._fac_precio_inicial(row),
                                 "cantidad": 1})
        self._fac_msg(f"Agregado: {etiqueta_producto(row)}", False)
        vibrar(40)
        self._fac_refrescar()

    def _fac_cambiar(self, item, delta):
        nuevo = item["cantidad"] + delta
        if nuevo <= 0:
            self.carrito.remove(item)
        else:
            row = self.db.obtener(item["codigo"])
            stock = row["cantidad_stock"] if row else 0
            if self.fac_tipo == "VENTA" and nuevo > stock:
                self._fac_msg(f"Stock insuficiente: solo hay {stock}", True)
                vibrar(250)
                return
            item["cantidad"] = nuevo
        self._fac_refrescar()

    def _fac_refrescar(self):
        if self.root is None or "fac_items" not in self.root.ids:
            return
        caja = self.root.ids.fac_items
        caja.clear_widgets()
        negro = hexc(TXT)
        for it in self.carrito:
            sub = it["precio"] * it["cantidad"]
            fila = BoxLayout(size_hint_y=None, height=dp(64), spacing=dp(4))
            info = InfoArea(text=f"[b]{esc(it['descripcion'])}[/b]\n"
                                 f"{fmt_dinero(it['precio'])} c/u  =  {fmt_dinero(sub)}"
                                 f"   [color=8e2c5e](toca: precio)[/color]",
                            markup=True, halign="left", valign="middle",
                            font_size="13sp", color=negro,
                            on_release=lambda *_, i=it: self._fac_editar_precio(i))
            info.bind(size=lambda w, s: setattr(w, "text_size", s))
            fila.add_widget(info)
            fila.add_widget(Button(text="-", font_size="26sp", bold=True, size_hint_x=None,
                                   width=dp(48), background_normal="", color=(1, 1, 1, 1),
                                   background_color=hexc(COLOR_SALIDA),
                                   on_release=lambda *_, i=it: self._fac_cambiar(i, -1)))
            fila.add_widget(Label(text=str(it["cantidad"]), size_hint_x=None, width=dp(34),
                                  bold=True, font_size="20sp", color=negro))
            fila.add_widget(Button(text="+", font_size="26sp", bold=True, size_hint_x=None,
                                   width=dp(48), background_normal="", color=(1, 1, 1, 1),
                                   background_color=hexc(COLOR_ENTRADA),
                                   on_release=lambda *_, i=it: self._fac_cambiar(i, 1)))
            fila.add_widget(Button(text="X", font_size="18sp", bold=True, size_hint_x=None,
                                   width=dp(42),
                                   on_release=lambda *_, i=it: self._fac_cambiar(i, -9999)))
            caja.add_widget(fila)
        lbl = self.root.ids.fac_total
        try:
            t = self._fac_totales()
        except ValueError:
            lbl.text = "Revisa el descuento (DATOS Y PAGO)"
            lbl.bg_color = hexc(DANGER)
            lbl.color = (1, 1, 1, 1)
            return
        texto = f"TOTAL: {fmt_dinero(t['total'])}"
        detalle = []
        if t["descuento"]:
            detalle.append(f"Desc. {fmt_dinero(t['descuento'])}")
        if t["iva"]:
            detalle.append(f"IVA {self._iva_porc():g}%: {fmt_dinero(t['iva'])}")
        recibido = self._fac_recibido()
        if recibido > 0 and self.fac_tipo == "VENTA":
            if recibido >= t["total"]:
                detalle.append(f"Cambio: {fmt_dinero(recibido - t['total'])}")
            else:
                detalle.append(f"Falta: {fmt_dinero(t['total'] - recibido)}")
        if detalle:
            texto += "\n[size=13sp]" + "   ".join(detalle) + "[/size]"
        lbl.markup = True
        lbl.text = texto
        lbl.bg_color = hexc(ROSE) if self.carrito else hexc(COLOR_NEUTRO)
        lbl.color = (1, 1, 1, 1) if self.carrito else (0.3, 0.3, 0.3, 1)

    # ---------------- Compra / Venta ----------------
    @property
    def fac_tipo(self):
        if self.root is None or "fac_venta" not in self.root.ids:
            return "VENTA"
        return "VENTA" if self.root.ids.fac_venta.state == "down" else "COMPRA"

    @staticmethod
    def _datos_factura_vacios():
        return {"numero": "", "fecha": "", "notas": "", "forma_pago": FORMAS_PAGO[0],
                "descuento": "", "recibido": "", "referencia": "", "vendedor": ""}

    def _fac_precio_inicial(self, row):
        if self.fac_tipo == "COMPRA":
            return row["precio_costo"] or 0.0
        return row["precio_publico"] or 0.0

    def fac_cambiar_tipo(self, *_):
        if self.root is None or "fac_msg" not in self.root.ids:
            return
        compra = self.fac_tipo == "COMPRA"
        self.root.ids.fac_cliente.hint_text = ("Proveedor (opcional)" if compra
                                               else "Cliente (opcional)")
        for it in self.carrito:          # la compra usa el costo; la venta, el precio público
            row = self.db.obtener(it["codigo"])
            if row is not None:
                it["precio"] = self._fac_precio_inicial(row)
        self._fac_msg("COMPRA: cada línea SUMA al stock (precio de costo)." if compra
                      else "VENTA: cada línea RESTA del stock (precio público).", False)
        self._fac_refrescar()

    def _iva_porc(self):
        if self.fac_tipo != "VENTA":
            return 0.0
        try:
            return max(0.0, float(str(self.cfg.get("iva", "0")).replace(",", ".") or 0))
        except ValueError:
            return 0.0

    def _fac_recibido(self):
        try:
            return parsear_precio(self.fac_datos.get("recibido", ""))
        except ValueError:
            return 0.0

    def _fac_totales(self):
        """Totales del carrito con el descuento y el IVA vigentes. Lanza ValueError."""
        desc = parsear_precio(self.fac_datos.get("descuento", ""))
        lineas = [(i["cantidad"], i["precio"]) for i in self.carrito]
        return calcular_totales(lineas, desc, self._iva_porc(),
                                self.cfg.get("iva_incluido", "1") == "1")

    def _fac_editar_precio(self, item):
        caja = BoxLayout(orientation="vertical", spacing=dp(10), padding=dp(10))
        caja.add_widget(Label(text=item["descripcion"], halign="center", valign="middle",
                              font_size="14sp"))
        entrada = TextInput(text=f"{item['precio']:.2f}", multiline=False, input_type="number",
                            size_hint_y=None, height=dp(48), font_size="18sp",
                            halign="center", write_tab=False)
        caja.add_widget(entrada)
        pop = Popup(title="Precio unitario", content=caja, size_hint=(0.9, 0.4))

        def aceptar(*_):
            try:
                item["precio"] = parsear_precio(entrada.text)
            except ValueError:
                entrada.text = "Precio inválido"
                return
            pop.dismiss()
            self._fac_refrescar()

        fila = BoxLayout(size_hint_y=None, height=dp(50), spacing=dp(8))
        fila.add_widget(Button(text="Cancelar", on_release=lambda *_: pop.dismiss()))
        fila.add_widget(Button(text="Aceptar", bold=True, color=(1, 1, 1, 1),
                               background_color=hexc(ROSE), on_release=aceptar))
        caja.add_widget(fila)
        pop.open()

    def _fac_crear_y_agregar(self, codigo):
        """COMPRA de un código que no existe: ofrece darlo de alta y lo agrega a la factura."""
        if not self._autorizado(lambda: self._fac_crear_y_agregar(codigo)):
            return
        def crear():
            def guardar(d):
                d["codigo"] = codigo
                self.db.insertar(d)
                self.registrar(f"Alta nueva: {etiqueta_dict(d)} - Stock inicial: {d['stock']}",
                               "alta")
                self.refrescar_inventario()
                row = self.db.obtener(codigo)
                if row is not None:
                    self._fac_poner(row)
                return None

            ProductoPopup(self, "Cosmético nuevo", {"codigo": codigo, "stock": 0}, True,
                          guardar).open()

        confirmar("Producto no registrado", f"El código {codigo} no existe.\n¿Crearlo ahora?",
                  crear, "Sí, crearlo", ROSE)

    def fac_vaciar(self):
        self.carrito = []
        self.fac_datos = self._datos_factura_vacios()
        self._fac_refrescar()
        self._fac_msg("Factura vaciada", False)

    def fac_facturar_clasico(self):
        """Versión original (solo ventas, sin número ni IVA). Se conserva por compatibilidad."""
        if not self.carrito:
            self._fac_msg("Agrega al menos un producto a la factura.", True)
            return
        cliente = self.root.ids.fac_cliente.text.strip() or "Consumidor final"
        try:
            fid = self.db.crear_factura(cliente, self.carrito)
        except ValueError as e:
            self._fac_msg(str(e), True)
            vibrar(250)
            return
        unidades = sum(i["cantidad"] for i in self.carrito)
        total = sum(i["precio"] * i["cantidad"] for i in self.carrito)
        self.registrar(f"Factura #{fid:06d}: {unidades} unidades - Total {fmt_dinero(total)}",
                       "alta")
        self.carrito = []
        self.root.ids.fac_cliente.text = ""
        self._fac_refrescar()
        self.refrescar_inventario()
        self._fac_msg(f"Factura #{fid:06d} guardada. Abriendo impresión...", False)
        self.imprimir_factura(fid)

    def imprimir_factura(self, fid):
        fac, items = self.db.obtener_factura(fid)
        if fac is None:
            return

        def error(msg):
            try:
                Clipboard.copy(factura_texto(fac, items))
            except Exception:
                pass
            self._popup_info("No se pudo abrir la impresión",
                             f"{msg}\n\nEl texto de la factura se copió al portapapeles.")

        try:
            imprimir_html(factura_html(fac, items), f"Factura {fid:06d}", error)
        except Exception as e:
            error(str(e))

    def fac_historial_clasico(self):
        """Historial original (toca una factura para reimprimir). Se conserva por compatibilidad."""
        facs = self.db.listar_facturas(25)
        if not facs:
            self._popup_info("Historial", "Todavía no hay facturas.")
            return
        grid = GridLayout(cols=1, spacing=dp(4), size_hint_y=None)
        grid.bind(minimum_height=grid.setter("height"))
        pop = Popup(title="Facturas (toca una para reimprimir)", size_hint=(0.94, 0.8))
        for f in facs:
            grid.add_widget(Button(
                text=f"#{f['id']:06d}   {f['fecha']}\n{f['cliente']}  -  {fmt_dinero(f['total'])}",
                size_hint_y=None, height=dp(64), font_size="14sp", halign="center",
                on_release=lambda *_, fid=f["id"]: (pop.dismiss(), self.imprimir_factura(fid))))
        scroll = ScrollView()
        scroll.add_widget(grid)
        raiz = BoxLayout(orientation="vertical", spacing=dp(6))
        raiz.add_widget(scroll)
        raiz.add_widget(Button(text="Cerrar", size_hint_y=None, height=dp(48),
                               on_release=lambda *_: pop.dismiss()))
        pop.content = raiz
        pop.open()

    # ---------------- Guardar factura (compra / venta) ----------------
    def fac_datos_popup(self):
        def aplicar(v):
            self.fac_datos.update(v)
            self._fac_refrescar()

        FacturaDatosPopup(self, self.fac_tipo, self.fac_datos, aplicar).open()

    def fac_facturar(self):
        if not self._autorizado(self.fac_facturar):
            return
        if not self.carrito:
            self._fac_msg("Agrega al menos un producto a la factura.", True)
            return
        tipo = self.fac_tipo
        compra = tipo == "COMPRA"
        d = self.fac_datos
        fecha = d["fecha"].strip() or date.today().isoformat()
        try:
            datetime.strptime(fecha, "%Y-%m-%d")
        except ValueError:
            self._fac_msg("Fecha inválida. Usa AAAA-MM-DD en DATOS Y PAGO.", True)
            return
        numero = d["numero"].strip()
        if not numero:
            if compra:
                self._fac_msg("Escribe el número de la factura en DATOS Y PAGO.", True)
                return
            numero = self.db.numero_venta_libre()
        try:
            t = self._fac_totales()
        except ValueError as e:
            self._fac_msg(str(e), True)
            return
        recibido = self._fac_recibido()
        if not compra and 0 < recibido < t["total"]:
            self._fac_msg("Pago incompleto: lo recibido es menor que el total.", True)
            vibrar(250)
            return
        tercero = (self.root.ids.fac_cliente.text.strip()
                   or ("Proveedor" if compra else "Consumidor final"))

        preguntas = []
        if any(i["precio"] <= 0 for i in self.carrito):
            preguntas.append(("Productos sin precio",
                              "Hay productos con precio 0.00.\n\n¿Guardar así?"))
        if self.db.factura_duplicada(tipo, numero, tercero):
            preguntas.append(("Factura repetida",
                              "Ya hay una factura activa con ese número y proveedor/cliente.\n"
                              "Si la guardas, el stock se aplicará otra vez.\n\n"
                              "¿Guardar de todos modos?"))
        unidades = sum(i["cantidad"] for i in self.carrito)
        preguntas.append(("Confirmar",
                          f"La factura de {'compra' if compra else 'venta'} {numero} "
                          f"{'SUMARÁ al' if compra else 'RESTARÁ del'} stock {unidades} unidades "
                          f"en {len(self.carrito)} productos.\n"
                          f"Total: {fmt_dinero(t['total'])}  ({d['forma_pago']})\n\n¿Continuar?"))

        def paso(k=0):
            if k >= len(preguntas):
                self._fac_guardar(tipo, numero, tercero, fecha, t)
                return
            titulo, msg = preguntas[k]
            confirmar(titulo, msg, lambda: paso(k + 1), "Sí, continuar", COLOR_ENTRADA)

        paso()

    def _fac_guardar(self, tipo, numero, tercero, fecha, t):
        d = self.fac_datos
        compra = tipo == "COMPRA"
        pago = {"forma_pago": d["forma_pago"], "referencia": d["referencia"].strip(),
                "vendedor": d["vendedor"].strip(), "iva_porc": self._iva_porc(),
                "iva_incluido": self.cfg.get("iva_incluido", "1") == "1",
                "recibido": 0.0 if compra else self._fac_recibido(), "totales": t}
        try:
            fid = self.db.guardar_factura(
                tipo, numero, tercero, f"{fecha} {datetime.now().strftime('%H:%M')}",
                d["notas"].strip(), self.carrito, pago)
        except ValueError as e:
            self._fac_msg(str(e), True)
            vibrar(250)
            return
        unidades = sum(i["cantidad"] for i in self.carrito)
        self.registrar(f"Factura {'de compra' if compra else 'de venta'} #{numero} guardada "
                       f"({unidades} unidades) - Total {fmt_dinero(t['total'])}",
                       "entrada" if compra else "salida")
        prefijo = self.cfg.get("prefijo", "V-")
        if not compra and numero.startswith(prefijo):          # avanza el consecutivo
            try:
                self.cfg["siguiente"] = str(int(numero[len(prefijo):]) + 1)
                self.db.guardar_config({"siguiente": self.cfg["siguiente"]})
            except ValueError:
                pass
        nuevo = self._datos_factura_vacios()
        nuevo["forma_pago"], nuevo["vendedor"] = d["forma_pago"], d["vendedor"]
        self.fac_datos = nuevo
        self.carrito = []
        self.root.ids.fac_cliente.text = ""
        self._fac_refrescar()
        self.refrescar_inventario()
        self._fac_msg(f"Factura {numero} guardada y stock actualizado.", False)
        vibrar(60)
        confirmar("Factura guardada",
                  f"Factura {numero} registrada y stock actualizado.\n\n"
                  "¿Ver la factura para imprimirla?",
                  lambda: self.vista_previa(fid), "Sí, ver", ROSE)

    # ---------------- Vista previa / anulación ----------------
    def vista_previa(self, fid):
        fac, items = self.db.obtener_factura(fid)
        if fac is None:
            return
        texto = factura_texto(fac, items)
        num = _numero_factura(fac)
        fuente = resource_find("data/fonts/RobotoMono-Regular.ttf") or "Roboto"
        lbl = Label(text=texto, font_name=fuente, font_size="13sp", color=(0.1, 0.1, 0.1, 1),
                    halign="left", valign="top", size_hint_y=None)
        lbl.bind(width=lambda w, v: setattr(w, "text_size", (v, None)))
        lbl.bind(texture_size=lambda w, s: setattr(w, "height", s[1] + dp(16)))
        sv = ScrollView()
        sv.add_widget(lbl)
        raiz = BoxLayout(orientation="vertical", spacing=dp(6))
        raiz.add_widget(sv)
        pop = Popup(title=f"Factura {num}", content=raiz, size_hint=(0.96, 0.94))

        def anular(*_):
            if not self._autorizado(anular):
                return

            def hacer():
                try:
                    self.db.anular_factura(fid)
                except ValueError as e:
                    self._popup_info("No se pudo anular", str(e))
                    return
                self.registrar(f"Factura #{num} anulada (stock revertido)", "error")
                pop.dismiss()
                self.refrescar_inventario()
                self._popup_info("Factura anulada", "Se revirtió el movimiento de stock.")

            confirmar("Anular factura",
                      f"Se revertirá el movimiento de stock de la factura {num}.\n\n¿Anular?",
                      hacer, "Sí, anular")

        fila1 = BoxLayout(size_hint_y=None, height=dp(50), spacing=dp(6))
        fila1.add_widget(Button(text="IMPRIMIR", bold=True, color=(1, 1, 1, 1),
                                background_color=hexc(ROSE),
                                on_release=lambda *_: self.imprimir_factura(fid)))
        fila1.add_widget(Button(text="COMPARTIR", bold=True,
                                on_release=lambda *_: compartir_texto(f"Factura {num}", texto)))
        fila2 = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(6))
        if fac["estado"] == "ACTIVA":
            fila2.add_widget(Button(text="Anular (revierte stock)", color=(1, 1, 1, 1),
                                    background_color=hexc(DANGER), on_release=anular))
        fila2.add_widget(Button(text="Cerrar", on_release=lambda *_: pop.dismiss()))
        raiz.add_widget(fila1)
        raiz.add_widget(fila2)
        pop.open()

    def fac_historial(self):
        raiz = BoxLayout(orientation="vertical", spacing=dp(6))
        busca = TextInput(hint_text="Buscar (número, proveedor/cliente, notas)", multiline=False,
                          size_hint_y=None, height=dp(44), font_size="15sp", write_tab=False)
        grid = GridLayout(cols=1, spacing=dp(4), size_hint_y=None)
        grid.bind(minimum_height=grid.setter("height"))
        scroll = ScrollView()
        scroll.add_widget(grid)
        pop = Popup(title="Historial de facturas (toca una para ver)", content=raiz,
                    size_hint=(0.96, 0.9))

        def llenar(*_):
            grid.clear_widgets()
            facs = self.db.listar_facturas(60, busca.text)
            if not facs:
                grid.add_widget(Label(text="No hay facturas.", size_hint_y=None, height=dp(60)))
            for f in facs:
                anulada = f["estado"] == "ANULADA"
                tipo = "Compra" if f["tipo"] == "COMPRA" else "Venta"
                btn = Button(
                    text=(f"[b]{esc(_numero_factura(f))}[/b]  ·  {tipo}"
                          f"{'  (ANULADA)' if anulada else ''}\n"
                          f"{esc(f['fecha'])}  ·  {esc(f['cliente'])}  ·  {fmt_dinero(f['total'])}"),
                    markup=True, size_hint_y=None, height=dp(64), font_size="13sp",
                    halign="center", valign="middle",
                    color=hexc(MUTED) if anulada else hexc(TXT),
                    on_release=lambda *_, fid=f["id"]: (pop.dismiss(), self.vista_previa(fid)))
                btn.bind(size=lambda w, s: setattr(w, "text_size", (s[0] - dp(12), None)))
                grid.add_widget(btn)

        busca.bind(text=llenar)
        llenar()
        raiz.add_widget(busca)
        raiz.add_widget(scroll)
        raiz.add_widget(Button(text="Cerrar", size_hint_y=None, height=dp(48),
                               on_release=lambda *_: pop.dismiss()))
        pop.open()

    # ---------------- Contraseña / huella para modificar el inventario ----------------
    def _tiene_clave(self):
        return bool(self.cfg.get("pw_hash"))

    def _desbloqueado(self):
        return time.time() < self._desbloqueo_hasta

    def _autorizado(self, accion):
        """True si ya se puede modificar. Si no, pide la contraseña (o huella) y, al
        acertar, ejecuta 'accion' y devuelve False para que el llamador se detenga."""
        if self._desbloqueado():
            return True
        if not self._tiene_clave():
            self.ir("pw")
            self._popup_info("Crea tu contraseña",
                             "Para modificar el inventario primero crea una contraseña "
                             "en esta sección.")
            return False
        self._pedir_clave(accion)
        return False

    def _desbloquear(self):
        self._desbloqueo_hasta = time.time() + TIEMPO_DESBLOQUEO
        if self.pantalla == "pw":
            self._construir_pw()

    def bloquear(self, *_):
        self._desbloqueo_hasta = 0.0
        if self.pantalla == "pw":
            self._construir_pw()

    def _pedir_clave(self, accion):
        self.dialogos += 1
        caja = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(10))
        caja.add_widget(Label(text="Escribe tu contraseña para modificar el inventario",
                              halign="center", valign="middle", font_size="14sp",
                              size_hint_y=None, height=dp(48)))
        entrada = TextInput(password=True, multiline=False, size_hint_y=None, height=dp(48),
                            font_size="18sp", write_tab=False, hint_text="Contraseña")
        caja.add_widget(entrada)
        error = Label(text="", color=hexc(DANGER), font_size="13sp", size_hint_y=None,
                      height=dp(30))
        caja.add_widget(error)
        pop = Popup(title="Contraseña", content=caja, size_hint=(0.92, 0.5),
                    auto_dismiss=False)

        def cerrar(*_):
            self.dialogos -= 1
            pop.dismiss()
            Clock.schedule_once(self.reenfocar, 0.2)

        def exito():
            cerrar()
            self._desbloquear()
            vibrar(40)
            accion()

        def aceptar(*_):
            if verificar_clave(entrada.text, self.cfg.get("pw_salt", ""),
                               self.cfg.get("pw_hash", "")):
                exito()
            else:
                entrada.text = ""
                error.text = "Contraseña incorrecta."
                vibrar(250)

        def huella(*_):
            try:
                autenticar_dispositivo(exito, lambda: setattr(error, "text",
                                                              "No se pudo verificar la huella."))
            except RuntimeError as e:
                error.text = str(e)

        entrada.bind(on_text_validate=aceptar)
        fila = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(6))
        fila.add_widget(Button(text="Cancelar", on_release=cerrar))
        if ANDROID and self.cfg.get("pw_huella") == "1":
            fila.add_widget(Button(text="Huella", bold=True, on_release=huella))
        fila.add_widget(Button(text="Aceptar", bold=True, color=(1, 1, 1, 1),
                               background_color=hexc(ROSE), on_release=aceptar))
        caja.add_widget(fila)
        pop.open()
        Clock.schedule_once(lambda dt: setattr(entrada, "focus", True), 0.3)
        if ANDROID and self.cfg.get("pw_huella") == "1":
            Clock.schedule_once(huella, 0.5)      # intenta primero con la huella

    def _construir_pw(self):
        box = self.root.ids.pw_box
        box.clear_widgets()

        def clave_input(pista):
            w = TextInput(password=True, multiline=False, size_hint_y=None, height=dp(48),
                          font_size="18sp", write_tab=False, hint_text=pista)
            box.add_widget(w)
            return w

        if not self._tiene_clave():
            box.add_widget(Titulo(text="Crea tu contraseña"))
            box.add_widget(Ayuda(
                text="Se pedirá cada vez que quieras modificar el inventario (stock, "
                     "productos, facturas). Escríbela una sola vez; después no se vuelve "
                     "a mostrar. Mínimo 8 caracteres (se recomiendan 12 o más)."))
            nueva = clave_input("Nueva contraseña (mínimo 8, ideal 12)")

            def crear(*_):
                if len(nueva.text) < 8:
                    self._popup_info("Contraseña muy corta",
                                     "Usa al menos 8 caracteres (lo ideal son 12 o más).")
                    return
                salt, h = hash_clave(nueva.text)
                datos = {"pw_salt": salt, "pw_hash": h, "pw_huella": "0"}
                self.db.guardar_config(datos)
                self.cfg.update(datos)
                self._desbloquear()
                self._construir_pw()
                self._popup_info("Contraseña creada",
                                 "Desde ahora se pedirá para modificar el inventario.")

            nueva.bind(on_text_validate=crear)
            box.add_widget(Button(text="GUARDAR CONTRASEÑA", size_hint_y=None, height=dp(52),
                                  bold=True, color=(1, 1, 1, 1), background_color=hexc(ROSE),
                                  on_release=crear))
            return

        lbl = ColorLabel(font_size="15sp")
        if self._desbloqueado():
            falta = int(self._desbloqueo_hasta - time.time()) // 60 + 1
            lbl.text = f"DESBLOQUEADO (se bloquea en ~{falta} min)"
            lbl.bg_color = hexc(COLOR_ENTRADA)
            lbl.color = (1, 1, 1, 1)
        else:
            lbl.text = "BLOQUEADO: se pedirá la contraseña al modificar"
            lbl.bg_color = hexc(DANGER)
            lbl.color = (1, 1, 1, 1)
        box.add_widget(lbl)
        box.add_widget(Button(text="BLOQUEAR AHORA", size_hint_y=None, height=dp(48),
                              bold=True, on_release=self.bloquear))

        box.add_widget(Titulo(text="Cambiar contraseña"))
        actual = clave_input("Contraseña actual")
        nueva = clave_input("Nueva contraseña")

        def cambiar(*_):
            if not verificar_clave(actual.text, self.cfg.get("pw_salt", ""),
                                   self.cfg.get("pw_hash", "")):
                self._popup_info("Contraseña incorrecta", "La contraseña actual no coincide.")
                return
            if len(nueva.text) < 4:
                self._popup_info("Contraseña muy corta", "Usa al menos 4 caracteres.")
                return
            salt, h = hash_clave(nueva.text)
            datos = {"pw_salt": salt, "pw_hash": h}
            self.db.guardar_config(datos)
            self.cfg.update(datos)
            self._construir_pw()
            self._popup_info("Listo", "Contraseña cambiada.")

        box.add_widget(Button(text="CAMBIAR CONTRASEÑA", size_hint_y=None, height=dp(48),
                              bold=True, color=(1, 1, 1, 1), background_color=hexc(ROSE),
                              on_release=cambiar))

        box.add_widget(Titulo(text="Huella dactilar"))
        activa = self.cfg.get("pw_huella") == "1"

        def guardar_huella(valor):
            self.db.guardar_config({"pw_huella": valor})
            self.cfg["pw_huella"] = valor
            self._construir_pw()

        def alternar(*_):
            if activa:
                guardar_huella("0")
                return
            try:       # al activarla se comprueba que la huella del teléfono funciona
                autenticar_dispositivo(lambda: guardar_huella("1"),
                                       lambda: self._popup_info(
                                           "No se activó", "No se pudo verificar la huella."))
            except RuntimeError as e:
                self._popup_info("Huella no disponible", str(e))

        box.add_widget(Button(
            text="Huella: ACTIVADA (toca para desactivar)" if activa
            else "Huella: DESACTIVADA (toca para activar)",
            size_hint_y=None, height=dp(48), bold=True, color=(1, 1, 1, 1) if activa else hexc(TXT),
            background_color=hexc(OK_VERDE) if activa else hexc(BORDER), on_release=alternar))
        box.add_widget(Ayuda(
            text="Con la huella activa puedes desbloquear sin escribir la contraseña. Usa la "
                 "huella (o el PIN/patrón) registrada en el teléfono. La contraseña siempre "
                 "sigue funcionando. Si la olvidas no se puede recuperar: guárdala bien."))

    # ---------------- Pestaña Escáner Bluetooth (prueba) ----------------
    def bt_probar(self, *_):
        entry = self.root.ids.bt_entry
        codigo = limpiar_codigo(entry.text)
        entry.text = ""
        if codigo:
            lbl = self.root.ids.bt_result
            lbl.text = f"Leído: «{codigo}»   ({len(codigo)} caracteres)"
            lbl.bg_color = hexc(COLOR_ENTRADA)
            lbl.color = (1, 1, 1, 1)
            vibrar(40)
        Clock.schedule_once(self.reenfocar, 0.15)

    # ---------------- Pestaña Negocio e impresión ----------------
    def _construir_cfg(self):
        box = self.root.ids.cfg_box
        box.clear_widgets()
        self.cfg_w = {}
        cfg = self.cfg

        def titulo(t):
            box.add_widget(Titulo(text=t))

        def campo(clave, etiqueta, valores=None, **kw):
            box.add_widget(Ayuda(text=etiqueta))
            if valores:
                w = Spinner(text=str(cfg.get(clave) or valores[0]), values=valores,
                            size_hint_y=None, height=dp(46), font_size="16sp")
            else:
                w = TextInput(text=str(cfg.get(clave, "")), multiline=False, size_hint_y=None,
                              height=dp(46), font_size="16sp", write_tab=False, **kw)
            box.add_widget(w)
            self.cfg_w[clave] = w

        titulo("Datos del negocio (salen en la factura)")
        campo("negocio", "Nombre:")
        campo("ruc", "RUC:")
        campo("direccion", "Dirección:")
        campo("telefono", "Teléfono:")
        campo("mensaje", "Mensaje final:")
        campo("moneda", "Moneda:", ["C$", "US$", "$", "€"])
        campo("iva", "IVA % (0 = sin IVA):", input_type="number")
        campo("prefijo", "Prefijo de ventas:")

        tb = ToggleButton(size_hint_y=None, height=dp(48), font_size="14sp", bold=True,
                          background_down="", halign="center",
                          state="down" if cfg.get("iva_incluido", "1") == "1" else "normal")

        def pintar(*_):
            incl = tb.state == "down"
            tb.text = ("Los precios YA incluyen el IVA: SÍ" if incl
                       else "Los precios YA incluyen el IVA: NO (se suma aparte)")
            tb.background_color = hexc(ROSE) if incl else hexc(BORDER)
            tb.color = (1, 1, 1, 1) if incl else hexc(TXT)

        tb.bind(state=pintar)
        pintar()
        box.add_widget(tb)
        self.cfg_iva_tb = tb

        box.add_widget(Button(text="GUARDAR AJUSTES", size_hint_y=None, height=dp(52),
                              bold=True, color=(1, 1, 1, 1), background_color=hexc(ROSE),
                              on_release=self._guardar_ajustes))
        titulo("Impresión")
        box.add_widget(Button(text="IMPRIMIR FACTURA DE PRUEBA", size_hint_y=None,
                              height=dp(46), bold=True,
                              on_release=lambda *_: self._imprimir_prueba()))
        box.add_widget(Button(text="IMPRESORA DE STICKERS", size_hint_y=None, height=dp(46),
                              bold=True, on_release=lambda *_: self.configurar_stickers()))
        box.add_widget(Ayuda(
            text="Al guardar una factura puedes verla, imprimirla o compartirla. La impresión "
                 "abre el diálogo de Android: elige tu impresora (Wi-Fi o Bluetooth con su "
                 "servicio instalado) o 'Guardar como PDF'. Las etiquetas de los cosméticos se "
                 "imprimen con 'Impresora de stickers'."))

    def _guardar_ajustes(self, *_):
        w = self.cfg_w
        datos = {k: w[k].text.strip() for k in
                 ("negocio", "ruc", "direccion", "telefono", "mensaje", "moneda", "iva",
                  "prefijo")}
        try:
            iva = float(datos["iva"].replace(",", ".") or 0)
            if not 0 <= iva <= 100:
                raise ValueError
        except ValueError:
            self._popup_info("Revisa los ajustes", "El IVA debe ser un número entre 0 y 100.")
            return
        datos["iva"] = f"{iva:g}"
        datos["iva_incluido"] = "1" if self.cfg_iva_tb.state == "down" else "0"
        if not datos["prefijo"]:
            datos["prefijo"] = "V-"
        self.db.guardar_config(datos)
        self.cfg.update(datos)
        self._aplicar_config()
        self.refrescar_inventario()
        self._fac_refrescar()
        self._popup_info("Guardado", "Ajustes del negocio guardados.")

    def _imprimir_prueba(self):
        fac = {"id": 0, "tipo": "VENTA", "numero": "PRUEBA", "estado": "ACTIVA",
               "fecha": datetime.now().strftime("%Y-%m-%d %H:%M"),
               "cliente": "Cliente de prueba", "total": 100.0, "forma_pago": "Efectivo"}
        items = [{"descripcion": "Producto de prueba áéíóú ñ", "cantidad": 1,
                  "precio": 100.0, "subtotal": 100.0}]

        def error(msg):
            self._popup_info("No se pudo abrir la impresión", msg)

        try:
            imprimir_html(factura_html(fac, items), "Factura de prueba", error)
        except Exception as e:
            error(str(e))


if __name__ == "__main__":
    InventarioApp().run()
