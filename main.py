import base64
import binascii
import hashlib
import hmac
import json
import os
import random
import struct
import time
from urllib.parse import parse_qs, urlparse

from faker import Faker
from kivy.app import App
from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from kivy.core.window import Window
from kivy.lang import Builder
from kivy.metrics import dp
from kivy.properties import ListProperty, NumericProperty, StringProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.popup import Popup

TOTP_STEP = 30
CHANNEL_URL = "https://t.me/zynoxcredit"   # <-- apne channel ka link yahan daalein

COUNTRIES = {
    "United States": "en_US", "United Kingdom": "en_GB", "Canada": "en_CA",
    "Australia": "en_AU", "Germany": "de_DE", "France": "fr_FR",
    "Spain": "es_ES", "Italy": "it_IT", "Netherlands": "nl_NL",
    "Ireland": "en_IE", "New Zealand": "en_NZ", "Brazil": "pt_BR",
    "Mexico": "es_MX", "Sweden": "sv_SE", "Poland": "pl_PL",
    "India": "en_IN", "Switzerland": "de_CH", "Austria": "de_AT",
    "Portugal": "pt_PT",
}

KV = """
BoxLayout:
    orientation: 'vertical'
    TabbedPanel:
        do_default_tab: False
        tab_width: self.width / 2

        TabbedPanelItem:
            text: '2FA'
            BoxLayout:
                orientation: 'vertical'
                padding: dp(16)
                spacing: dp(12)
                TextInput:
                    id: secret
                    hint_text: 'Secret key ya otpauth:// link'
                    multiline: False
                    size_hint_y: None
                    height: dp(48)
                BoxLayout:
                    size_hint_y: None
                    height: dp(48)
                    spacing: dp(8)
                    Button:
                        text: 'Start'
                        on_release: app.start_totp(secret.text)
                    Button:
                        text: 'Clear'
                        on_release: app.clear_totp(secret)
                Label:
                    text: app.code_text
                    font_size: '52sp'
                    bold: True
                ProgressBar:
                    max: 30
                    value: app.seconds_left
                    size_hint_y: None
                    height: dp(10)
                Label:
                    text: app.status_text
                    size_hint_y: None
                    height: dp(30)
                Button:
                    text: 'Copy code'
                    size_hint_y: None
                    height: dp(56)
                    on_release: app.copy_code()

        TabbedPanelItem:
            text: 'Address'
            BoxLayout:
                orientation: 'vertical'
                padding: dp(16)
                spacing: dp(10)
                Spinner:
                    id: country
                    text: 'United States'
                    values: app.country_names
                    size_hint_y: None
                    height: dp(48)
                Button:
                    text: 'Generate'
                    size_hint_y: None
                    height: dp(52)
                    on_release: app.generate(country.text)
                BoxLayout:
                    id: fields
                    orientation: 'vertical'
                    spacing: dp(6)
                Label:
                    text: app.copy_text
                    size_hint_y: None
                    height: dp(28)
                Button:
                    text: 'Copy all'
                    size_hint_y: None
                    height: dp(52)
                    on_release: app.copy_all()

    Button:
        text: 'Join our Telegram Channel'
        size_hint_y: None
        height: dp(44)
        background_color: 0.15, 0.5, 0.85, 1
        on_release: app.open_channel()
"""


# ---------------- TOTP (RFC 6238, Google Authenticator compatible) ----------------
def clean_secret(text):
    text = text.strip()
    if text.lower().startswith("otpauth://"):
        qs = parse_qs(urlparse(text).query)
        if "secret" not in qs:
            raise ValueError("secret missing")
        text = qs["secret"][0]
    s = text.replace(" ", "").replace("-", "").upper()
    if len(s) < 8:
        raise ValueError("too short")
    s += "=" * (-len(s) % 8)
    try:
        return base64.b32decode(s)
    except (binascii.Error, ValueError):
        raise ValueError("invalid base32")


