"""Faux Euryclée sur le bus de session (tests, captures) : mêmes méthodes que euryclee/control.py, appels notés."""

import json
import os
import sys

from gi.repository import Gio, GLib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from samples import DESCRIBE  # noqa: E402

NAME = "io.github.euryclee.Euryclee"
PATH = "/io/github/euryclee/Euryclee/Control"
XML = """<node><interface name="io.github.euryclee.Control">
  <method name="Describe"><arg type="s" direction="out"/></method>
  <method name="SetPower"><arg type="s" direction="in"/><arg type="b" direction="in"/><arg type="b" direction="out"/><arg type="s" direction="out"/></method>
  <method name="SetOutlet"><arg type="s" direction="in"/><arg type="i" direction="in"/><arg type="b" direction="in"/><arg type="b" direction="out"/><arg type="s" direction="out"/></method>
  <method name="SetBrightness"><arg type="s" direction="in"/><arg type="i" direction="in"/><arg type="b" direction="out"/><arg type="s" direction="out"/></method>
  <method name="TabPower"><arg type="s" direction="in"/><arg type="b" direction="in"/><arg type="i" direction="out"/></method>
  <method name="Vacuum"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="b" direction="out"/><arg type="s" direction="out"/></method>
  <method name="VacuumRooms"><arg type="s" direction="in"/><arg type="as" direction="in"/><arg type="b" direction="out"/><arg type="s" direction="out"/></method>
  <method name="RunScene"><arg type="s" direction="in"/><arg type="b" direction="out"/><arg type="s" direction="out"/></method>
  <method name="ShowWindow"/>
</interface></node>"""


class FakeEuryclee:
    def __init__(self, conn=None, describe=None):
        self.conn = conn or Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.calls = []
        self.describe = describe or DESCRIBE
        info = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
        self.reg = self.conn.register_object(PATH, info, self._call, None, None)
        self.owner = Gio.bus_own_name_on_connection(self.conn, NAME, Gio.BusNameOwnerFlags.NONE, None, None)

    def close(self):
        Gio.bus_unown_name(self.owner)
        self.conn.unregister_object(self.reg)

    def _call(self, _c, _s, _p, _i, method, params, inv):
        args = params.unpack() if params is not None else ()
        self.calls.append((method, args))
        log = os.environ.get("MENTOR_FAKE_CALLS")
        if log and method != "Describe":
            with open(log, "a", encoding="utf-8") as f:
                f.write(repr((method, tuple(args))) + "\n")
        if method == "Describe":
            inv.return_value(GLib.Variant("(s)", (json.dumps(self.describe, ensure_ascii=False),)))
        elif method == "TabPower":
            inv.return_value(GLib.Variant("(i)", (3,)))
        elif method == "ShowWindow":
            inv.return_value(None)
        else:
            inv.return_value(GLib.Variant("(bs)", (True, f"ok {method}")))


if __name__ == "__main__":                       # faux Euryclée seul (démonstration, captures)
    loop = GLib.MainLoop()
    FakeEuryclee()
    loop.run()
