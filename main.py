# -*- coding: utf-8 -*-
"""Video Downloader (TikTok, Instagram, YouTube, Facebook) - Android app (Kivy)."""

import json
import os
import re
import shutil
import ssl
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

import certifi

# Android needs to be told where the SSL certificates are
os.environ["SSL_CERT_FILE"] = certifi.where()

from kivy.app import App
from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from kivy.core.window import Window
from kivy.graphics import Color, Line, RoundedRectangle
from kivy.metrics import dp, sp
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget
from kivy.utils import get_color_from_hex as hex_color
from kivy.utils import platform

if platform == "android":
    # Kivy replaces stdout/stderr in a way that crashes yt-dlp
    # ("'str' object has no attribute 'write'"), so send them nowhere
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")

# Raise this number with every update (buildozer.spec reads it from here)
__version__ = "3.5"
LATEST_URL = "https://api.github.com/repos/mxman226-bot/local/releases/latest"

BOLD = "Poppins-Bold.ttf"
REGULAR = "Poppins-Regular.ttf"
SIGNATURE = "signature.otf"

BG = hex_color("#0B0B12")
CARD = hex_color("#181824")
PINK = hex_color("#FE2C55")
CYAN = hex_color("#25F4EE")
WHITE = hex_color("#FFFFFF")
GREY = hex_color("#8E8EA8")
GOLD = hex_color("#E8C468")

LINK = re.compile(r"https?://[^\s/]*(?:tiktok\.com|instagram\.com|youtube\.com|youtu\.be|facebook\.com|fb\.watch|fb\.com)/\S+")


def rounded(widget, color, radius=16):
    """Draw a rounded background that follows the widget."""
    with widget.canvas.before:
        paint = Color(*color)
        rect = RoundedRectangle(radius=[dp(radius)])

    def update(*_):
        rect.pos, rect.size = widget.pos, widget.size

    widget.bind(pos=update, size=update)
    return paint


def human_size(size):
    if not size:
        return ""
    size = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit in ("B", "KB") else f"{size:.1f} {unit}"
        size /= 1024


def size_of(fmt, duration=None):
    """File size of a format in bytes (exact, or estimated), or None."""
    size = fmt.get("filesize") or fmt.get("filesize_approx")
    if not size and duration and fmt.get("tbr"):
        size = fmt["tbr"] * 1000 / 8 * duration
    return size


def build_choices(info):
    """List the real qualities of a video: [{height, label, tag, selector}], best first."""
    formats = info.get("formats") or []
    duration = info.get("duration")

    audios = [f for f in formats if f.get("vcodec") == "none" and f.get("acodec") != "none"]
    best_audio = max(audios, key=lambda f: (f.get("ext") == "m4a", f.get("abr") or f.get("tbr") or 0),
                     default=None)
    audio_size = size_of(best_audio, duration) if best_audio else None

    groups = {}
    for f in formats:
        if f.get("vcodec") == "none" or f.get("ext") == "mhtml":
            continue
        if "storyboard" in str(f.get("format_note", "")).lower() or not f.get("format_id"):
            continue
        groups.setdefault(f.get("height") or 0, []).append(f)

    def score(f):
        codec = str(f.get("vcodec") or "")
        return (f.get("acodec") != "none",              # picture + sound in one file
                codec.startswith(("avc", "h264")),       # plays on every phone
                f.get("ext") == "mp4",
                str(f.get("protocol", "")).startswith("http"),
                f.get("tbr") or 0)

    choices = []
    for height, group in groups.items():
        best = max(group, key=score)
        size = size_of(best, duration)
        if best.get("acodec") == "none":
            # picture only (YouTube, Facebook HD...): the sound is downloaded next to it
            selector = f"{best['format_id']},ba[ext=m4a]/ba"
            if size and audio_size:
                size += audio_size
        else:
            selector = best["format_id"]
        choices.append({
            "height": height,
            "label": f"{height}p" if height else "Original",
            "tag": human_size(size) or "MP4",
            "selector": selector,
        })
    choices.sort(key=lambda c: c["height"], reverse=True)
    return choices


def version_tuple(text):
    return tuple(int(n) for n in re.findall(r"\d+", text))


def find_update():
    """Return (version, apk link) if GitHub has a newer release, else None."""
    context = ssl.create_default_context(cafile=certifi.where())
    with urllib.request.urlopen(LATEST_URL, timeout=10, context=context) as reply:
        release = json.load(reply)
    if version_tuple(release["tag_name"]) <= version_tuple(__version__):
        return None
    for asset in release["assets"]:
        if asset["name"].endswith(".apk"):
            return release["tag_name"], asset["browser_download_url"]
    return None


