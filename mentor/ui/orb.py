"""Orbe d'écoute (réglage `listen_display` = « orb », par défaut ; demande de Tof) : sphère lumineuse PERMANENTE en
bas à droite tant que Mentor écoute en arrière-plan (micro ouvert). Au repos, des rubans de lumière y ondulent
lentement, un peu estompés ; quand on dit « Mentor », elle s'anime et s'illumine avec la voix (`app.level`) ; le
résultat la teinte en VERT (commande faite) ou en ROUGE (pas comprise, échec) quelques secondes, puis elle revient
aux couleurs du thème. Au survol : la dernière commande et son résultat. Clic = fenêtre principale.

Même interface que la bulle (`ui/bubble.py` : idle / listening / heard / result), choisie dans les Préférences.
Dessin À NOUS (cairo), dans l'esprit des assistants vocaux mais pas une copie : couleurs tirées du THÈME (couleur
d'accent et deux teintes voisines ; vert / rouge = @success_color / @error_color), rubans additifs (OPERATOR_ADD)
découpés dans le disque, cœur lumineux, reflet sur le bord. Fenêtre de type notification sans clavier, placée par
`x11.py` comme la bulle ; translucide avec un compositeur.
"""

from __future__ import annotations

import colorsys
import math
import time

import cairo
from gi.repository import GLib, Gtk

from ..backend import wakeword
from ..i18n import tr
from . import x11

SIZE = 85                       # px logiques (128 au départ : un tiers de moins, demande de Tof)
MARGIN = 18                     # écart avec les bords de la zone utile
RESULT_S = 3.0                  # vert / rouge, puis retour aux couleurs du thème
# (décalage de teinte en degrés, fréquence, vitesse, phase, épaisseur relative)
RIBBONS = ((0, 0.75, 1.1, 0.0, 1.0), (-38, 0.95, -0.8, 1.9, 0.85), (42, 0.6, 1.4, 3.7, 0.75),
           (0, 1.25, -1.2, 5.1, 0.4))


def _shift(rgb, degrees: float):
    h, l, s = colorsys.rgb_to_hls(*rgb)
    return colorsys.hls_to_rgb((h + degrees / 360) % 1.0, min(0.72, max(0.45, l)), min(1.0, s * 1.1 + 0.1))


def _mix(a, b, k: float):
    return tuple(x + (y - x) * k for x, y in zip(a, b))


def _rgb(widget):
    c = widget.get_color()
    return (c.red, c.green, c.blue)


