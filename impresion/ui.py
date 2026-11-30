# -*- coding: utf-8 -*-
"""Ventanas de Kivy para configurar la impresora e imprimir stickers."""
from kivy.clock import Clock
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.utils import get_color_from_hex as hexc

from . import bluetooth as bt
from . import etiquetas as et

VERDE, ROJO, AZUL = "#2e9e5b", "#d9534f", "#1f4e9c"
TEXTO_OK, TEXTO_ERROR, TEXTO_NEUTRO = "#5be08f", "#ff7b7b", "#dddddd"

NOMBRES = {
    "lenguaje": {"TSPL": "TSPL (etiquetadoras)", "CPCL": "CPCL (portátiles)",
                 "ESCPOS": "ESC/POS (recibos / mini)"},
    "conexion": {"SPP": "Clásica (SPP)", "BLE": "BLE"},
    "sensor": {"GAP": "Separación (gap)", "MARCA": "Marca negra",
               "CONTINUO": "Papel continuo"},
    "dpi": {203: "203 dpi (lo común)", 300: "300 dpi"},
    "codificacion": {"ASCII": "Sin acentos (seguro)", "LATIN": "Con acentos y ñ"},
    "papel_mm": {58: "58 mm", 80: "80 mm"},
    "avance": {"LINEAS": "Avanzar líneas", "ETIQUETA": "Saltar a etiqueta"},
    "direccion": {1: "Normal (1)", 0: "Girada 180° (0)"},
}


def _boton(texto, accion, color=None, alto=52, **kw):
    if color:
        kw.update(background_normal="", background_color=hexc(color))
    kw.setdefault("font_size", "15sp")
    b = Button(text=texto, size_hint_y=None, height=dp(alto), bold=True,
               halign="center", valign="middle", **kw)
    b.bind(size=lambda w, s: setattr(w, "text_size", (s[0] - dp(8), None)))
    b.bind(on_release=lambda *_: accion())
    return b


def _etiqueta(texto, alto=None, **kw):
    kw.setdefault("font_size", "14sp")
    lbl = Label(text=texto, halign="center", valign="middle", **kw)
    if alto:
        lbl.size_hint_y, lbl.height = None, dp(alto)
    lbl.bind(size=lambda w, s: setattr(w, "text_size", s))
    return lbl


def _lista_desplazable():
    grid = GridLayout(cols=1, spacing=dp(6), size_hint_y=None, padding=(0, 0, 0, dp(8)))
    grid.bind(minimum_height=grid.setter("height"))
    scroll = ScrollView()
    scroll.add_widget(grid)
    return scroll, grid


class _Ventana(Popup):
    """Popup que avisa a la app para que el escáner no le quite el foco."""

    def __init__(self, app, **kw):
        kw.setdefault("auto_dismiss", False)
        super().__init__(**kw)
        self.app = app

    def on_open(self):
        self.app.dialogos += 1

    def on_dismiss(self):
        self.app.dialogos -= 1
        Clock.schedule_once(self.app.reenfocar, 0.2)


# ---------------------------------------------------------------- Lista de impresoras
class ListaImpresoras(_Ventana):
    def __init__(self, app, titulo, dispositivos, al_elegir):
        super().__init__(app, title=titulo, size_hint=(0.94, 0.8))
        scroll, grid = _lista_desplazable()
        for nombre, mac in dispositivos:
            def elegir(n=nombre, m=mac):
                self.dismiss()
                al_elegir(n, m)
            grid.add_widget(_boton(f"{nombre}\n{mac}", elegir, alto=62))
        raiz = BoxLayout(orientation="vertical", spacing=dp(6))
        raiz.add_widget(scroll)
        raiz.add_widget(_boton("Cerrar", self.dismiss, alto=48))
        self.content = raiz


