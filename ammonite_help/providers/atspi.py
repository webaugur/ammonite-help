"""AT-SPI2 provider: live widget tree, bounds and click-through.

The tree walk is written against a tiny node interface (AtspiNode) so it can
be unit-tested with fakes; GiNode adapts real Atspi.Accessible objects.
Everything is bounded (nodes, depth, wall-clock) so Electron/Chrome windows
with enormous trees cannot hang the service.
"""

from __future__ import annotations

import hashlib
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..model import Bounds, HelpItem, WindowContext
from ..ranking import normalize
from .base import HelpProvider

ARROW = " \u2192 "

MENU_ITEM_ROLES = {"menu-item", "check-menu-item", "radio-menu-item", "tearoff-menu-item"}
# Role nicks differ a little between at-spi2-core versions ("button" vs "push-button").
WIDGET_ROLES = {
    "button", "push-button", "toggle-button", "check-box", "checkbox", "radio-button",
    "combo-box", "page-tab", "tab", "switch", "list-item", "link", "spin-button",
}
MENU_CONTAINER_ROLES = {"menu", "menu-bar", "popup-menu"}
CRUMB_ROLES = {"tool-bar": "Toolbar", "header": "Headerbar", "dialog": "Dialog", "alert": "Alert"}
PREFERRED_ACTIONS = ("click", "press", "activate", "toggle", "select", "open", "jump")
CHECKED_ROLES = {"check-menu-item", "radio-menu-item", "check-box", "checkbox", "radio-button",
                 "toggle-button", "switch"}

MAX_NODES = 2500
MAX_DEPTH = 20
TIME_BUDGET = 2.5


class AtspiNode:
    """Interface the walker needs.  GiNode implements it for real widgets."""

    role: str = ""
    name: str = ""
    description: str = ""
    showing: bool = True
    checked: Optional[bool] = None

    def children(self) -> List["AtspiNode"]:
        return []

    def extents(self, space: str = "screen") -> Optional[Bounds]:
        return None

    def actions(self) -> List[str]:
        return []

    def do_action(self, name: str) -> bool:
        return False


def _sig(path: List[Tuple[str, str, int]]) -> str:
    raw = "/".join("%s:%s:%d" % p for p in path)
    return "atspi:" + hashlib.sha1(raw.encode("utf-8", "replace")).hexdigest()[:12]


class Collected:
    """Walk result: items plus the live nodes needed for activate/reveal."""

    def __init__(self) -> None:
        self.items: List[HelpItem] = []
        self.live: Dict[str, Tuple[AtspiNode, List[AtspiNode]]] = {}
        self.truncated = False
        self.visited = 0


def collect(
    root: AtspiNode,
    max_nodes: int = MAX_NODES,
    max_depth: int = MAX_DEPTH,
    time_budget: float = TIME_BUDGET,
    clock: Callable[[], float] = time.monotonic,
) -> Collected:
    out = Collected()
    deadline = clock() + time_budget
    seen_ids: Dict[str, int] = {}

    def visit(node: AtspiNode, depth: int, crumbs: List[str], menu_chain: List[AtspiNode],
              in_menu: bool, path: List[Tuple[str, str, int]]) -> None:
        if out.visited >= max_nodes or clock() > deadline:
            out.truncated = True
            return
        out.visited += 1
        role = node.role
        name = (node.name or "").strip()
        menuish = role in MENU_CONTAINER_ROLES or role in MENU_ITEM_ROLES
        if not node.showing and not (menuish or in_menu):
            return

        if role in MENU_ITEM_ROLES or role in WIDGET_ROLES:
            if name:
                is_menu = role in MENU_ITEM_ROLES
                parts = list(crumbs)
                if not is_menu and not parts:
                    parts = ["Window"]
                base = _sig(path)
                n = seen_ids.get(base, 0) + 1
                seen_ids[base] = n
                iid = base if n == 1 else "%s#%d" % (base, n)
                b = node.extents("screen") if node.showing else None
                acts = node.actions()
                desc_bits = []
                if node.checked is not None and role in CHECKED_ROLES:
                    desc_bits.append("Checked" if node.checked else "Unchecked")
                if node.description:
                    desc_bits.append(node.description)
                item = HelpItem(
                    id=iid,
                    title=name,
                    breadcrumb=ARROW.join(parts + [name]),
                    kind="menu" if is_menu else "widget",
                    provider="atspi",
                    bounds=b if b and b[2] > 0 and b[3] > 0 else None,
                    coords_space="screen",
                    can_activate=bool(acts),
                    can_point=True,
                    description="; ".join(desc_bits),
                )
                out.items.append(item)
                out.live[iid] = (node, list(menu_chain))

        # descend
        if depth >= max_depth:
            out.truncated = True
            return
        child_crumbs = crumbs
        child_chain = menu_chain
        child_in_menu = in_menu or menuish
        if role in ("menu", "popup-menu") and name:
            if not crumbs or crumbs[-1] != name:
                child_crumbs = crumbs + [name]
            child_chain = menu_chain + [node]
        elif role in CRUMB_ROLES:
            label = name or CRUMB_ROLES[role]
            if not crumbs or crumbs[-1] != label:
                child_crumbs = crumbs + [label]
        elif role == "menu":
            child_chain = menu_chain + [node]
        if role in ("menu", "popup-menu") and not name:
            child_chain = menu_chain + [node]
        for idx, child in enumerate(node.children()):
            visit(child, depth + 1, child_crumbs, child_chain, child_in_menu,
                  path + [(child.role, (child.name or "")[:40], idx)])
            if out.visited >= max_nodes or clock() > deadline:
                out.truncated = True
                return

    visit(root, 0, [], [], False, [(root.role, (root.name or "")[:40], 0)])
    return out