class OrbView(Gtk.DrawingArea):
    def __init__(self, app, success: Gtk.Widget, error: Gtk.Widget):
        super().__init__(content_width=SIZE, content_height=SIZE)
        self.add_css_class("mentor-orb")        # color: @accent_color (base.css)
        self.app = app
        self._success, self._error = success, error
        self.amp = 0.0
        self.energy = 0.0                        # 0 au repos, 1 à l'écoute d'une commande
        self.target_energy = 0.0
        self.tint = None                         # "ok" / "fail" : teinte du résultat
        self.tint_mix = 0.0
        self.alpha = 0.0                         # fondu d'apparition
        self._t = 0.0                            # temps de l'animation (avance plus vite à l'écoute)
        self._last = time.monotonic()
        self.set_draw_func(self._draw)
        self.add_tick_callback(self._tick)

    def _tick(self, _w, _clock):
        now = time.monotonic()
        dt, self._last = min(0.1, now - self._last), now
        self.energy += (self.target_energy - self.energy) * min(1.0, dt * 6)
        level = min(1.0, self.app.level * 3.5) * (0.35 + 0.65 * self.energy)
        target = max(level, 0.08 + 0.06 * self.energy)                  # respire même dans le silence
        self.amp += (target - self.amp) * (0.4 if target > self.amp else 0.08)
        want = 1.0 if self.tint else 0.0
        self.tint_mix += (want - self.tint_mix) * min(1.0, dt * 5)
        self.alpha = min(1.0, self.alpha + dt / 0.3)
        self._t += dt * (0.45 + 0.75 * self.energy)
        self.queue_draw()
        return True

    def colors(self):
        """Trois teintes du thème, tirées vers le vert / rouge du thème pendant un résultat."""
        base = _rgb(self)
        cols = [_shift(base, h) for h in (0, -38, 42)]
        if self.tint_mix > 0.01:
            tint = _rgb(self._success if self.tint == "ok" else self._error) if self.tint else cols[0]
            targets = [_shift(tint, h) for h in (0, -18, 18)]
            cols = [_mix(c, t, self.tint_mix) for c, t in zip(cols, targets)]
        return cols

    def _draw(self, _area, cr, width, height):
        a = self.alpha * (0.72 + 0.28 * max(self.energy, self.tint_mix))     # au repos : un peu estompée
        if a <= 0.001:
            return
        t = self._t
        c0, c1, c2 = self.colors()
        cx, cy = width / 2, height / 2
        r = min(width, height) / 2 - 4

        # sphère : verre sombre, plus clair en haut à gauche
        g = cairo.RadialGradient(cx - r * 0.35, cy - r * 0.4, r * 0.1, cx, cy, r)
        g.add_color_stop_rgba(0, 0.16, 0.16, 0.22, 0.78 * a)
        g.add_color_stop_rgba(1, 0.03, 0.03, 0.06, 0.92 * a)
        cr.arc(cx, cy, r, 0, 2 * math.pi)
        cr.set_source(g)
        cr.fill_preserve()
        cr.save()
        cr.clip()

        # rubans de lumière, additifs : là où ils se croisent, ça brille
        cr.set_operator(cairo.OPERATOR_ADD)
        amp = r * (0.14 + 0.32 * self.amp)
        steps = 48
        palette = {0: c0, -38: c1, 42: c2}
        for hue, freq, speed, phase, thick in RIBBONS:
            col = palette[hue]
            for spread, alpha in ((1.0, 0.5), (1.9, 0.2), (3.0, 0.08)):       # cœur net puis halo
                half = r * 0.13 * thick * spread * (0.55 + 0.6 * self.amp)
                top, bottom = [], []
                for i in range(steps + 1):
                    u = i / steps
                    x = cx - r + 2 * r * u
                    env = math.sin(math.pi * u) ** 1.6
                    y = cy + amp * env * math.sin(2 * math.pi * freq * u + t * speed * 2.2 + phase)
                    w = half * env
                    top.append((x, y - w))
                    bottom.append((x, y + w))
                cr.move_to(*top[0])
                for p in top[1:]:
                    cr.line_to(*p)
                for p in reversed(bottom):
                    cr.line_to(*p)
                cr.close_path()
                lg = cairo.LinearGradient(cx - r, cy, cx + r, cy)
                lg.add_color_stop_rgba(0, *col, 0)
                lg.add_color_stop_rgba(0.5, *col, alpha * a)
                lg.add_color_stop_rgba(1, *col, 0)
                cr.set_source(lg)
                cr.fill()

        # cœur lumineux : s'éclaire quand on parle
        core = cairo.RadialGradient(cx, cy, 0, cx, cy, r * (0.35 + 0.25 * self.amp))
        core.add_color_stop_rgba(0, 1, 1, 1, (0.08 + 0.4 * self.amp) * a)
        core.add_color_stop_rgba(1, 1, 1, 1, 0)
        cr.set_source(core)
        cr.paint()
        cr.restore()

        # bord : liseré coloré et reflet en haut à gauche
        cr.set_operator(cairo.OPERATOR_OVER)
        rim = cairo.LinearGradient(cx - r, cy - r, cx + r, cy + r)
        rim.add_color_stop_rgba(0, *c1, 0.75 * a)
        rim.add_color_stop_rgba(1, *c2, 0.75 * a)
        cr.set_line_width(2.0)
        cr.arc(cx, cy, r - 1, 0, 2 * math.pi)
        cr.set_source(rim)
        cr.stroke()
        hi = cairo.RadialGradient(cx - r * 0.45, cy - r * 0.55, 0, cx - r * 0.45, cy - r * 0.55, r * 0.6)
        hi.add_color_stop_rgba(0, 1, 1, 1, 0.22 * a)
        hi.add_color_stop_rgba(1, 1, 1, 1, 0)
        cr.arc(cx, cy, r - 2, 0, 2 * math.pi)
        cr.set_source(hi)
        cr.fill()