def totp(key, at=None, digits=6):
    counter = int((time.time() if at is None else at) // TOTP_STEP)
    h = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    code = (struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return f"{code:0{digits}d}"


# ---------------- Address generator ----------------
_fakers = {}


def _faker(locale):
    if locale not in _fakers:
        _fakers[locale] = Faker(locale)
    return _fakers[locale]


def _state(f, locale):
    if locale == "en_US":
        return f.state_abbr(include_territories=False)
    for attr in ("administrative_unit", "state", "province", "county"):
        fn = getattr(f, attr, None)
        if fn:
            try:
                return fn()
            except Exception:
                pass
    return "-"


def make_address(country):
    locale = COUNTRIES[country]
    f = _faker(locale)
    state = _state(f, locale)
    zip_code = f.postcode_in_state(state) if locale == "en_US" else f.postcode()
    return [
        ("Name", f.name()),
        ("Street", f.street_address().replace("\n", ", ")),
        ("City", f.city()),
        ("State", state),
        ("Zip", zip_code),
    ]


class AuthAddressApp(App):
    title = "Auth + Address"
    code_text = StringProperty("------")
    status_text = StringProperty("Secret key daal kar Start dabayein")
    seconds_left = NumericProperty(0)
    copy_text = StringProperty("")
    country_names = ListProperty(sorted(COUNTRIES))

    key = None
    address = []

    def build(self):
        Window.softinput_mode = "below_target"
        self.root_widget = Builder.load_string(KV)
        Clock.schedule_interval(self.tick, 0.5)
        saved = self._load_secret()
        if saved:
            self.root_widget.ids.secret.text = saved
            self.start_totp(saved, save=False)
        return self.root_widget

    def on_start(self):
        # pehli baar app khulne par channel join popup
        if not os.path.exists(self._welcome_flag):
            Clock.schedule_once(lambda dt: self.show_welcome(), 0.8)

    # ----- Telegram channel -----
    @property
    def _welcome_flag(self):
        return os.path.join(self.user_data_dir, "welcome.flag")

    def open_channel(self, *_):
        try:
            import webbrowser
            webbrowser.open(CHANNEL_URL)
        except Exception:
            Clipboard.copy(CHANNEL_URL)

    def show_welcome(self):
        box = BoxLayout(orientation="vertical", padding=dp(16), spacing=dp(12))
        lbl = Label(
            text="Welcome!\n\nHamara Telegram channel join karein\n"
                 "updates aur naye features ke liye.",
            halign="center",
        )
        lbl.bind(size=lambda w, s: setattr(w, "text_size", (s[0], None)))
        join = Button(text="Join Channel", size_hint_y=None, height=dp(52),
                      background_color=(0.15, 0.5, 0.85, 1))
        skip = Button(text="Baad me", size_hint_y=None, height=dp(44))
        box.add_widget(lbl)
        box.add_widget(join)
        box.add_widget(skip)
        pop = Popup(title="Telegram Channel", content=box, auto_dismiss=False,
                    size_hint=(0.88, 0.5))

        def done(open_it):
            try:
                with open(self._welcome_flag, "w") as fh:
                    fh.write("1")
            except Exception:
                pass
            pop.dismiss()
            if open_it:
                self.open_channel()

        join.bind(on_release=lambda *_: done(True))
        skip.bind(on_release=lambda *_: done(False))
        pop.open()

    # ----- saved secret (sirf is phone me, app ke private folder me) -----
    @property
    def _store(self):
        return os.path.join(self.user_data_dir, "secret.json")

    def _load_secret(self):
        try:
            with open(self._store) as fh:
                return json.load(fh).get("secret", "")
        except Exception:
            return ""

    def _save_secret(self, text):
        try:
            with open(self._store, "w") as fh:
                json.dump({"secret": text}, fh)
        except Exception:
            pass

    # ----- 2FA -----
    def start_totp(self, text, save=True):
        try:
            self.key = clean_secret(text)
            totp(self.key)
        except ValueError:
            self.key = None
            self.code_text = "------"
            self.status_text = "Invalid key (jaise JBSWY3DPEHPK3PXP)"
            return
        if save:
            self._save_secret(text.strip())
        self.status_text = "Code har 30 sec me badalta hai"
        self.tick(0)

    def clear_totp(self, field):
        self.key = None
        field.text = ""
        self.code_text = "------"
        self.seconds_left = 0
        self.status_text = "Key hata di gayi"
        self._save_secret("")

    def tick(self, _dt):
        if not self.key:
            return
        self.code_text = totp(self.key)
        self.seconds_left = TOTP_STEP - (time.time() % TOTP_STEP)

    def copy_code(self):
        if self.key:
            Clipboard.copy(totp(self.key))
            self.status_text = "Code copy ho gaya"

    # ----- Address -----
    def generate(self, country):
        self.address = make_address(country)
        box = self.root_widget.ids.fields
        box.clear_widgets()
        for label, value in self.address:
            btn = Button(text=f"{label}: {value}", halign="left", valign="middle")
            btn.bind(size=lambda w, s: setattr(w, "text_size", (s[0] - 20, s[1])))
            btn.bind(on_release=lambda w, v=value, l=label: self._copy(v, l))
            box.add_widget(btn)
        self.copy_text = "Kisi bhi line par tap karke copy karein"

    def _copy(self, value, label):
        Clipboard.copy(value)
        self.copy_text = f"{label} copy ho gaya"

    def copy_all(self):
        if self.address:
            Clipboard.copy("\n".join(f"{l}: {v}" for l, v in self.address))
            self.copy_text = "Poora address copy ho gaya"


if __name__ == "__main__":
    AuthAddressApp().run()
