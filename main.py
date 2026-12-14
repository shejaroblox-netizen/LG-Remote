"""LG Remote for Android (phones and tablets).

Same look, pages and behaviour as the Windows version: Remote, Apps, Touchpad,
Keyboard, TVs and Settings. The TV layer (tv.py) and discovery (discovery.py)
are the very same files as on Windows.

    Android:  build the APK (see README.md)
    Desktop preview:  python main.py          (or  python main.py --demo  with no TV)
"""

import json
import os
import queue
import re
import sys
import threading
import time

DEMO = "--demo" in sys.argv or bool(os.environ.get("LGREMOTE_DEMO"))
os.environ.setdefault("KIVY_NO_ARGS", "1")            # keep Kivy from parsing --demo

from kivy.app import App                                           # noqa: E402
from kivy.clock import Clock                                       # noqa: E402
from kivy.core.clipboard import Clipboard                          # noqa: E402
from kivy.core.window import Window                                # noqa: E402
from kivy.graphics import Color, Ellipse, Line, Point, Rectangle   # noqa: E402
from kivy.metrics import Metrics                                   # noqa: E402
from kivy.utils import platform                                    # noqa: E402
from kivy.uix.anchorlayout import AnchorLayout                     # noqa: E402
from kivy.uix.boxlayout import BoxLayout                           # noqa: E402
from kivy.uix.floatlayout import FloatLayout                       # noqa: E402
from kivy.uix.gridlayout import GridLayout                         # noqa: E402
from kivy.uix.scrollview import ScrollView                         # noqa: E402
from kivy.uix.textinput import TextInput                           # noqa: E402
from kivy.uix.widget import Widget                                 # noqa: E402

import discovery                                                   # noqa: E402
from tv import DemoTV, LGTV, TVError                               # noqa: E402
import widgets as W                                                # noqa: E402
from widgets import (C, S, Badge, Btn, Card, DPad, Icon, Lbl, NavItem, ScrollFrame,  # noqa: E402
                     Slider, Spin, StatusChip, TextField, Toggle, centered, draw_icon,
                     hrow, mix, rgba, section, u)

IP_RE = re.compile(r"^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$")


# ============================================================
# SETTINGS  (per-TV client keys + preferences)
# ============================================================

class Settings:
    DEFAULTS = {"auto_connect": True, "pointer_speed": 1.5, "last_ip": "", "tvs": {}}

    def __init__(self, path):
        self.path = path
        self.data = json.loads(json.dumps(self.DEFAULTS))
        self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                raw = json.load(f)
        except FileNotFoundError:
            return
        except Exception as exc:
            print("[SETTINGS]", type(exc).__name__, exc)
            return
        for key in self.DEFAULTS:
            if key in raw:
                self.data[key] = raw[key]

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2)
            os.replace(tmp, self.path)
        except Exception as exc:
            print("[SETTINGS SAVE]", type(exc).__name__, exc)

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        self.data[key] = value

    def key_for(self, ip):
        entry = self.data["tvs"].get(ip)
        return entry.get("client_key", "") if entry else ""

    def manifest_for(self, ip):
        entry = self.data["tvs"].get(ip)
        return entry.get("manifest", "") if entry else ""

    def remember(self, ip, name, key, model="", manifest=""):
        self.data["tvs"][ip] = {"name": name, "model": model, "client_key": key,
                                "manifest": manifest}
        self.data["last_ip"] = ip
        self.save()

    def forget(self, ip):
        self.data["tvs"].pop(ip, None)
        if self.data["last_ip"] == ip:
            self.data["last_ip"] = ""
        self.save()

    def forget_all(self):
        self.data["tvs"] = {}
        self.data["last_ip"] = ""
        self.save()


class CommandWorker:
    """Runs TV commands one at a time, in order, off the UI thread."""

    def __init__(self, app):
        self.app = app
        self.q = queue.Queue()
        threading.Thread(target=self._run, daemon=True).start()

    def submit(self, label, fn, droppable=False):
        if droppable and self.q.qsize() > 2:          # held-down buttons: don't pile up
            return
        self.q.put((label, fn))

    def _run(self):
        while True:
            label, fn = self.q.get()
            tv = self.app.tv
            if tv is None:
                self.app.post(self.app.not_connected_hint)
                continue
            try:
                fn(tv)
            except Exception as exc:
                self.app.post(self.app.command_failed, label, exc)


# ============================================================
# SMALL HELPERS
# ============================================================

APP_COLORS = ["#F87171", "#FBBF24", "#34D399", "#60A5FA", "#A78BFA", "#F472B6",
              "#22D3EE", "#FB923C"]


def app_color(title):
    return APP_COLORS[sum(map(ord, title)) % len(APP_COLORS)]


QUICK_LAUNCH = [
    ("YouTube", ["youtube.leanback.v4"], "#FF4343"),
    ("Netflix", ["netflix"], "#E50914"),
    ("Prime Video", ["amazon"], "#1FA7E1"),
    ("Disney+", ["com.disney.disneyplus-prod"], "#4B6BFF"),
    ("Live TV", ["com.webos.app.livetv"], C["green"]),
    ("Browser", ["com.webos.app.browser"], C["blue"]),
    ("HDMI 1", ["com.webos.app.hdmi1"], C["amber"]),
    ("HDMI 2", ["com.webos.app.hdmi2"], C["amber"]),
]


def paint_bg(widget, color):
    with widget.canvas.before:
        Color(*rgba(color))
        rect = Rectangle(pos=widget.pos, size=widget.size)
    widget.bind(pos=lambda w, p: setattr(rect, "pos", p),
                size=lambda w, s: setattr(rect, "size", s))


def gap(h):
    return Widget(size_hint_y=None, height=u(h))


def vbox(**kw):
    box = BoxLayout(orientation="vertical", size_hint_y=None, **kw)
    box.bind(minimum_height=box.setter("height"))
    return box


def circle_icon(name, color, fill, size=48, icon_size=11):
    w = Widget(size_hint=(None, None), size=(u(size), u(size)), pos_hint={"center_y": .5})

    def redraw(*_):
        w.canvas.clear()
        with w.canvas:
            Color(*rgba(fill))
            Ellipse(pos=w.pos, size=w.size)
            draw_icon(name, w.center_x, w.center_y, u(icon_size), color, 2)
    w.bind(pos=redraw, size=redraw)
    redraw()
    return w


def vcenter(widget):
    box = AnchorLayout(anchor_y="center", size_hint_x=None, width=widget.width)
    box.add_widget(widget)
    return box


# ============================================================
# PAGE: REMOTE
# ============================================================