class Orb(Gtk.Window):
    """Orbe permanente : mêmes méthodes que la bulle (idle, listening, heard, result)."""

    kind = "orb"

    def __init__(self, app):
        super().__init__(title="Mentor", decorated=False, resizable=False)
        self.add_css_class("mentor-orb-window")
        self.app = app
        # couleurs vert / rouge du thème, lues sur deux étiquettes jamais montrées
        self._ok = Gtk.Label(visible=False, css_classes=["mentor-orb-ok"])
        self._fail = Gtk.Label(visible=False, css_classes=["mentor-orb-fail"])
        self.view = OrbView(app, self._ok, self._fail)
        box = Gtk.Overlay(child=self.view)
        box.add_overlay(self._ok)
        box.add_overlay(self._fail)
        self.set_child(box)
        click = Gtk.GestureClick()
        click.connect("released", lambda *_: self.app.show_window())
        self.view.add_controller(click)
        self.view.set_cursor_from_name("pointer")
        self.status = ""                         # ce que dirait la bulle (tests, infobulle)
        self.detail = ""
        self._reset_id = 0
        self.connect("realize", lambda *_: x11.make_notification(self))
        self.connect("map", self._on_map)
        self.idle()

    # ------------------------------------------------ place
    def _on_map(self, *_):
        x11.make_notification(self)
        self.set_opacity(0.0)                    # posée d'abord, montrée ensuite : pas de saut
        GLib.timeout_add(60, self._place)

    def _place(self):
        area = x11.workarea(self)
        if area is not None:
            scale = self.get_scale_factor() or 1
            x, y, aw, ah = area
            w, h = self.get_width() * scale, self.get_height() * scale
            x11.move(self, x + aw - w - MARGIN * scale, y + ah - h - MARGIN * scale)
        GLib.timeout_add(80, lambda: (self.set_opacity(1.0), False)[1])
        return False

    # ------------------------------------------------ états (comme la bulle)
    def _set(self, status: str, detail: str = "", energy: float = 0.0, tint=None):
        self.status, self.detail = status, detail
        self.view.target_energy = energy
        self.view.tint = tint
        self.view.set_tooltip_text(status + (f"\n{detail}" if detail else ""))

    def _cancel_reset(self):
        if self._reset_id:
            GLib.source_remove(self._reset_id)
            self._reset_id = 0

    def idle(self):
        self._cancel_reset()
        app = self.app
        if app.state != "listening":
            self._set(app.status_text())
        else:
            last = app.history[0] if app.history else None
            detail = f"« {last.heard} » : {last.message}" if last else ""
            self._set(wakeword.named(tr("Dites « Mentor »…")), detail)

    def listening(self, said: str = ""):
        self._cancel_reset()
        self._set(tr("À l'écoute…"), f"« {said} »" if said else "", energy=1.0)

    def heard(self, text: str):
        self._cancel_reset()
        self._set(f"« {text} »", "", energy=1.0)

    def result(self, heard: str, ok: bool, message: str):
        self._cancel_reset()
        self._set(("✓ " if ok else "✗ ") + message, f"« {heard} »", energy=0.6, tint="ok" if ok else "fail")
        self._reset_id = GLib.timeout_add(int(RESULT_S * 1000), self._back)

    def _back(self):
        self._reset_id = 0
        self.idle()
        return False
