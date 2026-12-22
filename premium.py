"""Free / Premium. To activate someone, add their Firebase User UID as a line in premium.txt on GitHub."""
import json, os, ssl, threading, urllib.request
import certifi
from kivy.app import App
from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from auth import current_user

LIST_URL = "https://raw.githubusercontent.com/mxman226-bot/local/main/premium.txt"
PAY_INFO = "Contact Mohamed Ayman to pay"   # put the price and wallet number here


def _cache():
    return os.path.join(App.get_running_app().user_data_dir, "premium.json")


def is_premium():
    user = current_user()
    try:
        with open(_cache()) as f:
            return bool(user) and json.load(f) == user["uid"]
    except (OSError, ValueError):
        return False


def refresh(done=None):
    def work():
        user = current_user()
        try:
            ctx = ssl.create_default_context(cafile=certifi.where())
            with urllib.request.urlopen(LIST_URL, timeout=15, context=ctx) as r:
                ids = [x.split("#")[0].strip() for x in r.read().decode().splitlines()]
            with open(_cache(), "w") as f:
                json.dump(user["uid"] if user and user["uid"] in ids else "", f)
        except Exception:
            pass   # offline: keep the last answer
        if done:
            Clock.schedule_once(lambda _dt: done(is_premium()))
    threading.Thread(target=work, daemon=True).start()


def open_sheet(Sheet, button, on_change):
    sheet = Sheet("Premium")
    column = sheet.add_scroll()
    info = button("", lambda *_: None, height=90)
    info.text = "You are Premium: no ads" if is_premium() else "Premium: every quality, no ads\n" + PAY_INFO
    info.halign = "center"
    column.add_widget(info)
    user = current_user()
    def copy(*_):
        Clipboard.copy(user["uid"] if user else "")
        info.text = "ID copied. Send it with your payment." if user else "Sign in first"
    def check(*_):
        info.text = "Checking..."
        def result(yes):
            info.text = "You are Premium: no ads" if yes else "Not active yet"
            on_change(yes)
        refresh(result)
    column.add_widget(button("Copy my ID", copy))
    column.add_widget(button("I paid, check now", check))
    column.add_widget(button("Continue free (with ads)", lambda *_: sheet.dismiss()))
    sheet.open()
