"""Sons de Mentor : ceux du thème freedesktop (paquet sound-theme-freedesktop, présent sur Ubuntu / Zorin), joués
par GStreamer. Absents : rien."""

from __future__ import annotations

import os

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

DIR = "/usr/share/sounds/freedesktop/stereo"
SOUNDS = {"wake": "message-new-instant.oga", "ok": "complete.oga", "fail": "dialog-warning.oga"}
_players: list = []


def play(kind: str):
    path = os.path.join(os.environ.get("MENTOR_SOUND_DIR") or DIR, SOUNDS.get(kind, ""))
    if not os.path.isfile(path):
        return
    if not Gst.is_initialized():
        Gst.init(None)
    p = Gst.ElementFactory.make("playbin", None)
    if p is None:
        return
    p.set_property("uri", Gst.filename_to_uri(path))
    bus = p.get_bus()
    bus.add_signal_watch()

    def done(*_):
        p.set_state(Gst.State.NULL)
        bus.remove_signal_watch()
        if p in _players:
            _players.remove(p)
    bus.connect("message::eos", done)
    bus.connect("message::error", done)
    _players.append(p)                       # gardé vivant jusqu'à la fin du son
    p.set_state(Gst.State.PLAYING)
