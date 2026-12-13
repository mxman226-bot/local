[app]
title = Video Downloader
package.name = tiktokdownloader
package.domain = com.mohamedayman
source.dir = .
source.include_exts = py,ttf,otf,png
version.regex = __version__ = ['"](.*)['"]
version.filename = %(source.dir)s/main.py
icon.filename = %(source.dir)s/icon.png
presplash.filename = %(source.dir)s/icon.png
android.presplash_color = #0B0B12
requirements = python3,kivy,yt-dlp,certifi,openssl,pyjnius,android
orientation = portrait
fullscreen = 0
android.permissions = INTERNET, (name=android.permission.WRITE_EXTERNAL_STORAGE;maxSdkVersion=28)
android.api = 33
android.minapi = 24
android.ndk = 25b
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True
p4a.branch = v2024.01.21

[buildozer]
log_level = 2
