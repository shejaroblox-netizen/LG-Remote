[app]
title = LG Remote
package.name = lgremote
package.domain = org.lgremote
source.dir = .
source.include_exts = py,png,jpg,json
source.exclude_dirs = .github,bin,.buildozer,__pycache__
version = 1.0.0

# Pure-Python TV library (pywebostv + ws4py) plus what it imports.
requirements = python3,kivy==2.3.0,openssl,pywebostv,ws4py,requests,urllib3,idna,charset-normalizer,certifi

orientation = all
fullscreen = 0

# Wi-Fi control + SSDP discovery. No other permissions are needed.
android.permissions = INTERNET,ACCESS_NETWORK_STATE,ACCESS_WIFI_STATE,CHANGE_WIFI_MULTICAST_STATE

# Works on Android 5.0 (API 21) and newer, on 64-bit and older 32-bit devices.
android.minapi = 21
android.api = 34
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True
android.allow_backup = True

[buildozer]
log_level = 2
warn_on_root = 1
