"""API para celulares en la red WiFi. Usa el mismo .db y las mismas reglas que la PC."""
import os, secrets, socket, sys, threading, time
from contextlib import contextmanager
from datetime import date
from decimal import Decimal

import uvicorn
from fastapi import Body, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse

import inventario_cosmeticos as base
import recibos

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "index.html")
sesiones, hechas, fallos = set(), {}, []
candado = threading.Lock()


@contextmanager
def bd():
    db = base.Database()
    try:
        yield db
    finally:
        db.conn.close()


def permitir(token):
    if token not in sesiones:
        raise HTTPException(401, "Vuelve a entrar")


@app.get("/")
def inicio():
    return FileResponse(WEB)


@app.post("/api/entrar")
def entrar(d: dict = Body(...)):
    ahora = time.time()
    fallos[:] = [t for t in fallos if ahora - t < 60]
    if len(fallos) >= 5:
        raise HTTPException(429, "Demasiados intentos. Espera un minuto.")
    with bd() as db:
        if not db.tiene_password():
            raise HTTPException(403, "Primero crea una contraseña en la PC.")
        if not db.verificar_password(str(d.get("clave", ""))):
            fallos.append(ahora)
            raise HTTPException(403, "Contraseña incorrecta")
    token = secrets.token_hex(16)
    sesiones.add(token)
    return {"token": token}


@app.get("/api/productos")
def productos(q: str = "", x_token: str = Header("")):
    permitir(x_token)
    with bd() as db:
        return {"moneda": db.leer_config("moneda", "C$"),
                "iva": {"pct": float(recibos.leer_monto(db.leer_config("iva", "0") or "0")),
                        "activo": db.leer_config("cobrar_iva", "1") == "1"}, "productos": [
            {"codigo": r["codigo_barras"], "nombre": base.etiqueta_producto(r),
             "stock": r["cantidad_stock"], "precio": float(base.precio_de(r)),
             "costo": float(base.precio_de(r, "precio_costo")), "categoria": r["categoria"] or "",
             "vence": r["fecha_vencimiento"] or "",
             "estado": base.estado_vencimiento(r["fecha_vencimiento"])}
            for r in db.buscar(q)]}


@app.post("/api/venta")
def vender(d: dict = Body(...), x_token: str = Header("")):
    permitir(x_token)
    with candado, bd() as db:
        clave = str(d.get("id", ""))
        if clave in hechas:                          # doble toque o reintento
            return hechas[clave]
        try:
            items, precios, costos = [], {}, {}
            for it in d["items"]:
                r, cant = db.obtener(str(it["codigo"])), int(it["cantidad"])
                if r is None or cant <= 0 or base.precio_de(r) <= 0:
                    raise ValueError("Producto sin precio o no válido")
                c = r["codigo_barras"]
                items.append((c, base.etiqueta_producto(r), cant))
                precios[c] = base.precio_de(r)
                if base.precio_de(r, "precio_costo") > 0:
                    costos[c] = base.precio_de(r, "precio_costo")
            if not items:
                raise ValueError("La venta está vacía")
            pct = recibos.leer_monto(db.leer_config("iva", "0") or "0")
            incluido = db.leer_config("iva_incluido", "1") == "1"
            if not d.get("iva", db.leer_config("cobrar_iva", "1") == "1"):
                pct = Decimal(0)                     # esta venta va sin IVA
            total = recibos.totales([(c, x, q, precios[c]) for c, x, q in items],
                                    Decimal(0), pct, incluido)["total"]
            cobro = {"moneda": db.leer_config("moneda", "C$"), "descuento": Decimal(0),
                     "iva_pct": pct, "iva_incluido": incluido, "recibido": None,
                     "forma_pago": str(d.get("pago", "Efectivo"))[:30], "referencia": "",
                     "vendedor": "Celular", "precios": precios, "costos": costos}
            n = int(db.leer_config("recibo_siguiente", "1"))
            for intento in range(5):
                while db.numero_usado("%06d" % n):
                    n += 1
                try:
                    db.guardar_factura("VENTA", "%06d" % n, str(d.get("cliente", ""))[:80],
                                       date.today().isoformat(), "", "", items, cobro)
                    break
                except ValueError:
                    if intento == 4 or not db.numero_usado("%06d" % n):
                        raise
            db.guardar_config("recibo_siguiente", str(n + 1))
        except (ValueError, KeyError, TypeError) as e:
            raise HTTPException(400, str(e))
        hechas[clave or secrets.token_hex(8)] = res = {"numero": "%06d" % n, "total": float(total)}
        return res


@app.get("/api/reporte")
def reporte(x_token: str = Header("")):
    permitir(x_token)
    hoy = date.today()
    with bd() as db:
        ventas = db.ventas_con_precio(hoy.replace(day=1).isoformat(), hoy.isoformat())
        dia = [v for v in ventas if v["fecha"] == hoy.isoformat()]
        return {"moneda": db.leer_config("moneda", "C$"),
                "filas": [[t, len(v), float(sum(x["total"] for x in v)),
                           float(sum(x["ganancia"] for x in v))]
                          for t, v in (("Hoy", dia), ("Este mes", ventas))]}


def ip_local():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))             # no envía nada
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def iniciar(puerto=8000):
    prueba = socket.socket()
    if not sys.platform.startswith("win"):           # en Linux/Mac un puerto recién cerrado sigue «ocupado» un rato
        prueba.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        prueba.bind(("0.0.0.0", puerto))             # falla si ya hay otro programa abierto
    finally:
        prueba.close()
    servidor = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=puerto, log_config=None,
                                             loop="asyncio", http="h11", lifespan="off"))
    threading.Thread(target=servidor.run, daemon=True).start()
    return "http://%s:%d" % (ip_local(), puerto)
