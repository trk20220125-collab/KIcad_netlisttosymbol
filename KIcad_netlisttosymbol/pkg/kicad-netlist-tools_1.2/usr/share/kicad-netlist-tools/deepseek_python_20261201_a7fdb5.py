#!/usr/bin/env python3
"""
BoardView / KiCad PCB Netlist Exporter
- Reads a GenCAD / CAMCAD BoardView (.CAD / .txt) file OR a KiCad PCB (.kicad_pcb) file
- Parses pin/pad positions and net assignments
- Joins by (refdes, pin) to export a netlist CSV: refdes, pin, net, x, y, layer, rotation
- Tkinter GUI with dropdown component selector (complex→simple), simple/complex view, and CSV export
"""
import re
import csv
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from dataclasses import dataclass, field
from collections import defaultdict


# ---------------- S-expression parser (for .kicad_pcb) ----------------

def _tokenize(s):
    """Tokenize an S-expression string into atoms and parens."""
    tokens = []
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c.isspace():
            i += 1
            continue
        if c == '(':
            tokens.append('(')
            i += 1
        elif c == ')':
            tokens.append(')')
            i += 1
        elif c == '"':
            j = i + 1
            buf = []
            while j < n:
                if s[j] == '\\' and j + 1 < n:
                    buf.append(s[j + 1])
                    j += 2
                elif s[j] == '"':
                    break
                else:
                    buf.append(s[j])
                    j += 1
            tokens.append(''.join(buf))
            i = j + 1
        else:
            j = i
            while j < n and not s[j].isspace() and s[j] not in '()"\'':
                j += 1
            tok = s[i:j]
            # Convert to number when possible
            try:
                if '.' in tok or 'e' in tok.lower():
                    tokens.append(float(tok))
                else:
                    tokens.append(int(tok))
            except ValueError:
                tokens.append(tok)
            i = j
    return tokens


def _parse_sexpr(tokens, pos=0):
    """Parse tokens into nested lists. Returns (node, next_pos)."""
    if tokens[pos] != '(':
        return tokens[pos], pos + 1
    pos += 1
    lst = []
    while pos < len(tokens) and tokens[pos] != ')':
        node, pos = _parse_sexpr(tokens, pos)
        lst.append(node)
    return lst, pos + 1  # skip ')'


def parse_sexpr(text):
    """Parse an S-expression text into a nested list structure."""
    tokens = _tokenize(text)
    if not tokens:
        return []
    node, _ = _parse_sexpr(tokens, 0)
    return node if isinstance(node, list) else [node]


def _find_children(node, name):
    """Find direct child lists whose first element is `name`."""
    out = []
    if isinstance(node, list):
        for child in node:
            if isinstance(child, list) and child and child[0] == name:
                out.append(child)
    return out


def _find_child(node, name):
    """Find the first direct child list whose first element is `name`."""
    for child in _find_children(node, name):
        return child
    return None


def _child_at(node, idx):
    """Return the child at index idx of a list node (any type), or None."""
    if isinstance(node, list) and len(node) > idx:
        return node[idx]
    return None


def _str_at(node, idx):
    """Return the string child at index idx, or None."""
    v = _child_at(node, idx)
    return v if isinstance(v, str) else None


def _num_at(node, idx):
    """Return the numeric child at index idx as float, or None."""
    v = _child_at(node, idx)
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v)
        except ValueError:
            return None
    return None


def _atoms(node):
    """Return all atomic children (strings/numbers) of a list node."""
    return [c for c in node if not isinstance(c, list)]


# ---------------- KiCad PCB parsing ----------------

@dataclass
class PadPos:
    refdes: str
    pin: str
    x: float
    y: float
    layer: str
    rotation: float
    net: str


