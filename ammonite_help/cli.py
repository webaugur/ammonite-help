"""Command line: serve | query | activate | reveal | toggle | status."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict, List, Optional

from . import (DBUS_IFACE, DBUS_NAME, DBUS_PATH, SHELL_DBUS_IFACE, SHELL_DBUS_NAME,
               SHELL_DBUS_PATH, __version__)
from .model import HelpItem, WindowContext


def _add_context_args(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("window context (or use --context-json)")
    g.add_argument("--pid", type=int, default=0, help="process id of the target app")
    g.add_argument("--app", default="", help="application id / D-Bus name, e.g. org.gnome.Nautilus")
    g.add_argument("--title", default="", help="window title (helps AT-SPI pick the window)")
    g.add_argument("--bus-name", default="", help="GApplication bus name (skips discovery)")
    g.add_argument("--app-path", default="")
    g.add_argument("--window-path", default="")
    g.add_argument("--menubar-path", default="")
    g.add_argument("--app-menu-path", default="")
    g.add_argument("--frame-rect", default="", help="x,y,w,h of the window frame on screen")
    g.add_argument("--context-json", default="", help="WindowContext JSON, a file path, or - for stdin")


def _parse_rect(text: str):
    if not text:
        return None
    parts = [int(p) for p in text.split(",")]
    if len(parts) != 4:
        raise SystemExit("--frame-rect needs x,y,w,h")
    return tuple(parts)


def context_from_args(args: argparse.Namespace) -> Dict[str, Any]:
    raw: Dict[str, Any] = {}
    cj = args.context_json
    if cj:
        if cj == "-":
            raw = json.loads(sys.stdin.read())
        elif cj.lstrip().startswith("{"):
            raw = json.loads(cj)
        else:
            with open(cj, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
    overrides = {
        "pid": args.pid, "app_id": args.app, "title": args.title,
        "gtk_bus_name": args.bus_name, "gtk_app_path": args.app_path,
        "gtk_window_path": args.window_path, "gtk_menubar_path": args.menubar_path,
        "gtk_app_menu_path": args.app_menu_path,
    }
    for k, v in overrides.items():
        if v:
            raw[k] = v
    rect = _parse_rect(args.frame_rect)
    if rect:
        raw["frame_rect"] = list(rect)
    if args.app and not raw.get("gtk_bus_name") and not args.pid:
        raw.setdefault("gtk_bus_name", args.app)
    return raw


def _service_call(method: str, params: Any, reply: str = "(s)") -> Any:
    from gi.repository import Gio, GLib

    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    return bus.call_sync(DBUS_NAME, DBUS_PATH, DBUS_IFACE, method, params,
                         GLib.VariantType(reply), Gio.DBusCallFlags.NONE, 20000, None)


def _engine():
    from .service import HelpEngine

    return HelpEngine()


def _print_table(items: List[HelpItem]) -> None:
    if not items:
        print("(no results)")
        return
    for it in items:
        flags = ("A" if it.can_activate else "-") + ("P" if it.can_point else "-")
        accel = ("  [%s]" % it.accel) if it.accel else ""
        print("%6.1f  %-6s %s  %s%s" % (it.score, it.kind, flags, it.breadcrumb or it.title, accel))
        if it.description:
            print("                    %s" % it.description)


def cmd_query(args: argparse.Namespace) -> int:
    from .service import HelpEngine

    ctx_json = json.dumps(dict(context_from_args(args), limit=args.limit))
    q = " ".join(args.query)
    if args.via_service:
        (out,) = _service_call("Query", _variant("(ss)", (ctx_json, q))).unpack()
        items = [HelpItem.from_dict(d) for d in json.loads(out)]
    else:
        eng = _engine()
        items = [HelpItem.from_dict(d) for d in json.loads(eng.query(ctx_json, q))]
        if args.verbose and eng.registry.diagnostics:
            for prov, notes in eng.registry.diagnostics.items():
                for n in notes:
                    print("[%s] %s" % (prov, n), file=sys.stderr)
    if args.json:
        print(json.dumps([i.to_dict() for i in items], indent=2))
    else:
        _print_table(items)
    return 0


def _variant(sig: str, value: Any):
    from gi.repository import GLib

    return GLib.Variant(sig, value)


def _item_cmd(method: str, args: argparse.Namespace) -> int:
    ctx_json = json.dumps(context_from_args(args))
    if args.via_service:
        (out,) = _service_call(method.capitalize(), _variant("(ss)", (args.item_id, ctx_json))).unpack()
    else:
        eng = _engine()
        out = getattr(eng, method)(args.item_id, ctx_json)
    print(json.dumps(json.loads(out), indent=2))
    return 0 if json.loads(out).get("ok") else 1


def cmd_status(args: argparse.Namespace) -> int:
    if args.via_service:
        (out,) = _service_call("GetStatus", None).unpack()
    else:
        out = _engine().status()
    st = json.loads(out)
    if args.json:
        print(json.dumps(st, indent=2))
        return 0
    print("ammonite-help %s" % st["version"])
    for p in st["providers"]:
        print("  provider %-6s %s  %s" % (p["name"], "ok " if p["available"] else "OFF", p["detail"]))
    a = st["atspi"]
    print("  AT-SPI2: gi=%s bus=%s toolkit-accessibility=%s IsEnabled=%s" % (
        a["gi_atspi"], a["bus"], a["toolkit_accessibility"], a["is_enabled"]))
    return 0


def cmd_toggle(args: argparse.Namespace) -> int:
    from gi.repository import Gio, GLib

    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    try:
        bus.call_sync(SHELL_DBUS_NAME, SHELL_DBUS_PATH, SHELL_DBUS_IFACE, args.action.capitalize(),
                      None, None, Gio.DBusCallFlags.NONE, 3000, None)
    except GLib.Error as exc:
        print("ammonite-help: cannot reach the Shell extension (%s). Is ammonite-help@webaugur.com enabled?"
              % exc.message, file=sys.stderr)
        return 1
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from .service import serve

    return serve(verbose=args.verbose)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ammonite-help", description="Searchable menus, actions and docs for GNOME")
    p.add_argument("--version", action="version", version="ammonite-help " + __version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="run the com.webaugur.AmmoniteHelp session service")
    s.add_argument("-v", "--verbose", action="store_true")
    s.set_defaults(fn=cmd_serve)

    q = sub.add_parser("query", help="search the menus/actions/widgets/docs of an app")
    _add_context_args(q)
    q.add_argument("query", nargs="*", help="search words (empty lists everything)")
    q.add_argument("--json", action="store_true")
    q.add_argument("--limit", type=int, default=50)
    q.add_argument("--via-service", action="store_true", help="ask the running service instead of working in-process")
    q.add_argument("-v", "--verbose", action="store_true", help="show provider diagnostics")
    q.set_defaults(fn=cmd_query)

    for name, helptext in (("activate", "perform an item (by id from query --json)"),
                           ("reveal", "open parent menus and print the item's screen rectangle")):
        a = sub.add_parser(name, help=helptext)
        _add_context_args(a)
        a.add_argument("item_id")
        a.add_argument("--via-service", action="store_true")
        a.set_defaults(fn=lambda ns, n=name: _item_cmd(n, ns))

    t = sub.add_parser("toggle", help="toggle the GNOME Shell help HUD (extension must be enabled)")
    t.add_argument("action", nargs="?", default="toggle", choices=["toggle", "show", "hide"])
    t.set_defaults(fn=cmd_toggle)

    st = sub.add_parser("status", help="show providers and AT-SPI2 status")
    st.add_argument("--json", action="store_true")
    st.add_argument("--via-service", action="store_true")
    st.set_defaults(fn=cmd_status)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.fn(args) or 0)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print("ammonite-help: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
