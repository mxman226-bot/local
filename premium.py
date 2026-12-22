"""Free / Premium. To activate someone, add a line to premium.txt on GitHub:  UID YYYY-MM-DD (last day)."""
import datetime, json, os, ssl, threading, urllib.request
import certifi
from kivy.app import App
from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from auth import current_user

LIST_URL = "https://raw.githubusercontent.com/mxman226-bot/local/main/premium.txt"
PAY_INFO = "Send to wallet 01273132014\nthen send us your request"
PLANS = (("Monthly", 20), ("Yearly", 150))


def _cache():
    return os.path.join(App.get_running_app().user_data_dir, "premium.json")


def until():
    """Last paid day (YYYY-MM-DD) of the signed-in user, or ""."""
    user = current_user()
    try:
        with open(_cache()) as f:
            uid, day = json.load(f)
        return day if user and uid == user["uid"] else ""
    except (OSError, ValueError, TypeError):
        return ""


def is_premium():
    return until() >= datetime.date.today().isoformat()


def refresh(done=None):
    def work():
        user = current_user()
        try:
            ctx = ssl.create_default_context(cafile=certifi.where())
            with urllib.request.urlopen(LIST_URL, timeout=15, context=ctx) as r:
                rows = [x.split("#")[0].split() for x in r.read().decode("utf-8-sig").splitlines()]
            days = [x[1] for x in rows if user and len(x) == 2 and x[0] == user["uid"]]
            with open(_cache(), "w") as f:
                json.dump([user["uid"] if user else "", max(days, default="")], f)
        except Exception:
            pass   # offline: keep the last answer
        if done:
            Clock.schedule_once(lambda _dt: done(is_premium()))
    threading.Thread(target=work, daemon=True).start()


def open_sheet(Sheet, button, on_change):
    sheet = Sheet("Premium")
    column = sheet.add_scroll()
    user = current_user()

    def status():
        return "Premium until " + until() if is_premium() else "All qualities, no ads\n" + PAY_INFO

    info = button(status(), lambda *_: None, height=80)
    info.halign = "center"
    column.add_widget(info)

    def choose(name, price):
        if not user:
            info.text = "Sign in first"
            return
        Clipboard.copy("Nazzel %s %d EGP - ID: %s" % (name, price, user["uid"]))
        info.text = "Request copied. Send it with your %d EGP." % price

    month, year = PLANS[0][1], PLANS[1][1]
    offer = button("OFFER  Yearly %d EGP\nSave %d EGP" % (year, month * 12 - year),
                   lambda *_: choose(*PLANS[1]), height=76)
    offer.halign = "center"
    offer.paint.rgb = (1, 0.722, 0.298)
    offer.color = (0.039, 0.063, 0.188, 1)
    column.add_widget(offer)
    column.add_widget(button("Monthly %d EGP" % month, lambda *_: choose(*PLANS[0])))

    def check(*_):
        info.text = "Checking..."

        def result(yes):
            info.text = status() if yes else "Not active yet"
            on_change(yes)
        refresh(result)

    column.add_widget(button("I paid, check now", check))
    column.add_widget(button("Continue free (with ads)", lambda *_: sheet.dismiss()))
    sheet.open()
