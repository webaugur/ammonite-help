import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXT = os.path.join(ROOT, "extensions", "ammonite-help@webaugur.com")
JS_FILES = ["extension.js", "util.js"]


def test_metadata_is_gnome_50_esm():
    md = json.load(open(os.path.join(EXT, "metadata.json")))
    assert md["uuid"] == "ammonite-help@webaugur.com"
    assert md["shell-version"] == ["50"]
    assert md["settings-schema"] == "org.gnome.shell.extensions.ammonite-help"
    src = open(os.path.join(EXT, "extension.js")).read()
    assert "resource:///org/gnome/shell/extensions/extension.js" in src
    assert "imports.gi" not in src and "imports.ui" not in src       # legacy GJS imports
    assert "ammonite-desktop@" not in src and "ammonite-shell@" not in src   # no coupling to other extensions


@pytest.mark.skipif(shutil.which("glib-compile-schemas") is None, reason="glib-compile-schemas missing")
def test_schema_compiles_strictly(tmp_path):
    out = tmp_path / "schemas"
    shutil.copytree(os.path.join(EXT, "schemas"), out)
    for f in out.glob("gschemas.compiled"):
        f.unlink()
    cp = subprocess.run(["glib-compile-schemas", "--strict", str(out)], capture_output=True, text=True)
    assert cp.returncode == 0, cp.stderr
    assert (out / "gschemas.compiled").exists()


@pytest.mark.skipif(shutil.which("gjs") is None, reason="gjs missing")
@pytest.mark.parametrize("fn", JS_FILES)
def test_js_parses(fn):
    # gjs parses the module before resolving imports: a SyntaxError is a real failure,
    # while an ImportError for resource:///org/gnome/shell/... just means "parsed fine".
    cp = subprocess.run(["gjs", "-m", os.path.join(EXT, fn)], capture_output=True, text=True, timeout=60)
    out = cp.stdout + cp.stderr
    assert "SyntaxError" not in out and "Failed to parse" not in out, out


@pytest.mark.skipif(shutil.which("node") is None, reason="node missing")
@pytest.mark.parametrize("fn", JS_FILES)
def test_js_parses_with_node(fn, tmp_path):
    dst = tmp_path / (fn + ".mjs")
    shutil.copy(os.path.join(EXT, fn), dst)
    cp = subprocess.run(["node", "--check", str(dst)], capture_output=True, text=True)
    assert cp.returncode == 0, cp.stderr


@pytest.mark.skipif(shutil.which("gjs") is None, reason="gjs missing")
def test_extension_util_logic_with_gjs():
    cp = subprocess.run(["gjs", "-m", os.path.join(ROOT, "tests", "js", "util_test.js")],
                        capture_output=True, text=True, timeout=60)
    assert cp.returncode == 0 and "JS UTIL OK" in cp.stdout, cp.stdout + cp.stderr


def test_cli_help_and_no_ammonite_dependency():
    cp = subprocess.run([sys.executable, os.path.join(ROOT, "bin", "ammonite-help"), "--help"],
                        capture_output=True, text=True)
    assert cp.returncode == 0
    for cmd in ("serve", "query", "toggle", "status", "activate", "reveal"):
        assert cmd in cp.stdout
    for dirpath, _d, files in os.walk(os.path.join(ROOT, "ammonite_help")):
        for f in files:
            if f.endswith(".py"):
                text = open(os.path.join(dirpath, f)).read()
                for line in text.splitlines():
                    if line.startswith(("import ", "from ")):
                        assert "ammonite_shell" not in line and "ammonite_desktop" not in line
                assert "ammonite-desktop@" not in text


def test_toggle_reports_missing_extension_cleanly():
    # Runs against a private bus where nothing owns the Shell name.
    if shutil.which("dbus-run-session") is None:
        pytest.skip("dbus-run-session missing")
    cp = subprocess.run(
        ["dbus-run-session", "--", sys.executable, os.path.join(ROOT, "bin", "ammonite-help"), "toggle"],
        capture_output=True, text=True, timeout=30)
    assert cp.returncode == 1 and "Shell extension" in cp.stderr