class RemotePage:
    KEYS = {273: "up", 274: "down", 276: "left", 275: "right", 13: "ok", 271: "ok",
            8: "back", 109: "mute", 104: "home", 43: "volume_up", 61: "volume_up",
            45: "volume_down", 280: "channel_up", 281: "channel_down"}

    def __init__(self, app, portrait):
        self.app = app
        card = Card(radius=32, pad=(24, 20), width=472)
        top = BoxLayout(size_hint_y=None, height=u(46))
        top.add_widget(Btn(icon="power", width=46, height=46, variant="danger", icon_size=10,
                           command=app.power_off))
        top.add_widget(Widget())
        self.name_lbl = Lbl("", 9, True, C["muted"], pos_hint={"center_y": .5})
        top.add_widget(self.name_lbl)
        top.add_widget(Widget())
        top.add_widget(Btn(icon="info", width=46, height=46, icon_size=9,
                           command=lambda: app.send("info")))
        card.add_widget(top)
        card.add_widget(gap(14))

        mid = BoxLayout(size_hint_y=None, height=u(244))
        mid.add_widget(vcenter(self._rocker(
            "VOL", lambda: app.send("volume_up", droppable=True),
            lambda: app.send("volume_down", droppable=True), "mute", lambda: app.send("mute"))))
        mid.add_widget(Widget())
        self.dpad = DPad(244, command=lambda z: app.send(z, droppable=(z != "ok")))
        mid.add_widget(vcenter(self.dpad))
        mid.add_widget(Widget())
        mid.add_widget(vcenter(self._rocker(
            "CH", lambda: app.send("channel_up", droppable=True),
            lambda: app.send("channel_down", droppable=True), None, None)))
        card.add_widget(mid)
        card.add_widget(gap(14))

        card.add_widget(hrow([Btn(t, icon=i, width=94, height=40, size=9, icon_size=8,
                                  command=lambda c=c: app.send(c))
                              for t, i, c in (("Back", "back", "back"), ("Home", "home", "home"),
                                              ("Menu", "menu", "menu"), ("Exit", "close", "exit"))],
                             40, 8))
        card.add_widget(gap(12))
        card.add_widget(hrow([Btn(icon=i, width=64, height=38, radius=14, icon_size=8,
                                  variant="accent" if i == "play" else "default",
                                  command=lambda c=c: app.send(c))
                              for i, c in (("rewind", "rewind"), ("play", "play"), ("pause", "pause"),
                                           ("stop", "stop"), ("forward", "fastforward"))], 38, 8))
        card.add_widget(gap(12))
        card.add_widget(hrow([Btn(width=62, height=14, radius=7, variant="solid", fill=col,
                                  command=lambda c=name: app.send(c))
                              for name, col in (("red", "#EF4444"), ("green", "#22C55E"),
                                                ("yellow", "#EAB308"), ("blue", "#3B82F6"))],
                             14, 10))
        card.add_widget(gap(2))

        quick = Card(radius=22, pad=(18, 16), width=320)
        quick.add_widget(section("Quick launch"))
        quick.add_widget(gap(10))
        grid = GridLayout(cols=2, spacing=u(6), size_hint_y=None, row_default_height=u(40),
                          row_force_default=True)
        grid.bind(minimum_height=grid.setter("height"))
        for name, ids, col in QUICK_LAUNCH:
            grid.add_widget(Btn(name, dot=col, width=None, height=40, radius=13, size=9,
                                align="left", padx=14,
                                command=lambda n=name, a=ids: app.launch(a, n)))
        quick.add_widget(grid)

        keys = Card(radius=22, pad=(18, 16), width=320)
        keys.add_widget(section("Numbers"))
        keys.add_widget(gap(10))
        grid = GridLayout(cols=3, spacing=u(6), size_hint_y=None, row_default_height=u(38),
                          row_force_default=True)
        grid.bind(minimum_height=grid.setter("height"))
        for ch in ["1", "2", "3", "4", "5", "6", "7", "8", "9", "-", "0", "*"]:
            cmd = {"-": "dash", "*": "asterisk"}.get(ch, "num_" + ch)
            grid.add_widget(Btn(ch, width=None, height=38, radius=13, size=11,
                                command=lambda c=cmd: app.send(c)))
        keys.add_widget(grid)

        if portrait:                                     # phones: one scrolling column
            col = vbox(spacing=u(16), padding=[0, 0, 0, u(20)])
            for w in (card, quick, keys):
                col.add_widget(centered(w))
            self.frame = ScrollView(do_scroll_x=False, bar_width=u(3), scroll_timeout=70)
            self.frame.add_widget(col)
        else:                                            # tablets: remote on the left, extras right
            right = vbox(spacing=u(16), size_hint_x=None, width=u(320))
            right.add_widget(quick)
            right.add_widget(keys)
            both = BoxLayout(size_hint=(None, None), spacing=u(22), width=u(472 + 22 + 320))
            both.add_widget(card)
            both.add_widget(right)

            def sync(*_):
                both.height = max(card.height, right.height)
            card.bind(height=sync)
            right.bind(height=sync)
            sync()
            self.frame = AnchorLayout(anchor_x="center", anchor_y="top")
            self.frame.add_widget(both)

    def _rocker(self, name, up, down, mid_icon, mid_cmd):
        bg = C["raised"]
        card = Card(fill=bg, border=bg, radius=32, pad=(8, 10), width=78)
        card.add_widget(Lbl(name, 8, True, C["muted"], pos_hint={"center_x": .5}))
        card.add_widget(Btn(icon="plus", width=62, height=56, variant="ghost", repeat=True,
                            icon_size=11, bg=bg, command=up, pos_hint={"center_x": .5}))
        if mid_icon:
            card.add_widget(gap(2))
            card.add_widget(Btn(icon=mid_icon, width=62, height=36, variant="ghost", icon_size=9,
                                bg=bg, command=mid_cmd, pos_hint={"center_x": .5}))
            card.add_widget(gap(2))
        else:
            card.add_widget(gap(40))
        card.add_widget(Btn(icon="minus", width=62, height=56, variant="ghost", repeat=True,
                            icon_size=11, bg=bg, command=down, pos_hint={"center_x": .5}))
        return card

    def key(self, keycode):
        cmd = self.KEYS.get(keycode)
        if not cmd:
            return False
        if cmd in ("up", "down", "left", "right", "ok"):
            self.dpad.flash(cmd)
        self.app.send(cmd, droppable=cmd in ("up", "down", "left", "right"))
        return True

    def on_show(self):
        pass

    def on_state(self):
        a = self.app
        self.name_lbl.text = ((a.conn["name"] or a.conn["ip"]) if a.state == "connected"
                              else "No TV connected")


# ============================================================
# PAGE: APPS
# ============================================================

class AppsPage:
    def __init__(self, app, portrait):
        self.app = app
        self.cols = 2 if portrait else 3
        f = self.frame = BoxLayout(orientation="vertical")
        top = BoxLayout(size_hint_y=None, height=u(42), spacing=u(10))
        self.search = TextField("Search apps…", width=None, height=42, fill=C["raised"])
        self.search.size_hint_x = 1
        self.search.entry.bind(text=lambda *_: self.apply_filter())
        top.add_widget(self.search)
        top.add_widget(Btn("Reload", width=96, height=42, variant="outline", size=9, bg=C["bg"],
                           command=app.load_apps))
        self.count = Lbl("", 9, True, C["muted"], pos_hint={"center_y": .5})
        if not portrait:
            top.add_widget(self.count)
        f.add_widget(top)
        f.add_widget(gap(14))
        self.body = BoxLayout()
        f.add_widget(self.body)
        grid = GridLayout(cols=self.cols, spacing=u(10), size_hint_y=None,
                          row_default_height=u(48), row_force_default=True)
        self.scroll = ScrollFrame(inner=grid)
        self.message = Lbl("", 11, False, C["muted"], align="center", wrap=True)
        self.tiles = []
        self.set_message("Connect to a TV to see the apps installed on it.")

    def _show(self, widget):
        self.body.clear_widgets()
        self.body.add_widget(widget)

    def set_message(self, text):
        self.tiles = []
        self.scroll.inner.clear_widgets()
        self.count.text = ""
        self.message.text = text
        box = AnchorLayout(anchor_y="top", padding=[0, u(60), 0, 0])
        box.add_widget(self.message)
        self._show(box)

    def set_apps(self, apps):
        self.tiles = []
        for a in apps:
            self.tiles.append((a["title"], Btn(
                a["title"], dot=app_color(a["title"]), width=None, height=48, radius=14, size=10,
                align="left", padx=16, bg=C["bg"],
                command=lambda x=a: self.app.launch(x["id"], x["title"]))))
        self.apply_filter()

    def apply_filter(self):
        if not self.tiles:
            return
        query = self.search.get().strip().lower()
        shown = [t for title, t in self.tiles if query in title.lower()]
        self.count.text = "%d app%s" % (len(shown), "" if len(shown) == 1 else "s")
        if not shown:
            self.message.text = "No apps match “%s”." % self.search.get()
            box = AnchorLayout(anchor_y="top", padding=[0, u(60), 0, 0])
            box.add_widget(self.message)
            self._show(box)
            return
        self.scroll.inner.clear_widgets()
        for t in shown:
            self.scroll.inner.add_widget(t)
        self._show(self.scroll)

    def on_show(self):
        a = self.app
        if a.state == "connected" and a.apps is None and not a.apps_loading:
            a.load_apps()

    def on_state(self):
        a = self.app
        if a.state != "connected":
            self.set_message("Connect to a TV to see the apps installed on it.")
        elif a.apps is None and not a.apps_loading and a.page_name == "apps":
            a.load_apps()


