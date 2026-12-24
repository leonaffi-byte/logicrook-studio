#!/usr/bin/env python3
"""Verilog to Xilinx XPLA3 (CoolRunner XCR3000XL) JEDEC. Python and Yosys only.

The fuse order, input multiplexers and package pins come from Project Combine
(0BSD), imported by open_xpla_tables.py. Macrocell semantics follow its
published structure document. open_cpld_timing.py estimates the timing from
the delays in the data sheets.
"""
import argparse
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_cpld_timing
import open_pld
from open_gal import ID, check_drivers, checksum, enable_term, require
from open_pld import GATES, assign, best_form, choose_cuts, patterns, read_jedec, read_pins, readers, settings
import open_tristate

DATABASE = Path(__file__).resolve().parents[1] / "lib/open_xpla.json.gz"
MCS, PTS, IMS, FBNS = 16, 48, 40, 8
ROW = 2 * IMS + FBNS
FLAGS = {invert: {value: str(int(value ^ invert)) for value in (True, False)} for invert in (False, True)}
# Everything is available in both clock edges; controls are active high.
STORAGE = [k for c in "PN" for k in (
    f"$_DFF_{c}_", f"$_DFFE_{c}P_", f"$_DFF_{c}P0_", f"$_DFF_{c}P1_", f"$_DFFE_{c}P0P_", f"$_DFFE_{c}P1P_",
    f"$_DFFSR_{c}PP_", f"$_DFFSRE_{c}PPP_", f"$_DLATCH_{c}_", f"$_DLATCH_{c}P0_", f"$_DLATCH_{c}P1_",
    f"$_DLATCHSR_{c}PP_")]
# Local control terms that reach each macrocell input, best first.
REACH = {"OE": (0, 1, 2, 6), "RST": (3, 5, 0, 1, 2, 4), "SET": (3, 5, 0, 1, 2, 4), "CLK": (7, 5, 6, 4), "CE": (4,)}
OFF, ON = (None, False), (None, True)


@lru_cache(None)
def database():
    return json.loads(gzip.decompress(DATABASE.read_bytes()))


class Device:
    """Fuse positions and pins. open_xc2c.py derives the CoolRunner-II device from this one."""
    pts, fbns = PTS, FBNS

    def __init__(self, code):
        db = database()
        # Both XCR3064XL-10-VQ44 and the order code XCR3064XL-10VQ44C are common.
        m = re.fullmatch(r"(XCR3\d+XL)(?:-(\d+))?-?([A-Z]{2}\d+)[CI]?", code.upper())
        require(m and m[1] in db["devices"], "choose an XPLA3 part such as XCR3064XL-VQ44")
        entry = db["devices"][m[1]]
        require(m[3] in entry["packages"], f"{m[1]} has no {m[3]} package")
        require(m[2] is None or int(m[2]) in entry["speeds"], f"{m[1]} has no -{m[2]} speed grade")
        self.name, self.speed, self.package = m[1], m[2], m[3]
        self.part = "-".join(x for x in m.groups() if x)
        chip = db["chips"][entry["chip"]]
        self.rows, self.blocks = chip["rows"], 2 * chip["rows"] * chip["columns"]
        self.imux, self.width, self.io_mcs = chip["imux"], chip["width"], chip["io_mcs"]
        self.mc_order = {mc: db["orders"]["MC_BITS_IOB" if mc in self.io_mcs else "MC_BITS_BURIED"]
                         for mc in range(MCS)}
        self.slots = self.io_mcs + [mc for mc in range(MCS) if mc not in self.io_mcs]
        self.fb_order, self.global_order = db["orders"]["BLOCK_BITS"], chip["order"]
        self.tiles, self.globals = db["tiles"], chip["globals"]
        self.fb_size = (IMS * self.width + PTS * (ROW + MCS) + len(self.fb_order)
                        + sum(map(len, self.mc_order.values())))
        self.starts = [self.fb_size * fb for fb in range(self.blocks + 1)]
        self.count = self.starts[-1] + len(self.global_order)
        self.layout = self.decoded = self.defaults = None  # filled on first use
        self.bond, self.pads = {}, {}
        jtag = {v: k for k, v in chip["jtag"].items()}
        for pin, use in db["bonds"][entry["packages"][m[3]]].items():
            if use.startswith("GCLK"):
                self.pads[pin] = "GCLK", int(use[4:])
            elif use.startswith("IOB_") and use[4:] in jtag:
                use = jtag[use[4:]]  # stays a programming pin
            elif use.startswith("IOB_"):
                self.pads[pin] = tuple(map(int, use[4:].split("_")))
            self.bond[pin] = use

    def column(self, fb):
        return fb // (2 * self.rows)

    def buffered(self, fb, mc):
        """Whether a macrocell has a pad buffer, bonded or not."""
        return mc in self.io_mcs

    @staticmethod
    def pad_source(pad):
        """How the input multiplexers name a pad."""
        return f"GCLK{pad[1]}" if pad[0] == "GCLK" else "IOB_%d_%d" % pad

    def order(self, fb, mc):
        """Fuse order of one macrocell's settings."""
        return self.mc_order[mc]

    def literal(self, fb, pt, im, positive):
        """Inputs 0-39 have both polarities; 40-47 are the foldback NANDs, inverted only."""
        at = 2 * im + (not positive) if im < IMS else 2 * IMS + im - IMS
        return self.starts[fb] + IMS * self.width + pt * (2 * IMS + self.fbns) + at

    def member(self, fb, mc, pt):
        """Fuse that puts a product term in a macrocell's sum."""
        return self.starts[fb] + IMS * self.width + self.pts * (2 * IMS + self.fbns) + pt * MCS + mc

    def fields(self):
        """Every named setting as (key, fuse indices, description)."""
        def tile(prefix, order, items, at):
            where = {}
            for i, (name, bit) in enumerate(order):
                where.setdefault(name, {})[bit] = at + i
            for name, bits in where.items():
                require(len(bits) == items[name]["width"], "incomplete fuse order")
                yield (*prefix, name), [bits[i] for i in range(len(bits))], items[name]
        for fb in range(self.blocks):
            at = self.starts[fb]
            for im in range(IMS):
                yield ("im", fb, im), list(range(at, at + self.width)), {"values": self.imux[im]}
                at += self.width
            at += self.pts * (2 * IMS + self.fbns + MCS)
            yield from tile(("fb", fb), self.fb_order, self.tiles["FB"], at)
            at += len(self.fb_order)
            for mc in self.slots:
                yield from tile(("mc", fb, mc), self.order(fb, mc), self.tiles["MC"], at)
                at += len(self.order(fb, mc))
        yield from tile(("global",), self.global_order, self.globals, self.starts[-1])