def text_label(text, size, color, font=REGULAR, height=None):
    label = Label(text=text, font_size=sp(size), color=color, font_name=font,
                  halign="center", valign="middle")
    label.bind(size=lambda w, s: setattr(w, "text_size", s))
    if height:
        label.size_hint_y = None
        label.height = dp(height)
    return label


class RoundButton(ButtonBehavior, Label):
    def __init__(self, bg, **kwargs):
        kwargs.setdefault("font_name", BOLD)
        kwargs.setdefault("font_size", sp(16))
        super().__init__(**kwargs)
        self.paint = rounded(self, bg)
        self.bind(state=self.fade, disabled=self.fade)

    def fade(self, *_):
        self.paint.a = 0.4 if self.disabled else (0.75 if self.state == "down" else 1)


class QualityButton(RoundButton):
    """Gold card: outlined when idle, filled when chosen."""

    def __init__(self, title, tag, **kwargs):
        super().__init__(CARD, markup=True, halign="center", **kwargs)
        self.text = (f"{title}\n[font={REGULAR}][size={int(sp(9))}]"
                     f"{tag}[/size][/font]")
        with self.canvas.before:
            self.edge = Color(*GOLD)
            self.border = Line(width=dp(1.2))
        self.bind(pos=self.outline, size=self.outline)
        self.select(False)

    def outline(self, *_):
        self.border.rounded_rectangle = (self.x, self.y, self.width, self.height, dp(16))

    def select(self, active):
        self.paint.rgb = (GOLD if active else CARD)[:3]
        self.edge.a = 1 if active else 0.45
        self.color = BG if active else GOLD


class ProgressLine(Widget):
    def __init__(self, **kwargs):
        super().__init__(size_hint_y=None, height=dp(8), **kwargs)
        self.value = 0
        with self.canvas:
            Color(*CARD)
            self.track = RoundedRectangle(radius=[dp(4)])
            Color(*CYAN)
            self.fill = RoundedRectangle(radius=[dp(4)])
        self.bind(pos=self.redraw, size=self.redraw)

    def set(self, value):
        self.value = max(0, min(1, value))
        self.redraw()

    def redraw(self, *_):
        self.track.pos, self.track.size = self.pos, self.size
        self.fill.pos = self.pos
        self.fill.size = (self.width * self.value, self.height)


