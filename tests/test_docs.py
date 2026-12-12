import os

from ammonite_help.model import WindowContext
from ammonite_help.providers.docs import (
    AppInfo, DesktopEntrySource, DocsProvider, LocalDocsSource, ManSource, YelpSource,
)

WHATIS = (
    "gnome-calculator (1)  - perform mathematical calculations\n"
    "gcalccmd (1)         - command line calculator\n"
    "garbage line\n"
)


def make_help(tmp_path):
    d = tmp_path / "help" / "C" / "gnome-calculator"
    d.mkdir(parents=True)
    (d / "index.page").write_text('<page><info/><title>Calculator</title></page>')
    (d / "figure-dir.page").write_text('<page id="figure-dir"><info><link/></info>\n<title>Choose digits</title></page>')
    (d / "legal.xml").write_text("<x/>")
    (d / "notitle.page").write_text("<page/>")
    return str(tmp_path / "help")


def provider(tmp_path, opened, **kw):
    app = AppInfo(desktop_id="org.gnome.Calculator.desktop", name="Calculator",
                  comment="Perform arithmetic", doc_path="gnome-calculator/index.page", exe="gnome-calculator")
    man = ManSource(runner=lambda argv: WHATIS, opener_prefix=["viewer"])
    src = [DesktopEntrySource(), YelpSource(help_dirs=[make_help(tmp_path)], langs=["C"], yelp="yelp"), man]
    return DocsProvider(sources=src + kw.get("extra", []), opener=opened.append, app_resolver=lambda ctx: app)


def test_discovers_desktop_yelp_and_man(tmp_path):
    opened = []
    p = provider(tmp_path, opened)
    items = {i.id: i for i in p.discover(WindowContext(app_id="org.gnome.Calculator"))}
    assert "docs:desktop:about:org.gnome.Calculator.desktop" in items
    assert items["docs:desktop:about:org.gnome.Calculator.desktop"].description == "Perform arithmetic"
    assert not items["docs:desktop:about:org.gnome.Calculator.desktop"].can_activate
    assert "docs:yelp:gnome-calculator" in items and "docs:yelp:gnome-calculator/figure-dir" in items
    assert items["docs:yelp:gnome-calculator/figure-dir"].title == "Choose digits"
    assert "docs:yelp:gnome-calculator/legal" not in items and "docs:yelp:gnome-calculator/notitle" not in items
    assert "docs:man:gnome-calculator(1)" in items
    assert all(i.kind == "doc" for i in items.values())


def test_activate_opens_with_expected_command(tmp_path):
    opened = []
    p = provider(tmp_path, opened)
    ctx = WindowContext(app_id="org.gnome.Calculator")
    assert p.activate("docs:yelp:gnome-calculator/figure-dir", ctx)["ok"]
    assert opened[-1] == ["yelp", "help:gnome-calculator/figure-dir"]
    assert p.activate("docs:man:gnome-calculator(1)", ctx)["ok"]
    assert opened[-1] == ["viewer", "man:gnome-calculator(1)"]
    assert not p.activate("docs:nothing", ctx)["ok"]


def test_apropos_search_only_for_real_queries(tmp_path):
    p = provider(tmp_path, [])
    ctx = WindowContext()
    assert p.search(ctx, "ab") == []
    assert p.search(ctx, "bad;rm -rf") == []
    hits = p.search(ctx, "calculator")
    assert {h.title for h in hits} == {"man gnome-calculator(1)", "man gcalccmd(1)"}


def test_local_docs_source_and_failures_are_isolated(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "guide.md").write_text("intro\n# My Guide\nbody")
    (notes / "plain.txt").write_text("no heading")
    (notes / ".hidden").mkdir()
    (notes / ".hidden" / "x.md").write_text("# nope")

    class Broken(DesktopEntrySource):
        name = "broken"

        def topics(self, ctx, app):
            raise RuntimeError("x")

    opened = []
    p = DocsProvider(sources=[Broken(), LocalDocsSource(dirs=[str(notes)], opener="open-it")],
                     opener=opened.append, app_resolver=lambda c: AppInfo())
    items = p.discover(WindowContext())
    assert sorted(i.title for i in items) == ["My Guide", "plain"]
    assert any("broken source failed" in n for n in p.notes)
    gid = [i.id for i in items if i.title == "My Guide"][0]
    assert p.activate(gid, WindowContext())["ok"]
    assert opened[-1] == ["open-it", str(notes / "guide.md")]


def test_man_source_rejects_weird_executables():
    m = ManSource(runner=lambda argv: WHATIS)
    assert m.topics(WindowContext(), AppInfo(exe="a b; rm")) == []
    assert m.topics(WindowContext(), AppInfo(exe="")) == []


def test_missing_help_dirs_are_fine(tmp_path):
    y = YelpSource(help_dirs=[str(tmp_path / "none")], langs=["C"])
    assert y.topics(WindowContext(), AppInfo(exe="foo")) == []
