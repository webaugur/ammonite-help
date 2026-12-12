import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.mark.skipif(
    not all(shutil.which(x) for x in ("dbus-run-session", "xvfb-run", "Xvfb")) or
    not os.path.exists("/usr/libexec/at-spi-bus-launcher"),
    reason="needs dbus-run-session, Xvfb and at-spi2-core")
def test_real_atspi_against_gtk3_app_in_xvfb():
    """Private bus + private Xvfb; never touches the live desktop session."""
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Atspi", "2.0")
    except (ImportError, ValueError):
        pytest.skip("GTK3 / Atspi typelibs missing")
    env = {k: v for k, v in os.environ.items() if k not in ("WAYLAND_DISPLAY",)}
    env["AMMONITE_HELP_E2E"] = "1"
    env["GSETTINGS_BACKEND"] = "memory"  # keep at-spi-bus-launcher away from the live dconf db
    cp = subprocess.run(
        ["dbus-run-session", "--", "xvfb-run", "-a", sys.executable, os.path.join(HERE, "e2e_atspi_xvfb.py")],
        capture_output=True, text=True, timeout=180, env=env)
    assert cp.returncode == 0 and "ATSPI E2E OK" in cp.stdout, cp.stdout + cp.stderr
