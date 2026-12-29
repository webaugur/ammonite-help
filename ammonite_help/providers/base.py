"""Provider ABC and the registry that merges, ranks and dispatches."""

from __future__ import annotations

import abc
import time
from typing import Any, Dict, List, Optional, Tuple

from ..coords import to_screen
from ..model import Bounds, HelpItem, WindowContext
from ..ranking import normalize, rank

# Order in which providers are asked to activate / reveal a merged item.
ACTIVATE_ORDER = ("gtk", "atspi", "docs")
REVEAL_ORDER = ("atspi", "gtk")


class HelpProvider(abc.ABC):
    """A source of help items.  Implement this to extend ammonite-help."""

    #: unique short name, e.g. "gtk", "atspi", "docs"
    name: str = ""
    #: coordinate space of the bounds this provider reports
    coords_space: str = "screen"

    def __init__(self) -> None:
        #: human-readable, non-fatal remarks from the last discover()
        self.notes: List[str] = []

    def available(self) -> Tuple[bool, str]:
        """(usable?, detail) - used by GetStatus."""
        return True, ""

    @abc.abstractmethod
    def discover(self, ctx: WindowContext) -> List[HelpItem]:
        """Return every item this provider can offer for the window."""

    def search(self, ctx: WindowContext, query: str) -> List[HelpItem]:
        """Optional query-dependent extras (e.g. apropos).  Default: none."""
        return []

    def lookup(self, item_id: str, ctx: WindowContext) -> Optional[HelpItem]:
        """Optional: resolve a search-only item by id."""
        return None

    @abc.abstractmethod
    def activate(self, item_id: str, ctx: WindowContext) -> Dict[str, Any]:
        """Perform the item.  Return {"ok": bool, "error"?: str, ...}."""

    def reveal(self, item_id: str, ctx: WindowContext) -> Optional[Bounds]:
        """Make the item visible (open parent menus) and return its bounds
        in this provider's coords_space, or None if it cannot be located."""
        return None


def merge_key(item: HelpItem) -> str:
    crumb = item.breadcrumb or item.title
    parts = [normalize(p) for p in crumb.split("\u2192")]
    return "\u2192".join(p for p in parts if p)


def merge_items(items: List[HelpItem]) -> List[HelpItem]:
    """Merge items describing the same thing from different providers.

    org.gtk.Menus gives labels, hierarchy, accelerators and the action;
    org.gtk.Actions gives enablement/state (already folded in by the gtk
    provider); AT-SPI2 adds live widget bounds.  Only menu/widget items with a
    breadcrumb are merged, and only across providers.
    """
    merged: List[HelpItem] = []
    by_key: Dict[str, List[HelpItem]] = {}
    for it in items:
        if it.kind not in ("menu", "widget") or not it.breadcrumb:
            merged.append(it)
            continue
        key = merge_key(it)
        group = by_key.setdefault(key, [])
        target = None
        for cand in group:
            if it.provider not in cand.sources:
                target = cand
                break
        if target is None:
            group.append(it)
            merged.append(it)
            continue
        _fold(target, it)
    return merged


def _fold(primary: HelpItem, other: HelpItem) -> None:
    # Prefer the item that knows the action as the primary identity.
    if other.action_name and not primary.action_name:
        primary.id, other.id = other.id, primary.id
        primary.action_name, primary.target_value = other.action_name, other.target_value
        primary.kind = other.kind
        primary.provider = other.provider
        primary.can_activate = other.can_activate
        primary.title = other.title or primary.title
        other.action_name = ""
    primary.sources.update(other.sources)
    if primary.bounds is None and other.bounds is not None:
        primary.bounds = other.bounds
        primary.coords_space = other.coords_space
    primary.can_point = primary.can_point or other.can_point
    if not primary.action_name:
        primary.can_activate = primary.can_activate or other.can_activate
    if not primary.accel and other.accel:
        primary.accel = other.accel
    if not primary.description and other.description:
        primary.description = other.description


