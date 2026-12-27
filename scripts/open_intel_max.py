#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Verilog to an Altera MAX 3000A or MAX 7000 POF. No Quartus.

  open_intel_max.py setup --work DIR
  open_intel_max.py build --work DIR --device EPM3064ATC44-10 --top TOP
                          --pins PINS.tsv --out FILE.pof [--freq MHZ]
                          SOURCE.v [SOURCE.v ...]

Setup downloads the CC0 fuse map named in lib/open_intel_max_lock.tsv. The
accepted part codes are in lib/open_intel_max_parts.tsv. PINS.tsv holds one
"port pin" line for each port bit, such as "count[3] 12".

The fitter uses D or T registers, global or product-term clocks, global-clock
enables, asynchronous clear and preset, latches, and parallel and shared
expanders. When clear and preset are both active, clear wins. A latch takes one
macrocell. Tri-state and bidirectional pins use the output-enable lines. On the
original MAX 7000 only an active-low enable on the OE1 or OE2 pin can do that.
The JTAG pins stay reserved, on parts that have them. Unused pins are
tri-stated.

The report estimates worst-case timing with the delays of the data sheet, from
lib/open_intel_max_timing.tsv. --freq refuses a design whose estimate is slower.
Part codes without published delays are reported as "not analyzed". Hold time is
not checked.

No POF is written unless the finished file, read back, matches the source in
two separate models: the pin simulator and the Verilog decoder of the fuse map.
"""
import argparse
import collections
import csv
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_tristate

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "lib/open_intel_max_lock.tsv"
PARTS = ROOT / "lib/open_intel_max_parts.tsv"
TIMING = ROOT / "lib/open_intel_max_timing.tsv"
TERMS = 5
MAX_LENDERS = 3  # FUSEMAP.md 6.5, within one LAB
INPUTS = 24
VECTORS = 4000
SLOW_VECTORS = 600
# Words from FUSEMAP.md section 9.4: output, input, unused and tri-stated,
# unused. The last one is for pads the package does not bond.
PADS = {
    "MAX3000A": ("011111", "011100", "111100", "110111"),
    "MAX7000AE": ("0111111", "0111100", "1111100", "1110111"),
    "MAX7000S": ("111011", "001011", "001111", "111111"),
    "MAX7000B": ("011111111111", "011100111110", "111100111111",
                 "110111111111"),
    # These two store no cell for a pad the package does not bond.
    "MAX7000E": ("111", "001", "001", ""),
    "MAX7000": ("11", "00", "00", ""),
}
PADS_512 = {
    "MAX3000A": ("0111110", "0111000", "1111000", "1101110"),
    "MAX7000AE": ("01111110", "01111000", "11111000", "11101110"),
    "MAX7000B": ("0111110111111", "0111000111110", "1111000111111",
                 "1101110111111"),
}
# Families that store mux positions as binary numbers (FUSEMAP.md 7.4).
CODED = ("MAX7000", "MAX7000E")
# Output-enable codes for lines 0 to 5 (FUSEMAP.md 9.3).
ENABLE = ("101", "110", "000", "001", "010", "011")
# FUSEMAP.md 11.2. Each pair is line A, line B. A line carries the
# dedicated pin at the selected polarity. Only these six codes are known.
G1, G2 = "GCLK1", "OE2_GCLK2"
CLOCKS = {
    "001": ((G1, False), (G2, False)),
    "101": ((G1, False), (G2, True)),
    "011": ((G1, False), (G1, True)),
    "100": ((G1, True), (G2, False)),
    "010": ((G1, True), (G2, True)),
    "110": ((G2, True), (G2, False)),
}


def table(path):
    with path.open(encoding="utf-8", newline="") as stream:
        rows = (line for line in stream if not line.startswith("#"))
        return list(csv.DictReader(rows, delimiter="\t"))


def run(command, cwd=None):
    result = subprocess.run([str(item) for item in command], cwd=cwd,
                            text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT)
    if result.returncode:
        raise SystemExit(f"FAILED: {Path(str(command[0])).name}\n"
                         f"{result.stdout[-2500:]}")
    return result.stdout


def fuse_map(work, fetch=False):
    row = table(LOCK)[0]
    path = work.resolve() / row["name"]
    if fetch and not path.exists():
        run(["git", "clone", "--no-checkout", row["url"], path])
        run(["git", "-C", path, "checkout", "--detach", row["revision"]])
    if not path.exists():
        raise SystemExit("Run setup first")
    head = run(["git", "-C", path, "rev-parse", "HEAD"]).strip()
    if head != row["revision"]:
        raise SystemExit(f"{path} is at {head}, expected {row['revision']}")
    if run(["git", "-C", path, "status", "--porcelain", "--", "tools/*.json",
            "tools/*.py"]).strip():
        raise SystemExit(f"{path} has local changes")
    sys.path.insert(0, str(path / "tools"))
    return path, row["revision"]


def setup(args):
    args.work.mkdir(parents=True, exist_ok=True)
    path, _ = fuse_map(args.work, fetch=True)
    print(run([sys.executable, path / "tools/selftest.py"]).splitlines()[-1])
    print(f"Ready: {path}")


def read_pins(path):
    pins = {}
    for number, line in enumerate(path.read_text(encoding="utf-8")
                                  .splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        fields = line.split()
        if len(fields) != 2:
            raise SystemExit(f"{path}:{number}: expected a port and a pin")
        if fields[0] in pins:
            raise SystemExit(f"{path}:{number}: port {fields[0]} is repeated")
        pins[fields[0]] = fields[1].upper().removeprefix("PIN_")
    return pins


# --- synthesis ---------------------------------------------------------------

def register_map(folder):
    """Rewrite each D register as a toggle register with T = D xor Q."""
    text = []
    for edge in "PN":
        text.append(f"module \\$_DFF_{edge}_ (input D, C, output Q);\n"
                    f"  \\LR_T_{edge}_ r (.D(D ^ Q), .C(C), .Q(Q));\n"
                    "endmodule\n")
        for level in "PN":
            for value in "01":
                name = f"{edge}{level}{value}"
                text.append(
                    f"module \\$_DFF_{name}_ (input D, C, R, output Q);\n"
                    f"  \\LR_T_{name}_ r (.D(D ^ Q), .C(C), .R(R), .Q(Q));\n"
                    "endmodule\n")
    path = folder / "toggle.v"
    path.write_text("".join(text), encoding="utf-8")
    return path


# A latch is a register whose clock never moves. Clear wins over preset.
LATCH = """module \\$_DLATCHSR_PPP_ (input E, S, R, D, output Q);
  \\$_DFFSR_PPP_ r (.C(1'b0), .D(1'b0), .Q(Q), .S(S | E & D), .R(R | E & ~D & ~S));
