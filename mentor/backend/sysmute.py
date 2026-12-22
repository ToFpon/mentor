"""Micro coupé DANS LE SYSTÈME (Paramètres de GNOME, touche du clavier, pavucontrol) — demande de Tof : la bulle
d'écoute disparaît, et revient quand on le rouvre. Repris du suivi du volume de Sirène (`volume_osd.py`) :
`pactl subscribe` lu dans la boucle GLib (LC_ALL=C), événements « 'change' on source » (micro coupé / rouvert) et
« 'change' on server » (micro par défaut changé), puis `pactl get-source-mute` sur LE micro qu'écoute Mentor (celui
choisi dans les Préférences, sinon celui du système). Une lecture à la fois, rafales regroupées.

Sans pactl (pulseaudio-utils, Recommends) : rien n'est suivi, Mentor fait comme avant.
"""

from __future__ import annotations

import logging
import shutil
from typing import Callable, Optional

from gi.repository import Gio, GLib

RETRY_S = 10
log = logging.getLogger("mentor.sysmute")


def parse_mute(text: str) -> Optional[bool]:
    """« Mute: yes » → True, « Mute: no » → False, autre chose → None."""
    for line in text.splitlines():
        line = line.strip().lower()
        if line.startswith("mute:"):
            value = line.split(":", 1)[1].strip()
            return {"yes": True, "no": False}.get(value)
    return None


class MuteWatcher:
    """`on_change(coupé)` à chaque changement réel (et une première fois avec l'état de départ)."""

    def __init__(self, on_change: Callable[[bool], None], source: Callable[[], str], pactl: Optional[str] = None):
        self.on_change = on_change
        self.source = source                     # nom de la source PulseAudio / PipeWire, "" = par défaut
        self.pactl = pactl or shutil.which("pactl")
        self._proc = None
        self._cancel = None
        self._retry_id = 0
        self._reading = False
        self._again = False
        self.muted: Optional[bool] = None

    @property
    def available(self) -> bool:
        return self.pactl is not None

    def start(self):
        if self._proc is not None or not self.pactl:
            return
        launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        launcher.setenv("LC_ALL", "C", True)     # « Mute: yes » en anglais quelle que soit la langue
        try:
            self._proc = launcher.spawnv([self.pactl, "subscribe"])
        except GLib.Error as e:
            log.info("pactl : %s", e.message)
            return
        self._cancel = Gio.Cancellable()
        self._lines = Gio.DataInputStream.new(self._proc.get_stdout_pipe())
        self._next_line()
        self.refresh()

    def stop(self):
        if self._retry_id:
            GLib.source_remove(self._retry_id)
            self._retry_id = 0
        if self._proc is None:
            return
        self._cancel.cancel()
        self._proc.force_exit()
        self._proc = None

    def _next_line(self):
        self._lines.read_line_async(GLib.PRIORITY_DEFAULT, self._cancel, self._on_line, self._proc)

    def _on_line(self, stream, res, proc):
        try:
            raw, _ = stream.read_line_finish(res)
        except GLib.Error:
            return
        if proc is not self._proc:
            return
        if not raw:
            # pactl s'arrête avec le serveur de son (PipeWire relancé, ou pas encore là à l'ouverture de session).
            # PIÈGE PyGObject : la fin du flux est « b"" », pas None — relue sans fin, elle FIGEAIT Mentor à 100 % du
            # processeur. Relancé un peu plus tard
            self._proc = None
            self._retry_id = GLib.timeout_add_seconds(RETRY_S, self._retry)
            return
        line = bytes(raw).decode("utf-8", "replace")
        if "'change' on source " in line or "'change' on server" in line:
            self.refresh()
        self._next_line()

    def _retry(self):
        self._retry_id = 0
        self.start()
        return False

    def refresh(self):
        """Relit l'état du micro (aussi après un changement de micro dans les Préférences)."""
        if not self.pactl:
            return
        if self._reading:                        # rafale d'événements : une seule lecture à la fois
            self._again = True
            return
        self._reading = True
        launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        launcher.setenv("LC_ALL", "C", True)
        try:
            p = launcher.spawnv([self.pactl, "get-source-mute", self.source() or "@DEFAULT_SOURCE@"])
        except GLib.Error:
            self._reading = False
            return
        p.communicate_utf8_async(None, None, self._on_read)

    def _on_read(self, p, res):
        self._reading = False
        try:
            _ok, out, _err = p.communicate_utf8_finish(res)
        except GLib.Error:
            out = ""
        muted = parse_mute(out or "")
        if muted is None:                        # micro introuvable : on ne prétend rien
            muted = False
        if muted != self.muted:
            self.muted = muted
            self.on_change(muted)
        if self._again:
            self._again = False
            self.refresh()
