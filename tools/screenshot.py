#!/usr/bin/env python3.12
"""Captures de Mentor (site, README) : faux Euryclée sur le bus, maison de démonstration, quelques commandes dans
l'historique, micro remplacé par du silence (le niveau est mis en scène).

    LANGUAGE=en dbus-run-session -- xvfb-run -a -s "-screen 0 1400x1000x24" python3.12 tools/screenshot.py \\
        SORTIE.png [--dark] [--size=LxH] [--page=main|install] [--prefs=general|listening|features] [--awake]

Vraie reconnaissance (liste des noms inaudibles, état « à l'écoute ») : Vosk et le modèle installés
(~/.local/share/mentor, ou MENTOR_VOSK_LIB / MENTOR_VOSK_MODEL) ; sinon l'état est mis en scène.
"""

import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
args = [a for a in sys.argv[1:] if not a.startswith("--")]
opts = dict(a[2:].split("=", 1) if "=" in a else (a[2:], "1") for a in sys.argv[1:] if a.startswith("--"))
OUT = os.path.abspath(args[0])
REAL_DATA = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "mentor")
LIB = os.environ.get("MENTOR_VOSK_LIB") or os.path.join(REAL_DATA, "vosk", "libvosk.so")
MODEL = os.environ.get("MENTOR_VOSK_MODEL") or os.path.join(REAL_DATA, "models", "vosk-model-small-fr-0.22")
TMP = tempfile.mkdtemp(prefix="mentor-shot-")
for k, d in (("XDG_CONFIG_HOME", "cfg"), ("XDG_CACHE_HOME", "cache")):
    os.environ[k] = os.path.join(TMP, d)
    os.makedirs(os.environ[k])
os.environ["XDG_DATA_HOME"] = "/home/tof/.local/share"      # chemin court et parlant dans les Préférences
os.makedirs(os.environ["XDG_DATA_HOME"], exist_ok=True)
os.environ.pop("MENTOR_VOSK_LIB", None)
os.environ.pop("MENTOR_VOSK_MODEL", None)
if opts.get("page") != "install" and os.path.isfile(LIB):
    os.environ["MENTOR_VOSK_LIB"], os.environ["MENTOR_VOSK_MODEL"] = LIB, MODEL
    silence = os.path.join(TMP, "silence.wav")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono", "-t", "30",
                    silence], check=True)
    os.environ["MENTOR_AUDIO_FILE"] = silence
import json  # noqa: E402

os.makedirs(os.path.join(os.environ["XDG_CONFIG_HOME"], "mentor"), exist_ok=True)
w, h = (int(x) for x in opts.get("size", "560x760").split("x"))
with open(os.path.join(os.environ["XDG_CONFIG_HOME"], "mentor", "settings.json"), "w") as f:
    json.dump({"theme": "dark" if "dark" in opts else "light", "window_width": w, "window_height": h,
               "autostart_offered": True}, f)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GLib, Gtk  # noqa: E402

from fake_euryclee import FakeEuryclee  # noqa: E402
from mentor import i18n  # noqa: E402
from mentor.app import Entry, MentorApp  # noqa: E402

app = MentorApp()
app._on_level = lambda v: None
FR = i18n.current_language() == "fr"
HISTORY = [("allume le chevet", True, "« Chevet » allumé" if FR else "“Chevet” on"),
           ("mets le salon à cinquante pour cent", True, "« Plafonnier salon » à 50 %" if FR
            else "“Plafonnier salon” at 50 %"),
           ("aspirateur dans la cuisine", True, "« Xiaomi X20+ » : nettoyage de Cuisine" if FR
            else "“Xiaomi X20+”: cleaning Cuisine"),
           ("éteins toutes les lumières", True, "3 appareils éteints" if FR else "3 devices off")]


def capture(widget, path):
    p = Gtk.WidgetPaintable.new(widget)
    snap = Gtk.Snapshot()
    p.snapshot(snap, widget.get_width(), widget.get_height())
    tex = widget.get_native().get_renderer().render_texture(snap.to_node(), None)
    tex.save_to_png(path)
    print(path, widget.get_width(), "x", widget.get_height())


def stage():
    now = time.time()
    app.history = [Entry(now - 60 * (i + 1) * 7, heard, ok, msg) for i, (heard, ok, msg) in enumerate(HISTORY)]
    if app.state in ("error", "loading"):
        app.state = "listening"
    app.level = 0.22
    if "awake" in opts:
        app.awake = True
    app.emit("state")
    app.emit("history")
    return False


def shoot():
    win = app.window
    if "prefs" in opts:
        from mentor.ui.preferences import PreferencesWindow
        p = PreferencesWindow(win)
        p.set_visible_page_name(opts["prefs"])
        p.present()
        GLib.timeout_add(1500, lambda: (capture(p, OUT), app._quit(), False)[2])
        return False
    capture(win, OUT)
    app._quit()
    return False


def started():
    FakeEuryclee(app.get_dbus_connection())
    GLib.timeout_add(2500, stage)
    GLib.timeout_add(int(opts.get("delay", "4000")), shoot)
    return False


app.connect("startup", lambda *_: GLib.idle_add(started))
app.run([sys.argv[0]])
