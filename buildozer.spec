[app]
title = TikTok Downloader
package.name = tiktokdownloader
package.domain = org.example
source.dir = .
source.include_exts = py,ttf
version = 1.0
requirements = python3,kivy,yt-dlp,certifi,openssl,pyjnius,android,arabic-reshaper,python-bidi==0.4.2,six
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
