# -*- coding: utf-8 -*-
"""تنزيل فيديوهات تيك توك - نسخة أندرويد (Kivy)."""

import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

import certifi

# أندرويد محتاج نحدد له مكان شهادات الأمان علشان الاتصال يشتغل
os.environ["SSL_CERT_FILE"] = certifi.where()

import arabic_reshaper
from bidi.algorithm import get_display
from kivy.app import App
from kivy.clock import Clock
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.utils import platform

FONT = "DejaVuSans.ttf"

if platform == "android":
    # Kivy بيبدّل stdout و stderr بشكل بيوقّع yt-dlp
    # ('str' object has no attribute 'write') فبنوجّههم لملف فاضي
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")


def ar(text):
    """تظبيط العربي: Kivy لوحده بيعرض الحروف مقطعة ومعكوسة."""
    return get_display(arabic_reshaper.reshape(text))


class Root(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(orientation="vertical", padding=dp(16), spacing=dp(12), **kwargs)

        self.add_widget(Label(
            text="TikTok Downloader",
            size_hint_y=None, height=dp(48), font_size=sp(24),
        ))

        self.url = TextInput(
            hint_text=ar("الصق لينك الفيديو هنا"),
            font_name=FONT, multiline=False,
            size_hint_y=None, height=dp(52), font_size=sp(16),
        )
        self.add_widget(self.url)

        self.btn = Button(
            text=ar("تنزيل"), font_name=FONT,
            size_hint_y=None, height=dp(56), font_size=sp(20),
        )
        self.btn.bind(on_release=self.start_download)
        self.add_widget(self.btn)

        self.status = Label(font_name=FONT, font_size=sp(15), halign="center", valign="top")
        self.status.bind(size=lambda label, size: setattr(label, "text_size", size))
        self.add_widget(self.status)

        self.android = None
        if platform == "android":
            self.setup_android()

    def setup_android(self):
        # لازم تحميل الكلاسات دي من الخيط الرئيسي
        from jnius import autoclass
        sdk = autoclass("android.os.Build$VERSION").SDK_INT
        self.android = {
            "sdk": sdk,
            "activity": autoclass("org.kivy.android.PythonActivity").mActivity,
            "values": autoclass("android.content.ContentValues"),
            "columns": autoclass("android.provider.MediaStore$MediaColumns"),
        }
        if sdk >= 29:
            self.android["downloads"] = autoclass("android.provider.MediaStore$Downloads")
        else:
            from android.permissions import Permission, request_permissions
            request_permissions([Permission.WRITE_EXTERNAL_STORAGE])

    def start_download(self, *_):
        url = self.url.text.strip()
        if "tiktok.com" not in url:
            self.status.text = ar("لينك غير صحيح")
            return
        self.btn.disabled = True
        self.status.text = ar("جاري التنزيل...")
        cache = App.get_running_app().user_data_dir
        threading.Thread(target=self.work, args=(url, cache), daemon=True).start()

    def work(self, url, cache):
        try:
            import yt_dlp
            with tempfile.TemporaryDirectory(dir=cache) as tmp:
                options = {
                    "outtmpl": str(Path(tmp) / "%(uploader,id)s - %(title).60B [%(id)s].%(ext)s"),
                    "format": "b",
                    "noplaylist": True,
                    "noprogress": True,
                    "retries": 3,
                }
                with yt_dlp.YoutubeDL(options) as ydl:
                    ydl.download([url])
                files = [f for f in Path(tmp).iterdir() if f.is_file()]
                if not files:
                    raise RuntimeError("no file downloaded")
                for f in files:
                    self.save_to_downloads(f)
            self.set_status("تم التنزيل، الملف في مجلد Download")
        except Exception as exc:  # noqa: BLE001
            self.set_status("فشل: " + str(exc)[:200])
        finally:
            if self.android:
                import jnius
                jnius.detach()

    def save_to_downloads(self, src):
        if not self.android:  # تجربة على الكمبيوتر
            shutil.copy(src, Path.home() / "Downloads" / src.name)
            return

        if self.android["sdk"] < 29:  # أندرويد 9 وأقدم
            shutil.copy(src, Path("/storage/emulated/0/Download") / src.name)
            return

        # أندرويد 10 وأحدث: الحفظ عن طريق MediaStore
        columns = self.android["columns"]
        values = self.android["values"]()
        values.put(columns.DISPLAY_NAME, src.name)
        values.put(columns.MIME_TYPE, "video/webm" if src.suffix == ".webm" else "video/mp4")
        values.put(columns.RELATIVE_PATH, "Download")
        resolver = self.android["activity"].getContentResolver()
        uri = resolver.insert(self.android["downloads"].EXTERNAL_CONTENT_URI, values)
        if uri is None:
            raise RuntimeError("could not create file in Download")
        fd = resolver.openFileDescriptor(uri, "w").detachFd()
        with os.fdopen(fd, "wb") as dst, open(src, "rb") as source:
            shutil.copyfileobj(source, dst)

    def set_status(self, text):
        Clock.schedule_once(lambda _dt: self.update_ui(text))

    def update_ui(self, text):
        self.status.text = ar(text)
        self.btn.disabled = False


class TikTokApp(App):
    def build(self):
        return Root()


if __name__ == "__main__":
    TikTokApp().run()
