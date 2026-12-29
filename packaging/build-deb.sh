#!/usr/bin/env bash
# Build a standalone Debian package of ammonite-help (Python 3 + GNOME Shell 50 extension).
# Output: packaging/out/ammonite-help_<pyproject-version>-1_all.deb
# Needs no root: uses dpkg-deb --root-owner-group. Installs nothing.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PKG=ammonite-help
DEBVER_SUFFIX=1
UUID=ammonite-help@webaugur.com
VERSION="$(sed -n 's/^version *= *"\([^"]*\)".*/\1/p' pyproject.toml | head -1)"
[ -n "$VERSION" ] || { echo "cannot read version from pyproject.toml" >&2; exit 1; }
ARCH=all
OUT="$ROOT/packaging/out"
DEB="$OUT/${PKG}_${VERSION}-${DEBVER_SUFFIX}_${ARCH}.deb"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
D="$STAGE/root"
EXTD="$D/usr/share/gnome-shell/extensions/$UUID"
install -d -m 755 "$D/DEBIAN" "$D/usr/bin" \
  "$D/usr/lib/python3/dist-packages/ammonite_help" \
  "$D/usr/share/dbus-1/services" \
  "$EXTD/schemas" \
  "$D/usr/share/doc/$PKG"

# Python package (no bytecode / caches)
( cd "$ROOT" && find ammonite_help -type f -name '*.py' -print0 ) | while IFS= read -r -d '' f; do
  install -D -m 644 "$ROOT/$f" "$D/usr/lib/python3/dist-packages/$f"
done
if find "$D/usr/lib/python3/dist-packages" \( -name '__pycache__' -o -name '*.pyc' \) | grep -q .; then
  echo "refusing: bytecode in staged python package" >&2; exit 1
fi

# CLI: clean launcher, no source-checkout sys.path logic
install -m 755 "$ROOT/packaging/ammonite-help" "$D/usr/bin/ammonite-help"

# D-Bus session activation
cat > "$D/usr/share/dbus-1/services/com.webaugur.AmmoniteHelp.service" <<SVC
[D-BUS Service]
Name=com.webaugur.AmmoniteHelp
Exec=/usr/bin/ammonite-help serve
SVC
chmod 644 "$D/usr/share/dbus-1/services/com.webaugur.AmmoniteHelp.service"

# GNOME Shell extension
SRC_EXT="$ROOT/extensions/$UUID"
for f in "$SRC_EXT"/*; do
  [ -f "$f" ] && install -m 644 "$f" "$EXTD/$(basename "$f")"
done
install -m 644 "$SRC_EXT/schemas/"*.gschema.xml "$EXTD/schemas/"
glib-compile-schemas --strict "$EXTD/schemas"
chmod 644 "$EXTD/schemas/gschemas.compiled"

# Docs
install -m 644 "$ROOT/packaging/copyright" "$D/usr/share/doc/$PKG/copyright"
install -m 644 "$ROOT/README.md" "$D/usr/share/doc/$PKG/README.md"
cat > "$D/usr/share/doc/$PKG/changelog.Debian" <<EOFC
$PKG ($VERSION-$DEBVER_SUFFIX) unstable; urgency=low

  * Show doclog search results when ammonite-doclog is installed; fix
    activation of search-only results.
  * Standalone test package built from pyproject.toml version $VERSION.
    Python package, /usr/bin/ammonite-help, D-Bus activation file and the
    GNOME Shell 50 extension $UUID. No dependency on other Ammonite packages.

 -- David Norris <david@localhost>  $(date -R)
EOFC
gzip -9n "$D/usr/share/doc/$PKG/changelog.Debian"
chmod 644 "$D/usr/share/doc/$PKG/changelog.Debian.gz"

DEPENDS="python3, python3-gi, gir1.2-glib-2.0, gir1.2-atspi-2.0"
if printf '%s' "$DEPENDS" | grep -qi ammonite; then
  echo "refusing: Depends mentions an Ammonite package" >&2; exit 1
fi

INSTALLED_SIZE="$(du -k -s --exclude=DEBIAN "$D" | cut -f1)"

cat > "$D/DEBIAN/control" <<EOFC
Package: $PKG
Version: $VERSION-$DEBVER_SUFFIX
Architecture: $ARCH
Maintainer: David Norris <david@localhost>
Section: utils
Priority: optional
Installed-Size: $INSTALLED_SIZE
Depends: $DEPENDS
Recommends: gnome-shell (>= 50~), yelp
Description: macOS-Help-style searchable menus, actions and docs for GNOME
 ammonite-help finds menu entries, actions, widgets and documentation for the
 focused application by combining org.gtk.Menus / org.gtk.Actions on the
 session bus, the AT-SPI2 accessibility bus and local documentation (Yelp
 topics, man page summaries, .desktop info, local notes).
 .
 It ships a session D-Bus service (com.webaugur.AmmoniteHelp), the
 ammonite-help command-line tool (serve, query, activate, reveal, toggle,
 status) and a GNOME Shell 50 extension that shows a search HUD (Super+/)
 and draws a pointer arrow at the matching menu item or widget.
 .
 The package is standalone and does not depend on any other Ammonite
 component.
EOFC
chmod 644 "$D/DEBIAN/control"

chmod -R go-w,a+rX "$D"
mkdir -p "$OUT"
rm -f "$DEB"
dpkg-deb --root-owner-group --build "$D" "$DEB" >/dev/null
echo "built $DEB"
dpkg-deb -I "$DEB"
