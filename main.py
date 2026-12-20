# -*- coding: utf-8 -*-
"""Video Downloader (TikTok, Instagram, YouTube, Facebook) - Android app (Kivy)."""

import html as htmllib
import json
import os
import re
import shutil
import ssl
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import certifi

# Android needs to be told where the SSL certificates are
os.environ["SSL_CERT_FILE"] = certifi.where()

from kivy.animation import Animation
from kivy.app import App
from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from kivy.core.window import Window
from kivy.graphics import Color, Ellipse, Line, Rectangle, RoundedRectangle
from kivy.graphics.texture import Texture
from kivy.metrics import dp, sp
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.image import AsyncImage, Image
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
__version__ = "4.6"
# ---- Ads (AdMob rewarded ad unlocks the top qualities) ----
USE_TEST_ADS = False           # True = Google's test ad (pays nothing). False = real ads
AD_UNIT_REAL = "ca-app-pub-7380989441923126/4995344091"
AD_UNIT_TEST = "ca-app-pub-3940256099942544/5224354917"   # official Google test unit
PREMIUM_FROM = 1080            # this quality and above needs an ad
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
PINK_DARK = hex_color("#C41E48")
GOLD_LIGHT = hex_color("#F1D587")
GOLD_DARK = hex_color("#D9B24A")
CYAN_DARK = hex_color("#12B5B0")
LINE = hex_color("#26263A")

SITES = (("TikTok", "#25F4EE"), ("Instagram", "#E1306C"),
         ("YouTube", "#FF4444"), ("Facebook", "#4C8DF6"))

LINK = re.compile(r"https?://[^\s/]*(?:tiktok\.com|instagram\.com|youtube\.com|youtu\.be|facebook\.com|fb\.watch|fb\.com)/\S+")


IMAGE_TYPES = {"jpg", "jpeg", "png", "webp", "heic", "avif"}
PHONE_AGENT = ("Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36")


def preload_engine():
    """Import the slow parts of yt-dlp in the background so the first check is fast."""
    try:
        import yt_dlp
        from yt_dlp.extractor import gen_extractor_classes
        gen_extractor_classes()
        yt_dlp.YoutubeDL({"quiet": True, "cachedir": False}).close()
    except Exception:  # noqa: BLE001 - only an optimisation
        pass


def image_urls(info):
    """Highest quality pictures found in a yt-dlp result (photo posts, carousels, or the cover)."""
    photos, covers = [], []
    for item in (info.get("entries") or [info]):
        if not item:
            continue
        formats = item.get("formats") or []
        picture = next((f.get("url") for f in reversed(formats)
                        if str(f.get("ext", "")).lower() in IMAGE_TYPES and f.get("url")), None)
        if not picture and not formats and str(item.get("ext", "")).lower() in IMAGE_TYPES:
            picture = item.get("url")
        if picture:
            photos.append(picture)
        thumbs = [t for t in (item.get("thumbnails") or []) if str(t.get("url", "")).startswith("http")]
        cover = (thumbs[-1]["url"] if thumbs else item.get("thumbnail")) or ""
        if cover.startswith("http"):
            covers.append(cover)
    return list(dict.fromkeys(photos or covers))


CRAWLER_AGENT = "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"
DESKTOP_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                 "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def fetch_page(url, agent):
    """Return (final address after redirects, page text)."""
    request = urllib.request.Request(url, headers={"User-Agent": agent, "Accept-Language": "en-US,en;q=0.9"})
    context = ssl.create_default_context(cafile=certifi.where())
    with urllib.request.urlopen(request, timeout=25, context=context) as reply:
        return reply.geturl(), reply.read(4_000_000).decode("utf-8", "ignore")


def unique_pictures(urls):
    """Drop repeats (same picture with different size parameters)."""
    seen, result = set(), []
    for link in urls:
        key = link.split("?")[0]
        if link.startswith("http") and key not in seen:
            seen.add(key)
            result.append(link)
    return result


def instagram_images(url):
    """Pictures of a public Instagram post, through the post's embed page (no login needed)."""
    final = url
    try:
        final = fetch_page(url, PHONE_AGENT)[0]  # a /share/ link redirects to the real post
    except Exception:  # noqa: BLE001
        pass
    code = None
    for text in (urllib.parse.unquote(final), urllib.parse.unquote(url)):
        match = re.search(r"/(?:p|reel|reels|tv)/([A-Za-z0-9_-]{5,})", text)
        if match:
            code = match.group(1)
            break
    if not code:
        return []
    found = []
    for path in ("embed/captioned/", "embed/"):
        try:
            page = fetch_page(f"https://www.instagram.com/p/{code}/{path}", DESKTOP_AGENT)[1]
        except Exception:  # noqa: BLE001
            continue
        for match in re.finditer(r'"display_url"\s*:\s*"([^"]+)"', page):
            try:
                found.append(json.loads('"' + match.group(1) + '"'))
            except ValueError:
                pass
        if not found:
            for tag in re.findall(r"<img[^>]+>", page):
                if "EmbeddedMediaImage" in tag:
                    source = re.search(r'src=["\']([^"\']+)', tag)
                    if source:
                        found.append(htmllib.unescape(source.group(1)))
        if found:
            break
    return unique_pictures(found)


