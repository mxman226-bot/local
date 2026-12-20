[app]
title = Video Downloader
package.name = tiktokdownloader
package.domain = com.mohamedayman
source.dir = .
source.include_exts = py,ttf,otf,png
version.regex = __version__ = ['"](.*)['"]
version.filename = %(source.dir)s/main.py
icon.filename = %(source.dir)s/icon.png
presplash.filename = %(source.dir)s/presplash.png
android.presplash_color = #0B0B12
requirements = python3,kivy,yt-dlp,certifi,openssl,pyjnius,android
orientation = portrait
fullscreen = 0
android.permissions = INTERNET, ACCESS_NETWORK_STATE, (name=android.permission.WRITE_EXTERNAL_STORAGE;maxSdkVersion=28)
android.api = 33
android.enable_androidx = True
android.gradle_dependencies = com.google.android.gms:play-services-ads:22.6.0
android.meta_data = com.google.android.gms.ads.APPLICATION_ID=ca-app-pub-7380989441923126~7102632688
android.add_src = java
android.minapi = 24
android.ndk = 25b
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True
p4a.branch = v2024.01.21

[buildozer]
log_level = 2
