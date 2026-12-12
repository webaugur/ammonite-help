import json

from ammonite_help.coords import to_screen
from ammonite_help.model import HelpItem, WindowContext


def test_context_roundtrip_and_none_fields():
    # Meta.Window getters return null for missing values
    ctx = WindowContext.from_dict({
        "pid": "42", "app_id": None, "title": "T", "gtk_bus_name": ":1.5",
        "gtk_app_path": "/org/x", "frame_rect": {"x": 1, "y": 2, "width": 3, "height": 4},
    })
    assert ctx.pid == 42 and ctx.app_id == "" and ctx.frame_rect == (1, 2, 3, 4)
    again = WindowContext.from_json(ctx.to_json())
    assert again == ctx
    assert ctx.has_gtk
    assert WindowContext.from_json("").pid == 0
    assert WindowContext.from_dict({"pid": "x"}).pid == 0


def test_item_roundtrip_keeps_sources():
    it = HelpItem(id="gtk:a", title="A", provider="gtk", bounds=(1, 2, 3, 4))
    d = json.loads(json.dumps(it.to_dict()))
    back = HelpItem.from_dict(d)
    assert back.bounds == (1, 2, 3, 4) and back.sources == {"gtk": "gtk:a"}


def test_window_relative_extents_are_translated():
    ctx = WindowContext(frame_rect=(500, 300, 800, 600))
    # Wayland: AT-SPI "screen" coords really window-relative
    b, translated = to_screen((10, 20, 50, 20), "screen", ctx)
    assert translated and b == (510, 320, 50, 20)


def test_true_screen_extents_untouched():
    ctx = WindowContext(frame_rect=(500, 300, 800, 600))
    b, translated = to_screen((600, 350, 50, 20), "screen", ctx)
    assert not translated and b == (600, 350, 50, 20)


def test_explicit_window_space_always_offsets():
    ctx = WindowContext(frame_rect=(100, 50, 400, 300))
    assert to_screen((5, 6, 7, 8), "window", ctx) == ((105, 56, 7, 8), True)


def test_buffer_rect_is_origin_for_csd_shadow():
    ctx = WindowContext(frame_rect=(120, 80, 400, 300), buffer_rect=(100, 60, 440, 340))
    b, t = to_screen((30, 30, 10, 10), "window", ctx)
    assert b == (130, 90, 10, 10) and t


def test_origin_window_and_missing_rect():
    ctx = WindowContext(frame_rect=(0, 0, 800, 600))
    assert to_screen((10, 10, 5, 5), "screen", ctx) == ((10, 10, 5, 5), False)
    assert to_screen((10, 10, 5, 5), "screen", WindowContext()) == ((10, 10, 5, 5), False)
    assert to_screen(None, "screen", ctx) == (None, False)


def test_outside_everything_is_left_alone():
    ctx = WindowContext(frame_rect=(500, 300, 100, 100))
    b, t = to_screen((2000, 2000, 10, 10), "screen", ctx)
    assert not t and b == (2000, 2000, 10, 10)
