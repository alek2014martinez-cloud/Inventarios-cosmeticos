package org.inventario.bt;

import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothGatt;
import android.bluetooth.BluetoothGattCallback;
import android.bluetooth.BluetoothGattCharacteristic;
import android.bluetooth.BluetoothGattService;
import android.bluetooth.BluetoothProfile;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.bluetooth.le.ScanResult;
import android.content.Context;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

/**
 * Puente BLE para impresoras térmicas. pyjnius no puede heredar de las clases
 * abstractas BluetoothGattCallback y ScanCallback, por eso esta parte va en Java.
 * Los métodos son bloqueantes: llamarlos siempre desde un hilo secundario.
 * Devuelven null si todo salió bien, o el mensaje de error.
 */
public class BleImpresora {

    private static final int EV_LISTO = 1;
    private static final int EV_ESCRITO = 2;
    private static final int EV_FALLO = 3;

    /** Características de escritura habituales en impresoras BLE (en orden de preferencia). */
    private static final String[] CONOCIDAS = {
        "00002af1-0000-1000-8000-00805f9b34fb",
        "0000ff02-0000-1000-8000-00805f9b34fb",
        "49535343-8841-43f4-a8d4-ecbe34729bb3",
        "bef8d6c9-9c21-4c9e-b632-bd58c1009f9f",
        "0000ffe1-0000-1000-8000-00805f9b34fb"
    };

    private final LinkedBlockingQueue<int[]> eventos = new LinkedBlockingQueue<int[]>();
    private volatile BluetoothGatt gatt;
    private volatile BluetoothGattCharacteristic destino;
    private volatile boolean cerrado = false;
    private volatile boolean serviciosPedidos = false;
    private volatile int mtu = 23;
    private volatile int enviados = 0;

    private final BluetoothGattCallback callback = new BluetoothGattCallback() {
        @Override
        public void onConnectionStateChange(BluetoothGatt g, int estado, int nuevo) {
            if (estado == BluetoothGatt.GATT_SUCCESS && nuevo == BluetoothProfile.STATE_CONNECTED) {
                // Se pide un MTU mayor; si no se puede, se pasa directo a los servicios.
                if (!g.requestMtu(185)) {
                    descubrir(g);
                } else {
                    vigilarMtu(g);
                }
            } else if (nuevo == BluetoothProfile.STATE_DISCONNECTED
                    || estado != BluetoothGatt.GATT_SUCCESS) {
                destino = null;
                eventos.offer(new int[] {EV_FALLO, estado});
            }
        }

        @Override
        public void onMtuChanged(BluetoothGatt g, int valor, int estado) {
            if (estado == BluetoothGatt.GATT_SUCCESS) {
                mtu = valor;
            }
            descubrir(g);
        }

        @Override
        public void onServicesDiscovered(BluetoothGatt g, int estado) {
            destino = elegir(g);
            if (estado == BluetoothGatt.GATT_SUCCESS && destino != null) {
                eventos.offer(new int[] {EV_LISTO, 0});
            } else {
                eventos.offer(new int[] {EV_FALLO, estado});
            }
        }

        @Override
        public void onCharacteristicWrite(BluetoothGatt g, BluetoothGattCharacteristic c, int estado) {
            eventos.offer(new int[] {EV_ESCRITO, estado});
        }
    };

    private synchronized void descubrir(BluetoothGatt g) {
        if (!serviciosPedidos && !cerrado) {
            serviciosPedidos = true;
            if (!g.discoverServices()) {
                eventos.offer(new int[] {EV_FALLO, -1});
            }
        }
    }