# ============================================================
# PAGE: TOUCHPAD
# ============================================================

class Pad(Widget):
    """The touch surface: one finger steers, tap clicks, two fingers scroll / tap = back."""

    def __init__(self, app, **kw):
        super().__init__(**kw)
        self.app = app
        self.touches = {}
        self._multi = False
        self._multi_travel = 0.0
        self._multi_t0 = 0.0
        self._acc = 0.0
        self.l1 = Lbl("Drag your finger to steer the TV pointer", 12, True, C["sub"], align="center")
        self.l2 = Lbl("Tap = select      Two-finger drag = scroll      Two-finger tap = back",
                      10, False, C["muted"], align="center")
        self.add_widget(self.l1)
        self.add_widget(self.l2)
        self.bind(pos=self._draw, size=self._draw)

    def _draw(self, *_):
        self.canvas.before.clear()
        w, h = self.size
        self.l1.center = (self.center_x, self.center_y - u(14))
        self.l2.center = (self.center_x, self.center_y - u(40))
        if w < 50:
            return
        with self.canvas.before:
            Color(*rgba(mix(C["card"], C["border"], .75)))
            pts = []
            x = self.x + u(24)
            while x < self.right:
                y = self.y + u(24)
                while y < self.top:
                    pts += [x, y]
                    y += u(28)
                x += u(28)
            Point(points=pts, pointsize=max(1.0, u(1.2)))
            draw_icon("touchpad", self.center_x, self.center_y + u(34), u(22), C["muted"], 2)

    def _cursor(self):
        self.canvas.after.clear()
        with self.canvas.after:
            for t in self.touches.values():
                Color(*rgba(C["accent"]))
                Line(circle=(t["x"], t["y"], u(14)), width=u(2))
                Ellipse(pos=(t["x"] - u(3), t["y"] - u(3)), size=(u(6), u(6)))

    def on_touch_down(self, touch):
        if not self.collide_point(*touch.pos):
            return False
        touch.grab(self)
        now = time.time()
        self.touches[touch.uid] = {"x": touch.x, "y": touch.y, "travel": 0.0, "t0": now}
        if len(self.touches) >= 2:
            if not self._multi:
                self._multi_travel, self._multi_t0, self._acc = 0.0, now, 0.0
            self._multi = True
        self._cursor()
        return True

    def on_touch_move(self, touch):
        t = self.touches.get(touch.uid)
        if touch.grab_current is not self or t is None:
            return False
        dx, dy = touch.x - t["x"], touch.y - t["y"]
        t["x"], t["y"] = touch.x, touch.y
        t["travel"] += abs(dx) + abs(dy)
        if len(self.touches) >= 2:
            self._multi_travel += abs(dx) + abs(dy)
            self._acc += dy / len(self.touches)
            step = u(18)
            while abs(self._acc) >= step:
                sign = 1 if self._acc > 0 else -1
                self.app.scroll(3 * sign)
                self._acc -= sign * step
        elif not self._multi:
            speed = self.app.settings["pointer_speed"]
            k = speed / max(0.5, Metrics.density)       # same feel on every screen density
            self.app.pointer_move(dx * k, -dy * k)
        self._cursor()
        return True

    def on_touch_up(self, touch):
        t = self.touches.pop(touch.uid, None)
        if touch.grab_current is not self:
            return False
        touch.ungrab(self)
        now = time.time()
        if t is not None and not self._multi and t["travel"] < u(8) and now - t["t0"] < 0.45:
            self.app.click()
        if not self.touches:
            if self._multi and self._multi_travel < u(14) and now - self._multi_t0 < 0.45:
                self.app.send("back")
            self._multi = False
        self._cursor()
        return True


class TouchpadPage:
    def __init__(self, app, portrait):
        self.app = app
        f = self.frame = BoxLayout(orientation="vertical", spacing=u(14))
        self.card = Card(radius=26, pad=(6, 6), autosize=False)
        self.card.size_hint_y = 1
        self.pad = Pad(app)
        self.card.add_widget(self.pad)
        f.add_widget(self.card)

        bar = BoxLayout(size_hint_y=None, height=u(42), spacing=u(8))
        bar.add_widget(Btn("Back", icon="back", width=100, height=42, size=9, icon_size=8,
                           bg=C["bg"], command=lambda: app.send("back")))
        bar.add_widget(Btn("Click", variant="accent", width=100, height=42, size=10,
                           bg=C["bg"], command=app.click))
        bar.add_widget(Btn("Home", icon="home", width=100, height=42, size=9, icon_size=8,
                           bg=C["bg"], command=lambda: app.send("home")))
        bar.add_widget(Widget())
        if not portrait:
            bar.add_widget(Lbl("SPEED", 8, True, C["muted"], pos_hint={"center_y": .5}))
            self.slider = Slider(0.5, 3.0, app.settings["pointer_speed"], width=190,
                                 command=lambda v: app.settings.__setitem__("pointer_speed", round(v, 2)),
                                 on_release=app.settings.save, pos_hint={"center_y": .5})
            bar.add_widget(self.slider)
        f.add_widget(bar)
        if portrait:
            row = BoxLayout(size_hint_y=None, height=u(32), spacing=u(8))
            row.add_widget(Lbl("SPEED", 8, True, C["muted"], pos_hint={"center_y": .5}))
            self.slider = Slider(0.5, 3.0, app.settings["pointer_speed"], width=260,
                                 command=lambda v: app.settings.__setitem__("pointer_speed", round(v, 2)),
                                 on_release=app.settings.save, pos_hint={"center_y": .5})
            row.add_widget(self.slider)
            row.add_widget(Widget())
            f.add_widget(row)

    def on_show(self):
        pass

    def on_state(self):
        pass


# ============================================================
# PAGE: KEYBOARD
# ============================================================