def scrape_images(url):
    """Fallback for posts yt-dlp can't read (Instagram photos, TikTok photo posts, Facebook photos...):
    read the public page and take the full size pictures from it."""
    if "instagram.com" in url:
        found = instagram_images(url)
        if found:
            return found
    found = []
    for agent in (PHONE_AGENT, CRAWLER_AGENT):  # some sites show the picture tags only to link previews
        try:
            page = fetch_page(url, agent)[1]
        except Exception:  # noqa: BLE001
            continue
        for match in re.finditer(r'"imageURL":\{"urlList":\["([^"]+)"', page):  # TikTok photo slideshow
            try:
                found.append(json.loads('"' + match.group(1) + '"'))
            except ValueError:
                pass
        if not found:
            for tag in re.findall(r"<meta[^>]+>", page):
                if re.search(r'(?:property|name)=["\'](?:og:image(?::secure_url)?|twitter:image)["\']', tag):
                    content = re.search(r'content=["\']([^"\']+)', tag)
                    if content:
                        found.append(htmllib.unescape(content.group(1)))
        if found:
            break
    return unique_pictures(found)


class DownloadStopped(Exception):
    """Raised inside the download when the user taps Cancel."""


def rounded(widget, color, radius=16):
    """Draw a rounded background that follows the widget."""
    with widget.canvas.before:
        paint = Color(*color)
        rect = RoundedRectangle(radius=[dp(radius)])

    def update(*_):
        rect.pos, rect.size = widget.pos, widget.size

    widget.bind(pos=update, size=update)
    return paint


def gradient(top, bottom, vertical=True):
    """Small texture that fades from one colour to another."""
    texture = Texture.create(size=(1, 2) if vertical else (2, 1), colorfmt="rgba")
    first, second = (bottom, top) if vertical else (top, bottom)  # texture rows start at the bottom
    data = bytes(int(v * 255) for color in (first, second) for v in (*color[:3], 1))
    texture.blit_buffer(data, colorfmt="rgba", bufferfmt="ubyte")
    texture.mag_filter = "linear"
    return texture


def duration_text(seconds):
    if not seconds:
        return ""
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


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


class FadeLine(Widget):
    """Thin line that fades in from the background colour into gold (or the other way round)."""

    def __init__(self, fade_in=True, **kwargs):
        super().__init__(size_hint_y=None, height=dp(1.5), **kwargs)
        ends = (BG, GOLD) if fade_in else (GOLD, BG)
        with self.canvas:
            Color(1, 1, 1, 1)
            self.rect = Rectangle(texture=gradient(*ends, vertical=False))
        self.bind(pos=self.redraw, size=self.redraw)

    def redraw(self, *_):
        self.rect.pos, self.rect.size = self.pos, self.size


class SignatureBlock(BoxLayout):
    """Gold divider with a diamond, a small DEVELOPER label and the name in a glowing signature."""

    def __init__(self, **kwargs):
        super().__init__(orientation="vertical", size_hint_y=None, height=dp(112), spacing=dp(2), **kwargs)
        row = BoxLayout(size_hint_y=None, height=dp(16), spacing=dp(10))
        for widget in (FadeLine(True, pos_hint={"center_y": .5}),
                       Label(text="\u25c6", font_name="DejaVuSans.ttf", font_size=sp(11), color=GOLD,
                             size_hint=(None, 1), width=dp(16)),
                       FadeLine(False, pos_hint={"center_y": .5})):
            row.add_widget(widget)
        self.add_widget(row)
        self.add_widget(text_label("D E V E L O P E R", 10, GREY, BOLD, height=22))
        name = FloatLayout()
        for offset, tint in ((dp(2), (GOLD[0], GOLD[1], GOLD[2], 0.22)), (0, GOLD)):  # soft glow, then the name
            label = Label(text="Mohamed Ayman", font_name=SIGNATURE, font_size=sp(46), color=tint,
                          halign="center", valign="middle")
            label.bind(size=lambda w, s: setattr(w, "text_size", s))
            label.pos_hint = {"x": 0, "y": 0}
            label.size_hint = (1, 1)
            if offset:
                label.pos_hint = {"x": 0, "y": -0.02}
                label.font_size = sp(47)
            name.add_widget(label)
        self.add_widget(name)


