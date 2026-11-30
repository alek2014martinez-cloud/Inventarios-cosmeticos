# -*- coding: utf-8 -*-
"""
Transporte Bluetooth para Android: clásico (SPP/RFCOMM) y BLE.
Todo lo lento corre en un único hilo de trabajo; los resultados vuelven al hilo
de Kivy con Clock. En PC el módulo se importa sin error, pero no imprime.
"""
import queue
import threading
import time

from kivy.clock import Clock
from kivy.utils import platform

ANDROID = platform == "android"

UUID_SPP = "00001101-0000-1000-8000-00805F9B34FB"
CLASE_BLE = "org.inventario.bt.BleImpresora"
SEGUNDOS_INACTIVA = 20          # se libera la impresora tras este tiempo sin usarla


class ErrorImpresora(Exception):
    """Error con un mensaje listo para mostrar al usuario."""


_clases = {}


def _clase(nombre):
    """
    autoclass con caché. Las clases propias (BLE) deben cargarse primero desde el
    hilo principal: un hilo secundario de Android no las encuentra.
    """
    if nombre not in _clases:
        from jnius import autoclass
        _clases[nombre] = autoclass(nombre)
    return _clases[nombre]


def _precargar():
    for nombre in ("android.bluetooth.BluetoothAdapter", "java.util.UUID",
                   "android.bluetooth.BluetoothDevice", "android.bluetooth.BluetoothSocket",
                   "java.io.OutputStream", "org.kivy.android.PythonActivity"):
        _clase(nombre)


def _clase_ble():
    try:
        return _clase(CLASE_BLE)
    except Exception:
        raise ErrorImpresora(
            "Este APK no incluye el soporte BLE. Revisa 'android.add_src = java' en "
            "buildozer.spec y vuelve a compilar.")


def _adaptador():
    adaptador = _clase("android.bluetooth.BluetoothAdapter").getDefaultAdapter()
    if adaptador is None:
        raise ErrorImpresora("Este dispositivo no tiene Bluetooth.")
    if not adaptador.isEnabled():
        raise ErrorImpresora("El Bluetooth está apagado. Enciéndelo e intenta de nuevo.")
    return adaptador


def _actividad():
    return _clase("org.kivy.android.PythonActivity").mActivity


def _sdk():
    return _clase("android.os.Build$VERSION").SDK_INT


def _en_hilo_auxiliar(funcion):
    """
    Ejecuta funcion y separa el hilo de Java al terminar. Si un hilo (incluido un
    threading.Timer) usa Java y muere sin separarse, Android puede cerrar la app.
    """
    try:
        funcion()
    finally:
        if ANDROID:
            import jnius
            jnius.detach()


# ---------------------------------------------------------------- Permisos
def pedir_permisos(para_buscar, al_terminar):
    """
    Pide los permisos en tiempo de ejecución y llama al_terminar(ok, mensaje)
    en el hilo de Kivy. para_buscar=True para escanear dispositivos BLE.
    """
    if not ANDROID:
        al_terminar(False, "El Bluetooth solo funciona en el teléfono (Android).")
        return
    try:
        from android.permissions import check_permission, request_permissions
        if _sdk() >= 31:
            necesarios = ["android.permission.BLUETOOTH_CONNECT"]
            if para_buscar:
                necesarios.append("android.permission.BLUETOOTH_SCAN")
            aviso = ("Falta el permiso 'Dispositivos cercanos'. Actívalo en Ajustes > "
                     "Aplicaciones > (esta app) > Permisos.")
        else:
            necesarios = ["android.permission.ACCESS_FINE_LOCATION"] if para_buscar else []
            aviso = ("Para buscar impresoras BLE, Android 11 o anterior exige el permiso "
                     "de Ubicación (y tener la ubicación encendida).")

        if all(check_permission(p) for p in necesarios):
            al_terminar(True, "")
            return

        def respuesta(_permisos, resultados):
            ok = bool(resultados) and all(resultados)
            Clock.schedule_once(lambda dt: al_terminar(ok, "" if ok else aviso), 0)

        request_permissions(necesarios, respuesta)
    except Exception as e:
        al_terminar(False, f"No se pudieron pedir los permisos: {e}")


def abrir_ajustes_bluetooth():
    """Abre los ajustes de Android para encender Bluetooth o vincular la impresora."""
    if not ANDROID:
        raise ErrorImpresora("Solo disponible en Android.")
    intent = _clase("android.content.Intent")("android.settings.BLUETOOTH_SETTINGS")
    _actividad().startActivity(intent)