class Root(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(orientation="vertical", padding=[dp(22), dp(16)],
                         spacing=dp(10), **kwargs)

        # hidden until a newer version is found
        self.update_link = None
        self.update_btn = RoundButton(GOLD, text="", color=BG, font_size=sp(14),
                                      size_hint_y=None, height=0, opacity=0, disabled=True)
        self.update_btn.bind(on_release=self.open_update)
        self.add_widget(self.update_btn)

        self.add_widget(Widget(size_hint_y=0.3))
        self.add_widget(text_label("Video Downloader", 28, WHITE, BOLD, height=48))
        self.add_widget(text_label("TikTok  •  Instagram  •  YouTube  •  Facebook", 14, GREY, height=24))
        self.add_widget(Widget(size_hint_y=None, height=dp(6)))

        row = BoxLayout(size_hint_y=None, height=dp(56), spacing=dp(10))
        box = BoxLayout()
        rounded(box, CARD)
        self.url = TextInput(
            hint_text="Paste video link here", multiline=False,
            write_tab=False,
            font_name=REGULAR, font_size=sp(14),
            background_color=(0, 0, 0, 0), foreground_color=WHITE,
            hint_text_color=GREY, cursor_color=CYAN,
            padding=[dp(14), dp(17), dp(10), dp(10)],
        )
        self.url.bind(on_text_validate=lambda *_: self.check_link())
        box.add_widget(self.url)
        row.add_widget(box)
        paste = RoundButton(CARD, text="Paste", color=CYAN, font_size=sp(14),
                            size_hint_x=None, width=dp(78))
        paste.bind(on_release=self.paste)
        row.add_widget(paste)
        self.add_widget(row)

        self.add_widget(text_label("Choose the quality", 13, GREY, height=20))
        self.quality = None      # the choice dict picked by the user
        self.choices = []
        self.info_url = None     # link the choices belong to
        self.checking = False
        self.quality_btns = []
        scroll = ScrollView(size_hint_y=None, height=dp(124), do_scroll_x=False)
        self.grid = GridLayout(cols=3, spacing=dp(9), size_hint_y=None, padding=[0, 0, 0, dp(2)])
        self.grid.bind(minimum_height=self.grid.setter("height"))
        scroll.add_widget(self.grid)
        self.add_widget(scroll)
        self.show_hint("Paste a link to see the available qualities")

        self.video_btn = RoundButton(PINK, text="Download Video", color=WHITE,
                                     size_hint_y=None, height=dp(56))
        self.video_btn.bind(on_release=lambda *_: self.start(audio=False))
        self.add_widget(self.video_btn)

        self.audio_btn = RoundButton(CYAN, text="Download Audio Only", color=BG,
                                     size_hint_y=None, height=dp(56))
        self.audio_btn.bind(on_release=lambda *_: self.start(audio=True))
        self.add_widget(self.audio_btn)

        self.progress = ProgressLine()
        self.add_widget(self.progress)
        self.status = text_label("", 14, GREY, height=90)
        self.add_widget(self.status)

        self.add_widget(Widget())
        self.add_widget(text_label("Developer", 12, GREY, height=18))
        self.add_widget(text_label("Mohamed Ayman", 36, GOLD, SIGNATURE, height=52))

        self.android = None
        if platform == "android":
            self.setup_android()
        threading.Thread(target=self.check_update, daemon=True).start()

    def check_update(self):
        try:
            found = find_update()
        except Exception:  # noqa: BLE001 - no internet, try next launch
            return
        if found:
            Clock.schedule_once(lambda _dt: self.show_update(*found))

    def show_update(self, version, link):
        self.update_link = link
        self.update_btn.text = f"Update available {version}  -  Tap to download"
        self.update_btn.height = dp(46)
        self.update_btn.opacity = 1
        self.update_btn.disabled = False

    def open_update(self, *_):
        if not self.android:
            import webbrowser
            webbrowser.open(self.update_link)
            return
        from jnius import autoclass
        intent = autoclass("android.content.Intent")
        uri = autoclass("android.net.Uri").parse(self.update_link)
        self.android["activity"].startActivity(intent(intent.ACTION_VIEW, uri))

    def setup_android(self):
        # Java classes must be loaded from the main thread
        from jnius import autoclass
        sdk = autoclass("android.os.Build$VERSION").SDK_INT
        self.android = {
            "sdk": sdk,
            "activity": autoclass("org.kivy.android.PythonActivity").mActivity,
            "values": autoclass("android.content.ContentValues"),
            "columns": autoclass("android.provider.MediaStore$MediaColumns"),
            "extractor": autoclass("android.media.MediaExtractor"),
            "muxer": autoclass("android.media.MediaMuxer"),
            "output": autoclass("android.media.MediaMuxer$OutputFormat"),
            "info": autoclass("android.media.MediaCodec$BufferInfo"),
            "buffer": autoclass("java.nio.ByteBuffer"),
        }
        if sdk >= 29:
            self.android["downloads"] = autoclass("android.provider.MediaStore$Downloads")
        else:
            from android.permissions import Permission, request_permissions
            request_permissions([Permission.WRITE_EXTERNAL_STORAGE])

    def show_hint(self, text):
        self.grid.clear_widgets()
        self.quality_btns = []
        self.grid.cols = 1
        hint = text_label(text, 13, GREY, height=56)
        self.grid.add_widget(hint)

    def show_choices(self, url, title, choices):
        self.checking = False
        self.info_url, self.choices = url, choices
        self.video_btn.disabled = self.audio_btn.disabled = False
        if not choices:
            self.quality = None
            self.show_hint("Qualities not listed - the best one will be downloaded")
            self.show(title[:80], WHITE)
            return
        self.grid.clear_widgets()
        self.grid.cols = 3
        self.quality_btns = []
        for choice in choices:
            button = QualityButton(choice["label"], choice["tag"], font_size=sp(16),
                                   size_hint_y=None, height=dp(58))
            button.bind(on_release=lambda _b, c=choice: self.set_quality(c))
            self.quality_btns.append((choice, button))
            self.grid.add_widget(button)
        self.set_quality(choices[0])
        self.show(title[:80] + "\nPick a quality, then tap Download", WHITE)

    def set_quality(self, choice):
        self.quality = choice
        for item, button in self.quality_btns:
            button.select(item is choice)

    def paste(self, *_):
        self.url.text = (Clipboard.paste() or "").strip()
        self.check_link()

    def check_link(self, *_):
        match = LINK.search(self.url.text)
        if not match:
            self.show("Paste a TikTok, Instagram, YouTube or Facebook link", PINK)
            return
        url = match.group(0)
        if self.checking or url == self.info_url:
            return
        self.checking = True
        self.quality = None
        self.show_hint("Checking the video...")
        self.show("", GREY)
        self.video_btn.disabled = self.audio_btn.disabled = True
        threading.Thread(target=self.fetch_info, args=(url,), daemon=True).start()

    def fetch_info(self, url):
        try:
            import yt_dlp
            options = {"noplaylist": True, "noprogress": True, "quiet": True,
                       "skip_download": True, "retries": 3}
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)
            choices = build_choices(info)
            title = info.get("title") or "Video"
            Clock.schedule_once(lambda _dt: self.show_choices(url, title, choices))
        except Exception as exc:  # noqa: BLE001
            message = self.clean_error(exc)
            Clock.schedule_once(lambda _dt: self.check_failed(message))

    def check_failed(self, message):
        self.checking = False
        self.info_url = None
        self.video_btn.disabled = self.audio_btn.disabled = False
        self.show_hint("Could not read the qualities")
        self.show("Failed: " + message, PINK)

    @staticmethod
    def clean_error(exc):
        message = re.sub(r"\x1b\[[0-9;]*m", "", str(exc)).replace("ERROR: ", "")
        low = message.lower()
        if "login" in low or "private" in low or "cookies" in low:
            return "This video is private or needs login (public videos only)"
        return message[:160]

    def start(self, audio):
        match = LINK.search(self.url.text)
        if not match:
            self.show("Paste a TikTok, Instagram, YouTube or Facebook link", PINK)
            return
        if self.checking:
            self.show("Wait, checking the video...", GREY)
            return
        if not audio and match.group(0) != self.info_url:
            self.check_link()  # new link: list its qualities first
            return
        self.video_btn.disabled = self.audio_btn.disabled = True
        self.progress.set(0)
        self.show("Starting...", GREY)
        cache = App.get_running_app().user_data_dir
        choice = None if audio or match.group(0) != self.info_url else self.quality
        threading.Thread(target=self.work, args=(match.group(0), audio, cache, choice),
                         daemon=True).start()

    def hook(self, data):
        if data.get("status") != "downloading":
            return
        total = data.get("total_bytes") or data.get("total_bytes_estimate")
        if total:
            part = data.get("downloaded_bytes", 0) / total
            Clock.schedule_once(lambda _dt: self.show_progress(part))

    def selectors(self, url, audio, choice=None):
        """Format choices to try, in order."""
        if audio:
            return ["ba[ext=m4a]", "b"]
        if choice:  # the exact quality the user picked, then the best as a fallback
            return [choice["selector"], "b"]
        # YouTube sends picture and sound as two files, we join them later
        split = "bv[vcodec^=avc1],ba[ext=m4a]"
        if "youtu" in url:
            return [split, "b"]
        return ["b", "bv[ext=mp4],ba[ext=m4a]"]

    def download(self, url, audio, folder, choice=None):
        import yt_dlp
        choices = self.selectors(url, audio, choice)
        for number, choice in enumerate(choices, 1):
            options = {
                "outtmpl": str(Path(folder) / "%(title).50B [%(id)s].f%(format_id)s.%(ext)s"),
                "format": choice,
                # h264 plays on every phone, then the closest to the chosen quality
                "format_sort": ["vcodec:h264", "res"],
                "noplaylist": True,
                "noprogress": True,
                "retries": 3,
                "progress_hooks": [self.hook],
            }
            try:
                with yt_dlp.YoutubeDL(options) as ydl:
                    ydl.download([url])
                return
            except yt_dlp.utils.DownloadError as exc:
                if number == len(choices) or "Requested format" not in str(exc):
                    raise

    def work(self, url, audio, cache, choice=None):
        try:
            with tempfile.TemporaryDirectory(dir=cache) as tmp:
                self.download(url, audio, tmp, choice)
                groups = {}  # files that belong to the same video
                for f in sorted(Path(tmp).iterdir()):
                    if f.is_file():
                        groups.setdefault(f.name.rsplit(".f", 1)[0], []).append(f)
                if not groups:
                    raise RuntimeError("Nothing was downloaded")
                for name, files in groups.items():
                    self.save_to_downloads(self.prepare(Path(tmp) / name, files, audio))
            self.finish("Done! Saved in your Download folder", CYAN, 1)
        except Exception as exc:  # noqa: BLE001
            self.finish("Failed: " + self.clean_error(exc), PINK, 0)
        finally:
            if self.android:
                import jnius
                jnius.detach()

    def prepare(self, base, files, audio):
        """Return the final file, named without the format number."""
        sound = next((f for f in files if f.suffix == ".m4a"), None)
        picture = next((f for f in files if f != sound), None)
        final = base.with_name(base.name + (".m4a" if audio else ".mp4"))
        if audio:
            if sound:
                sound.rename(final)
                return final
            self.mux([(files[0], "audio/")], final)
        elif picture and sound:
            self.mux([(picture, "video/"), (sound, "audio/")], final)
        else:
            final = base.with_name(base.name + files[0].suffix)
            files[0].rename(final)
        return final

    def mux(self, sources, dst):
        """Copy tracks into one MP4 file (no ffmpeg needed)."""
        if not self.android:
            raise RuntimeError("This needs an Android phone")
        muxer = self.android["muxer"](str(dst), self.android["output"].MUXER_OUTPUT_MPEG_4)
        streams = []
        for path, kind in sources:
            extractor = self.android["extractor"]()
            extractor.setDataSource(str(path))
            for index in range(extractor.getTrackCount()):
                media = extractor.getTrackFormat(index)
                if media.getString("mime").startswith(kind):
                    break
            else:
                raise RuntimeError("Missing " + kind.rstrip("/") + " in this video")
            streams.append((extractor, muxer.addTrack(media)))
            extractor.selectTrack(index)

        muxer.start()
        buffer = self.android["buffer"].allocate(1 << 22)
        info = self.android["info"]()
        while streams:
            # always write the earliest sample so picture and sound stay mixed
            stream = min(streams, key=lambda item: item[0].getSampleTime())
            extractor, track = stream
            size = extractor.readSampleData(buffer, 0)
            if size < 0:
                extractor.release()
                streams.remove(stream)
                continue
            info.set(0, size, extractor.getSampleTime(), extractor.getSampleFlags() & 1)
            muxer.writeSampleData(track, buffer, info)
            extractor.advance()
        muxer.stop()
        muxer.release()

    def save_to_downloads(self, src):
        if not self.android:  # testing on a computer
            shutil.copy(src, Path.home() / "Downloads" / src.name)
            return

        if self.android["sdk"] < 29:  # Android 9 and older
            shutil.copy(src, Path("/storage/emulated/0/Download") / src.name)
            return

        # Android 10+: save through MediaStore
        mime = {".m4a": "audio/mp4", ".webm": "video/webm"}.get(src.suffix, "video/mp4")
        columns = self.android["columns"]
        values = self.android["values"]()
        values.put(columns.DISPLAY_NAME, src.name)
        values.put(columns.MIME_TYPE, mime)
        values.put(columns.RELATIVE_PATH, "Download")
        resolver = self.android["activity"].getContentResolver()
        uri = resolver.insert(self.android["downloads"].EXTERNAL_CONTENT_URI, values)
        if uri is None:
            raise RuntimeError("Could not create the file in Download")
        fd = resolver.openFileDescriptor(uri, "w").detachFd()
        with os.fdopen(fd, "wb") as out, open(src, "rb") as source:
            shutil.copyfileobj(source, out)

    def show(self, text, color):
        self.status.text = text
        self.status.color = color

    def show_progress(self, part):
        if self.video_btn.disabled:
            self.progress.set(part)
            self.show(f"Downloading... {int(part * 100)}%", WHITE)

    def finish(self, text, color, value):
        def update(_dt):
            self.video_btn.disabled = self.audio_btn.disabled = False
            self.progress.set(value)
            self.show(text, color)

        Clock.schedule_once(update)


class TikTokApp(App):
    title = "Video Downloader"

    def build(self):
        Window.clearcolor = BG
        Window.softinput_mode = "below_target"
        root = Root(size_hint_y=None)
        scroll = ScrollView(do_scroll_x=False)

        def fit(*_):  # fill the screen, scroll only when the phone is small
            root.height = max(root.minimum_height, Window.height)

        root.bind(minimum_height=fit)
        Window.bind(height=fit)
        scroll.add_widget(root)
        fit()
        return scroll


if __name__ == "__main__":
    TikTokApp().run()
