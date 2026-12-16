# -*- coding: utf-8 -*-
"""Funciones de la versión de PC en el móvil: ajustes, contraseña, ventas del mes,
cobro completo, anulación y exportación CSV. Se activa desde main.py."""
import csv, hashlib, io, os
from datetime import date
from html import escape

from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput

AJUSTES = [("negocio", "Nombre del negocio"), ("ruc", "RUC"), ("telefono", "Teléfono"),
           ("direccion", "Dirección"), ("pie", "Pie de factura"),
           ("moneda", "Moneda"), ("dias", "Días de alerta de vencimiento")]
PAGOS = ["Efectivo", "Tarjeta", "Transferencia", "Crédito"]


def instalar(m):
    App = m.InventarioApp
    inicio, html_base, texto_base = App.on_start, m.factura_html, m.factura_texto
    cfg = {}

    def q(app, sql, *p):
        with app.db.conn:
            return app.db.conn.execute(sql, p).fetchall()

    def guardar_cfg(app, k, v):
        q(app, "INSERT OR REPLACE INTO config VALUES (?,?)", k, v)
        cfg[k] = v

    def aplicar():
        m.NEGOCIO = cfg.get("negocio") or m.NEGOCIO
        m.TELEFONO = cfg.get("telefono", m.TELEFONO)
        m.DIRECCION = cfg.get("direccion", m.DIRECCION)
        m.MONEDA = cfg.get("moneda") or m.MONEDA
        if cfg.get("dias", "").isdigit():
            m.DIAS_ALERTA = int(cfg["dias"])

    # ---------- ventana genérica ----------
    def ventana(app, titulo, widgets, botones, cerrar=True):
        g = GridLayout(cols=1, spacing=dp(6), size_hint_y=None)
        g.bind(minimum_height=g.setter("height"))
        for w in widgets:
            g.add_widget(w)
        sv = ScrollView()
        sv.add_widget(g)
        raiz = BoxLayout(orientation="vertical", spacing=dp(8))
        raiz.add_widget(sv)
        pop = Popup(title=titulo, content=raiz, size_hint=(.96, .92), auto_dismiss=False)
        for texto, accion in botones:
            raiz.add_widget(boton(texto, lambda a=accion: a(pop)))
        if cerrar:
            raiz.add_widget(boton("Cerrar", pop.dismiss))
        app.dialogos += 1
        pop.bind(on_dismiss=lambda *_: setattr(app, "dialogos", app.dialogos - 1))
        pop.open()
        return pop

    def boton(texto, accion):
        return Button(text=texto, size_hint_y=None, height=dp(50), halign="center",
                      on_release=lambda *_: accion())

    def texto(t):
        l = Label(text=t, size_hint_y=None, halign="left")
        l.bind(width=lambda w, v: setattr(w, "text_size", (v, None)),
               texture_size=lambda w, s: setattr(w, "height", s[1] + dp(6)))
        return l

    def campo(valor="", pista="", **kw):
        return TextInput(text=valor, hint_text=pista, multiline=False, write_tab=False,
                         size_hint_y=None, height=dp(46), **kw)

    # ---------- contraseña ----------
    def huella(clave, sal):
        return hashlib.pbkdf2_hmac("sha256", clave.encode(), sal, 100000).hex()

    def pedir(app, seguir):
        if not cfg.get("password"):
            return seguir()
        sal, h = cfg["password"].split("$")
        c, msg = campo(pista="Contraseña", password=True), texto("")

        def ok(pop):
            if huella(c.text, bytes.fromhex(sal)) != h:
                msg.text = "Contraseña incorrecta"
                return
            pop.dismiss()
            seguir()
        ventana(app, "Ingresa la contraseña", [c, msg], [("Entrar", ok)], cerrar=False)

    def cambiar_clave(app):
        a = campo(pista="Nueva (mínimo 8; vacía = quitar)", password=True)
        b, msg = campo(pista="Repetir", password=True), texto("")

        def ok(pop):
            if a.text != b.text or 0 < len(a.text) < 8:
                msg.text = "No coinciden o tiene menos de 8 caracteres"
                return
            sal = os.urandom(16)
            guardar_cfg(app, "password", sal.hex() + "$" + huella(a.text, sal) if a.text else "")
            pop.dismiss()
        pedir(app, lambda: ventana(app, "Contraseña", [a, b, msg], [("Guardar", ok)]))

    # ---------- ajustes ----------
    def ajustes(app):
        actual = {"negocio": m.NEGOCIO, "telefono": m.TELEFONO, "direccion": m.DIRECCION,
                  "moneda": m.MONEDA, "dias": str(m.DIAS_ALERTA)}
        campos = {k: campo(cfg.get(k, actual.get(k, "")), t) for k, t in AJUSTES}
        widgets = []
        for k, t in AJUSTES:
            widgets += [texto(t), campos[k]]

        def ok(pop):
            for k, w in campos.items():
                guardar_cfg(app, k, w.text.strip())
            aplicar()
            app.refrescar_inventario()
            pop.dismiss()
        ventana(app, "Ajustes del negocio", widgets, [("Guardar", ok)])

    # ---------- ventas del mes ----------
    def ventas(app, anio, mes):
        facs = q(app, "SELECT * FROM facturas WHERE fecha LIKE ? AND estado!='ANULADA'",
                 "%04d-%02d%%" % (anio, mes))
        total = sum(f["total"] for f in facs)
        ganancia, sin_costo, top = 0.0, set(), {}
        for f in facs:
            items = q(app, "SELECT * FROM factura_items WHERE factura_id=?", f["id"])
            bruto = sum(i["subtotal"] for i in items) or 1
            factor = (f["total"] - f["iva"]) / bruto      # sin IVA y con descuento repartido
            for i in items:
                top[i["descripcion"]] = top.get(i["descripcion"], 0) + i["cantidad"]
                if i["costo"] > 0:
                    ganancia += i["subtotal"] * factor - i["costo"] * i["cantidad"]
                else:
                    sin_costo.add(i["codigo"])
        lineas = ["Facturas: %d" % len(facs), "Vendido: " + m.fmt_dinero(total),
                  "Ganancia: " + m.fmt_dinero(ganancia)]
        if sin_costo:
            lineas.append("%d producto(s) sin costo no suman ganancia" % len(sin_costo))
        lineas += ["", "Más vendidos:"] + ["%d x %s" % (n, d) for d, n in
                                           sorted(top.items(), key=lambda x: -x[1])[:5]]

        def ir(delta):
            def accion(pop):
                pop.dismiss()
                a, mm = divmod(anio * 12 + mes - 1 + delta, 12)
                ventas(app, a, mm + 1)
            return accion
        ventana(app, "Ventas %02d/%d" % (mes, anio), [texto(t) for t in lineas],
                [("< Mes anterior", ir(-1)), ("Mes siguiente >", ir(1))])

    def exportar(app):
        s = io.StringIO()
        w = csv.writer(s)
        w.writerow(["Codigo", "Marca", "Nombre", "Tono", "Categoria", "Stock",
                    "Vencimiento", "Costo", "Precio"])
        for r in app.db.buscar(""):
            w.writerow(list(r)[:9])
        Clipboard.copy(s.getvalue())
        app._popup_info("Exportar", "Inventario copiado en formato CSV.\nPégalo en Sheets, correo o WhatsApp.")

    def mas(app):
        hoy = date.today()
        ventana(app, "Más opciones", [
            boton("Ventas del mes", lambda: pedir(app, lambda: ventas(app, hoy.year, hoy.month))),
            boton("Ajustes del negocio", lambda: ajustes(app)),
            boton("Contraseña", lambda: cambiar_clave(app)),
            boton("Exportar inventario (CSV)", lambda: exportar(app))], [])

    # ---------- cobro ----------
    def facturar(app, *_):
        if not app.carrito:
            return app._fac_msg("Agrega al menos un producto a la factura.", True)
        sub = sum(i["precio"] * i["cantidad"] for i in app.carrito)
        desc = campo(pista="Descuento (monto)", input_type="number")
        iva = campo(cfg.get("iva_pct", "0"), "IVA %", input_type="number")
        incl = Spinner(text=cfg.get("iva_modo", "IVA incluido"), size_hint_y=None, height=dp(46),
                       values=["IVA incluido", "IVA se suma"])
        pago = Spinner(text="Efectivo", values=PAGOS, size_hint_y=None, height=dp(46))
        recibido = campo(pista="Recibido (efectivo)", input_type="number")
        ref, vend = campo(pista="Referencia"), campo(cfg.get("vendedor", ""), "Atendido por")
        notas, res = campo(pista="Notas"), texto("")

        def calcular():
            d = m.parsear_precio(desc.text)
            pct = m.parsear_precio(iva.text)
            if d > sub:
                raise ValueError
            base = sub - d
            if incl.text == "IVA incluido":
                return d, pct, round(base - base / (1 + pct / 100), 2), round(base, 2)
            imp = round(base * pct / 100, 2)
            return d, pct, imp, round(base + imp, 2)

        def ver(*_):
            try:
                total = calcular()[3]
                res.text = "TOTAL: " + m.fmt_dinero(total)
                if recibido.text:
                    res.text += "\nCambio: " + m.fmt_dinero(m.parsear_precio(recibido.text) - total)
            except ValueError:
                res.text = "Revisa los montos"
        for w in (desc, iva, recibido, incl):
            w.bind(text=ver)
        ver()

        def ok(pop):
            try:
                d, pct, imp, total = calcular()
                rec = m.parsear_precio(recibido.text) if recibido.text else None
                if rec is not None and rec < total:
                    res.text = "El recibido no alcanza. TOTAL: " + m.fmt_dinero(total)
                    return
                cliente = app.root.ids.fac_cliente.text.strip() or "Consumidor final"
                costos = {i["codigo"]: app.db.obtener(i["codigo"])["precio_costo"]
                          for i in app.carrito}
                fid = app.db.crear_factura(cliente, app.carrito)
            except (ValueError, TypeError) as e:
                res.text = str(e) or "Revisa los montos"
                return
            q(app, "UPDATE facturas SET total=?, descuento=?, iva=?, iva_pct=?, pago=?, "
                   "recibido=?, referencia=?, vendedor=?, notas=? WHERE id=?",
              total, d, imp, pct, pago.text, rec, ref.text, vend.text, notas.text, fid)
            for cod, c in costos.items():
                q(app, "UPDATE factura_items SET costo=? WHERE factura_id=? AND codigo=?", c, fid, cod)
            for k, v in (("iva_pct", iva.text), ("iva_modo", incl.text), ("vendedor", vend.text)):
                guardar_cfg(app, k, v)
            pop.dismiss()
            app.carrito = []
            app.root.ids.fac_cliente.text = ""
            app._fac_refrescar()
            app.refrescar_inventario()
            app._fac_msg("Factura #%06d guardada" % fid)
            app.imprimir_factura(fid)
        ventana(app, "Cobrar", [desc, iva, incl, pago, recibido, ref, vend, notas, res],
                [("GUARDAR E IMPRIMIR", ok)])

    # ---------- historial y anulación ----------
    def anular(app, fid):
        with app.db.conn:
            c = app.db.conn
            if c.execute("UPDATE facturas SET estado='ANULADA' WHERE id=? AND estado!='ANULADA'",
                         (fid,)).rowcount:
                for i in c.execute("SELECT * FROM factura_items WHERE factura_id=?", (fid,)):
                    c.execute("UPDATE productos SET cantidad_stock=cantidad_stock+? "
                              "WHERE codigo_barras=?", (i["cantidad"], i["codigo"]))
        app.refrescar_inventario()

    def historial(app, *_):
        def abrir(f):
            def quitar(pop):
                def si():
                    anular(app, f["id"])
                    pop.dismiss()
                m.confirmar("Anular", "¿Anular la factura y devolver el stock?\n(Sí, eliminar = anular)", si)
            botones = [("Reimprimir", lambda p: app.imprimir_factura(f["id"]))]
            if f["estado"] != "ANULADA":
                botones.append(("Anular factura", lambda p: pedir(app, lambda: quitar(p))))
            ventana(app, "Factura #%06d" % f["id"], [texto(f["cliente"] + "  " + m.fmt_dinero(f["total"]))], botones)
        ventana(app, "Historial", [boton("#%06d  %s\n%s  %s %s" % (
            f["id"], f["fecha"], f["cliente"], m.fmt_dinero(f["total"]),
            "(ANULADA)" if f["estado"] == "ANULADA" else ""), lambda f=f: abrir(f))
            for f in app.db.listar_facturas(100)], [])

    # ---------- datos extra en la factura ----------
    def extras_de(f):
        d = []
        if f["estado"] == "ANULADA":
            d.append("*** ANULADA ***")
        if cfg.get("ruc"):
            d.append("RUC: " + cfg["ruc"])
        if f["descuento"]:
            d.append("Descuento: -" + m.fmt_dinero(f["descuento"]))
        if f["iva_pct"]:
            d.append("IVA (%g%%): %s" % (f["iva_pct"], m.fmt_dinero(f["iva"])))
        if f["pago"]:
            d.append("Forma de pago: " + f["pago"])
        if f["recibido"] is not None:
            d.append("Recibido: %s  Cambio: %s" % (m.fmt_dinero(f["recibido"]),
                                                    m.fmt_dinero(f["recibido"] - f["total"])))
        for t, k in (("Referencia", "referencia"), ("Atendido por", "vendedor"), ("Notas", "notas")):
            if f[k]:
                d.append("%s: %s" % (t, f[k]))
        if cfg.get("pie"):
            d.append(cfg["pie"])
        return d

    m.factura_html = lambda f, i: html_base(f, i).replace(
        "<div class='pie'>", "".join("<div>%s</div>" % escape(x) for x in extras_de(f)) + "<div class='pie'>")
    m.factura_texto = lambda f, i: "\n".join([texto_base(f, i)] + extras_de(f))

    def on_start(app):
        q(app, "CREATE TABLE IF NOT EXISTS config (clave TEXT PRIMARY KEY, valor TEXT)")
        for tabla, cols in (("facturas", ["descuento REAL DEFAULT 0", "iva REAL DEFAULT 0",
                             "iva_pct REAL DEFAULT 0", "pago TEXT", "recibido REAL", "referencia TEXT",
                             "vendedor TEXT", "notas TEXT", "estado TEXT DEFAULT 'ACTIVA'"]),
                            ("factura_items", ["costo REAL DEFAULT 0"])):
            hay = [r["name"] for r in q(app, "PRAGMA table_info(%s)" % tabla)]
            for c in cols:
                if c.split()[0] not in hay:
                    q(app, "ALTER TABLE %s ADD COLUMN %s" % (tabla, c))
        cfg.update({r[0]: r[1] for r in q(app, "SELECT * FROM config")})
        aplicar()
        app.root.ids.nav.add_widget(Button(text="MÁS", bold=True, font_size="12sp", on_release=lambda *_: mas(app)))
        inicio(app)
        Clock.schedule_once(lambda dt: pedir(app, lambda: None), .2)

    App.on_start, App.fac_facturar, App.fac_historial = on_start, facturar, historial