def impresoras_vinculadas():
    """Lista [(nombre, mac)] de dispositivos ya vinculados en Android."""
    try:
        lista = []
        iterador = _adaptador().getBondedDevices().iterator()
        while iterador.hasNext():
            d = iterador.next()
            lista.append((d.getName() or "Sin nombre", d.getAddress()))
        return sorted(lista, key=lambda x: x[0].lower())
    except ErrorImpresora:
        raise
    except Exception as e:
        raise ErrorImpresora(f"No se pudo leer la lista de dispositivos: {e}")


# ---------------------------------------------------------------- Transportes
class TransporteSPP:
    """Bluetooth clásico (puerto serie RFCOMM)."""

    def __init__(self):
        self.socket = None
        self.cancelado = False
        self.enviados = 0

    def conectar(self, mac):
        adaptador = _adaptador()
        try:
            adaptador.cancelDiscovery()      # en Android 12+ puede exigir SCAN
        except Exception:
            pass
        dispositivo = adaptador.getRemoteDevice(mac)
        uuid = _clase("java.util.UUID").fromString(UUID_SPP)
        ultimo = ""
        for metodo in ("createRfcommSocketToServiceRecord",
                       "createInsecureRfcommSocketToServiceRecord"):
            if self.cancelado:
                break
            guardian = None
            try:
                self.socket = getattr(dispositivo, metodo)(uuid)
                guardian = threading.Timer(15, _en_hilo_auxiliar, (self._cerrar_socket,))
                guardian.daemon = True
                guardian.start()
                self.socket.connect()
                return
            except Exception as e:
                ultimo = str(e)
                self._cerrar_socket()
                time.sleep(0.6)
            finally:
                if guardian is not None:
                    guardian.cancel()
        raise ErrorImpresora(
            "No se pudo conectar. Verifica que la impresora esté encendida, cerca, "
            "vinculada y libre (cierra otras apps de impresión). Si es solo BLE, cambia "
            f"la conexión a BLE.\nDetalle: {ultimo[:150]}")

    def enviar(self, datos):
        self.enviados = 0
        # Si la impresora deja de recibir, write() se bloquea: el guardián lo corta.
        guardian = threading.Timer(30 + len(datos) / 1000.0, _en_hilo_auxiliar,
                                   (self._cerrar_socket,))
        guardian.daemon = True
        guardian.start()
        try:
            salida = self.socket.getOutputStream()
            for i in range(0, len(datos), 512):
                trozo = bytes(datos[i:i + 512])
                salida.write(trozo)
                salida.flush()
                self.enviados += len(trozo)
                time.sleep(0.03)
            # Muchas impresoras económicas pierden datos si se cierra enseguida.
            time.sleep(min(3.0, 0.3 + len(datos) / 8000.0))
        finally:
            guardian.cancel()

    def _cerrar_socket(self):
        s = self.socket
        if s is not None:
            try:
                s.close()
            except Exception:
                pass

    def cerrar(self):
        self._cerrar_socket()
        self.socket = None


class TransporteBLE:
    """BLE (GATT). La lógica de callbacks vive en BleImpresora.java."""

    def __init__(self):
        self.gatt = _clase_ble()()
        self.enviados = 0

    def conectar(self, mac):
        _adaptador()
        error = self.gatt.conectar(_actividad(), mac, 15000)
        if error:
            raise ErrorImpresora(error)

    def enviar(self, datos):
        self.enviados = 0
        error = self.gatt.enviar(bytes(datos))
        self.enviados = self.gatt.getEnviados()
        if error:
            raise ErrorImpresora(error)
        time.sleep(min(2.0, 0.3 + len(datos) / 8000.0))

    def cerrar(self):
        try:
            self.gatt.cerrar()
        except Exception:
            pass