# ---------------------------------------------------------------- Configuración
class ConfigPopup(_Ventana):
    def __init__(self, app, al_cerrar=None):
        super().__init__(app, title="Impresora de stickers", size_hint=(0.96, 0.95))
        self.al_cerrar = al_cerrar
        self.cfg = et.cargar_config(app.user_data_dir)
        self.spinners = {}
        self.entradas = {}
        scroll, grid = _lista_desplazable()

        self.lbl_impresora = _etiqueta("", 46, bold=True)
        grid.add_widget(self.lbl_impresora)
        self._pintar_impresora()
        self._selector(grid, "conexion", "Conexión")
        grid.add_widget(_boton("ELEGIR IMPRESORA VINCULADA", self._vinculadas, AZUL))
        grid.add_widget(_boton("BUSCAR IMPRESORAS BLE (7 s)", self._buscar_ble, AZUL))
        grid.add_widget(_boton("Abrir ajustes Bluetooth de Android", self._ajustes, alto=44))

        grid.add_widget(_etiqueta("Perfil rápido (rellena los campos)", 28))
        self.perfil = Spinner(text="Elegir perfil...", values=list(et.PERFILES),
                              size_hint_y=None, height=dp(54), font_size="13sp",
                              halign="center")
        self.perfil.bind(size=lambda w, s: setattr(w, "text_size", (s[0] - dp(8), None)))
        self.perfil.bind(text=self._aplicar_perfil)
        grid.add_widget(self.perfil)

        self._selector(grid, "lenguaje", "Lenguaje de la impresora")
        self._campo(grid, "ancho_mm", "Ancho de etiqueta (mm)")
        self._campo(grid, "alto_mm", "Alto de etiqueta (mm)")
        self._campo(grid, "gap_mm", "Gap o alto de marca (mm)")
        self._selector(grid, "sensor", "Tipo de papel (TSPL / CPCL)")
        self._selector(grid, "dpi", "Resolución")
        self._campo(grid, "offset_x_mm", "Mover a la derecha (mm, TSPL / CPCL)")
        self._campo(grid, "offset_y_mm", "Mover hacia abajo (mm, TSPL / CPCL)")
        self._campo(grid, "densidad", "Oscuridad 0-15 (solo TSPL)")
        self._selector(grid, "direccion", "Orientación (solo TSPL)")
        self._selector(grid, "codificacion", "Texto (CPCL siempre sin acentos)")
        self._selector(grid, "papel_mm", "Ancho del rollo (solo ESC/POS)")
        self._selector(grid, "avance", "Al terminar (solo ESC/POS)")
        self._campo(grid, "lineas_avance", "Líneas de avance (solo ESC/POS)")

        self.lbl_estado = _etiqueta("", 70, font_size="13sp")
        botones = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(6))
        botones.add_widget(_boton("Cerrar", self._cerrar))
        botones.add_widget(_boton("PRUEBA", self._prueba, AZUL))
        botones.add_widget(_boton("Guardar", self._guardar, VERDE))

        raiz = BoxLayout(orientation="vertical", spacing=dp(6))
        raiz.add_widget(scroll)
        raiz.add_widget(self.lbl_estado)
        raiz.add_widget(botones)
        self.content = raiz

    def _selector(self, grid, clave, titulo):
        grid.add_widget(_etiqueta(titulo, 24, font_size="13sp"))
        nombres = NOMBRES[clave]
        s = Spinner(text=nombres[self.cfg[clave]], values=list(nombres.values()),
                    size_hint_y=None, height=dp(46), font_size="15sp")
        self.spinners[clave] = s
        grid.add_widget(s)

    def _campo(self, grid, clave, titulo):
        grid.add_widget(_etiqueta(titulo, 24, font_size="13sp"))
        t = TextInput(text=f"{self.cfg[clave]:g}", multiline=False, size_hint_y=None,
                      height=dp(46), font_size="16sp", write_tab=False,
                      halign="center")
        self.entradas[clave] = t
        grid.add_widget(t)

    def _estado(self, texto, color=TEXTO_NEUTRO):
        self.lbl_estado.text = texto
        self.lbl_estado.color = hexc(color)

    def _pintar_impresora(self):
        if self.cfg["mac"]:
            self.lbl_impresora.text = (f"Impresora: {self.cfg['nombre_impresora']}\n"
                                       f"{self.cfg['mac']}")
        else:
            self.lbl_impresora.text = "Sin impresora seleccionada"

    def _aplicar_perfil(self, _spinner, nombre):
        for clave, valor in et.PERFILES.get(nombre, {}).items():
            if clave in self.spinners:
                self.spinners[clave].text = NOMBRES[clave][valor]
            elif clave in self.entradas:
                self.entradas[clave].text = f"{valor:g}"
        if nombre in et.PERFILES:
            self._estado("Perfil aplicado. Haz una PRUEBA y luego Guardar.")

    def _leer(self):
        """Devuelve la configuración del formulario, o None si hay un dato inválido."""
        nueva = dict(self.cfg)
        for clave, spinner in self.spinners.items():
            for valor, texto in NOMBRES[clave].items():
                if texto == spinner.text:
                    nueva[clave] = valor
        numeros = {}
        for clave, entrada in self.entradas.items():
            try:
                numeros[clave] = float(entrada.text.strip().replace(",", "."))
            except ValueError:
                self._estado("Revisa los números del formulario.", TEXTO_ERROR)
                return None
            nueva[clave] = numeros[clave]
        validada = et.validar_config(nueva)
        for clave, numero in numeros.items():
            if abs(validada[clave] - numero) > 1e-6:
                self._estado(f"Valor fuera de rango o no entero en: {clave}", TEXTO_ERROR)
                return None
        return validada

    def _persistir(self, cfg):
        try:
            et.guardar_config(self.app.user_data_dir, cfg)
        except OSError as e:
            self._estado(f"No se pudo guardar la configuración: {e}", TEXTO_ERROR)
            return False
        self.cfg = cfg
        return True

    def _elegida(self, nombre, mac, conexion=None):
        self.cfg["mac"], self.cfg["nombre_impresora"] = mac, nombre
        if conexion:
            self.spinners["conexion"].text = NOMBRES["conexion"][conexion]
        self._pintar_impresora()
        # Se recuerda de inmediato, sin depender de que el resto del formulario esté bien.
        guardada = et.cargar_config(self.app.user_data_dir)
        guardada.update(mac=mac, nombre_impresora=nombre)
        if conexion:
            guardada["conexion"] = conexion
        try:
            et.guardar_config(self.app.user_data_dir, guardada)
        except OSError as e:
            self._estado(f"No se pudo guardar la impresora: {e}", TEXTO_ERROR)
            return
        self._estado("Impresora guardada. Haz una PRUEBA.", TEXTO_OK)

    def _vinculadas(self):
        def con_permiso(ok, msg):
            if not ok:
                return self._estado(msg, TEXTO_ERROR)
            try:
                lista = bt.impresoras_vinculadas()
            except bt.ErrorImpresora as e:
                return self._estado(str(e), TEXTO_ERROR)
            if not lista:
                return self._estado("No hay dispositivos vinculados. Vincula la impresora "
                                    "en los ajustes de Android (PIN usual: 0000 o 1234).",
                                    TEXTO_ERROR)
            ListaImpresoras(self.app, "Dispositivos vinculados", lista, self._elegida).open()

        bt.pedir_permisos(False, con_permiso)

    def _buscar_ble(self):
        def resultado(ok, valor):
            if not ok:
                return self._estado(valor, TEXTO_ERROR)
            if not valor:
                return self._estado("No se encontraron dispositivos BLE.", TEXTO_ERROR)
            self._estado(f"{len(valor)} dispositivos encontrados.")
            ListaImpresoras(self.app, "Dispositivos BLE cercanos", valor,
                            lambda n, m: self._elegida(n, m, "BLE")).open()

        def con_permiso(ok, msg):
            if not ok:
                return self._estado(msg, TEXTO_ERROR)
            self._estado("Buscando impresoras BLE...")
            bt.gestor.buscar_ble(resultado)

        bt.pedir_permisos(True, con_permiso)

    def _ajustes(self):
        try:
            bt.abrir_ajustes_bluetooth()
        except Exception as e:
            self._estado(str(e), TEXTO_ERROR)

    def _prueba(self):
        cfg = self._leer()
        if cfg is None:
            return
        muestra = {"nombre": "PRUEBA Cosmeticos", "tono": "Tono 120",
                   "precio": "C$123.45", "codigo": "123456789012"}
        _imprimir(cfg, muestra, 1, self._estado)

    def _guardar(self):
        cfg = self._leer()
        if cfg is not None and self._persistir(cfg):
            self._estado("Configuración guardada.", TEXTO_OK)

    def _cerrar(self):
        if bt.gestor.ocupado:
            bt.gestor.desconectar()
        self.dismiss()
        if self.al_cerrar:
            self.al_cerrar()


