#!/usr/bin/env python3
"""End-to-end test of the real org.gtk.Menus / org.gtk.Actions protocol.

Run it ONLY through a private bus:

    AMMONITE_HELP_E2E=1 dbus-run-session -- python3 tests/e2e_private_bus.py

(tests/test_e2e.py does exactly that).  It starts a mock GApplication that
exports menus/actions with GIO's real exporters, runs the ammonite-help CLI
and the session service against it, and checks Activate really reaches the
app.  Refuses to run without AMMONITE_HELP_E2E so it can never touch the
live desktop bus.
"""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CLI = [sys.executable, os.path.join(ROOT, "bin", "ammonite-help")]
APP = "org.example.MockApp"
BASE = "/org/example/MockApp"

if os.environ.get("GSETTINGS_BACKEND") != "memory":
    # at-spi-bus-launcher mirrors org.a11y.Status.IsEnabled into the REAL dconf key
    # toolkit-accessibility; the in-memory backend keeps that inside the test session.
    sys.exit("refusing to run: set GSETTINGS_BACKEND=memory so nothing reaches the live dconf database")
if os.environ.get("AMMONITE_HELP_E2E") != "1":
    sys.exit("refusing to run: set AMMONITE_HELP_E2E=1 and run under dbus-run-session")
addr = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
if not addr or "/run/user/" in addr and "dbus-" not in addr and "tmp" not in addr:
    sys.exit("refusing to run: no private session bus address (%r)" % addr)

procs = []
failures = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def run(args, **kw):
    return subprocess.run(CLI + args, capture_output=True, text=True, timeout=40, **kw)


def wait_for_name(name, timeout=15):
    from gi.repository import Gio, GLib

    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    end = time.time() + timeout
    while time.time() < end:
        r = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                          "NameHasOwner", GLib.Variant("(s)", (name,)), GLib.VariantType("(b)"),
                          Gio.DBusCallFlags.NONE, 1000, None)
        if r.unpack()[0]:
            return True
        time.sleep(0.2)
    return False