def press(node: AtspiNode) -> bool:
    acts = node.actions()
    for want in PREFERRED_ACTIONS:
        if want in acts:
            return node.do_action(want)
    if acts:
        return node.do_action(acts[0])
    return False


# ---------------------------------------------------------------------------
# Real AT-SPI via PyGObject
# ---------------------------------------------------------------------------

def load_atspi() -> Tuple[Any, str]:
    """Return (Atspi module or None, detail)."""
    try:
        import gi

        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi

        return Atspi, "gir1.2-atspi-2.0 available"
    except Exception as exc:
        return None, "gir1.2-atspi-2.0 not importable: %s" % exc


class GiNode(AtspiNode):
    def __init__(self, atspi: Any, acc: Any) -> None:
        self._atspi = atspi
        self._acc = acc
        try:
            self.role = acc.get_role().value_nick
        except Exception:
            self.role = ""
        try:
            self.name = acc.get_name() or ""
        except Exception:
            self.name = ""
        try:
            self.description = acc.get_description() or ""
        except Exception:
            self.description = ""
        self.showing = True
        self.checked = None
        try:
            ss = acc.get_state_set()
            self.showing = bool(ss.contains(atspi.StateType.SHOWING))
            if ss.contains(atspi.StateType.CHECKABLE) or ss.contains(atspi.StateType.CHECKED):
                self.checked = bool(ss.contains(atspi.StateType.CHECKED))
        except Exception:
            pass

    def children(self) -> List[AtspiNode]:
        out: List[AtspiNode] = []
        try:
            n = self._acc.get_child_count()
        except Exception:
            return out
        for i in range(min(n, 400)):
            try:
                c = self._acc.get_child_at_index(i)
            except Exception:
                continue
            if c is not None:
                out.append(GiNode(self._atspi, c))
        return out

    def extents(self, space: str = "screen") -> Optional[Bounds]:
        ct = self._atspi.CoordType.SCREEN if space == "screen" else self._atspi.CoordType.WINDOW
        try:
            r = self._atspi.Component.get_extents(self._acc, ct)
        except Exception:
            return None
        if r.x < -100000 or r.y < -100000:  # toolkits report INT_MIN for "nowhere"
            return None
        return (int(r.x), int(r.y), int(r.width), int(r.height))

    def actions(self) -> List[str]:
        names: List[str] = []
        try:
            n = self._atspi.Action.get_n_actions(self._acc)
            for i in range(n):
                names.append((self._atspi.Action.get_action_name(self._acc, i) or "").lower())
        except Exception:
            pass
        return names

    def do_action(self, name: str) -> bool:
        try:
            acts = self.actions()
            if name in acts:
                return bool(self._atspi.Action.do_action(self._acc, acts.index(name)))
        except Exception:
            pass
        return False


def a11y_status() -> Dict[str, Any]:
    """Read-only report on the accessibility stack."""
    info: Dict[str, Any] = {"gi_atspi": False, "bus": False, "toolkit_accessibility": None,
                            "is_enabled": None, "detail": ""}
    atspi, detail = load_atspi()
    info["gi_atspi"] = atspi is not None
    info["detail"] = detail
    try:
        from gi.repository import Gio, GLib

        src = Gio.SettingsSchemaSource.get_default()
        if src is not None and src.lookup("org.gnome.desktop.interface", True) is not None:
            s = Gio.Settings.new("org.gnome.desktop.interface")
            info["toolkit_accessibility"] = s.get_boolean("toolkit-accessibility")
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        try:
            r = bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress", None,
                              GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE, 1000, None)
            info["bus"] = bool(r.unpack()[0])
        except Exception as exc:
            info["detail"] += "; org.a11y.Bus unavailable: %s" % str(exc)[:100]
        try:
            r = bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", "Get",
                              GLib.Variant("(ss)", ("org.a11y.Status", "IsEnabled")),
                              GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 1000, None)
            info["is_enabled"] = bool(r.unpack()[0])
        except Exception:
            pass
    except Exception as exc:
        info["detail"] += "; status error: %s" % exc
    return info


