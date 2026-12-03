#!/usr/bin/env python3
"""
Netlist to KiCad Symbol Converter
- Imports a netlist CSV (refdes, pin, net, x, y, layer, rotation)
- Parses PART separator rows (==========================PART;<unit>,<name>)
  to split pins into multi-part symbol units
- Auto-groups pins by net prefix (DQA, DQB, DQC, DQD, etc.) into units
- Groups pins by net/type for assignment to different symbol parts
- Exports a KiCad symbol (.kicad_sym) file with one unit per part
- Tkinter GUI with imported list preview (marks shown), part management, and symbol export
"""
import re
import csv
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from dataclasses import dataclass, field
from collections import defaultdict


# ---------------- data model ----------------

PART_SEP_RE = re.compile(r'^={10,}PART;\s*(\S+)\s*$')
DQ_PREFIX_RE = re.compile(r'^(DQ[A-Z])')


@dataclass
class NetPin:
    refdes: str
    pin: str
    net: str
    x: float = 0.0
    y: float = 0.0
    layer: str = ''
    rotation: float = 0.0
    unit: str = ''          # part/unit letter (A, B, ...) from PART separator
    unit_name: str = ''     # part name (e.g. 0.75V_INPUT)
    pin_type: str = 'input' # KiCad pin direction: input/output/bidirectional/passive/tri-state/etc.
    show_name: bool = True
    show_number: bool = True
    is_separator: bool = False  # True if this row is a PART separator marker


@dataclass
class SymbolUnit:
    unit: str               # A, B, C...
    unit_name: str
    pins: list = field(default_factory=list)


def parse_netlist_csv(path):
    """Parse a netlist CSV into pins and symbol units.

    Regular rows: refdes,pin,net,x,y,layer,rotation
    PART separator rows: ==========PART;<unit>,<unit_name>

    A PART separator labels the group of pins that came BEFORE it
    (since the previous separator or start of file).

    If no PART separators exist, pins are auto-grouped by net prefix
    (e.g. DQA*, DQB*, DQC*, DQD*) into units.
    """
    pins = []
    units = {}          # unit letter -> SymbolUnit
    buffer = []         # pins accumulated since last separator
    has_separators = False

    def flush_buffer(unit_letter, unit_name):
        """Assign buffered pins to a unit."""
        if unit_letter not in units:
            units[unit_letter] = SymbolUnit(unit=unit_letter, unit_name=unit_name)
        for p in buffer:
            p.unit = unit_letter
            p.unit_name = unit_name
            units[unit_letter].pins.append(p)
        pins.extend(buffer)
        buffer.clear()

    with open(path, newline='', encoding='utf-8', errors='replace') as f:
        reader = csv.reader(f)
        header = next(reader, None)
        for row in reader:
            if not row or not any(c.strip() for c in row):
                continue
            # Detect PART separator row
            first = row[0].strip()
            m = PART_SEP_RE.match(first)
            if m:
                has_separators = True
                unit_letter = m.group(1)
                unit_name = row[1].strip() if len(row) > 1 else ''
                flush_buffer(unit_letter, unit_name)
                # Add a separator entry so it shows in the imported list
                sep_pin = NetPin(
                    refdes='', pin='', net='',
                    unit=unit_letter, unit_name=unit_name,
                    is_separator=True,
                )
                pins.append(sep_pin)
                continue

            # Regular pin row
            refdes = row[0].strip() if len(row) > 0 else ''
            pin = row[1].strip() if len(row) > 1 else ''
            net = row[2].strip() if len(row) > 2 else ''
            x = float(row[3]) if len(row) > 3 and row[3].strip() else 0.0
            y = float(row[4]) if len(row) > 4 and row[4].strip() else 0.0
            layer = row[5].strip() if len(row) > 5 else ''
            rotation = float(row[6]) if len(row) > 6 and row[6].strip() else 0.0

            np = NetPin(
                refdes=refdes, pin=pin, net=net,
                x=x, y=y, layer=layer, rotation=rotation,
            )
            buffer.append(np)

    # Assign any remaining pins (after last separator)
    if buffer:
        if units:
            # Auto-group remaining pins by prefix (DQA, DQB, ...) into new units
            # instead of lumping them all into the last unit.
            start_letter = chr(ord(sorted(units)[-1]) + 1)
            _autogroup_by_prefix(buffer, units, start_letter=start_letter)
            pins.extend(buffer)
        else:
            flush_buffer('A', '')

    # If no PART separators existed, auto-group by net prefix (DQA, DQB, etc.)
    if not has_separators and pins:
        _autogroup_by_prefix(pins, units)

    return pins, units