class RoundButton(ButtonBehavior, Label):
    def __init__(self, bg, grad=None, **kwargs):
        kwargs.setdefault("font_name", BOLD)
        kwargs.setdefault("font_size", sp(16))
        super().__init__(**kwargs)
        if grad:  # (top colour, bottom colour)
            with self.canvas.before:
                self.paint = Color(1, 1, 1, 1)
                rect = RoundedRectangle(radius=[dp(16)], texture=gradient(*grad))

            def update(*_):
                rect.pos, rect.size = self.pos, self.size

            self.bind(pos=update, size=update)
        else:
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
            Color(1, 1, 1, 1)
            self.fill = RoundedRectangle(radius=[dp(4)], texture=gradient(PINK, CYAN, vertical=False))
        self.bind(pos=self.redraw, size=self.redraw)

    def set(self, value):
        self.value = max(0, min(1, value))
        self.redraw()

    def redraw(self, *_):
        self.track.pos, self.track.size = self.pos, self.size
        self.fill.pos = self.pos
        self.fill.size = (self.width * self.value, self.height)


if platform == "android":
    from jnius import PythonJavaClass, java_method

    class AdListener(PythonJavaClass):
        """Receives ad events from RewardedHelper.java."""
        __javainterfaces__ = ["com/mohamedayman/ads/RewardedHelper$Listener"]
        __javacontext__ = "app"

        def __init__(self, callback):
            super().__init__()
            self.callback = callback

        @java_method("(Ljava/lang/String;Ljava/lang/String;)V")
        def onEvent(self, name, info):
            Clock.schedule_once(lambda _dt: self.callback(name, info))


class AdManager:
    """Loads a rewarded ad in advance and shows it on request.
    If anything goes wrong (no internet, no fill, not Android) the user is never blocked."""

    def __init__(self, activity):
        self.activity = activity
        self.helper = None
        self.listener = None
        self.loaded = False
        self.pending = None
        self.status = "starting"     # last thing that happened, shown on screen for debugging
        if platform != "android":
            self.status = "not android"
            return
        try:
            from jnius import autoclass
            self.helper = autoclass("com.mohamedayman.ads.RewardedHelper")
            self.listener = AdListener(self.on_event)
            self.helper.init(activity)
            self.load()
        except Exception as exc:  # noqa: BLE001 - ads are optional
            self.helper = None
            self.status = "init failed: " + (str(exc) or type(exc).__name__)[:140]

    @property
    def enabled(self):
        return self.helper is not None

    def load(self, *_):
        if not self.helper:
            return
        unit = AD_UNIT_TEST if USE_TEST_ADS else AD_UNIT_REAL
        self.status = "loading"
        try:
            self.helper.load(self.activity, unit, self.listener)
        except Exception as exc:  # noqa: BLE001
            self.status = "load call failed: " + (str(exc) or type(exc).__name__)[:140]

    def show(self, callback):
        """callback("rewarded" | "skipped" | "unavailable")"""
        if not self.helper or not self.loaded:
            if self.helper:
                self.load()
            callback("unavailable")
            return
        self.pending = callback
        try:
            self.helper.show(self.activity, self.listener)
        except Exception as exc:  # noqa: BLE001
            self.pending = None
            self.status = "show call failed: " + (str(exc) or type(exc).__name__)[:140]
            callback("unavailable")

    def finish(self, result):
        callback, self.pending = self.pending, None
        if callback:
            callback(result)

    def on_event(self, name, info):
        if name == "loaded":
            self.loaded = True
            self.status = "ready"
        elif name == "load_failed":
            self.loaded = False
            self.status = "no ad: " + info[:140]
            Clock.schedule_once(self.load, 45)   # try again a bit later
        elif name == "dismissed":
            self.loaded = False
            self.load()
            self.finish("rewarded" if info == "1" else "skipped")
        elif name in ("show_failed", "not_ready"):
            self.loaded = False
            self.finish("unavailable")
            self.status = name + ": " + info[:140]
            Clock.schedule_once(self.load, 1)


class Chip(Label):
    """Small rounded tag with a coloured name (a supported website)."""

    def __init__(self, text, color, **kwargs):
        super().__init__(text=text, font_name=BOLD, font_size=sp(11), color=hex_color(color),
                         size_hint=(None, None), height=dp(26), **kwargs)
        self.bind(texture_size=lambda w, size: setattr(w, "width", size[0] + dp(20)))
        with self.canvas.before:
            tint = hex_color(color)
            Color(tint[0], tint[1], tint[2], 0.14)
            rect = RoundedRectangle(radius=[dp(13)])
        self.bind(pos=lambda w, p: setattr(rect, "pos", p), size=lambda w, s: setattr(rect, "size", s))


