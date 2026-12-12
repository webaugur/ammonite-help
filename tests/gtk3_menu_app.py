#!/usr/bin/env python3
"""Tiny GTK3 window (menu bar + button) used by the AT-SPI2 integration test."""
import os
import sys

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

LOG = os.environ.get("MOCK_LOG", "")


def log(text):
    if LOG:
        with open(LOG, "a") as fh:
            fh.write(text + "\n")


win = Gtk.Window(title="AtspiMock")
win.set_default_size(420, 200)
win.connect("destroy", Gtk.main_quit)
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
bar = Gtk.MenuBar()
file_item = Gtk.MenuItem.new_with_mnemonic("_File")
menu = Gtk.Menu()
for label in ("_Open\u2026", "Save _As\u2026"):
    mi = Gtk.MenuItem.new_with_mnemonic(label)
    mi.connect("activate", lambda w, l=label: log("menu " + l.replace("_", "")))
    menu.append(mi)
file_item.set_submenu(menu)
bar.append(file_item)
box.pack_start(bar, False, False, 0)
btn = Gtk.Button(label="Share")
btn.connect("clicked", lambda w: log("button Share"))
box.pack_start(btn, False, False, 10)
win.add(box)
win.show_all()
print("READY", flush=True)
Gtk.main()
