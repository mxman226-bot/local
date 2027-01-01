# -*- coding: utf-8 -*-
"""Video Downloader (TikTok, Instagram, YouTube, Facebook) - Android app (Kivy)."""

import hashlib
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
import zipfile
from pathlib import Path

import certifi

# Android needs to be told where the SSL certificates are
os.environ["SSL_CERT_FILE"] = certifi.where()

# ---- Files the app keeps (settings, history, log, downloaded engine) ----
APP_DIR = Path(os.environ.get("ANDROID_PRIVATE") or (Path.home() / ".video_downloader"))
try:
    APP_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    APP_DIR = Path(tempfile.gettempdir())
LOG_FILE = APP_DIR / "app.log"
SETTINGS_FILE = APP_DIR / "settings.json"
HISTORY_FILE = APP_DIR / "history.json"
ENGINE_FILE = APP_DIR / "engine" / "yt-dlp"      # newer yt-dlp downloaded from inside the app


def log(message):
    """Write a line to the app log (stdout is switched off on Android, so this is our only trace)."""
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 200_000:
            LOG_FILE.write_text(LOG_FILE.read_text(errors="ignore")[-60_000:], encoding="utf-8")
        with open(LOG_FILE, "a", encoding="utf-8") as out:
            out.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n")
    except Exception:  # noqa: BLE001 - logging must never break the app
        pass


def log_error(where, exc):
    import traceback
    try:
        trace = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-1500:]
    except Exception:  # noqa: BLE001
        trace = ""
    log(f"ERROR in {where}: {exc!r}\n{trace}")


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def save_json(path, data):
    try:
        Path(path).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        log_error("save " + str(path), exc)


# ---- Settings ----
SETTING_DEFAULTS = {
    "wifi_only": False,       # download only on Wi-Fi
    "auto_paste": True,       # fill the link field from the clipboard when the app opens
    "subtitles": False,       # also save subtitles (if the video has them)
    "notify": True,           # notification when a download finishes in the background
    "keep_awake": True,       # keep the screen on while downloading
    "quality": "best",        # which quality is pre-selected: best / 720 / 480
    "limit": "off",           # speed limit
    "auto_download": False,   # download shared links right away
}
SPEED_LIMITS = {"off": None, "2 MB/s": 2_000_000, "1 MB/s": 1_000_000, "500 KB/s": 500_000}
SETTINGS = dict(SETTING_DEFAULTS)
SETTINGS.update({k: v for k, v in load_json(SETTINGS_FILE, {}).items() if k in SETTING_DEFAULTS})


def save_settings():
    save_json(SETTINGS_FILE, SETTINGS)


# ---- Download history (newest first) ----
def load_history():
    data = load_json(HISTORY_FILE, [])
    return data if isinstance(data, list) else []


def add_history(entry):
    save_json(HISTORY_FILE, ([entry] + load_history())[:100])


# ---- Newer yt-dlp downloaded by the user ("Update engine"): used before the built-in one ----
if ENGINE_FILE.exists():
    sys.path.insert(0, str(ENGINE_FILE))


def use_builtin_engine():
    """The downloaded engine did not work: forget it and go back to the one inside the app."""
    try:
        sys.path.remove(str(ENGINE_FILE))
    except ValueError:
        pass
    for name in [n for n in sys.modules if n == "yt_dlp" or n.startswith("yt_dlp.")]:
        del sys.modules[name]
    try:
        ENGINE_FILE.unlink()
    except OSError:
        pass


def engine_version():
    try:
        from yt_dlp.version import __version__ as version
        return version
    except Exception:  # noqa: BLE001
        return "unknown"


def update_engine(nightly=False):
    """Download the newest yt-dlp (a single zip file) into the app. Takes effect after a restart."""
    repo = "yt-dlp/yt-dlp-nightly-builds" if nightly else "yt-dlp/yt-dlp"
    url = f"https://github.com/{repo}/releases/latest/download/yt-dlp"
    ENGINE_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = ENGINE_FILE.with_name("yt-dlp.new")
    context = ssl.create_default_context(cafile=certifi.where())
    request = urllib.request.Request(url, headers={"User-Agent": "VideoDownloader"})
    with urllib.request.urlopen(request, timeout=60, context=context) as reply, open(temp, "wb") as out:
        shutil.copyfileobj(reply, out)
    if not zipfile.is_zipfile(temp) or "yt_dlp/__init__.py" not in zipfile.ZipFile(temp).namelist():
        temp.unlink()
        raise RuntimeError("The downloaded engine file is not valid")
    os.replace(temp, ENGINE_FILE)

from kivy.animation import Animation
from kivy.app import App
from kivy.base import ExceptionHandler, ExceptionManager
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
from kivy.uix.modalview import ModalView
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget
from kivy.utils import escape_markup
from kivy.utils import get_color_from_hex as hex_color
from kivy.utils import platform
from auth import current_user
from theme import Aurora, Intro, Mark, shine
import premium
import assistant

if platform == "android":
    # Kivy replaces stdout/stderr in a way that crashes yt-dlp
    # ("'str' object has no attribute 'write'"), so send them nowhere
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")



class CrashLogger(ExceptionHandler):
    """Write unexpected errors to the log and keep the app running instead of closing it."""

    def handle_exception(self, inst):
        log_error("screen", inst)
        return ExceptionManager.PASS


ExceptionManager.add_handler(CrashLogger())

# Raise this number with every update (buildozer.spec reads it from here)
__version__ = "7.0"
# ---- Ads (a Unity rewarded ad unlocks the top qualities) ----
UNITY_GAME_ID = "800545856"            # from the Unity dashboard
UNITY_PLACEMENT = "BP_Rewarded_Android"
UNITY_TEST = False
PREMIUM_FROM = 720             # this quality and above needs an ad
LATEST_URL = "https://api.github.com/repos/mxman226-bot/local/releases/latest"

BOLD = "Poppins-Bold.ttf"
REGULAR = "Poppins-Regular.ttf"
SIGNATURE = "signature.otf"

