"""Visual toolkit for LG Remote (Android / Kivy).

Same palette, vector icons and widgets as the Windows version's ui.py.
Everything is drawn with Kivy canvas instructions, so no icon fonts are needed
and it looks identical on every Android device.

Sizes are written in the Windows "design pixels" and multiplied by S.k
(the global scale, set by the app from the screen size) through u() / fs().
"""

import math

from kivy.clock import Clock
from kivy.graphics import Color, Ellipse, Line, Mesh, Point, Rectangle, RoundedRectangle
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget
from kivy.utils import get_color_from_hex

# ============================================================
# PALETTE (identical to the Windows app)
# ============================================================

C = {
    "bg": "#0A0C11", "side": "#0E1117", "card": "#141821", "raised": "#1C2230",
    "hover": "#252D3E", "press": "#2D374B", "border": "#232A3A", "text": "#E8ECF4",
    "sub": "#A6AEC1", "muted": "#6B7489", "accent": "#22D3EE", "accent_hi": "#67E8F9",
    "accent_lo": "#0E7490", "on_accent": "#04222A", "green": "#34D399", "red": "#F87171",
    "amber": "#FBBF24", "blue": "#60A5FA",
}


class S:
    k = 1.0                      # global UI scale


def u(v):
    """Design pixels -> screen pixels."""
    return v * S.k


def fs(pt):
    """Tk point size -> Kivy font size in pixels."""
    return pt * 4.0 / 3.0 * S.k


def rgba(h, a=1.0):
    c = get_color_from_hex(h)
    return (c[0], c[1], c[2], a)


def mix(a, b, t):
    """Blend colour a towards b by t (0..1); hex in, hex out."""
    ra, rb = get_color_from_hex(a), get_color_from_hex(b)
    return "#%02x%02x%02x" % tuple(round((ra[i] + (rb[i] - ra[i]) * t) * 255) for i in range(3))


# ============================================================
# VECTOR ICONS  (same shapes as the Windows draw_icon)
# ============================================================

