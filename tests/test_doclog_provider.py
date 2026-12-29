from ammonite_help.model import HelpItem, WindowContext
from ammonite_help.providers import DoclogProvider, HelpProvider, ProviderRegistry

R = {"id": "doclog:ab:1", "title": "notes.txt", "path": "/srv/notes.txt", "who": "alice", "what": "plan", "why": "radio"}


class Menus(HelpProvider):
    name = "menus"

    def discover(self, ctx):
        return [HelpItem(id="m1", title="Quokka menu", kind="menu", provider="menus", can_activate=True)]

    def search(self, ctx, query):
        return [HelpItem(id="s1", title="quokka extra", kind="doc", provider="menus", can_activate=True)]

    def activate(self, item_id, ctx):
        return {"ok": True}


def fake(calls):
    def call(m, a):
        calls.append((m, a))
        return {"Query": [R], "GetItem": R, "Activate": True}[m]
    return call


def test_ranked_below_and_activated():
    calls, ctx = [], WindowContext()
    reg = ProviderRegistry().register(Menus()).register(DoclogProvider(call=fake(calls)))
    res = reg.query(ctx, "quokka")
    assert [i.id for i in res] == ["m1", "s1", "doclog-search:doclog:ab:1"]
    assert res[2].breadcrumb == "/srv/notes.txt" and "radio" in res[2].description
    assert reg.activate("s1", ctx)["ok"]
    fresh = ProviderRegistry().register(DoclogProvider(call=fake(calls)))
    assert fresh.activate(res[2].id, ctx)["ok"] and calls[-1] == ("Activate", ("doclog:ab:1", {}))


def test_absent_or_failing():
    def boom(m, a):
        raise RuntimeError("timeout")
    assert DoclogProvider(call=boom).search(WindowContext(), "quokka") == []
    p = DoclogProvider()
    p._present = lambda: False
    assert not p.available()[0] and p.search(WindowContext(), "quokka") == []