class KeyboardPage:
    def __init__(self, app, portrait):
        self.app = app
        f = self.frame = ScrollView(do_scroll_x=False, bar_width=u(3))
        col = vbox(spacing=u(16), padding=[0, 0, 0, u(20)])
        f.add_widget(col)

        send = Card(radius=22, pad=(22, 18))
        send.add_widget(section("Send text to the TV"))
        send.add_widget(gap(4))
        send.add_widget(Lbl("Open a search box on the TV first so its on-screen keyboard appears.",
                            10, False, C["sub"], wrap=True))
        send.add_widget(gap(12))
        row = BoxLayout(size_hint_y=None, height=u(46), spacing=u(10))
        self.field = TextField("Type something…", width=None, height=46, on_submit=self._send,
                               font_size=12)
        self.field.size_hint_x = 1
        row.add_widget(self.field)
        row.add_widget(Btn("Send", icon="check", variant="accent", width=104, height=46,
                           icon_size=8, command=self._send))
        send.add_widget(row)
        send.add_widget(gap(12))
        send.add_widget(hrow([
            Btn("Enter", width=96, height=38, size=9, command=lambda: app.type_action("enter")),
            Btn("Backspace", width=110, height=38, size=9, command=lambda: app.type_action("delete", 1)),
            Btn("Clear field", width=104, height=38, size=9, variant="ghost",
                command=lambda: self.field.set(""))], 38, 8))
        col.add_widget(send)

        live = Card(radius=22, pad=(22, 18))
        top = BoxLayout(size_hint_y=None, height=u(48), spacing=u(10))
        left = BoxLayout(orientation="vertical")
        left.add_widget(section("Live typing"))
        left.add_widget(Lbl("Every key you type below goes straight to the TV.", 10, False,
                            C["sub"], wrap=True))
        top.add_widget(left)
        self.toggle = Toggle(False, command=app.set_keyboard_live, pos_hint={"center_y": .5})
        top.add_widget(vcenter(self.toggle))
        live.add_widget(top)
        self.live_holder = BoxLayout(orientation="vertical", size_hint_y=None, height=0)
        live.add_widget(self.live_holder)
        self.live_note = Lbl("", 10, True, C["accent"], wrap=True)
        live.add_widget(self.live_note)
        live.add_widget(gap(6))
        live.add_widget(Lbl("Enter  ·  Backspace  ·  works with any on-screen or Bluetooth keyboard",
                            9, False, C["muted"], wrap=True))
        col.add_widget(live)

        self._prev = ""
        self.live_input = TextField("Start typing…", width=None, height=46, font_size=12)
        self.live_input.size_hint_x = 1
        self.live_input.entry.bind(text=self._live_text)
        self.live_input.entry.bind(on_text_validate=self._live_enter)

    def _send(self):
        text = self.field.get()
        if text:
            self.app.type_action("type", text)
            self.field.set("")

    def set_live(self, on):
        self.toggle.set(on)
        self.live_holder.clear_widgets()
        if on:
            self._prev = ""
            self.live_input.set("")
            self.live_holder.height = u(58)
            self.live_holder.add_widget(gap(12))
            self.live_holder.add_widget(self.live_input)
            Clock.schedule_once(lambda dt: self.live_input.focus(), .1)
            self.live_note.text = "●  Typing is live. What you type is sent to the TV."
        else:
            self.live_holder.height = 0
            self.live_note.text = ""

    def _live_text(self, _w, text):
        prev = self._prev
        if text == prev or not self.app.keyboard_live:
            return
        if text.startswith(prev):
            self.app.type_action("type", text[len(prev):])
        elif prev.startswith(text):
            self.app.type_action("delete", len(prev) - len(text))
        else:
            self.app.type_action("delete", len(prev))
            self.app.type_action("type", text)
        self._prev = text
        if len(text) > 200:
            self._prev = ""
            self.live_input.set("")

    def _live_enter(self, *_):
        self.app.type_action("enter")
        Clock.schedule_once(lambda dt: self.live_input.focus(), .05)

    def on_show(self):
        pass

    def on_state(self):
        pass


# ============================================================
# PAGE: TVs (discovery + connect)
# ============================================================

class DevicesPage:
    def __init__(self, app, portrait):
        self.app = app
        self.portrait = portrait
        f = self.frame = BoxLayout(orientation="vertical")
        top = BoxLayout(size_hint_y=None, height=u(44), spacing=u(10))
        self.scan_btn = Btn("Scan network", icon="scan", variant="accent", width=160, height=44,
                            command=app.scan)
        top.add_widget(self.scan_btn)
        self.spinner = Spin(20, pos_hint={"center_y": .5})
        top.add_widget(self.spinner)
        self.status = Lbl("", 10, True, C["sub"], pos_hint={"center_y": .5})
        top.add_widget(self.status)
        top.add_widget(Widget())
        self.ip_field = TextField("Enter IP, e.g. 192.168.1.42", width=None if portrait else 250,
                                  height=44, on_submit=self._manual)
        manual = BoxLayout(size_hint_y=None, height=u(44), spacing=u(8))
        if not portrait:
            manual.size_hint_x, manual.width = None, u(358)
            top.add_widget(manual)
        else:
            self.ip_field.size_hint_x = 1
        manual.add_widget(self.ip_field)
        manual.add_widget(Btn("Connect", variant="outline", width=100, height=44, bg=C["bg"],
                              command=self._manual))
        f.add_widget(top)
        if portrait:
            f.add_widget(gap(10))
            f.add_widget(manual)
        f.add_widget(gap(18))
        self.scroll = ScrollFrame()
        self.holder = self.scroll.inner
        self.holder.spacing = u(10)
        f.add_widget(self.scroll)

    def _manual(self):
        ip = self.ip_field.get().strip()
        m = IP_RE.match(ip)
        if not m or any(int(g) > 255 for g in m.groups()):
            self.app.toast("Enter a valid IP address, like 192.168.1.42", "warn")
            return
        self.app.connect(ip)

    def on_scan_state(self):
        a = self.app
        if a.scanning:
            self.spinner.start()
            self.scan_btn.update_button(text="Scanning…", disabled=True)
            self.status.text = "Looking for LG TVs…" if self.portrait else \
                "Looking for LG TVs on your network…"
        else:
            self.spinner.stop()
            self.scan_btn.update_button(text="Scan network", disabled=False)
            n = len(a.discovered)
            self.status.text = ("Found %d TV%s" % (n, "" if n == 1 else "s")) if n else "No TVs found"
        self.refresh()

    def refresh(self):
        self.holder.clear_widgets()
        devices = self.app.known_devices()
        if not devices:
            self._empty()
            return
        for d in devices:
            self._row(d)

    def _empty(self):
        a = self.app
        card = Card(radius=22, pad=(28, 26))
        card.add_widget(centered(circle_icon("tv", C["muted"], C["raised"], 56, 14)))
        card.add_widget(gap(14))
        if a.scanning:
            card.add_widget(Lbl("Searching…", 14, True, align="center", wrap=True))
            card.add_widget(gap(2))
            card.add_widget(Lbl("TVs appear here the moment they answer.", 10, False, C["sub"],
                                align="center", wrap=True))
        else:
            card.add_widget(Lbl("No TVs found yet", 14, True, align="center", wrap=True))
            card.add_widget(gap(2))
            card.add_widget(Lbl("Tap Scan network, or enter the TV’s IP address above.", 10, False,
                                C["sub"], align="center", wrap=True))
            card.add_widget(gap(16))
            card.add_widget(Lbl(
                "•  Turn the TV on — TVs in standby often don’t answer.\n"
                "•  This device and the TV must be on the same Wi-Fi network.\n"
                "•  Check that mobile / LG Connect access is enabled in the TV’s network settings.\n"
                "•  The TV’s IP address is shown in its network settings.",
                10, False, C["muted"], wrap=True))
        self.holder.add_widget(card)

    def _row(self, d):
        a = self.app
        ip = d["ip"]
        is_conn = a.state == "connected" and a.conn["ip"] == ip
        is_busy = a.state == "connecting" and a.conn["ip"] == ip
        card = Card(radius=18, pad=(18, 14), orientation="horizontal", spacing=u(14),
                    border=mix(C["green"], C["card"], .6) if is_conn else None,
                    autosize=False)
        card.size_hint_y, card.height = None, u(76)
        card.add_widget(circle_icon("tv", C["green"] if is_conn else C["accent"],
                                    mix(C["accent"], C["card"], .86) if is_conn else C["raised"],
                                    48, 11))
        col = BoxLayout(orientation="vertical")
        name_row = BoxLayout(size_hint_y=None, height=u(26), spacing=u(8))
        name_row.add_widget(Lbl(d["name"], 12, True, pos_hint={"center_y": .5}))
        if is_conn:
            name_row.add_widget(Badge("CONNECTED", C["green"], pos_hint={"center_y": .5}))
        elif d.get("saved"):
            name_row.add_widget(Badge("PAIRED", C["blue"], pos_hint={"center_y": .5}))
        if not d.get("confirmed") and not self.portrait:
            name_row.add_widget(Badge("UNVERIFIED", C["amber"], pos_hint={"center_y": .5}))
        name_row.add_widget(Widget())
        col.add_widget(name_row)
        col.add_widget(Lbl(ip + ("   ·   " + d["model"] if d.get("model") else ""), 10, False,
                           C["sub"], wrap=True, size_hint_y=None))
        card.add_widget(col)
        if is_conn:
            btn = Btn("Disconnect", variant="outline", width=116, height=38, size=9, command=a.disconnect)
        elif is_busy:
            btn = Btn("Cancel", variant="outline", width=116, height=38, size=9, command=a.cancel_connect)
        else:
            btn = Btn("Connect", variant="accent", width=116, height=38, size=9,
                      disabled=a.state == "connecting",
                      command=lambda i=ip, n=d["name"]: a.connect(i, n))
        card.add_widget(vcenter(btn))
        self.holder.add_widget(card)

    def on_show(self):
        self.refresh()

    def on_state(self):
        self.refresh()


