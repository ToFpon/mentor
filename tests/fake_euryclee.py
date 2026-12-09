"""Faux Euryclée sur le bus de session (tests, captures) : mêmes méthodes que euryclee/control.py, appels notés.
`--eole` : faux Éole (aspirateurs seulement, appels notés « Eole.Méthode »)."""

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
    NAME, PATH, IFACE, TAG = NAME, PATH, "io.github.euryclee.Control", ""

    def __init__(self, conn=None, describe=None):
        self.conn = conn or Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.calls = []
        self.describe = describe or DESCRIBE
        info = Gio.DBusNodeInfo.new_for_xml(XML.replace("io.github.euryclee.Control", self.IFACE)).interfaces[0]
        self.reg = self.conn.register_object(self.PATH, info, self._call, None, None)
        self.owner = Gio.bus_own_name_on_connection(self.conn, self.NAME, Gio.BusNameOwnerFlags.NONE, None, None)

    def close(self):
        Gio.bus_unown_name(self.owner)
        self.conn.unregister_object(self.reg)

    def _call(self, _c, _s, _p, _i, method, params, inv):
        args = params.unpack() if params is not None else ()
        method = self.TAG + method
        self.calls.append((method, args))
        log = os.environ.get("MENTOR_FAKE_CALLS")
        if log and not method.endswith("Describe"):
            with open(log, "a", encoding="utf-8") as f:
                f.write(repr((method, tuple(args))) + "\n")
        if method == self.TAG + "Describe":
            inv.return_value(GLib.Variant("(s)", (json.dumps(self.describe, ensure_ascii=False),)))
        elif method == "TabPower":
            inv.return_value(GLib.Variant("(i)", (3,)))
        elif method == self.TAG + "ShowWindow":
            inv.return_value(None)
        else:
            inv.return_value(GLib.Variant("(bs)", (True, f"ok {method}")))


class FakeEole(FakeEuryclee):
    """Éole : l'aspirateur, parti d'Euryclée (mêmes méthodes)."""
    NAME, PATH, IFACE, TAG = "io.github.eole.Eole", "/io/github/eole/Eole/Control", "io.github.eole.Control", "Eole."

    def __init__(self, conn=None, describe=None):
        super().__init__(conn, describe or {"vacuums": DESCRIBE["vacuums"]})


if __name__ == "__main__":                       # faux Euryclée (ou Éole) seul (démonstration, captures)
    loop = GLib.MainLoop()
    (FakeEole if "--eole" in sys.argv else FakeEuryclee)()
    loop.run()
