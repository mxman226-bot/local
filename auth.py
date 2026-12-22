"""Mandatory Google sign-in, registered in Firebase Authentication."""
import json, os, ssl, threading, urllib.parse, urllib.request

import certifi
from kivy.app import App
from kivy.clock import Clock
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.utils import platform

API_KEY = "AIzaSyDmKjbTuM8HMgi_eLSH_8XvyNnBxvaf74Y"
WEB_CLIENT_ID = "386868349390-gp0ifc48rfl26iuipjc5glcp72qb6q28.apps.googleusercontent.com"
REQUEST = 7301
GOLD = (1, 0.722, 0.298, 1)


def _path():
    return os.path.join(App.get_running_app().user_data_dir, "user.json")


def current_user():
    try:
        with open(_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def has_session():
    """True when we can prove to our server who the user is."""
    return bool((current_user() or {}).get("refresh"))


def fresh_id_token():
    """A new Firebase ID token (they expire after an hour). Call from a background thread."""
    body = urllib.parse.urlencode({"grant_type": "refresh_token",
                                   "refresh_token": current_user()["refresh"]}).encode()
    context = ssl.create_default_context(cafile=certifi.where())
    try:
        with urllib.request.urlopen("https://securetoken.googleapis.com/v1/token?key=" + API_KEY,
                                    body, timeout=20, context=context) as reply:
            return json.load(reply)["id_token"]
    except (OSError, KeyError, ValueError):
        raise RuntimeError("تعذر التأكد من حسابك. اتأكد من النت أو سجل دخول تاني.")


class LoginScreen(ModalView):
    def __init__(self, **kw):
        super().__init__(auto_dismiss=False, size_hint=(1, 1), background="",
                         background_color=(0.039, 0.063, 0.188, 1), **kw)
        box = BoxLayout(orientation="vertical", padding=dp(32), spacing=dp(16))
        box.add_widget(Label())
        box.add_widget(Label(text="Nazzel", font_size=sp(40), color=GOLD,
                             size_hint_y=None, height=dp(60)))
        self.status = Label(text="Sign in to continue", halign="center",
                            size_hint_y=None, height=dp(70))
        self.status.bind(width=lambda w, v: setattr(w, "text_size", (v, None)))
        box.add_widget(self.status)
        self.button = Button(text="Sign in with Google", size_hint_y=None, height=dp(54),
                             background_normal="", background_color=GOLD,
                             color=(0, 0, 0, 1), bold=True)
        self.button.bind(on_release=lambda *_: self.start())
        box.add_widget(self.button)
        box.add_widget(Label(text="Your name and email are saved to your account.",
                             font_size=sp(12), color=(0.6, 0.6, 0.6, 1),
                             size_hint_y=None, height=dp(30)))
        box.add_widget(Label())
        self.add_widget(box)
        if platform == "android":
            from android import activity
            activity.bind(on_activity_result=self.on_result)

    def start(self):
        if platform != "android":
            return self.fail("Android only")
        try:
            from jnius import autoclass
            Options = autoclass("com.google.android.gms.auth.api.signin.GoogleSignInOptions")
            Builder = autoclass("com.google.android.gms.auth.api.signin.GoogleSignInOptions$Builder")
            SignIn = autoclass("com.google.android.gms.auth.api.signin.GoogleSignIn")
            me = autoclass("org.kivy.android.PythonActivity").mActivity
            options = (Builder(Options.DEFAULT_SIGN_IN)
                       .requestIdToken(WEB_CLIENT_ID).requestEmail().build())
            self.button.disabled = True
            self.status.text = "Opening Google..."
            me.startActivityForResult(SignIn.getClient(me, options).getSignInIntent(), REQUEST)
        except Exception as e:
            self.fail(str(e))

    def on_result(self, request, result, data):
        if request != REQUEST:
            return
        try:
            from jnius import autoclass, cast
            SignIn = autoclass("com.google.android.gms.auth.api.signin.GoogleSignIn")
            task = SignIn.getSignedInAccountFromIntent(data)
            if not task.isSuccessful():
                error = cast("com.google.android.gms.common.api.ApiException", task.getException())
                return self.fail("Google error %d" % error.getStatusCode())
            account = cast("com.google.android.gms.auth.api.signin.GoogleSignInAccount",
                           task.getResult())
            token = account.getIdToken()
        except Exception as e:
            return self.fail(str(e))
        threading.Thread(target=self.register, args=(token,), daemon=True).start()

    def register(self, token):
        url = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithIdp?key=" + API_KEY
        body = {"postBody": urllib.parse.urlencode({"id_token": token, "providerId": "google.com"}),
                "requestUri": "http://localhost", "returnSecureToken": True}
        try:
            req = urllib.request.Request(url, json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
            context = ssl.create_default_context(cafile=certifi.where())
            with urllib.request.urlopen(req, timeout=20, context=context) as r:
                info = json.load(r)
            user = {"name": info.get("displayName", ""), "email": info.get("email", ""),
                    "uid": info["localId"], "refresh": info.get("refreshToken", "")}
        except Exception as e:
            message = "Firebase: %s" % e
            return Clock.schedule_once(lambda _dt: self.fail(message))
        Clock.schedule_once(lambda _dt: self.done(user))

    def done(self, user):
        with open(_path(), "w", encoding="utf-8") as f:
            json.dump(user, f)
        self.dismiss()

    def fail(self, message):
        def show(_dt):
            self.button.disabled = False
            self.status.text = "Sign-in failed. " + message
        Clock.schedule_once(show)


def require_login():
    if platform == "android" and not current_user():
        LoginScreen().open()
