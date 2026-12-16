[app]
title = Inventario Cosmeticos
package.name = inventariocosmeticos
package.domain = org.inventario

source.dir = .
source.include_exts = py,png,jpg,kv,atlas

version = 1.1
requirements = python3,kivy==2.3.0,sqlite3,pyjnius

orientation = portrait
fullscreen = 0

# Bluetooth para la impresora de stickers (no dividir esta linea)
android.extra_manifest_application_arguments = ./manifest_app.xml
android.permissions = INTERNET, VIBRATE, (name=android.permission.BLUETOOTH;maxSdkVersion=30), (name=android.permission.BLUETOOTH_ADMIN;maxSdkVersion=30), (name=android.permission.ACCESS_FINE_LOCATION;maxSdkVersion=30), android.permission.BLUETOOTH_CONNECT, (name=android.permission.BLUETOOTH_SCAN;usesPermissionFlags=neverForLocation)
# Codigo Java del soporte BLE
android.add_src = java
android.api = 33
android.minapi = 21
android.ndk = 25b
android.ndk_api = 21
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True

# Version estable de python-for-android (usa Python 3.11, compatible con Kivy 2.3.0)
p4a.branch = v2024.01.21

[buildozer]
log_level = 2
warn_on_root = 1