def _autogroup_by_prefix(pins, units, start_letter='A'):
    """Auto-assign pins to units based on net name prefix (DQA, DQB, ...).

    Pins are grouped by their DQ prefix (DQA, DQB, DQC, ...) into separate
    units. Remaining pins go into an 'OTHER' unit.
    """
    # Group pins by their DQ prefix
    prefix_groups = defaultdict(list)
    other_pins = []
    for p in pins:
        m = DQ_PREFIX_RE.match(p.net)
        if m:
            prefix_groups[m.group(1)].append(p)
        else:
            other_pins.append(p)

    # Assign DQ groups to units starting from start_letter
    unit_letter = ord(start_letter)
    for prefix in sorted(prefix_groups):
        unit = chr(unit_letter)
        unit_letter += 1
        if unit not in units:
            units[unit] = SymbolUnit(unit=unit, unit_name=f'{prefix}_GROUP')
        for p in prefix_groups[prefix]:
            p.unit = unit
            p.unit_name = f'{prefix}_GROUP'
            units[unit].pins.append(p)

    # Assign remaining pins to the next unit
    if other_pins:
        unit = chr(unit_letter)
        if unit not in units:
            units[unit] = SymbolUnit(unit=unit, unit_name='OTHER')
        for p in other_pins:
            p.unit = unit
            p.unit_name = 'OTHER'
            units[unit].pins.append(p)


def group_pins_by_net(pins):
    """Group pins by net name for type-based assignment."""
    groups = defaultdict(list)
    for p in pins:
        if not p.is_separator:
            groups[p.net].append(p)
    return dict(groups)


# ---------------- KiCad symbol export ----------------

def escape_kicad_string(s):
    """Escape a string for use inside a KiCad S-expression string."""
    return s.replace('\\', '\\\\').replace('"', '\\"')


def pin_direction_to_kicad(pin_type):
    """Map a pin type string to a KiCad pin direction."""
    t = pin_type.lower()
    mapping = {
        'input': 'input',
        'output': 'output',
        'bidirectional': 'bidirectional',
        'bi': 'bidirectional',
        'passive': 'passive',
        'tri-state': 'tri-state',
        'tristate': 'tri-state',
        'clock': 'input',
        'power': 'passive',
    }
    return mapping.get(t, 'input')


def pin_direction_to_kicad(pin_type):
    """Map a pin type string to a KiCad pin direction."""
    t = pin_type.lower()
    mapping = {
        'input': 'input',
        'output': 'output',
        'bidirectional': 'bidirectional',
        'bi': 'bidirectional',
        'passive': 'power_in',
        'power': 'power_in',
        'tri-state': 'tri-state',
        'tristate': 'tri-state',
        'clock': 'input',
    }
    return mapping.get(t, 'input')