    /** Algunas impresoras nunca responden al cambio de MTU. */
    private void vigilarMtu(final BluetoothGatt g) {
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    Thread.sleep(2000);
                    descubrir(g);
                } catch (Exception e) {
                    // La conexión ya se cerró.
                }
            }
        }).start();
    }

    private static boolean escribible(BluetoothGattCharacteristic c) {
        return (c.getProperties() & (BluetoothGattCharacteristic.PROPERTY_WRITE
                | BluetoothGattCharacteristic.PROPERTY_WRITE_NO_RESPONSE)) != 0;
    }

    private static BluetoothGattCharacteristic elegir(BluetoothGatt g) {
        for (String uuid : CONOCIDAS) {
            UUID buscado = UUID.fromString(uuid);
            for (BluetoothGattService s : g.getServices()) {
                BluetoothGattCharacteristic c = s.getCharacteristic(buscado);
                if (c != null && escribible(c)) {
                    return c;
                }
            }
        }
        for (BluetoothGattService s : g.getServices()) {
            String id = s.getUuid().toString();
            // Se omiten los servicios estándar del sistema (0x1800, 0x1801, 0x180A, 0x180F).
            if (id.startsWith("00001800") || id.startsWith("00001801")
                    || id.startsWith("0000180a") || id.startsWith("0000180f")) {
                continue;
            }
            for (BluetoothGattCharacteristic c : s.getCharacteristics()) {
                if (escribible(c)) {
                    return c;
                }
            }
        }
        return null;
    }

    public String conectar(Context contexto, String mac, int esperaMs) {
        try {
            cerrado = false;
            serviciosPedidos = false;
            mtu = 23;
            eventos.clear();
            BluetoothDevice d = BluetoothAdapter.getDefaultAdapter().getRemoteDevice(mac);
            gatt = d.connectGatt(contexto.getApplicationContext(), false, callback,
                    BluetoothDevice.TRANSPORT_LE);
            if (gatt == null) {
                return "No se pudo iniciar la conexión BLE.";
            }
            int[] ev = eventos.poll(esperaMs, TimeUnit.MILLISECONDS);
            if (cerrado) {
                return "Conexión cancelada.";
            }
            if (ev == null || ev[0] != EV_LISTO) {
                cerrar();
                String codigo = ev == null ? "sin respuesta" : "código " + ev[1];
                return "No se pudo conectar por BLE (" + codigo + "). Verifica que la impresora "
                        + "esté encendida y libre, o prueba la conexión Clásica (SPP).";
            }
            return null;
        } catch (Exception e) {
            cerrar();
            return "Error BLE: " + e.getMessage();
        }
    }

    @SuppressWarnings("deprecation")
    public String enviar(byte[] datos) {
        enviados = 0;
        try {
            // Descarta eventos viejos; si la conexión se perdió, destino ya es null.
            eventos.clear();
            BluetoothGatt g = gatt;
            BluetoothGattCharacteristic c = destino;
            if (g == null || c == null || cerrado) {
                return "La impresora BLE no está conectada.";
            }
            boolean conRespuesta =
                    (c.getProperties() & BluetoothGattCharacteristic.PROPERTY_WRITE) != 0;
            c.setWriteType(conRespuesta
                    ? BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
                    : BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE);
            int tam = Math.max(20, Math.min(mtu - 3, 180));
            for (int i = 0; i < datos.length; i += tam) {
                byte[] trozo = Arrays.copyOfRange(datos, i, Math.min(i + tam, datos.length));
                c.setValue(trozo);
                boolean aceptado = false;
                for (int intento = 0; intento < 50 && !aceptado && !cerrado; intento++) {
                    aceptado = g.writeCharacteristic(c);
                    if (!aceptado) {
                        Thread.sleep(20);
                    }
                }
                if (!aceptado) {
                    return "La impresora BLE no aceptó los datos.";
                }
                int[] ev = eventos.poll(5000, TimeUnit.MILLISECONDS);
                if (cerrado || ev == null || ev[0] != EV_ESCRITO
                        || ev[1] != BluetoothGatt.GATT_SUCCESS) {
                    return "Se perdió la conexión BLE durante el envío.";
                }
                enviados = i + trozo.length;
                if (!conRespuesta) {
                    Thread.sleep(20);
                }
            }
            return null;
        } catch (Exception e) {
            return "Error BLE: " + e.getMessage();
        }
    }

    public int getEnviados() {
        return enviados;
    }

    public void cerrar() {
        cerrado = true;
        eventos.offer(new int[] {EV_FALLO, -2});
        BluetoothGatt g = gatt;
        gatt = null;
        destino = null;
        if (g != null) {
            try {
                g.disconnect();
                g.close();
            } catch (Exception e) {
                // Nada que hacer: el recurso ya no está disponible.
            }
        }
    }

    /** Busca dispositivos BLE. Devuelve filas "MAC\tnombre", o null si falló. */
    public static String[] escanear(Context contexto, int duracionMs) {
        try {
            BluetoothAdapter adaptador = BluetoothAdapter.getDefaultAdapter();
            BluetoothLeScanner escaner = adaptador.getBluetoothLeScanner();
            if (escaner == null) {
                return null;
            }
            final Map<String, String> hallados = new LinkedHashMap<String, String>();
            final int[] fallo = {0};
            ScanCallback cb = new ScanCallback() {
                @Override
                public void onScanResult(int tipo, ScanResult r) {
                    String mac = r.getDevice().getAddress();
                    String nombre = r.getScanRecord() == null
                            ? null : r.getScanRecord().getDeviceName();
                    synchronized (hallados) {
                        if (nombre != null && nombre.length() > 0) {
                            hallados.put(mac, nombre);
                        } else if (!hallados.containsKey(mac)) {
                            hallados.put(mac, "");
                        }
                    }
                }

                @Override
                public void onScanFailed(int codigo) {
                    fallo[0] = codigo;
                }
            };
            escaner.startScan(cb);
            try {
                Thread.sleep(duracionMs);
            } finally {
                escaner.stopScan(cb);
            }
            ArrayList<String> filas = new ArrayList<String>();
            synchronized (hallados) {
                if (fallo[0] != 0 && hallados.isEmpty()) {
                    return null;
                }
                for (Map.Entry<String, String> e : hallados.entrySet()) {
                    filas.add(e.getKey() + "\t" + e.getValue());
                }
            }
            return filas.toArray(new String[0]);
        } catch (Exception e) {
            return null;
        }
    }
}
