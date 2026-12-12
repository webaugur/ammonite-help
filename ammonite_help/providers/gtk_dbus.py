"""org.gtk.Menus + org.gtk.Actions provider.

GTK (and many GApplication based) programs export their menu models and
action groups on the session bus.  We read the menu tree (labels, accels,
sections, submenus), read action enablement/state, and activate actions via
org.gtk.Actions.Activate - no toolkit accessibility needed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from ..model import HelpItem, WindowContext
from ..ranking import clean_label
from .base import HelpProvider

ARROW = " \u2192 "
MAX_DEPTH = 16
MAX_GROUP_ROUNDS = 32


# ---------------------------------------------------------------------------
# Pure parsing helpers (unit-testable without a bus)
# ---------------------------------------------------------------------------

@dataclass
class MenuEntry:
    label: str
    trail: List[str]  # submenu labels leading to this entry (no leaf label)
    action: str = ""  # e.g. "app.quit" / "win.save-as"
    target: Any = None
    accel: str = ""
    root: str = "menubar"  # menubar | appmenu

    @property
    def breadcrumb(self) -> str:
        return ARROW.join(self.trail + [self.label])


MenuMap = Dict[Tuple[int, int], List[Dict[str, Any]]]


def parse_menu_tree(menus: MenuMap, root: Tuple[int, int] = (0, 0), root_name: str = "menubar") -> List[MenuEntry]:
    """Flatten a Start()-style menu map into leaf entries with breadcrumbs.

    menus maps (group, menu) -> list of item attribute dicts.  Items with
    ':section' are inlined (their label is a heading, not part of the path);
    items with ':submenu' add their label to the trail.
    """
    out: List[MenuEntry] = []

    def walk(mid: Tuple[int, int], trail: List[str], path: Tuple) -> None:
        if len(trail) > MAX_DEPTH or mid in path:
            return
        for item in menus.get(mid, []):
            if ":section" in item:
                walk(tuple(item[":section"]), trail, path + (mid,))
            elif ":submenu" in item:
                label = clean_label(str(item.get("label", "")))
                walk(tuple(item[":submenu"]), trail + ([label] if label else []), path + (mid,))
            else:
                label = clean_label(str(item.get("label", "")))
                if not label:
                    continue
                out.append(
                    MenuEntry(
                        label=label,
                        trail=list(trail),
                        action=str(item.get("action", "") or ""),
                        target=item.get("target"),
                        accel=str(item.get("accel", "") or ""),
                        root=root_name,
                    )
                )

    walk(root, [], ())
    return out


@dataclass
class ActionInfo:
    enabled: bool
    ptype: str  # GVariant type string of the parameter, "" if none
    state: Any = None
    has_state: bool = False


def parse_describe_all(raw: Dict[str, Tuple[bool, str, List[Any]]]) -> Dict[str, ActionInfo]:
    out: Dict[str, ActionInfo] = {}
    for name, (enabled, ptype, state) in raw.items():
        out[name] = ActionInfo(
            enabled=bool(enabled),
            ptype=ptype or "",
            state=state[0] if state else None,
            has_state=bool(state),
        )
    return out


def split_action(action: str) -> Tuple[str, str]:
    """'app.quit' -> ('app', 'quit'); bare names default to the app scope."""
    if "." in action:
        scope, _, name = action.partition(".")
        return scope, name
    return "app", action


def humanize(name: str) -> str:
    words = re.split(r"[-_.]+", name)
    return " ".join(w[:1].upper() + w[1:] for w in words if w)


def _state_description(info: Optional[ActionInfo], target: Any) -> str:
    if info is None or not info.has_state:
        return ""
    if isinstance(info.state, bool):
        return "Checked" if info.state else "Unchecked"
    if target is not None and info.state == target:
        return "Selected"
    return ""


def build_items(
    menu_entries: List[MenuEntry],
    actions: Dict[str, Dict[str, ActionInfo]],
    actions_known: Dict[str, bool],
    meta: Optional[Dict[str, Dict[str, Any]]] = None,
) -> List[HelpItem]:
    """Join menu entries with action info; add menu-less actions.

    actions is {scope: {name: ActionInfo}}; actions_known[scope] says whether
    that scope's DescribeAll succeeded.  meta (optional) is filled with
    item_id -> {scope, name, target, ptype} for activation.
    """
    items: List[HelpItem] = []
    used: set = set()
    seen_ids: Dict[str, int] = {}
    meta = meta if meta is not None else {}

    def unique(base: str) -> str:
        n = seen_ids.get(base, 0) + 1
        seen_ids[base] = n
        return base if n == 1 else "%s#%d" % (base, n)

    for e in menu_entries:
        scope, name = split_action(e.action) if e.action else ("", "")
        info = actions.get(scope, {}).get(name) if scope else None
        known = actions_known.get(scope, False) if scope else False
        if e.action:
            used.add((scope, name))
        if not e.action:
            can = False
        elif known:
            can = bool(info and info.enabled and (info.ptype == "" or e.target is not None))
        else:
            can = True  # cannot verify; be optimistic
        desc = _state_description(info, e.target)
        if e.action and known and info is None:
            desc = (desc + "; " if desc else "") + "action not exported"
        if info is not None and not info.enabled:
            desc = (desc + "; " if desc else "") + "disabled"
        iid = unique("gtk:" + e.breadcrumb)
        meta[iid] = {"scope": scope, "name": name, "target": e.target, "ptype": info.ptype if info else ""}
        items.append(
            HelpItem(
                id=iid,
                title=e.label,
                breadcrumb=e.breadcrumb,
                kind="menu",
                provider="gtk",
                accel=e.accel,
                action_name=e.action,
                target_value=e.target,
                can_activate=can,
                can_point=False,
                description=desc,
            )
        )

    labels = {"app": "Application", "win": "Window"}
    for scope, table in actions.items():
        for name, info in sorted(table.items()):
            if (scope, name) in used:
                continue
            title = humanize(name)
            crumb = "%s Actions%s%s" % (labels.get(scope, scope.title()), ARROW, title)
            desc = "action %s.%s" % (scope, name)
            can = info.enabled and info.ptype == ""
            if info.ptype:
                desc += " (needs parameter %s)" % info.ptype
            if not info.enabled:
                desc += " (disabled)"
            iid = unique("gtk:action:%s.%s" % (scope, name))
            meta[iid] = {"scope": scope, "name": name, "target": None, "ptype": info.ptype}
            items.append(
                HelpItem(
                    id=iid,
                    title=title,
                    breadcrumb=crumb,
                    kind="action",
                    provider="gtk",
                    action_name="%s.%s" % (scope, name),
                    can_activate=can,
                    description=desc,
                )
            )
    return items


# ---------------------------------------------------------------------------
# D-Bus plumbing
# ---------------------------------------------------------------------------

class GtkDbusProvider(HelpProvider):
    name = "gtk"
    coords_space = "screen"

    def __init__(self, bus: Any = None, timeout_ms: int = 1500) -> None:
        super().__init__()
        self._bus = bus
        self.timeout_ms = timeout_ms
        self._meta: Dict[Tuple, Dict[str, Dict[str, Any]]] = {}

    # -- connection -----------------------------------------------------
    def bus(self) -> Any:
        if self._bus is None:
            from gi.repository import Gio

            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        return self._bus

    def available(self) -> Tuple[bool, str]:
        try:
            self.bus()
            return True, "session bus connected"
        except Exception as exc:
            return False, "no session bus: %s" % exc

    def _call(self, bus_name: str, path: str, iface: str, method: str, params: Any, reply: Optional[str]) -> Any:
        from gi.repository import Gio, GLib

        return self.bus().call_sync(
            bus_name,
            path,
            iface,
            method,
            params,
            GLib.VariantType(reply) if reply else None,
            Gio.DBusCallFlags.NONE,
            self.timeout_ms,
            None,
        )

    # -- menus ------------------------------------------------------------
    def fetch_menu_map(self, bus_name: str, path: str) -> MenuMap:
        """Subscribe (Start) to groups until every referenced menu is loaded."""
        from gi.repository import GLib

        menus: MenuMap = {}
        subscribed: List[int] = []
        pending = [0]
        try:
            for _ in range(MAX_GROUP_ROUNDS):
                pending = [g for g in pending if g not in subscribed]
                if not pending:
                    break
                subscribed.extend(pending)
                res = self._call(
                    bus_name, path, "org.gtk.Menus", "Start",
                    GLib.Variant("(au)", (pending,)), "(a(uuaa{sv}))",
                )
                (content,) = res.unpack()
                wanted: List[int] = []
                for group, menu, items in content:
                    menus[(group, menu)] = items
                    for it in items:
                        for k in (":section", ":submenu"):
                            if k in it:
                                wanted.append(it[k][0])
                pending = sorted(set(wanted))
        finally:
            if subscribed:
                try:
                    self._call(
                        bus_name, path, "org.gtk.Menus", "End",
                        GLib.Variant("(au)", (subscribed,)), None,
                    )
                except Exception:
                    pass
        return menus

    def describe_actions(self, bus_name: str, path: str) -> Dict[str, ActionInfo]:
        res = self._call(bus_name, path, "org.gtk.Actions", "DescribeAll", None, "(a{s(bgav)})")
        (raw,) = res.unpack()
        return parse_describe_all(raw)

    # -- provider API -------------------------------------------------------
    def _menu_paths(self, ctx: WindowContext) -> List[Tuple[str, str]]:
        paths: List[Tuple[str, str]] = []
        if ctx.gtk_menubar_path:
            paths.append(("menubar", ctx.gtk_menubar_path))
        if ctx.gtk_app_menu_path:
            paths.append(("appmenu", ctx.gtk_app_menu_path))
        if not paths and ctx.gtk_app_path:
            base = ctx.gtk_app_path.rstrip("/")
            paths = [("menubar", base + "/menus/menubar"), ("appmenu", base + "/menus/appmenu")]
        return paths

    def discover(self, ctx: WindowContext) -> List[HelpItem]:
        self.notes = []
        if not ctx.gtk_bus_name:
            self.notes.append("no GTK bus name for this window (not a GApplication/GTK app?)")
            return []
        entries: List[MenuEntry] = []
        for root_name, path in self._menu_paths(ctx):
            try:
                menus = self.fetch_menu_map(ctx.gtk_bus_name, path)
                entries.extend(parse_menu_tree(menus, (0, 0), root_name))
            except Exception as exc:
                self.notes.append("org.gtk.Menus at %s unavailable: %s" % (path, _short(exc)))
        actions: Dict[str, Dict[str, ActionInfo]] = {}
        known: Dict[str, bool] = {}
        for scope, path in (("app", ctx.gtk_app_path), ("win", ctx.gtk_window_path)):
            if not path:
                continue
            try:
                actions[scope] = self.describe_actions(ctx.gtk_bus_name, path)
                known[scope] = True
            except Exception as exc:
                known[scope] = False
                self.notes.append("org.gtk.Actions at %s unavailable: %s" % (path, _short(exc)))
        meta: Dict[str, Dict[str, Any]] = {}
        items = build_items(entries, actions, known, meta)
        self._meta[ctx.cache_key()] = meta
        return items

    def _scope_path(self, ctx: WindowContext, scope: str) -> str:
        if scope == "win":
            return ctx.gtk_window_path
        return ctx.gtk_app_path

    def activate(self, item_id: str, ctx: WindowContext) -> Dict[str, Any]:
        from gi.repository import GLib

        meta = self._meta.get(ctx.cache_key(), {})
        if item_id not in meta:
            self.discover(ctx)
            meta = self._meta.get(ctx.cache_key(), {})
        m = meta.get(item_id)
        if not m or not m["name"]:
            return {"ok": False, "error": "item has no action: " + item_id}
        path = self._scope_path(ctx, m["scope"])
        if not path:
            return {"ok": False, "error": "no object path for scope " + m["scope"]}
        params: List[Any] = []
        if m["target"] is not None:
            ptype = m["ptype"]
            try:
                params = [GLib.Variant(ptype, m["target"]) if ptype else _guess_variant(m["target"])]
            except Exception as exc:
                return {"ok": False, "error": "bad target value: %s" % exc}
        elif m["ptype"]:
            return {"ok": False, "error": "action needs a parameter of type " + m["ptype"]}
        try:
            self._call(
                ctx.gtk_bus_name, path, "org.gtk.Actions", "Activate",
                GLib.Variant("(sava{sv})", (m["name"], params, {})), None,
            )
        except Exception as exc:
            return {"ok": False, "error": _short(exc)}
        return {"ok": True, "action": "%s.%s" % (m["scope"], m["name"])}


def _guess_variant(value: Any) -> Any:
    from gi.repository import GLib

    if isinstance(value, bool):
        return GLib.Variant("b", value)
    if isinstance(value, int):
        return GLib.Variant("i", value)
    if isinstance(value, float):
        return GLib.Variant("d", value)
    return GLib.Variant("s", str(value))


def _short(exc: Exception) -> str:
    msg = str(exc)
    msg = re.sub(r"^GDBus\.Error:", "", msg)
    return msg.strip()[:200]
