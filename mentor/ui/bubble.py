"""Bulle d'écoute (fonctionnalité « bubble », demande de Tof) : petite fenêtre translucide, PERMANENTE, en bas à
droite de l'écran tant que Mentor tourne en arrière-plan (fenêtre principale cachée). Une ligne ondule au rythme du
micro (`app.level`, lu à chaque image), dessous l'état puis la commande reçue et son résultat.

Permanente plutôt qu'apparue sur « Mentor » : Mentor ne sait qu'il a été appelé qu'à la FIN de la phrase (Vosk), la
bulle serait toujours arrivée en retard. Sous X11 : type notification, au-dessus, sans clavier, placée en bas à
droite (`x11.py`). Sous Wayland, GNOME la place lui-même. Clic = fenêtre principale.
"""

from __future__ import annotations

import math
import time

from gi.repository import GLib, Gtk

from ..backend import wakeword
from ..i18n import tr
from ..settings import settings
from . import x11

WIDTH = 300
MARGIN = 18                     # écart avec les bords de la zone utile (px logiques)
RESULT_S = 6.0                  # résultat affiché, puis retour à « Dites « Mentor » »
WAVES = ((1.0, 1.0, 1.6), (0.55, 1.6, -1.1), (0.3, 2.3, 2.4))   # (opacité, fréquence, vitesse) de chaque ligne


class Wave(Gtk.DrawingArea):
    """Lignes sinusoïdales superposées, enveloppe en cloche, amplitude lissée d'après le niveau du micro."""

    def __init__(self, app):
        super().__init__(content_height=40, hexpand=True)
        self.add_css_class("mentor-wave")
        self.app = app
        self.amp = 0.0
        self.awake = False
        self._t0 = time.monotonic()
        self.set_draw_func(self._draw)
        self.add_tick_callback(self._tick)

    def _tick(self, _w, _clock):
        target = 0.0 if settings["muted"] else min(1.0, self.app.level * 3.5)
        target = max(target, 0.06)                      # jamais tout à fait plate : Mentor écoute
        k = 0.45 if target > self.amp else 0.12        # monte vite, retombe doucement
        self.amp += (target - self.amp) * k
        self.queue_draw()
        return True

    def _draw(self, _area, cr, width, height):
        color = self.get_color()
        t = time.monotonic() - self._t0
        mid = height / 2
        amp = self.amp * (height / 2 - 2) * (1.0 if self.awake else 0.8)
        steps = max(2, width // 3)
        cr.set_line_width(2.0)
        for alpha, freq, speed in WAVES:
            cr.set_source_rgba(color.red, color.green, color.blue, color.alpha * alpha)
            for i in range(steps + 1):
                x = width * i / steps
                u = x / width
                env = math.sin(math.pi * u) ** 2              # nulle aux bords, pleine au milieu
                y = mid + amp * env * math.sin(2 * math.pi * freq * u * 2 + t * speed * 3)
                (cr.move_to if i == 0 else cr.line_to)(x, y)
            cr.stroke()


class Bubble(Gtk.Window):
    kind = "bubble"

    def __init__(self, app):
        super().__init__(title="Mentor", decorated=False, resizable=False, default_width=WIDTH)
        self.add_css_class("mentor-bubble-window")
        self.app = app
        self._reset_id = 0
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.add_css_class("mentor-bubble")
        self.wave = Wave(app)
        box.append(self.wave)
        self.status = Gtk.Label(ellipsize=3, max_width_chars=34)     # Pango.EllipsizeMode.END
        self.status.add_css_class("mentor-bubble-status")
        box.append(self.status)
        # toujours là (vide = une espace) : hauteur fixe, la bulle reste collée au coin
        self.detail = Gtk.Label(ellipsize=3, max_width_chars=34)
        self.detail.add_css_class("dim-label")
        self.detail.add_css_class("caption")
        box.append(self.detail)
        self.set_child(box)
        click = Gtk.GestureClick()
        click.connect("released", lambda *_: self.app.show_window())
        box.add_controller(click)
        box.set_cursor_from_name("pointer")
        self.connect("realize", lambda *_: x11.make_notification(self))
        self.connect("map", self._on_map)
        self.idle()

    # ------------------------------------------------ place
    def _on_map(self, *_):
        x11.make_notification(self)
        self.set_opacity(0.0)                           # posée d'abord, montrée ensuite : pas de saut
        GLib.timeout_add(60, self._place)

    def _place(self):
        area = x11.workarea(self)
        if area is not None:
            scale = self.get_scale_factor() or 1
            w, h = self.get_width() * scale, self.get_height() * scale
            x, y, aw, ah = area
            x11.move(self, x + aw - w - MARGIN * scale, y + ah - h - MARGIN * scale)
        GLib.timeout_add(80, self._appear)
        return False

    def _appear(self):
        self.set_opacity(1.0)
        return False

    # ------------------------------------------------ contenu
    def _set(self, status: str, detail: str = "", css: str = ""):
        self.status.set_text(status)
        self.detail.set_text(detail or " ")
        for c in ("awake", "ok", "fail"):
            self.status.remove_css_class(c)
        if css:
            self.status.add_css_class(css)
        self.wave.awake = css == "awake"

    def _cancel_reset(self):
        if self._reset_id:
            GLib.source_remove(self._reset_id)
            self._reset_id = 0

    def idle(self):
        """Au repos : ce que Mentor attend (ou pourquoi il n'écoute pas)."""
        self._cancel_reset()
        app = self.app
        if settings["muted"]:
            self._set(tr("Micro coupé"))
        elif app.state != "listening":
            self._set(app.status_text())
        elif app.awake:
            self._set(tr("À l'écoute…"), "", "awake")
        else:
            self._set(wakeword.named(tr("Dites « Mentor »…")))

    def listening(self, said: str = ""):
        self._cancel_reset()
        self._set(tr("À l'écoute…"), f"« {said} »" if said else "", "awake")

    def heard(self, text: str):
        self._cancel_reset()
        self._set(f"« {text} »", "", "awake")

    def result(self, heard: str, ok: bool, message: str):
        self._cancel_reset()
        self._set(("✓ " if ok else "✗ ") + message, f"« {heard} »", "ok" if ok else "fail")
        self._reset_id = GLib.timeout_add(int(RESULT_S * 1000), self._back)

    def _back(self):
        self._reset_id = 0
        self.idle()
        return False