# ---------------------------------------------------------------- Gestor
class GestorImpresora:
    """Cola de un solo trabajo a la vez, con reutilización y cierre de la conexión."""

    def __init__(self):
        self._cola = queue.Queue()
        self._hilo = None
        self._candado = threading.Lock()
        self._transporte = None
        self._destino = None
        self._ocupado = False
        self._cancelado = False

    @property
    def ocupado(self):
        return self._ocupado

    # ----- Llamadas desde la interfaz -----
    def imprimir(self, mac, conexion, datos, al_terminar):
        """al_terminar(ok, mensaje) se llama en el hilo de Kivy."""
        if not mac:
            al_terminar(False, "Primero elige una impresora.")
            return
        try:
            _precargar()
            if conexion == "BLE":
                _clase_ble()
                _clase("android.os.Build$VERSION")
        except Exception as e:
            al_terminar(False, str(e))
            return
        self._encolar(lambda: self._trabajo_imprimir(mac, conexion, datos), al_terminar)

    def buscar_ble(self, al_terminar):
        """al_terminar(ok, lista [(nombre, mac)] o mensaje de error)."""
        try:
            _precargar()
            clase = _clase_ble()
            actividad = _actividad()
        except Exception as e:
            al_terminar(False, str(e))
            return

        def trabajo():
            _adaptador()
            self._soltar()
            filas = clase.escanear(actividad, 7000)
            if filas is None:
                raise ErrorImpresora(
                    "No se pudo buscar. Revisa Bluetooth y permisos (en Android 11 o "
                    "anterior, enciende también la ubicación).")
            lista = []
            for fila in filas:
                mac, _, nombre = fila.partition("\t")
                lista.append((nombre or "Sin nombre", mac))
            return sorted(lista, key=lambda x: (x[0] == "Sin nombre", x[0].lower()))

        self._encolar(trabajo, al_terminar)

    def desconectar(self):
        """Cancela lo que esté en curso y libera la impresora sin bloquear la UI."""
        self._cancelado = True
        t = self._transporte
        if t is None:
            return

        def cerrar():
            if isinstance(t, TransporteSPP):
                t.cancelado = True
            t.cerrar()

        threading.Thread(target=_en_hilo_auxiliar, args=(cerrar,), daemon=True).start()

    # ----- Hilo de trabajo -----
    def _encolar(self, trabajo, al_terminar):
        with self._candado:
            if self._ocupado:
                libre = False
            else:
                libre = self._ocupado = True
                self._cancelado = False
        if not libre:
            al_terminar(False, "Espera: hay otra operación Bluetooth en curso.")
            return
        # El hilo de trabajo es permanente: nunca termina mientras la app está abierta.
        if self._hilo is None or not self._hilo.is_alive():
            self._hilo = threading.Thread(target=self._bucle, daemon=True)
            self._hilo.start()
        self._cola.put((trabajo, al_terminar))

    def _bucle(self):
        while True:
            try:
                trabajo, al_terminar = self._cola.get(timeout=SEGUNDOS_INACTIVA)
            except queue.Empty:
                self._soltar()
                continue
            try:
                ok, resultado = True, trabajo()
            except ErrorImpresora as e:
                ok, resultado = False, str(e)
                self._soltar()
            except Exception as e:
                ok, resultado = False, f"Error de Bluetooth: {str(e)[:200]}"
                self._soltar()
            if not ok and self._cancelado:
                resultado = "Operación cancelada."
            self._ocupado = False
            Clock.schedule_once(
                lambda dt, f=al_terminar, o=ok, r=resultado: f(o, r), 0)

    def _soltar(self):
        t, self._transporte, self._destino = self._transporte, None, None
        if t is not None:
            t.cerrar()

    def _abrir(self, mac, conexion):
        self._soltar()
        if self._cancelado:
            raise ErrorImpresora("Operación cancelada.")
        t = TransporteBLE() if conexion == "BLE" else TransporteSPP()
        self._transporte = t                # visible para poder cancelar la conexión
        t.conectar(mac)
        if self._cancelado:
            raise ErrorImpresora("Operación cancelada.")
        self._destino = (mac, conexion)

    def _trabajo_imprimir(self, mac, conexion, datos):
        reutilizada = self._transporte is not None and self._destino == (mac, conexion)
        if not reutilizada:
            self._abrir(mac, conexion)
        try:
            self._transporte.enviar(datos)
        except Exception as e:
            enviados = self._transporte.enviados if self._transporte else 0
            # Solo se reintenta si no salió ni un byte: así no se duplican stickers.
            if reutilizada and enviados == 0 and not self._cancelado:
                self._abrir(mac, conexion)
                self._transporte.enviar(datos)
            elif enviados:
                raise ErrorImpresora(
                    "La conexión se cortó durante el envío. Revisa cuántos stickers "
                    f"salieron antes de reimprimir.\nDetalle: {str(e)[:150]}")
            else:
                raise
        return "Datos enviados a la impresora."


gestor = GestorImpresora()