def main():
    log = tempfile.NamedTemporaryFile(prefix="mocklog", delete=False).name
    env = dict(os.environ, MOCK_LOG=log)
    app = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_gtk_app.py")], env=env,
                           stdout=subprocess.PIPE, text=True)
    procs.append(app)
    check(app.stdout.readline().strip() == "READY", "mock GApplication is up on the private bus")

    ctx = ["--bus-name", APP, "--app-path", BASE, "--window-path", BASE + "/window/1",
           "--menubar-path", BASE + "/menus/menubar"]

    # 1. in-process query over the real protocol
    r = run(["query", "--json", "--limit", "100"] + ctx + ["save"])
    check(r.returncode == 0, "query exits 0 (%s)" % r.stderr.strip()[:200])
    items = json.loads(r.stdout)
    save = [i for i in items if i["title"] == "Save As\u2026"]
    check(len(save) == 1, "found 'Save As...' via org.gtk.Menus")
    if save:
        s = save[0]
        check(s["breadcrumb"] == "File \u2192 Save As\u2026", "breadcrumb is File -> Save As... (%r)" % s["breadcrumb"])
        check(s["action_name"] == "win.save-as", "action name win.save-as")
        check(s["accel"] == "<Control><Shift>s", "accelerator from menu attributes")
        check(s["can_activate"] is True and s["kind"] == "menu", "enabled menu item")

    r = run(["query", "--json", "--limit", "100"] + ctx + [])
    allitems = {i["breadcrumb"]: i for i in json.loads(r.stdout)}
    check("File \u2192 Print" in allitems and allitems["File \u2192 Print"]["can_activate"] is False,
          "disabled action reported can_activate=false")
    check("View \u2192 Theme \u2192 Dark" in allitems, "nested submenu breadcrumb")
    check(allitems.get("View \u2192 Show Toolbar", {}).get("description") == "Checked", "toggle state merged from org.gtk.Actions")
    check(allitems.get("View \u2192 Theme \u2192 Light", {}).get("description") == "Selected", "radio state merged")
    check("Application Actions \u2192 Preferences" in allitems, "menu-less action surfaced as action item")

    # 2. activate through the CLI (in-process engine)
    r = run(["activate"] + ctx + [save[0]["id"]])
    check(r.returncode == 0, "activate Save As exits 0 (%s)" % (r.stdout + r.stderr).strip()[:200])
    time.sleep(0.3)
    check("win.save-as -" in open(log).read(), "mock app received win.save-as")

    # 3. activate a parameterised radio item (target 'dark') and an int-target item
    dark = allitems["View \u2192 Theme \u2192 Dark"]
    r = run(["activate"] + ctx + [dark["id"]])
    check(r.returncode == 0, "activate Theme->Dark exits 0")
    zoom = allitems["View \u2192 Zoom In"]
    r = run(["activate"] + ctx + [zoom["id"]])
    check(r.returncode == 0, "activate Zoom In exits 0")
    time.sleep(0.3)
    text = open(log).read()
    check("win.theme 'dark'" in text, "string target delivered (%r)" % text)
    check("app.zoom 2" in text, "int32 target delivered")

    # 4. disabled action must be refused
    r = run(["activate"] + ctx + [allitems["File \u2192 Print"]["id"]])
    time.sleep(0.2)
    check(r.returncode == 1 and "win.print" not in open(log).read(), "disabled item refused and never reached the app")

    # 5. pid based discovery (no explicit paths)
    r = run(["query", "--json", "--pid", str(app.pid), "quit"])
    pitems = json.loads(r.stdout) if r.stdout.strip() else []
    check(any(i["title"] == "Quit" for i in pitems), "context discovery from --pid finds the app")

    st = json.loads(run(["status", "--json"]).stdout)
    check(any(p["name"] == "doclog" and not p["available"] for p in st["providers"]), "doclog absent is reported")
    procs.append(subprocess.Popen([sys.executable, os.path.join(HERE, "mock_doclog.py")], env=env))
    check(wait_for_name("com.webaugur.Doclog"), "fake doclog is up")

    # 6. the session service
    svc = subprocess.Popen(CLI + ["serve", "-v"], stderr=subprocess.PIPE, text=True)
    procs.append(svc)
    check(wait_for_name("com.webaugur.AmmoniteHelp"), "service owns com.webaugur.AmmoniteHelp")
    r = run(["status", "--via-service", "--json"])
    st = json.loads(r.stdout)
    check([p["name"] for p in st["providers"]] == ["gtk", "atspi", "docs", "doclog"], "GetStatus lists providers")
    r = run(["query", "--via-service", "--json"] + ctx + ["zoom"])
    sitems = json.loads(r.stdout)
    check(sitems and sitems[0]["title"] == "Zoom In", "Query over D-Bus ranks Zoom In first")
    open(log, "w").close()
    r = run(["activate", "--via-service"] + ctx + [sitems[0]["id"]])
    check(r.returncode == 0 and json.loads(r.stdout)["ok"], "Activate over D-Bus ok")
    time.sleep(0.3)
    check("app.zoom 2" in open(log).read(), "Activate over D-Bus reached the app")
    r = run(["reveal", "--via-service"] + ctx + [sitems[0]["id"]])
    check(r.returncode == 1 and json.loads(r.stdout)["ok"] is False, "Reveal without AT-SPI bounds fails cleanly")

    dl = [i for i in sitems if i["provider"] == "doclog"]
    check(len(dl) == 1 and sitems[-1] is dl[0] and dl[0]["description"] == "antennas", "doclog result listed last")
    if dl:
        r = run(["activate", "--via-service"] + ctx + [dl[0]["id"]])
        check(r.returncode == 0 and "doclog doclog:x:1" in open(log).read(), "doclog result activated")
        r = run(["activate"] + ctx + [dl[0]["id"]])
        check(r.returncode == 0, "doclog result activated from a fresh CLI process")

    for p in procs:
        p.terminate()
    for p in procs:
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()
    os.unlink(log)
    if failures:
        print("E2E FAILED: %d check(s)" % len(failures))
        return 1
    print("E2E OK")
    return 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
    sys.exit(rc)