def _imprimir(cfg, producto, copias, estado, al_exito=None):
    """Genera, pide permisos y envía. estado(texto, color) muestra el avance."""
    try:
        datos = et.generar(producto, cfg, copias)
    except ValueError as e:
        estado(str(e), TEXTO_ERROR)
        return
    except Exception as e:
        estado(f"No se pudo crear la etiqueta: {e}", TEXTO_ERROR)
        return

    def resultado(ok, mensaje):
        if ok:
            estado(f"{mensaje}\nSi no sale nada, revisa lenguaje, papel y batería.",
                   TEXTO_OK)
            if al_exito:
                al_exito()
        else:
            estado(mensaje, TEXTO_ERROR)

    def con_permiso(ok, mensaje):
        if not ok:
            estado(mensaje, TEXTO_ERROR)
            return
        estado("Conectando y enviando...", TEXTO_NEUTRO)
        bt.gestor.imprimir(cfg["mac"], cfg["conexion"], datos, resultado)

    bt.pedir_permisos(False, con_permiso)


# ---------------------------------------------------------------- Imprimir sticker
class StickerPopup(_Ventana):
    def __init__(self, app, producto, stock):
        super().__init__(app, title="Imprimir sticker", size_hint=(0.96, 0.9))
        self.producto = producto
        self.stock = stock

        raiz = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(6))
        raiz.add_widget(_etiqueta(
            f"{producto['nombre']}\n{producto['tono'] or 'Sin tono'}\n"
            f"{producto['precio']}\n{producto['codigo']}", font_size="16sp"))
        self.lbl_impresora = _etiqueta("", 66, font_size="13sp")
        raiz.add_widget(self.lbl_impresora)
        raiz.add_widget(_boton("IMPRESORA Y TAMAÑO DE ETIQUETA", self._configurar, AZUL))

        raiz.add_widget(_etiqueta(f"Copias (máx. {et.MAX_COPIAS})", 24))
        fila = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(6))
        fila.add_widget(_boton("-", lambda: self._sumar(-1), ROJO,
                               font_size="26sp", size_hint_x=0.8))
        self.copias = TextInput(text="1", multiline=False, input_filter="int",
                                input_type="number", halign="center", font_size="20sp",
                                write_tab=False)
        fila.add_widget(self.copias)
        fila.add_widget(_boton("+", lambda: self._sumar(1), VERDE,
                               font_size="26sp", size_hint_x=0.8))
        fila.add_widget(_boton(f"= Stock ({stock})", self._igual_stock,
                               font_size="13sp"))
        raiz.add_widget(fila)

        self.lbl_estado = _etiqueta("", 92, font_size="13sp")
        raiz.add_widget(self.lbl_estado)
        botones = BoxLayout(size_hint_y=None, height=dp(56), spacing=dp(8))
        botones.add_widget(_boton("Cerrar", self._cerrar, alto=56))
        botones.add_widget(_boton("IMPRIMIR", self._lanzar, VERDE, alto=56))
        raiz.add_widget(botones)
        self.content = raiz
        self._pintar_impresora()

    def _pintar_impresora(self):
        c = et.cargar_config(self.app.user_data_dir)
        if c["mac"]:
            self.lbl_impresora.text = (
                f"{c['nombre_impresora']}  ({NOMBRES['conexion'][c['conexion']]})\n"
                f"{NOMBRES['lenguaje'][c['lenguaje']]}\n"
                f"Etiqueta {c['ancho_mm']:g} x {c['alto_mm']:g} mm")
        else:
            self.lbl_impresora.text = "Sin impresora: toca el botón de abajo."

    def _estado(self, texto, color=TEXTO_NEUTRO):
        self.lbl_estado.text = texto
        self.lbl_estado.color = hexc(color)

    def _cantidad(self):
        try:
            return int(self.copias.text or 0)
        except ValueError:
            return 0

    def _sumar(self, delta):
        self.copias.text = str(max(1, min(et.MAX_COPIAS, self._cantidad() + delta)))

    def _igual_stock(self):
        self.copias.text = str(max(1, min(et.MAX_COPIAS, self.stock)))
        if self.stock > et.MAX_COPIAS:
            self._estado(f"Se limitó a {et.MAX_COPIAS} copias por envío.")

    def _configurar(self):
        ConfigPopup(self.app, self._pintar_impresora).open()

    def _lanzar(self):
        if bt.gestor.ocupado:
            return self._estado("Ya hay un envío en curso.", TEXTO_ERROR)
        cfg = et.cargar_config(self.app.user_data_dir)
        if not cfg["mac"]:
            return self._estado("Primero elige una impresora.", TEXTO_ERROR)
        copias = self._cantidad()
        _imprimir(cfg, self.producto, copias, self._estado,
                  lambda: self.app.registrar(
                      f"Sticker enviado: {self.producto['nombre']} x{copias}", "alta"))

    def _cerrar(self):
        if bt.gestor.ocupado:
            bt.gestor.desconectar()
        self.dismiss()


# ---------------------------------------------------------------- Puntos de conexión
def abrir_configuracion(app):
    ConfigPopup(app).open()


def abrir_sticker(app, codigo):
    """Lee el producto guardado (solo consulta) y abre la ventana de impresión."""
    r = app.db.obtener(codigo)
    if r is None:
        return
    from_db = {
        "nombre": f"{r['marca']} {r['nombre_producto']}",
        "tono": r["tono_color"] or "",
        "precio": app.formatear_precio(r["precio_publico"] or 0.0),
        "codigo": r["codigo_barras"],
    }
    StickerPopup(app, from_db, r["cantidad_stock"]).open()


def agregar_boton_sticker(popup, app, codigo):
    """Inserta el botón en la ventana de edición, justo encima de Cancelar/Guardar."""
    boton = _boton("IMPRIMIR STICKER (datos guardados)",
                   lambda: abrir_sticker(app, codigo), AZUL, alto=48)
    popup.content.add_widget(boton, index=1)


def cerrar_conexion(forzar=False):
    """
    Libera la impresora. Sin forzar no interrumpe un envío en curso, porque Android
    pausa la app al mostrar el diálogo de PIN al conectar.
    """
    if forzar or not bt.gestor.ocupado:
        bt.gestor.desconectar()
