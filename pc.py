# -*- coding: utf-8 -*-
"""Botón «PC»: abre dentro de la app el inventario de la computadora (misma base de datos)."""
import os

from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.textinput import TextInput

_vivos = []          # evita que Python libere la ventana de Android


def abrir_web(url):
    try:
        from android.runnable import run_on_ui_thread
    except ImportError:                      # en una PC, para probar
        import webbrowser
        webbrowser.open(url)
        return

    @run_on_ui_thread
    def mostrar():
        from jnius import autoclass
        act = autoclass("org.kivy.android.PythonActivity").mActivity
        estilo = autoclass("android.R$style").Theme_DeviceDefault_Light_NoActionBar
        dialogo = autoclass("android.app.Dialog")(act, estilo)
        web = autoclass("android.webkit.WebView")(act)
        web.getSettings().setJavaScriptEnabled(True)
        web.setWebViewClient(autoclass("android.webkit.WebViewClient")())
        web.setWebChromeClient(autoclass("android.webkit.WebChromeClient")())  # permite los avisos
        web.loadUrl(url)
        dialogo.setContentView(web)
        dialogo.show()
        _vivos[:] = [dialogo, web]
    mostrar()


def instalar(m):
    App = m.InventarioApp
    inicio = App.on_start

    def conectar(app):
        archivo = os.path.join(app.user_data_dir, "direccion_pc.txt")
        guardada = ""
        if os.path.exists(archivo):
            with open(archivo, encoding="utf-8") as f:
                guardada = f.read()
        caja = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(8))
        aviso = Label(text="Escribe la dirección que aparece en la\npestaña «Celulares» de la PC",
                      halign="center")
        campo = TextInput(text=guardada, hint_text="192.168.1.20:8000", multiline=False,
                          size_hint_y=None, height=dp(48))
        pop = Popup(title="Conectar con la PC", content=caja, size_hint=(.94, .6))

        def ir(*_):
            d = campo.text.strip().replace("http://", "").strip("/")
            if not d:
                aviso.text = "Falta la dirección"
                return
            if ":" not in d:
                d += ":8000"
            with open(archivo, "w", encoding="utf-8") as f:
                f.write(d)
            campo.focus = False
            pop.dismiss()
            abrir_web("http://" + d)

        for w in (aviso, campo,
                  Button(text="CONECTAR", size_hint_y=None, height=dp(52), on_release=ir),
                  Button(text="Cerrar", size_hint_y=None, height=dp(48),
                         on_release=lambda *_: pop.dismiss())):
            caja.add_widget(w)
        app.dialogos += 1
        pop.bind(on_dismiss=lambda *_: setattr(app, "dialogos", app.dialogos - 1))
        pop.open()

    def on_start(app):
        inicio(app)
        app.root.ids.nav.add_widget(Button(text="PC", bold=True, font_size="12sp",
                                               on_release=lambda *_: conectar(app)))

    App.on_start = on_start
