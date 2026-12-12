from ammonite_help.providers.gtk_dbus import (
    ActionInfo, build_items, humanize, parse_describe_all, parse_menu_tree, split_action,
)

# (group, menu) -> items.  Mirrors what org.gtk.Menus.Start returns.
MENUS = {
    (0, 0): [
        {"label": "_File", ":submenu": (0, 1)},
        {"label": "_View", ":submenu": (0, 2)},
    ],
    (0, 1): [
        {":section": (0, 3)},
        {"label": "Heading", ":section": (0, 4)},
    ],
    (0, 3): [
        {"label": "_Open\u2026", "action": "app.open", "accel": "<Control>o"},
        {"label": "Save _As\u2026", "action": "win.save-as"},
    ],
    (0, 4): [
        {"label": "_Quit", "action": "app.quit"},
        {"action": "app.nolabel"},
    ],
    (0, 2): [
        {"label": "Zoom", "action": "app.zoom", "target": 2},
        {"label": "Theme", ":submenu": (1, 0)},
    ],
    (1, 0): [{"label": "Dark", "action": "win.theme", "target": "dark"}],
}

ACTIONS = {
    "app": parse_describe_all({
        "open": (True, "", []), "quit": (True, "", []), "zoom": (True, "i", []),
        "hidden-thing": (True, "", []), "needs-arg": (True, "s", []),
    }),
    "win": parse_describe_all({
        "save-as": (False, "", []), "theme": (True, "s", ["light"]),
    }),
}


def entries():
    return {e.breadcrumb: e for e in parse_menu_tree(MENUS)}


def test_recursive_breadcrumbs_sections_and_submenus():
    e = entries()
    assert set(e) == {
        "File \u2192 Open\u2026", "File \u2192 Save As\u2026", "File \u2192 Quit",
        "View \u2192 Zoom", "View \u2192 Theme \u2192 Dark",
    }
    assert e["File \u2192 Open\u2026"].accel == "<Control>o"
    assert e["File \u2192 Open\u2026"].action == "app.open"
    assert e["View \u2192 Zoom"].target == 2
    assert e["View \u2192 Theme \u2192 Dark"].trail == ["View", "Theme"]


def test_mnemonics_stripped_and_unlabeled_skipped():
    assert "File \u2192 Quit" in entries()
    assert not any("nolabel" in e.action for e in entries().values())


def test_cycle_does_not_recurse_forever():
    loop = {(0, 0): [{"label": "A", ":submenu": (0, 1)}], (0, 1): [{"label": "B", ":submenu": (0, 0)},
                                                                    {"label": "Leaf", "action": "app.x"}]}
    out = parse_menu_tree(loop)
    assert [e.breadcrumb for e in out] == ["A \u2192 Leaf"]


def test_merge_menus_with_actions_state_and_enablement():
    meta = {}
    items = build_items(parse_menu_tree(MENUS), ACTIONS, {"app": True, "win": True}, meta)
    by = {i.breadcrumb: i for i in items}
    assert by["File \u2192 Open\u2026"].can_activate
    assert not by["File \u2192 Save As\u2026"].can_activate          # disabled in org.gtk.Actions
    assert "disabled" in by["File \u2192 Save As\u2026"].description
    assert by["View \u2192 Zoom"].can_activate                         # parameter supplied by menu target
    assert by["View \u2192 Theme \u2192 Dark"].description == ""
    assert meta[by["View \u2192 Zoom"].id]["ptype"] == "i"
    # actions with no menu entry are surfaced
    assert by["Application Actions \u2192 Hidden Thing"].kind == "action"
    assert by["Application Actions \u2192 Hidden Thing"].can_activate
    assert not by["Application Actions \u2192 Needs Arg"].can_activate  # needs a parameter we don't have
    # an item whose menu action is not exported anywhere says so
    assert "Application Actions \u2192 Open" not in by


def test_unknown_action_and_unverifiable_scope():
    entries_ = parse_menu_tree({(0, 0): [{"label": "Ghost", "action": "app.ghost"}]})
    items = build_items(entries_, {"app": {}}, {"app": True})
    assert not items[0].can_activate and "not exported" in items[0].description
    items = build_items(entries_, {}, {"app": False})
    assert items[0].can_activate  # DescribeAll failed: optimistic


def test_radio_and_toggle_state_text():
    menus = {(0, 0): [{"label": "Light", "action": "win.theme", "target": "light"},
                      {"label": "Dark", "action": "win.theme", "target": "dark"},
                      {"label": "Bar", "action": "win.bar"}]}
    acts = {"win": parse_describe_all({"theme": (True, "s", ["light"]), "bar": (True, "", [False])})}
    by = {i.title: i for i in build_items(parse_menu_tree(menus), acts, {"win": True})}
    assert by["Light"].description == "Selected" and by["Dark"].description == ""
    assert by["Bar"].description == "Unchecked"


def test_duplicate_labels_get_unique_ids():
    menus = {(0, 0): [{"label": "Same", "action": "app.a"}, {"label": "Same", "action": "app.b"}]}
    items = build_items(parse_menu_tree(menus), {}, {})
    assert len({i.id for i in items}) == 2


def test_helpers():
    assert split_action("win.save-as") == ("win", "save-as")
    assert split_action("quit") == ("app", "quit")
    assert humanize("save-as_all") == "Save As All"
