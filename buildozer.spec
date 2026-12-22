[app]
title = Nazzel
package.name = tiktokdownloader
package.domain = com.mohamedayman
source.dir = .
source.include_exts = py,ttf,otf,png
version.regex = __version__ = ['"](.*)['"]
version.filename = %(source.dir)s/main.py
icon.filename = %(source.dir)s/icon.png
presplash.filename = %(source.dir)s/icon.png
android.presplash_color = #0A1030
requirements = python3,kivy,yt-dlp,certifi,openssl,pyjnius,android,arabic-reshaper,python-bidi==0.4.2,six
orientation = portrait
fullscreen = 0
android.permissions = INTERNET, ACCESS_NETWORK_STATE, POST_NOTIFICATIONS, (name=android.permission.WRITE_EXTERNAL_STORAGE;maxSdkVersion=28)
android.api = 33
android.enable_androidx = True
android.gradle_dependencies = com.unity3d.ads:unity-ads:4.16.1, com.google.android.gms:play-services-auth:20.7.0
android.manifest.intent_filters = intent_filters.xml
android.add_src = java
android.minapi = 24
android.ndk = 25b
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True
p4a.branch = v2024.01.21

[buildozer]
log_level = 2