# ============================================================
# PAGE: SETTINGS
# ============================================================

class SettingsPage:
    def __init__(self, app, portrait):
        self.app = app
        f = self.frame = ScrollView(do_scroll_x=False, bar_width=u(3))
        col = vbox(spacing=u(16), padding=[0, 0, 0, u(20)])
        f.add_widget(col)

        start = Card(radius=22, pad=(22, 18))
        row = BoxLayout(size_hint_y=None, height=u(48), spacing=u(10))
        left = BoxLayout(orientation="vertical")
        left.add_widget(Lbl("Reconnect automatically", 12, True, wrap=True))
        left.add_widget(Lbl("Connect to the last TV when the app opens.", 10, False, C["sub"], wrap=True))
        row.add_widget(left)
        row.add_widget(vcenter(Toggle(app.settings["auto_connect"], command=self._auto)))
        start.add_widget(row)
        col.add_widget(start)

        self.saved = Card(radius=22, pad=(22, 18))
        col.add_widget(self.saved)

        about = Card(radius=22, pad=(22, 18))
        about.add_widget(section("About"))
        about.add_widget(gap(6))
        about.add_widget(Lbl("LG Remote controls LG webOS TVs over your local network.", 10, False,
                             C["sub"], wrap=True))
        about.add_widget(gap(6))
        about.add_widget(Lbl("Saved TVs & keys:  " + app.settings.path, 9, False, C["muted"], wrap=True))
        col.add_widget(about)
        self._fill_saved()

    def _auto(self, value):
        self.app.settings["auto_connect"] = bool(value)
        self.app.settings.save()

    def _fill_saved(self):
        b = self.saved
        b.clear_widgets()
        b.add_widget(section("Saved TVs"))
        b.add_widget(gap(8))
        tvs = self.app.settings["tvs"]
        if not tvs:
            b.add_widget(Lbl("No TVs saved yet. Connect to one and it will appear here.", 10, False,
                             C["sub"], wrap=True))
            return
        b.add_widget(Btn("Forget all TVs & start fresh", variant="danger", width=230, height=36,
                         size=9, command=self._forget_all))
        b.add_widget(gap(10))
        for ip, entry in tvs.items():
            row = BoxLayout(size_hint_y=None, height=u(46))
            c = BoxLayout(orientation="vertical")
            c.add_widget(Lbl(entry.get("name") or "LG TV", 11, True))
            c.add_widget(Lbl(ip, 9, False, C["muted"]))
            row.add_widget(c)
            row.add_widget(vcenter(Btn("Forget", variant="danger", width=90, height=34, size=9,
                                       command=lambda i=ip: self._forget(i))))
            b.add_widget(row)

    def _forget_all(self):
        self.app.forget_all()
        self._fill_saved()

    def _forget(self, ip):
        self.app.forget(ip)
        self._fill_saved()

    def on_show(self):
        self._fill_saved()

    def on_state(self):
        pass


# ============================================================
# ANDROID HELPERS
# ============================================================

def android_setup():
    """Keep the screen awake and allow multicast (SSDP) discovery on Wi-Fi."""
    try:
        from jnius import autoclass
        from android.runnable import run_on_ui_thread
    except Exception:
        return
    try:
        Activity = autoclass("org.kivy.android.PythonActivity").mActivity
        Context = autoclass("android.content.Context")
        wifi = Activity.getSystemService(Context.WIFI_SERVICE)
        lock = wifi.createMulticastLock("lgremote")
        lock.setReferenceCounted(False)
        lock.acquire()
        android_setup.lock = lock

        @run_on_ui_thread
        def keep_awake():
            LP = autoclass("android.view.WindowManager$LayoutParams")
            Activity.getWindow().addFlags(LP.FLAG_KEEP_SCREEN_ON)
        keep_awake()
    except Exception as exc:
        print("[ANDROID SETUP]", type(exc).__name__, exc)


# ============================================================
# APPLICATION
# ============================================================