def blank(key):
    """The value of a setting nobody asked for, as ISE writes it."""
    name = key[-1]
    if key[0] == "im":
        return "VCC"
    if name.startswith("FB_GROUP") or name == "FCLK_MUX":
        return "NONE"
    if name.startswith("LCT"):
        return True  # an empty product term is 1, so this control term is 0
    return {"CE_MUX": "LCT4", "CLK_MUX": "FCLK0", "IOB_SLEW": "FAST", "IOB_ZIA_MUX": "IBUF", "LUT": "0000",
            "MC_IOB_MUX": "LUT", "MC_ZIA_MUX": "LUT", "OE_MUX": "PULLUP", "REG_D_SHIFT_DIR": "UP",
            "REG_MODE": "DFF", "RST_MUX": "GND", "SET_MUX": "GND"}.get(name, False)


Device.blank = staticmethod(blank)


def layout(dev):
    """Fuse positions of this device, worked out once."""
    if not dev.layout:
        fields = list(dev.fields())
        for i, (key, where, item) in enumerate(fields):
            # A single fuse is a flag. Longer fields without names are plain text.
            fields[i] = key, where, item.get("values") or (FLAGS[item["invert"]] if len(where) == 1 else None)
        table = readers(fields)
        inputs = [x for im in range(IMS) for x in ((im, True), (im, False))] + [(IMS + k, False) for k in range(dev.fbns)]
        rows, columns = {}, {}
        for fb in range(dev.blocks):
            for pt in range(dev.pts):
                at = dev.literal(fb, pt, 0, True)
                require([dev.literal(fb, pt, *x) for x in inputs] == list(range(at, at + len(inputs))), "uneven product row")
                rows[fb, pt] = slice(at, at + len(inputs))
            for mc in range(MCS):
                at = dev.member(fb, mc, 0)
                columns[fb, mc] = slice(at, at + MCS * dev.pts, MCS)
        dev.layout = fields, table, inputs, rows, columns
    return dev.layout


def encode(dev, config, products, sums):
    """products: {(fb, pt): {(input, polarity)}}. sums: {(fb, mc): {pt}}. A 0 fuse connects."""
    bits, left = [1] * dev.count, dict(config)
    for key, where, names in layout(dev)[0]:
        value = left.pop(key) if key in left else dev.blank(key)
        text = names[value] if names else value
        require(len(text) == len(where), f"bad value for {key}")
        for index, bit in zip(where, text):
            bits[index] = int(bit)
    require(not left, f"unknown settings {list(left)[:3]}")
    for (fb, pt), row in products.items():
        for im, positive in row:
            bits[dev.literal(fb, pt, im, positive)] = 0
    for (fb, mc), terms in sums.items():
        for pt in terms:
            bits[dev.member(fb, mc, pt)] = 0
    return bits


def decode(dev, bits):
    """All settings, product rows and sums. A setting with an undefined value is an error."""
    require(len(bits) == dev.count, "wrong fuse count for this device")
    if dev.decoded and dev.decoded[0] == bits:
        return tuple(map(dict, dev.decoded[1]))
    _, table, inputs, rows, columns = layout(dev)

    def chosen(names, row):
        return set() if 0 not in row else {x for x, bit in zip(names, row) if not bit}

    products = {k: chosen(inputs, bits[where]) for k, where in rows.items()}
    sums = {k: chosen(range(dev.pts), bits[where]) for k, where in columns.items()}
    dev.decoded = list(bits), (settings(table, bits), products, sums)
    return tuple(map(dict, dev.decoded[1]))


def write_jedec(dev, bits, title="XPLA3"):
    # As in ISE files, the free text comes before STX and QF is the first field.
    text = f"\x02QF{dev.count}*\nQP{len(dev.bond)}*\nQV0*\nF0*\nX0*\nJ0 0*\nN DEVICE {dev.part}*\n"
    lines = []
    for fb in range(dev.blocks):
        lines += [dev.width] * IMS + [2 * IMS + dev.fbns] * dev.pts + [MCS] * dev.pts
        lines += [len(dev.fb_order)] * bool(dev.fb_order) + [len(dev.order(fb, mc)) for mc in dev.slots]
    lines.append(len(dev.global_order))
    at = 0
    for size in lines:
        text += f"L{at:06d} {''.join(map(str, bits[at:at + size]))}*\n"
        at += size
    require(at == dev.count, "JEDEC layout error")
    raw = (text + f"C{checksum(bits):04X}*\n\x03").encode("ascii")
    return f"LogicRook {title}\n\n".encode("ascii") + raw + f"{sum(raw) & 65535:04X}\n".encode("ascii")