class ProviderRegistry:
    def __init__(self, cache_ttl: float = 3.0) -> None:
        self._providers: List[HelpProvider] = []
        self._cache: Dict[Tuple, Tuple[float, List[HelpItem]]] = {}
        self.cache_ttl = cache_ttl
        self._found: Dict[str, HelpItem] = {}
        #: provider name -> notes / errors from the last discovery
        self.diagnostics: Dict[str, List[str]] = {}

    # -- registration ---------------------------------------------------
    def register(self, provider: HelpProvider) -> "ProviderRegistry":
        if not provider.name:
            raise ValueError("provider needs a name")
        if self.get(provider.name) is not None:
            raise ValueError("duplicate provider " + provider.name)
        self._providers.append(provider)
        return self

    def get(self, name: str) -> Optional[HelpProvider]:
        for p in self._providers:
            if p.name == name:
                return p
        return None

    @property
    def providers(self) -> List[HelpProvider]:
        return list(self._providers)

    # -- discovery ------------------------------------------------------
    def invalidate(self) -> None:
        self._cache.clear()

    def discover(self, ctx: WindowContext, fresh: bool = False) -> List[HelpItem]:
        key = ctx.cache_key()
        now = time.monotonic()
        hit = self._cache.get(key)
        if hit and not fresh and now - hit[0] < self.cache_ttl:
            return [_clone(i) for i in hit[1]]
        raw: List[HelpItem] = []
        self.diagnostics = {}
        for p in self._providers:
            try:
                raw.extend(p.discover(ctx))
                if p.notes:
                    self.diagnostics[p.name] = list(p.notes)
            except Exception as exc:  # a broken provider must never break help
                self.diagnostics.setdefault(p.name, []).append(
                    "error: %s: %s" % (type(exc).__name__, exc)
                )
        items = merge_items(raw)
        self._cache[key] = (now, [_clone(i) for i in items])
        return items

    def query(self, ctx: WindowContext, query: str, limit: int = 50) -> List[HelpItem]:
        items = self.discover(ctx)
        if len(normalize(query)) >= 3:
            for p in self._providers:
                try:
                    extra = p.search(ctx, query)
                    if len(self._found) > 500:
                        self._found.clear()
                    self._found.update((i.id, i) for i in extra)
                    items.extend(extra)
                except Exception as exc:
                    self.diagnostics.setdefault(p.name, []).append(
                        "search error: %s: %s" % (type(exc).__name__, exc)
                    )
        return rank(items, query, limit)

    def find(self, item_id: str, ctx: WindowContext) -> Optional[HelpItem]:
        for it in self.discover(ctx):
            if it.id == item_id or item_id in it.sources.values():
                return it
        if item_id in self._found:
            return self._found[item_id]
        for p in self._providers:
            try:
                it = p.lookup(item_id, ctx)
            except Exception:
                it = None
            if it is not None:
                return it
        return None

    # -- actions ----------------------------------------------------------
    def activate(self, item_id: str, ctx: WindowContext) -> Dict[str, Any]:
        item = self.find(item_id, ctx)
        if item is None:
            return {"ok": False, "error": "unknown item: " + item_id}
        if not item.can_activate and not item.can_point:
            return {"ok": False, "error": "item is not available right now (disabled?): " + item.title}
        errors: List[str] = []
        order = sorted(
            item.sources.items(),
            key=lambda kv: ACTIVATE_ORDER.index(kv[0]) if kv[0] in ACTIVATE_ORDER else 99,
        )
        for pname, sid in order:
            p = self.get(pname)
            if p is None:
                continue
            try:
                res = p.activate(sid, ctx)
            except Exception as exc:
                res = {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}
            if res.get("ok"):
                self.invalidate()
                res.setdefault("via", pname)
                return res
            errors.append("%s: %s" % (pname, res.get("error", "failed")))
        return {"ok": False, "error": "; ".join(errors) or "nothing could activate this item"}

    def reveal(self, item_id: str, ctx: WindowContext) -> Dict[str, Any]:
        item = self.find(item_id, ctx)
        if item is None:
            return {"ok": False, "error": "unknown item: " + item_id}
        order = sorted(
            item.sources.items(),
            key=lambda kv: REVEAL_ORDER.index(kv[0]) if kv[0] in REVEAL_ORDER else 99,
        )
        errors: List[str] = []
        for pname, sid in order:
            p = self.get(pname)
            if p is None:
                continue
            try:
                b = p.reveal(sid, ctx)
            except Exception as exc:
                errors.append("%s: %s" % (pname, exc))
                continue
            if b is not None and b[2] > 0 and b[3] > 0:
                screen, translated = to_screen(b, p.coords_space, ctx)
                self.invalidate()
                return {
                    "ok": True,
                    "via": pname,
                    "rect": {"x": screen[0], "y": screen[1], "width": screen[2], "height": screen[3]},
                    "raw": {"x": b[0], "y": b[1], "width": b[2], "height": b[3]},
                    "coords_space": "screen",
                    "translated": translated,
                }
        return {"ok": False, "error": "; ".join(errors) or "no bounds available for this item"}

    def status(self) -> List[Dict[str, Any]]:
        out = []
        for p in self._providers:
            ok, detail = p.available()
            out.append({"name": p.name, "available": ok, "detail": detail})
        return out


def _clone(item: HelpItem) -> HelpItem:
    return HelpItem.from_dict(item.to_dict())
