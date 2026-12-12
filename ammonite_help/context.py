"""Build a WindowContext for a pid / app id without the Shell extension.

The extension supplies this straight from Meta.Window; the CLI and service
use this as a fallback so 'ammonite-help query --pid N' works anywhere.
"""

from __future__ import annotations

import re
from typing import Any, List, Optional

from .model import WindowContext

_SKIP_PREFIXES = ("org.freedesktop.", "org.gtk.", "org.gnome.Shell", "org.a11y.", "ca.desrt.")
_NODE_RE = re.compile(r"<node name=\"([^\"]+)\"")


def _call(bus: Any, name: str, path: str, iface: str, method: str, params: Any = None,
          reply: Optional[str] = None, timeout: int = 1200) -> Any:
    from gi.repository import Gio, GLib

    return bus.call_sync(name, path, iface, method, params,
                         GLib.VariantType(reply) if reply else None,
                         Gio.DBusCallFlags.NONE, timeout, None)


def _children(bus: Any, name: str, path: str) -> List[str]:
    try:
        r = _call(bus, name, path, "org.freedesktop.DBus.Introspectable", "Introspect", None, "(s)")
    except Exception:
        return []
    return _NODE_RE.findall(r.unpack()[0])


def _has_actions(bus: Any, name: str, path: str) -> bool:
    try:
        _call(bus, name, path, "org.gtk.Actions", "DescribeAll", None, "(a{s(bgav)})")
        return True
    except Exception:
        return False


def _owner_pid(bus: Any, name: str) -> int:
    from gi.repository import GLib

    try:
        r = _call(bus, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                  "GetConnectionUnixProcessID", GLib.Variant("(s)", (name,)), "(u)")
        return int(r.unpack()[0])
    except Exception:
        return 0


def fill_gtk_paths(bus: Any, ctx: WindowContext, bus_name: str, app_id: str = "") -> WindowContext:
    """Given a bus name, probe the conventional GApplication paths."""
    ident = app_id or ctx.app_id or bus_name
    if not ctx.gtk_bus_name:
        ctx.gtk_bus_name = bus_name
    if not ctx.gtk_app_path and re.fullmatch(r"[A-Za-z0-9_.]+", ident) and not ident.startswith(":"):
        ctx.gtk_app_path = "/" + ident.replace(".", "/")
    if not ctx.app_id and not bus_name.startswith(":"):
        ctx.app_id = bus_name
    if ctx.gtk_app_path:
        if not ctx.gtk_window_path:
            wins = sorted(_children(bus, bus_name, ctx.gtk_app_path + "/window"),
                          key=lambda s: (len(s), s))
            for w in wins:
                p = "%s/window/%s" % (ctx.gtk_app_path, w)
                if _has_actions(bus, bus_name, p):
                    ctx.gtk_window_path = p
                    break
        menus = _children(bus, bus_name, ctx.gtk_app_path + "/menus")
        if not ctx.gtk_menubar_path and "menubar" in menus:
            ctx.gtk_menubar_path = ctx.gtk_app_path + "/menus/menubar"
        if not ctx.gtk_app_menu_path and "appmenu" in menus:
            ctx.gtk_app_menu_path = ctx.gtk_app_path + "/menus/appmenu"
    return ctx


def discover_gtk_context(bus: Any, ctx: WindowContext) -> WindowContext:
    """Fill missing gtk_* fields on ctx using pid and/or app_id (best effort)."""
    from gi.repository import GLib

    if ctx.gtk_bus_name and ctx.gtk_app_path and ctx.gtk_window_path:
        return ctx
    if ctx.gtk_bus_name:
        return fill_gtk_paths(bus, ctx, ctx.gtk_bus_name)
    try:
        r = _call(bus, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                  "ListNames", None, "(as)")
        names: List[str] = r.unpack()[0]
    except Exception:
        return ctx
    well_known = [n for n in names if not n.startswith(":") and not n.startswith(_SKIP_PREFIXES)]
    if ctx.app_id and ctx.app_id in names:
        return fill_gtk_paths(bus, ctx, ctx.app_id, ctx.app_id)
    if ctx.pid:
        for n in well_known:
            if _owner_pid(bus, n) == ctx.pid:
                path = "/" + n.replace(".", "/")
                if _has_actions(bus, n, path) or _children(bus, n, path):
                    return fill_gtk_paths(bus, ctx, n, n)
    return ctx
