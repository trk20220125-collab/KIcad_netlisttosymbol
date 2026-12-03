# KiCad Netlist Tools

A two-part electronics design toolchain for working with BoardView files, KiCad PCB files, and KiCad symbol libraries.

## Contents

| File | Description |
|------|-------------|
| `deepseek_python_20261201_a7fdb5.py` | Part 1: BoardView / KiCad PCB Netlist Exporter GUI |
| `netlist_to_kicad_symbol.py` | Part 2: Netlist to KiCad Symbol Converter GUI |
| `build_deb.sh` | Build script for `kicad-netlist-tools_1.2_all.deb` |

---

## Part 1: BoardView / KiCad PCB Netlist Exporter

**File:** `deepseek_python_20261201_a7fdb5.py`  
**Command:** `kicad-netlist-exporter`

### Features
- Parses GenCAD / CAMCAD BoardView (`.CAD` / `.txt`) files
- Parses KiCad PCB (`.kicad_pcb`) files via S-expression parser
- Joins pins/pads by `(refdes, pin)` to build netlists
- Exports netlist CSV: `refdes, pin, net, x, y, layer, rotation`
- Dropdown component selector (complex → simple view)
- Simple/complex pin view toggle
- "Unconnected/unrouted" labeling with top-sorting
- CSV export

### Input Format (BoardView)
```
PIN refdes ident x y layer rotation flags
NODE refdes pin netname
```

### Input Format (KiCad PCB)
Standard `.kicad_pcb` S-expression format with modules, pads, and nets.

---

## Part 2: Netlist to KiCad Symbol Converter

**File:** `netlist_to_kicad_symbol.py`  
**Command:** `kicad-symbol-converter`

### Features
- Imports netlist CSV (`refdes, pin, net, x, y, layer, rotation`)
- Parses `PART` separator rows to split pins into multi-part symbol units
- Auto-groups pins by net prefix (DQA, DQB, DQC, DQD, etc.) into units
- "Add Marks" button to auto-insert `PART` separators based on net changes
- Pin type assignment per unit (input, output, bidirectional, passive, tri-state, clock, power)
- Exports KiCad `.kicad_sym` library files with:
  - Dynamic symbol body sizing based on pin count and net name length
  - Pins on the right edge of the symbol body, rotated 180°
  - Proper KiCad symbol format (nested units, properties, embedded_fonts)

### Netlist CSV Format

Regular pin rows:
```
U1,AH17,+0.75V_S5,,,,
U1,AH18,+0.75V_S5,,,,
```

PART separator rows (mark the end of a pin group / start of a new unit):
```
==========================PART;A,0_75V_S5_INPUT
==========================PART;B,1_8V_S5_INPUT
```

Columns: `refdes, pin, net, x, y, layer, rotation`

### PART Separator Format
```
==========================PART;<unit_letter>,<unit_name>
```
- `unit_letter`: A, B, C, ... (maps to symbol unit 1, 2, 3, ...)
- `unit_name`: descriptive name for the unit (e.g. `0_75V_S5_INPUT`)

### Gemini Marker Format (alternative)
```
=== | U1 | UnitName (+net) ===
```

---

## Installation

### From Deb Package
```bash
sudo dpkg -i kicad-netlist-tools_1.2_all.deb
```

This installs:
- `kicad-netlist-exporter` — BoardView/KiCad PCB netlist exporter
- `kicad-symbol-converter` — Netlist to KiCad symbol converter

### From Source
```bash
python3 deepseek_python_20261201_a7fdb5.py      # Part 1
python3 netlist_to_kicad_symbol.py              # Part 2
```

Requires: Python 3, tkinter (`python3-tk`)

---

## Building the Deb Package

```bash
chmod +x build_deb.sh
./build_deb.sh
```

Output: `pkg/kicad-netlist-tools_1.2_all.deb`

---

## Workflow Example

1. **Export netlist** from BoardView or KiCad PCB using Part 1 → saves `netlist.csv`
2. **Import** `netlist.csv` into Part 2
3. **Add Marks** (optional) — auto-insert `PART` separators to split pins into units
4. **Assign pin types** per unit in the units panel
5. **Export Symbol** → saves `symbol.kicad_sym` loadable in KiCad

---

## KiCad Symbol Format

Exported `.kicad_sym` files match the real KiCad symbol library format:
- Top-level: `(kicad_symbol_lib)` with version, generator info
- Main symbol with properties (Reference, Value, Footprint, Datasheet, Description)
- Units nested inside the main symbol (`symbol "NAME_1_1"`, `symbol "NAME_2_1"`, etc.)
- Pins with `(pin <direction> line (at x y rot) (length 2.54) (name ...) (number ...))`
- Terminator: `(embedded_fonts no)`

---

## License

MIT