BG = hex_color("#0A1030")
CARD = hex_color("#151D4A")
PINK = hex_color("#3D5BFF")
CYAN = hex_color("#1E2863")
WHITE = hex_color("#F4F1FF")
GREY = hex_color("#8B93C4")
GOLD = hex_color("#FFB84C")
PINK_DARK = hex_color("#2A3FCC")
GOLD_LIGHT = hex_color("#FFC86E")
GOLD_DARK = hex_color("#F5A62E")
CYAN_DARK = hex_color("#182055")
LINE = hex_color("#2A3470")
PANEL = hex_color("#10101A")
CARD2 = hex_color("#242438")

SITES = (("TikTok", "#25F4EE"), ("Instagram", "#E1306C"),
         ("YouTube", "#FF4444"), ("Facebook", "#4C8DF6"))

SITE_DOMAINS = (r"tiktok\.com|instagram\.com|instagr\.am|youtube\.com|youtu\.be|facebook\.com|fb\.watch|fb\.com|fb\.me|"
                r"twitter\.com|x\.com|reddit\.com|redd\.it|pinterest\.[a-z.]+|pin\.it|vimeo\.com|dailymotion\.com|dai\.ly|"
                r"soundcloud\.com|snapchat\.com|twitch\.tv|threads\.net|bilibili\.com|tumblr\.com|imgur\.com|"
                r"streamable\.com|rumble\.com|9gag\.com|ok\.ru|vk\.com|likee\.video|kwai\.com")
LINK = re.compile(r"https?://(?:[\w-]+\.)*(?:" + SITE_DOMAINS + r")/\S+", re.I)
NEED_LINK = "Paste a video link (TikTok, Instagram, YouTube, Facebook, X and more)"
SUBTITLE_TYPES = {".vtt", ".srt", ".ass", ".ttml", ".srv1", ".srv2", ".srv3", ".json3"}
UNLOCK_MINUTES = 30            # one ad unlocks HD for this long
PLAYLIST_LIKE = re.compile(r"/playlist\?|/sets/|/@[^/]+/(?:videos/?)?$", re.I)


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
    except Exception as exc:  # noqa: BLE001
        log_error("engine load", exc)
        if ENGINE_FILE.exists():  # the downloaded engine is broken: go back to the built-in one
            use_builtin_engine()
            try:
                import yt_dlp  # noqa: F401
            except Exception as again:  # noqa: BLE001
                log_error("built-in engine load", again)


MIME_TYPES = {".mp4": "video/mp4", ".webm": "video/webm", ".mkv": "video/x-matroska", ".mov": "video/quicktime",
              ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".opus": "audio/ogg", ".ogg": "audio/ogg",
              ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
              ".heic": "image/heic", ".avif": "image/avif",
              ".vtt": "text/vtt", ".srt": "application/x-subrip"}


def mime_of(path, default="video/mp4"):
    return MIME_TYPES.get(Path(path).suffix.lower(), default)


def clean_partials(cache, days=3):
    """Remove half-finished downloads that were never resumed."""
    try:
        folder = Path(cache) / "partial"
        limit = time.time() - days * 86400
        for item in folder.iterdir():
            if item.stat().st_mtime < limit:
                shutil.rmtree(item, ignore_errors=True)
    except Exception:  # noqa: BLE001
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


class Sheet(ModalView):
    """A panel that opens over the app (settings, history, batch)."""

    def __init__(self, title, **kwargs):
        super().__init__(size_hint=(0.94, 0.88), background="", background_color=(0, 0, 0, 0),
                         overlay_color=(0, 0, 0, 0.7), **kwargs)
        self.body = BoxLayout(orientation="vertical", padding=dp(16), spacing=dp(10))
        rounded(self.body, PANEL, 20)
        with self.body.canvas.after:
            Color(*LINE)
            self.edge = Line(width=dp(1.1))
        self.body.bind(pos=self.outline, size=self.outline)
        self.body.add_widget(text_label(title, 20, GOLD, BOLD, height=36))
        self.add_widget(self.body)

    def outline(self, *_):
        self.edge.rounded_rectangle = (self.body.x, self.body.y, self.body.width, self.body.height, dp(20))

    def add_scroll(self):
        """A scrolling column inside the panel; returns the column."""
        scroll = ScrollView(do_scroll_x=False)
        column = GridLayout(cols=1, spacing=dp(8), size_hint_y=None, padding=[0, 0, dp(4), 0])
        column.bind(minimum_height=column.setter("height"))
        scroll.add_widget(column)
        self.body.add_widget(scroll)
        return column


def action_button(text, handler, color=WHITE, bg=CARD2, height=46):
    button = RoundButton(bg, text=text, color=color, font_size=sp(14), size_hint_y=None, height=dp(height))
    button.bind(on_release=handler)
    return button


