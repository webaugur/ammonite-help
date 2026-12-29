"""Files and other results from doclog's com.webaugur.Doclog.Search1 D-Bus API. Optional."""

from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Optional, Tuple

from ..model import HelpItem, WindowContext
from .base import HelpProvider

BUS, PATH, IFACE = "com.webaugur.Doclog", "/com/webaugur/Doclog", "com.webaugur.Doclog.Search1"
PREFIX = "doclog-search:"
LIMIT = 5
TIMEOUT_MS = 250


class DoclogProvider(HelpProvider):
    name = "doclog"

    def __init__(self, bus: Any = None, call=None) -> None:
        super().__init__()
        self._bus = bus
        self._fake = call
        self._seen: Optional[Tuple[float, bool]] = None

    def _conn(self):
        if self._bus is None:
            from gi.repository import Gio
            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        return self._bus

    def _present(self) -> bool:
        if self._fake:
            return True
        now = time.monotonic()
        if self._seen and now - self._seen[0] < 30:
            return self._seen[1]
        ok = False
        try:
            from gi.repository import Gio, GLib
            c = self._conn()
            ask = lambda m, a: c.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                           m, a, None, Gio.DBusCallFlags.NONE, TIMEOUT_MS, None).unpack()[0]
            ok = ask("NameHasOwner", GLib.Variant("(s)", (BUS,)))
            if not ok and BUS in ask("ListActivatableNames", None):
                ok = True
                # Start it early so the first query fits in the short timeout.
                c.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "StartServiceByName",
                       GLib.Variant("(su)", (BUS, 0)), None, Gio.DBusCallFlags.NONE, 5000, None, None)
        except Exception:
            ok = False
        self._seen = (now, ok)
        return ok

    def _call(self, method, args, timeout=TIMEOUT_MS):
        if self._fake:
            return self._fake(method, args)
        from gi.repository import Gio, GLib
        if method == "GetItem":
            v = GLib.Variant("(s)", (args[0],))
        else:
            v = GLib.Variant("(sa{sv})", (args[0], {k: GLib.Variant("i", x) for k, x in args[1].items()}))
        return self._conn().call_sync(BUS, PATH, IFACE, method, v, None, Gio.DBusCallFlags.NONE, timeout, None).unpack()[0]

    def available(self) -> Tuple[bool, str]:
        return (True, IFACE) if self._present() else (False, "doclog search service not installed")

    def discover(self, ctx: WindowContext) -> List[HelpItem]:
        self._present()
        return []

    def _item(self, r) -> HelpItem:
        path = r.get("path", "")
        home = os.path.expanduser("~")
        if path.startswith(home + "/"):
            path = "~" + path[len(home):]
        what = r.get("what", "")
        desc = " \u00b7 ".join(x for x in (r.get("who", ""), "" if what in ("file", "dir") else what, r.get("why", "")) if x)
        return HelpItem(id=PREFIX + r["id"], title=r.get("title", ""), breadcrumb=path, kind="file", provider=self.name,
                        can_activate=True, description=desc or ("" if path else r.get("description", "")))

    def search(self, ctx: WindowContext, query: str) -> List[HelpItem]:
        if len(query.strip()) < 3 or not self._present():
            return []
        try:
            return [self._item(r) for r in self._call("Query", (query, {"limit": LIMIT}))[:LIMIT]]
        except Exception:
            return []

    def lookup(self, item_id: str, ctx: WindowContext) -> Optional[HelpItem]:
        if not item_id.startswith(PREFIX) or not self._present():
            return None
        return self._item(self._call("GetItem", (item_id[len(PREFIX):],), 2000))

    def activate(self, item_id: str, ctx: WindowContext) -> Dict[str, Any]:
        ok = self._call("Activate", (item_id[len(PREFIX):], {}), 5000)
        return {"ok": True} if ok else {"ok": False, "error": "doclog could not open this item"}