endmodule
"""


def synthesize(args, reads, folder, toggle, enables=False):
    out = folder / f"net{int(toggle)}.json"
    # Later passes would quietly turn a tri-state driver into plain logic.
    swap = (f'techmap -map "{register_map(folder).as_posix()}"; '
            if toggle else "")
    (folder / "latch.v").write_text(LATCH, encoding="utf-8")
    ce = " -cell $_DFFE_??_ 0 -cell $_DFFE_????_ 0" if enables else ""
    run([args.yosys, "-q", "-p",
         f"{'; '.join(reads)}; hierarchy -check -top {args.top}; proc; "
         "flatten; tribuf; opt; wreduce; opt; memory; opt -full; techmap; opt -full; "
         f"dfflegalize -cell $_DFF_?_ 0 -cell $_DFF_???_ 0{ce} "
         "-cell $_DFFSR_?PP_ 0 -cell $_DLATCHSR_PPP_ 0; techmap -map latch.v; "
         f"{swap}simplemap; opt_expr; opt_clean; abc -g AND; opt_clean; "
         f'check; write_json "{out.as_posix()}"'], folder)
    return open_tristate.clean(json.loads(out.read_text(encoding="utf-8"))["modules"][args.top])


class Node:
    """One macrocell. Terms are sets of (source, inverted) literals."""

    def __init__(self, name, terms=(), invert=False):
        self.name, self.terms, self.invert = name, list(terms), invert
        self.register = self.toggle = self.global_clear = False
        self.clock = self.clear = self.preset = self.line = self.ce = None
        self.pad = self.enable = None
        self.dual = self.latch = False  # has set and clear, has no clock
        self.atf = False  # goes through the ATF1508 converter

    def jobs(self):
        """Rows that do not feed the OR gate: a literal, or a set of them."""
        return {2: self.clear, 3: self.clock or self.ce, 4: self.preset}

    @staticmethod
    def parts(job):
        return sorted(job, key=str) if isinstance(job, frozenset) else [job]

    def slots(self):
        # Leave PT0 for a shared expander whenever possible. PT1 must
        # be in the OR for bit 9 to invert the sum instead of XORing it.
        # The ATF1508 may need PT4 for the enable of the pad.
        order = (1, 3, 2, 0, 4) if self.atf and self.enable else (1, 4, 3, 2, 0)
        return [i for i in order if not self.jobs().get(i)]

    def literals(self):
        extra = [lit for job in self.jobs().values() if job
                 for lit in self.parts(job)]
        return [lit for term in self.terms for lit in term] + extra


def simplify(cubes):
    """Drop impossible and covered terms and join x&c with !x&c."""
    cubes = {cube for cube in cubes
             if not any((net, not inv) in cube for net, inv in cube)}
    changed = True
    while changed:
        changed = False
        for cube in list(cubes):
            for net, inv in cube:
                rest = cube - {(net, inv)}
                other = rest | {(net, not inv)}
                if any(item <= other for item in cubes):
                    cubes = (cubes - {cube}) | {rest}
                    changed = True
                    break
            if changed:
                break
    return sorted((cube for cube in cubes
                   if not any(other < cube for other in cubes)),
                  key=lambda cube: sorted(map(str, cube)))


def limited(cubes, limit=TERMS, inputs=INPUTS):
    """A cover that fits the term budget, or None."""
    # Bound the quadratic simplifier on cross-products of large covers.
    if len(cubes) > max(TERMS ** 2, 3 * limit):
        return None
    cubes = simplify(cubes)
    nets = {net for cube in cubes for net, _ in cube}
    return cubes if len(cubes) <= limit and len(nets) <= inputs else None


class Netlist:
    """AND and NOT cells collapsed into sums of products."""

    def __init__(self, module, limit=TERMS, inputs=INPUTS):
        self.limit = limit
        self.inputs = inputs
        self.split = False
        self.alias, self.gates, self.registers = {}, {}, []
        self.nodes, self.covers, self.buffers = {}, {}, {}
        for name, cell in module["cells"].items():
            kind, wires = cell["type"], cell["connections"]
            match = re.fullmatch(
                r"(?:\$_DFFE?|LR_T)_([PN])(?:([PN])([01]))?([PN])?_", kind)
            if kind in ("$_DFFSR_PPP_", "$_DFFSR_NPP_"):
                self.registers.append((False, (kind[8], None, None, None), wires))
                continue
            if kind == "$_NOT_":
                self.alias[wires["Y"][0]] = wires["A"][0]
            elif kind == "$_AND_":
                self.gates[wires["Y"][0]] = wires["A"][0], wires["B"][0]
            elif kind == "$_TBUF_":
                if wires["Y"][0] in self.buffers:
                    raise SystemExit("A pin has more than one tri-state driver")
                self.buffers[wires["Y"][0]] = wires["A"][0], wires["E"][0]
            elif match:
                self.registers.append(
                    (kind.startswith("LR_T"), match.groups(), wires))
            else:
                raise SystemExit(f"Cell {name} ({kind.strip('$_')}) is not "
                                 "supported by the MAX fitter")
        self.driven = {*self.alias, *self.gates, "0", "1", "x",
                       *(wires["Q"][0] for _, _, wires in self.registers)}
        if self.driven & set(self.buffers):
            raise SystemExit("A tri-state net has another driver")

    def resolve(self, net, inverted=False):
        seen = set()
        while net in self.alias and net not in seen:
            seen.add(net)
            net, inverted = self.alias[net], not inverted
        if net in ("0", "1", "x"):
            return "1", (net != "1") != inverted
        return net, inverted

    def cover(self, literal):
        """Terms for a literal and for its complement. Either can be None."""
        net, inverted = literal
        if net == "1":
            pair = [frozenset()], []
        elif net in self.gates and net not in self.nodes:
            self.collapse(net)
            pair = self.covers[net] if net not in self.nodes else self.leaf(net)
        else:
            pair = self.leaf(net)
        return pair[::-1] if inverted else pair

    @staticmethod
    def leaf(net):
        return [frozenset({(net, False)})], [frozenset({(net, True)})]

    def collapse(self, top):
        """Work up to a gate, giving inputs their own macrocell if needed."""
        stack, active = [top], set()
        while stack:
            net = stack[-1]
            if net in self.covers:
                stack.pop()
                continue
            inputs = [self.resolve(wire) for wire in self.gates[net]]
            waiting = [wire for wire, _ in inputs
                       if wire in self.gates and wire not in self.covers]
            if waiting:
                if net in active:
                    raise SystemExit("Combinational loops are not supported")
                active.add(net)
                stack += waiting
                continue
            stack.pop()
            active.discard(net)
            self.covers[net] = self.product(inputs)

    def product(self, inputs):
        def join(left, right):
            both = left[0] is not None and right[0] is not None
            true = limited([a | b for a in left[0] for b in right[0]],
                           self.limit, self.inputs) if both else None
            both = left[1] is not None and right[1] is not None
            false = limited(left[1] + right[1], self.limit, self.inputs) if both else None
            return true, false

        pairs = [self.cover(item) for item in inputs]
        result = join(*pairs)
        if result != (None, None):
            return result
        self.split = True
        own = [index for index, (net, _) in enumerate(inputs)
               if net in self.gates and net not in self.nodes]
        # Split off the input with the larger cover, then both.
        own.sort(key=lambda index: -sum(
            self.limit + 1 if side is None else len(side) for side in pairs[index]))
        for index in own:
            self.macrocell(inputs[index][0])
            pairs[index] = self.cover(inputs[index])
            result = join(*pairs)
            if result != (None, None):
                return result
        raise SystemExit("Logic could not be split into macrocells")

    def best(self, literal):
        """The shorter of the two covers, and whether to invert it."""
        true, false = self.cover(literal)
        if true is None or false is not None and len(false) < len(true):
            return false, True
        return true, False

    def macrocell(self, net):
        if net in self.gates and net not in self.nodes:
            self.nodes[net] = Node(net, *self.best((net, False)))
        return net

    def product_term(self, literal):
        """The literals of one product term, or a macrocell of its own."""
        true, _ = self.cover(literal)
        if true == []:
            return None
        if true is not None and len(true) == 1 and len(true[0]) < 8:
            if not true[0]:
                raise SystemExit("A register is held in set or reset")
            return true[0]
        self.macrocell(literal[0])
        return frozenset({literal})

    def control(self, literal):
        self.cover(literal)
        self.macrocell(literal[0])
        return literal


# --- fitting -----------------------------------------------------------------

class Fit:
    def __init__(self, layout, package, module, pins, args, expand=False):
        self.layout, self.args = layout, args
        self.jtag = {int(key): name
                     for key, name in package.get("jtag_lc", {}).items()}
        cells = {pin: int(cell) for cell, pin in package["lc2pin"].items()}
        fixed = {pin: name for name, pin in package["dedicated"].items()}
        self.logic = (Netlist(module, TERMS * (1 + MAX_LENDERS), layout.pia_muxes)
                      if expand else Netlist(module))
        self.source, self.inputs, self.port_pin = {}, set(), {}
        # Port bits whose pad can be driven from outside, by their net.
        self.shared, self.enables = {}, {}
        used, expected = {}, set()
        self.port_net = {(name, index): bit for name, port
                         in module["ports"].items()
                         for index, bit in enumerate(port["bits"])}
        self.width = {name: len(port["bits"])
                      for name, port in module["ports"].items()}
        for name, port in module["ports"].items():
            first = port.get("offset", 0)
            for index, bit in enumerate(port["bits"]):
                # Keep internal keys in LSB-first order, but resolve the pin
                # using the actual HDL subscript (also for ascending ranges).
                width = len(port["bits"])
                subscript = first + (width - 1 - index if port.get("upto") else index)
                label = name if width == 1 and not first else f"{name}[{subscript}]"
                expected.add(label)
                pin = pins.get(label)
                if pin is None:
                    raise SystemExit(f"No pin for port {label}")
                if pin in used:
                    raise SystemExit(f"Pin {pin} is used twice")
                used[pin] = label
                cell = cells.get(pin)
                if cell in self.jtag:
                    raise SystemExit(f"Pin {pin} is reserved for JTAG")
                if port["direction"] == "inout" and isinstance(bit, str):
                    # Yosys drops reads of a port tied to a constant or to z.
                    raise SystemExit(f"Bidirectional port {label} never "
                                     "changes direction. Declare it as an "
                                     "input or an output")
                shared = port["direction"] == "inout" or (
                    bit in self.logic.buffers and bit not in self.shared
                    and port["direction"] == "output")
                if shared:
                    if cell is None:
                        raise SystemExit(f"Pin {pin} is not an output pin")
                    if bit in self.source or bit in self.shared:
                        raise SystemExit(f"Port {label} is tied to another pin")
                    self.shared[bit] = name, index
                    self.source[bit] = f"IO{cell}"
                    self.inputs.add(cell)
                elif port["direction"] == "input":
                    if cell is None and pin not in fixed:
                        raise SystemExit(f"Pin {pin} is not an input pin")
                    self.source[bit] = fixed.get(pin) or f"IO{cell}"
                    if cell:
                        self.inputs.add(cell)
                elif cell is None:
                    raise SystemExit(f"Pin {pin} is not an output pin")
                self.port_pin[name, index] = (pin, cell)
        if set(pins) - expected:
            raise SystemExit("Pins given for unknown ports: "
                             + str(sorted(set(pins) - expected)))
        if set(self.logic.buffers) - set(self.shared):
            raise SystemExit("Tri-state nets inside the design are not "
                             "supported. Only pins can be tri-stated")
        if self.logic.driven & set(self.shared):
            raise SystemExit("A bidirectional port is always driven. Declare "
                             "it as an output")
        self.registers()
        logic, self.nodes = self.logic, self.logic.nodes
        for name, port in module["ports"].items():
            if port["direction"] == "input":
                continue
            for index, bit in enumerate(port["bits"]):
                enable = None
                if self.shared.get(bit) == (name, index):
                    if bit not in logic.buffers:
                        continue
                    data, enable = logic.buffers[bit]
                    literal, enable = logic.resolve(data), logic.resolve(enable)
                    if enable == ("1", True):
                        continue
                else:
                    literal = logic.resolve(bit)
                logic.cover(literal)
                node = self.nodes.get(literal[0])
                if node is None or literal[1] or node.pad:
                    node = Node(f"{name}[{index}]", *logic.best(literal))
                    self.nodes[node.name] = node
                node.pad = self.port_pin[name, index][1]
                if enable not in (None, ("1", False)):
                    node.enable = self.enable(enable)
                    node.atf = getattr(args, "atf1508", False)
                    if node.atf and node.register and node.enable[0] in self.nodes:
                        # The converter has no proof for a register beside a product term enable.
                        pad = Node(f"{name}[{index}]", [frozenset({literal})])
                        pad.pad, pad.enable, pad.atf = node.pad, node.enable, True
                        node.pad = node.enable = None
                        self.nodes[pad.name] = pad
        self.prune()
        self.place()

    def enable(self, literal):
        """Return (net or node, inverted) able to drive an enable line."""
        name = self.source.get(literal[0])
        if self.layout.oe_fixed:
            if [name, literal[1]] not in [list(item) for item
                                          in self.layout.oe_fixed]:
                raise SystemExit("This family can only enable an output with "
                                 "an active-low OE1 or OE2 pin")
            return literal
        if name in self.layout.oe_table.values():
            return literal
        key = f"$enable {literal[0]} {int(literal[1])}"
        if key not in self.nodes:
            self.nodes[key] = Node(key, *self.logic.best(literal))
            self.enables[key] = literal
        return key, False

    def enable_lines(self, cells, room, dice):
        """Give each enable a line, placing enable macrocells to suit."""
        layout, lines = self.layout, {}
        wanted = sorted({node.enable for node in self.nodes.values()
                         if node.enable}, key=str)
        if not wanted:
            # Leave the dice alone, so other designs keep their placement.
            return {}
        if layout.oe_fixed:
            return {item: [self.source[item[0]], item[1]] for item in wanted}
        slots = [(*map(int, key.split(".")), name)
                 for key, name in layout.oe_table.items()]
        if layout.oe_code_bits:
            # The all-erased code means that the line is unused.
            slots = [slot for slot in slots
                     if slot[1] < 2 ** layout.oe_code_bits - 1]
        dice.shuffle(slots)
        dice.shuffle(wanted)
        # Pins reach few lines, so they choose first.
        wanted.sort(key=lambda item: item[0] in self.nodes)
        for item in wanted:
            for line, position, name in slots:
                if line in {used[0] for used in lines.values()}:
                    continue
                if item[0] not in self.nodes:
                    if name != self.source[item[0]]:
                        continue
                else:
                    cell = int(name[2:]) if name.startswith("MC") else 0
                    free = room[layout.lab(cell)] if cell else ()
                    if cell not in free:
                        continue
                    free.remove(cell)
                    cells[item[0]] = cell
                lines[item] = line, position
                break
            else:
                return None
        return lines

    def registers(self):
        """Pick global clock and clear lines and enforce the term budget."""
        logic = self.logic
        wanted = collections.Counter()
        for toggle, (edge, _, _, enabled), wires in logic.registers:
            node = Node(wires["Q"][0])
            node.register, node.toggle = True, toggle
            logic.nodes[node.name] = node
            net, falling = logic.resolve(wires["C"][0], edge == "N")
            # An enabled cell must get a global line to leave PT3 free.
            wanted[self.source.get(net), falling] += (
                self.layout.macrocells + 1 if enabled else 1)
        self.clock_code = max(CLOCKS, key=lambda code: sum(
            wanted[key] for key in CLOCKS[code]))
        clocks = {key: 1 - index for index, key in enumerate(CLOCKS[self.clock_code])}
        if self.layout.clock_lines == 1:
            clocks = {(G1, False): 1}
        for _, (edge, level, value, enabled), wires in logic.registers:
            node = logic.nodes[wires["Q"][0]]
            clock = logic.control(logic.resolve(wires["C"][0], edge == "N"))
            line = clocks.get((self.source.get(clock[0]), clock[1]))
            if line is not None:
                node.line, node.clock_name = line, clock[0]
            else:
                node.clock = clock
            if enabled:
                if node.line is None:
                    raise SystemExit("A product-term clock occupies the enable row")
                node.ce = logic.control(logic.resolve(wires["E"][0], enabled == "N"))
            if level:
                control = logic.control(
                    logic.resolve(wires["R"][0], level == "N"))
                if control == ("1", False):
                    raise SystemExit("A register is held in reset")
                if control != ("1", True):
                    if value == "1":
                        node.preset = control
                    elif control[1] \
                            and self.source.get(control[0]) == "GCLRn":
                        node.global_clear = True
                    else:
                        node.clear = control
            if "S" in wires:
                node.dual = True
                node.latch = clock[0] == "1"
                node.preset = logic.product_term(logic.resolve(wires["S"][0]))
                clear = logic.product_term(logic.resolve(wires["R"][0]))
                if clear and len(clear) == 1 and self.source.get(
                        min(clear)[0]) == "GCLRn" and min(clear)[1]:
                    node.global_clear = True
                else:
                    node.clear = clear
                if node.latch and self.layout.clock_lines == 1:
                    # The MAX 7000 map reads a constant clock as none at all.
                    # Preset is active whenever this one rises, and it wins.
                    node.clock = node.preset or node.clear
            taken = sum(item is not None for item in node.jobs().values())
            data = logic.resolve(wires["D"][0])
            node.terms, node.invert = logic.best(data)
            if len(node.terms) > logic.limit - taken:
                # Keep the logic in its own macrocell and load its output.
                logic.split = True
                logic.macrocell(data[0])
                node.terms, node.invert = [frozenset({data})], False

    def prune(self):
        live, queue = set(), [key for key, node in self.nodes.items()
                              if node.pad]
        while queue:
            key = queue.pop()
            if key in live or key not in self.nodes:
                continue
            live.add(key)
            queue += [net for net, _ in self.nodes[key].literals()]
            if self.nodes[key].enable:
                queue.append(self.nodes[key].enable[0])
        self.nodes = {key: node for key, node in self.nodes.items()
                      if key in live}
        for node in self.nodes.values():
            for net, _ in node.literals():
                if net not in self.nodes and net not in self.source \
                        and net != "1":
                    raise SystemExit(f"Net {net} has no driver")

    def name_of(self, net, cells):
        return self.source.get(net) or f"MC{cells[net]}"

    def match(self, names, lab=None, banned=()):
        """Give every array input of one block its own interconnect mux."""
        owner = {}

        def place(name, seen):
            for mux, position in self.routes.get(name, ()):
                if lab is not None and (lab, name, mux) in banned:
                    continue
                if mux not in seen:
                    seen.add(mux)
                    if mux not in owner or place(owner[mux][0], seen):
                        owner[mux] = (name, position)
                        return True
            if lab is not None:
                for source, position in self.routes.get(name, ()):
                    mux = self.layout.pia_link_mux(self.layout.pia_partner(lab), source)
                    if mux is None or mux in seen or (lab, name, mux) in banned:
                        continue
                    seen.add(mux)
                    if mux not in owner or place(owner[mux][0], seen):
                        owner[mux] = (name, position)
                        return True
            return False

        if len(names) > self.layout.pia_muxes:
            return None
        for name in sorted(names):
            if not place(name, set()):
                return None
        return owner

    def route(self, demands):
        """Match paired LABs, preferring their own muxes (FUSEMAP.md 7.2).

        The destination column and the direct selector are distinct resources.
        If two columns need different settings of the same selector, forbid
        one assignment or the other and rematch. Reciprocal links are legal.
        """
        muxes, links = {}, {}
        for lab in sorted(demands):
            if lab in muxes:
                continue
            direct = self.match(demands[lab])
            if not self.layout.pia_link:
                if direct is None:
                    return None
                muxes[lab] = direct
                continue
            other = self.layout.pia_partner(lab)
            partner = self.match(demands.get(other, set()))
            if direct is not None and partner is not None:
                muxes[lab], muxes[other] = direct, partner
                continue
            stack = [frozenset()]
            for _ in range(64):
                if not stack:
                    return None
                banned = stack.pop()
                columns = {k: self.match(demands.get(k, set()), k, banned)
                           for k in (lab, other)}
                if None in columns.values():
                    continue
                selectors, borrowed = {}, {}
                for block, local in columns.items():
                    for mux, (name, pos) in local.items():
                        key = block, name, mux
                        if (mux, pos) in self.routes[name]:
                            source = block, mux
                        else:
                            source = (self.layout.pia_partner(block),
                                      self.layout.pia_link_mux(block, mux))
                            borrowed[block, mux] = source
                        if source in selectors and selectors[source][1] != name:
                            stack.extend([banned | {key}, banned | {selectors[source]}])
                            break
                        selectors[source] = key
                    else:
                        continue
                    break
                else:
                    muxes.update(columns)
                    links.update(borrowed)
                    break
            else:
                return None
        return muxes, links

    def expand(self, cells, room):
        """Allocate product terms only after the pin and OE cells are fixed.

        A pure parallel lender adds five terms at the previous cell. When
        the chain would cross a busy cell or a LAB boundary, De Morgan's law
        lets one PT1 read a product of inverted PT0s instead. The expander
        row may coexist with a register or output using the other four rows.
        """
        layout = self.layout
        self.lenders, self.expanders, self.readers = {}, {}, {}
        spare = {n for group in room.values() for n in group}
        wide = []
        for key, node in self.nodes.items():
            cell = cells[key]
            extra = len(node.terms) - len(node.slots())
            if extra > 0:
                wide.append((cell, extra, node))
        pending = []
        for cell, extra, node in sorted(wide):
            count = (extra + TERMS - 1) // TERMS
            run = range(cell - count, cell)
            if count > MAX_LENDERS or layout.lab(cell - count) != layout.lab(cell) \
                    or not all(c in spare for c in run):
                pending.append((cell, node))
                continue
            spare.difference_update(run)
            for i, lender in enumerate(run):
                self.lenders[lender] = node.terms[i * TERMS:min(extra, (i + 1) * TERMS)]
        if not pending:
            return True
        # Reuse the same expander for identical terms of different functions.
        pool = collections.defaultdict(list)
        for key, node in self.nodes.items():
            cell = cells[key]
            # Donate PT0 only when PT0 is not among the slots assigned to node.terms
            # (under --atf1508 tri-state, slots() places PT4 last, so PT0 can be used
            # even while len(node.terms) < len(node.slots())).
            if 0 not in node.slots()[:len(node.terms)]:
                pool[layout.lab(cell)].append(cell)
        for cell, _ in pending:
            pool[layout.lab(cell)].append(cell)
        for cell in sorted(spare):
            pool[layout.lab(cell)].append(cell)
        assigned = {}
        for cell, node in pending:
            lab = layout.lab(cell)
            self.readers[cell] = []
            for term in node.terms:
                if (lab, term) not in assigned:
                    if not pool[lab]:
                        return False
                    donor = pool[lab].pop(0)
                    assigned[lab, term] = donor
                    self.expanders[donor] = term
                self.readers[cell].append(assigned[lab, term])
        return True

    @property
    def used(self):
        return len(set(self.cells.values()) | self.lenders.keys() | self.expanders.keys())

    def place(self):
        layout = self.layout
        self.routes = collections.defaultdict(list)
        link = layout.pia_link["position"] if layout.pia_link else None
        for key, name in layout.pia_table_for(0).items():
            mux, position = map(int, key.split("."))
            if position != link and position not in layout.pia_markers and (
                    not layout.pia_code_bits
                    or position < 2 ** layout.pia_code_bits):
                self.routes[name].append((mux, position))
        fixed = {key: node.pad for key, node in self.nodes.items() if node.pad}
        free = [key for key in self.nodes if key not in fixed]
        usable = [cell for cell in layout.mcs() if cell not in self.jtag
                  and cell not in fixed.values()]
        if len(free) > len(usable):
            raise SystemExit(f"The design needs {len(self.nodes)} macrocells, "
                             f"{len(usable) + len(fixed)} are available")
        needs = {key: {net for net, _ in node.literals()} - {"1"}
                 for key, node in self.nodes.items()}
        dice = random.Random(1)
        for attempt in range(60):
            cells, room = dict(fixed), collections.defaultdict(list)
            for cell in usable:
                room[layout.lab(cell)].append(cell)
            blocks = collections.defaultdict(set)
            for key, cell in fixed.items():
                blocks[layout.lab(cell)] |= needs[key]
            lines = self.enable_lines(cells, room, dice)
            if lines is None:
                continue
            for key in self.enables:
                if key in cells:
                    blocks[layout.lab(cells[key])] |= needs[key]
            if any(len(nets) > layout.pia_muxes for nets in blocks.values()):
                continue
            order = sorted((key for key in free if key not in cells), key=lambda key: (-len(needs[key]),
                                                  dice.random()))
            if attempt % 2:
                dice.shuffle(order)
            for key in order:
                choices = [lab for lab in room if room[lab] and
                           len(blocks[lab] | needs[key]) <= layout.pia_muxes]
                if not choices:
                    break
                lab = min(choices, key=lambda lab: (
                    len(needs[key] - blocks[lab]), len(blocks[lab]),
                    dice.random()))
                blocks[lab] |= needs[key]
                cells[key] = room[lab].pop(dice.randrange(len(room[lab])))
            else:
                if not self.expand(cells, room):
                    continue
                routes = self.route({lab: {self.name_of(net, cells) for net in nets}
                                     for lab, nets in blocks.items()})
                if routes is not None:
                    self.cells = cells
                    self.muxes, self.links = routes
                    self.lines = lines
                    return
        raise SystemExit("The design does not fit with these pins")

    # --- fuses ---------------------------------------------------------------

    def fuses(self):
        """Write the fuse array described in FUSEMAP.md. Zero is programmed."""
        layout = self.layout
        fuses = [1] * layout.fuses
        family = layout.family

        def put(at, word):
            fuses[at:at + len(word)] = [int(bit) for bit in word]

        big = layout.macrocells == 512
        output, given, spare, unbonded = (PADS_512 if big else PADS)[family]
        if len(output) != layout.io_bits:
            raise SystemExit("Unexpected I/O cell width")
        tail = "11" if family not in ("MAX7000S", "MAX7000") else ""
        tail += "1" if family == "MAX7000B" else ""
        for cell in layout.mcs():
            word = "1111010000011" + tail
            if family in CODED:
                # Low power is 0 here. Bit 13 of the MAX 7000E stays 1.
                word = "11110100000011"
            put(layout.cfg_base(cell), word[:layout.cfg_bits])
        driven = {node.pad: node.enable for node in self.nodes.values()
                  if node.pad}
        for cell in layout.padded():
            if cell in self.jtag:
                word = output if self.jtag[cell] == "TDO" else given
            elif cell in driven:
                word = self.enabled(output, driven[cell])
            elif cell in self.inputs:
                word = given
            else:
                word = spare if cell in self.bonded else unbonded
            put(layout.io_base(cell), word)
        if not layout.oe_fixed:
            for (_, inverted), (line, position) in self.lines.items():
                base = layout.oe_base(line)
                if layout.oe_code_bits:
                    put(base, f"{position:0{layout.oe_code_bits}b}")
                else:
                    fuses[base + position] = 0
                fuses[base + layout.oe_pol] = int(inverted)
        if layout.pia_code_bits:
            # Every mux selects something, so park them on wired positions.
            parked = {}
            for options in self.routes.values():
                for mux, position in options:
                    parked[mux] = min(position, parked.get(mux, position))
            for lab in range(layout.labs):
                for mux in range(layout.pia_muxes):
                    put(layout.pia_base(lab, mux),
                        f"{parked[mux]:0{layout.pia_code_bits}b}")
        columns = {}
        for lab, owner in self.muxes.items():
            for mux, (name, position) in owner.items():
                base = layout.pia_base(lab, mux)
                if (lab, mux) in self.links:
                    fuses[base + layout.pia_link["position"]] = 0
                    base = layout.pia_base(*self.links[lab, mux])
                if layout.pia_code_bits:
                    put(base, f"{position:0{layout.pia_code_bits}b}")
                else:
                    fuses[base + position] = 0
                columns[lab, name] = mux
        def row(cell, index, term):
            lab = layout.lab(cell)
            base = layout.pt_base(cell, index)
            if term is None:
                fuses[base:base + layout.columns] = [0] * layout.columns
                return
            for net, inverted in term:
                if net == "1":
                    if inverted:
                        row(cell, index, None)
                    continue
                mux = columns[lab, self.name_of(net, self.cells)]
                fuses[base + 2 * mux + inverted] = 0

        for cell, term in self.expanders.items():
            row(cell, 0, term)
        for cell, terms in self.lenders.items():
            # Pure lender, unused output, PT3 clock, turbo, no inversion.
            config = [1, 1, 1, 1, 0, 1, 0, 1, 0, 0, 0, layout.turbo_on, 1, 1, 1]
            for index, term in zip((4, 1, 0, 2, 3), terms):
                config[index] = 0
                row(cell, index, term)
            if config[2]:
                row(cell, 2, None)
            put(layout.cfg_base(cell), config[:layout.cfg_bits])

        lines = set()
        for key, node in self.nodes.items():
            cell = self.cells[key]
            config = [1, 0, 1, 1, 0, 0, 1, 0, 0, int(node.invert), 0, 0, 1,
                      1, 1]
            if family in CODED:
                config[11] = 1  # turbo, as on the other families
            jobs = node.jobs()
            if node.register:
                config[6] = int(node.global_clear)
                config[8] = int(node.toggle)
                if node.line is None:
                    config[5], config[12] = 1, 0
                else:
                    config[12] = node.line
                    lines.add(node.line)
                if node.preset:
                    config[4] = 1
            else:
                config[5], config[6], config[10] = 1, 0, 1
                if family == "MAX7000B" and node.pad:
                    config[14] = 0
            slots = node.slots()
            terms = node.terms[-len(slots):]
            if cell in self.readers:
                # PT1 = AND(!term_i). Invert once to recover the original OR.
                terms = [frozenset()]
                config[9] ^= 1
                for donor in self.readers[cell]:
                    column = layout.sexp_column + (donor - 1) % layout.mc_per_lab
                    fuses[layout.pt_base(cell, 1) + column] = 0
            for index, term in zip(slots, terms):
                config[index] = 0
                row(cell, index, term)
            for index in slots[len(terms):]:
                # Park unused terms as constants (FUSEMAP.md section 6.2).
                if index in (1, 2, 4):
                    row(cell, index, None)
                # The converter has no proof for a clear beside an enable.
                if index == 2 and node.atf and node.enable and not node.register:
                    config[2] = 0
            for index, job in jobs.items():
                if job:
                    row(cell, index, node.parts(job))
            put(layout.cfg_base(cell), config[:layout.cfg_bits])
        fields = layout.glb_fields
        if "clk" in fields:
            put(layout.glb_base + fields["clk"], self.clock_code if lines else "011")
        return fuses

    def enabled(self, word, enable):
        """An output word that follows an enable line."""
        layout = self.layout
        if enable is None:
            return word
        if layout.oe_fixed:
            index = [list(item) for item in layout.oe_fixed].index(
                self.lines[enable])
            return next(code for code, line in layout.io_oe_codes.items()
                        if line == index)
        line = self.lines[enable][0]
        word = list(word)
        if line > 5:
            word[layout.io_fields["oe_ext"]] = "1"
            line -= 4
        for at, bit in zip(layout.io_fields["oe"], ENABLE[line]):
            word[at] = bit
        return "".join(word)


class Timing:
    """Worst-case delays of a fitted design, from the data sheet's own model.

    The model has a fixed delay for each block, so placement only matters for
    expanders and for how many LABs read a signal."""

    def __init__(self, fit, part):
        self.fit, self.nodes = fit, fit.nodes
        grade = part["code"].rsplit("-", 1)[1]
        device = part["device"]
        if part["family"] in ("MAX7000", "MAX7000E") and device != "EPM7032V":
            device = part["family"]
        found = [row for row in (table(TIMING) if TIMING.exists() else ())
                 if (row["device"], row["grade"]) == (device, grade)]
        self.row = found[0] if found else None
        self.loads = collections.defaultdict(set)
        for key, node in self.nodes.items():
            for net, _ in node.literals():
                self.loads[net].add(fit.layout.lab(fit.cells[key]))

    def ns(self, name):
        if self.row[name] == "":
            raise KeyError(name)
        return float(self.row[name])

    def pin(self, net):
        """Input delay of a pin. Dedicated inputs have their own figure."""
        return self.ns("tIO" if self.fit.source[net].startswith("IO") else "tIN")

    def clock(self, node):
        """Delay from the clock pin, or from a register that makes the clock."""
        if node.line is not None:
            return self.pin(node.clock_name) + self.ns("tGLOB"), node.clock_name
        name = node.parts(node.clock)[0][0]
        late = max((delay for delay, _ in self.arrival(name).values()),
                   default=0)
        return late + self.ns("tIC"), name

    def arrival(self, net):
        """Latest arrival at the logic array, by start: a register or None."""
        array = self.ns("tPIA") + self.ns("fan") * max(0, len(self.loads[net]) - 1)
        if net == "1":
            return {}
        if net not in self.nodes:
            return {None: (self.pin(net) + array, (net, None))}
        return {start: (delay + array, path)
                for start, (delay, path) in self.output(net).items()}

    def output(self, key):
        """Latest arrival at a macrocell's output."""
        if key in self.done:
            if self.done[key] is None:
                raise RecursionError
            return self.done[key]
        node, self.done[key] = self.nodes[key], None
        if node.register and not node.latch:
            result = {key: (self.ns("tRD"), (key, None))}
        elif node.latch:
            # A latch passes data through its set and clear.
            result = self.worst([(net, self.ns("tLAC") + max(
                self.ns("tPRE"), self.ns("tCLR")) + self.ns("tRD"))
                for job in (node.clear, node.preset) if job
                for net, _ in node.parts(job)], key)
        else:
            result = self.worst([(net, self.logic(key) + self.ns("tCOMB"))
                                 for term in node.terms for net, _ in term], key)
        self.done[key] = result
        return result

    def logic(self, key):
        """Array delay, with the expanders this macrocell uses."""
        cell, delay = self.fit.cells[key], self.ns("tLAD")
        if cell in self.fit.readers:
            delay += self.ns("tSEXP")
        lenders = 0
        while cell - lenders - 1 in self.fit.lenders:
            lenders += 1
        return delay + (lenders * self.ns("tPEXP") if lenders else 0)

    def worst(self, items, key):
        result = {}
        for net, extra in items:
            for start, (delay, path) in self.arrival(net).items():
                if start not in result or delay + extra > result[start][0]:
                    result[start] = delay + extra, (key, path)
        return result

    def report(self):
        none = {"estimated_mhz": None}
        if self.row is None:
            return {**none, "timing": {
                "status": "not analyzed: no published timing for this part code"}}
        try:
            return self.analyze()
        except KeyError as error:
            return {**none, "timing": {
                "status": f"not analyzed: the data sheet has no {error.args[0]}"}}
        except RecursionError:
            return {**none, "timing": {"status": "not analyzed: combinational loop"}}

    def analyze(self):
        self.done = {}
        ns, regs = self.ns, {key: node for key, node in self.nodes.items()
                             if node.register and not node.latch}
        late = {key: self.clock(node) for key, node in regs.items()}
        spread = collections.defaultdict(list)
        for delay, name in late.values():
            spread[name].append(delay)
        edges = CLOCKS[self.fit.clock_code]
        falling = {key: node.clock[1] if node.line is None else
                   self.fit.layout.clock_lines > 1 and edges[1 - node.line][1]
                   for key, node in regs.items()}
        period, setup, crossing = {}, None, None
        for key, node in regs.items():
            jobs = [(net, self.logic(key) + ns("tSU"))
                    for term in node.terms for net, _ in term]
            if node.ce:
                jobs.append((node.ce[0], ns("tLAC") + ns("tEN")))
            for job, extra in ((node.clear, "tCLR"), (node.preset, "tPRE")):
                jobs += [(net, ns("tLAC") + ns(extra))
                         for net, _ in (node.parts(job) if job else ())]
            for start, (delay, path) in self.worst(jobs, key).items():
                if start is None:
                    setup = max(setup or -1e9, delay - late[key][0])
                elif late[start][1] != late[key][1]:
                    crossing = max(crossing or 0, delay)
                else:
                    # Registers on one clock can see it at different times. The
                    # sheets have no minimum delays, so count the full spread.
                    name = late[key][1]
                    delay += max(spread[name]) - min(spread[name])
                    delay *= 1 if falling[start] == falling[key] else 2
                    if delay > period.get(name, (0,))[0]:
                        period[name] = delay, path
        through, clocked, array = None, None, False
        for key, node in self.nodes.items():
            if not node.pad:
                continue
            ends = {start: delay + ns("tOD1")
                    for start, (delay, _) in self.output(key).items()}
            if node.enable:
                net = node.enable[0]
                extra = ns("tIOE") + max(ns("tZX1"), ns("tXZ"))
                for start, (delay, _) in self.arrival(net).items():
                    ends[start] = max(ends.get(start, 0), delay + extra)
            for start, delay in ends.items():
                if start is None:
                    through = max(through or 0, delay, ns("xPD1"))
                else:
                    limit = ns("xCO1" if regs[start].line is not None else "xACO1")
                    clocked = max(clocked or 0, limit, delay + late[start][0])
        label = {bit: name for name, bit in self.names().items()}
        fastest = 1000 / (ns("xCH") + ns("xCL"))
        domains = {label.get(name, str(name)): round(min(
            fastest, 1000 / period[name][0]) if name in period else fastest, 2)
            for name in spread}
        worst = max(period.values(), default=None, key=lambda item: item[0])
        steps, path = [], worst and worst[1]
        while path:
            steps.append(label.get(path[0], str(path[0])))
            path = path[1]
        if setup is not None:
            setup = max(setup, ns("xSU")) if any(
                node.line is not None for node in regs.values()) else setup
        figure = lambda value: None if value is None else round(value, 2)
        latches = any(node.latch for node in self.nodes.values())
        return {"estimated_mhz": min(domains.values(), default=None), "timing": {
            "status": "estimated" + "; setup and hold of latches are not checked"
            * latches,
            "source": "Altera MAX {source} data sheet, tables {tables}"
            .format_map(self.row),
            "conditions": "worst case, turbo bit on, fast slew, tOD1 output load",
            "clocks_mhz": domains,
            "register_to_register_ns": figure(worst and worst[0]),
            "critical_path": steps[::-1], "setup_ns": figure(setup),
            "clock_to_output_ns": figure(clocked),
            "pin_to_pin_ns": figure(through),
            "unrelated_clocks_ns": figure(crossing)}}

    def names(self):
        """Readable names for pins and macrocells."""
        names = {f"MC{cell}": key for key, cell in self.fit.cells.items()}
        for (name, index), bit in self.fit.port_net.items():
            if bit not in self.nodes:
                names[f"{name}[{index}]" if self.fit.width[name] > 1 else name] = bit
        return names