class OptionRow(BoxLayout):
    """A setting: its name and a button that goes to the next value when tapped."""

    def __init__(self, title, key, options, labels, **kwargs):
        super().__init__(size_hint_y=None, height=dp(50), spacing=dp(10), **kwargs)
        self.key, self.options, self.labels = key, options, labels
        name = Label(text=title, font_name=REGULAR, font_size=sp(14), color=WHITE, halign="left", valign="middle")
        name.bind(size=lambda w, size: setattr(w, "text_size", size))
        self.add_widget(name)
        self.button = RoundButton(CARD2, text="", color=GOLD, font_size=sp(13), size_hint_x=None, width=dp(104))
        self.button.bind(on_release=self.next)
        self.add_widget(self.button)
        self.refresh()

    def index(self):
        try:
            return self.options.index(SETTINGS[self.key])
        except ValueError:
            return 0

    def refresh(self):
        self.button.text = self.labels[self.index()]

    def next(self, *_):
        SETTINGS[self.key] = self.options[(self.index() + 1) % len(self.options)]
        save_settings()
        self.refresh()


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
    """Loads a Unity rewarded ad in advance and shows it on request.
    If anything goes wrong (no internet, no fill, not Android) the user is never blocked."""

    def __init__(self, activity):
        self.activity = activity
        self.helper = None
        self.listener = None
        self.loaded = False
        self.pending = None
        self.retry = 45              # seconds before asking again after a failure (grows)
        self.status = "starting"     # last thing that happened, shown on screen for debugging
        if platform != "android":
            self.status = "not android"
            return
        try:
            from jnius import autoclass
            self.helper = autoclass("com.mohamedayman.ads.UnityHelper")
            self.listener = AdListener(self.on_event)
            self.helper.init(activity, UNITY_GAME_ID, UNITY_TEST, self.listener)
        except Exception as exc:  # noqa: BLE001 - ads are optional
            self.helper = None
            self.status = "init failed: " + (str(exc) or type(exc).__name__)[:140]
            log_error("ads", exc)

    @property
    def enabled(self):
        return self.helper is not None

    def load(self, *_):
        if not self.helper:
            return
        self.status = "loading"
        try:
            self.helper.load(self.activity, UNITY_PLACEMENT, self.listener)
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
            self.helper.show(self.activity, UNITY_PLACEMENT, self.listener)
        except Exception as exc:  # noqa: BLE001
            self.pending = None
            self.status = "show call failed: " + (str(exc) or type(exc).__name__)[:140]
            callback("unavailable")

    def finish(self, result):
        callback, self.pending = self.pending, None
        if callback:
            callback(result)

    def on_event(self, name, info):
        if name == "inited":
            self.load()
        elif name == "loaded":
            self.loaded = True
            self.retry = 45
            self.status = "ready"
        elif name == "load_failed":
            self.loaded = False
            self.status = "no ad: " + info[:140]
            log("ad " + self.status)
            Clock.schedule_once(self.load, self.retry)   # try again later, waiting longer each time
            self.retry = min(self.retry * 2, 600)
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

        # state used by the download features
        self.foreground = True
        self.batch_note = ""
        self.unlock_until = 0     # time until which HD is unlocked by an ad
        self.last_result = None   # {"uri", "mime"} of the last saved file (for Open / Share)
        self.last_dir = None
        self.force_single = False
        self.degraded = False
        self.last_shared = None
        self.last_pasted = None
        self.busy = False        # a download job is running
        self.queue = []          # links added while busy
        self.job_url = self.current_url = self.auto_start = None

        top = BoxLayout(size_hint_y=None, height=dp(40))
        pro = RoundButton(GOLD, text="Premium", color=BG, font_size=sp(13), size_hint_x=None, width=dp(96))
        pro.bind(on_release=lambda *_: premium.open_sheet(Sheet, action_button, self.premium_changed))
        shine(pro)
        top.add_widget(pro)
        top.add_widget(Widget())
        menu = RoundButton(CARD, text="Menu", color=WHITE, font_size=sp(13), size_hint_x=None, width=dp(76))
        menu.bind(on_release=self.open_menu)
        top.add_widget(menu)
        self.add_widget(top)
        self.add_widget(Mark(size_hint_y=None, height=dp(150)))
        self.add_widget(text_label("Nazzel", 32, WHITE, BOLD, height=48))
        self.add_widget(Widget(size_hint_y=0.2))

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
            hint_text_color=GREY, cursor_color=GOLD,
            padding=[dp(14), dp(17), dp(10), dp(10)],
        )
        self.url.bind(on_text_validate=lambda *_: self.check_link())
        self.url.bind(focus=self.field_focus)
        box.add_widget(self.url)
        row.add_widget(box)
        paste = RoundButton(CARD, text="Paste", color=GOLD, font_size=sp(14),
                            size_hint_x=None, width=dp(78))
        paste.bind(on_release=self.paste)
        row.add_widget(paste)
        self.add_widget(row)

        self.card = InfoCard()
        self.add_widget(self.card)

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
        shine(self.video_btn)
        self.video_btn.bind(on_release=lambda *_: self.start(audio=False))
        self.add_widget(self.video_btn)

        # audio and image side by side under the big video button
        second_row = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(10))
        self.audio_btn = RoundButton(CYAN, grad=(CYAN, CYAN_DARK), text="Audio Only",
                                     color=WHITE, font_size=sp(15))
        self.audio_btn.bind(on_release=lambda *_: self.start(audio=True))
        self.image_btn = RoundButton(CYAN, grad=(CYAN, CYAN_DARK), text="Image",
                                     color=WHITE, font_size=sp(15))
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
        self.controls.height, self.controls.opacity = 0, 0
        self.pause_btn.disabled = self.cancel_btn.disabled = True
        self.set_controls(False)

        self.progress = ProgressLine()
        self.add_widget(self.progress)
        self.status = text_label("", 13, GREY, height=70)
        self.add_widget(self.status)

        # Open / Share the file that was just saved (hidden until there is one)
        self.result_row = BoxLayout(size_hint_y=None, height=0, opacity=0, spacing=dp(10))
        self.open_btn = RoundButton(CYAN, text="Open", color=BG, font_size=sp(14), disabled=True)
        self.open_btn.bind(on_release=lambda *_: self.open_last())
        self.share_btn = RoundButton(GOLD, text="Share", color=BG, font_size=sp(14), disabled=True)
        self.share_btn.bind(on_release=lambda *_: self.share_last())
        self.result_row.add_widget(self.open_btn)
        self.result_row.add_widget(self.share_btn)
        self.add_widget(self.result_row)

        self.add_widget(Widget())
        self.add_widget(SignatureBlock())

        self.android = None
        self.ads = None
        if platform == "android":
            self.setup_android()
            self.ads = AdManager(self.android["activity"])
            try:  # a link shared to this app from another app (Share > Video Downloader)
                from android import activity as android_activity
                android_activity.bind(on_new_intent=self.on_new_intent)
                Clock.schedule_once(lambda _dt: self.handle_intent(self.android["activity"].getIntent()), 1.2)
            except Exception as exc:  # noqa: BLE001
                log_error("share intent", exc)
        threading.Thread(target=self.check_update, daemon=True).start()

        self.opacity = 0
        Animation(opacity=1, d=0.5).start(self)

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

    def open_menu(self, *_):
        sheet = Sheet("Menu")
        column = sheet.add_scroll()
        for label, handler in (("History", self.open_history), ("Batch download", self.open_batch),
                               ("Settings", self.open_settings), ("Copy caption", self.copy_caption), ("AI Assistant (Premium)", self.open_assistant)):
            column.add_widget(action_button(label, lambda b, h=handler: (sheet.dismiss(), h(b))))
        sheet.open()

    def open_assistant(self, *_):
        state = f"version {__version__}, engine {engine_version()}, last message on screen: {self.status.text}"
        assistant.open_chat(Sheet, action_button, state)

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
        try:  # notifications (classes are loaded here, on the main thread)
            self.android["note_builder"] = autoclass("android.app.Notification$Builder")
            self.android["note_channel"] = autoclass("android.app.NotificationChannel")
            self.android["note_manager"] = autoclass("android.app.NotificationManager")
        except Exception as exc:  # noqa: BLE001
            log_error("notification classes", exc)
        if sdk >= 29:
            self.android["downloads"] = autoclass("android.provider.MediaStore$Downloads")
        else:
            from android.permissions import Permission, request_permissions
            request_permissions([Permission.WRITE_EXTERNAL_STORAGE])
        if sdk >= 33:  # Android 13+ asks before showing notifications
            try:
                from android.permissions import request_permissions
                request_permissions(["android.permission.POST_NOTIFICATIONS"])
            except Exception as exc:  # noqa: BLE001
                log_error("notification permission", exc)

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
        self.set_quality(self.pick_default(choices))
        ad_note = ""
        if self.ads and any(c["height"] >= PREMIUM_FROM for c in choices):
            ad_note = "\nAd: " + self.ads.status
        self.show("Pick a quality, then tap Download" + ad_note, GREY)
        if self.auto_start == url:
            self.auto_start = None
            Clock.schedule_once(lambda _dt: self.start(audio=False), 0.3)

    def pick_default(self, choices):
        """The quality that is pre-selected (set in Settings: best / 720p / 480p)."""
        wanted = SETTINGS["quality"]
        if wanted == "best" or not wanted.isdigit():
            return choices[0]
        for choice in choices:  # best first
            if 0 < choice["height"] <= int(wanted):
                return choice
        return choices[-1]

    def needs_ad(self, choice):
        return bool(choice and self.ads and self.ads.enabled and choice["height"] >= PREMIUM_FROM
                    and time.time() >= self.unlock_until and not premium.is_premium())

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
            self.show(NEED_LINK, PINK)
            return
        url = match.group(0)
        if self.busy:
            self.enqueue(url)
            return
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

    def enqueue(self, url):
        if url != self.job_url and url not in self.queue:
            self.queue.append(url)
            self.show(f"Added to the queue ({len(self.queue)} waiting)", GOLD)

    def drain_queue(self, cache):
        """Runs in the worker thread, so the queue continues in the background."""
        saved = failed = 0
        while self.queue:
            link = self.queue.pop(0)
            self.batch_note = f"[queue, {len(self.queue)} left]  "
            Clock.schedule_once(lambda _dt: self.set_controls(True))
            try:
                self.fetch_and_save(link, False, cache, self.batch_choice(link))
                saved += 1
            except DownloadStopped:
                raise
            except Exception as exc:  # noqa: BLE001
                failed += 1
                log_error("queue " + link, exc)
        note = f" + {saved} from the queue" if saved else ""
        return note + (f" ({failed} failed)" if failed else "")

    def premium_changed(self, _yes):
        if not self.busy and self.info_url in self.check_cache:
            meta, choices, _info = self.check_cache[self.info_url]
            self.show_choices(self.info_url, meta, choices)

    def copy_caption(self, *_):
        cached = getattr(self, "info_cache", None)
        if not cached:
            self.show("Paste a link first", GREY)
            return
        Clipboard.copy(cached[1].get("description") or cached[1].get("title") or "")
        self.show("Caption and hashtags copied", WHITE)

    def start(self, audio):
        match = LINK.search(self.url.text)
        if not match:
            self.show(NEED_LINK, PINK)
            return
        if self.checking:
            self.show("Wait, checking the video...", GREY)
            return
        if not audio and match.group(0) != self.info_url:
            self.check_link()  # new link: list its qualities first
            return
        url = match.group(0)
        choice = None if audio or url != self.info_url else self.quality
        if self.needs_ad(choice):
            self.video_btn.disabled = self.audio_btn.disabled = self.image_btn.disabled = True
            self.show("Watch a short ad to unlock this quality...", GOLD)
            self.busy, self.job_url = True, url
            self.ads.show(lambda result: self.after_ad(result, url, audio, choice))
            return
        self.launch(url, audio, choice)

    def after_ad(self, result, url, audio, choice):
        if result == "skipped":  # closed before the end: no reward
            self.busy = False
            self.video_btn.disabled = self.audio_btn.disabled = self.image_btn.disabled = False
            self.show("Watch the whole ad to unlock " + choice["label"] + ", or pick a lower quality", PINK)
            return
        if result == "rewarded":
            self.unlock_until = time.time() + UNLOCK_MINUTES * 60   # HD stays unlocked for a while
        if result == "unavailable":  # no ad right now: don't block the user, but say why
            self.show("Ad unavailable (" + self.ads.status + "). Starting download...", GOLD)
            Clock.schedule_once(lambda _dt: self.launch(url, audio, choice), 3)
            return
        self.launch(url, audio, choice)

    def set_controls(self, visible):
        Animation(height=dp(48) if visible else 0, opacity=1 if visible else 0, d=0.3).start(self.controls)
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
        if self.wifi_blocked():
            self.video_btn.disabled = self.audio_btn.disabled = self.image_btn.disabled = False
            self.busy = False
            return
        self.busy, self.job_url = True, url
        self.paused = self.cancelled = False
        self.show_result(None)
        self.keep_awake(True)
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
            self.show(NEED_LINK, PINK)
            return
        if self.checking:
            self.show("Wait, checking the link...", GREY)
            return
        if self.wifi_blocked():
            return
        self.paused = self.cancelled = False
        self.show_result(None)
        self.video_btn.disabled = self.audio_btn.disabled = self.image_btn.disabled = True
        self.progress.set(0)
        self.show("Looking for pictures...", GREY)
        self.busy, self.job_url = True, match.group(0)
        self.set_controls(True)
        self.keep_awake(True)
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
        self.current_url = url
        try:
            links = self.find_images(url)
            if not links:
                raise RuntimeError("No pictures found (the post may be private, or the site asked for a login)")
            stamp = time.strftime("%Y%m%d_%H%M%S")
            context = ssl.create_default_context(cafile=certifi.where())
            with tempfile.TemporaryDirectory(dir=cache) as tmp:
                for number, link in enumerate(links, 1):
                    self.hook({})  # honours Pause / Cancel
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
                    self.remember(path, self.save_image(path), "image")
                    Clock.schedule_once(lambda _dt, n=number: self.progress.set(n / len(links)))
            word = "picture" if len(links) == 1 else "pictures"
            self.finish(f"Done! {len(links)} {word} saved in your Gallery (Pictures/Video Downloader)" + self.drain_queue(cache), CYAN, 1,
                        result=self.last_result)
        except DownloadStopped:
            self.queue.clear()
            self.finish("Download cancelled", GREY, 0, notify=False)
        except Exception as exc:  # noqa: BLE001
            log_error("images", exc)
            self.finish("Failed: " + self.clean_error(exc), PINK, 0)
        finally:
            if self.android:
                import jnius
                jnius.detach()

    # ------------------------------------------------------------------ links from outside
    def try_auto_paste(self):
        """Fill the link field from the clipboard when the app opens (if it holds a supported link)."""
        if not SETTINGS["auto_paste"] or self.url.text.strip():
            return
        try:
            text = (Clipboard.paste() or "").strip()
        except Exception:  # noqa: BLE001
            return
        match = LINK.search(text)
        if match and match.group(0) != self.last_pasted:
            self.last_pasted = match.group(0)
            self.url.text = match.group(0)

    def on_new_intent(self, intent):
        Clock.schedule_once(lambda _dt: self.handle_intent(intent))

    def handle_intent(self, intent):
        """A link shared from another app (Share > Video Downloader)."""
        try:
            if intent is None or intent.getAction() != "android.intent.action.SEND":
                return
            text = intent.getStringExtra("android.intent.extra.TEXT") or ""
        except Exception as exc:  # noqa: BLE001
            log_error("read shared link", exc)
            return
        match = LINK.search(str(text))
        if match and match.group(0) != self.last_shared:
            self.last_shared = match.group(0)
            link = match.group(0)
            ready = platform != "android" or current_user()
            self.auto_start = link if SETTINGS["auto_download"] and ready and not self.busy else None
            self.url.text = link
            if self.busy:
                self.enqueue(link)
            else:
                self.show("Link received, checking it...", GREY)

    # ------------------------------------------------------------------ phone helpers
    def on_wifi(self):
        """True when connected through Wi-Fi (or ethernet). Unknown counts as yes."""
        if not self.android:
            return True
        try:
            from jnius import autoclass
            manager = self.android["activity"].getSystemService("connectivity")
            caps = manager.getNetworkCapabilities(manager.getActiveNetwork())
            kinds = autoclass("android.net.NetworkCapabilities")
            return bool(caps and (caps.hasTransport(kinds.TRANSPORT_WIFI) or caps.hasTransport(kinds.TRANSPORT_ETHERNET)))
        except Exception as exc:  # noqa: BLE001
            log_error("wifi check", exc)
            return True

    def wifi_blocked(self):
        if SETTINGS["wifi_only"] and not self.on_wifi():
            self.show("Wi-Fi only is ON and you are not on Wi-Fi. Connect, or turn it off in Settings", PINK)
            return True
        return False

    def notify(self, title, text):
        """Notification for a download that finished while the app was in the background."""
        info = self.android
        if not info or not SETTINGS["notify"] or "note_builder" not in info:
            return
        try:
            activity = info["activity"]
            manager = activity.getSystemService("notification")
            if info["sdk"] >= 26:
                channel = info["note_channel"]("downloads", "Downloads", info["note_manager"].IMPORTANCE_DEFAULT)
                manager.createNotificationChannel(channel)
                builder = info["note_builder"](activity, "downloads")
            else:
                builder = info["note_builder"](activity)
            builder.setSmallIcon(activity.getApplicationInfo().icon)
            builder.setContentTitle(title)
            builder.setContentText(text[:100])
            builder.setAutoCancel(True)
            manager.notify(1, builder.build())
        except Exception as exc:  # noqa: BLE001
            log_error("notification", exc)

    def keep_awake(self, on):
        """Keep the screen on while a download runs."""
        if not self.android or not SETTINGS["keep_awake"]:
            return
        try:
            from android.runnable import run_on_ui_thread
            window_flag = 128  # FLAG_KEEP_SCREEN_ON
            activity = self.android["activity"]

            @run_on_ui_thread
            def apply():
                window = activity.getWindow()
                if on:
                    window.addFlags(window_flag)
                else:
                    window.clearFlags(window_flag)

            apply()
        except Exception as exc:  # noqa: BLE001
            log_error("keep awake", exc)

    # ------------------------------------------------------------------ open / share
    def show_result(self, result):
        ok = bool(result and result.get("uri"))
        self.last_result = result if ok else None
        self.result_row.height = dp(44) if ok else 0
        self.result_row.opacity = 1 if ok else 0
        self.open_btn.disabled = self.share_btn.disabled = not ok

    def open_last(self):
        if self.last_result:
            self.open_uri(self.last_result["uri"], self.last_result["mime"])

    def share_last(self):
        if self.last_result:
            self.share_uri(self.last_result["uri"], self.last_result["mime"])

    def open_uri(self, uri, mime):
        if not self.android or not uri:
            return
        try:
            from jnius import autoclass
            intent_class = autoclass("android.content.Intent")
            intent = intent_class(intent_class.ACTION_VIEW)
            intent.setDataAndType(autoclass("android.net.Uri").parse(uri), mime)
            intent.addFlags(intent_class.FLAG_GRANT_READ_URI_PERMISSION | intent_class.FLAG_ACTIVITY_NEW_TASK)
            self.android["activity"].startActivity(intent)
        except Exception as exc:  # noqa: BLE001
            log_error("open file", exc)
            self.show("Could not open the file (it may have been moved or deleted)", PINK)

    def share_uri(self, uri, mime):
        if not self.android or not uri:
            return
        try:
            from jnius import autoclass
            intent_class = autoclass("android.content.Intent")
            intent = intent_class(intent_class.ACTION_SEND)
            intent.setType(mime)
            intent.putExtra(intent_class.EXTRA_STREAM, autoclass("android.net.Uri").parse(uri))
            intent.addFlags(intent_class.FLAG_GRANT_READ_URI_PERMISSION)
            self.android["activity"].startActivity(intent_class.createChooser(intent, "Share"))
        except Exception as exc:  # noqa: BLE001
            log_error("share file", exc)
            self.show("Could not share the file", PINK)

    def share_text(self, text):
        if not self.android:
            return
        try:
            from jnius import autoclass
            intent_class = autoclass("android.content.Intent")
            intent = intent_class(intent_class.ACTION_SEND)
            intent.setType("text/plain")
            intent.putExtra(intent_class.EXTRA_TEXT, text)
            self.android["activity"].startActivity(intent_class.createChooser(intent, "Share"))
        except Exception as exc:  # noqa: BLE001
            log_error("share text", exc)

    def remember(self, path, uri, kind):
        """Keep a saved file in the history and for the Open / Share buttons."""
        mime = mime_of(path)
        title = re.sub(r"\s*\[[^\]]+\]$", "", Path(path).stem) or Path(path).name
        self.last_result = {"uri": uri, "mime": mime}
        add_history({"url": self.current_url, "title": title, "kind": kind, "uri": uri, "mime": mime,
                     "when": time.strftime("%Y-%m-%d %H:%M")})

    # ------------------------------------------------------------------ panels
    def open_settings(self, *_):
        sheet = Sheet("Settings")
        column = sheet.add_scroll()
        on_off = ([False, True], ["OFF", "ON"])
        for title, key, (options, labels) in (
                ("Download only on Wi-Fi", "wifi_only", on_off),
                ("Fill the link from the clipboard", "auto_paste", on_off),
                ("Also save subtitles", "subtitles", on_off),
                ("Notify when finished", "notify", on_off),
                ("Keep the screen on while downloading", "keep_awake", on_off),
                ("Pre-selected quality", "quality", (["best", "720", "480"], ["Best", "720p", "480p"])),
                ("Speed limit", "limit", (list(SPEED_LIMITS), list(SPEED_LIMITS))),
                ("Download shared links instantly", "auto_download", on_off)):
            column.add_widget(OptionRow(title, key, options, labels))
        info = text_label(f"Version {__version__}   |   Engine {engine_version()}", 12, GREY, height=44)
        column.add_widget(info)
        for nightly, label in ((False, "Update the download engine"), (True, "Update engine (nightly build)")):
            button = action_button(label, lambda b, n=nightly: self.run_engine_update(n, b, info))
            button.original = label
            column.add_widget(button)
        column.add_widget(action_button("Delete temporary files", lambda *_: self.clear_temp(info)))
        column.add_widget(action_button("Copy the error log", lambda *_: self.copy_log(info)))
        column.add_widget(action_button(
            "Share the app", lambda *_: self.share_text("https://github.com/mxman226-bot/local/releases/latest")))
        sheet.body.add_widget(action_button("Close", lambda *_: sheet.dismiss(), PINK))
        sheet.open()

    def run_engine_update(self, nightly, button, info):
        button.disabled = True
        button.text = "Updating..."

        def work():
            try:
                update_engine(nightly)
                result = "Engine updated. Close the app completely and open it again to use it."
            except Exception as exc:  # noqa: BLE001
                log_error("engine update", exc)
                result = "Update failed: " + self.clean_error(exc)

            def done(_dt):
                info.text = result
                button.disabled = False
                button.text = button.original

            Clock.schedule_once(done)

        threading.Thread(target=work, daemon=True).start()

    def clear_temp(self, info):
        shutil.rmtree(Path(App.get_running_app().user_data_dir) / "partial", ignore_errors=True)
        info.text = "Temporary files deleted."

    def copy_log(self, info):
        try:
            text = LOG_FILE.read_text(encoding="utf-8", errors="ignore")[-6000:] if LOG_FILE.exists() else "(log is empty)"
            Clipboard.copy(text)
            info.text = "Log copied. Paste it in a message to the developer."
        except Exception as exc:  # noqa: BLE001
            info.text = "Could not copy the log: " + str(exc)[:80]

    def open_history(self, *_):
        sheet = Sheet("History")
        search = TextInput(multiline=False, hint_text="Search", font_name="DejaVuSans.ttf", font_size=sp(13),
                           size_hint_y=None, height=dp(44), background_normal="", background_active="",
                           background_color=CARD2, foreground_color=WHITE, hint_text_color=GREY,
                           cursor_color=GOLD, padding=[dp(12), dp(12)])
        sheet.body.add_widget(search)
        column = sheet.add_scroll()

        def fill(*_):
            column.clear_widgets()
            word = search.text.strip().lower()
            items = [e for e in load_history()
                     if word in f"{e.get('title', '')} {e.get('kind', '')} {e.get('when', '')}".lower()]
            if not items:
                column.add_widget(text_label("Nothing here yet", 14, GREY, height=70))
            for entry in items:
                column.add_widget(self.history_row(entry, sheet, fill))

        def clear(*_):
            save_json(HISTORY_FILE, [])
            fill()

        search.bind(text=fill)
        fill()
        sheet.body.add_widget(action_button("Clear the list (files stay on the phone)", clear))
        sheet.body.add_widget(action_button("Close", lambda *_: sheet.dismiss(), PINK))
        sheet.open()

    def history_row(self, entry, sheet, refill):
        row = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(100), spacing=dp(4))
        title = str(entry.get("title", ""))[:70]
        label = Label(text=f"{escape_markup(title)}\n[color=8E8EA8][size={int(sp(11))}]{entry.get('kind', '')}"
                           f"  |  {entry.get('when', '')}[/size][/color]",
                      markup=True, font_name=InfoCard.pick_font(title, REGULAR), font_size=sp(13), color=WHITE,
                      halign="left", valign="middle", shorten=False, max_lines=2)
        label.bind(size=lambda w, size: setattr(w, "text_size", size))
        row.add_widget(label)
        buttons = BoxLayout(size_hint_y=None, height=dp(36), spacing=dp(6))
        uri, mime, link = entry.get("uri"), entry.get("mime", "video/mp4"), entry.get("url")

        def again():
            sheet.dismiss()
            self.url.text = ""
            self.url.text = link

        def remove():
            save_json(HISTORY_FILE, [e for e in load_history() if e != entry])
            refill()

        actions = []
        if uri:
            actions += [("Open", lambda: self.open_uri(uri, mime)), ("Share", lambda: self.share_uri(uri, mime))]
        if link:
            actions += [("Again", again), ("Link", lambda: Clipboard.copy(link))]
        for text, handler in actions + [("X", remove)]:
            button = RoundButton(CARD2, text=text, color=PINK if text == "X" else GOLD, font_size=sp(12))
            button.bind(on_release=lambda _b, h=handler: h())
            buttons.add_widget(button)
        row.add_widget(buttons)
        return row

    def open_batch(self, *_):
        sheet = Sheet("Batch and playlists")
        sheet.body.add_widget(text_label(
            "Paste several links, one per line. A playlist link is expanded (up to 50 videos). "
            "Saved up to 720p (480p on Free unless HD is unlocked).", 12, GREY, height=64))
        field = TextInput(multiline=True, hint_text="https://...", font_name=REGULAR, font_size=sp(13),
                          background_color=CARD2, foreground_color=WHITE, hint_text_color=GREY,
                          cursor_color=GOLD, padding=[dp(12), dp(12)])
        sheet.body.add_widget(field)

        def paste(*_):
            try:
                field.text = (field.text + "\n" + (Clipboard.paste() or "")).strip()
            except Exception:  # noqa: BLE001
                pass

        sheet.body.add_widget(action_button("Paste from the clipboard", paste, CYAN))
        sheet.body.add_widget(action_button("Start", lambda *_: self.start_batch(field.text, sheet), BG, GOLD))
        sheet.body.add_widget(action_button("Close", lambda *_: sheet.dismiss(), PINK))
        sheet.open()

    def start_batch(self, text, sheet):
        links = list(dict.fromkeys(m.group(0) for m in LINK.finditer(text)))
        if not links:
            sheet.dismiss()
            self.show(NEED_LINK, PINK)
            return
        if self.video_btn.disabled:
            self.show("Wait for the current job to finish", GREY)
            sheet.dismiss()
            return
        if self.wifi_blocked():
            sheet.dismiss()
            return
        sheet.dismiss()
        self.paused = self.cancelled = False
        self.show_result(None)
        self.set_controls(True)
        self.video_btn.disabled = self.audio_btn.disabled = self.image_btn.disabled = True
        self.progress.set(0)
        self.show("Starting the batch...", GREY)
        self.busy, self.job_url = True, None
        self.keep_awake(True)
        cache = App.get_running_app().user_data_dir
        threading.Thread(target=self.work_batch, args=(links, cache), daemon=True).start()

    def expand_playlist(self, link):
        """A playlist link becomes the list of its videos (up to 50); anything else stays as it is."""
        looks_like_list = bool(PLAYLIST_LIKE.search(link)) or ("list=" in link and "v=" not in link)
        if not looks_like_list:
            return [link]
        import yt_dlp
        options = {"quiet": True, "no_warnings": True, "skip_download": True, "cachedir": False,
                   "extract_flat": "in_playlist", "noplaylist": False, "playlistend": 50}
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(link, download=False)
        found = []
        for entry in (info.get("entries") or []):
            if not entry:
                continue
            address = entry.get("url") or entry.get("webpage_url") or ""
            if address and not address.startswith("http") and entry.get("id"):
                address = "https://www.youtube.com/watch?v=" + entry["id"]
            if address.startswith("http"):
                found.append(address)
        return found or [link]

    def batch_choice(self, link):
        """The quality to use for one batch item: the best one up to 720p."""
        import yt_dlp
        options = {"noplaylist": True, "noprogress": True, "quiet": True, "no_warnings": True,
                   "skip_download": True, "retries": 1, "socket_timeout": 15, "cachedir": False}
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(link, download=False)
        wanted = SETTINGS["quality"]
        free = self.ads and self.ads.enabled and time.time() >= self.unlock_until and not premium.is_premium()
        cap = PREMIUM_FROM - 1 if free else 720
        limit = min(int(wanted), cap) if wanted.isdigit() else cap
        choices = build_choices(info)
        for choice in choices:
            if 0 < choice["height"] <= limit:
                return choice
        return choices[-1] if choices else None

    def work_batch(self, links, cache):
        done = failed = 0
        try:
            Clock.schedule_once(lambda _dt: self.show("Reading the list...", GREY))
            queue = []
            for link in links:
                try:
                    queue.extend(self.expand_playlist(link))
                except Exception as exc:  # noqa: BLE001
                    log_error("playlist " + link, exc)
                    queue.append(link)
            queue = list(dict.fromkeys(queue))
            total = len(queue)
            for number, link in enumerate(queue, 1):
                if self.cancelled:
                    raise DownloadStopped()
                self.batch_note = f"[{number}/{total}]  "
                Clock.schedule_once(lambda _dt, t=self.batch_note: (self.show(t + "Checking...", GREY),
                                                                    self.progress.set(0)))
                try:
                    self.fetch_and_save(link, False, cache, self.batch_choice(link))
                    done += 1
                except DownloadStopped:
                    raise
                except Exception as exc:  # noqa: BLE001
                    failed += 1
                    log_error("batch item " + link, exc)
            text = f"Batch finished: {done} saved" + (f", {failed} failed" if failed else "")
            text += self.drain_queue(cache)
            self.finish(text, CYAN if done else PINK, 1 if done else 0, result=self.last_result)
        except DownloadStopped:
            self.queue.clear()
            self.finish(f"Batch cancelled ({done} saved)", GREY, 0, notify=False)
        except Exception as exc:  # noqa: BLE001
            log_error("batch", exc)
            self.finish("Failed: " + self.clean_error(exc), PINK, 0)
        finally:
            if self.android:
                import jnius
                jnius.detach()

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
            extra = ""
            if data.get("speed"):
                extra += f"   {human_size(data['speed'])}/s"
            if data.get("eta"):
                extra += f"   {duration_text(data['eta'])} left"
            Clock.schedule_once(lambda _dt: self.show_progress(part, extra))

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
            if SPEED_LIMITS.get(SETTINGS["limit"]):
                options["ratelimit"] = SPEED_LIMITS[SETTINGS["limit"]]
            if SETTINGS["subtitles"] and not audio:
                options.update({"writesubtitles": True, "subtitleslangs": ["en", "ar"],
                                "subtitlesformat": "vtt/srt/best"})
            try:
                with yt_dlp.YoutubeDL(options) as ydl:
                    ydl.download([url])
                return
            except yt_dlp.utils.DownloadError as exc:
                if number == len(choices) or "Requested format" not in str(exc):
                    raise

    def work_dir(self, url, audio, cache, choice):
        """A folder that survives a failed download, so tapping Download again resumes it."""
        key = f"{url}|{'a' if audio else (choice or {}).get('height', 0)}|{int(self.force_single)}"
        folder = Path(cache) / "partial" / hashlib.sha1(key.encode()).hexdigest()[:16]
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def run_download(self, url, audio, cache, choice):
        folder = self.work_dir(url, audio, cache, choice)
        self.last_dir = folder
        self.download(url, audio, str(folder), choice)
        if self.cancelled:
            shutil.rmtree(folder, ignore_errors=True)
            raise DownloadStopped()
        Clock.schedule_once(lambda _dt: self.set_controls(False))
        groups, subs = {}, []  # files that belong to the same video / subtitle files
        for f in sorted(folder.iterdir()):
            if not f.is_file() or f.suffix in (".part", ".ytdl", ".temp"):
                continue
            if f.suffix.lower() in SUBTITLE_TYPES:
                subs.append(f)
            else:
                groups.setdefault(f.name.rsplit(".f", 1)[0], []).append(f)
        if not groups:
            raise RuntimeError("Nothing was downloaded")
        try:
            for name, files in groups.items():
                final = self.prepare(folder / name, files, audio)
                uri = self.save_to_downloads(final)
                self.remember(final, uri, "audio" if audio else "video")
            for sub in subs:
                try:
                    self.save_to_downloads(sub)
                except Exception as exc:  # noqa: BLE001
                    log_error("subtitle", exc)
        except Exception as exc:  # noqa: BLE001
            if "muxer" in str(exc).lower():
                shutil.rmtree(folder, ignore_errors=True)  # a different version will be fetched
            raise
        shutil.rmtree(folder, ignore_errors=True)

    def fetch_and_save(self, url, audio, cache, choice):
        """Download one item; if this phone cannot join picture + sound, fall back to a single file."""
        self.force_single = False
        self.current_url = url
        try:
            self.run_download(url, audio, cache, choice)
        except DownloadStopped:
            raise
        except Exception as exc:  # noqa: BLE001
            if audio or "muxer" not in str(exc).lower():
                raise
            self.force_single = True
            self.degraded = True
            Clock.schedule_once(lambda _dt: self.show("Trying another version of this video...", GOLD))
            Clock.schedule_once(lambda _dt: self.set_controls(True))
            self.run_download(url, audio, cache, choice)

    def work(self, url, audio, cache, choice=None):
        self.degraded = False
        try:
            self.fetch_and_save(url, audio, cache, choice)
            text = ("Done! Saved a lower quality version (this phone can't join HD)"
                    if self.degraded else "Done! Saved in your Download folder")
            text += self.drain_queue(cache)
            self.finish(text, GOLD if self.degraded else CYAN, 1, result=self.last_result)
        except DownloadStopped:
            self.queue.clear()
            self.finish("Download cancelled", GREY, 0, notify=False)
        except Exception as exc:  # noqa: BLE001
            log_error("download " + url, exc)
            text = "Failed: " + self.clean_error(exc)
            try:
                if self.last_dir and any(Path(self.last_dir).glob("*.part")):
                    text += " - tap Download to resume"
            except Exception:  # noqa: BLE001
                pass
            self.finish(text, PINK, 0)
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
            return None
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
            return None
        mime = mime_of(src)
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
        return uri.toString()

    def save_to_downloads(self, src):
        if not self.android:  # testing on a computer
            shutil.copy(src, Path.home() / "Downloads" / src.name)
            return None

        if self.android["sdk"] < 29:  # Android 9 and older
            shutil.copy(src, Path("/storage/emulated/0/Download") / src.name)
            return None

        # Android 10+: save through MediaStore
        mime = mime_of(src)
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
        return uri.toString()

    def show(self, text, color):
        self.status.text = text
        self.status.color = color

    def show_progress(self, part, extra=""):
        if self.video_btn.disabled and not self.paused and not self.cancelled:
            self.progress.set(part)
            self.show(f"{self.batch_note}Downloading... {int(part * 100)}%{extra}", WHITE)

    def finish(self, text, color, value, result=None, notify=True):
        def update(_dt):
            self.set_controls(False)
            self.batch_note = ""
            self.keep_awake(False)
            self.show_result(result)
            self.busy, self.job_url = False, None
            self.video_btn.disabled = self.audio_btn.disabled = self.image_btn.disabled = False
            self.progress.set(value)
            self.show(text, color)

        if notify and not self.foreground:
            self.notify("Nazzel", text)
        Clock.schedule_once(update)