class Image:
    """Evaluate a decoded image. Values are integers holding one bit for each test vector."""
    def __init__(self, dev, config, products, sums):
        self.dev, self.config, self.products, self.sums = dev, config, products, sums

    def product(self, fb, pt, value, full, depth=0):
        require(depth <= FBNS, "foldback loop")
        result = full
        for im, positive in self.products[fb, pt]:
            if im >= IMS:
                result &= full ^ self.product(fb, im, value, full, depth + 1)
                continue
            source = self.config["im", fb, im]
            level = full if source == "VCC" else 0 if source == "GND" else value(source)
            result &= level ^ (0 if positive else full)
        return result

    def lct(self, fb, i, value, full):
        return self.product(fb, i, value, full) ^ (full if self.config["fb", fb, f"LCT{i}_INV"] else 0)

    def uct(self, i, value, full):
        # XCR3512XL has two groups whose blocks are not documented; both must agree.
        found = {v for k, v in self.config.items() if k[0] == "global" and k[1].endswith(f".UCT{i}")}
        require(len(found) == 1, "universal control terms differ between groups")
        m = re.fullmatch(r"FB(\d+)_LCT(\d)", *found)
        return self.lct(int(m[1]), int(m[2]), value, full) if m else 0

    def lut(self, fb, mc, value, full):
        total = 0
        for pt in self.sums[fb, mc]:
            total |= self.product(fb, pt, value, full)
        fast, result = self.product(fb, 8 + 2 * mc, value, full), 0
        for i, bit in enumerate(self.config["mc", fb, mc, "LUT"]):
            if bit == "1":
                result |= (total if i & 1 else total ^ full) & (fast if i & 2 else fast ^ full)
        return result

    def control(self, fb, mc, kind, value, full):
        name = self.config["mc", fb, mc, f"{kind}_MUX"]
        if name in ("GND", "PULLUP"):
            result = 0
        elif name == "VCC":
            result = full
        elif name == "PT":
            result = self.product(fb, 9 + 2 * mc, value, full)
        elif name.startswith("LCT"):
            result = self.lct(fb, int(name[3]), value, full)
        elif name.startswith("UCT"):
            result = self.uct(int(name[3]), value, full)
        else:
            pair = self.config["fb", fb, "FCLK_MUX"]
            net = pair.split("_")[int(name[4])] if pair != "NONE" else "NONE"
            result = 0 if net == "NONE" else value(net)
        return result ^ (full if kind == "CLK" and self.config["mc", fb, mc, "CLK_INV"] else 0)


class Netlist(open_pld.Netlist):
    """Yosys gate netlist. XPLA3 registers always start at 0: one that starts at 1 is stored inverted."""
    startup = False  # True for a chip that can start a register at 1

    def __init__(self, module):
        self.gates, self.regs, self.buffers, self.cuts, self.merged = {}, {}, {}, set(), {}
        init, nets = {}, [1]
        for net in module.get("netnames", {}).values():
            for bit, value in zip(net["bits"], reversed(net.get("attributes", {}).get("init", ""))):
                if value in "01":
                    require(init.setdefault(bit, value) == value, "conflicting register startup values")
        for cell in module["cells"].values():
            kind, wires = cell["type"], cell["connections"]
            if kind == "$scopeinfo":
                continue  # newer versions of Yosys mark each flattened module with one
            require(all(len(w) == 1 for w in wires.values()), f"unmapped cell {kind}")
            wire = {k: w[0] for k, w in wires.items()}
            nets += [w for w in wire.values() if isinstance(w, int)]
            if kind in GATES:
                self.gates[wire["Y"]] = (kind, [wire[k] for k in "ABS" if k in wire])
            elif kind == "$_TBUF_":
                require(wire["Y"] not in self.buffers, "two tri-state drivers on one pin")
                self.buffers[wire["Y"]] = (wire["A"], wire["E"])
            elif kind in STORAGE:
                latch = "LATCH" in kind
                if re.fullmatch(r"\$_(DFFE?|DLATCH)_.P1P?_", kind):
                    # Yosys names the asynchronous pin R even when it loads a 1.
                    wire["S"] = wire.pop("R")
                if latch:
                    wire["C"] = wire.pop("E")
                self.regs[wire["Q"]] = dict(wire, falling=kind.split("_")[2][0] == "N", latch=latch,
                                            init=init.pop(wire["Q"], "0"))
            else:
                self.primitive(kind, wire, cell)
        self.next = max(nets) + 1
        require(not set(init) & set(self.gates), "startup value on combinational logic")
        if not self.startup:
            self.invert()

    def primitive(self, kind, wire, cell):
        """A cell that is not a Yosys gate or register."""
        raise ValueError(f"unsupported cell {kind}")

    def invert(self):
        """Store registers that start at 1 inverted."""
        for q, reg in list(self.regs.items()):
            if reg["init"] == "1":
                del self.regs[q]
                clear, load = reg.pop("S", "0"), reg.pop("R", "0")
                if clear != "0":
                    # Reset has priority over set, on the chip and in Yosys.
                    reg["R"] = clear if load == "0" else self.gate("$_ANDNOT_", clear, load)
                if load != "0":
                    reg["S"] = load
                reg["D"], reg["Q"] = self.gate("$_NOT_", reg["D"]), self.fresh()
                self.regs[reg["Q"]] = reg
                self.gates[q] = ("$_NOT_", [reg["Q"]])

    def fresh(self):
        self.next += 1
        return self.next

    def gate(self, kind, *pins):
        bit = self.fresh()
        self.gates[bit] = (kind, list(pins))
        return bit

    def merge(self, reg):
        """Data input with the clock enable folded in."""
        if reg["Q"] not in self.merged:
            self.merged[reg["Q"]] = self.gate("$_MUX_", reg["Q"], reg["D"], reg["E"])
        return self.merged[reg["Q"]]