def draw_icon(name, cx, cy, s, color, w=2):
    """Draw an icon centred on (cx, cy); s is the half-size in screen pixels.
    Call inside `with widget.canvas:`. Shape maths is written y-down, like Tk."""
    Color(*rgba(color))
    lw = max(1.0, u(w))

    def X(v):
        return cx + v

    def Y(v):
        return cy - v

    def line(*p):
        pts = []
        for i in range(0, len(p), 2):
            pts += [X(p[i]), Y(p[i + 1])]
        Line(points=pts, width=lw, cap="round", joint="round")

    def poly(*p):
        pts = list(zip(p[0::2], p[1::2]))
        mx = sum(a for a, _ in pts) / len(pts)
        my = sum(b for _, b in pts) / len(pts)
        verts = []
        for a, b in [(mx, my)] + pts + [pts[0]]:
            verts += [X(a), Y(b), 0, 0]
        Mesh(vertices=verts, indices=list(range(len(verts) // 4)), mode="triangle_fan")

    def ring(x, y, r):
        Line(circle=(X(x), Y(y), r), width=lw)

    def dot(x, y, r):
        r = u(r)
        Ellipse(pos=(X(x) - r, Y(y) - r), size=(2 * r, 2 * r))

    def box(x1, y1, x2, y2, r):
        Line(rounded_rectangle=(X(x1), Y(y2), x2 - x1, y2 - y1, r), width=lw)

    def arc(x1, y1, x2, y2, start, extent):       # Tk angles: counter-clockwise from 3 o'clock
        Line(ellipse=(X(x1), Y(y2), x2 - x1, y2 - y1, 90 - start - extent, 90 - start),
             width=lw, cap="round")

    def rect(x1, y1, x2, y2):
        Rectangle(pos=(X(x1), Y(y2)), size=(x2 - x1, y2 - y1))

    def speaker(ox):
        poly(ox - s, -s * .35, ox - s * .45, -s * .35, ox + s * .25, -s * .9,
             ox + s * .25, s * .9, ox - s * .45, s * .35, ox - s, s * .35)

    if name == "power":
        arc(-s, -s + 1, s, s + 1, 125, 290)
        line(0, -s - 1, 0, -1)
    elif name == "home":
        line(-s, 0, 0, -s, s, 0)
        line(-s * .65, -s * .3, -s * .65, s * .9, s * .65, s * .9, s * .65, -s * .3)
    elif name == "back":
        line(s, 0, -s, 0)
        line(-s * .25, -s * .8, -s, 0, -s * .25, s * .8)
    elif name == "menu":
        for dy in (-.6, 0, .6):
            line(-s, s * dy, s, s * dy)
    elif name == "info":
        ring(0, 0, s)
        dot(0, -s * .45, 1.3)
        line(0, -s * .05, 0, s * .5)
    elif name == "close":
        line(-s * .7, -s * .7, s * .7, s * .7)
        line(-s * .7, s * .7, s * .7, -s * .7)
    elif name == "plus":
        line(-s * .8, 0, s * .8, 0)
        line(0, -s * .8, 0, s * .8)
    elif name == "minus":
        line(-s * .8, 0, s * .8, 0)
    elif name == "mute":
        speaker(-s * .3)
        line(s * .35, -s * .45, s * 1.0, s * .45)
        line(s * .35, s * .45, s * 1.0, -s * .45)
    elif name == "volume":
        speaker(-s * .35)
        arc(-s * .2, -s * .55, s * .9, s * .55, -50, 100)
    elif name in ("chev_up", "chev_down", "chev_left", "chev_right"):
        k = s * .55
        if name == "chev_up":
            line(-s * .8, k * .5, 0, -k, s * .8, k * .5)
        elif name == "chev_down":
            line(-s * .8, -k * .5, 0, k, s * .8, -k * .5)
        elif name == "chev_left":
            line(k * .5, -s * .8, -k, 0, k * .5, s * .8)
        else:
            line(-k * .5, -s * .8, k, 0, -k * .5, s * .8)
    elif name == "play":
        poly(-s * .55, -s * .8, s * .8, 0, -s * .55, s * .8)
    elif name == "pause":
        rect(-s * .7, -s * .8, -s * .15, s * .8)
        rect(s * .15, -s * .8, s * .7, s * .8)
    elif name == "stop":
        rect(-s * .7, -s * .7, s * .7, s * .7)
    elif name == "rewind":
        poly(-s * .05, -s * .7, -s * .95, 0, -s * .05, s * .7)
        poly(s * .95, -s * .7, s * .05, 0, s * .95, s * .7)
    elif name == "forward":
        poly(s * .05, -s * .7, s * .95, 0, s * .05, s * .7)
        poly(-s * .95, -s * .7, -s * .05, 0, -s * .95, s * .7)
    elif name == "scan":
        cy2 = s * .75
        dot(0, cy2, 1.8)
        for k in (.6, 1.1, 1.6):
            arc(-s * k, cy2 - s * k, s * k, cy2 + s * k, 45, 90)
    elif name == "tv":
        box(-s, -s * .8, s, s * .5, u(3))
        line(-s * .5, s * .9, s * .5, s * .9)
        line(0, s * .5, 0, s * .9)
    elif name == "remote":
        box(-s * .55, -s, s * .55, s, u(5))
        ring(0, -s * .45, s * .2)
        dot(0, s * .15, 1.2)
        dot(0, s * .55, 1.2)
    elif name == "touchpad":
        box(-s, -s * .8, s, s * .8, u(4))
        line(-s * .3, s * .45, s * .3, s * .45)
    elif name == "keyboard":
        box(-s, -s * .6, s, s * .6, u(3))
        for dx in (-.6, -.2, .2, .6):
            dot(s * dx, -s * .2, 1.1)
        line(-s * .5, s * .25, s * .5, s * .25)
    elif name == "apps":
        for dx in (-1, 1):
            for dy in (-1, 1):
                x, y = dx * s * .5, dy * s * .5
                box(x - s * .35, y - s * .35, x + s * .35, y + s * .35, u(2))
    elif name == "gear":
        ring(0, 0, s * .6)
        for i in range(8):
            a = math.radians(i * 45)
            Line(points=[X(math.cos(a) * s * .75), Y(math.sin(a) * s * .75),
                         X(math.cos(a) * s * 1.05), Y(math.sin(a) * s * 1.05)],
                 width=lw + 1, cap="round")
    elif name == "search":
        ring(-s * .2, -s * .2, s * .65)
        line(s * .3, s * .3, s * .95, s * .95)
    elif name == "check":
        line(-s * .8, 0, -s * .2, s * .65, s * .85, -s * .6)
    elif name == "keypad":
        for dx in (-.6, 0, .6):
            for dy in (-.6, 0, .6):
                dot(s * dx, s * dy, 1.3)


class Icon(Widget):
    def __init__(self, name, size=9, color=None, w=2, **kw):
        side = u(size * 2 + 4)
        super().__init__(size_hint=(None, None), size=(side, side), **kw)
        self.name, self.color, self.size_half, self.w = name, color or C["text"], u(size), w
        self.bind(pos=self.redraw, size=self.redraw)
        self.redraw()

    def set(self, name=None, color=None):
        if name:
            self.name = name
        if color:
            self.color = color
        self.redraw()

    def redraw(self, *_):
        self.canvas.clear()
        with self.canvas:
            draw_icon(self.name, self.center_x, self.center_y, self.size_half, self.color, self.w)


# ============================================================
# LABELS
# ============================================================

class Lbl(Label):
    """Text label. Auto-sizes to its text, or wraps to the width it is given (wrap=True)."""

    def __init__(self, text="", pt=10, bold=False, color=None, wrap=False, align="left", **kw):
        super().__init__(text=text, font_size=fs(pt), bold=bold, color=rgba(color or C["text"]),
                         halign=align, valign="middle", **kw)
        if wrap:
            if "size_hint" not in kw:
                self.size_hint = (1, None)
            self.bind(width=lambda *_: setattr(self, "text_size", (self.width, None)))
            self.bind(texture_size=lambda *_: setattr(self, "height", self.texture_size[1]))
        else:
            if "size_hint" not in kw:
                self.size_hint = (None, None)
            self.bind(texture_size=lambda *_: setattr(self, "size", self.texture_size))


def section(text):
    return Lbl(text.upper(), 8, True, C["muted"])


# ============================================================
# SURFACES
# ============================================================

class SurfaceMixin:
    """Rounded fill + 1px border drawn behind the widget."""

    def init_surface(self, fill, border=None, radius=16):
        self._radius = radius
        with self.canvas.before:
            self._bc = Color(*rgba(border or fill))
            self._br = RoundedRectangle()
            self._fc = Color(*rgba(fill))
            self._fr = RoundedRectangle()
        self.bind(pos=self._upd_surface, size=self._upd_surface)
        self._upd_surface()

    def set_surface(self, fill, border=None):
        self._fc.rgba = rgba(fill)
        self._bc.rgba = rgba(border or fill)

    def _upd_surface(self, *_):
        r = max(0, min(u(self._radius), self.width / 2, self.height / 2))
        self._br.pos, self._br.size, self._br.radius = self.pos, self.size, [r]
        self._fr.pos = (self.x + 1, self.y + 1)
        self._fr.size = (max(0, self.width - 2), max(0, self.height - 2))
        self._fr.radius = [max(0, r - 1)]


class Card(SurfaceMixin, BoxLayout):
    """Rounded container. Children are added straight to it (it is its own body)."""

    def __init__(self, fill=None, border=None, radius=16, pad=(16, 14), width=None,
                 orientation="vertical", autosize=True, **kw):
        super().__init__(orientation=orientation,
                         padding=[u(pad[0]), u(pad[1]), u(pad[0]), u(pad[1])], **kw)
        self.init_surface(fill or C["card"], border or C["border"], radius)
        self.body = self
        if width:
            self.size_hint_x = None
            self.width = u(width)
        if autosize:
            self.size_hint_y = None
            self.bind(minimum_height=self.setter("height"))

    def set_border(self, color):
        self._bc.rgba = rgba(color)


def centered(widget, height=None):
    """Wrap a fixed-width widget so it sits in the middle of its row."""
    box = AnchorLayout(anchor_x="center", anchor_y="top", size_hint_y=None)
    box.add_widget(widget)
    if height:
        box.height = u(height)
    else:
        box.height = widget.height
        widget.bind(height=lambda *_: setattr(box, "height", widget.height))
    return box


def hrow(widgets, height, spacing=8, bg=None):
    """A centred horizontal row of fixed-size widgets."""
    row = BoxLayout(orientation="horizontal", size_hint=(None, None), spacing=u(spacing),
                    height=u(height))
    for w in widgets:
        row.add_widget(w)
    row.width = sum(w.width for w in widgets) + u(spacing) * (len(widgets) - 1)
    return centered(row, height)


# ============================================================
# BUTTON
# ============================================================

class Btn(ButtonBehavior, SurfaceMixin, BoxLayout):
    """Rounded button with vector icon, optional brand dot and hold-to-repeat.
    variant: default | accent | danger | ghost | outline | solid.  width=None stretches."""

    def __init__(self, text="", icon=None, command=None, width=120, height=40, radius=None,
                 variant="default", size=10, icon_size=9, fill=None, fg=None, repeat=False,
                 align="center", dot=None, bg=None, padx=14, disabled=False, **kw):
        super().__init__(orientation="horizontal", spacing=u(8),
                         padding=[u(padx), 0, u(padx), 0], size_hint=(None, None), **kw)
        self.height = u(height)
        if width:
            self.width = u(width)
        else:
            self.size_hint_x = 1
        self.text, self.icon, self.command = text, icon, command
        self.variant, self.size_pt, self.icon_size = variant, size, icon_size
        self.fill, self.fg, self.repeat, self.align = fill, fg, repeat, align
        self.dot, self.pbg = dot, bg or C["card"]
        self._job = None
        self.init_surface(C["raised"], None, radius if radius is not None else height / 2)
        self._content()
        self.disabled = disabled
        self.bind(state=self._on_state, disabled=lambda *_: self._paint())
        self._paint()

    # ---------- public ----------
    def update_button(self, text=None, icon=None, disabled=None, variant=None, dot=None, fill=None):
        if text is not None:
            self.text = text
        if icon is not None:
            self.icon = icon
        if variant is not None:
            self.variant = variant
        if dot is not None:
            self.dot = dot
        if fill is not None:
            self.fill = fill
        if disabled is not None:
            self.disabled = disabled
        self._content()
        self._paint()

    # ---------- drawing ----------
    def _colors(self):
        state = "disabled" if self.disabled else ("down" if self.state == "down" else "normal")
        v, pbg, border = self.variant, self.pbg, None
        if v == "accent":
            fills = {"normal": C["accent"], "down": mix(C["accent"], "#000000", .25)}
            fg = C["on_accent"]
        elif v == "danger":
            fills = {"normal": mix(C["red"], pbg, .86), "down": mix(C["red"], pbg, .55)}
            fg, border = C["red"], mix(C["red"], pbg, .62)
        elif v == "ghost":
            fills = {"normal": pbg, "down": C["hover"]}
            fg = C["text"] if state == "down" else C["sub"]
        elif v == "outline":
            fills = {"normal": pbg, "down": C["hover"]}
            fg = C["text"]
            border = C["muted"] if state == "down" else C["border"]
        elif v == "solid":
            base = self.fill or C["raised"]
            fills = {"normal": base, "down": mix(base, "#000000", .22)}
            fg = self.fg or "#FFFFFF"
        else:
            fills = {"normal": C["raised"], "down": C["press"]}
            fg, border = C["text"], mix(C["raised"], "#FFFFFF", .05)
        if self.fg and v != "solid":
            fg = self.fg
        if state == "disabled":
            return mix(fills["normal"], pbg, .5), C["muted"], border and mix(border, pbg, .5)
        return fills[state], fg, border

    def _paint(self, *_):
        fill, fg, border = self._colors()
        self.set_surface(fill, border)
        if getattr(self, "_icon", None) is not None:
            self._icon.set(color=fg)
        if getattr(self, "_lbl", None) is not None:
            self._lbl.color = rgba(fg)

    def _content(self):
        self.clear_widgets()
        self._icon = self._lbl = None
        mid = {"center_y": .5}
        if self.align == "center":
            self.add_widget(Widget())
        if self.dot:
            d = Widget(size_hint=(None, None), size=(u(8), u(8)), pos_hint=mid)
            with d.canvas:
                Color(*rgba(self.dot))
                e = Ellipse(pos=d.pos, size=d.size)
            d.bind(pos=lambda w, p: setattr(e, "pos", p))
            self.add_widget(d)
        if self.icon:
            self._icon = Icon(self.icon, self.icon_size, pos_hint=mid)
            self.add_widget(self._icon)
        if self.text:
            self._lbl = Lbl(self.text, self.size_pt, True, pos_hint=mid)
            self.add_widget(self._lbl)
        self.add_widget(Widget())

    # ---------- events ----------
    def _on_state(self, *_):
        self._paint()
        if self.repeat and self.state == "down":
            self._fire()
            self._job = Clock.schedule_once(self._tick, 0.38)
        elif self.state != "down":
            self._cancel()

    def _tick(self, *_):
        if self.state == "down":
            self._fire()
            self._job = Clock.schedule_once(self._tick, 0.11)

    def _cancel(self):
        if self._job is not None:
            self._job.cancel()
            self._job = None

    def on_release(self):
        if not self.repeat:
            self._fire()

    def _fire(self):
        if self.command:
            try:
                self.command()
            except Exception as exc:
                print("[BUTTON ERROR]", type(exc).__name__, exc)


# ============================================================
# D-PAD
# ============================================================

class DPad(Widget):
    """Circular navigation ring with a centre OK button."""

    def __init__(self, size=244, command=None, bg=None, **kw):
        side = u(size)
        super().__init__(size_hint=(None, None), size=(side, side), **kw)
        self.command, self.pbg = command, bg or C["card"]
        self.down = None
        self._job = None
        self._ok = Lbl("OK", 13, True, C["on_accent"], align="center")
        self.add_widget(self._ok)
        self.bind(pos=self._render, size=self._render)
        self._render()

    @property
    def R(self):
        return self.width / 2 - 3

    @property
    def r(self):
        return self.width * 0.205

    def flash(self, zone, ms=120):
        self.down = zone
        self._render()
        Clock.schedule_once(self._clear_down, ms / 1000.0)

    def _clear_down(self, *_):
        self.down = None
        self._render()

    def _zone(self, x, y):
        dx, dy = x - self.center_x, y - self.center_y
        d = math.hypot(dx, dy)
        if d <= self.r:
            return "ok"
        if d > self.R + u(6):
            return None
        a = math.degrees(math.atan2(dy, dx)) % 360
        if 45 <= a < 135:
            return "up"
        if 135 <= a < 225:
            return "left"
        if 225 <= a < 315:
            return "down"
        return "right"

    def _render(self, *_):
        cx, cy, R, r = self.center_x, self.center_y, self.R, self.r
        self._ok.center = (cx, cy)
        self.canvas.before.clear()
        with self.canvas.before:
            for name, (a0, a1) in {"up": (-45, 45), "right": (45, 135),
                                   "down": (135, 225), "left": (225, 315)}.items():
                Color(*rgba(C["press"] if self.down == name else C["raised"]))
                Ellipse(pos=(cx - R, cy - R), size=(2 * R, 2 * R), angle_start=a0, angle_end=a1)
            Color(*rgba(self.pbg))
            for ang in (45, 135, 225, 315):
                a = math.radians(ang)
                Line(points=[cx, cy, cx + math.cos(a) * (R + 3), cy + math.sin(a) * (R + 3)],
                     width=u(5))
            Color(*rgba(C["border"]))
            Line(circle=(cx, cy, R), width=1)
            g = r + u(5)
            Color(*rgba(self.pbg))
            Ellipse(pos=(cx - g, cy - g), size=(2 * g, 2 * g))
            Color(*rgba(mix(C["accent"], "#000000", .25) if self.down == "ok" else C["accent"]))
            Ellipse(pos=(cx - r, cy - r), size=(2 * r, 2 * r))
            rm = (R + r) / 2 + u(2)
            for name, (dx, dy) in {"up": (0, 1), "down": (0, -1), "left": (-1, 0),
                                   "right": (1, 0)}.items():
                draw_icon("chev_" + name, cx + dx * rm, cy + dy * rm, u(8),
                          C["text"] if self.down == name else C["sub"], 3)

    def on_touch_down(self, touch):
        if not self.collide_point(*touch.pos):
            return False
        z = self._zone(*touch.pos)
        if not z:
            return False
        touch.grab(self)
        self.down = z
        self._render()
        self._fire(z)
        if z != "ok":
            self._job = Clock.schedule_once(self._tick, 0.38)
        return True

    def on_touch_up(self, touch):
        if touch.grab_current is self:
            touch.ungrab(self)
            self.down = None
            if self._job is not None:
                self._job.cancel()
                self._job = None
            self._render()
            return True
        return False

    def _tick(self, *_):
        if self.down and self.down != "ok":
            self._fire(self.down)
            self._job = Clock.schedule_once(self._tick, 0.11)

    def _fire(self, zone):
        if self.command:
            try:
                self.command(zone)
            except Exception as exc:
                print("[DPAD ERROR]", type(exc).__name__, exc)


# ============================================================
# SMALL CONTROLS
# ============================================================

class Toggle(Widget):
    def __init__(self, value=False, command=None, **kw):
        super().__init__(size_hint=(None, None), size=(u(46), u(26)), **kw)
        self.value, self.command = bool(value), command
        self.bind(pos=self._render, size=self._render)
        self._render()

    def set(self, value):
        self.value = bool(value)
        self._render()

    def _render(self, *_):
        self.canvas.clear()
        h = self.height
        with self.canvas:
            Color(*rgba(C["accent"] if self.value else C["raised"]))
            RoundedRectangle(pos=self.pos, size=self.size, radius=[h / 2])
            Color(*rgba(C["on_accent"] if self.value else C["sub"]))
            k = h - u(8)
            x = self.right - u(4) - k if self.value else self.x + u(4)
            Ellipse(pos=(x, self.y + u(4)), size=(k, k))

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            self.value = not self.value
            self._render()
            if self.command:
                self.command(self.value)
            return True
        return False


class Slider(Widget):
    def __init__(self, from_=0.0, to=1.0, value=0.5, width=220, command=None, on_release=None, **kw):
        super().__init__(size_hint=(None, None), size=(u(width), u(28)), **kw)
        self.lo, self.hi, self.value = from_, to, value
        self.command, self.release_cb = command, on_release
        self.bind(pos=self._render, size=self._render)
        self._render()

    def _render(self, *_):
        self.canvas.clear()
        pad = u(10)
        span = max(1, self.width - 2 * pad)
        t = (self.value - self.lo) / (self.hi - self.lo)
        x = self.x + pad + span * t
        with self.canvas:
            Color(*rgba(C["raised"]))
            RoundedRectangle(pos=(self.x + pad, self.center_y - u(2)), size=(span, u(4)), radius=[u(2)])
            Color(*rgba(C["accent"]))
            RoundedRectangle(pos=(self.x + pad, self.center_y - u(2)), size=(x - self.x - pad, u(4)),
                             radius=[u(2)])
            Color(*rgba(C["accent_hi"]))
            Ellipse(pos=(x - u(9), self.center_y - u(9)), size=(u(18), u(18)))

    def _set_from_x(self, px):
        pad = u(10)
        t = min(1.0, max(0.0, (px - self.x - pad) / max(1, self.width - 2 * pad)))
        self.value = self.lo + (self.hi - self.lo) * t
        self._render()
        if self.command:
            self.command(self.value)

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            touch.grab(self)
            self._set_from_x(touch.x)
            return True
        return False

    def on_touch_move(self, touch):
        if touch.grab_current is self:
            self._set_from_x(touch.x)
            return True
        return False

    def on_touch_up(self, touch):
        if touch.grab_current is self:
            touch.ungrab(self)
            if self.release_cb:
                self.release_cb()
            return True
        return False


class Spin(Widget):
    def __init__(self, size=18, color=None, **kw):
        super().__init__(size_hint=(None, None), size=(u(size), u(size)), **kw)
        self.color, self.angle, self._ev = color or C["accent"], 0, None
        self.bind(pos=self._draw, size=self._draw)

    def start(self):
        if self._ev is None:
            self._ev = Clock.schedule_interval(self._tick, 1 / 30.0)

    def stop(self):
        if self._ev is not None:
            self._ev.cancel()
            self._ev = None
        self.canvas.clear()

    def _tick(self, *_):
        self.angle = (self.angle + 14) % 360
        self._draw()

    def _draw(self, *_):
        self.canvas.clear()
        if self._ev is None:
            return
        with self.canvas:
            Color(*rgba(self.color))
            Line(circle=(self.center_x, self.center_y, self.width / 2 - 2, self.angle, self.angle + 250),
                 width=u(2.4), cap="round")


class Badge(SurfaceMixin, BoxLayout):
    def __init__(self, text, color, bg=None, **kw):
        super().__init__(size_hint=(None, None), padding=[u(8), 0], height=u(20), **kw)
        self.init_surface(mix(color, bg or C["card"], .84), mix(color, bg or C["card"], .6), 10)
        self.add_widget(Lbl(text, 8, True, color, pos_hint={"center_y": .5}))
        self.bind(minimum_width=self.setter("width"))


class StatusChip(ButtonBehavior, SurfaceMixin, BoxLayout):
    def __init__(self, command=None, **kw):
        super().__init__(size_hint=(None, None), padding=[u(16), 0], spacing=u(9),
                         height=u(38), **kw)
        self.command = command
        self.init_surface(C["card"], C["border"], 19)
        self._dot = Widget(size_hint=(None, None), size=(u(9), u(9)), pos_hint={"center_y": .5})
        self._dc = None
        with self._dot.canvas:
            self._dc = Color(*rgba(C["red"]))
            self._de = Ellipse(pos=self._dot.pos, size=self._dot.size)
        self._dot.bind(pos=lambda w, p: setattr(self._de, "pos", p))
        self._lbl = Lbl("", 9, True, C["text"], pos_hint={"center_y": .5})
        self.add_widget(self._dot)
        self.add_widget(self._lbl)
        self.bind(minimum_width=self.setter("width"))

    def set(self, text, color):
        self._lbl.text = text
        self._dc.rgba = rgba(color)
        self.set_surface(mix(color, C["bg"], .9), mix(color, C["bg"], .62))

    def on_release(self):
        if self.command:
            self.command()


class NavItem(ButtonBehavior, SurfaceMixin, BoxLayout):
    """Sidebar entry (landscape) or bottom-bar tab (portrait)."""

    def __init__(self, icon, text, command, vertical=False, bg=None, **kw):
        super().__init__(orientation="vertical" if vertical else "horizontal",
                         spacing=u(3 if vertical else 14),
                         padding=[u(4), u(6)] if vertical else [u(16), 0], **kw)
        self.command, self.pbg, self.active = command, bg or C["side"], False
        if vertical:
            self.size_hint = (1, 1)
        else:
            self.size_hint_y, self.height = None, u(46)
        self.init_surface(self.pbg, None, 14)
        self._icon = Icon(icon, 9, C["sub"], pos_hint={"center_x": .5, "center_y": .5} if vertical
                          else {"center_y": .5})
        self._lbl = Lbl(text, 8 if vertical else 11, True, C["sub"],
                        pos_hint={"center_x": .5} if vertical else {"center_y": .5})
        if vertical:
            self.add_widget(self._icon)
            self.add_widget(self._lbl)
        else:
            self.add_widget(self._icon)
            self.add_widget(self._lbl)
            self.add_widget(Widget())
        self.bind(state=lambda *_: self._paint())

    def set_active(self, value):
        self.active = value
        self._paint()

    def _paint(self):
        if self.active:
            self.set_surface(mix(C["accent"], self.pbg, .88))
            col = C["accent"]
        else:
            self.set_surface(C["hover"] if self.state == "down" else self.pbg)
            col = C["text"] if self.state == "down" else C["sub"]
        self._icon.set(color=col)
        self._lbl.color = rgba(col)

    def on_release(self):
        self.command()


class TextField(Card):
    def __init__(self, placeholder="", width=260, height=42, on_submit=None, font_size=10,
                 fill=None, **kw):
        super().__init__(fill=fill or C["raised"], border=C["border"], radius=14, pad=(0, 0),
                         autosize=False, **kw)
        if width:
            self.size_hint_x, self.width = None, u(width)
        self.size_hint_y, self.height = None, u(height)
        f = fs(font_size)
        self.entry = TextInput(
            multiline=False, hint_text=placeholder, font_size=f,
            background_color=(0, 0, 0, 0), background_normal="", background_active="",
            foreground_color=rgba(C["text"]), hint_text_color=rgba(C["muted"]),
            cursor_color=rgba(C["accent"]), selection_color=rgba(C["accent"], .35),
            padding=[u(16), max(0, (u(height) - f * 1.25) / 2)], write_tab=False)
        self.entry.bind(focus=lambda w, v: self.set_border(C["accent_lo"] if v else C["border"]))
        if on_submit:
            self.entry.bind(on_text_validate=lambda *_: on_submit())
        self.add_widget(self.entry)

    def get(self):
        return self.entry.text

    def set(self, text):
        self.entry.text = text

    def focus(self):
        self.entry.focus = True


class ScrollFrame(ScrollView):
    """Vertical scroller; add content to .inner (a BoxLayout, or pass your own layout)."""

    def __init__(self, inner=None, **kw):
        super().__init__(bar_width=u(4), bar_color=rgba(C["muted"], .6),
                         bar_inactive_color=rgba(C["muted"], .25), scroll_type=["bars", "content"],
                         do_scroll_x=False, **kw)
        self.inner = inner or BoxLayout(orientation="vertical", spacing=u(10))
        self.inner.size_hint_y = None
        self.inner.bind(minimum_height=self.inner.setter("height"))
        self.add_widget(self.inner)
