#!/usr/bin/env python3
"""A fake GApplication that exports real org.gtk.Menus / org.gtk.Actions
using GIO's own exporters (the same code GTK uses), for protocol tests.

Prints READY once the bus name is owned.  Every activation is appended to
$MOCK_LOG as '<scope>.<name> <param>'.
"""
import os
import sys

from gi.repository import Gio, GLib

APP_ID = os.environ.get("MOCK_APP_ID", "org.example.MockApp")
BASE = "/" + APP_ID.replace(".", "/")
LOG = os.environ.get("MOCK_LOG", "")


def log(line):
    if LOG:
        with open(LOG, "a") as fh:
            fh.write(line + "\n")


def simple(group, scope, name, ptype=None, state=None, enabled=True):
    vt = GLib.VariantType(ptype) if ptype else None
    if state is not None:
        a = Gio.SimpleAction.new_stateful(name, vt, state)
    else:
        a = Gio.SimpleAction.new(name, vt)
    a.set_enabled(enabled)

    def on_activate(action, param):
        log("%s.%s %s" % (scope, name, param.print_(False) if param is not None else "-"))

    a.connect("activate", on_activate)
    group.add_action(a)
    return a


def item(label, action, accel=None):
    it = Gio.MenuItem.new(label, action)
    if accel:
        it.set_attribute_value("accel", GLib.Variant.new_string(accel))
    return it


def main():
    conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)

    app_group = Gio.SimpleActionGroup()
    simple(app_group, "app", "open")
    simple(app_group, "app", "quit")
    simple(app_group, "app", "zoom", "i")
    simple(app_group, "app", "about")
    simple(app_group, "app", "preferences")  # not in any menu
    win_group = Gio.SimpleActionGroup()
    simple(win_group, "win", "save-as")
    simple(win_group, "win", "print", enabled=False)
    simple(win_group, "win", "show-toolbar", state=GLib.Variant.new_boolean(True))
    simple(win_group, "win", "theme", "s", state=GLib.Variant.new_string("light"))

    bar = Gio.Menu()
    file_menu = Gio.Menu()
    s1 = Gio.Menu()
    s1.append_item(item("_Open\u2026", "app.open", "<Control>o"))
    s1.append_item(item("Save _As\u2026", "win.save-as", "<Control><Shift>s"))
    s2 = Gio.Menu()
    s2.append_item(item("_Print", "win.print", "<Control>p"))
    s2.append_item(item("_Quit", "app.quit", "<Control>q"))
    file_menu.append_section(None, s1)
    file_menu.append_section(None, s2)
    bar.append_submenu("_File", file_menu)

    view = Gio.Menu()
    view.append_item(item("Show _Toolbar", "win.show-toolbar"))
    theme = Gio.Menu()
    theme.append_item(Gio.MenuItem.new("Light", "win.theme::light"))
    theme.append_item(Gio.MenuItem.new("Dark", "win.theme::dark"))
    view.append_submenu("T_heme", theme)
    view.append_item(Gio.MenuItem.new("Zoom In", "app.zoom(2)"))
    bar.append_submenu("_View", view)

    help_menu = Gio.Menu()
    help_menu.append_item(Gio.MenuItem.new("_About MockApp", "app.about"))
    bar.append_submenu("_Help", help_menu)

    conn.export_menu_model(BASE + "/menus/menubar", bar)
    conn.export_action_group(BASE, app_group)
    conn.export_action_group(BASE + "/window/1", win_group)

    loop = GLib.MainLoop()
    Gio.bus_own_name_on_connection(conn, APP_ID, Gio.BusNameOwnerFlags.NONE,
                                   lambda c, n: (print("READY", flush=True)), None)
    loop.run()


if __name__ == "__main__":
    sys.exit(main())
