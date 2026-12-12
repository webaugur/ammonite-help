"""Session D-Bus service: com.webaugur.AmmoniteHelp.

Methods (all JSON in / JSON out):
  Query(context_json, query) -> items_json
  Reveal(item_id, context_json) -> rect_json
  Activate(item_id, context_json) -> result_json
  GetStatus() -> status_json

context_json is a WindowContext (see model.py); an optional "limit" key caps
the number of Query results (default 50).
"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, Optional, Tuple

from . import DBUS_IFACE, DBUS_NAME, DBUS_PATH, __version__
from .context import discover_gtk_context
from .model import HelpItem, WindowContext, items_to_json
from .providers import default_registry
from .providers.atspi import a11y_status
from .providers.base import ProviderRegistry

INTROSPECTION_XML = """
<node>
  <interface name="com.webaugur.AmmoniteHelp">
    <method name="Query">
      <arg type="s" name="context_json" direction="in"/>
      <arg type="s" name="query" direction="in"/>
      <arg type="s" name="items_json" direction="out"/>
    </method>
    <method name="Reveal">
      <arg type="s" name="item_id" direction="in"/>
      <arg type="s" name="context_json" direction="in"/>
      <arg type="s" name="rect_json" direction="out"/>
    </method>
    <method name="Activate">
      <arg type="s" name="item_id" direction="in"/>
      <arg type="s" name="context_json" direction="in"/>
      <arg type="s" name="result_json" direction="out"/>
    </method>
    <method name="GetStatus">
      <arg type="s" name="status_json" direction="out"/>
    </method>
  </interface>
</node>
"""


class HelpEngine:
    """Transport-independent implementation of the four D-Bus methods."""

    def __init__(self, registry: Optional[ProviderRegistry] = None, bus: Any = None) -> None:
        self.registry = registry or default_registry(bus)
        self._bus = bus

    def _bus_conn(self) -> Any:
        if self._bus is None:
            from gi.repository import Gio

            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        return self._bus

    def _context(self, context_json: str) -> Tuple[WindowContext, Dict[str, Any]]:
        raw: Dict[str, Any] = json.loads(context_json) if (context_json or "").strip() else {}
        ctx = WindowContext.from_dict(raw)
        if not ctx.has_gtk and (ctx.pid or ctx.app_id or ctx.gtk_bus_name):
            try:
                discover_gtk_context(self._bus_conn(), ctx)
            except Exception:
                pass
        return ctx, raw

    def query(self, context_json: str, query: str) -> str:
        ctx, raw = self._context(context_json)
        try:
            limit = int(raw.get("limit", 50))
        except (TypeError, ValueError):
            limit = 50
        items = self.registry.query(ctx, query or "", limit)
        return items_to_json(items)

    def reveal(self, item_id: str, context_json: str) -> str:
        ctx, _ = self._context(context_json)
        return json.dumps(self.registry.reveal(item_id, ctx))

    def activate(self, item_id: str, context_json: str) -> str:
        ctx, _ = self._context(context_json)
        return json.dumps(self.registry.activate(item_id, ctx))

    def status(self) -> str:
        return json.dumps({
            "version": __version__,
            "providers": self.registry.status(),
            "atspi": a11y_status(),
            "diagnostics": self.registry.diagnostics,
        })


def serve(engine: Optional[HelpEngine] = None, verbose: bool = False) -> int:
    from gi.repository import Gio, GLib

    engine = engine or HelpEngine()
    loop = GLib.MainLoop()
    state = {"rc": 0}
    node = Gio.DBusNodeInfo.new_for_xml(INTROSPECTION_XML)

    def on_method(conn, sender, path, iface, method, params, invocation):
        try:
            args = params.unpack()
            if method == "Query":
                out = engine.query(args[0], args[1])
            elif method == "Reveal":
                out = engine.reveal(args[0], args[1])
            elif method == "Activate":
                out = engine.activate(args[0], args[1])
            elif method == "GetStatus":
                out = engine.status()
            else:
                invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)
                return
            if verbose:
                print("%s ok (%d bytes)" % (method, len(out)), file=sys.stderr, flush=True)
            invocation.return_value(GLib.Variant("(s)", (out,)))
        except Exception as exc:
            if verbose:
                print("%s failed: %r" % (method, exc), file=sys.stderr, flush=True)
            invocation.return_dbus_error(DBUS_IFACE + ".Error", "%s: %s" % (type(exc).__name__, exc))

    def on_bus_acquired(conn, name):
        conn.register_object(DBUS_PATH, node.interfaces[0], on_method, None, None)

    def on_name_acquired(conn, name):
        print("ammonite-help: serving as %s" % name, file=sys.stderr, flush=True)

    def on_name_lost(conn, name):
        print("ammonite-help: could not own %s (already running?)" % DBUS_NAME, file=sys.stderr, flush=True)
        state["rc"] = 1
        loop.quit()

    owner = Gio.bus_own_name(Gio.BusType.SESSION, DBUS_NAME, Gio.BusNameOwnerFlags.NONE,
                             on_bus_acquired, on_name_acquired, on_name_lost)
    try:
        loop.run()
    except KeyboardInterrupt:
        pass
    finally:
        Gio.bus_unown_name(owner)
    return state["rc"]
