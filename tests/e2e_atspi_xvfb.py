#!/usr/bin/env python3
"""Real AT-SPI2 integration test on a private bus + private Xvfb display.

    AMMONITE_HELP_E2E=1 dbus-run-session -- xvfb-run -a python3 tests/e2e_atspi_xvfb.py

Starts a GTK3 app, then drives AtspiProvider against the real accessibility
bus: discover menu items + widgets with live bounds, reveal a collapsed menu
item (it presses File to open the menu), activate a button.
"""
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

if os.environ.get("GSETTINGS_BACKEND") != "memory":
    # at-spi-bus-launcher mirrors org.a11y.Status.IsEnabled into the REAL dconf key
    # toolkit-accessibility; the in-memory backend keeps that inside the test session.
    sys.exit("refusing to run: set GSETTINGS_BACKEND=memory so nothing reaches the live dconf database")
if os.environ.get("AMMONITE_HELP_E2E") != "1":
    sys.exit("refusing to run: set AMMONITE_HELP_E2E=1 (private bus + Xvfb only)")
if os.environ.get("WAYLAND_DISPLAY"):
    sys.exit("refusing to run: WAYLAND_DISPLAY is set - this must run inside xvfb-run on a private bus")

from gi.repository import Gio, GLib  # noqa: E402

from ammonite_help.model import WindowContext  # noqa: E402
from ammonite_help.providers.atspi import AtspiProvider  # noqa: E402

failures = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def main():
    # enable accessibility on the PRIVATE bus only
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", "Set",
                  GLib.Variant("(ssv)", ("org.a11y.Status", "IsEnabled", GLib.Variant("b", True))),
                  None, Gio.DBusCallFlags.NONE, 5000, None)
    log = tempfile.NamedTemporaryFile(prefix="atspilog", delete=False).name
    env = dict(os.environ, MOCK_LOG=log, GDK_BACKEND="x11", GTK_MODULES="gail:atk-bridge", NO_AT_BRIDGE="0")
    app = subprocess.Popen([sys.executable, os.path.join(HERE, "gtk3_menu_app.py")], env=env,
                           stdout=subprocess.PIPE, text=True)
    try:
        check(app.stdout.readline().strip() == "READY", "GTK3 test app is up under Xvfb")
        time.sleep(1.5)
        ctx = WindowContext(pid=app.pid, title="AtspiMock")
        p = AtspiProvider(settle_ms=300)
        ok, detail = p.available()
        check(ok, "AtspiProvider.available(): " + detail)
        items = p.discover(ctx)
        print("  notes:", p.notes, "items:", len(items), flush=True)
        by = {i.breadcrumb: i for i in items}
        for k in list(by)[:12]:
            print("    ", k, by[k].bounds, by[k].can_activate, flush=True)
        check("Window \u2192 Share" in by, "found push button 'Share' (%s)" % sorted(by)[:6])
        if "Window \u2192 Share" in by:
            share = by["Window \u2192 Share"]
            check(share.bounds is not None and share.bounds[2] > 10, "Share has live bounds %s" % (share.bounds,))
        save = [i for i in items if i.title.startswith("Save As")]
        check(len(save) == 1, "found collapsed menu item 'Save As...'")
        if save:
            b = p.reveal(save[0].id, ctx)
            check(b is not None and b[2] > 10 and b[3] > 5, "reveal() opened the File menu and returned bounds %s" % (b,))
        # (the revealed File menu may still be open; AT-SPI do_action on the button works regardless)
        if "Window \u2192 Share" in by:
            time.sleep(0.3)
            res = p.activate(by["Window \u2192 Share"].id, ctx)
            time.sleep(0.5)
            check(res.get("ok"), "activate(Share) ok: %s" % res)
            check("button Share" in open(log).read(), "button handler ran in the GTK app")
    finally:
        app.terminate()
        try:
            app.wait(timeout=5)
        except subprocess.TimeoutExpired:
            app.kill()
    print("button log:", open(log).read().strip())
    os.unlink(log)
    if failures:
        print("ATSPI E2E FAILED: %d" % len(failures))
        return 1
    print("ATSPI E2E OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
