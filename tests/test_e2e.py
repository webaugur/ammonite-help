import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.mark.skipif(shutil.which("dbus-run-session") is None, reason="dbus-run-session missing")
def test_private_session_bus_end_to_end():
    """Mock GApplication + ammonite-help service on a private dbus-run-session bus."""
    env = dict(os.environ, AMMONITE_HELP_E2E="1", GSETTINGS_BACKEND="memory")
    cp = subprocess.run(
        ["dbus-run-session", "--", sys.executable, os.path.join(HERE, "e2e_private_bus.py")],
        capture_output=True, text=True, timeout=180, env=env)
    out = cp.stdout + cp.stderr
    assert cp.returncode == 0 and "E2E OK" in cp.stdout, out


def test_e2e_script_refuses_without_opt_in():
    env = {k: v for k, v in os.environ.items() if k != "AMMONITE_HELP_E2E"}
    env["GSETTINGS_BACKEND"] = "memory"
    cp = subprocess.run([sys.executable, os.path.join(HERE, "e2e_private_bus.py")],
                        capture_output=True, text=True, env=env)
    assert cp.returncode != 0 and "refusing" in cp.stderr
