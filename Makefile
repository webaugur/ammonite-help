.PHONY: test schemas check-js e2e
EXT = extensions/ammonite-help@webaugur.com

test:
	python3 -m pytest -q

schemas:
	glib-compile-schemas --strict $(EXT)/schemas

check-js:
	gjs -m tests/js/util_test.js

e2e:
	GSETTINGS_BACKEND=memory AMMONITE_HELP_E2E=1 dbus-run-session -- python3 tests/e2e_private_bus.py
	env -u WAYLAND_DISPLAY GSETTINGS_BACKEND=memory AMMONITE_HELP_E2E=1 dbus-run-session -- xvfb-run -a python3 tests/e2e_atspi_xvfb.py
