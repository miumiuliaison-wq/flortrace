[app]
title = flortrace
package.name = bumo
package.domain = com.local

# 由 scripts/prepare_android.py 生成：包含 bumo/ 包与入口 main.py
source.dir = build_src
source.include_exts = py,html,css,js,json,txt,pem,png,svg,jpg,jpeg,ico,woff2,ttf
source.exclude_dirs = bin, .buildozer, __pycache__

version = 2.5.0
icon.filename = %(source.dir)s/bumo/assets/web/brand/lily-android.png
presplash.filename = %(source.dir)s/bumo/assets/web/flowers/startup.jpg
presplash.color = #080B12
requirements = python3

orientation = portrait
fullscreen = 0
android.permissions = INTERNET, FOREGROUND_SERVICE, FOREGROUND_SERVICE_DATA_SYNC, WAKE_LOCK, ACCESS_NETWORK_STATE, ACCESS_WIFI_STATE, POST_NOTIFICATIONS, REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, ACCESS_COARSE_LOCATION, ACCESS_FINE_LOCATION
android.api = 33
android.minapi = 24
android.ndk_api = 24
android.ndk = 28c
android.archs = arm64-v8a, armeabi-v7a
android.allow_backup = False
android.accept_sdk_license = True

# 桌面 WebView 外壳：Python 起本地服务，外壳只负责加载 127.0.0.1:5000
p4a.bootstrap = webview
p4a.source_dir = ./p4a-flortrace

[buildozer]
log_level = 2
warn_on_root = 0
