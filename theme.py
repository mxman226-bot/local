"""Nazzel look: the drop mark, the animated opening and the menu button."""
import math
import random

from kivy.animation import Animation
from kivy.clock import Clock
from kivy.graphics import Color, Ellipse, Line, Quad, Rectangle
from kivy.metrics import dp, sp
from kivy.properties import NumericProperty
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.label import Label
from kivy.uix.widget import Widget

NIGHT = (0.039, 0.063, 0.188, 1)
AMBER = (1, 0.722, 0.298, 1)
COBALT = (0.239, 0.357, 1, 1)
IVORY = (0.957, 0.945, 1, 1)


class Mark(Widget):
    """A ring that draws itself while an arrow drops into it, then breathes."""
    sweep = NumericProperty(0)
    drop = NumericProperty(1)
    glow = NumericProperty(0)
    spin = NumericProperty(0)

    def __init__(self, **kw):
        super().__init__(**kw)
        self.bind(pos=self.paint, size=self.paint, sweep=self.paint,
                  drop=self.paint, glow=self.paint, spin=self.paint)
        orbit = Animation(spin=360, d=2.4) + Animation(spin=0, d=0)
        orbit.repeat = True
        orbit.start(self)
        Animation(sweep=360, d=1.1, t="in_out_cubic").start(self)
        Clock.schedule_once(lambda _dt: Animation(drop=0, d=0.9, t="out_bounce").start(self), 0.35)
        pulse = Animation(glow=1, d=1.6, t="in_out_sine") + Animation(glow=0, d=1.6, t="in_out_sine")
        pulse.repeat = True
        Clock.schedule_once(lambda _dt: pulse.start(self), 1.4)

    def paint(self, *_):
        r = min(self.width, self.height) * 0.42
        cx, cy = self.center
        lift = self.drop * r * 1.2
        alpha = max(0, 1 - self.drop)
        w = r * 0.09
        self.canvas.clear()
        with self.canvas:
            Color(*COBALT[:3], 0.22 * self.glow)
            Line(circle=(cx, cy, r * (1.08 + 0.08 * self.glow)), width=w * 1.6)
            Color(*COBALT)
            Line(circle=(cx, cy, r, 0, max(1, self.sweep)), width=w)
            for i in range(8):   # comet circling the ring
                a = self.spin - i * 7
                Color(*AMBER[:3], (1 - i / 8) * min(1, self.sweep / 360))
                Line(circle=(cx, cy, r, a, a + 8), width=w * 1.15)
            Color(*AMBER[:3], alpha)
            Line(points=[cx, cy + r * .5 + lift, cx, cy - r * .2 + lift], width=w * 1.3, cap="round")
            Line(points=[cx - r * .34, cy + r * .12 + lift, cx, cy - r * .22 + lift,
                         cx + r * .34, cy + r * .12 + lift], width=w * 1.3, cap="round", joint="round")
            Line(points=[cx - r * .42, cy - r * .48, cx + r * .42, cy - r * .48], width=w * 1.3, cap="round")


class Intro(FloatLayout):
    def __init__(self, font, **kw):
        super().__init__(**kw)
        with self.canvas.before:
            Color(*NIGHT)
            self.bg = Rectangle()
        self.bind(pos=self.redraw, size=self.redraw)
        self.done = False
        self.add_widget(Mark(size_hint=(None, None), size=(dp(190), dp(190)),
                             pos_hint={"center_x": .5, "center_y": .6}))
        name = Label(text="Nazzel", font_name=font, font_size=sp(44), color=IVORY,
                     size_hint=(1, .1), pos_hint={"center_x": .5, "center_y": .37}, opacity=0)
        by = Label(text="by Mohamed Ayman", font_size=sp(14), color=AMBER,
                   size_hint=(1, .05), pos_hint={"center_x": .5, "center_y": .3}, opacity=0)
        for label, delay in ((name, 1.0), (by, 1.4)):
            self.add_widget(label)
            Clock.schedule_once(lambda _dt, x=label: Animation(opacity=1, d=0.6).start(x), delay)
        Clock.schedule_once(self.finish, 2.5)

    def redraw(self, *_):
        self.bg.pos, self.bg.size = self.pos, self.size

    def on_touch_down(self, touch):
        self.finish()
        return True

    def finish(self, *_):
        if self.done:
            return
        self.done = True
        fade = Animation(opacity=0, d=0.4)
        fade.bind(on_complete=lambda *_a: self.parent and self.parent.remove_widget(self))
        fade.start(self)


class Aurora(Widget):
    """Living background: two drifting lights and rising sparks."""
    def __init__(self, **kw):
        super().__init__(**kw)
        self.t = 0
        self.sparks = [(random.random(), random.random(), random.uniform(.03, .09), random.uniform(1.2, 3))
                       for _ in range(34)]
        Clock.schedule_interval(self.tick, 1 / 30)

    def tick(self, dt):
        self.t += dt
        w, h, t = self.width, self.height, self.t
        self.canvas.clear()
        with self.canvas:
            for color, fx, fy, speed in ((COBALT, .2, .82, .5), (AMBER, .85, .18, .37)):
                x = w * fx + math.sin(t * speed) * w * .18
                y = h * fy + math.cos(t * speed * 1.3) * h * .07
                for i in range(12, 0, -1):
                    d = w * i / 11
                    Color(*color[:3], .012)
                    Ellipse(pos=(x - d / 2, y - d / 2), size=(d, d))
            for sx, sy, speed, size in self.sparks:
                y = (sy + t * speed) % 1
                Color(*AMBER[:3], .55 * math.sin(math.pi * y))
                d = dp(size)
                Ellipse(pos=(w * sx + math.sin(t + sx * 9) * dp(9), h * y), size=(d, d))


def shine(button):
    """A light that sweeps across the button every few seconds."""
    with button.canvas.after:
        color = Color(1, 1, 1, 0)
        band = Quad()
    state = {"t": 0}
    def tick(dt):
        state["t"] = (state["t"] + dt) % 2.8
        p = state["t"] / 0.9
        w, s = dp(36), dp(16)
        x = button.x + s + (button.width - w - 3 * s) * min(p, 1)
        color.a = .2 * math.sin(math.pi * p) if p < 1 and not button.disabled else 0
        band.points = [x, button.y, x + w, button.y, x + w + s, button.top, x + s, button.top]
    Clock.schedule_interval(tick, 1 / 30)