def parse_kicad_pcb(path):
    """Parse a KiCad PCB file into pad positions and net assignments."""
    text = Path(path).read_text(encoding='utf-8', errors='replace')
    tree = parse_sexpr(text)

    # Build net id -> name map from top-level (net id "name") entries
    net_map = {}
    for child in tree:
        if isinstance(child, list) and child and _str_at(child, 0) == 'net':
            net_id = _child_at(child, 1)
            net_name = _str_at(child, 2)
            if net_id is not None and net_name is not None:
                net_map[net_id] = net_name

    pads = {}  # (refdes, pin) -> PadPos

    for module in _find_children(tree, 'module'):
        refdes = None
        ref_node = _find_child(module, 'fp_text')
        if ref_node:
            # (fp_text reference U1 (at ...) (layer ...))
            ref_kind = _str_at(ref_node, 1)
            if ref_kind == 'reference':
                refdes = _str_at(ref_node, 2)
        if not refdes:
            continue

        for pad in _find_children(module, 'pad'):
            # (pad <pin> <type> <shape> (at x y rot) (size ...) (layers ...) [(net id "name")])
            pin = _str_at(pad, 1)
            if pin is None:
                continue

            at_node = _find_child(pad, 'at')
            x = y = rotation = 0.0
            if at_node:
                x = _num_at(at_node, 1) or 0.0
                y = _num_at(at_node, 2) or 0.0
                rotation = _num_at(at_node, 3) or 0.0

            layer = ''
            layers_node = _find_child(pad, 'layers')
            if layers_node:
                layer = _str_at(layers_node, 1) or ''

            net = ''
            net_node = _find_child(pad, 'net')
            if net_node:
                net_id = _child_at(net_node, 1)
                net_name = _str_at(net_node, 2)
                if net_name:
                    net = net_name
                elif net_id is not None:
                    net = net_map.get(net_id, str(net_id))

            pads[(refdes, pin)] = PadPos(
                refdes=refdes,
                pin=pin,
                x=x,
                y=y,
                layer=layer,
                rotation=rotation,
                net=net,
            )

    return pads


# ---------------- BoardView parsing ----------------

PIN_RE = re.compile(
    r'^PIN\s+(\S+)\s+(\S+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(\S+)\s+(-?[\d.]+)\s+(\S+)\s*$'
)
NODE_RE = re.compile(r'^NODE\s+(\S+)\s+(\S+)(?:\s+\S+)?\s*$')


@dataclass
class PinPos:
    refdes: str
    ident: str
    x: float
    y: float
    layer: str
    rotation: float


def parse_boardview(path):
    """Parse a GenCAD BoardView file into pin positions and net assignments."""
    text = Path(path).read_text(encoding='utf-8', errors='replace')
    lines = text.splitlines()

    pins = {}          # (refdes, ident) -> PinPos
    nets = {}          # (refdes, pin_designator) -> net name

    for line in lines:
        m = PIN_RE.match(line)
        if m:
            refdes, ident, x, y, layer, rotation, _flags = m.groups()
            pins[(refdes, ident)] = PinPos(
                refdes=refdes, ident=ident,
                x=float(x), y=float(y), layer=layer, rotation=float(rotation),
            )

    in_signals = False
    cur_net = None
    for line in lines:
        if line == '$SIGNALS':
            in_signals = True
            continue
        if in_signals and line == '$ENDSIGNALS':
            break
        if not in_signals:
            continue
        if line.startswith('SIGNAL '):
            cur_net = line[len('SIGNAL '):].strip()
        elif line.startswith('NODE ') and cur_net is not None:
            m = NODE_RE.match(line)
            if m:
                refdes, pin = m.group(1), m.group(2)
                nets[(refdes, pin)] = cur_net

    return pins, nets


UNROUTED_LABEL = 'unconnected/unrouted'


def component_list(pads_or_pins, nets=None, is_kicad=False):
    """Return list of (refdes, pin_count) sorted complex (most pins) -> simple."""
    counts = defaultdict(int)
    if is_kicad:
        for (refdes, _pin) in pads_or_pins:
            counts[refdes] += 1
    else:
        pins, nets = pads_or_pins, nets
        for (refdes, _pin) in set(pins) | set(nets):
            counts[refdes] += 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def build_rows_kicad(pads, component_filter=None, simple=False):
    """Build rows from KiCad PCB pads."""
    keys = {k for k in pads if not component_filter or k[0] == component_filter}

    if simple:
        groups = defaultdict(list)
        for refdes, pin in sorted(keys):
            pos = pads[(refdes, pin)]
            groups[pos.net or UNROUTED_LABEL].append(pos)

        rows = []
        for net in sorted(groups, key=lambda n: (n != UNROUTED_LABEL, -len(groups[n]), n)):
            members = groups[net]
            xs = [m.x for m in members]
            ys = [m.y for m in members]
            rows.append({
                'refdes': component_filter or '',
                'pin': f"{len(members)} pins",
                'net': net,
                'x': sum(xs) / len(xs) if xs else None,
                'y': sum(ys) / len(ys) if ys else None,
                'layer': members[0].layer if members else '',
                'rotation': members[0].rotation if members else None,
                '_simple': True,
                '_members': members,
            })
        return rows

    rows = []
    for refdes, pin in sorted(keys):
        pos = pads[(refdes, pin)]
        rows.append({
            'refdes': refdes,
            'pin': pin,
            'net': pos.net or UNROUTED_LABEL,
            'x': pos.x,
            'y': pos.y,
            'layer': pos.layer,
            'rotation': pos.rotation,
            '_simple': False,
        })
    # Move unrouted pins to the top, preserving relative order within each group
    unrouted = [r for r in rows if r['net'] == UNROUTED_LABEL]
    routed = [r for r in rows if r['net'] != UNROUTED_LABEL]
    return unrouted + routed


