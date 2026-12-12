"""Data model shared by every provider, the service and the Shell extension."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

Bounds = Tuple[int, int, int, int]  # (x, y, width, height)

KINDS = ("menu", "action", "widget", "doc")
COORD_SPACES = ("screen", "window")


def as_bounds(value: Any) -> Optional[Bounds]:
    """Accept (x, y, w, h), [x, y, w, h] or {"x","y","width","height"}."""
    if value is None:
        return None
    try:
        if isinstance(value, dict):
            return (
                int(value.get("x", 0)),
                int(value.get("y", 0)),
                int(value.get("width", value.get("w", 0))),
                int(value.get("height", value.get("h", 0))),
            )
        x, y, w, h = value
        return (int(x), int(y), int(w), int(h))
    except (TypeError, ValueError):
        return None


def bounds_to_dict(b: Optional[Bounds]) -> Optional[Dict[str, int]]:
    if b is None:
        return None
    return {"x": b[0], "y": b[1], "width": b[2], "height": b[3]}


def _s(value: Any) -> str:
    return "" if value is None else str(value)


@dataclass
class WindowContext:
    """What we know about the window help is being requested for.

    Everything here can be captured from Meta.Window in the Shell extension
    (get_pid, get_wm_class, get_title, get_frame_rect, get_gtk_* ...).
    """

    pid: int = 0
    app_id: str = ""
    title: str = ""
    wm_class: str = ""
    frame_rect: Optional[Bounds] = None
    buffer_rect: Optional[Bounds] = None  # includes client-side-decoration shadow
    gtk_bus_name: str = ""
    gtk_app_path: str = ""
    gtk_window_path: str = ""
    gtk_menubar_path: str = ""
    gtk_app_menu_path: str = ""

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "WindowContext":
        d = d or {}
        try:
            pid = int(d.get("pid") or 0)
        except (TypeError, ValueError):
            pid = 0
        return cls(
            pid=pid,
            app_id=_s(d.get("app_id")),
            title=_s(d.get("title")),
            wm_class=_s(d.get("wm_class")),
            frame_rect=as_bounds(d.get("frame_rect")),
            buffer_rect=as_bounds(d.get("buffer_rect")),
            gtk_bus_name=_s(d.get("gtk_bus_name")),
            gtk_app_path=_s(d.get("gtk_app_path")),
            gtk_window_path=_s(d.get("gtk_window_path")),
            gtk_menubar_path=_s(d.get("gtk_menubar_path")),
            gtk_app_menu_path=_s(d.get("gtk_app_menu_path")),
        )

    @classmethod
    def from_json(cls, text: str) -> "WindowContext":
        text = (text or "").strip()
        return cls.from_dict(json.loads(text) if text else {})

    def to_dict(self) -> Dict[str, Any]:
        return {
            "pid": self.pid,
            "app_id": self.app_id,
            "title": self.title,
            "wm_class": self.wm_class,
            "frame_rect": bounds_to_dict(self.frame_rect),
            "buffer_rect": bounds_to_dict(self.buffer_rect),
            "gtk_bus_name": self.gtk_bus_name,
            "gtk_app_path": self.gtk_app_path,
            "gtk_window_path": self.gtk_window_path,
            "gtk_menubar_path": self.gtk_menubar_path,
            "gtk_app_menu_path": self.gtk_app_menu_path,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict())

    def cache_key(self) -> Tuple:
        return (
            self.pid,
            self.app_id,
            self.title,
            self.gtk_bus_name,
            self.gtk_app_path,
            self.gtk_window_path,
            self.gtk_menubar_path,
            self.gtk_app_menu_path,
        )

    @property
    def has_gtk(self) -> bool:
        return bool(self.gtk_bus_name and (self.gtk_app_path or self.gtk_window_path))


@dataclass
class HelpItem:
    id: str
    title: str
    breadcrumb: str = ""
    kind: str = "action"  # menu | action | widget | doc
    provider: str = ""
    accel: str = ""
    action_name: str = ""
    target_value: Any = None
    bounds: Optional[Bounds] = None
    coords_space: str = "screen"  # screen | window
    can_activate: bool = False
    can_point: bool = False
    description: str = ""
    score: float = 0.0
    # provider name -> that provider's own item id (filled in when merged)
    sources: Dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.provider and self.provider not in self.sources:
            self.sources[self.provider] = self.id

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "breadcrumb": self.breadcrumb,
            "kind": self.kind,
            "provider": self.provider,
            "accel": self.accel,
            "action_name": self.action_name,
            "target_value": self.target_value,
            "bounds": bounds_to_dict(self.bounds),
            "coords_space": self.coords_space,
            "can_activate": self.can_activate,
            "can_point": self.can_point,
            "description": self.description,
            "score": round(self.score, 2),
            "sources": dict(self.sources),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "HelpItem":
        return cls(
            id=d["id"],
            title=d.get("title", ""),
            breadcrumb=d.get("breadcrumb", ""),
            kind=d.get("kind", "action"),
            provider=d.get("provider", ""),
            accel=d.get("accel", ""),
            action_name=d.get("action_name", ""),
            target_value=d.get("target_value"),
            bounds=as_bounds(d.get("bounds")),
            coords_space=d.get("coords_space", "screen"),
            can_activate=bool(d.get("can_activate")),
            can_point=bool(d.get("can_point")),
            description=d.get("description", ""),
            score=float(d.get("score", 0.0)),
            sources=dict(d.get("sources") or {}),
        )


def items_to_json(items: List[HelpItem]) -> str:
    return json.dumps([i.to_dict() for i in items])
