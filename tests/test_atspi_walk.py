from ammonite_help.model import WindowContext
from ammonite_help.providers.atspi import AtspiNode, AtspiProvider, collect, press


class N(AtspiNode):
    def __init__(self, role, name="", kids=(), showing=True, ext=None, acts=("click",), checked=None):
        self.role = role
        self.name = name
        self.showing = showing
        self._kids = list(kids)
        self._ext = ext
        self._acts = list(acts)
        self.checked = checked
        self.description = ""
        self.pressed = []

    def children(self):
        return self._kids

    def extents(self, space="screen"):
        return self._ext

    def actions(self):
        return self._acts

    def do_action(self, name):
        self.pressed.append(name)
        return name in self._acts


def sample():
    save = N("menu-item", "Save As\u2026", showing=False, ext=(0, 0, 0, 0))
    quit_ = N("menu-item", "Quit", showing=False)
    file_popup = N("menu", "File", [save, quit_], showing=False)
    file_menu = N("menu", "File", [file_popup], acts=("click",))
    bar = N("menu-bar", "", [file_menu])
    btn = N("push-button", "Share", ext=(300, 40, 60, 24))
    tb = N("tool-bar", "", [btn])
    hidden_btn = N("push-button", "Invisible", showing=False)
    toggle = N("check-box", "Wrap", ext=(10, 10, 20, 20), checked=True)
    frame = N("frame", "Doc", [bar, tb, hidden_btn, toggle])
    return frame, file_menu, save


def test_collects_menu_items_with_breadcrumbs_and_widgets():
    frame, _, _ = sample()
    res = collect(frame)
    by = {i.breadcrumb: i for i in res.items}
    assert "File \u2192 Save As\u2026" in by and "File \u2192 Quit" in by
    assert by["File \u2192 Save As\u2026"].kind == "menu" and by["File \u2192 Save As\u2026"].bounds is None
    assert by["Toolbar \u2192 Share"].bounds == (300, 40, 60, 24) and by["Toolbar \u2192 Share"].kind == "widget"
    assert by["Window \u2192 Wrap"].description == "Checked"
    assert not any(i.title == "Invisible" for i in res.items)       # hidden widgets skipped
    assert all(i.can_point for i in res.items)


def test_node_limit_marks_truncated_and_never_hangs():
    kids = [N("push-button", "B%d" % i, ext=(0, 0, 5, 5)) for i in range(500)]
    res = collect(N("frame", "Big", kids), max_nodes=50)
    assert res.truncated and res.visited <= 50 and len(res.items) < 50


def test_time_budget_stops_the_walk():
    ticks = iter(range(0, 1000))
    kids = [N("push-button", "B%d" % i, ext=(0, 0, 5, 5)) for i in range(200)]
    res = collect(N("frame", "Big", kids), time_budget=3, clock=lambda: float(next(ticks)))
    assert res.truncated and res.visited < 20


def test_depth_limit():
    node = N("push-button", "Deep", ext=(0, 0, 5, 5))
    for _ in range(40):
        node = N("panel", "", [node])
    res = collect(node, max_depth=10)
    assert res.truncated and not res.items


def test_press_prefers_click_then_first_action():
    n = N("push-button", "x", acts=("activate", "click"))
    assert press(n) and n.pressed == ["click"]
    m = N("push-button", "y", acts=("weird",))
    assert press(m) and m.pressed == ["weird"]
    assert not press(N("push-button", "z", acts=()))


class FakeAtspiProvider(AtspiProvider):
    """Provider whose window lookup returns our fake tree."""

    def __init__(self, root):
        super().__init__(settle_ms=0)
        self.root = root

    def find_window_root(self, ctx):
        return self.root


def test_reveal_opens_parent_menu_then_reads_bounds():
    frame, file_menu, save = sample()
    popup = file_menu._kids[0]

    # pressing the File menu makes the popup + items show up with extents
    orig_do = file_menu.do_action

    def open_menu(name):
        popup.showing = True
        save.showing = True
        save._ext = (50, 90, 120, 22)
        return orig_do(name)

    file_menu.do_action = open_menu
    p = FakeAtspiProvider(frame)
    items = p.discover(WindowContext(pid=1))
    sid = [i.id for i in items if i.title == "Save As\u2026"][0]
    b = p.reveal(sid, WindowContext(pid=1))
    assert b == (50, 90, 120, 22)
    assert file_menu.pressed == ["click"]


def test_activate_on_collapsed_menu_reveals_first():
    frame, file_menu, save = sample()
    popup = file_menu._kids[0]
    orig_do = file_menu.do_action

    def open_menu(name):
        popup.showing = True
        save.showing = True
        save._ext = (50, 90, 120, 22)
        return orig_do(name)

    file_menu.do_action = open_menu
    p = FakeAtspiProvider(frame)
    ctx = WindowContext(pid=1)
    sid = [i.id for i in p.discover(ctx) if i.title == "Save As\u2026"][0]
    assert p.activate(sid, ctx)["ok"]
    assert save.pressed == ["click"] and file_menu.pressed == ["click"]


def test_reveal_of_visible_widget_does_not_press_anything():
    frame, _, _ = sample()
    p = FakeAtspiProvider(frame)
    ctx = WindowContext(pid=1)
    sid = [i.id for i in p.discover(ctx) if i.title == "Share"][0]
    assert p.reveal(sid, ctx) == (300, 40, 60, 24)


def test_missing_item_is_reported():
    frame, _, _ = sample()
    p = FakeAtspiProvider(frame)
    assert p.activate("atspi:doesnotexist", WindowContext(pid=1))["ok"] is False
    assert p.reveal("atspi:doesnotexist", WindowContext(pid=1)) is None