def build_rows_boardview(pins, nets, component_filter=None, simple=False):
    """Build rows from BoardView pins + nets."""
    net_keys = {k for k in nets if not component_filter or k[0] == component_filter}
    pin_keys = {k for k in pins if not component_filter or k[0] == component_filter}

    if simple:
        groups = defaultdict(list)
        for refdes, pin in sorted(net_keys):
            pos = pins.get((refdes, pin))
            groups[nets[(refdes, pin)] or UNROUTED_LABEL].append({
                'refdes': refdes, 'pin': pin,
                'x': pos.x if pos else None,
                'y': pos.y if pos else None,
                'layer': pos.layer if pos else '',
                'rotation': pos.rotation if pos else None,
            })
        for refdes, ident in sorted(pin_keys - net_keys):
            pos = pins[(refdes, ident)]
            groups[UNROUTED_LABEL].append({
                'refdes': refdes, 'pin': ident,
                'x': pos.x, 'y': pos.y,
                'layer': pos.layer, 'rotation': pos.rotation,
            })

        rows = []
        for net in sorted(groups, key=lambda n: (n != UNROUTED_LABEL, -len(groups[n]), n)):
            members = groups[net]
            xs = [m['x'] for m in members if m['x'] is not None]
            ys = [m['y'] for m in members if m['y'] is not None]
            rows.append({
                'refdes': component_filter or '',
                'pin': f"{len(members)} pins",
                'net': net,
                'x': (sum(xs) / len(xs)) if xs else None,
                'y': (sum(ys) / len(ys)) if ys else None,
                'layer': members[0]['layer'] if members else '',
                'rotation': members[0]['rotation'] if members else None,
                '_simple': True,
                '_members': members,
            })
        return rows

    rows = []
    seen = set()
    for refdes, pin in sorted(net_keys):
        pos = pins.get((refdes, pin))
        rows.append({
            'refdes': refdes, 'pin': pin, 'net': nets[(refdes, pin)] or UNROUTED_LABEL,
            'x': pos.x if pos else None, 'y': pos.y if pos else None,
            'layer': pos.layer if pos else '', 'rotation': pos.rotation if pos else None,
            '_simple': False,
        })
        seen.add((refdes, pin))
    for refdes, ident in sorted(pin_keys - seen):
        pos = pins[(refdes, ident)]
        rows.append({
            'refdes': refdes, 'pin': ident, 'net': UNROUTED_LABEL,
            'x': pos.x, 'y': pos.y, 'layer': pos.layer, 'rotation': pos.rotation,
            '_simple': False,
        })
    # Move unrouted pins to the top, preserving relative order within each group
    unrouted = [r for r in rows if r['net'] == UNROUTED_LABEL]
    routed = [r for r in rows if r['net'] != UNROUTED_LABEL]
    return unrouted + routed


# ---------------- GUI ----------------

