"""Fake com.webaugur.Doclog.Search1 for the private-bus e2e test."""
import os
from gi.repository import Gio, GLib

XML = """<node><interface name="com.webaugur.Doclog.Search1">
<method name="Query"><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/><arg type="aa{sv}" direction="out"/></method>
<method name="GetItem"><arg type="s" direction="in"/><arg type="a{sv}" direction="out"/></method>
<method name="Activate"><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/><arg type="b" direction="out"/></method>
</interface></node>"""
R = {k: GLib.Variant("s", v) for k, v in {"id": "doclog:x:1", "title": "handbook.pdf", "path": "/srv/handbook.pdf", "why": "antennas"}.items()}


def on_call(c, s, p, i, m, params, inv):
    a = params.unpack()
    if m == "Query":
        inv.return_value(GLib.Variant("(aa{sv})", ([R] if a[0] == "zoom" else [],)))
    elif m == "GetItem":
        inv.return_value(GLib.Variant("(a{sv})", (R,)))
    else:
        with open(os.environ["MOCK_LOG"], "a") as f:
            f.write("doclog " + a[0] + "\n")
        inv.return_value(GLib.Variant("(b)", (True,)))


Gio.bus_own_name(Gio.BusType.SESSION, "com.webaugur.Doclog", 0,
                 lambda c, n: c.register_object("/com/webaugur/Doclog", Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], on_call, None, None),
                 None, None)
GLib.MainLoop().run()