class InfoCard(BoxLayout):
    """Picture, title and length of the checked video. Slides open when there is something to show."""

    def __init__(self, **kwargs):
        super().__init__(size_hint_y=None, height=0, opacity=0, spacing=dp(12),
                         padding=dp(10), **kwargs)
        rounded(self, CARD)
        with self.canvas.after:
            Color(*LINE)
            self.edge = Line(width=dp(1))
        self.bind(pos=self.outline, size=self.outline)

        self.thumb = AsyncImage(size_hint_x=None, width=dp(100), opacity=0)
        if hasattr(self.thumb, "fit_mode"):
            self.thumb.fit_mode = "cover"
        else:
            self.thumb.allow_stretch, self.thumb.keep_ratio = True, False
        self.thumb.bind(on_load=lambda *_: setattr(self.thumb, "opacity", 1))
        self.add_widget(self.thumb)

        info = BoxLayout(orientation="vertical", spacing=dp(4))
        self.title = Label(font_name=BOLD, font_size=sp(13), color=WHITE, halign="left",
                           valign="top", max_lines=3)
        self.title.bind(size=lambda w, s: setattr(w, "text_size", s))
        self.meta = Label(font_name=REGULAR, font_size=sp(11), color=GREY, halign="left",
                          valign="bottom", size_hint_y=None, height=dp(18))
        self.meta.bind(size=lambda w, s: setattr(w, "text_size", s))
        info.add_widget(self.title)
        info.add_widget(self.meta)
        self.add_widget(info)

    def outline(self, *_):
        self.edge.rounded_rectangle = (self.x, self.y, self.width, self.height, dp(16))

    @staticmethod
    def pick_font(text, normal):
        """Poppins has no Arabic/other scripts (they show as boxes): use DejaVu for those."""
        return "DejaVuSans.ttf" if any(ord(ch) > 0x24F for ch in text) else normal

    def show(self, title, meta, thumb):
        self.title.font_name = self.pick_font(title, BOLD)
        self.meta.font_name = self.pick_font(meta, REGULAR)
        self.title.text, self.meta.text = title, meta
        self.thumb.opacity = 0
        self.thumb.source = thumb or ""
        self.thumb.width = dp(100) if thumb else 0
        Animation(height=dp(84), opacity=1, d=0.3, t="out_cubic").start(self)

    def hide(self):
        Animation(height=0, opacity=0, d=0.2).start(self)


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

        self.add_widget(Widget(size_hint_y=0.25))
        self.add_widget(text_label(f"[color=#FFFFFF]Video[/color] [color=#FE2C55]Downloader[/color]",
                                   30, WHITE, BOLD, height=50))
        self.children[0].markup = True
        self.add_widget(text_label("Save videos in the quality you choose", 13, GREY, height=22))

        chips = BoxLayout(size_hint=(None, None), height=dp(26), spacing=dp(7))
        chips.bind(minimum_width=chips.setter("width"))
        chips.size_hint_x = None
        for name, color in SITES:
            chips.add_widget(Chip(name, color))
        holder = AnchorLayout(anchor_x="center", size_hint_y=None, height=dp(30))
        holder.add_widget(chips)
        self.add_widget(holder)
        self.add_widget(Widget(size_hint_y=None, height=dp(4)))

        row = BoxLayout(size_hint_y=None, height=dp(56), spacing=dp(10))
        box = BoxLayout()
        rounded(box, CARD)
        with box.canvas.after:
            self.field_edge_color = Color(*LINE)
            self.field_edge = Line(width=dp(1.1))
        box.bind(pos=self.field_outline, size=self.field_outline)
        self.field_box = box
        self.url = TextInput(
            hint_text="Paste video link here", multiline=False,
            write_tab=False,
            font_name=REGULAR, font_size=sp(14),
            background_color=(0, 0, 0, 0), foreground_color=WHITE,
            hint_text_color=GREY, cursor_color=CYAN,
            padding=[dp(14), dp(17), dp(10), dp(10)],
        )
        self.url.bind(on_text_validate=lambda *_: self.check_link())
        self.url.bind(focus=self.field_focus)
        box.add_widget(self.url)
        row.add_widget(box)
        paste = RoundButton(CARD, text="Paste", color=CYAN, font_size=sp(14),
                            size_hint_x=None, width=dp(78))
        paste.bind(on_release=self.paste)
        row.add_widget(paste)
        self.add_widget(row)

        self.card = InfoCard()
        self.add_widget(self.card)

        self.add_widget(text_label("QUALITY", 11, GOLD, BOLD, height=18))
        self.quality = None      # the choice dict picked by the user
        self.choices = []
        self.info_url = None     # link the choices belong to
        self.checking = False
        self.checked_url = None  # link being / last checked
        self.failed_url = None   # link whose check failed (not retried automatically)
        self.check_cache = {}    # link -> (meta, choices, info): checking it again is instant
        # check the link as soon as it is pasted or typed (short pause after the last key)
        self.url.bind(text=self.on_url_text)
        # load the heavy download engine now, while the user is still pasting the link
        threading.Thread(target=preload_engine, daemon=True).start()
        self.quality_btns = []
        scroll = ScrollView(size_hint_y=None, height=dp(124), do_scroll_x=False)
        self.grid = GridLayout(cols=3, spacing=dp(9), size_hint_y=None, padding=[0, dp(3), 0, dp(3)])
        self.grid.bind(minimum_height=self.grid.setter("height"))
        scroll.add_widget(self.grid)
        self.add_widget(scroll)
        self.show_hint("Paste a link to see the available qualities")

        self.video_btn = RoundButton(PINK, grad=(PINK, PINK_DARK), text="Download Video",
                                     color=WHITE, size_hint_y=None, height=dp(56))
        self.video_btn.bind(on_release=lambda *_: self.start(audio=False))
        self.add_widget(self.video_btn)

        # audio and image side by side under the big video button
        second_row = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(10))
        self.audio_btn = RoundButton(CYAN, grad=(CYAN, CYAN_DARK), text="Audio Only",
                                     color=BG, font_size=sp(15))
        self.audio_btn.bind(on_release=lambda *_: self.start(audio=True))
        self.image_btn = RoundButton(GOLD, grad=(GOLD_LIGHT, GOLD_DARK), text="Image",
                                     color=BG, font_size=sp(15))
        self.image_btn.bind(on_release=self.start_images)
        second_row.add_widget(self.audio_btn)
        second_row.add_widget(self.image_btn)
        self.add_widget(second_row)

        # Pause / Cancel row: only visible while a download is running
        self.paused = False
        self.cancelled = False
        self.controls = BoxLayout(size_hint_y=None, height=dp(48), opacity=0.45, spacing=dp(10))
        self.pause_btn = RoundButton(GOLD, text="Pause", color=BG, size_hint_y=None, height=dp(48),
                                     font_size=sp(15))
        self.pause_btn.bind(on_release=self.toggle_pause)
        self.cancel_btn = RoundButton(PINK, text="Cancel", color=WHITE, size_hint_y=None, height=dp(48),
                                      font_size=sp(15))
        self.cancel_btn.bind(on_release=self.cancel_download)
        self.controls.add_widget(self.pause_btn)
        self.controls.add_widget(self.cancel_btn)
        self.add_widget(self.controls)
        self.set_controls(False)

        self.progress = ProgressLine()
        self.add_widget(self.progress)
        self.status = text_label("", 13, GREY, height=70)
        self.add_widget(self.status)

        self.add_widget(Widget())
        self.add_widget(SignatureBlock())

        self.android = None
        self.ads = None
        self.unlocked = set()    # links whose top quality was already unlocked
        if platform == "android":
            self.setup_android()
            self.ads = AdManager(self.android["activity"])
        threading.Thread(target=self.check_update, daemon=True).start()

        # soft glow in the corners + fade-in on launch
        with self.canvas.before:
            Color(PINK[0], PINK[1], PINK[2], 0.09)
            self.glow1 = Ellipse()
            Color(CYAN[0], CYAN[1], CYAN[2], 0.07)
            self.glow2 = Ellipse()
        self.bind(pos=self.place_glow, size=self.place_glow)
        self.opacity = 0
        Animation(opacity=1, d=0.5).start(self)

    def place_glow(self, *_):
        big = max(self.width, dp(300)) * 0.9
        self.glow1.size = self.glow2.size = (big, big)
        self.glow1.pos = (self.right - big * 0.7, self.top - big * 0.6)
        self.glow2.pos = (self.x - big * 0.3, self.y - big * 0.3)

    def field_outline(self, *_):
        box = self.field_box
        self.field_edge.rounded_rectangle = (box.x, box.y, box.width, box.height, dp(16))

    def field_focus(self, _w, focused):
        self.field_edge_color.rgba = CYAN if focused else LINE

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
            "images": autoclass("android.provider.MediaStore$Images$Media"),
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

    def recheck_if_changed(self):
        """The link was edited while we were checking the old one."""
        match = LINK.search(self.url.text)
        if match and match.group(0) != self.checked_url:
            Clock.schedule_once(lambda _dt: self.check_link(), 0.1)

    def show_choices(self, url, meta, choices):
        self.checking = False
        self.recheck_if_changed()
        self.info_url, self.choices = url, choices
        self.video_btn.disabled = self.audio_btn.disabled = self.image_btn.disabled = False
        self.card.show(meta["title"], meta["meta"], meta["thumb"])
        if not choices:
            self.quality = None
            self.show_hint("Qualities not listed - the best one will be downloaded")
            return
        self.grid.clear_widgets()
        self.grid.cols = 3
        self.quality_btns = []
        for choice in choices:
            ad_tag = "  •  AD" if self.needs_ad(choice) else ""
            button = QualityButton(choice["label"], choice["tag"] + ad_tag, font_size=sp(16),
                                   size_hint_y=None, height=dp(58))
            button.bind(on_release=lambda _b, c=choice: self.set_quality(c))
            self.quality_btns.append((choice, button))
            self.grid.add_widget(button)
        self.set_quality(choices[0])
        ad_note = ""
        if self.ads and any(c["height"] >= PREMIUM_FROM for c in choices):
            ad_note = "\nAd: " + self.ads.status
        self.show("Pick a quality, then tap Download" + ad_note, GREY)

    def needs_ad(self, choice):
        return bool(choice and self.ads and self.ads.enabled and choice["height"] >= PREMIUM_FROM)

    def set_quality(self, choice):
        self.quality = choice
        for item, button in self.quality_btns:
            button.select(item is choice)

    def paste(self, *_):
        self.url.text = (Clipboard.paste() or "").strip()
        self.check_link()

    def on_url_text(self, *_):
        Clock.unschedule(self.auto_check)
        if LINK.search(self.url.text):
            Clock.schedule_once(self.auto_check, 0.6)

    def auto_check(self, *_):
        match = LINK.search(self.url.text)
        if match and match.group(0) != self.failed_url:
            self.check_link()

    def check_link(self, *_):
        match = LINK.search(self.url.text)
        if not match:
            self.show("Paste a TikTok, Instagram, YouTube or Facebook link", PINK)
            return
        url = match.group(0)
        if self.checking or url == self.info_url:
            return
        self.checked_url = url
        self.failed_url = None
        self.checking = True
        self.quality = None
        self.card.hide()
        self.show_hint("Checking the video...")
        self.show("", GREY)
        self.video_btn.disabled = self.audio_btn.disabled = self.image_btn.disabled = True
        threading.Thread(target=self.fetch_info, args=(url,), daemon=True).start()

    def fetch_info(self, url):
        try:
            if url in self.check_cache:  # seen before: no waiting
                meta, choices, info = self.check_cache[url]
            else:
                import yt_dlp
                # only what is needed to list the qualities: no cache files, no subtitles,
                # no extra manifests, one quick try
                options = {"noplaylist": True, "noprogress": True, "quiet": True, "no_warnings": True,
                           "skip_download": True, "retries": 1, "extractor_retries": 1,
                           "socket_timeout": 15, "cachedir": False,
                           "writesubtitles": False, "writeautomaticsub": False,
                           "extractor_args": {"youtube": {"skip": ["hls", "translated_subs"]}}}
                with yt_dlp.YoutubeDL(options) as ydl:
                    info = ydl.extract_info(url, download=False)
                choices = build_choices(info)
                site = (info.get("extractor_key") or "").replace("Instagram", "Instagram ")
                parts = [info.get("uploader") or info.get("channel") or site.strip(),
                         duration_text(info.get("duration"))]
                meta = {"title": (info.get("title") or "Video").strip()[:120],
                        "meta": "  •  ".join(p for p in parts if p),
                        "thumb": info.get("thumbnail") if str(info.get("thumbnail", "")).startswith("http") else ""}
                if len(self.check_cache) >= 20:
                    self.check_cache.pop(next(iter(self.check_cache)))
                self.check_cache[url] = (meta, choices, info)
            self.info_cache = (url, info)
            Clock.schedule_once(lambda _dt: self.show_choices(url, meta, choices))
        except Exception as exc:  # noqa: BLE001
            message = self.clean_error(exc)
            Clock.schedule_once(lambda _dt: self.check_failed(message))

    def check_failed(self, message):
        self.checking = False
        self.info_url = None
        self.failed_url = self.checked_url
        self.recheck_if_changed()
        self.video_btn.disabled = self.audio_btn.disabled = self.image_btn.disabled = False
        self.show_hint("No video qualities here. If it is a photo post, tap Download Image")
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
        url = match.group(0)
        choice = None if audio or url != self.info_url else self.quality
        if self.needs_ad(choice) and (url, choice["height"]) not in self.unlocked:
            self.video_btn.disabled = self.audio_btn.disabled = self.image_btn.disabled = True
            self.show("Watch a short ad to unlock this quality...", GOLD)
            self.ads.show(lambda result: self.after_ad(result, url, audio, choice))
            return
        self.launch(url, audio, choice)

    def after_ad(self, result, url, audio, choice):
        if result == "skipped":  # closed before the end: no reward
            self.video_btn.disabled = self.audio_btn.disabled = self.image_btn.disabled = False
            self.show("Watch the whole ad to unlock " + choice["label"] + ", or pick a lower quality", PINK)
            return
        if result == "rewarded":
            self.unlocked.add((url, choice["height"]))
        if result == "unavailable":  # no ad right now: don't block the user, but say why
            self.show("Ad unavailable (" + self.ads.status + "). Starting download...", GOLD)
            Clock.schedule_once(lambda _dt: self.launch(url, audio, choice), 3)
            return
        self.launch(url, audio, choice)

    def set_controls(self, visible):
        self.controls.height = dp(48)          # always shown; dimmed while nothing is downloading
        self.controls.opacity = 1 if visible else 0.45
        self.pause_btn.disabled = self.cancel_btn.disabled = not visible
        self.pause_btn.text = "Pause"

    def toggle_pause(self, *_):
        self.paused = not self.paused
        self.pause_btn.text = "Resume" if self.paused else "Pause"
        self.show("Paused" if self.paused else "Downloading...", GOLD if self.paused else WHITE)

    def cancel_download(self, *_):
        self.cancelled = True
        self.paused = False
        self.pause_btn.disabled = self.cancel_btn.disabled = True
        self.show("Cancelling...", GREY)

    def launch(self, url, audio, choice):
        self.paused = self.cancelled = False
        self.set_controls(True)
        self.video_btn.disabled = self.audio_btn.disabled = self.image_btn.disabled = True
        self.progress.set(0)
        self.show("Starting...", GREY)
        cache = App.get_running_app().user_data_dir
        threading.Thread(target=self.work, args=(url, audio, cache, choice),
                         daemon=True).start()

    def start_images(self, *_):
        match = LINK.search(self.url.text)
        if not match:
            self.show("Paste a TikTok, Instagram, YouTube or Facebook link", PINK)
            return
        if self.checking:
            self.show("Wait, checking the link...", GREY)
            return
        self.paused = self.cancelled = False
        self.video_btn.disabled = self.audio_btn.disabled = self.image_btn.disabled = True
        self.progress.set(0)
        self.show("Looking for pictures...", GREY)
        cache = App.get_running_app().user_data_dir
        threading.Thread(target=self.work_images, args=(match.group(0), cache), daemon=True).start()

    def find_images(self, url):
        found = []
        try:
            cached = getattr(self, "info_cache", None)
            if cached and cached[0] == url:
                info = cached[1]
            else:
                import yt_dlp
                options = {"noplaylist": True, "noprogress": True, "quiet": True, "skip_download": True}
                with yt_dlp.YoutubeDL(options) as ydl:
                    info = ydl.extract_info(url, download=False)
            found = image_urls(info)
        except Exception:  # noqa: BLE001 - photo posts are often not "videos": read the page instead
            pass
        return found or scrape_images(url)

    def work_images(self, url, cache):
        try:
            links = self.find_images(url)
            if not links:
                raise RuntimeError("No pictures found (the post may be private, or the site asked for a login)")
            stamp = time.strftime("%Y%m%d_%H%M%S")
            context = ssl.create_default_context(cafile=certifi.where())
            with tempfile.TemporaryDirectory(dir=cache) as tmp:
                for number, link in enumerate(links, 1):
                    Clock.schedule_once(lambda _dt, n=number: self.show(f"Saving picture {n} of {len(links)}...", WHITE))
                    request = urllib.request.Request(link, headers={"User-Agent": PHONE_AGENT})
                    with urllib.request.urlopen(request, timeout=30, context=context) as reply:
                        kind = (reply.headers.get("Content-Type") or "").lower()
                        data = reply.read()
                    ext = next((e for k, e in (("jpeg", ".jpg"), ("png", ".png"), ("webp", ".webp"),
                                               ("heic", ".heic"), ("avif", ".avif")) if k in kind), None)
                    if not ext:
                        guess = re.search(r"\.(jpe?g|png|webp|heic|avif)(?:\?|$)", link, re.I)
                        ext = "." + guess.group(1).lower().replace("jpeg", "jpg") if guess else ".jpg"
                    path = Path(tmp) / f"image_{stamp}_{number}{ext}"
                    path.write_bytes(data)
                    self.save_image(path)
                    Clock.schedule_once(lambda _dt, n=number: self.progress.set(n / len(links)))
            word = "picture" if len(links) == 1 else "pictures"
            self.finish(f"Done! {len(links)} {word} saved in your Gallery (Pictures/Video Downloader)", CYAN, 1)
        except Exception as exc:  # noqa: BLE001
            self.finish("Failed: " + self.clean_error(exc), PINK, 0)

    def hook(self, data):
        if self.cancelled:
            raise DownloadStopped()
        while self.paused:           # hold the download here until Resume or Cancel
            time.sleep(0.2)
            if self.cancelled:
                raise DownloadStopped()
        if data.get("status") != "downloading":
            return
        total = data.get("total_bytes") or data.get("total_bytes_estimate")
        if total:
            part = data.get("downloaded_bytes", 0) / total
            Clock.schedule_once(lambda _dt: self.show_progress(part))

    def selectors(self, url, audio, choice=None):
        """Format choices to try, in order."""
        if getattr(self, "force_single", False) and not audio:
            return ["b"]   # one ready-made file: nothing to join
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

    def run_download(self, url, audio, cache, choice):
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            self.download(url, audio, tmp, choice)
            if self.cancelled:
                raise DownloadStopped()
            Clock.schedule_once(lambda _dt: self.set_controls(False))
            groups = {}  # files that belong to the same video
            for f in sorted(Path(tmp).iterdir()):
                if f.is_file():
                    groups.setdefault(f.name.rsplit(".f", 1)[0], []).append(f)
            if not groups:
                raise RuntimeError("Nothing was downloaded")
            for name, files in groups.items():
                self.save_to_downloads(self.prepare(Path(tmp) / name, files, audio))

    def work(self, url, audio, cache, choice=None):
        self.force_single = False
        try:
            try:
                self.run_download(url, audio, cache, choice)
            except DownloadStopped:
                raise
            except Exception as exc:  # noqa: BLE001
                if audio or "muxer" not in str(exc).lower():
                    raise
                # this phone could not join picture + sound: get a single ready-made file instead
                self.force_single = True
                Clock.schedule_once(lambda _dt: self.show("Trying another version of this video...", GOLD))
                Clock.schedule_once(lambda _dt: self.set_controls(True))
                self.run_download(url, audio, cache, choice)
            self.finish("Done! Saved in your Download folder", CYAN, 1)
        except DownloadStopped:
            self.finish("Download cancelled", GREY, 0)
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
            try:
                self.mux([(files[0], "audio/")], final)
            except Exception:  # noqa: BLE001 - keep the original sound file if it can't be re-wrapped
                final = base.with_name(base.name + files[0].suffix)
                files[0].rename(final)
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

    def save_image(self, src):
        """Pictures go to Pictures/Video Downloader so they show up in the Gallery."""
        if not self.android:  # testing on a computer
            shutil.copy(src, Path.home() / "Pictures" / src.name)
            return
        if self.android["sdk"] < 29:
            folder = Path("/storage/emulated/0/Pictures/Video Downloader")
            folder.mkdir(parents=True, exist_ok=True)
            dest = folder / src.name
            shutil.copy(src, dest)
            try:  # tell the Gallery about the new file
                from jnius import autoclass
                autoclass("android.media.MediaScannerConnection").scanFile(
                    self.android["activity"], [str(dest)], None, None)
            except Exception:  # noqa: BLE001
                pass
            return
        mime = {".png": "image/png", ".webp": "image/webp", ".heic": "image/heic",
                ".avif": "image/avif"}.get(src.suffix, "image/jpeg")
        columns = self.android["columns"]
        values = self.android["values"]()
        values.put(columns.DISPLAY_NAME, src.name)
        values.put(columns.MIME_TYPE, mime)
        values.put(columns.RELATIVE_PATH, "Pictures/Video Downloader")
        resolver = self.android["activity"].getContentResolver()
        uri = resolver.insert(self.android["images"].EXTERNAL_CONTENT_URI, values)
        if uri is None:
            raise RuntimeError("Could not save the picture")
        fd = resolver.openFileDescriptor(uri, "w").detachFd()
        with os.fdopen(fd, "wb") as out, open(src, "rb") as source:
            shutil.copyfileobj(source, out)

    def save_to_downloads(self, src):
        if not self.android:  # testing on a computer
            shutil.copy(src, Path.home() / "Downloads" / src.name)
            return

        if self.android["sdk"] < 29:  # Android 9 and older
            shutil.copy(src, Path("/storage/emulated/0/Download") / src.name)
            return

        # Android 10+: save through MediaStore
        mime = {".m4a": "audio/mp4", ".webm": "video/webm", ".jpg": "image/jpeg", ".png": "image/png",
                ".webp": "image/webp", ".heic": "image/heic", ".avif": "image/avif"}.get(src.suffix, "video/mp4")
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
        if self.video_btn.disabled and not self.paused and not self.cancelled:
            self.progress.set(part)
            self.show(f"Downloading... {int(part * 100)}%", WHITE)

    def finish(self, text, color, value):
        def update(_dt):
            self.set_controls(False)
            self.video_btn.disabled = self.audio_btn.disabled = self.image_btn.disabled = False
            self.progress.set(value)
            self.show(text, color)

        Clock.schedule_once(update)