class AtspiProvider(HelpProvider):
    name = "atspi"
    coords_space = "screen"

    def __init__(self, settle_ms: int = 150, max_nodes: int = MAX_NODES, time_budget: float = TIME_BUDGET) -> None:
        super().__init__()
        self.settle_ms = settle_ms
        self.max_nodes = max_nodes
        self.time_budget = time_budget
        self._atspi: Any = None
        self._inited = False
        self._live: Dict[str, Tuple[AtspiNode, List[AtspiNode]]] = {}
        self._live_key: Optional[Tuple] = None

    # -- availability ------------------------------------------------------
    def _load(self) -> Any:
        if self._atspi is None:
            self._atspi, _ = load_atspi()
        if self._atspi is not None and not self._inited:
            try:
                self._atspi.init()
            except Exception:
                pass
            self._inited = True
        return self._atspi

    def available(self) -> Tuple[bool, str]:
        st = a11y_status()
        if not st["gi_atspi"]:
            return False, st["detail"]
        if not st["bus"]:
            return False, "accessibility bus not running (" + st["detail"] + ")"
        extra = ""
        if st["toolkit_accessibility"] is False and not st["is_enabled"]:
            extra = " (toolkit-accessibility is off; apps may not publish widget trees until an AT client enables it)"
        return True, "AT-SPI2 bus reachable" + extra

    # -- window lookup -----------------------------------------------------
    def find_window_root(self, ctx: WindowContext) -> Optional[AtspiNode]:
        atspi = self._load()
        if atspi is None:
            self.notes.append("gir1.2-atspi-2.0 not installed")
            return None
        desktop = atspi.get_desktop(0)
        want_names = {normalize(x) for x in (ctx.app_id, ctx.wm_class, ctx.app_id.split(".")[-1] if ctx.app_id else "") if x}
        app = None
        for i in range(desktop.get_child_count()):
            try:
                cand = desktop.get_child_at_index(i)
            except Exception:
                continue
            if cand is None:
                continue
            try:
                if ctx.pid and cand.get_process_id() == ctx.pid:
                    app = cand
                    break
            except Exception:
                pass
            if app is None and want_names:
                try:
                    if normalize(cand.get_name() or "") in want_names:
                        app = cand
                except Exception:
                    pass
        if app is None:
            self.notes.append("application not found on the AT-SPI2 bus (pid=%s)" % ctx.pid)
            return None
        best = None
        title = normalize(ctx.title)
        for i in range(app.get_child_count()):
            try:
                w = app.get_child_at_index(i)
            except Exception:
                continue
            if w is None:
                continue
            node = GiNode(atspi, w)
            if node.role not in ("frame", "window", "dialog", "alert", "file-chooser", "application"):
                continue
            if title and normalize(node.name) == title:
                return node
            if best is None and node.showing:
                best = node
            try:
                if w.get_state_set().contains(atspi.StateType.ACTIVE):
                    best = node
            except Exception:
                pass
        if best is None:
            self.notes.append("no showing window found for the application")
        return best

    # -- provider API -------------------------------------------------------
    def discover(self, ctx: WindowContext) -> List[HelpItem]:
        self.notes = []
        root = self.find_window_root(ctx)
        if root is None:
            return []
        res = collect(root, max_nodes=self.max_nodes, time_budget=self.time_budget)
        self._live = res.live
        self._live_key = ctx.cache_key()
        if res.truncated:
            self.notes.append("tree walk truncated after %d nodes" % res.visited)
        return res.items

    def _ensure(self, item_id: str, ctx: WindowContext) -> Optional[Tuple[AtspiNode, List[AtspiNode]]]:
        if self._live_key != ctx.cache_key() or item_id not in self._live:
            self.discover(ctx)
        return self._live.get(item_id)

    def activate(self, item_id: str, ctx: WindowContext) -> Dict[str, Any]:
        entry = self._ensure(item_id, ctx)
        if entry is None:
            return {"ok": False, "error": "item no longer present in the accessibility tree"}
        node, _chain = entry
        # menu items inside collapsed menus need their parents opened first
        if not node.showing:
            self.reveal(item_id, ctx)
        if press(node):
            return {"ok": True, "action": "atspi"}
        return {"ok": False, "error": "no activatable AT-SPI action"}

    def reveal(self, item_id: str, ctx: WindowContext) -> Optional[Bounds]:
        entry = self._ensure(item_id, ctx)
        if entry is None:
            return None
        node, chain = entry

        def now_bounds() -> Optional[Bounds]:
            b = node.extents("screen")
            return b if b and b[2] > 0 and b[3] > 0 else None

        if node.showing and now_bounds():
            return now_bounds()
        for parent in chain:  # outermost -> innermost
            press(parent)
            time.sleep(self.settle_ms / 1000.0)
            fresh = _refresh(node)
            if fresh is not None and fresh.showing and fresh.extents("screen"):
                node = fresh
                break
        b = _refresh_bounds(node)
        return b


def _refresh(node: AtspiNode) -> Optional[AtspiNode]:
    """Re-read state for a GiNode (showing flag is cached at construction)."""
    if isinstance(node, GiNode):
        return GiNode(node._atspi, node._acc)
    return node


def _refresh_bounds(node: AtspiNode) -> Optional[Bounds]:
    n = _refresh(node)
    if n is None:
        return None
    b = n.extents("screen")
    return b if b and b[2] > 0 and b[3] > 0 else None