class LGRemoteApp(App):
    title = "LG Remote"
    NAV = [("remote", "Remote", "remote"), ("apps", "Apps", "apps"),
           ("touchpad", "Touchpad", "touchpad"), ("keyboard", "Keyboard", "keyboard"),
           None,
           ("devices", "TVs", "tv"), ("settings", "Settings", "gear")]
    TITLES = {
        "remote": ("Remote", "Tap the buttons to control your TV."),
        "apps": ("Apps", "Everything installed on your TV."),
        "touchpad": ("Touchpad", "Use your finger as a TV pointer."),
        "keyboard": ("Keyboard", "Type on this device, see it on the TV."),
        "devices": ("TVs", "Find an LG TV on your network and connect to it."),
        "settings": ("Settings", "Preferences and saved TVs."),
    }

    # ------------------------------------------------------------ setup

    def build(self):
        if platform not in ("android", "ios"):
            Window.size = (1160, 800)                   # desktop preview: same as the Windows app
        Window.clearcolor = rgba(C["bg"])
        Window.softinput_mode = "below_target"          # keep layout still when the keyboard opens
        self.settings = Settings(os.path.join(self.user_data_dir,
                                              "settings_demo.json" if DEMO else "settings.json"))
        self.make_tv = DemoTV if DEMO else LGTV
        self.discover_fn = discovery.demo_discover if DEMO else discovery.discover
        self.tv = None
        self.state = "disconnected"                     # disconnected | connecting | connected
        self.conn = {"ip": "", "name": "", "prompt": False}
        self.lost_reason, self.lost_actions = "", []
        self._gen = 0
        self._expected_off = False
        self.discovered, self.scanning, self._scan_stop = {}, False, None
        self.apps, self.apps_loading = None, False
        self.page_name = None
        self.keyboard_live = False
        self.banner, self._banner_key = None, None
        self._toast, self._toast_ev = None, None
        self._last_fail = 0.0
        self._warned = set()
        self.last_error_details = ""
        self._ptr, self._ptr_lock, self._ptr_evt = [0.0, 0.0], threading.Lock(), threading.Event()
        self.worker = CommandWorker(self)
        self.portrait = None
        self._last_w = 0
        self._resize_ev = None

        self.root_float = FloatLayout()
        self._layout(rebuild=False)
        Window.bind(size=self._on_size, on_keyboard=self._on_back, on_key_down=self._on_key)
        threading.Thread(target=self._pointer_loop, daemon=True).start()
        Clock.schedule_interval(self._watch, 3)
        Clock.schedule_once(lambda dt: self.startup(), 0.2)
        return self.root_float

    def on_start(self):
        android_setup()

    def on_stop(self):
        self.close()

    def post(self, fn, *args):
        Clock.schedule_once(lambda dt: fn(*args), 0)

    # ------------------------------------------------------------ layout

    @staticmethod
    def _scale_for(w, h):
        portrait = h > w * 1.05
        k = (w / 540.0) if portrait else min(w / 1160.0, h / 800.0)
        return portrait, max(0.45, min(k, 3.0))

    def _on_size(self, *_):
        if self._resize_ev is not None:
            self._resize_ev.cancel()
        self._resize_ev = Clock.schedule_once(self._check_layout, 0.25)

    def _check_layout(self, *_):
        w, h = Window.size
        portrait, _k = self._scale_for(w, h)
        if portrait != self.portrait or abs(w - self._last_w) > self._last_w * 0.03:
            self._layout(rebuild=True)

    def _layout(self, rebuild):
        w, h = Window.size
        self.portrait, S.k = self._scale_for(w, h)
        self._last_w = w
        self.root_float.clear_widgets()
        self.banner, self._banner_key = None, None
        self._build_ui()
        self.root_float.add_widget(self.root_box)
        if rebuild:
            self.show_page(self.page_name or "remote")
            self.update_chip()
            if self.apps is not None:
                self.pages["apps"].set_apps(self.apps)
            self.pages["devices"].on_scan_state()
            if self.keyboard_live:
                self.pages["keyboard"].set_live(True)
        else:
            self.update_chip()

    @staticmethod
    def _side_label(text):
        row = BoxLayout(size_hint_y=None, height=u(14), padding=[u(14), 0])
        row.add_widget(Lbl(text, 8, True, C["muted"]))
        return row

    def _build_ui(self):
        p = self.portrait
        self.pages = {
            "remote": RemotePage(self, p), "apps": AppsPage(self, p),
            "touchpad": TouchpadPage(self, p), "keyboard": KeyboardPage(self, p),
            "devices": DevicesPage(self, p), "settings": SettingsPage(self, p),
        }
        root = self.root_box = BoxLayout(orientation="vertical" if p else "horizontal")
        paint_bg(root, C["bg"])
        self.nav_items = {}

        if not p:                                                     # ----- sidebar
            side = BoxLayout(orientation="vertical", size_hint_x=None, width=u(228),
                             padding=[u(12), u(28), u(12), u(16)], spacing=u(2))
            paint_bg(side, C["side"])
            brand = BoxLayout(size_hint_y=None, height=u(40), padding=[u(10), 0], spacing=u(12))
            logo = Widget(size_hint=(None, None), size=(u(40), u(40)))

            def draw_logo(*_):
                logo.canvas.clear()
                with logo.canvas:
                    Color(*rgba(C["accent"]))
                    from kivy.graphics import RoundedRectangle
                    RoundedRectangle(pos=logo.pos, size=logo.size, radius=[u(12)])
                    draw_icon("remote", logo.center_x, logo.center_y, u(12), C["on_accent"], 2)
            logo.bind(pos=draw_logo, size=draw_logo)
            draw_logo()
            brand.add_widget(logo)
            names = BoxLayout(orientation="vertical")
            names.add_widget(Lbl("LG Remote", 13, True))
            names.add_widget(Lbl("webOS control", 9, False, C["muted"]))
            brand.add_widget(names)
            side.add_widget(brand)
            side.add_widget(gap(26))
            for idx, item in enumerate(self.NAV):
                if idx == 0:
                    side.add_widget(self._side_label("CONTROL"))
                    side.add_widget(gap(6))
                if idx == 4:
                    side.add_widget(gap(10))
                    side.add_widget(self._side_label("MANAGE"))
                    side.add_widget(gap(6))
                if item is None:
                    continue
                key, text, icon = item
                nav = NavItem(icon, text, lambda k=key: self.show_page(k))
                self.nav_items[key] = nav
                side.add_widget(nav)
            side.add_widget(Widget())
            if DEMO:
                side.add_widget(Lbl("DEMO MODE", 8, True, C["amber"], pos_hint={"center_x": .5}))
            root.add_widget(side)

        main = BoxLayout(orientation="vertical", spacing=u(8),
                         padding=[u(16), u(14), u(16), u(8)] if p else [u(34), u(26), u(34), u(28)])
        top = BoxLayout(size_hint_y=None, height=u(52 if p else 60), spacing=u(10))
        titles = BoxLayout(orientation="vertical")
        self.title_lbl = Lbl("", 18 if p else 22, True)
        self.sub_lbl = Lbl("", 9 if p else 10, False, C["muted"])
        titles.add_widget(self.title_lbl)
        titles.add_widget(self.sub_lbl)
        top.add_widget(titles)
        self.chip = StatusChip(command=lambda: self.show_page("devices"))
        chip_box = AnchorLayout(anchor_y="center", anchor_x="right", size_hint_x=None,
                                width=u(210 if p else 300))
        chip_box.add_widget(self.chip)
        top.add_widget(chip_box)
        main.add_widget(top)
        self.banner_holder = vbox(spacing=u(6))
        main.add_widget(self.banner_holder)
        self.area = BoxLayout()
        main.add_widget(self.area)
        root.add_widget(main)

        if p:                                                         # ----- bottom tab bar
            bar = BoxLayout(size_hint_y=None, height=u(64), padding=[u(4), u(4)])
            paint_bg(bar, C["side"])
            for item in self.NAV:
                if item is None:
                    continue
                key, text, icon = item
                nav = NavItem(icon, text, lambda k=key: self.show_page(k), vertical=True)
                self.nav_items[key] = nav
                bar.add_widget(nav)
            root.add_widget(bar)

    # ------------------------------------------------------------ pages / status

    def show_page(self, name):
        if self.page_name == "keyboard" and name != "keyboard":
            self.set_keyboard_live(False)
        self.page_name = name
        self.area.clear_widgets()
        self.area.add_widget(self.pages[name].frame)
        for key, item in self.nav_items.items():
            item.set_active(key == name)
        title, sub = self.TITLES[name]
        self.title_lbl.text = title
        self.sub_lbl.text = sub
        self.pages[name].on_show()
        self.pages[name].on_state()
        self.update_banner()

    def update_chip(self):
        limit = 14 if self.portrait else 26
        if self.state == "connected":
            name = self.conn["name"] or "LG TV"
            if len(name) > limit:
                name = name[:limit - 1] + "…"
            text = name if self.portrait else "%s  ·  %s" % (name, self.conn["ip"])
            self.chip.set(text, C["green"])
        elif self.state == "connecting":
            self.chip.set("Approve on TV…" if self.conn["prompt"] else "Connecting…", C["amber"])
        else:
            self.chip.set("Not connected", C["red"])

    def set_state(self, state):
        self.state = state
        self.update_chip()
        for page in self.pages.values():
            page.on_state()
        self.update_banner()

    def update_banner(self):
        if self.state == "connecting":
            if self.conn["prompt"]:
                self._banner("Approve the connection on your TV — choose “Yes” / “Allow” with the TV remote.",
                             "info", [("Cancel", self.cancel_connect)])
            else:
                self._banner("Connecting to %s…" % (self.conn["name"] or self.conn["ip"]),
                             "info", [("Cancel", self.cancel_connect)])
        elif self.lost_reason and self.state == "disconnected":
            self._banner(self.lost_reason, "error", self.lost_actions)
        elif self.state == "disconnected" and self.page_name not in ("devices", "settings"):
            self._banner("No TV connected.", "warn", [("Find my TV", lambda: self.show_page("devices"))])
        else:
            self._banner(None)

    def _banner(self, text, kind="info", actions=()):
        key = (text, kind, tuple(a[0] for a in actions), self.portrait)
        if key == self._banner_key:
            return
        self._banner_key = key
        self.banner_holder.clear_widgets()
        self.banner = None
        if not text:
            return
        color = {"info": C["accent"], "warn": C["amber"], "error": C["red"]}[kind]
        fill = mix(color, C["bg"], .9)
        card = Card(fill=fill, border=mix(color, C["bg"], .62), radius=16, pad=(18, 10),
                    orientation="vertical" if self.portrait else "horizontal", spacing=u(8))
        line = BoxLayout(size_hint_y=None, spacing=u(12))
        dot = Widget(size_hint=(None, None), size=(u(14), u(14)), pos_hint={"center_y": .5})
        with dot.canvas:
            Color(*rgba(color))
            e = Ellipse(pos=dot.pos, size=dot.size)
        dot.bind(pos=lambda w, p: setattr(e, "pos", p))
        msg = Lbl(text, 10, True, C["text"], wrap=True, pos_hint={"center_y": .5})
        line.add_widget(dot)
        line.add_widget(msg)
        line.bind(minimum_height=line.setter("height"))
        if self.portrait:
            card.add_widget(line)
            if actions:
                card.add_widget(hrow([Btn(n, variant="solid", fill=color, fg=C["on_accent"], width=112,
                                          height=34, size=9, command=c) for n, c in actions], 34, 8))
        else:
            card.add_widget(line)
            for n, c in actions:
                card.add_widget(vcenter(Btn(n, variant="solid", fill=color, fg=C["on_accent"],
                                            width=116, height=34, size=9, command=c)))
        self.banner_holder.add_widget(card)
        self.banner = card

    def toast(self, text, kind="info"):
        if self._toast is not None:
            self.root_float.remove_widget(self._toast)
            self._toast = None
        if self._toast_ev is not None:
            self._toast_ev.cancel()
        color = {"ok": C["green"], "info": C["accent"], "warn": C["amber"],
                 "error": C["red"]}.get(kind, C["accent"])
        card = Card(fill=C["raised"], border=mix(color, C["raised"], .55), radius=16, pad=(18, 12),
                    orientation="horizontal", spacing=u(10), size_hint=(None, None),
                    pos_hint={"center_x": .5, "y": 0.1 if self.portrait else 0.04})
        card.add_widget(Lbl("●", 9, False, color, pos_hint={"center_y": .5}))
        card.add_widget(Lbl(text, 10, True, C["text"], pos_hint={"center_y": .5}))
        card.bind(minimum_width=card.setter("width"))
        self.root_float.add_widget(card)
        self._toast = card
        self._toast_ev = Clock.schedule_once(self._clear_toast, 3.0)

    def _clear_toast(self, *_):
        if self._toast is not None:
            self.root_float.remove_widget(self._toast)
            self._toast = None
        self._toast_ev = None

    # ------------------------------------------------------------ startup / discovery

    def startup(self):
        last = self.settings["last_ip"]
        if last and self.settings["auto_connect"]:
            self.show_page("remote")
            entry = self.settings["tvs"].get(last, {})
            self.connect(last, entry.get("name"))
        else:
            self.show_page("devices")
            if not self.settings["tvs"]:
                self.scan()

    def scan(self):
        if self.scanning:
            return
        self.scanning = True
        self.discovered = {}
        stop = self._scan_stop = threading.Event()
        self.pages["devices"].on_scan_state()

        def warn(msg):
            if "zeroconf" in msg.lower():                 # optional on Android; SSDP + probe cover it
                return
            if msg not in self._warned:
                self._warned.add(msg)
                self.post(self.toast, msg, "warn")

        def worker():
            try:
                self.discover_fn(on_found=lambda d: self.post(self._found, d), timeout=6.0,
                                 stop=stop, on_warn=warn)
            except Exception as exc:
                self.post(self.toast, "Scan failed: %s" % exc, "error")
            finally:
                self.post(self._scan_done)
        threading.Thread(target=worker, daemon=True).start()

    def _found(self, device):
        self.discovered[device["ip"]] = device
        self.pages["devices"].on_scan_state()

    def _scan_done(self):
        self.scanning = False
        self.pages["devices"].on_scan_state()

    def known_devices(self):
        """Saved TVs merged with the latest scan, keyed by IP."""
        out = {}
        for ip, e in self.settings["tvs"].items():
            out[ip] = {"ip": ip, "name": e.get("name") or "LG TV", "model": e.get("model", ""),
                       "saved": True, "confirmed": True}
        for ip, d in self.discovered.items():
            e = out.setdefault(ip, {"ip": ip, "name": d["name"], "model": "", "saved": False,
                                    "confirmed": d["confirmed"]})
            if d["name"] != discovery.GENERIC_NAME:
                e["name"] = d["name"]
            if d.get("model"):
                e["model"] = d["model"]
            e["confirmed"] = e["confirmed"] or d["confirmed"]

        def order(d):
            connected = self.state == "connected" and self.conn["ip"] == d["ip"]
            return (not connected, not d["saved"], not d["confirmed"],
                    tuple(int(p) for p in d["ip"].split(".")))
        return sorted(out.values(), key=order)

    # ------------------------------------------------------------ connection

    def connect(self, ip, name=None):
        if self.state == "connecting":
            self.toast("Already connecting — approve it on the TV or press Cancel.", "warn")
            return
        if self.tv is not None:
            self.disconnect(quiet=True)
        self._gen += 1
        gen = self._gen
        known = self.discovered.get(ip, {})
        name = name or known.get("name") or self.settings["tvs"].get(ip, {}).get("name") or "LG TV"
        if name == discovery.GENERIC_NAME:
            name = "LG TV"
        self.conn = {"ip": ip, "name": name, "prompt": False}
        self.lost_reason, self.lost_actions = "", []
        self._expected_off = False
        key = self.settings.key_for(ip)
        manifest = self.settings.manifest_for(ip)
        self.set_state("connecting")

        def work():
            tv = self.make_tv(ip, key, manifest)
            try:
                new_key = tv.connect(on_status=lambda s: self.post(self._conn_status, gen, s))
            except Exception as exc:
                try:
                    tv.disconnect()
                except Exception:
                    pass
                self.post(self._connect_failed, gen, ip, exc)
                return
            self.post(self._connected, gen, tv, new_key)
        threading.Thread(target=work, daemon=True).start()

    def _conn_status(self, gen, status):
        if gen == self._gen and self.state == "connecting" and status == "prompt":
            self.conn["prompt"] = True
            self.update_chip()
            self.update_banner()

    def _connected(self, gen, tv, key):
        if gen != self._gen:                              # cancelled while connecting
            threading.Thread(target=tv.disconnect, daemon=True).start()
            return
        self.tv = tv
        ip = self.conn["ip"]
        model = self.discovered.get(ip, {}).get("model", "")
        self.settings.remember(ip, self.conn["name"], key or "", model, getattr(tv, "manifest", ""))
        self.apps, self.apps_loading = None, False
        self.set_state("connected")
        if self.conn["prompt"]:
            self.toast("Paired with %s — it won’t ask for approval again" % self.conn["name"], "ok")
        else:
            self.toast("Connected to %s" % self.conn["name"], "ok")
        if self.page_name == "devices":
            self.show_page("remote")
        elif self.page_name == "apps":
            self.load_apps()

    def _connect_failed(self, gen, ip, exc):
        if gen != self._gen:
            return
        self.tv = None
        reason = str(exc) if isinstance(exc, TVError) else "Couldn't connect to %s (%s)." % (ip, exc)
        self.lost_reason = reason
        details = getattr(exc, "details", "") or "%s: %s" % (type(exc).__name__, exc)
        self.last_error_details = "LG Remote connection log\nTV: %s\n%s" % (ip, details)
        print("[CONNECT FAILED]", self.last_error_details)
        self.lost_actions = [("Try again", lambda: self.connect(ip, self.conn["name"])),
                             ("Copy details", self.copy_details),
                             ("Scan for TVs", self._scan_from_banner)]
        self.set_state("disconnected")

    def copy_details(self):
        Clipboard.copy(self.last_error_details)
        self.toast("Details copied — paste them in your message", "ok")

    def _scan_from_banner(self):
        self.lost_reason = ""
        self.show_page("devices")
        self.scan()

    def cancel_connect(self):
        self._gen += 1
        self.lost_reason = ""
        self.set_state("disconnected")

    def disconnect(self, quiet=False):
        self._gen += 1
        tv, self.tv = self.tv, None
        if tv is not None:
            threading.Thread(target=tv.disconnect, daemon=True).start()
        self.lost_reason = ""
        self.set_state("disconnected")
        if not quiet:
            self.toast("Disconnected", "info")

    def forget(self, ip):
        if self.conn["ip"] == ip and self.state != "disconnected":
            self.disconnect(quiet=True)
        self.settings.forget(ip)
        self.toast("Forgot that TV", "info")
        self.pages["devices"].refresh()

    def forget_all(self):
        if self.state != "disconnected":
            self.disconnect(quiet=True)
        self.settings.forget_all()
        self.toast("All saved TVs and keys cleared", "info")
        self.pages["devices"].refresh()

    def connection_lost(self, reason):
        if self.state != "connected":
            return
        tv, self.tv = self.tv, None
        if tv is not None:
            threading.Thread(target=tv.disconnect, daemon=True).start()
        ip, name = self.conn["ip"], self.conn["name"]
        self.lost_reason = reason
        self.lost_actions = [("Reconnect", lambda: self.connect(ip, name))]
        self.set_keyboard_live(False)
        self.set_state("disconnected")

    def _watch(self, *_):
        if self.state == "connected" and self.tv is not None and not self.tv.is_alive():
            self.connection_lost("The TV turned off." if self._expected_off
                                 else "Lost the connection to the TV.")

    # ------------------------------------------------------------ commands

    def send(self, name, *args, droppable=False):
        self.worker.submit(name, lambda tv: getattr(tv, name)(*args), droppable)

    def launch(self, app_ids, title):
        ids = [app_ids] if isinstance(app_ids, str) else app_ids
        self.worker.submit("Opening " + title, lambda tv: tv.launch_app(ids))
        if self.tv is not None:
            self.toast("Opening %s…" % title, "info")

    def power_off(self):
        if self.tv is None:
            return self.not_connected_hint()
        self._expected_off = True
        self.worker.submit("Power off", lambda tv: tv.power_off())
        self.toast("Turning the TV off…", "info")

    def click(self):
        self.worker.submit("click", lambda tv: tv.click())

    def scroll(self, dy):
        self.worker.submit("scroll", lambda tv: tv.scroll(0, dy), droppable=True)

    def type_action(self, action, value=None):
        def run(tv):
            if action == "type":
                tv.type_text(value)
            elif action == "enter":
                tv.enter_text()
            elif action == "delete":
                tv.delete_text(value or 1)
        self.worker.submit("Typing", run)

    def not_connected_hint(self):
        now = time.time()
        if now - self._last_fail > 2.0:
            self._last_fail = now
            self.toast("Not connected — open the TVs tab to connect.", "warn")

    def command_failed(self, label_text, exc):
        if self.tv is not None and not self.tv.is_alive():
            self.connection_lost("Lost the connection to the TV.")
            return
        if label_text == "Power off":
            self._expected_off = False
        now = time.time()
        if now - self._last_fail < 1.5:
            return
        self._last_fail = now
        msg = str(exc) if isinstance(exc, TVError) else "%s didn’t work on this TV." % label_text
        self.toast(msg, "error")

    # ---- pointer (coalesced so the UI thread never blocks on the network)
    def pointer_move(self, dx, dy):
        with self._ptr_lock:
            self._ptr[0] += dx
            self._ptr[1] += dy
        self._ptr_evt.set()

    def _pointer_loop(self):
        while True:
            self._ptr_evt.wait()
            time.sleep(0.012)
            with self._ptr_lock:
                dx, dy = self._ptr
                ix, iy = int(round(dx)), int(round(dy))
                self._ptr = [dx - ix, dy - iy]               # keep the sub-pixel remainder
                self._ptr_evt.clear()
            tv = self.tv
            if tv is not None and (ix or iy):
                try:
                    tv.move_pointer(ix, iy)
                except Exception as exc:
                    print("[POINTER]", type(exc).__name__, exc)

    # ---- apps
    def load_apps(self):
        tv = self.tv
        if tv is None or self.apps_loading:
            return
        self.apps_loading = True
        self.pages["apps"].set_message("Loading apps…")

        def work():
            try:
                apps = tv.get_apps()
            except Exception as exc:
                self.post(self._apps_failed, exc)
                return
            self.post(self._apps_loaded, apps)
        threading.Thread(target=work, daemon=True).start()

    def _apps_loaded(self, apps):
        self.apps_loading = False
        self.apps = apps
        self.pages["apps"].set_apps(apps)

    def _apps_failed(self, exc):
        self.apps_loading = False
        self.apps = None
        self.pages["apps"].set_message("Couldn’t load the app list (%s). Press Reload to retry." % exc)

    # ---- keyboard
    def set_keyboard_live(self, on):
        on = bool(on)
        if on and self.tv is None:
            self.toast("Connect to a TV first.", "warn")
            on = False
        self.keyboard_live = on
        self.pages["keyboard"].set_live(on)

    # ------------------------------------------------------------ input events

    def _on_back(self, window, key, *args):
        """Android Back button: return to the Remote page; exit from there."""
        if key == 27:
            if self.page_name != "remote":
                self.show_page("remote")
                return True
            return False
        return False

    def _on_key(self, window, keycode, scancode, text, modifiers):
        """Hardware / Bluetooth keyboard: arrows, Enter, +/- on the Remote page."""
        if self.page_name != "remote":
            return False
        return self.pages["remote"].key(keycode)

    def close(self):
        self._gen += 1
        tv, self.tv = self.tv, None
        if tv is not None:
            try:
                tv.disconnect()
            except Exception:
                pass


if __name__ == "__main__":
    LGRemoteApp().run()