class TikTokApp(App):
    title = "Nazzel"

    def build(self):
        Window.clearcolor = BG
        Window.softinput_mode = "below_target"
        Window.bind(on_keyboard=self.on_key)
        root = Root(size_hint_y=None)
        self.main = root
        scroll = ScrollView(do_scroll_x=False)

        def fit(*_):  # fill the screen, scroll only when the phone is small
            root.height = max(root.minimum_height, Window.height)

        root.bind(minimum_height=fit)
        Window.bind(height=fit)
        scroll.add_widget(root)
        fit()
        host = FloatLayout()
        host.add_widget(Aurora())
        host.add_widget(scroll)
        host.add_widget(Intro(BOLD))
        return host

    def on_key(self, _window, key, *_):
        if key == 27 and self.main.busy and self.main.android:
            self.main.android["activity"].moveTaskToBack(True)
            return True
        return False

    def on_start(self):
        self.user_data_dir  # first read must be on the main thread (uses Java)
        premium.refresh()
        from auth import require_login
        Clock.schedule_once(lambda _dt: require_login(), 2.8)
        Clock.schedule_once(lambda _dt: self.main.try_auto_paste(), 1.2)
        threading.Thread(target=clean_partials, args=(self.user_data_dir,), daemon=True).start()

    def on_pause(self):
        self.main.foreground = False
        return True

    def on_resume(self):
        self.main.foreground = True
        Clock.schedule_once(lambda _dt: self.main.try_auto_paste(), 0.5)


if __name__ == "__main__":
    TikTokApp().run()