def export_kicad_symbol(symbol_name, units, output_path, refdes='U1'):
    """Export pins grouped by unit to a KiCad .kicad_sym file.

    Matches the real KiCad symbol library format (from XCKU040-FBVA676.kicad_sym):
    - Units are nested inside the main symbol
    - Properties (Reference, Value, Footprint, etc.) on the main symbol
    - Pins use (pin <dir> line (at x y rot) (length 2.54) (name ...) (number ...))
    - Ends with (embedded_fonts no)
    """
    lines = []
    lines.append('(kicad_symbol_lib')
    lines.append('\t(version 20251024)')
    lines.append('\t(generator "kicad_symbol_editor")')
    lines.append('\t(generator_version "10.0")')
    lines.append(f'\t(symbol "{escape_kicad_string(symbol_name)}"')
    lines.append('\t\t(exclude_from_sim no)')
    lines.append('\t\t(in_bom yes)')
    lines.append('\t\t(on_board yes)')
    lines.append('\t\t(in_pos_files yes)')
    lines.append('\t\t(duplicate_pin_numbers_are_jumpers no)')
    lines.append(f'\t\t(property "Reference" "{refdes}"')
    lines.append('\t\t\t(at 0 48.26 0)')
    lines.append('\t\t\t(show_name no)')
    lines.append('\t\t\t(do_not_autoplace no)')
    lines.append('\t\t\t(effects')
    lines.append('\t\t\t\t(font')
    lines.append('\t\t\t\t\t(size 1.27 1.27)')
    lines.append('\t\t\t\t)')
    lines.append('\t\t\t)')
    lines.append('\t\t)')
    lines.append(f'\t\t(property "Value" "{escape_kicad_string(symbol_name)}"')
    lines.append('\t\t\t(at 0 -48.26 0)')
    lines.append('\t\t\t(show_name no)')
    lines.append('\t\t\t(do_not_autoplace no)')
    lines.append('\t\t\t(effects')
    lines.append('\t\t\t\t(font')
    lines.append('\t\t\t\t\t(size 1.27 1.27)')
    lines.append('\t\t\t\t)')
    lines.append('\t\t\t)')
    lines.append('\t\t)')
    lines.append(f'\t\t(property "Footprint" "{symbol_name}:{symbol_name}"')
    lines.append('\t\t\t(at 0 0 0)')
    lines.append('\t\t\t(show_name no)')
    lines.append('\t\t\t(do_not_autoplace no)')
    lines.append('\t\t\t(hide yes)')
    lines.append('\t\t\t(effects')
    lines.append('\t\t\t\t(font')
    lines.append('\t\t\t\t\t(size 1.27 1.27)')
    lines.append('\t\t\t\t)')
    lines.append('\t\t\t)')
    lines.append('\t\t)')
    lines.append('\t\t(property "Datasheet" ""')
    lines.append('\t\t\t(at 0 0 0)')
    lines.append('\t\t\t(show_name no)')
    lines.append('\t\t\t(do_not_autoplace no)')
    lines.append('\t\t\t(hide yes)')
    lines.append('\t\t\t(effects')
    lines.append('\t\t\t\t(font')
    lines.append('\t\t\t\t\t(size 1.27 1.27)')
    lines.append('\t\t\t\t)')
    lines.append('\t\t\t)')
    lines.append('\t\t)')
    lines.append('\t\t(property "Description" ""')
    lines.append('\t\t\t(at 0 0 0)')
    lines.append('\t\t\t(show_name no)')
    lines.append('\t\t\t(do_not_autoplace no)')
    lines.append('\t\t\t(hide yes)')
    lines.append('\t\t\t(effects')
    lines.append('\t\t\t\t(font')
    lines.append('\t\t\t\t\t(size 1.27 1.27)')
    lines.append('\t\t\t\t)')
    lines.append('\t\t\t)')
    lines.append('\t\t)')

    # Sort units: A, B, C...
    sorted_units = sorted(units.items(), key=lambda kv: kv[0])

    for unit_letter, unit in sorted_units:
        unit_num = ord(unit_letter.upper()) - ord('A') + 1
        unit_sym_name = f'{symbol_name}_{unit_num}_1'

        # Collect valid (non-separator) pins with their vertical positions
        pin_spacing = 2.54  # 100 mils
        y_padding = 5.08    # 200 mils padding above/below pin stack
        char_width = 0.5    # approx mm per character at 0.76 font size
        min_body_width = 10.0  # minimum symbol body width (mm)

        valid_pins = []
        y_offset = 0.0
        for pin in unit.pins:
            if pin.is_separator or (not pin.pin and not pin.net):
                continue
            valid_pins.append((pin, y_offset))
            y_offset += pin_spacing

        if not valid_pins:
            continue  # skip empty units

        # Calculate rectangle bounds from pin positions and name lengths
        first_y = valid_pins[0][1]
        last_y = valid_pins[-1][1]
        y_start = first_y - y_padding
        y_end = last_y + y_padding

        max_name_len = max(
            len(escape_kicad_string(pin.net if pin.net else pin.pin if pin.pin else '?'))
            for pin, _ in valid_pins
        )
        name_width = max_name_len * char_width + 2.54  # space for name inside body

        # Rectangle right edge stays at 0.00; pins are offset 5.08mm to the right of it
        x_end = 0.0                                    # right edge of symbol body (unchanged)
        pin_x = x_end + 2.54                           # pins placed 2.54mm to the right of body
        x_start = -max(name_width, min_body_width)     # body extends left to fit names

        lines.append(f'\t\t(symbol "{escape_kicad_string(unit_sym_name)}"')
        lines.append('\t\t\t(rectangle')
        lines.append(f'\t\t\t\t(start {x_start:.2f} {y_start:.2f})')
        lines.append(f'\t\t\t\t(end {x_end:.2f} {y_end:.2f})')
        lines.append('\t\t\t\t(stroke')
        lines.append('\t\t\t\t\t(width 0.254)')
        lines.append('\t\t\t\t\t(type default)')
        lines.append('\t\t\t\t)')
        lines.append('\t\t\t\t(fill')
        lines.append('\t\t\t\t\t(type background)')
        lines.append('\t\t\t\t)')
        lines.append('\t\t\t)')
        lines.append(f'\t\t\t(text "{unit_sym_name}"')
        lines.append('\t\t\t\t(at 0 26.67 0)')
        lines.append('\t\t\t\t(effects')
        lines.append('\t\t\t\t\t(font')
        lines.append('\t\t\t\t\t\t(size 1.02 1.02)')
        lines.append('\t\t\t\t\t)')
        lines.append('\t\t\t\t)')
        lines.append('\t\t\t)')

        # Place pins on the right edge of the symbol body, connecting side on right
        for pin, y_offset in valid_pins:
            direction = pin_direction_to_kicad(pin.pin_type)
            pin_num = escape_kicad_string(pin.pin if pin.pin else '?')
            pin_name = escape_kicad_string(pin.net if pin.net else pin.pin if pin.pin else '?')
            lines.append(f'\t\t\t(pin {direction} line')
            lines.append(f'\t\t\t\t(at {pin_x:.2f} {y_offset:.2f} 180)')
            lines.append(f'\t\t\t\t(length 2.54)')
            lines.append(f'\t\t\t\t(name "{pin_name}"')
            lines.append(f'\t\t\t\t\t(effects')
            lines.append(f'\t\t\t\t\t\t(font')
            lines.append(f'\t\t\t\t\t\t\t(size 0.76 0.76)')
            lines.append(f'\t\t\t\t\t\t)')
            lines.append(f'\t\t\t\t\t)')
            lines.append(f'\t\t\t\t)')
            lines.append(f'\t\t\t\t(number "{pin_num}"')
            lines.append(f'\t\t\t\t\t(effects')
            lines.append(f'\t\t\t\t\t\t(font')
            lines.append(f'\t\t\t\t\t\t\t(size 0.76 0.76)')
            lines.append(f'\t\t\t\t\t\t)')
            lines.append(f'\t\t\t\t\t)')
            lines.append(f'\t\t\t\t)')
            lines.append(f'\t\t\t)')

        lines.append('\t\t)')  # end unit symbol

    lines.append('\t\t(embedded_fonts no)')
    lines.append('\t)')  # end main symbol
    lines.append(')')  # end kicad_symbol_lib

    text = '\n'.join(lines) + '\n'
    Path(output_path).write_text(text, encoding='utf-8')
    return text