class Intro(FloatLayout):
    """Opening screen: the gold emblem and the name fade in, then the app appears. Tap to skip."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        with self.canvas.before:
            Color(*BG)
            self.bg = Rectangle()
        self.bind(pos=self.redraw, size=self.redraw)
        self.done = False
        start = dp(140)
        self.logo = Image(source="emblem.png", size_hint=(None, None), size=(start, start),
                          pos_hint={"center_x": .5, "center_y": .58}, opacity=0)
        self.name = Label(text="Mohamed Ayman", font_name=SIGNATURE, font_size=sp(52), color=GOLD,
                          size_hint=(1, None), height=dp(80), pos_hint={"center_x": .5, "center_y": .38}, opacity=0)
        self.tag = Label(text="V I D E O   D O W N L O A D E R", font_name=BOLD, font_size=sp(11), color=GREY,
                         size_hint=(1, None), height=dp(24), pos_hint={"center_x": .5, "center_y": .30}, opacity=0)
        for widget in (self.logo, self.name, self.tag):
            self.add_widget(widget)
        big = dp(200)
        Animation(opacity=1, width=big, height=big, d=0.9, t="out_cubic").start(self.logo)
        Clock.schedule_once(lambda _dt: Animation(opacity=1, d=0.6).start(self.name), 0.45)
        Clock.schedule_once(lambda _dt: Animation(opacity=1, d=0.6).start(self.tag), 0.8)
        Clock.schedule_once(self.finish, 2.4)

    def redraw(self, *_):
        self.bg.pos, self.bg.size = self.pos, self.size

    def on_touch_down(self, touch):
        self.finish()
        return True

    def finish(self, *_):
        if self.done:
            return
        self.done = True
        fade = Animation(opacity=0, d=0.5)
        fade.bind(on_complete=lambda *_a: self.parent and self.parent.remove_widget(self))
        fade.start(self)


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
        host = FloatLayout()
        host.add_widget(scroll)
        host.add_widget(Intro())
        return host


if __name__ == "__main__":
    TikTokApp().run()
