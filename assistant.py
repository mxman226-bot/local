"""AI helper inside the app (Premium only). The AI key never lives in the app:
we talk to our own Cloudflare Worker (see server/worker.js)."""
import json
import ssl
import threading
import urllib.error
import urllib.request

import arabic_reshaper
import certifi
from bidi.algorithm import get_display
from kivy.clock import Clock
from kivy.core.text import Label as CoreLabel
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput

import auth
import premium

# >>> Put the address of YOUR worker here after you deploy it <<<
SERVER_URL = "https://nazzelai.mxman226.workers.dev"

FONT = "DejaVuSans.ttf"          # has Arabic letters
CHAT = []                        # last messages, kept while the app is open


def _is_arabic(text):
    return any("\u0600" <= ch <= "\u06ff" for ch in text)


def display_text(text, width, font_size):
    """Kivy can't shape or reorder Arabic, and wrapping reordered text puts the lines
    upside down. So: wrap the normal text ourselves, then fix each line."""
    measure = CoreLabel(font_name=FONT, font_size=font_size)
    lines = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split():
            trial = (line + " " + word).strip()
            if line and measure.get_extents(arabic_reshaper.reshape(trial))[0] > width:
                lines.append(line)
                line = word
            else:
                line = trial
        lines.append(line)
    return "\n".join(get_display(arabic_reshaper.reshape(x)) if _is_arabic(x) else x for x in lines)


class Bubble(Label):
    def __init__(self, text, color, **kwargs):
        super().__init__(font_name=FONT, font_size=sp(14), color=color, size_hint_y=None,
                         valign="top", **kwargs)
        self.raw = text
        self.bind(width=self.redraw, texture_size=lambda w, s: setattr(w, "height", s[1] + dp(12)))

    def set(self, text):
        self.raw = text
        self.redraw()

    def redraw(self, *_):
        self.halign = "right" if _is_arabic(self.raw) else "left"
        self.text_size = (self.width, None)
        self.text = display_text(self.raw, self.width - dp(8), self.font_size)


def ask(messages, context):
    """Send the chat to our server. Returns the answer, or raises RuntimeError with a message."""
    token = auth.fresh_id_token()
    body = json.dumps({"messages": messages, "context": context}).encode()
    request = urllib.request.Request(SERVER_URL, body, {
        "Content-Type": "application/json", "Authorization": "Bearer " + token,
        "User-Agent": "Nazzel"})
    try:
        with urllib.request.urlopen(request, timeout=60,
                                    context=ssl.create_default_context(cafile=certifi.where())) as reply:
            return json.load(reply)["answer"]
    except urllib.error.HTTPError as exc:
        try:
            message = json.load(exc)["error"]
        except Exception:  # noqa: BLE001
            message = "Server error %d" % exc.code
        raise RuntimeError(message)
    except OSError:
        raise RuntimeError("مفيش اتصال بالسيرفر. اتأكد من النت وجرّب تاني.")


def open_chat(Sheet, button, context):
    """context: short text about the app state (version, last status) to help the AI."""
    sheet = Sheet("AI Assistant")
    if not premium.is_premium():
        column = sheet.add_scroll()
        column.add_widget(Bubble("المساعد الذكي متاح لمشتركي Premium بس.", (1, 0.722, 0.298, 1)))
        sheet.body.add_widget(button("Close", lambda *_: sheet.dismiss()))
        sheet.open()
        return
    if not auth.has_session():   # signed in with an older version of the app
        column = sheet.add_scroll()
        column.add_widget(Bubble("محتاج تسجل دخول تاني مرة واحدة عشان المساعد يشتغل.", (1, 1, 1, 1)))
        sheet.body.add_widget(button("Sign in again", lambda *_: (sheet.dismiss(), auth.LoginScreen().open())))
        sheet.body.add_widget(button("Close", lambda *_: sheet.dismiss()))
        sheet.open()
        return

    column = sheet.add_scroll()
    scroll = column.parent

    def add(text, mine):
        bubble = Bubble(text, (1, 0.722, 0.298, 1) if mine else (0.957, 0.945, 1, 1))
        column.add_widget(bubble)
        Clock.schedule_once(lambda _dt: setattr(scroll, "scroll_y", 0), 0.1)
        return bubble

    add("أهلاً! اسألني عن أي مشكلة في التنزيل. (AI وممكن يغلط)", False)
    for item in CHAT:
        add(item["content"], item["role"] == "user")

    preview = Bubble("", (0.55, 0.58, 0.77, 1))   # shows Arabic correctly while typing
    field = TextInput(multiline=False, hint_text="Type your question", font_name=FONT, font_size=sp(14),
                      size_hint_y=None, height=dp(48), write_tab=False,
                      background_color=(0.082, 0.114, 0.29, 1), background_normal="", background_active="",
                      foreground_color=(0.957, 0.945, 1, 1), hint_text_color=(0.55, 0.58, 0.77, 1),
                      cursor_color=(1, 0.722, 0.298, 1), padding=[dp(12), dp(14)])
    field.bind(text=lambda _w, text: preview.set(text if _is_arabic(text) else ""))
    send = button("Send", lambda *_: submit())

    def submit():
        question = field.text.strip()[:1000]
        if not question or send.disabled:
            return
        field.text = ""
        send.disabled = True
        history = (CHAT + [{"role": "user", "content": question}])[-8:]
        add(question, True)
        waiting = add("...", False)

        def work():
            try:
                answer, ok = ask(history, context), True
            except Exception as exc:  # noqa: BLE001
                answer, ok = str(exc), False

            def done(_dt):
                waiting.set(answer)
                send.disabled = False
                if ok:
                    CHAT.extend([history[-1], {"role": "assistant", "content": answer}])
                    del CHAT[:-8]
            Clock.schedule_once(done)

        threading.Thread(target=work, daemon=True).start()

    field.bind(on_text_validate=lambda *_: submit())
    for widget in (preview, field, send, button("Close", lambda *_: sheet.dismiss())):
        sheet.body.add_widget(widget)
    sheet.open()
