from ammonite_help.model import HelpItem, WindowContext
from ammonite_help.providers.base import HelpProvider, ProviderRegistry, merge_items
from ammonite_help.ranking import normalize, rank, score_item


def mk(title, crumb=None, kind="menu", provider="gtk", **kw):
    return HelpItem(id="%s:%s" % (provider, crumb or title), title=title, breadcrumb=crumb or title,
                    kind=kind, provider=provider, **kw)


def test_normalize_strips_mnemonics_and_ellipsis():
    assert normalize("Save _As\u2026") == "save as"
    assert normalize("Save As...") == "save as"
    assert normalize("File \u2192 _Open") == "file open"


def test_ranking_order():
    items = [
        mk("Preferences", "Edit \u2192 Preferences"),
        mk("Print", "File \u2192 Print"),
        mk("Pretty Printer Setup", "Tools \u2192 Pretty Printer Setup", kind="action"),
        mk("Open", "File \u2192 Open"),
    ]
    r = rank(items, "pre")
    assert [i.title for i in r][:2] == ["Preferences", "Pretty Printer Setup"]
    assert "Open" not in [i.title for i in r]
    assert rank(items, "print")[0].title == "Print"           # exact word beats prefix
    assert rank(items, "file open")[0].title == "Open"        # tokens may hit the breadcrumb
    assert rank(items, "prf")[0].title in ("Preferences", "Print")  # subsequence fuzzy
    assert rank(items, "zzzz") == []


def test_empty_query_lists_everything_menus_first():
    items = [mk("Zed", kind="doc", provider="docs"), mk("Alpha")]
    r = rank(items, "")
    assert len(r) == 2 and r[0].kind == "menu"


def test_exact_title_bonus():
    a, b = mk("Save"), mk("Save As", "File \u2192 Save As")
    assert score_item("save", a) > score_item("save", b)


def test_merge_gtk_and_atspi_items():
    g = mk("Save As\u2026", "File \u2192 Save As\u2026", action_name="win.save-as", can_activate=True, accel="<Control>s")
    a = mk("Save As\u2026", "File \u2192 Save As\u2026", provider="atspi", kind="menu",
           bounds=(10, 20, 30, 40), can_point=True, can_activate=True)
    other = mk("Open", "File \u2192 Open", provider="atspi")
    out = merge_items([g, a, other])
    assert len(out) == 2
    m = out[0]
    assert m.provider == "gtk" and m.sources == {"gtk": "gtk:File \u2192 Save As\u2026", "atspi": "atspi:File \u2192 Save As\u2026"}
    assert m.bounds == (10, 20, 30, 40) and m.can_point and m.accel == "<Control>s"


def test_merge_when_atspi_comes_first_keeps_action_identity():
    a = mk("Quit", "File \u2192 Quit", provider="atspi", can_point=True)
    g = mk("Quit", "File \u2192 Quit", action_name="app.quit", can_activate=True)
    (m,) = merge_items([a, g])
    assert m.action_name == "app.quit" and m.can_activate and m.can_point
    assert set(m.sources) == {"gtk", "atspi"}


def test_same_provider_duplicates_not_merged():
    out = merge_items([mk("X", "A \u2192 X"), mk("X", "A \u2192 X").__class__(id="gtk:2", title="X", breadcrumb="A \u2192 X",
                                                                              kind="menu", provider="gtk")])
    assert len(out) == 2


class Fake(HelpProvider):
    coords_space = "window"

    def __init__(self, name, items, bounds=None, act=None):
        super().__init__()
        self.name = name
        self._items = items
        self._bounds = bounds
        self.act = act if act is not None else {"ok": True}
        self.activated = []

    def discover(self, ctx):
        return [HelpItem.from_dict(i.to_dict()) for i in self._items]

    def activate(self, item_id, ctx):
        self.activated.append(item_id)
        return self.act

    def reveal(self, item_id, ctx):
        return self._bounds


class Boom(HelpProvider):
    name = "boom"

    def discover(self, ctx):
        raise RuntimeError("kaput")

    def activate(self, item_id, ctx):
        raise RuntimeError("kaput")


def test_registry_isolates_failing_provider_and_reports():
    reg = ProviderRegistry()
    reg.register(Boom()).register(Fake("gtk", [mk("Open", "File \u2192 Open", can_activate=True)]))
    items = reg.query(WindowContext(), "open")
    assert [i.title for i in items] == ["Open"]
    assert "kaput" in reg.diagnostics["boom"][0]


def test_registry_rejects_duplicates_and_nameless():
    reg = ProviderRegistry()
    reg.register(Fake("gtk", []))
    for bad in (Fake("gtk", []), Fake("", [])):
        try:
            reg.register(bad)
        except ValueError:
            continue
        raise AssertionError("expected ValueError")


def test_activate_prefers_gtk_then_falls_back_to_atspi():
    g = Fake("gtk", [mk("Go", "Menu \u2192 Go", action_name="app.go", can_activate=True)], act={"ok": False, "error": "nope"})
    a = Fake("atspi", [mk("Go", "Menu \u2192 Go", provider="atspi", can_activate=True, can_point=True)])
    reg = ProviderRegistry().register(g).register(a)
    (item,) = reg.query(WindowContext(), "go")
    res = reg.activate(item.id, WindowContext())
    assert res["ok"] and res["via"] == "atspi" and g.activated and a.activated


def test_activate_refuses_unavailable_items():
    g = Fake("gtk", [mk("Off", "Menu \u2192 Off", can_activate=False)])
    reg = ProviderRegistry().register(g)
    (item,) = reg.query(WindowContext(), "off")
    res = reg.activate(item.id, WindowContext())
    assert not res["ok"] and not g.activated


def test_reveal_translates_window_relative_bounds():
    ctx = WindowContext(frame_rect=(400, 200, 800, 600))
    a = Fake("atspi", [mk("Btn", "Window \u2192 Btn", provider="atspi", kind="widget", can_point=True)],
             bounds=(10, 30, 60, 20))
    a.coords_space = "window"
    reg = ProviderRegistry().register(a)
    (item,) = reg.query(ctx, "btn")
    res = reg.reveal(item.id, ctx)
    assert res["ok"] and res["rect"] == {"x": 410, "y": 230, "width": 60, "height": 20} and res["translated"]


def test_reveal_unknown_and_no_bounds():
    reg = ProviderRegistry().register(Fake("gtk", [mk("A")]))
    assert not reg.reveal("nope", WindowContext())["ok"]
    (item,) = reg.query(WindowContext(), "a")
    assert not reg.reveal(item.id, WindowContext())["ok"]


def test_discovery_cache_and_invalidate():
    p = Fake("gtk", [mk("A")])
    calls = []
    orig = p.discover
    p.discover = lambda ctx: (calls.append(1), orig(ctx))[1]
    reg = ProviderRegistry(cache_ttl=60).register(p)
    reg.query(WindowContext(), "a")
    reg.query(WindowContext(), "a")
    assert len(calls) == 1
    reg.invalidate()
    reg.query(WindowContext(), "a")
    assert len(calls) == 2
