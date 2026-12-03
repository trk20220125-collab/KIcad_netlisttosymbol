#!/usr/bin/env bash
# Build kicad-netlist-tools (BoardView/KiCad PCB Netlist Exporter + Netlist to KiCad Symbol Converter) .deb package
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_DIR="$ROOT_DIR/pkg/kicad-netlist-tools_1.2"
SRC_BOARDVIEW="$ROOT_DIR/deepseek_python_20261201_a7fdb5.py"
SRC_SYMBOL="$ROOT_DIR/netlist_to_kicad_symbol.py"
DEB_OUT="$ROOT_DIR/pkg/kicad-netlist-tools_1.2_all.deb"

echo "==> Preparing package directory: $PKG_DIR"
rm -rf "$PKG_DIR"
mkdir -p "$PKG_DIR/DEBIAN"
mkdir -p "$PKG_DIR/usr/bin"
mkdir -p "$PKG_DIR/usr/share/kicad-netlist-tools"
mkdir -p "$PKG_DIR/usr/share/applications"

echo "==> Copying source files"
cp "$SRC_BOARDVIEW" "$PKG_DIR/usr/share/kicad-netlist-tools/deepseek_python_20261201_a7fdb5.py"
chmod 644 "$PKG_DIR/usr/share/kicad-netlist-tools/deepseek_python_20261201_a7fdb5.py"

cp "$SRC_SYMBOL" "$PKG_DIR/usr/share/kicad-netlist-tools/netlist_to_kicad_symbol.py"
chmod 644 "$PKG_DIR/usr/share/kicad-netlist-tools/netlist_to_kicad_symbol.py"

cat > "$PKG_DIR/usr/bin/kicad-netlist-exporter" << 'LAUNCHER1'
#!/usr/bin/env python3
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "share" / "kicad-netlist-tools"
if APP_DIR.exists():
    sys.path.insert(0, str(APP_DIR))

from deepseek_python_20261201_a7fdb5 import App

if __name__ == "__main__":
    App().mainloop()
LAUNCHER1
chmod 755 "$PKG_DIR/usr/bin/kicad-netlist-exporter"

cat > "$PKG_DIR/usr/bin/kicad-symbol-converter" << 'LAUNCHER2'
#!/usr/bin/env python3
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "share" / "kicad-netlist-tools"
if APP_DIR.exists():
    sys.path.insert(0, str(APP_DIR))

from netlist_to_kicad_symbol import App

if __name__ == "__main__":
    App().mainloop()
LAUNCHER2
chmod 755 "$PKG_DIR/usr/bin/kicad-symbol-converter"

cat > "$PKG_DIR/DEBIAN/control" << 'CONTROL'
Package: kicad-netlist-tools
Version: 1.2
Section: utils
Priority: optional
Architecture: all
Depends: python3, python3-tk
Maintainer: User <user@example.com>
Description: KiCad Netlist Tools - BoardView Exporter and Symbol Converter
 Part 1: BoardView / KiCad PCB Netlist Exporter
  Reads a GenCAD/CAMCAD BoardView (.CAD/.txt) or KiCad PCB (.kicad_pcb) file,
  parses pin/pad positions and net assignments, joins by (refdes, pin), and
  exports a netlist CSV (refdes, pin, net, x, y, layer, rotation). Tkinter GUI
  with dropdown component selector (complex->simple), simple/complex view.
 Part 2: Netlist to KiCad Symbol Converter
  Imports a netlist CSV, parses PART separator rows to split pins into
  multi-part symbol units, auto-groups pins by net prefix (DQA, DQB, ...),
  and exports a KiCad .kicad_sym library file with dynamic symbol body
  sizing, pins on the right edge rotated 180 degrees.
CONTROL

cat > "$PKG_DIR/usr/share/applications/kicad-netlist-exporter.desktop" << 'DESKTOP1'
[Desktop Entry]
Name=KiCad Netlist Exporter
Comment=Export netlist CSV from BoardView or KiCad PCB files
Exec=kicad-netlist-exporter
Icon=kicad-netlist-exporter
Type=Application
Categories=Utility;Development;
Terminal=false
DESKTOP1

cat > "$PKG_DIR/usr/share/applications/kicad-symbol-converter.desktop" << 'DESKTOP2'
[Desktop Entry]
Name=KiCad Symbol Converter
Comment=Convert netlist CSV to KiCad symbol library (.kicad_sym)
Exec=kicad-symbol-converter
Icon=kicad-symbol-converter
Type=Application
Categories=Utility;Development;
Terminal=false
DESKTOP2

echo "==> Setting DEBIAN directory permissions"
chmod 755 "$PKG_DIR/DEBIAN"

echo "==> Building .deb package: $DEB_OUT"
dpkg-deb --build --root-owner-group "$PKG_DIR" "$DEB_OUT"

echo "==> Done: $DEB_OUT"
ls -la "$DEB_OUT"