class Node:
    """One macrocell: `bit` is the net it drives, or None for an extra copy to a pin."""
    def __init__(self, name, bit, data, register=None):
        self.name, self.bit, self.data, self.register = name, bit, data, register
        self.pad = self.oe = self.fclk = self.fast = None
        self.controls, self.clock_inv, self.mode = {}, False, "DFF"
        self.terms, self.lut = (), "0000"

    def finish(self):
        """Everything placement asks for, computed once."""
        self.demands = frozenset((k, v) for k, v in self.controls.items() if v not in (OFF, ON))
        self.cubes = {c for _, (c, _) in self.demands} | set(self.terms)
        self.signals = {abs(x) for c in self.cubes | {self.fast or ()} for x in c}


def make_nodes(net, dev, pads, ports):
    """Macrocells needed by the outputs. A cube is a sorted tuple of signed net numbers."""
    nodes, queue = {}, []

    def want(bit):
        if bit not in nodes and bit not in pads:
            require(bit in net.regs or bit in net.gates, "net without a driver")
            reg = net.regs.get(bit)
            nodes[bit] = Node(f"n{bit}", bit, reg["D"] if reg else bit, reg)
            queue.append(nodes[bit])
        return bit

    def cube(bit, invert):
        """A control as (product, inverted). The product None is constant 0."""
        support, truth = net.table(bit)
        columns, full = patterns(len(support))
        for flip in (False, True)[:1 + invert]:
            try:
                term = enable_term(truth ^ (full if flip else 0),
                                   {i + 1: c for i, c in enumerate(columns)}, full)
            except ValueError:
                continue
            if term is None:
                return None, flip
            if term != ():
                return tuple(sorted(support[abs(x) - 1] * (1 if x > 0 else -1) for x in term)), flip
        require(support, "register control is stuck active")
        net.cuts.add(bit)
        return (bit,), False

    def form(bit, own, root=False):
        support, truth = net.table(bit, root)
        found = best_form(len(support), truth, support.index(own) + 1 if own in support else None)
        require(found, "logic exceeds the product term budget")
        return support, found

    for port, (pad, bit) in ports.items():
        require(pad[0] != "GCLK", f"{port} is an output on an input-only clock pin")
        source, enable = net.buffers.get(bit, (bit, "1"))
        own = isinstance(source, int) and (source in net.cuts or source not in net.gates)
        if own and source not in pads and source not in nodes:
            node = nodes[want(source)]
        else:
            node = Node(f"pin {port}", None, source)
            queue.append(node)
        node.pad, node.oe = pad, enable

    # Controls first: they may turn more gates into macrocells.
    done = 0
    while done < len(queue):
        node = queue[done]
        done += 1
        reg, bits = node.register, set()
        if reg:
            clock, falling = cube(reg["C"], True)
            require(clock, "a constant clock or latch gate is not supported")
            pad = pads.get(abs(clock[0]))
            if len(clock) == 1 and pad and pad[0] == "GCLK":
                node.fclk = pad[1]
                falling ^= clock[0] < 0
            else:
                node.controls["CLK"] = clock, False
            node.clock_inv = falling ^ reg["falling"]
            for key, pin in (("RST", "R"), ("SET", "S")):
                node.controls[key] = cube(reg.get(pin, "0"), True)
                require(node.controls[key] != ON, "register reset or set is stuck active")
            if reg["latch"]:
                node.mode = "LATCH"
            elif reg.get("E", "1") != "1":
                # A counter is cheaper with the enable in its toggle term, a load register is not.
                try:
                    plain, merged = form(reg["D"], None)[1], form(net.merge(reg), reg["Q"])[1]
                    fold = merged[0] <= plain[0]
                except ValueError:
                    fold = False
                if fold:
                    node.data = net.merge(reg)
                else:
                    node.mode, node.controls["CE"] = "DFFCE", cube(reg["E"], True)
        if node.pad:
            node.controls["OE"] = cube(node.oe, True)
        support, _ = net.table(node.data, root=reg is None and node.bit is not None)
        bits.update(support, *(c for c, _ in node.controls.values() if c))
        for bit in bits:
            want(abs(bit))

    for node in queue:
        reg = node.register
        own = reg["Q"] if reg and node.mode == "DFF" else None
        support, (_, toggle, other, inverted, terms) = form(node.data, own, reg is None and node.bit is not None)
        name = lambda x: support[abs(x) - 1] * (1 if x > 0 else -1)
        node.terms = tuple(tuple(sorted(map(name, t))) for t in terms)
        if toggle:
            node.mode = "TFF"
        # Index is sum + 2 * fast product. Without a fast product both halves are equal.
        half = "10" if inverted else "01"
        node.lut = half + (half[::-1] if other else half)
        node.fast = (support[other - 1],) if other else None
        node.finish()
        for bit in node.signals:
            require(bit in nodes or bit in pads, "unplaced signal")
    require(len(queue) <= MCS * dev.blocks, f"needs {len(queue)} macrocells, {dev.name} has {MCS * dev.blocks}")
    return queue


