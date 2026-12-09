"""Clients des commandes D-Bus d'Euryclée (`io.github.euryclee.Control`, voir euryclee/control.py) et d'Éole
(`io.github.eole.Control`, voir eole/control.py : l'aspirateur, parti d'Euryclée en décembre 2026) — sans GTK.

Euryclée et Éole tiennent seules les connexions aux appareils : Mentor ne leur parle jamais directement. Mêmes
méthodes pour l'aspirateur (Describe → « vacuums », Vacuum, VacuumRooms, ShowWindow). Appels asynchrones (boucle
GLib) ; absente du bus → lancée en arrière-plan (`euryclee --background`, `eole --background`) si elle est installée.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
from typing import Callable, Optional

from gi.repository import Gio, GLib

from .commands import Command

NAME = "io.github.euryclee.Euryclee"
PATH = "/io/github/euryclee/Euryclee/Control"
IFACE = "io.github.euryclee.Control"


def launch_command(program: str = "euryclee", env_name: str = "MENTOR_EURYCLEE_CMD") -> Optional[list]:
    """`MENTOR_EURYCLEE_CMD` / `MENTOR_EOLE_CMD` (tests), sinon la commande installée."""
    env = os.environ.get(env_name)
    if env:
        return shlex.split(env)
    exe = shutil.which(program)
    return [exe, "--background"] if exe else None


class Euryclee:
    NAME, PATH, IFACE = NAME, PATH, IFACE
    PROGRAM, ENV = "euryclee", "MENTOR_EURYCLEE_CMD"

    def __init__(self, conn: Gio.DBusConnection, on_presence: Callable[[bool], None] = lambda present: None):
        self.conn = conn
        self.present = False
        self.launched_pid = 0
        self.on_presence = on_presence
        self._watch = Gio.bus_watch_name_on_connection(conn, self.NAME, Gio.BusNameWatcherFlags.NONE,
                                                       self._appeared, self._vanished)

    def close(self):
        if self._watch:
            Gio.bus_unwatch_name(self._watch)
            self._watch = 0

    def _appeared(self, *_):
        self.present = True
        self.on_presence(True)

    def _vanished(self, *_):
        self.present = False
        self.on_presence(False)

    def can_launch(self) -> bool:
        return launch_command(self.PROGRAM, self.ENV) is not None

    def launch(self) -> bool:
        cmd = launch_command(self.PROGRAM, self.ENV)
        if not cmd:
            return False
        try:
            pid = GLib.spawn_async(cmd, flags=GLib.SpawnFlags.SEARCH_PATH | GLib.SpawnFlags.DO_NOT_REAP_CHILD)[0]
            GLib.child_watch_add(GLib.PRIORITY_DEFAULT, pid, lambda *a: None)     # pas de zombie
            self.launched_pid = pid
            return True
        except GLib.Error:
            return False

    def _call(self, method: str, params, reply: str, done: Callable, timeout_ms: int = 8000):
        def finish(conn, res):
            try:
                done(conn.call_finish(res).unpack(), None)
            except GLib.Error as e:
                done(None, e.message)
        self.conn.call(self.NAME, self.PATH, self.IFACE, method, params, GLib.VariantType(reply) if reply else None,
                       Gio.DBusCallFlags.NONE, timeout_ms, None, finish)

    def describe(self, done: Callable[[Optional[dict], Optional[str]], None]):
        def got(res, err):
            if err is not None:
                done(None, err)
                return
            try:
                done(json.loads(res[0]), None)
            except ValueError as e:
                done(None, str(e))
        self._call("Describe", None, "(s)", got)

    def execute(self, cmd: Command, done: Callable[[bool, str], None]):
        """`done(ok, message)` ; le message vient d'Euryclée (dans sa langue)."""
        def answer(res, err):
            if err is not None:
                done(False, err)
            elif len(res) == 1:                          # TabPower : nombre d'appareils
                done(res[0] > 0, str(res[0]))
            else:
                done(bool(res[0]), res[1])
        a = cmd.action
        if a == "power":
            self._call("SetPower", GLib.Variant("(sb)", (cmd.target, cmd.on)), "(bs)", answer)
        elif a == "outlet":
            self._call("SetOutlet", GLib.Variant("(sib)", (cmd.target, cmd.value, cmd.on)), "(bs)", answer)
        elif a == "brightness":
            self._call("SetBrightness", GLib.Variant("(si)", (cmd.target, cmd.value)), "(bs)", answer)
        elif a == "tab":
            self._call("TabPower", GLib.Variant("(sb)", (cmd.target, cmd.on)), "(i)", answer)
        elif a == "vacuum":
            self._call("Vacuum", GLib.Variant("(ss)", (cmd.target, cmd.names[0])), "(bs)", answer)
        elif a == "rooms":
            self._call("VacuumRooms", GLib.Variant("(sas)", (cmd.target, cmd.names)), "(bs)", answer)
        elif a == "scene":
            self._call("RunScene", GLib.Variant("(s)", (cmd.target,)), "(bs)", answer, timeout_ms=30000)
        else:
            done(False, a)

    def show(self):
        self._call("ShowWindow", None, "", lambda *_: None)


class Eole(Euryclee):
    """Éole : les aspirateurs (mêmes méthodes qu'Euryclée jusqu'à sa 0.10)."""
    NAME = "io.github.eole.Eole"
    PATH = "/io/github/eole/Eole/Control"
    IFACE = "io.github.eole.Control"
    PROGRAM, ENV = "eole", "MENTOR_EOLE_CMD"


VACUUM_ACTIONS = ("vacuum", "rooms")