def pof(fuses, part):
    data = bytearray((len(fuses) + 7) // 8)
    for index, bit in enumerate(fuses):
        data[index >> 3] |= bit << (index & 7)
    packets = [(1, b"LogicRook open MAX fitter\0"), (2, part.encode() + b"\0"),
               (3, b"Untitled\0"), (5, b"\0\0"),
               (0x11, struct.pack("<IHIH", 0, 0, len(fuses), 1) + data)]
    out = bytearray(b"POF\0" + struct.pack("<II", 0x10000, len(packets) + 1))
    for tag, body in packets:
        out += struct.pack("<HI", tag, len(body)) + body
    out += struct.pack("<HI", 8, 2)
    crc = 0xFFFF
    for byte in out:
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ (0x8408 if crc & 1 else 0)
    return bytes(out + struct.pack("<H", crc ^ 0xFFFF))


# --- checks ------------------------------------------------------------------

def stimulus(fit, module):
    """Random inputs. Clocks move alone and resets are asserted rarely."""
    bits = [(name, index, bit) for name, port in module["ports"].items()
            for index, bit in enumerate(port["bits"])
            if port["direction"] == "input"
            or fit.shared.get(bit) == (name, index)]
    clocks, resets = set(), {}
    for node in fit.nodes.values():
        if node.register and not node.latch:
            clocks.add(node.clock[0] if node.clock else node.clock_name)
        if node.register:
            for job in (node.clear, node.preset):
                if job and len(node.parts(job)) == 1:
                    literal = node.parts(job)[0]
                    resets[literal[0]] = int(not literal[1])
            if node.global_clear:
                resets[next(net for net, name in fit.source.items()
                            if name == "GCLRn")] = 0
    dice = random.Random(2)
    state = [0] * len(bits)
    clock_at = [at for at, item in enumerate(bits) if item[2] in clocks]
    vectors = [list(state)]
    if any(node.dual for node in fit.nodes.values()):
        return bits, careful(fit, bits, clock_at, resets, dice)
    while len(vectors) < VECTORS:
        for at, (_, _, bit) in enumerate(bits):
            if at in clock_at:
                continue
            if bit in resets:
                active = len(vectors) < 8 or dice.random() < 0.02
                state[at] = resets[bit] if active else 1 - resets[bit]
            elif dice.random() < 0.4:
                state[at] ^= 1
        vectors.append(list(state))
        if clock_at:
            for _ in range(2):
                at = dice.choice(clock_at)
                state[at] ^= 1
                vectors.append(list(state))
    return bits, vectors


def careful(fit, bits, clock_at, resets, dice):
    """Vectors for registers with set and clear, and for latches.

    The pins behind a set or a clear move one at a time, apart from the data."""
    nodes = fit.nodes
    clear = next((net for net, name in fit.source.items() if name == "GCLRn"),
                 None)
    dual = [node for node in nodes.values() if node.dual]

    def jobs(node):
        off = [(clear, True)] if node.global_clear else \
            node.parts(node.clear) if node.clear else None
        return off, node.parts(node.preset) if node.preset else None
    queue = [net for node in dual for job in jobs(node) for net, _ in job or ()]
    cone = set()
    for net in queue:
        if net not in cone:
            cone.add(net)
            if net in nodes and not nodes[net].register:
                queue += [other for other, _ in nodes[net].literals()]
    gates = [at for at, item in enumerate(bits)
             if item[2] in cone and at not in clock_at]
    place = {item[2]: at for at, item in enumerate(bits)}

    def active(state):
        known = {}

        def value(net):
            if net in place:
                return state[place[net]]
            if net not in known:
                node = nodes.get(net)
                known[net] = 0 if node is None or node.register else int(
                    any(all(value(n) != inv for n, inv in term)
                        for term in node.terms) != node.invert)
            return known[net]
        return [[job is not None and all(value(n) != inv for n, inv in job)
                 for job in jobs(node)] for node in dual if not node.latch]
    state = [0] * len(bits)
    for at, item in enumerate(bits):
        if item[2] in resets:
            state[at] = 1 - resets[item[2]]
    vectors = [list(state)]
    while len(vectors) < VECTORS:
        for at in range(len(bits)):
            if at not in clock_at and at not in gates and dice.random() < 0.4:
                state[at] ^= 1
        vectors.append(list(state))
        for _ in range(2 if gates else 0):
            at = gates[len(vectors) // 2 % len(gates)] if len(vectors) < 60 \
                else dice.choice(gates)
            off = resets.get(bits[at][2])
            if off is not None and state[at] != off and len(vectors) >= 60 \
                    and dice.random() < 0.9:
                continue  # Most of the time no clear is active.
            after = list(state)
            after[at] ^= 1
            # Hardware sets a register when clear ends while set is active.
            # Verilog has no event for that, so leave it out.
            if any(old[0] and new == [False, True] for old, new in
                   zip(active(state), active(after))):
                continue
            state = after
            vectors.append(list(state))
        for _ in range(2 if clock_at else 0):
            state[dice.choice(clock_at)] ^= 1
            vectors.append(list(state))
    return vectors


def levels(text):
    """Clear and preset are levels, and clear wins (FUSEMAP.md 6.4).

    The decoder prints them as edges, which misses a preset that is still
    active when the clear ends."""
    more = []
    for sense, name in re.findall(
            r"always @\(([^)]*) or posedge (\w+)_pre\)", text):
        clear = re.search(rf"posedge ({name}_clr)\b", sense)
        event = f"negedge {clear[1]}" if clear else None
        # The global clear is the only falling edge after the clock.
        if not clear and (low := re.search(r" or negedge (\w+)$", sense)):
            event = f"posedge {low[1]}"
        if event:
            more.append(f"always @({event}) if ({name}_pre) {name} <= 1'b1;\n")
    return re.sub(r"endmodule\s*$", "".join(more) + "endmodule\n", text)


def verify(args, sources, folder, path, image, fit, module):
    """Compare the source with two readers of the finished POF."""
    import fmsim
    bits, vectors = stimulus(fit, module)
    outs = [(name, index) for name, port in module["ports"].items()
            if port["direction"] != "input"
            for index in range(len(port["bits"]))]
    decoded = folder / "decoded.v"
    pof_path = folder / "image.pof"
    pof_path.write_bytes(image)
    run([sys.executable, path / "tools/decode.py", pof_path, "--verilog",
         decoded])
    text, count = re.subn(r"(?m)^module top\(", "module lr_image(",
                          decoded.read_text(encoding="utf-8"))
    if count != 1:
        raise SystemExit("Unexpected decoder output")
    text = levels(text)
    decoded.write_text(text, encoding="utf-8")
    ports = set(re.findall(r"(?:input|output|inout)\s+(pin\w+)", text))
    (folder / "vectors.txt").write_text("\n".join(
        "".join(map(str, vector[::-1])) for vector in vectors) + "\n",
        encoding="utf-8")
    slot = {(name, index): f"level[{at}]"
            for at, (name, index, _) in enumerate(bits)}
    # A weak outside driver gives tri-stated pins a known value.
    weak = [f"  assign (weak1, weak0) {net}[{at}] = {slot[key]};"
            for at, key in enumerate(outs) if key in slot
            for net in ("want", "got")]
    shared = {key for key in outs if key in slot}
    slot.update({key: f"want[{at}]" for at, key in enumerate(outs)})
    source_links = [
        f".{name}({{{', '.join(slot[name, index] for index in reversed(range(len(port['bits']))))}}})"
        for name, port in module["ports"].items()]
    image_links = []
    for key, wire in slot.items():
        pin = "pin" + fit.port_pin[key][0]
        if pin in ports:
            image_links.append(f".{pin}({wire.replace('want', 'got')})")
        elif key in outs and key not in shared:
            raise SystemExit(f"Output {key[0]} is missing from the POF")
    # Any other pin the POF drives would fight the board.
    known = {"pin" + pin for pin, _ in fit.port_pin.values()}
    jtag = {"pin" + pin for pin in fit.jtag_pins}
    stray = {pin for pin in re.findall(r"(?:output|inout)\s+(pin\w+)", text)
             if pin not in known | jtag}
    if stray:
        raise SystemExit(f"The POF drives unused pins: {sorted(stray)}")
    width, high = max(len(bits), 1), len(outs)
    (folder / "bench.v").write_text(f"""`timescale 1ns/1ps
module lr_bench;
  reg [{width - 1}:0] data [0:{len(vectors) - 1}];
  reg [{width - 1}:0] in = 0; wire [{high - 1}:0] want, got; integer i;
  wire [{width - 1}:0] level = in;  // an inout port cannot take a reg
{chr(10).join(weak)}
  {args.top} source({', '.join(source_links)});
  lr_image image({', '.join(image_links)});
  initial begin
    $readmemb("vectors.txt", data);
    for (i = 0; i < {len(vectors)}; i = i + 1) begin
      in = data[i]; #10; $display("R %b %b", want, got);
    end
    $finish;
  end
endmodule
""", encoding="utf-8")
    run([args.iverilog, "-g2012", "-s", "lr_bench", "-o", "bench.vvp",
         "bench.v", "decoded.v", *sources], folder)
    lines = [line.split()[1:] for line in
             run([args.vvp, "-n", "bench.vvp"], folder).splitlines()
             if line.startswith("R ")]
    if len(lines) != len(vectors):
        raise SystemExit("Simulation stopped early")
    chip = fmsim.Chip(fmsim.read_pof(pof_path)[0], args.device)
    chip.reset()
    seen = [set() for _ in outs]
    names = [fit.source[bit] for _, _, bit in bits]
    places = {(name, index): at for at, (name, index, _) in enumerate(bits)}
    for number, (vector, (want, got)) in enumerate(zip(vectors, lines)):
        pads = None
        if number < SLOW_VECTORS:
            pads = chip.step(dict(zip(names, vector)))
        for at, key in enumerate(outs):
            value = want[-1 - at]
            if value == "z":
                raise SystemExit(f"Output {key[0]} is not driven")
            if value == "x":
                continue
            seen[at].add(value)
            model = got[-1 - at]
            if pads is not None:
                cell = fit.port_pin[key][1]
                enabled, driven = chip.drive(cell, pads)
                if key in shared and not enabled:
                    enabled = True
                    driven = vector[places[key]]
                if not enabled or str(driven) != value:
                    raise SystemExit(f"Pin simulation differs at vector "
                                     f"{number}, output {key[0]}[{key[1]}]")
            if model != value:
                raise SystemExit(f"Decoded POF differs at vector {number}, "
                                 f"output {key[0]}[{key[1]}]")
    unseen = [f"{name}[{index}]" for (name, index), values in zip(outs, seen)
              if not values]
    if unseen:
        raise SystemExit("The source never drives a known value on "
                         f"{', '.join(unseen)}. Add a reset or initial value")
    return {"vectors": len(vectors), "pin_vectors": SLOW_VECTORS,
            "outputs": len(outs),
            "outputs_toggled": sum(len(values) == 2 for values in seen)}


def build(args):
    out = args.out.resolve()
    for stale in (out, out.with_suffix(".json")):
        stale.unlink(missing_ok=True)
    args.device = args.device.upper()
    part = next((row for row in table(PARTS) if row["code"] == args.device),
                None)
    if part is None:
        raise SystemExit(f"Unsupported device: {args.device}")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args.top) \
            or args.top.startswith("lr_"):
        raise SystemExit(f"Module name {args.top} is not supported")
    path, revision = fuse_map(args.work)
    import devices
    package = devices.PACKAGES[part["pinout"]]
    layout = devices.by_part(args.device)
    pins = read_pins(args.pins)
    with tempfile.TemporaryDirectory(prefix="open_max_") as name:
        folder = Path(name)
        sources = []
        for index, given in enumerate(args.sources):
            # Fixed names keep unusual source paths out of tool scripts.
            suffix = ".sv" if given.suffix.lower() == ".sv" else ".v"
            copy = folder / f"source{index}{suffix}"
            shutil.copyfile(given, copy)
            sources.append(copy)
        system = "-sv " if any(path.suffix == ".sv" for path in sources) else ""
        try:
            reads = open_tristate.resolve(args.yosys, folder, [f'read_verilog {system}"{path.as_posix()}"' for path in sources], args.top)
        except ValueError as error:
            raise SystemExit(str(error)) from error
        best, problem, score, speeds = None, None, None, []
        for toggle, enables in ((False, False), (True, False), (False, True)):
            module = synthesize(args, reads, folder, toggle, enables)
            if enables and not any(c["type"].startswith("$_DFFE_")
                                   for c in module["cells"].values()):
                continue
            for expand in (False, True):
                try:
                    fit = Fit(layout, package, module, pins, args, expand)
                except SystemExit as error:
                    if not expand and not enables:
                        problem = error
                    continue
                rank = (fit.used, len(fit.nodes), -sum(bool(n.ce) for n in fit.nodes.values()),
                        len(fit.links))
                if args.freq:
                    mhz = Timing(fit, part).report()["estimated_mhz"]
                    if mhz is None:
                        raise SystemExit("--freq needs a design with registers "
                                         "and a part code with published timing")
                    speeds.append(mhz)
                    if mhz < args.freq:
                        continue
                if score is None or rank < score:
                    best, score = (fit, module), rank
                if not fit.logic.split:
                    break
        if best is None and speeds:
            raise SystemExit("Timing target missed. The best mapping is estimated "
                             f"at {max(speeds)} MHz, the target is {args.freq:g} MHz")
        if best is None:
            raise problem
        fit, module = best
        fit.bonded = {int(cell) for cell in package["lc2pin"]}
        fit.jtag_pins = set(package.get("jtag", {}).values())
        image = pof(fit.fuses(), args.device)
        checks = verify(args, sources, folder, path, image, fit, module)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(image)
    report = {
        "device": args.device, "top": args.top, "pof": out.name,
        "sha256": hashlib.sha256(image).hexdigest(), "bytes": len(image),
        "fuses": layout.fuses, "macrocells": fit.used,
        "parallel_expanders": len(fit.lenders), "shared_expanders": len(fit.expanders),
        "pia_links": len(fit.links),
        "global_clock_registers": sum(n.line is not None for n in fit.nodes.values()),
        "max_product_terms": max((len(n.terms) for n in fit.nodes.values()), default=0),
        "clock_enables": sum(bool(n.ce) for n in fit.nodes.values()),
        "set_and_clear_registers": sum(n.dual and not n.latch for n in fit.nodes.values()),
        "latches": sum(n.latch for n in fit.nodes.values()),
        "macrocells_total": layout.macrocells,
        "tristate_pins": sum(bool(node.enable) for node in fit.nodes.values()),
        **checks,
        "fuse_map": revision,
        "target_mhz": args.freq, **Timing(fit, part).report(),
        "hardware": "not tested",
    }
    out.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n",
                                        encoding="utf-8")
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("setup")
    prepare.add_argument("--work", type=Path, required=True)
    prepare.set_defaults(action=setup)
    make = commands.add_parser("build")
    make.add_argument("--work", type=Path, required=True)
    make.add_argument("--device", required=True)
    make.add_argument("--top", required=True)
    make.add_argument("--pins", type=Path, required=True)
    make.add_argument("--out", type=Path, required=True)
    make.add_argument("--yosys", default=os.environ.get("YOSYS", "yosys"))
    make.add_argument("--iverilog", default="iverilog")
    make.add_argument("--vvp", default="vvp")
    make.add_argument("--freq", type=float, metavar="MHZ",
                      help="refuse an image whose estimate is slower")
    make.add_argument("--atf1508", action="store_true",
                      help="shape cells for the ATF1508 converter")
    make.add_argument("sources", type=Path, nargs="+")
    make.set_defaults(action=build)
    args = parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