@lru_cache(100000)
def local_terms(demands, both=frozenset()):
    """Give each block-wide control a local control term. {demand: index or "PT"}, or None.

    A clock or enable may use its macrocells' own product term instead, but `both`
    lists clock and enable pairs that meet in one macrocell and have one row between them.
    """
    order = sorted(demands, key=lambda d: (list(REACH).index(d[0]), d[1]))
    if len({v for k, v in demands if k in ("OE", "RST", "SET")}) > 7:
        return None
    result, terms = {}, {}

    def solve(i):
        if i == len(order):
            return True
        kind, value = demand = order[i]
        options = sorted(REACH[kind], key=lambda t: terms.get(t) != value)
        if kind in ("CLK", "CE") and not value[1]:
            options.append("PT")
        for t in options:
            if t == "PT":
                if any(demand in pair and any(result.get(d) == "PT" for d in pair) for pair in both):
                    continue
            elif terms.get(t, value) != value:
                continue
            fresh = t != "PT" and t not in terms
            if fresh:
                terms[t] = value
            result[demand] = t
            if solve(i + 1):
                return True
            del result[demand]
            if fresh:
                del terms[t]
        return False

    return dict(result) if solve(0) else None


class Block:
    """Resources one function block would need for a set of nodes."""
    def __init__(self):
        self.nodes, self.signals, self.cubes = [], set(), set()
        self.demands, self.both, self.fclk, self.fast = frozenset(), frozenset(), frozenset(), 0

    def add(self, node, room, limit):
        """The block with one more node, or None."""
        new = Block()
        new.nodes, new.signals = self.nodes + [node], self.signals | node.signals
        new.cubes, new.fast = self.cubes | node.cubes, self.fast + (node.fast is not None)
        new.fclk = self.fclk | ({node.fclk} if node.fclk is not None else frozenset())
        if len(new.nodes) > room or len(new.signals) > limit or len(new.fclk) > 2:
            return None
        new.demands, new.both = self.demands | node.demands, self.both
        pair = frozenset(d for d in node.demands if d[0] in ("CLK", "CE"))
        if len(pair) == 2:
            new.both |= {pair}
        if local_terms(new.demands, new.both) is None or new.rows() > PTS:
            return None
        return new

    def rows(self):
        """Upper limit of product rows. Sums may reuse a control's row, but controls may repeat."""
        spread = 0
        for demand, t in local_terms(self.demands, self.both).items():
            if t == "PT":
                spread += sum(demand in n.demands for n in self.nodes) - 1
        return len(self.cubes) + self.fast + spread


def lone_term(node):
    """The product of a macrocell that needs only one. It can skip the OR array, which is faster."""
    return node.terms[0] if len(node.terms) == 1 and not node.fast else None


def allocate(slots, block, direct=False):
    """Product rows of a block. ({pt: cube}, {mc: sum}, {demand: local term})."""
    chosen = local_terms(block.demands, block.both)
    rows, sums = {}, {}
    for (_, (term, _)), t in chosen.items():
        if t != "PT":
            rows[t] = term
    for mc, node in slots.items():
        for demand in node.demands:
            if chosen[demand] == "PT":
                rows[9 + 2 * mc] = demand[1][0]
        if node.fast or direct and lone_term(node):
            rows[8 + 2 * mc] = node.fast or lone_term(node)
    where = {term: pt for pt, term in rows.items()}
    free = [pt for pt in range(PTS - 1, -1, -1) if pt not in rows]
    for mc, node in slots.items():
        if direct and lone_term(node):
            sums[mc] = set()
            continue
        for term in node.terms:
            if term not in where:
                require(free, "product terms left over")
                where[term] = free.pop(0)
                rows[where[term]] = term
        sums[mc] = {where[term] for term in node.terms}
    return rows, sums, chosen


def route(dev, wanted):
    """Assign signals to block inputs by augmenting paths. ({signal: (input, name)}, failed)."""
    reach = {s: {im: name for name in names for im in dev.places[name]} for s, names in wanted.items()}
    owner, at, failed = {}, {}, []
    for signal in sorted(wanted, key=lambda s: (len(reach[s]), s)):
        parent, frontier, found = {}, [signal], None
        while frontier and found is None:
            s = frontier.pop(0)
            for im in reach[s]:
                if im not in parent:
                    parent[im] = s
                    if im not in owner:
                        found = im
                        break
                    frontier.append(owner[im])
        if found is None:
            failed.append(signal)
            continue
        while found is not None:
            s = parent[found]
            owner[found], at[s], found = s, found, at.get(s)
    return {s: (im, reach[s][im]) for s, im in at.items()}, failed