# ---------------- GUI ----------------

class App(tk.Tk):
    COLS = [
        ('refdes', 'RefDes', 80, 'w'),
        ('pin', 'Pin', 80, 'w'),
        ('net', 'Net', 200, 'w'),
        ('unit', 'Unit', 60, 'center'),
        ('unit_name', 'Unit Name', 150, 'w'),
        ('pin_type', 'Pin Type', 100, 'w'),
    ]

    def __init__(self):
        super().__init__()
        self.title('Netlist to KiCad Symbol')
        self.geometry('1200x700')
        self.minsize(900, 500)

        self.netlist_path = tk.StringVar()
        self.symbol_name_var = tk.StringVar(value='U1')
        self.output_path = tk.StringVar(value='symbol.kicad_sym')
        self.status_var = tk.StringVar(value='Ready.')

        self._pins = []
        self._units = {}
        self._net_groups = {}
        self._build_ui()

    def _build_ui(self):
        top = ttk.Frame(self, padding=(12, 10))
        top.pack(fill='x')

        # Row 1: Netlist file
        ttk.Label(top, text='Netlist CSV:', width=14).grid(row=0, column=0, sticky='w')
        ttk.Entry(top, textvariable=self.netlist_path).grid(row=0, column=1, sticky='ew', padx=(0, 6))
        ttk.Button(top, text='Browse…', command=self._pick_netlist).grid(row=0, column=2, sticky='ew')

        # Row 2: Symbol name
        ttk.Label(top, text='Symbol name:', width=14).grid(row=1, column=0, sticky='w', pady=(6, 0))
        ttk.Entry(top, textvariable=self.symbol_name_var).grid(row=1, column=1, sticky='ew', padx=(0, 6), pady=(6, 0))

        # Row 3: Output
        ttk.Label(top, text='Output .kicad_sym:', width=14).grid(row=2, column=0, sticky='w', pady=(6, 0))
        ttk.Entry(top, textvariable=self.output_path).grid(row=2, column=1, sticky='ew', padx=(0, 6), pady=(6, 0))
        ttk.Button(top, text='Save as…', command=self._pick_output).grid(row=2, column=2, sticky='ew', pady=(6, 0))

        # Row 4: buttons
        ctrl = ttk.Frame(top)
        ctrl.grid(row=3, column=0, columnspan=3, sticky='ew', pady=(10, 0))
        ttk.Button(ctrl, text='  Import  ', command=self.import_netlist).pack(side='left', padx=4)
        ttk.Button(ctrl, text='Add Marks', command=self.add_marks).pack(side='left', padx=4)
        ttk.Button(ctrl, text='Export Symbol', command=self.export_symbol).pack(side='right', padx=4)

        top.columnconfigure(1, weight=1)

        # Paned window: pins list (left) | units summary (right)
        paned = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        paned.pack(fill='both', expand=True, padx=12, pady=6)

        # Left: imported pins list
        left_frame = ttk.Frame(paned)
        paned.add(left_frame, weight=3)

        ttk.Label(left_frame, text='Imported Pins (netlist)', font=('TkDefaultFont', 10, 'bold')).pack(anchor='w')
        self.tree = ttk.Treeview(left_frame, columns=[c[0] for c in self.COLS],
                                 show='headings', selectmode='extended')
        for key, title, width, anchor in self.COLS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor=anchor, stretch=(key == 'net'))

        vsb = ttk.Scrollbar(left_frame, orient='vertical', command=self.tree.yview)
        hsb = ttk.Scrollbar(left_frame, orient='horizontal', command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.pack(side='left', fill='both', expand=True)
        vsb.pack(side='right', fill='y')
        hsb.pack(side='bottom', fill='x')

        # Right: units summary
        right_frame = ttk.Frame(paned)
        paned.add(right_frame, weight=1)

        ttk.Label(right_frame, text='Symbol Units (Parts)', font=('TkDefaultFont', 10, 'bold')).pack(anchor='w', pady=(0, 6))

        self.units_tree = ttk.Treeview(right_frame, columns=('unit', 'unit_name', 'pin_count'),
                                       show='headings', selectmode='browse')
        self.units_tree.heading('unit', text='Unit')
        self.units_tree.heading('unit_name', text='Name')
        self.units_tree.heading('pin_count', text='Pins')
        self.units_tree.column('unit', width=60, anchor='center')
        self.units_tree.column('unit_name', width=150, anchor='w')
        self.units_tree.column('pin_count', width=60, anchor='center')
        self.units_tree.pack(fill='both', expand=True)

        # Pin type assignment for selected unit
        type_frame = ttk.LabelFrame(right_frame, text='Pin Type for Selected Unit', padding=(6, 6))
        type_frame.pack(fill='x', pady=(10, 0))
        ttk.Label(type_frame, text='Type:').pack(side='left')
        self.pin_type_var = tk.StringVar(value='input')
        type_combo = ttk.Combobox(type_frame, textvariable=self.pin_type_var,
                                  values=['input', 'output', 'bidirectional', 'passive', 'tri-state', 'clock', 'power'],
                                  state='readonly', width=14)
        type_combo.pack(side='left', padx=(6, 0))
        ttk.Button(type_frame, text='Apply to Unit', command=self._apply_type_to_unit).pack(side='left', padx=(6, 0))

        # Status bar
        status = ttk.Frame(self, padding=(12, 6))
        status.pack(fill='x')
        ttk.Label(status, textvariable=self.status_var).pack(side='left')

    # ---------- file pickers ----------
    def _pick_netlist(self):
        p = filedialog.askopenfilename(
            title='Select Netlist CSV',
            filetypes=[('CSV', '*.csv'), ('All files', '*.*')])
        if p:
            self.netlist_path.set(p)

    def _pick_output(self):
        p = filedialog.asksaveasfilename(
            title='Save KiCad Symbol',
            defaultextension='.kicad_sym',
            filetypes=[('KiCad Symbol', '*.kicad_sym'), ('All files', '*.*')])
        if p:
            self.output_path.set(p)

    # ---------- import ----------
    def import_netlist(self):
        path = self.netlist_path.get()
        if not path:
            self._notify('No file', 'Please select a netlist CSV file first.')
            return
        try:
            pins, units = parse_netlist_csv(path)
        except Exception as ex:
            self._notify('Import error', f'{type(ex).__name__}: {ex}')
            return

        self._pins = pins
        self._units = units
        self._net_groups = group_pins_by_net(pins)

        self._populate_pins_tree(pins)
        self._populate_units_tree(units)

        total_pins = sum(1 for p in pins if not p.is_separator)
        num_seps = sum(1 for p in pins if p.is_separator)
        num_units = len(units)
        self.status_var.set(
            f'Imported: {total_pins} pins | {num_units} unit(s) | {num_seps} mark(s) | '
            + ', '.join(f'{u}({len(up.pins)})' for u, up in sorted(units.items()))
        )

    def _populate_pins_tree(self, pins):
        self.tree.delete(*self.tree.get_children())
        for p in pins:
            if p.is_separator:
                self.tree.insert('', 'end', values=(
                    '===', 'PART MARK', f'{p.unit_name} ({p.unit})', p.unit, p.unit_name, '—',
                ), tags=('separator',))
            else:
                self.tree.insert('', 'end', values=(
                    p.refdes, p.pin, p.net, p.unit or '—',
                    p.unit_name or '—', p.pin_type,
                ))
        self.tree.tag_configure('separator', background='#ffe6e6', foreground='#990000')

    def _populate_units_tree(self, units):
        self.units_tree.delete(*self.units_tree.get_children())
        for unit_letter in sorted(units):
            unit = units[unit_letter]
            self.units_tree.insert('', 'end', values=(
                unit.unit, unit.unit_name, len(unit.pins),
            ))

    # ---------- pin type assignment ----------
    def _apply_type_to_unit(self):
        if not self._units:
            self._notify('No units', 'Import a netlist first.')
            return
        selected = self.units_tree.selection()
        if not selected:
            self._notify('No unit selected', 'Select a unit in the units list.')
            return
        item = self.units_tree.item(selected[0])
        unit_letter = item['values'][0]
        ptype = self.pin_type_var.get()
        for p in self._units[unit_letter].pins:
            p.pin_type = ptype
        self._populate_pins_tree(self._pins)
        self.status_var.set(f'Applied "{ptype}" to unit {unit_letter} ({len(self._units[unit_letter].pins)} pins)')

    # ---------- add PART marks ----------
    def add_marks(self):
        """Auto-insert PART separator rows into the netlist CSV based on net changes.

        Scans the loaded netlist file and inserts a separator row
        '==========================PART;<unit>,<unit_name>' after each group of
        pins that share the same net. Units are lettered A, B, C... and the unit
        name is derived from the net name (e.g. +0.75V_S5 -> 0_75V_S5_INPUT).
        Existing PART separators are skipped (not duplicated).
        """
        path = self.netlist_path.get()
        if not path:
            self._notify('No file', 'Please select a netlist CSV file first.')
            return

        # Read raw rows
        rows = []
        with open(path, newline='', encoding='utf-8', errors='replace') as f:
            reader = csv.reader(f)
            header = next(reader, None)
            for row in reader:
                if not row or not any(c.strip() for c in row):
                    continue
                rows.append(row)

        if not rows:
            self._notify('Empty file', 'The netlist CSV has no data rows.')
            return

        # Build new rows: insert PART separator after each net group ends
        new_rows = []
        unit_letter = ord('A')
        prev_net = None
        pending_sep = None  # (sep_row, unit_name) waiting to be inserted

        for row in rows:
            first = row[0].strip()
            # Skip existing PART separator rows (we'll add fresh ones)
            if PART_SEP_RE.match(first):
                prev_net = None
                continue

            net = row[2].strip() if len(row) > 2 else ''

            # If net changed and we have a pending separator, insert it now
            # (this marks the end of the previous net group)
            if pending_sep is not None and net != prev_net:
                new_rows.append([pending_sep[0], pending_sep[1]])
                pending_sep = None

            new_rows.append(row)

            # If this is a new net, set up a pending separator for when this group ends
            if net and net != prev_net:
                unit_name = net.lstrip('+').replace('.', '_') + '_INPUT'
                pending_sep = (f'==========================PART;{chr(unit_letter)}', unit_name)
                unit_letter += 1

            prev_net = net

        # Insert any remaining pending separator at end of file
        if pending_sep is not None:
            new_rows.append([pending_sep[0], pending_sep[1]])

        # Write back
        try:
            with open(path, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                if header:
                    writer.writerow(header)
                for r in new_rows:
                    writer.writerow(r)
        except Exception as ex:
            self._notify('Write failed', f'{type(ex).__name__}: {ex}')
            return

        num_marks = unit_letter - ord('A')
        self._notify(
            'Marks added',
            f'Inserted {num_marks} PART separator(s) into:\n{path}'
        )
        print(f'[NetlistToKiCadSymbol] Added {num_marks} PART marks to {path}')

    # ---------- export ----------
    def export_symbol(self):
        if not self._units:
            self._notify('Nothing to export', 'Import a netlist first.')
            return
        symbol_name = self.symbol_name_var.get().strip()
        if not symbol_name:
            self._notify('No symbol name', 'Please enter a symbol name.')
            return
        out_path = self.output_path.get().strip()
        if not out_path:
            self._notify('No output path', 'Please choose an output .kicad_sym file.')
            return
        try:
            export_kicad_symbol(symbol_name, self._units, out_path)
        except Exception as ex:
            self._notify('Export failed', f'{type(ex).__name__}: {ex}')
            return
        total_pins = sum(len(u.pins) for u in self._units.values())
        self._notify(
            'Exported',
            f'{total_pins} pins → {out_path}\n'
            f'{len(self._units)} unit(s): ' + ', '.join(sorted(self._units))
        )
        print(f'[NetlistToKiCadSymbol] {total_pins} pins, {len(self._units)} units → {out_path}')

    def _notify(self, title, message):
        try:
            messagebox.showinfo(title, message)
        except Exception:
            print(f'[{title}] {message}')


if __name__ == '__main__':
    App().mainloop()
