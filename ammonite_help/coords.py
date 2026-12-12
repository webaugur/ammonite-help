"""Wayland-aware coordinate translation.

On Wayland a GTK client does not know where its window sits on screen, so
AT-SPI2 usually answers ATSPI_COORD_TYPE_SCREEN with *window-relative*
numbers.  The Shell extension knows the real position (Meta.Window frame and
buffer rects), so we translate here.
"""

from __future__ import annotations

from typing import Optional, Tuple

from .model import Bounds, WindowContext

TOLERANCE = 3  # px of slack when testing containment


def _inside(inner: Bounds, outer: Bounds, tol: int = TOLERANCE) -> bool:
    ix, iy, iw, ih = inner
    ox, oy, ow, oh = outer
    return (
        ix >= ox - tol
        and iy >= oy - tol
        and ix + iw <= ox + ow + tol
        and iy + ih <= oy + oh + tol
    )


def window_origin_rect(ctx: WindowContext) -> Optional[Bounds]:
    """Rect whose top-left is the origin of window-relative coordinates.

    GTK window-relative coordinates start at the surface origin, which for
    client-side-decorated windows includes the shadow, i.e. Meta's
    buffer_rect when we have it, else frame_rect.
    """
    return ctx.buffer_rect or ctx.frame_rect


def to_screen(
    bounds: Optional[Bounds], space: str, ctx: WindowContext
) -> Tuple[Optional[Bounds], bool]:
    """Return (screen_bounds, translated).

    space == "window": always offset by the window origin.
    space == "screen": trust the numbers if they land inside the window's
    on-screen frame; if instead they only fit inside (0, 0, w, h) the backend
    clearly reported window-relative values, so offset them.
    """
    if bounds is None:
        return None, False
    origin = window_origin_rect(ctx)
    if origin is None:
        return bounds, False
    ox, oy, ow, oh = origin
    x, y, w, h = bounds
    if space == "window":
        return (x + ox, y + oy, w, h), True
    if (ox, oy) == (0, 0):
        return bounds, False
    frame = ctx.frame_rect or origin
    on_screen_ok = _inside(bounds, frame) or _inside(bounds, origin)
    if on_screen_ok:
        return bounds, False
    if _inside(bounds, (0, 0, ow, oh)):
        return (x + ox, y + oy, w, h), True
    return bounds, False