class App(tk.Tk):
    COLS = [
        ('refdes', 'RefDes', 80, 'w'),
        ('pin', 'Pin', 80, 'w'),
        ('net', 'Net', 240, 'w'),
        ('x', 'X', 80, 'e'),
        ('y', 'Y', 80, 'e'),
        ('layer', 'Layer', 70, 'center'),
        ('rotation', 'Rotation', 80, 'e'),
    ]

    def __init__(self):
        super().__init__()
        self.title('BoardView / KiCad PCB Netlist Exporter')
        self.geometry('1180x680')
        self.minsize(900, 500)

        self.file_path = tk.StringVar()
        self.component_var = tk.StringVar(value='')
        self.simple_var = tk.BooleanVar(value=False)
        self.output_path = tk.StringVar(value='netlist.csv')
        self.status_var = tk.StringVar(value='Ready.')

        self._all_rows = []
        self._components = []
        self._is_kicad = False
        self._build_ui()

    def _build_ui(self):
        top = ttk.Frame(self, padding=(12, 10))
        top.pack(fill='x')

        # Row 1: file
        ttk.Label(top, text='BoardView / KiCad PCB:', width=20).grid(row=0, column=0, sticky='w')
        ttk.Entry(top, textvariable=self.file_path).grid(row=0, column=1, sticky='ew', padx=(0, 6))
        ttk.Button(top, text='Browse…', command=self._pick_file).grid(row=0, column=2, sticky='ew')

        # Row 2: component dropdown + simple view
        ttk.Label(top, text='Component:', width=20).grid(row=1, column=0, sticky='w', pady=(6, 0))
        self.comp_combo = ttk.Combobox(top, textvariable=self.component_var,
                                       state='readonly', width=30)
        self.comp_combo.grid(row=1, column=1, sticky='ew', padx=(0, 6), pady=(6, 0))
        self.comp_combo.bind('<<ComboboxSelected>>', lambda _e: self._on_component_change())
        ttk.Checkbutton(top, text='Simple view (group by net)',
                        variable=self.simple_var, command=self._refresh_view).grid(
                            row=1, column=2, sticky='w', pady=(6, 0))

        # Row 3: Output
        ttk.Label(top, text='Output CSV:', width=20).grid(row=2, column=0, sticky='w', pady=(6, 0))
        ttk.Entry(top, textvariable=self.output_path).grid(row=2, column=1, sticky='ew', padx=(0, 6), pady=(6, 0))
        ttk.Button(top, text='Save as…', command=self._pick_output).grid(row=2, column=2, sticky='ew', pady=(6, 0))

        # Row 4: buttons
        ctrl = ttk.Frame(top)
        ctrl.grid(row=3, column=0, columnspan=3, sticky='ew', pady=(10, 0))
        ttk.Button(ctrl, text='  Load  ', command=self.load).pack(side='left', padx=4)
        ttk.Button(ctrl, text='Export CSV', command=self.export).pack(side='right', padx=4)

        top.columnconfigure(1, weight=1)

        # Preview table
        table_frame = ttk.Frame(self, padding=(12, 6))
        table_frame.pack(fill='both', expand=True)

        self.tree = ttk.Treeview(table_frame, columns=[c[0] for c in self.COLS],
                                 show='headings', selectmode='browse')
        for key, title, width, anchor in self.COLS:
            self.tree.heading(key, text=title,
                              command=lambda k=key: self._sort_by_column(k))
            self.tree.column(key, width=width, anchor=anchor,
                             stretch=(key == 'net'))

        vsb = ttk.Scrollbar(table_frame, orient='vertical', command=self.tree.yview)
        hsb = ttk.Scrollbar(table_frame, orient='horizontal', command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky='nsew')
        vsb.grid(row=0, column=1, sticky='ns')
        hsb.grid(row=1, column=0, sticky='ew')
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)

        self.tree.tag_configure('nonet', foreground='#888')
        self.tree.tag_configure('nopos', background='#fff4e6')
        self.tree.tag_configure('simple', background='#eef6ff')

        # Status bar
        status = ttk.Frame(self, padding=(12, 6))
        status.pack(fill='x')
        ttk.Label(status, textvariable=self.status_var).pack(side='left')

    # ---------- file pickers ----------
    def _pick_file(self):
        p = filedialog.askopenfilename(
            title='Select BoardView or KiCad PCB file',
            filetypes=[('BoardView / KiCad PCB', '*.CAD *.cad *.txt *.kicad_pcb'), ('All files', '*.*')])
        if p:
            self.file_path.set(p)

    def _pick_output(self):
        p = filedialog.asksaveasfilename(
            title='Save netlist CSV',
            defaultextension='.csv',
            filetypes=[('CSV', '*.csv')])
        if p:
            self.output_path.set(p)

    # ---------- load / preview ----------
    def load(self):
        path = self.file_path.get()
        if not path:
            self._notify('No file', 'Please select a BoardView or KiCad PCB file first.')
            return
        try:
            if Path(path).suffix.lower() == '.kicad_pcb':
                pads = parse_kicad_pcb(path)
                self._is_kicad = True
                self._pads = pads
                self._pins = None
                self._nets = None
                self._components = component_list(pads, is_kicad=True)
            else:
                pins, nets = parse_boardview(path)
                self._is_kicad = False
                self._pins = pins
                self._nets = nets
                self._pads = None
                self._components = component_list(pins, nets)
        except Exception as ex:
            self._notify('Parse error', f'{type(ex).__name__}: {ex}')
            return

        values = ['(all components)'] + [f'{r} ({c} pins)' for r, c in self._components]
        self.comp_combo['values'] = values
        self.component_var.set('(all components)')

        self._refresh_view()

    def _on_component_change(self):
        self._refresh_view()

    def _refresh_view(self):
        if self._is_kicad:
            if not hasattr(self, '_pads'):
                return
            cf = self.component_var.get()
            comp_filter = None
            if cf and cf != '(all components)':
                comp_filter = cf.split(' (')[0]
            self._all_rows = build_rows_kicad(self._pads,
                                              component_filter=comp_filter,
                                              simple=self.simple_var.get())
        else:
            if not hasattr(self, '_pins'):
                return
            cf = self.component_var.get()
            comp_filter = None
            if cf and cf != '(all components)':
                comp_filter = cf.split(' (')[0]
            self._all_rows = build_rows_boardview(self._pins, self._nets,
                                                  component_filter=comp_filter,
                                                  simple=self.simple_var.get())

        self._populate_tree(self._all_rows)

        total = len(self._all_rows)
        with_net = sum(1 for r in self._all_rows if r['net'] != UNROUTED_LABEL)
        comp_msg = f' (component: {comp_filter})' if comp_filter else ''
        mode_msg = ' | simple view' if self.simple_var.get() else ''
        kind_msg = ' (KiCad PCB)' if self._is_kicad else ' (BoardView)'
        self.status_var.set(
            f'Displayed: {total} rows{kind_msg}{comp_msg}{mode_msg} | {with_net} routed'
        )

    def _populate_tree(self, rows):
        self.tree.delete(*self.tree.get_children())
        for r in rows:
            tags = []
            if r.get('_simple'):
                tags.append('simple')
            elif r['net'] == UNROUTED_LABEL:
                tags.append('nonet')
            if r['x'] is None:
                tags.append('nopos')
            x = f"{r['x']:.3f}" if r['x'] is not None else '—'
            y = f"{r['y']:.3f}" if r['y'] is not None else '—'
            rot = f"{r['rotation']:.2f}" if r['rotation'] is not None else '—'
            self.tree.insert('', 'end', values=(
                r['refdes'], r['pin'], r['net'] or '—',
                x, y, r['layer'] or '—', rot,
            ), tags=tags)

    def _sort_by_column(self, key):
        if not self._all_rows:
            return
        numeric = key in ('x', 'y', 'rotation')
        rev = getattr(self, '_sort_rev', {}).get(key, False)
        self._all_rows.sort(
            key=lambda r: (r[key] if numeric else r[key].lower()),
            reverse=rev,
        )
        self._sort_rev = getattr(self, '_sort_rev', {})
        self._sort_rev[key] = not rev
        self._populate_tree(self._all_rows)

    # ---------- export ----------
    def export(self):
        if not self._all_rows:
            self._notify('Nothing to export', 'Load a BoardView or KiCad PCB file first.')
            return
        out_path = self.output_path.get().strip()
        if not out_path:
            self._notify('No output path', 'Please choose an output CSV file first.')
            return
        try:
            with open(out_path, 'w', newline='', encoding='utf-8') as f:
                w = csv.writer(f)
                w.writerow(['refdes', 'pin', 'net', 'x', 'y', 'layer', 'rotation'])
                for r in self._all_rows:
                    w.writerow([r['refdes'], r['pin'], r['net'],
                                f"{r['x']:.3f}" if r['x'] is not None else '',
                                f"{r['y']:.3f}" if r['y'] is not None else '',
                                r['layer'],
                                f"{r['rotation']:.2f}" if r['rotation'] is not None else ''])
        except Exception as ex:
            self._notify('Write failed', f'{type(ex).__name__}: {ex}')
            return
        self._notify(
            'Exported',
            f'{len(self._all_rows)} displayed rows → {out_path}'
        )
        print(f'[BoardView / KiCad PCB Netlist Exporter] {len(self._all_rows)} displayed rows → {out_path}')

    def _notify(self, title, message):
        try:
            messagebox.showinfo(title, message)
        except Exception:
            print(f'[{title}] {message}')


if __name__ == '__main__':
    App().mainloop()