def place(dev, nodes, pads, attempts=60, block=Block):
    """Choose blocks, then swap macrocells inside blocks until every input routes."""
    dev.places = {}
    for im, values in enumerate(dev.imux):
        for name in values:
            dev.places.setdefault(name, []).append(im)
    inputs = {pad for pad in pads.values()}
    fixed = [n for n in nodes if n.pad]
    rng = random.Random(1)
    reason = "the pins need more shared resources than their function blocks have"
    for attempt in range(attempts):
        blocks = [block() for _ in range(dev.blocks)]
        for node in fixed:
            grown = blocks[node.pad[0]].add(node, MCS, IMS)
            if grown is None:
                raise ValueError(f"{node.name}: {reason}")
            blocks[node.pad[0]] = grown
        buried = [n for n in nodes if not n.pad]
        rng.shuffle(buried)
        buried.sort(key=lambda n: -len(n.signals) // (1 + attempt % 4))
        for node in buried:
            best = None
            for fb, old in enumerate(blocks):
                grown = old.add(node, MCS, IMS - attempt % 4 * 2)
                if grown:
                    cost = (len(grown.signals) - len(old.signals) + (attempt % 3) * grown.rows() / 30
                            + (attempt % 5) * len(grown.signals) / 40)
                    if best is None or (cost, rng.random()) < best[0]:
                        best = (cost, rng.random()), fb, grown
            if best is None:
                break
            blocks[best[1]] = best[2]
        else:
            result = settle(dev, blocks, pads, inputs, rng)
            if result:
                return blocks, *result
            reason = "cannot route the function block inputs"
            continue
        reason = "the logic does not fit in the function blocks"
    return None


def settle(dev, blocks, pads, inputs, rng, swaps=1500):
    """Slots and routes for chosen blocks: ([{mc: node}], [{signal: (input, name)}])."""
    slots = []
    for block in blocks:
        here = {n.pad[1]: n for n in block.nodes if n.pad}
        room = [mc for mc in range(MCS) if mc not in here]
        rng.shuffle(room)
        here.update(zip(room, (n for n in block.nodes if not n.pad)))
        slots.append(here)
    spot = {n.bit: (fb, mc) for fb, here in enumerate(slots) for mc, n in here.items() if n.bit is not None}

    def names(bit):
        if bit in pads:
            return [dev.pad_source(pads[bit])]
        fb, mc = spot[bit]
        result = [f"MC_{fb}_{mc}"]
        # An unused input buffer leaves a second way out for a register.
        if slots[fb][mc].register and dev.buffered(fb, mc) and (fb, mc) not in inputs:
            result.append(f"IOB_{fb}_{mc}")
        return result

    readers = {}
    for fb, block in enumerate(blocks):
        for bit in block.signals:
            readers.setdefault(bit, set()).add(fb)
    solve = lambda fb: route(dev, {b: names(b) for b in blocks[fb].signals})
    routes = [solve(fb) for fb in range(dev.blocks)]
    for _ in range(swaps):
        bad = [(fb, bit) for fb, (_, failed) in enumerate(routes) for bit in failed]
        if not bad:
            return slots, [r for r, _ in routes]
        # Move the driver of a lost signal, or of another signal in the same block.
        fb, bit = rng.choice(bad)
        movable = [b for b in blocks[fb].signals if b in spot and not slots[spot[b][0]][spot[b][1]].pad]
        if bit not in movable or rng.random() < 0.4:
            if not movable:
                return None
            bit = rng.choice(sorted(movable))
        home, a = spot[bit]
        b = rng.choice([mc for mc in range(MCS) if mc != a and not (mc in slots[home] and slots[home][mc].pad)] or [a])
        if a == b:
            continue

        def swap():
            here = slots[home]
            one, two = here.pop(a, None), here.pop(b, None)
            for mc, node in ((b, one), (a, two)):
                if node:
                    here[mc] = node
                    if node.bit is not None:
                        spot[node.bit] = home, mc
            return {fb for n in (one, two) if n for fb in readers.get(n.bit, ())}
        touched = swap()
        trial = {fb: solve(fb) for fb in touched}
        if sum(len(f) for _, f in trial.values()) <= sum(len(routes[fb][1]) for fb in touched):
            for fb, r in trial.items():
                routes[fb] = r
        else:
            swap()
    return None


def assemble(dev, blocks, slots, routes, direct=False):
    config, products, sums = {}, {}, {}
    for fb, here in enumerate(slots):
        # Keep each block's clocks in the order the multiplexer offers.
        clocks = sorted(blocks[fb].fclk)
        if len(clocks) == 2:
            mux = f"GCLK{clocks[0]}_GCLK{clocks[1]}"
        elif clocks:
            mux = next(m for m in (f"GCLK{clocks[0]}_NONE", f"NONE_GCLK{clocks[0]}")
                       if m in dev.tiles["FB"]["FCLK_MUX"]["values"])
        else:
            mux = "NONE"
        config["fb", fb, "FCLK_MUX"] = mux
        for im, name in routes[fb].values():
            config["im", fb, im] = name
            if name.startswith("GCLK"):
                config["global", f"FB_COL[{dev.column(fb)}].ZIA_{name}_ENABLE"] = True
            elif name.startswith("IOB_"):
                _, a, b = name.split("_")
                if slots[int(a)].get(int(b)) and routes_register(routes[fb], im, slots[int(a)][int(b)]):
                    config["mc", int(a), int(b), "IOB_ZIA_MUX"] = "REG"
        rows, members, chosen = allocate(here, blocks[fb], direct)
        for pt, term in rows.items():
            products[fb, pt] = {(routes[fb][abs(x)][0], x > 0) for x in term}
        for (_, (_, inverted)), t in chosen.items():
            if t != "PT":
                config["fb", fb, f"LCT{t}_INV"] = inverted
        for mc, node in here.items():
            put = lambda name, value: config.__setitem__(("mc", fb, mc, name), value)
            sums[fb, mc] = members[mc]
            put("LUT", node.lut if not (direct and lone_term(node)) else "0011" if node.lut == "0101" else "1100")
            put("REG_MODE", node.mode)
            put("CLK_INV", node.clock_inv)
            if node.register:
                put("MC_ZIA_MUX", "REG")
                if node.pad:
                    put("MC_IOB_MUX", "REG")
                if node.fclk is not None:
                    put("CLK_MUX", f"FCLK{mux.split('_').index(f'GCLK{node.fclk}')}")
            for demand in node.demands:
                t = chosen[demand]
                put(f"{demand[0]}_MUX", t if t == "PT" else f"LCT{t}")
            if node.pad and node.controls["OE"] in (OFF, ON):
                put("OE_MUX", "VCC" if node.controls["OE"] == ON else "GND")
    return config, products, sums


def routes_register(routes, im, node):
    """True when block input `im` carries this macrocell's register, not its pad."""
    return node.bit is not None and routes.get(node.bit, (None,))[0] == im


class Prover:
    """Compares decoded functions with the netlist. `source` gives the net behind a multiplexer choice."""
    def __init__(self, net, source):
        self.net, self.source, self.total = net, source, 0

    def same(self, bit, actual, root=False, flip=False, toggle=None):
        support, order = self.net.cone(bit, root)
        inputs = sorted({*support, *([toggle] if toggle else [])})
        # Physical inputs outside the expected support are extra variables, never ignored.
        while True:
            columns, full = patterns(len(inputs))
            values, missing = dict(zip(inputs, columns)), []

            def value(name):
                bit = self.source(name)
                if bit not in values:
                    missing.append(bit)
                    return 0
                return values[bit]

            got = actual(value, full)
            if not missing:
                break
            inputs = sorted({*inputs, *missing})
            require(len(inputs) <= 20, "function has too many inputs")
        want = self.net.evaluate(bit, order, values, full) ^ (full if flip else 0)
        if toggle:
            want ^= values[toggle]
        require(got == want, f"image differs from the netlist at net {bit}")
        self.total += 1 << len(inputs)


def verify(dev, bits, net, pads, ports, slots):
    """Prove the image equal to the netlist, one macrocell function at a time.

    Every function is compared for all values of its inputs. Inputs are pads,
    registers and macrocells whose own function is proved in the same way, and
    the netlist has no combinational loop, so the whole image is equal.
    """
    config, products, sums = decode(dev, bits)
    image = Image(dev, config, products, sums)
    require(not config["global", "ISP_DISABLE"], "the programming pins are disabled")
    inside = {(fb, mc): n.bit for fb, here in enumerate(slots) for mc, n in here.items() if n.bit is not None}
    placed = set(inside.values())
    require(len(placed) == len(inside) and not placed & set(pads), "two macrocells drive one signal")
    outside = {pad: bit for bit, pad in pads.items()}
    get = lambda fb, mc, name: config["mc", fb, mc, name]

    def source(name):
        """The net that a decoded multiplexer choice carries, from the decoded output modes."""
        if name.startswith("GCLK"):
            found = outside.get(("GCLK", int(name[4:])))
        else:
            kind, *at = name.split("_")
            at = tuple(map(int, at))
            if kind == "IOB" and get(*at, "IOB_ZIA_MUX") == "IBUF":
                found = outside.get(at)
            else:
                found = inside.get(at)
                want = "REG" if found in net.regs else "LUT"
                require(kind == "MC" or want == "REG", "pad output carries no register")
                require(kind == "IOB" or get(*at, "MC_ZIA_MUX") == want, "wrong output mode")
        require(found is not None, f"unexpected source {name}")
        return found

    prover = Prover(net, source)
    same = prover.same
    for k, name in config.items():
        if k[0] == "im" and name.startswith("GCLK"):
            require(config["global", f"FB_COL[{dev.column(k[1])}].ZIA_{name}_ENABLE"], "clock pin is not enabled")
    outputs = {pad: net.buffers.get(bit, (bit, "1")) for pad, bit in ports.values()}
    for fb in range(dev.blocks):
        for mc in range(MCS):
            bit, pad = inside.get((fb, mc)), outputs.get((fb, mc))
            at = lambda kind: lambda v, full: image.control(fb, mc, kind, v, full)
            data = lambda v, full: image.lut(fb, mc, v, full)
            if mc in dev.io_mcs:
                same(pad[1] if pad else "0", at("OE"))
            if bit is None:
                if pad:
                    require(get(fb, mc, "MC_IOB_MUX") == "LUT", "registered copy")
                    same(pad[0], data)
                continue
            require(pad is None or pad[0] == bit, "pin has the wrong driver")
            reg = net.regs.get(bit)
            want = "REG" if reg else "LUT"
            require(get(fb, mc, "MC_ZIA_MUX") == want and (not pad or get(fb, mc, "MC_IOB_MUX") == want),
                    "wrong output mode")
            if not reg:
                same(bit, data, root=True)
                continue
            mode = get(fb, mc, "REG_MODE")
            require(not get(fb, mc, "REG_D_IREG") and not get(fb, mc, "REG_D_SHIFT"), "register has the wrong input")
            require((mode == "LATCH") == reg["latch"], "wrong storage mode")
            same(reg["C"], at("CLK"), flip=reg["falling"])
            same(reg.get("R", "0"), at("RST"))
            same(reg.get("S", "0"), at("SET"))
            enabled = reg.get("E", "1") != "1"
            if mode == "DFFCE":
                same(reg.get("E", "1"), at("CE"))
            same(net.merge(reg) if enabled and mode != "DFFCE" else reg["D"], data,
                 toggle=bit if mode == "TFF" else None)
    require(net.cuts & net.gates.keys() >= placed & net.gates.keys(), "shared gate is not a cut")
    return prover.total


def synthesize(args, library=None):
    """Gate netlist of the top module. `library` is a Verilog file of primitives the sources may use."""
    require(re.fullmatch(ID, args.top), "invalid top")
    args.out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        commands = []
        for n, file in enumerate(args.source):
            ext = file.suffix.lower()
            require(ext in (".v", ".sv"), "expected standalone Verilog or SystemVerilog")
            (Path(tmp) / f"s{n}{ext}").write_bytes(file.read_bytes())
            commands.append("read_verilog " + ("-sv " if ext == ".sv" else "") + f"s{n}{ext}")
        if library:
            # A module of the same name in the user's sources wins.
            (Path(tmp) / "library.v").write_bytes(library.read_bytes())
            commands.append("read_verilog -lib -nooverwrite library.v")
        commands = open_tristate.resolve(args.yosys, tmp, commands, args.top)
        cells = " ".join(f"-cell {k} 01" for k in STORAGE)
        commands += [f"hierarchy -check -top {args.top}", "proc", "flatten", "write_json early.json",
                     # Not "tribuf -logic": it makes a nested z ordinary logic, so a pin would drive when it should float.
                     "tribuf",
                     # Before optimisation, which would turn an undriven net into a constant.
                     "opt_clean", "check -assert", f"synth -top {args.top} -flatten -noabc", "opt -full",
                     f"dfflegalize {cells}", "techmap",
                     # Not "opt": it would infer synchronous resets again.
                     # Yosys 0.33 moves inverters back into the registers here, so make them legal once more.
                     "opt_expr -full", "opt_merge", f"dfflegalize {cells}", "opt_clean", "check -assert",
                     "setundef -zero", "opt_clean", "write_json mapped.json"]
        with (args.out / "yosys.log").open("wb") as log:
            code = subprocess.run([args.yosys, "-Q", "-T", "-p", "; ".join(commands)],
                                  stdout=log, stderr=subprocess.STDOUT, timeout=90, cwd=tmp).returncode
        if code:
            text = (args.out / "yosys.log").read_text(errors="replace")
            found = re.findall(r"^(?:.*: )?ERROR: .*$|^Warning: (?:Wire|found logic loop).*$", text, re.M)
            raise ValueError("synthesis failed: " + " ".join(found[-3:] or [f"exit {code}, see yosys.log"]))
        check_drivers(tmp, args.top)
        return open_tristate.echo(json.loads((Path(tmp) / "mapped.json").read_bytes())["modules"][args.top])


def fit(net, dev, pads, ports, analyse):
    """The fastest fit, or the first of equally fast ones. (nodes, placement, settings)"""
    best = None
    sizes = ((16, 10), (14, 6), (16, 20), (12, 4), (10, 3), (8, 2)),
    for nodes, placed in open_pld.fits(net, dev, pads, ports, sizes, make_nodes, lambda n: len(n.cubes), place):
        blocks, slots, routes = placed
        for direct in (False, True):
            try:
                image = assemble(dev, blocks, slots, routes, direct)
            except ValueError:
                if direct:
                    continue  # the extra rows do not fit
                raise
            result = analyse(open_pld.complete(dev, image, encode, decode), slots)
            if best is None or open_cpld_timing.faster(result, best[0]):
                best = result, net.cuts, nodes, placed, image
        if not open_cpld_timing.improvable(best[0]):
            break
    net.cuts = best[1]
    return best[2:]


def timing(dev, image, module, pads, ports, slots, target=None):
    """Static timing of a decoded image, with the user's names for pads and macrocells."""
    delays, info, note = open_cpld_timing.grade(dev.name, dev.speed)
    nets = open_cpld_timing.net_names(module)
    outputs = {pad: port for port, (pad, _) in ports.items()}
    names = {("pad", pad): nets[bit] for bit, pad in pads.items()}
    cells = {(fb, mc): n.bit for fb, here in enumerate(slots) for mc, n in here.items()}
    names.update({("mc", at): outputs.get(at) if bit is None else nets.get(bit, "FB%d_MC%d" % at)
                  for at, bit in cells.items()})
    names["cells"] = set(cells)
    return open_cpld_timing.analyse(
        open_cpld_timing.xpla3(dev, *image, names, outputs, delays), info, note, target=target)


def build(args):
    dev = Device(args.device)
    pins = read_pins(args.pcf.read_text(encoding="utf-8-sig"), dev)
    module = synthesize(args)
    net = Netlist(module)
    pads, ports = assign(module, net, pins, dev)
    nodes, (blocks, slots, routes), image = fit(
        net, dev, pads, ports, lambda image, slots: timing(dev, image, module, pads, ports, slots))
    bits = encode(dev, *image)
    raw = write_jedec(dev, bits)
    decoded, note = read_jedec(raw)
    require(decoded == bits and note == dev.part, "JEDEC round trip failed")
    combinations = verify(dev, decoded, net, pads, ports, slots)
    speed, analysis = timing(dev, decode(dev, decoded), module, pads, ports, slots, getattr(args, "mhz", None))
    where = {n.pad: f"FB{fb}_MC{mc}" for fb, here in enumerate(slots) for mc, n in here.items() if n.pad}
    db = database()
    report = dict(part=dev.part, family="XPLA3", device=dev.name, package=dev.package,
                  sha256=hashlib.sha256(raw).hexdigest(), fuses=len(bits), combinations=combinations,
                  pins=pins, macrocells=len(nodes), registers=sum(bool(n.register) for n in nodes),
                  product_terms=len(image[1]), block_inputs=[len(r) for r in routes],
                  outputs={port: where[pad] for port, (pad, _) in ports.items()},
                  database=dict(source=db["source"], revision=db["revision"], license=db["license"]),
                  estimated_mhz=speed, timing=analysis, status="unverified on hardware")
    if speed is None:
        del report["estimated_mhz"]
    (args.out / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    (args.out / "design.jed").write_bytes(raw)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--pcf", type=Path, required=True)
    parser.add_argument("--top", required=True)
    parser.add_argument("--yosys", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mhz", type=open_cpld_timing.target_mhz,
                        help="refuse to write an image that is estimated to be slower")
    try:
        print(json.dumps(build(parser.parse_args())))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"XPLA3: {exc}")
