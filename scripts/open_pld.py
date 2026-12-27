#!/usr/bin/env python3
"""Verilog to Xilinx XC9500, XC9500XL and XC9500XV JEDEC. Python standard library and Yosys only.

The fuse map, input multiplexers and package pins come from Project Combine
(0BSD), imported by open_pld_tables.py. Macrocell semantics follow its
published structure document. open_cpld_timing.py estimates the timing from
the delays in the data sheets.
"""
import argparse
from functools import lru_cache
import gzip
import hashlib
from itertools import product
import json
from operator import itemgetter
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_cpld_timing
from open_gal import ID, check_drivers, checksum, cover, enable_term, require
import open_tristate

DATABASE = Path(__file__).resolve().parents[1] / "lib/open_pld.json.gz"
MCS, PTS = 18, 5
GATES = ("$_NOT_", "$_AND_", "$_OR_", "$_XOR_", "$_MUX_", "$_XNOR_", "$_NAND_", "$_NOR_",
         "$_ANDNOT_", "$_ORNOT_")
# Clock edge is free; set, reset and enable are product terms, so active high.
STORAGE = [k for c in "PN" for k in (f"$_DFF_{c}_", f"$_DFFE_{c}P_", f"$_DFF_{c}P0_", f"$_DFF_{c}P1_",
                                    f"$_DFFE_{c}P0P_", f"$_DFFE_{c}P1P_", f"$_DFFSR_{c}PP_",
                                    f"$_DFFSRE_{c}PPP_")]


@lru_cache(None)
def database():
    return json.loads(gzip.decompress(DATABASE.read_bytes()))


class Device:
    """One part. XC9500 (5 V) differs from XC9500XL and XC9500XV in fuse order, polarity and inputs."""
    def __init__(self, code):
        m = re.fullmatch(r"(X[CA]95\d+(?:XL|XV)?)(?:-(\d+))?-([A-Z]+\d+)", code.upper())
        families = database()["families"]
        self.family = next((f for f, d in families.items() if m and m[1] in d["devices"]), None)
        require(self.family, "choose an XC9500, XC9500XL or XC9500XV part such as XC9572XL-VQ44")
        db = families[self.family]
        entry = db["devices"][m[1]]
        require(m[3] in entry["packages"], f"{m[1]} has no {m[3]} package")
        require(m[2] is None or int(m[2]) in entry["speeds"], f"{m[1]} has no -{m[2]} speed grade")
        self.part, self.name, self.speed, self.package = m[0], m[1], m[2], m[3]
        self.old = self.family == "XC9500"
        self.erased = db["erased"]
        chip = db["chips"][entry["chip"]]
        self.blocks, self.imux, self.tiles = chip["blocks"], chip["imux"], db["tiles"]
        self.inputs, self.rows = len(self.imux), 72 if self.old else 108
        self.ibuf = {tuple(map(int, k.split("_"))): v for k, v in chip.get("ibuf", {}).items()}
        bond = db["bonds"][entry["packages"][m[3]]]
        self.bond = bond["pins"]
        self.gclk = [tuple(p) for p in chip["gclk"]]
        self.gsr = tuple(chip["gsr"])
        # Some packages move a global output enable pad.
        self.goe = [tuple(bond.get("goe", {}).get(str(i), p)) for i, p in enumerate(chip["goe"])]
        self.pads = {}
        for pin, use in self.bond.items():
            if use.startswith("IOB_"):
                self.pads[pin] = tuple(map(int, re.fullmatch(r"IOB_C0B(\d+)MC(\d+)", use).groups()))
        # XC9500 lists blocks one after another, each followed by its wired-AND fuses.
        self.area = 108 * 72 + 648 * self.blocks
        self.row_bits = 108 if self.old else 108 * self.blocks
        self.count = self.area * self.blocks if self.old else self.row_bits * self.rows
        self.layout = self.decoded = self.defaults = None  # filled on first use

    def fuse(self, fb, row, col, bit):
        """JEDEC index. Columns 0-8 hold eight bits for each block, 9-14 hold six."""
        if self.old:
            return fb * self.area + row * 108 + (col * 8 if col < 9 else 72 + (col - 9) * 6) + bit
        n = self.blocks
        within = (col * n + fb) * 8 + bit if col < 9 else 72 * n + ((col - 9) * n + fb) * 6 + bit
        return row * self.row_bits + within

    def side(self, fb, row, index):
        return self.fuse(fb, row, index % 9, 6 + index // 9)

    def literal(self, fb, mc, pt, im, positive):
        return self.fuse(fb, 2 * im + int(positive), pt + mc % 3 * 5, mc // 3)

    def wire(self, fb, im, source, mc):
        """XC9500 only: macrocell `mc` of block `source` joins the wired AND at input `im`."""
        column = im // 5 if im % 5 == 0 else 1 + im % 5 * 7 + im // 5
        return fb * self.area + 108 * 72 + source * 648 + mc * 36 + column

    def fields(self):
        """Every named setting as (key, fuse indices, enumeration or None)."""
        flag = {True: str(1 - self.erased), False: str(self.erased)}
        kinds = lambda f: f.get("values") or (flag if len(f["bits"]) == 1 else None)
        for name, f in self.tiles["GLOBAL_BITS"].items():
            name, _, size = name.partition(".")
            if size and size != ("LARGE" if len(self.goe) == 4 else "SMALL"):
                continue
            yield ("global", name), [self.side(0, r, b) for r, b in f["bits"]], kinds(f)
        for (fb, mc), places in self.ibuf.items():
            # Two copies in different blocks. One alone has no documented meaning.
            yield ("ibuf", fb, mc), [self.side(*p) for p in places], {k: 2 * v for k, v in flag.items()}
        for fb in range(self.blocks):
            for name, f in self.tiles["BLOCK_BITS"].items():
                yield ("fb", fb, name), [self.side(fb, r, b) for r, b in f["bits"]], kinds(f)
            for i, f in enumerate(self.imux):
                yield ("im", fb, i), [self.side(fb, r, b) for r, b in f["bits"]], f["values"]
            for mc in range(MCS):
                for name, f in self.tiles["MC_BITS"].items():
                    yield ("mc", fb, mc, name), [self.side(fb, r, mc) for r, _ in f["bits"]], kinds(f)


def flip(text):
    return text.translate({48: "1", 49: "0"})


def readers(fields):
    """[(setting, function that takes its fuses out of an image, {fuses: value} or None)]"""
    out, seen = [], {}  # blocks share their tables of names
    for key, where, names in fields:
        found = seen.get(id(names))
        if found is None:
            found = seen[id(names)] = {}
            for value, text in (names or {}).items():
                bits = tuple(map(int, text))
                found.setdefault(bits if len(where) > 1 else bits[0], []).append(value)
        out.append((key, itemgetter(*where), found))
    return out


def settings(table, bits, erased=0):
    """Decode every setting. One with an undefined or ambiguous value is an error."""
    config = {}
    for key, take, names in table:
        got = take(bits)
        if names:
            value = names.get(got, ())
            require(len(value) == 1, f"undefined value {got} for {key}")
            config[key] = value[0]
        else:
            text = "".join(map(str, got))
            config[key] = flip(text) if erased else text
    return config


def spans(dev):
    """Where rows of like fuses are: product literals, and on XC9500 the wired-AND members, as slices."""
    if not dev.layout:
        inputs = [(im, positive) for im in range(dev.inputs) for positive in (False, True)]
        step = dev.literal(0, 0, 0, 0, True) - dev.literal(0, 0, 0, 0, False)
        rows = {}
        for fb in range(dev.blocks):
            for mc in range(MCS):
                for pt in range(PTS):
                    at = dev.literal(fb, mc, pt, 0, False)
                    require(dev.literal(fb, mc, pt, *inputs[-1]) == at + step * (len(inputs) - 1), "uneven product row")
                    rows[fb, mc, pt] = slice(at, at + step * len(inputs), step)
        members = [(s, mc) for s in range(dev.blocks) for mc in range(MCS)]
        wires = {}
        for fb in range(dev.blocks if dev.old else 0):
            for im in range(dev.inputs):
                at = dev.wire(fb, im, 0, 0)
                require(dev.wire(fb, im, *members[-1]) == at + 36 * (len(members) - 1), "uneven wired AND")
                wires[fb, im] = slice(at, at + 36 * len(members), 36)
        fields = list(dev.fields())
        blank = [dev.erased] * dev.count
        known = bytearray(dev.count)
        for _, where, _ in fields:
            for i in where:
                known[i] = 1
        for part, width in (*((r, len(inputs)) for r in rows.values()), *((w, len(members)) for w in wires.values())):
            known[part] = b"\1" * width
        free = [i for i, k in enumerate(known) if not k]
        dev.layout = fields, readers(fields), inputs, rows, members, wires, free, blank
    return dev.layout


def encode(dev, config, products, wired=None):
    """config: settings that differ from erased. products: {(fb, mc, pt): {(im, polarity)}}.

    wired is for XC9500 only: {(fb, im): {(source block, macrocell)}}.
    """
    fields, _, inputs, rows, members, wires, _, blank = spans(dev)
    bits, left = list(blank), dict(config)
    for key, where, values in fields:
        if key in left:
            value = left.pop(key)
            text = values[value] if values else flip(value) if dev.erased else value
            require(len(text) == len(where), f"bad value for {key}")
            for index, bit in zip(where, text):
                bits[index] = int(bit)
    require(not left, f"unknown settings {list(left)[:3]}")
    # An included input reads 1 in both families, so an erased XC9500 row holds every input.
    for key, literals in products.items():
        bits[rows[key]] = [int(x in literals) for x in inputs] if literals else [0] * len(inputs)
    for key, chosen in (wired or {}).items():
        bits[wires[key]] = [int(x in chosen) for x in members]
    return bits


def decode(dev, bits):
    """All settings, product rows and wired-AND inputs. Fuses with no known meaning are an error."""
    require(len(bits) == dev.count, "wrong fuse count for this device")
    if dev.decoded and dev.decoded[0] == bits:
        return tuple(map(dict, dev.decoded[1]))
    _, table, inputs, rows, members, wires, free, _ = spans(dev)
    config = settings(table, bits, dev.erased)
    everything = [1] * len(inputs)

    def chosen(names, row):
        return set() if 1 not in row else {x for x, bit in zip(names, row) if bit}

    products = {k: set(inputs) if (row := bits[where]) == everything else chosen(inputs, row) for k, where in rows.items()}
    wired = {k: chosen(members, bits[where]) for k, where in wires.items()}
    stray = [i for i in free if bits[i] != dev.erased]
    require(not stray, f"undocumented fuses are programmed: {stray[:4]}")
    dev.decoded = list(bits), (config, products, wired)
    return tuple(map(dict, dev.decoded[1]))


def write_jedec(dev, bits):
    # As in ISE files, the free text comes before STX and QF is the first field.
    text = (f"\x02QF{dev.count}*\nQP{len(dev.bond)}*\nQV0*\nF0*\nX0*\nJ0 0*\n"
            f"N DEVICE {dev.part}*\n")
    at = 0
    while at < dev.count:
        if dev.old:
            within = at % dev.area
            if within >= 108 * 72:
                sizes = [8, 7, 7, 7, 7]
            else:
                sizes = [8] * 9 if within % 108 == 0 else [6] * 6
        else:
            sizes = [8 if at % dev.row_bits < 72 * dev.blocks else 6] * dev.blocks
        text += f"L{at:07d}"
        for size in sizes:
            text += " " + "".join(map(str, bits[at:at + size]))
            at += size
        text += "*\n"
    raw = (text + f"C{checksum(bits):04X}*\n\x03").encode("ascii")
    return f"LogicRook {dev.family}\n\n".encode("ascii") + raw + f"{sum(raw) & 65535:04X}\n".encode("ascii")


MAX_JEDEC_BYTES = 8 * 1024 * 1024
MAX_JEDEC_FUSES = 524_288


def read_jedec(raw, max_fuses=MAX_JEDEC_FUSES):
    """Fuses and the device note. Also reads ISE files, whose sum counts CR LF line ends."""
    require(len(raw) <= MAX_JEDEC_BYTES, "JEDEC image exceeds maximum size")
    start = raw.find(b"\x02")
    end = raw.find(b"\x03", start + 1) if start >= 0 else -1
    require(0 <= start < end and end + 5 <= len(raw), "missing JEDEC frame markers or checksum")
    body = raw[start:end + 1]
    tail = raw[end + 1:end + 5]
    require(bool(re.fullmatch(rb"[0-9A-Fa-f]{4}", tail)), "invalid JEDEC transmission checksum")
    sums = {sum(b) & 65535 for b in (body, body.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))}
    require(int(tail, 16) in sums, "JEDEC transmission checksum mismatch")
    try:
        decoded = body[1:-1].decode("ascii")
    except UnicodeDecodeError as exc:
        raise ValueError("non-ASCII JEDEC content") from exc
    records = [r.strip() for r in decoded.split("*")]
    size = [r[2:] for r in records if re.fullmatch(r"QF\d+", r)]
    require(len(size) == 1 and "F0" in records, "invalid JEDEC controls")
    require(len(size[0]) <= 7, "JEDEC fuse count exceeds limit")
    count = int(size[0])
    require(0 < count <= max_fuses, f"JEDEC fuse count out of range: {count}")
    bits, end = [0] * count, 0
    for r in records:
        if r.startswith("L"):
            head, _, data = r.partition(" ")
            require(bool(re.fullmatch(r"\d{1,7}", head[1:])), "invalid fuse address")
            data, at = re.sub(r"\s", "", data), int(head[1:])
            require(set(data) <= {"0", "1"} and end <= at and at + len(data) <= len(bits), "invalid fuse record")
            end = at + len(data)
            bits[at:end] = map(int, data)
    require([int(r[1:], 16) for r in records if re.fullmatch(r"C[0-9A-F]{4}", r)] == [checksum(bits)],
            "fuse checksum mismatch")
    note = [parts[2] for r in records if r.startswith("N DEVICE ") and len(parts := r.split()) >= 3]
    return bits, note[0] if note else None


class Image:
    """Evaluate a decoded image. Values are integers holding one bit for each test vector."""
    def __init__(self, dev, config, products, wired):
        self.dev, self.config, self.products, self.wired = dev, config, products, wired

    def input(self, fb, im, value, full):
        """One function block input."""
        source = self.config["im", fb, im]
        require(source != "NONE", "product uses an unrouted input")
        if source.startswith("FBK_MC"):
            return value(f"MC_{fb}_{source[6:]}")
        if source == "UIM":
            result = full
            require(self.wired[fb, im], "product uses an empty wired AND")
            for s, mc in self.wired[fb, im]:
                require(self.config["mc", s, mc, "UIM_OE_MUX"] == "VCC" and
                        not self.config["mc", s, mc, "UIM_OUT_INV"], "macrocell does not drive the interconnect")
                result &= value(f"MC_{s}_{mc}")
            return result
        if source.startswith("IOB_") and self.dev.ibuf:
            require(self.config[("ibuf", *map(int, source.split("_")[1:]))], "input buffer is off")
        return value(source)

    def product(self, fb, mc, pt, value, full):
        if not self.config["fb", fb, "ENABLE"]:
            return full
        result = full
        for im, positive in self.products[fb, mc, pt]:
            result &= self.input(fb, im, value, full) ^ (0 if positive else full)
        return result

    def network(self, name, value, full):
        """A global net: FCLK0-2, FSR or FOE0-3."""
        c = lambda key: self.config["global", key]
        pads = {"FCLK": self.dev.gclk, "FOE": self.dev.goe, "FSR": [self.dev.gsr]}[name.rstrip("0123")]
        pad = 0 if name == "FSR" else int(name[-1])
        invert = c("FSR_INV") if name == "FSR" else self.dev.old and c(f"{name}_INV")
        if name != "FSR" and self.dev.old:
            require(c(f"{name}_MUX") != "NONE", f"{name} is off")
            pad = int(c(f"{name}_MUX")[-1])
        elif name != "FSR":
            require(c(f"{name}_ENABLE"), f"{name} is off")
        require(pad < len(pads), f"{name} has no pad")
        return value("IOB_%d_%d" % pads[pad]) ^ (full if invert else 0)

    def allocated(self, fb, mc, kind, value, full):
        result = 0
        for pt in range(PTS):
            if self.config["mc", fb, mc, f"PT[{pt}].ALLOC"] == kind:
                result |= self.product(fb, mc, pt, value, full)
        return result

    def export(self, fb, mc, value, full, depth=0):
        require(depth < MCS, "product term export loop")
        result = self.allocated(fb, mc, "EXPORT", value, full)
        for step, way in ((-1, "UP"), (1, "DOWN")):
            peer = (mc + step) % MCS
            if self.config["mc", fb, mc, f"IMPORT_{way}_ALLOC"] != "EXPORT":
                continue
            if self.config["mc", fb, peer, "EXPORT_CHAIN_DIR"] != way:
                continue
            # The block-wide fuse opens the wrap from macrocell 17 to 0.
            if way == "UP" and peer == 0 and not self.config["fb", fb, "EXPORT_ENABLE"]:
                continue
            result |= self.export(fb, peer, value, full, depth + 1)
        return result

    def logic(self, fb, mc, value, full):
        """Output of the XOR gate and inverter."""
        c = lambda name: self.config["mc", fb, mc, name]
        result = self.allocated(fb, mc, "SUM", value, full)
        for step, way in ((-1, "UP"), (1, "DOWN")):
            if c(f"IMPORT_{way}_ALLOC") == "SUM":
                require(self.config["fb", fb, "EXPORT_ENABLE"], "import without export enable")
                result |= self.export(fb, (mc + step) % MCS, value, full)
        return result ^ self.special(fb, mc, 4, value, full) ^ (full if c("INV") else 0)

    def special(self, fb, mc, pt, value, full):
        if self.config["mc", fb, mc, f"PT[{pt}].ALLOC"] != "SPECIAL":
            return 0
        return self.product(fb, mc, pt, value, full)

    def controls(self, fb, mc, value, full):
        """Clock (rising), reset, set, clock enable and pad enable of one macrocell."""
        c = lambda name: self.config["mc", fb, mc, name]
        s = lambda pt: self.special(fb, mc, pt, value, full)
        inverted = lambda name: full if not self.dev.old and c(name) else 0
        ce = "NONE" if self.dev.old else c("CE_MUX")

        def pick(name, pt):
            if c(name) != "PT":
                return self.network(c(name), value, full)
            return 0 if ce == f"PT{pt}" else s(pt)

        def pad():
            way = c("IOB_OE_MUX") if self.dev.old else "OE_MUX"
            if way != "OE_MUX":
                return full if way == "VCC" else 0
            return pick("OE_MUX", 1) ^ inverted("OE_INV")

        require(not c("IOB_GND"), "programmed ground")
        return {
            "C": lambda: pick("CLK_MUX", 0) ^ inverted("CLK_INV"),
            "R": lambda: pick("RST_MUX", 2),
            "S": lambda: pick("SET_MUX", 3),
            "E": lambda: full if ce == "NONE" else s(int(ce[2])),
            "OE": pad,
        }


def patterns(count):
    """Truth-table columns of `count` variables, and the all-ones table."""
    size = 1 << count
    full, result = (1 << size) - 1, []
    for i in range(count):
        step = 1 << i
        pattern, span = ((1 << step) - 1) << step, 2 * step
        while span < size:
            pattern |= pattern << span
            span *= 2
        result.append(pattern)
    return result, full


class Netlist:
    """Yosys gate netlist with one-bit nets. A cut makes a gate its own macrocell."""
    def __init__(self, module):
        self.gates, self.regs, self.buffers = {}, {}, {}
        self.cuts = set()
        init = {}
        for net in module.get("netnames", {}).values():
            for bit, value in zip(net["bits"], reversed(net.get("attributes", {}).get("init", ""))):
                if value in "01":
                    require(init.setdefault(bit, value) == value, "conflicting register startup values")
        for cell in module["cells"].values():
            kind, wires = cell["type"], cell["connections"]
            require(all(len(w) == 1 for w in wires.values()), f"unmapped cell {kind}")
            wire = {k: w[0] for k, w in wires.items()}
            if kind in GATES:
                self.gates[wire["Y"]] = (kind, [wire[k] for k in "ABS" if k in wire])
            elif kind == "$_TBUF_":
                require(wire["Y"] not in self.buffers, "two tri-state drivers on one pin")
                self.buffers[wire["Y"]] = (wire["A"], wire["E"])
            elif kind in STORAGE:
                if re.fullmatch(r"\$_DFFE?_.P1P?_", kind):
                    # Yosys names the asynchronous pin R even when it loads a 1.
                    wire["S"] = wire.pop("R")
                self.regs[wire["Q"]] = dict(wire, falling=kind.split("_")[2][0] == "N",
                                            init=init.pop(wire["Q"], "0") == "1")
            else:
                raise ValueError(f"unsupported cell {kind}")
        require(not set(init) & set(self.gates), "startup value on combinational logic")

    def fold_enable(self, q):
        """Move a clock enable into the data. The XC9500 has none, others lose it to set and reset."""
        reg = self.regs[q]
        data = 1 + max(b for b in (*self.gates, *self.regs, *self.buffers, *(x for _, v in self.gates.values() for x in v),
                                   *(x for r in self.regs.values() for x in r.values())) if type(b) is int)
        self.gates[data] = ("$_MUX_", [q, reg["D"], reg.pop("E")])
        reg["D"] = data

    def cone(self, bit, root=False):
        """Support and gates in evaluation order, stopping at registers, pads and cuts."""
        support, order, done = set(), [], set()
        stack = [(bit, False)]
        while stack:
            b, ready = stack.pop()
            if ready:
                order.append(b)
            elif b not in done and not isinstance(b, str):
                done.add(b)
                if b in self.gates and (b not in self.cuts or (root and b == bit)):
                    stack.append((b, True))
                    stack.extend((x, False) for x in self.gates[b][1])
                else:
                    support.add(b)
            else:
                require(b not in ("x", "z"), "undefined logic value")
        return sorted(support), order

    def evaluate(self, bit, order, values, full):
        values = dict(values)
        values.update({"0": 0, "1": full})
        for b in order:
            kind, pins = self.gates[b]
            v = [values[p] for p in pins]
            values[b] = {"$_NOT_": lambda: v[0] ^ full, "$_AND_": lambda: v[0] & v[1],
                         "$_OR_": lambda: v[0] | v[1], "$_XOR_": lambda: v[0] ^ v[1],
                         "$_XNOR_": lambda: v[0] ^ v[1] ^ full, "$_NAND_": lambda: v[0] & v[1] ^ full,
                         "$_NOR_": lambda: (v[0] | v[1]) ^ full, "$_ANDNOT_": lambda: v[0] & (v[1] ^ full),
                         "$_ORNOT_": lambda: v[0] | (v[1] ^ full),
                         "$_MUX_": lambda: v[0] ^ ((v[0] ^ v[1]) & v[2])}[kind]()
        return values[bit]

    def table(self, bit, root=False):
        support, order = self.cone(bit, root)
        require(len(support) <= 20, "function has too many inputs")
        columns, full = patterns(len(support))
        return support, self.evaluate(bit, order, dict(zip(support, columns)), full)


@lru_cache(200000)
def best_form(count, truth, own=None):
    """(cost, toggle, xor variable, inverted, terms). Variables are numbered from 1."""
    columns, full = patterns(count)
    names = list(range(1, count + 1))
    choices = []

    def attempt(value, extra, toggle, other):
        try:
            inverted, terms = cover(value, names, full)
        except ValueError:
            return  # more than 256 terms in both polarities
        choices.append((len(terms) + extra, sum(map(len, terms)), toggle, other or 0, inverted, terms))

    attempt(truth, 0, False, None)
    if own:
        attempt(truth ^ columns[own - 1], 0, True, None)
    if not choices or min(choices)[0] > 2:
        for i, column in enumerate(columns):
            attempt(truth ^ column, 1, False, i + 1)
    if not choices:
        return None
    cost, _, toggle, other, inverted, terms = min(choices)
    return cost, toggle, other or None, inverted, terms


def choose_cuts(net, fixed, inputs, terms):
    """Split the netlist so that each function fits a macrocell."""
    net.cuts = set(fixed)
    ready, order = set(), []
    for start in net.gates:
        stack = [(start, False)]
        while stack:
            b, after = stack.pop()
            if after:
                order.append(b)
            elif b in net.gates and b not in ready:
                ready.add(b)
                stack.append((b, True))
                stack.extend((x, False) for x in net.gates[b][1])
    for gate in order:
        while True:
            support, _ = net.cone(gate, True)
            if len(support) <= 3:
                break
            if len(support) <= inputs:
                form = best_form(*(lambda s, t: (len(s), t))(*net.table(gate, True)))
                if form and form[0] <= terms:
                    break
            inner = [b for b in net.gates[gate][1] if b in net.gates and b not in net.cuts]
            if not inner:
                break
            net.cuts.add(max(inner, key=lambda b: (len(net.cone(b)[0]), len(net.cone(b)[1]))))


class Node:
    """One macrocell: `bit` is the net it drives, or None for an extra copy to a pin."""
    def __init__(self, name, bit, data, register=None):
        self.name, self.bit, self.data, self.register = name, bit, data, register
        self.pad = self.oe = None
        self.special = {}      # product term index: literals
        self.settings = {}
        self.globals = {}      # device settings this macrocell relies on
        self.terms = ()
        self.need = 0

    def signals(self):
        return {abs(x) for t in (*self.terms, *self.special.values()) for x in t}


def lone(net, bit):
    """The net, negative if inverted, that `bit` copies. None if it is any other function."""
    support, truth = net.table(bit)
    return {1: -support[0], 2: support[0]}.get(truth) if len(support) == 1 else None


def global_nets(dev, net, pads, ports):
    """Pads to route on global nets: {(kind, pad, inverted): (net name, device settings)}.

    XC9500XL and XV wire each net to one pad and invert at the macrocell. XC9500 picks one
    of two pads and one polarity for each net. The set/reset net has one polarity on both.
    """
    demand = {"FCLK": {}, "FOE": {}, "FSR": {}}

    def need(kind, bit, falling=False):
        x = lone(net, bit)
        if x and pads.get(abs(x)) in {"FCLK": dev.gclk, "FOE": dev.goe, "FSR": [dev.gsr]}[kind]:
            key = pads[abs(x)], (x < 0) ^ falling
            demand[kind][key] = demand[kind].get(key, 0) + 1

    for reg in net.regs.values():
        need("FCLK", reg["C"], reg["falling"])
        for key in "RS":
            need("FSR", reg.get(key, "0"))
    for _, bit in ports.values():
        need("FOE", net.buffers.get(bit, (bit, "1"))[1])
    result = {}
    if demand["FSR"]:
        pad, inverted = max(sorted(demand["FSR"]), key=demand["FSR"].get)
        result["FSR", pad, inverted] = "FSR", {"FSR_INV": inverted}
    for kind, specials in (("FCLK", dev.gclk), ("FOE", dev.goe)):
        wanted = sorted(demand[kind], key=lambda k: (-demand[kind][k], k))
        if not dev.old:
            for key in wanted:
                name = f"{kind}{specials.index(key[0])}"
                result[(kind, *key)] = name, {f"{name}_ENABLE": True}
            continue
        reach = []
        for i in range(len(specials)):
            f = dev.tiles["GLOBAL_BITS"]
            f = f.get(f"{kind}{i}_MUX") or f[f"{kind}{i}_MUX.{'LARGE' if len(specials) == 4 else 'SMALL'}"]
            reach.append({specials[int(v[-1])]: v for v in f["values"] if v != "NONE"})
        # Serve the most users, then use few nets, then prefer the pad that shares the net's number.
        best = max(product(*([None] + [k for k in wanted if k[0] in r] for r in reach)),
                   key=lambda c: sum(demand[kind][k] for k in set(c) - {None})
                   - sum(1 / 100 + (specials.index(k[0]) != i) / 10000 for i, k in enumerate(c) if k))
        for i, key in enumerate(best):
            if key:
                name = f"{kind}{i}"
                result[(kind, *key)] = name, {f"{name}_MUX": reach[i][key[0]], f"{name}_INV": key[1]}
    return result


def make_nodes(net, dev, pads, ports):
    """Macrocells needed by the outputs. Literals are signed net numbers."""
    nodes, queue, extra = {}, [], []

    def want(bit):
        if bit not in nodes and bit not in pads:
            require(bit in net.regs or bit in net.gates, "net without a driver")
            reg = net.regs.get(bit)
            nodes[bit] = Node(f"n{bit}", bit, reg["D"] if reg else bit, reg)
            queue.append(nodes[bit])
        return bit

    networks = global_nets(dev, net, pads, ports)

    def on_network(node, kind, setting, bit, falling=False):
        """Use a global net if one carries this control. Returns its inversion, or None."""
        x = lone(net, bit)
        inverted = x is not None and (x < 0) ^ falling
        found = networks.get((kind, pads.get(abs(x)), inverted)) if x else None
        if not found:
            return None
        node.settings[setting] = found[0]
        node.globals.update(found[1])
        return inverted

    def cube(bit, invert=False, negate=False):
        """One product for a control. Returns (literals, inverted); None literals mean constant 0."""
        support, truth = net.table(bit)
        columns, full = patterns(len(support))
        for flip in (False, True) if invert else (negate,):
            try:
                term = enable_term(truth ^ (full if flip else 0),
                                   {i + 1: c for i, c in enumerate(columns)}, full)
            except ValueError:
                continue
            if term != ():
                return term and tuple(support[abs(x) - 1] * (1 if x > 0 else -1) for x in term), flip
        require(support, "register control is stuck active")
        net.cuts.add(bit)
        return (-bit if negate else bit,), negate

    for port, (pad, bit) in ports.items():
        source, enable = net.buffers.get(bit, (bit, "1"))
        own = isinstance(source, int) and (source in net.cuts or source not in net.gates)
        if own and source not in pads and source not in nodes:
            node = nodes[want(source)]
        else:
            node = Node(f"pin {port}", None, source)
            extra.append(node)
            queue.append(node)
        node.pad, node.oe = pad, enable

    # Controls first: they may turn more gates into macrocells.
    done = 0
    while done < len(queue):
        node = queue[done]
        done += 1
        reg = node.register
        node.special, node.settings, node.globals = {}, {}, {}
        if reg:
            falling = on_network(node, "FCLK", "CLK_MUX", reg["C"], reg["falling"])
            if falling is None:
                # An XC9500 macrocell cannot invert its clock, so its product must have the right edge.
                clock, falling = cube(reg["C"], not dev.old, dev.old and reg["falling"])
                # dfflegalize turns a latch into a flip-flop with a constant clock.
                require(clock, "a latch or constant clock is not supported")
                node.settings["CLK_MUX"] = "PT"
                node.special[0] = clock
                falling ^= reg["falling"]
            if not dev.old:
                node.settings["CLK_INV"] = falling
            node.settings["REG_INIT"] = reg["init"]
            for key, pt, setting in (("R", 2, "RST_MUX"), ("S", 3, "SET_MUX")):
                if key in reg and on_network(node, "FSR", setting, reg[key]) is None:
                    term = cube(reg[key])[0]
                    if term:
                        node.special[pt] = term
            if reg.get("E", "1") != "1" and {2, 3} <= node.special.keys():
                net.fold_enable(node.bit)
                node.data = reg["D"]
            if reg.get("E", "1") != "1":
                term = cube(reg["E"])[0]
                pt = 3 if 2 in node.special else 2
                # A product row cannot be a constant 0, but a disabled special row is.
                if term:
                    node.special[pt] = term
                node.settings["CE_MUX"] = f"PT{pt}"
        if node.pad:
            support, truth = net.table(node.oe)
            inverted = on_network(node, "FOE", "OE_MUX", node.oe)
            if dev.old:
                node.settings["IOB_OE_MUX"] = "OE_MUX" if support else "VCC" if truth else "GND"
                if support and inverted is None:
                    node.special[1] = cube(node.oe)[0]
                    require(node.special[1], "pad enable is always off")
            else:
                if inverted is None:
                    term, inverted = cube(node.oe, True)
                    if term:
                        node.special[1] = term
                node.settings["OE_INV"] = inverted
        support, _ = net.table(node.data, root=reg is None and node.bit is not None)
        for bit in {*support, *(abs(x) for t in node.special.values() for x in t)}:
            want(bit)

    for node in queue:
        reg = node.register
        support, truth = net.table(node.data, root=reg is None and node.bit is not None)
        own = support.index(node.bit) + 1 if reg and node.bit in support else None
        form = best_form(len(support), truth, own)
        require(form, "logic exceeds the product term budget")
        _, toggle, other, inverted, terms = form
        name = lambda x: support[abs(x) - 1] * (1 if x > 0 else -1)
        node.terms = tuple(tuple(map(name, t)) for t in terms)
        node.settings.update(INV=inverted, REG_MODE="TFF" if toggle else "DFF",
                             OUT_MUX="FF" if reg else "COMB")
        if other:
            node.special[4] = (support[other - 1],)
        node.need = len(node.terms)
        for bit in node.signals():
            require(bit in nodes or bit in pads, "unplaced signal")
    require(len(queue) <= MCS * dev.blocks, f"needs {len(queue)} macrocells, {dev.name} has {MCS * dev.blocks}")
    return queue


def borrow(slots):
    """Lend product terms along chains of neighbours.

    {slot: {donor: (way, count)}}, nearest donor first on each side, or None. A donor that
    lends nothing itself still passes on the terms of the next one.
    """
    free = {s: PTS for s in range(MCS)}
    lack = {}
    for s, node in slots.items():
        spare = PTS - len(node.special) - node.need
        free[s] = max(spare, 0)
        if spare < 0:
            lack[s] = -spare
    todo, taken, result, budget = sorted(lack, key=lambda s: (-lack[s], s)), set(), {}, [2000]

    def reach(s, step):
        """Runs of usable donors on one side: [(slots, terms)], each ending in one with terms."""
        runs, run, total = [((), 0)], [], 0
        for n in range(1, MCS):
            d = (s + step * n) % MCS
            if d in taken or d in lack:
                break
            run.append(d)
            total += free[d]
            if free[d]:
                runs.append((tuple(run), total))
        return runs

    def solve(i):
        if i == len(todo):
            return True
        s = todo[i]
        choices = [(len(a) + len(b), a, b) for a, x in reach(s, -1) for b, y in reach(s, 1)
                   if x + y >= lack[s] and not set(a) & set(b)]
        for _, a, b in sorted(choices)[:8]:
            budget[0] -= 1
            if budget[0] < 0:
                return False
            taken.update(a + b)
            left, result[s] = lack[s], {}
            for way, run in (("UP", a), ("DOWN", b)):
                for d in run:
                    result[s][d] = way, min(left, free[d])
                    left -= result[s][d][1]
            if solve(i + 1):
                return True
            taken.difference_update(a + b)
        return False

    return result if solve(0) else None


def feedback(fb, name):
    """The multiplexer value that brings a macrocell of this block back directly. Only XC9500 has it."""
    return name.replace(f"MC_{fb}_", "FBK_MC") if name.startswith(f"MC_{fb}_") else None


def augment(source, reach, owner):
    """Give `source` a block input, moving others if needed. Nothing loses its input."""
    parent, frontier, found = {}, [source], None
    while frontier and found is None:
        s = frontier.pop(0)
        for i in reach[s]:
            if i not in parent:
                parent[i] = s
                if i not in owner:
                    found = i
                    break
                frontier.append(owner[i])
    if found is None:
        return False
    while found is not None:
        s = parent[found]
        previous = next((i for i, o in owner.items() if o == s), None)
        owner[found] = s
        found = previous
    return True


def route(dev, wanted, local=None):
    """Assign sources to block inputs by augmenting paths. {source: input}, or None.

    With a block number in `local`, as many of its own macrocells as possible get an input with fast feedback.
    """
    # Any XC9500 input can take any macrocell through the wired AND.
    reach = {s: [i for i, f in enumerate(dev.imux) if s in f["values"] or dev.old and s.startswith("MC_")]
             for s in wanted}
    order, owner = sorted(wanted, key=lambda s: (len(reach[s]), s)), {}
    if local is not None:
        near = [s for s in order if feedback(local, s)]
        if not all(augment(s, reach, owner) for s in order if s.startswith("IOB_")):
            return None
        everywhere = dict(reach)
        reach.update({s: [i for i in reach[s] if feedback(local, s) in dev.imux[i]["values"]] for s in near})
        slow = [s for s in near if not augment(s, reach, owner)]
        reach.update({s: everywhere[s] for s in slow})
        order = slow + [s for s in order if s not in near and not s.startswith("IOB_")]
    if not all(augment(s, reach, owner) for s in order):
        return None
    return {s: i for i, s in owner.items()}


def place(dev, nodes, pads, attempts=120):
    """Slots for all macrocells with legal borrowing and routing."""
    fixed = {n.pad: n for n in nodes if n.pad}
    rng = random.Random(1)
    signals = {id(n): n.signals() for n in nodes}
    for attempt in range(attempts):
        blocks = [dict() for _ in range(dev.blocks)]
        for (fb, mc), node in fixed.items():
            blocks[fb][mc] = node
        inside = [set().union(*(signals[id(n)] for n in b.values())) for b in blocks]
        load = [sum(n.need + len(n.special) for n in b.values()) for b in blocks]
        members = [[] for _ in blocks]
        buried = [n for n in nodes if not n.pad]
        rng.shuffle(buried)
        buried.sort(key=lambda n: -len(signals[id(n)]) // (1 + attempt % 4))
        for node in buried:
            size, best = node.need + len(node.special), []
            for fb, block in enumerate(blocks):
                grown = inside[fb] | signals[id(node)]
                if (len(block) + len(members[fb]) < MCS and load[fb] + size <= MCS * PTS
                        and len(grown) <= dev.inputs - attempt % 5):
                    best.append((len(grown) - len(inside[fb]) + attempt % 3 * load[fb] / 30, rng.random(), fb))
            if not best:
                break
            fb = min(best)[2]
            members[fb].append(node)
            inside[fb] |= signals[id(node)]
            load[fb] += size
        else:
            sharing = []
            for fb, block in enumerate(blocks):
                for _ in range(40):
                    trial, room = dict(block), [s for s in range(MCS) if s not in block]
                    rng.shuffle(room)
                    trial.update(zip(room, members[fb]))
                    shared = borrow(trial)
                    if shared is not None:
                        break
                else:
                    break
                blocks[fb] = trial
                sharing.append(shared)
            if len(sharing) < dev.blocks:
                continue
            source = {bit: "IOB_%d_%d" % pad for bit, pad in pads.items()}
            for fb, block in enumerate(blocks):
                source.update({n.bit: f"MC_{fb}_{mc}" for mc, n in block.items() if n.bit is not None})
            routes = [route(dev, {source[b] for b in block}) for block in inside]
            if None not in routes:
                return blocks, sharing, routes, source
    return None


def assemble(dev, blocks, sharing, routes, source, local=False):
    """The settings of an image. `local` uses fast feedback wherever the routing allows it."""
    config, products, wired = {}, {}, {}
    if dev.family == "XC9500XV":
        config["global", "DONE"] = True  # without it every output stays off
    for fb, block in enumerate(blocks):
        # ISE also sets this in every block: it only affects the blank device.
        config["fb", fb, "PULLUP_DISABLE"] = True
        config["fb", fb, "ENABLE"] = bool(block)
        config["fb", fb, "EXPORT_ENABLE"] = bool(sharing[fb])
        for name, im in routes[fb].items():
            if local and feedback(fb, name) in dev.imux[im]["values"]:
                config["im", fb, im] = feedback(fb, name)
                continue
            if dev.old and name.startswith("MC_"):
                config["im", fb, im] = "UIM"
                wired[fb, im] = {tuple(map(int, name.split("_")[1:]))}
                config["mc", *map(int, name.split("_")[1:]), "UIM_OE_MUX"] = "VCC"
                continue
            config["im", fb, im] = name
            if dev.ibuf:
                config["ibuf", *map(int, name.split("_")[1:])] = True
        used = {(mc, pt) for mc, n in block.items() for pt in n.special}
        if dev.old and block:
            # An erased row holds every input. ISE clears the unused rows of a used block.
            products.update({(fb, mc, pt): set() for mc in range(MCS) for pt in range(PTS)})

        def row(mc, pt, kind, term):
            products[fb, mc, pt] = {(routes[fb][source[abs(x)]], x > 0) for x in term}
            config["mc", fb, mc, f"PT[{pt}].ALLOC"] = kind
            config["mc", fb, mc, f"PT[{pt}].HP"] = True

        def spare(mc):
            pt = next(p for p in range(PTS) if (mc, p) not in used)
            used.add((mc, pt))
            return pt

        rest = {}
        for mc, node in block.items():
            for pt, term in node.special.items():
                row(mc, pt, "SPECIAL", term)
            own = PTS - len(node.special)
            for term in node.terms[:own]:
                row(mc, spare(mc), "SUM", term)
            rest[mc] = list(node.terms[own:])
            for name, value in node.settings.items():
                config["mc", fb, mc, name] = value
            for name, value in node.globals.items():
                require(config.setdefault(("global", name), value) == value, "global net conflict")
            config["mc", fb, mc, "SUM_HP"] = True
            if node.pad:
                config["mc", fb, mc, "IOB_SLEW"] = "FAST"
        for mc, donors in sharing[fb].items():
            nearer = {"UP": mc, "DOWN": mc}
            for donor, (way, count) in donors.items():
                config["mc", fb, donor, "EXPORT_CHAIN_DIR"] = way
                config["mc", fb, donor, "SUM_HP"] = True
                config["mc", fb, nearer[way], f"IMPORT_{way}_ALLOC"] = "SUM" if nearer[way] == mc else "EXPORT"
                nearer[way] = donor
                for _ in range(count):
                    row(donor, spare(donor), "EXPORT", rest[mc].pop())
        require(not any(rest.values()), "product terms left over")
    return config, products, wired


def verify(dev, bits, net, pads, ports, source):
    """Prove the image equal to the netlist, one macrocell function at a time.

    Every function is compared for all values of its inputs. Inputs are pads,
    registers and macrocells whose own function is proved in the same way, and
    the netlist has no combinational loop, so the whole image is equal.
    """
    config, products, wired = decode(dev, bits)
    image = Image(dev, config, products, wired)
    require(not any(v for k, v in config.items() if "_PROT" in str(k[-1])), "protection is set")
    require(config.get(("global", "TERM_MODE"), "KEEPER") == "KEEPER", "wrong global mode")
    require(config.get(("global", "DONE"), True), "DONE is not set")
    names = {name: bit for bit, name in source.items()}
    require(len(names) == len(source), "two signals share a macrocell")
    total = 0

    def same(bit, actual, root=False, falling=False, toggle=None):
        nonlocal total
        support, order = net.cone(bit, root)
        inputs = sorted({*support, *([toggle] if toggle else [])})
        # Physical inputs outside the expected support are extra variables, never ignored.
        while True:
            columns, full = patterns(len(inputs))
            values = dict(zip(inputs, columns))
            missing = []

            def value(name):
                require(name in names, f"unexpected source {name}")
                if names[name] not in values:
                    missing.append(names[name])
                    return 0
                return values[names[name]]

            got = actual(value, full)
            if not missing:
                break
            inputs = sorted({*inputs, *missing})
            require(len(inputs) <= 20, "function has too many inputs")
        want = net.evaluate(bit, order, values, full) ^ (full if falling else 0)
        if toggle:
            want ^= values[toggle]
        require(got == want, f"image differs from the netlist at net {bit}")
        total += 1 << len(inputs)

    outputs = {pad: net.buffers.get(bit, (bit, "1")) for pad, bit in ports.values()}
    for fb in range(dev.blocks):
        for mc in range(MCS):
            bit, pad = names.get(f"MC_{fb}_{mc}"), outputs.get((fb, mc))
            at = lambda key: lambda v, full: image.controls(fb, mc, v, full)[key]()
            same(pad[1] if pad else "0", at("OE"))
            data = lambda v, full: image.logic(fb, mc, v, full)
            get = lambda name: config["mc", fb, mc, name]
            if bit is None:
                if pad:
                    require(get("OUT_MUX") == "COMB", "registered copy")
                    same(pad[0], data)
                continue
            require(pad is None or pad[0] == bit, "pin has the wrong driver")
            reg = net.regs.get(bit)
            require((get("OUT_MUX") == "FF") == bool(reg), "wrong output mode")
            if not reg:
                same(bit, data, root=True)
                continue
            require(get("REG_INIT") == reg["init"], "wrong startup value")
            same(reg["C"], at("C"), falling=reg["falling"])
            same(reg.get("R", "0"), at("R"))
            same(reg.get("S", "0"), at("S"))
            same(reg.get("E", "1"), at("E"))
            same(reg["D"], data, toggle=bit if get("REG_MODE") == "TFF" else None)
    placed = {bit for bit in source if bit not in pads}
    require(net.cuts & net.gates.keys() >= placed & net.gates.keys(), "shared gate is not a cut")
    return total


def read_pins(text, dev):
    pins = {}
    for n, line in enumerate(text.splitlines(), 1):
        line = line.partition("#")[0].strip()
        if not line:
            continue
        m = re.fullmatch(rf"set_io\s+({ID}(?:\[\d+\])?)\s+([A-Za-z]{{0,2}}\d{{1,3}})", line)
        require(m, f"line {n}: expected set_io PORT PIN")
        pin = m[2].upper()
        pin = "P" + pin if pin.isdigit() else pin
        require(pin in dev.bond, f"line {n}: {dev.package} has no pin {m[2]}")
        require(pin in dev.pads, f"line {n}: pin {m[2]} is {dev.bond[pin]}, not an I/O")
        require(m[1] not in pins and pin not in pins.values(), f"line {n}: duplicate pin or port")
        pins[m[1]] = pin
    return pins


def synthesize(args, dev):
    require(re.fullmatch(ID, args.top), "invalid top")
    args.out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        commands = []
        for n, file in enumerate(args.source):
            ext = file.suffix.lower()
            require(ext in (".v", ".sv"), "expected standalone Verilog or SystemVerilog")
            (Path(tmp) / f"s{n}{ext}").write_bytes(file.read_bytes())
            commands.append("read_verilog " + ("-sv " if ext == ".sv" else "") + f"s{n}{ext}")
        # The XC9500 register has no clock enable, so Yosys moves it into the data.
        cells = " ".join(f"-cell {k} 01" for k in STORAGE if not (dev.old and "E_" in k))
        commands = open_tristate.resolve(args.yosys, tmp, commands, args.top)
        commands += [f"hierarchy -check -top {args.top}", "proc", "flatten", "write_json early.json", "tribuf",
                     # Before optimisation, which would turn an undriven net into a constant.
                     "opt_clean", "check -assert", f"synth -top {args.top} -flatten -noabc", "opt -full", f"dfflegalize {cells}", "techmap",
                     # Not "opt": it would infer synchronous resets again.
                     "opt_expr -full", "opt_merge", "opt_clean", "check -assert", "setundef -zero", "opt_clean",
                     "write_json mapped.json"]
        with (args.out / "yosys.log").open("wb") as log:
            code = subprocess.run([args.yosys, "-Q", "-T", "-p", "; ".join(commands)],
                                  stdout=log, stderr=subprocess.STDOUT, timeout=90, cwd=tmp).returncode
        if code:
            text = (args.out / "yosys.log").read_text(errors="replace")
            found = re.findall(r"^(?:.*: )?ERROR: .*$|^Warning: (?:Wire|found logic loop).*$", text, re.M)
            raise ValueError("synthesis failed: " + " ".join(found[-3:] or [f"exit {code}, see yosys.log"]))
        check_drivers(tmp, args.top)
        return open_tristate.echo(open_tristate.clean(json.loads((Path(tmp) / "mapped.json").read_bytes())["modules"][args.top]))


def assign(module, net, pins, dev):
    """Pads by input net, and output ports as {name: (pad, net)}."""
    pads, ports, count = {}, {}, 0
    for name, port in module["ports"].items():
        for j, bit in enumerate(port["bits"]):
            index = port.get("offset", 0) + (len(port["bits"]) - 1 - j if port.get("upto") else j)
            key = name if len(port["bits"]) == 1 and "offset" not in port else f"{name}[{index}]"
            require(key in pins, f"missing pin for {key}")
            pad, count = dev.pads[pins[key]], count + 1
            way = port["direction"]
            if way != "input":
                require(way == "output" or bit in net.buffers, f"inout {key} has no tri-state driver")
                ports[key] = pad, bit
            if way == "input" or bit in net.buffers:
                require(isinstance(bit, int) and bit not in pads, f"{key} shares its net with another port")
                pads[bit] = pad
    require(count == len(pins), "pin assignment for a port that does not exist")
    require(ports, "design has no outputs")
    require(set(net.buffers) <= set(pads), "internal tri-state buffer")
    return pads, ports


def complete(dev, image, encode, decode):
    """An assembled image with the value of every setting nobody asked for, as decode() would return it."""
    if not dev.defaults:
        dev.defaults = decode(dev, encode(dev, {}, {}, {}))
    return [{**blank, **chosen} for blank, chosen in zip(dev.defaults, image)]


def fits(net, dev, pads, ports, sizes, make, weight, place):
    """Try several function sizes. Yields each fit that places and routes, by group and then by macrocells.

    `sizes` holds the usual groups. Two more follow, for a design that does not fit or that has slow paths:
    wider functions, and pin functions repeated inside the functions that use them.
    """
    shared = {b for b in (net.buffers.get(b, (b,))[0] for _, b in ports.values()) if b in net.gates}
    reason, failed = None, []
    tried, fitted = [], False
    for fixed, group in (*((shared, g) for g in sizes), (shared, ((20, 12), (20, 40))),
                         (set(), ((16, 12), (16, 24), (20, 40)))):
        trials = []
        for inputs, terms in group:
            choose_cuts(net, fixed, inputs, terms)
            if net.cuts in tried:
                continue
            tried.append(set(net.cuts))
            try:
                nodes = make(net, dev, pads, ports)
            except ValueError as exc:
                reason = reason or exc
                continue
            trials.append((len(nodes), sum(map(weight, nodes)), len(trials), nodes, set(net.cuts)))
        for _, _, _, nodes, cuts in sorted(trials, key=lambda t: t[:3]):
            why = ValueError(f"cannot place and route {len(nodes)} macrocells with these pins")
            try:
                placed = place(dev, nodes, pads)
            except ValueError as exc:
                placed, why = None, exc
            if placed:
                net.cuts, fitted = cuts, True
                yield nodes, placed
            else:
                failed.append((len(nodes), len(failed), why))
    if not fitted:
        raise min(failed)[2] if failed else reason  # of the smallest attempt


def fit(net, dev, pads, ports, analyse):
    """The fastest fit, or the first of equally fast ones. (nodes, placement, settings)"""
    best = None
    # Large functions need long chains, so they come last.
    sizes = ((16, 5), (14, 8), (12, 4), (16, 12), (10, 3), (8, 2)), ((16, 24), (12, 40))
    for nodes, placed in fits(net, dev, pads, ports, sizes, make_nodes, lambda n: n.need, place):
        cuts, (blocks, sharing, routes, source) = net.cuts, placed
        choices = [(False, routes)]
        if dev.old:
            near = [route(dev, set(r), fb) for fb, r in enumerate(routes)]
            choices += [(True, near)] if None not in near else []
        for local, routes in choices:
            image = assemble(dev, blocks, sharing, routes, source, local)
            result = analyse(complete(dev, image, encode, decode), source)
            if best is None or open_cpld_timing.faster(result, best[0]):
                best = result, nodes, (blocks, sharing, routes, source), image, cuts
        if not open_cpld_timing.improvable(best[0]):
            break
    net.cuts = best[4]
    return best[1:4]


def timing(dev, image, module, pads, ports, source, target=None):
    """Static timing of a decoded image, with the user's names for pads and macrocells."""
    delays, info, note = open_cpld_timing.grade(dev.name, dev.speed)
    nets = open_cpld_timing.net_names(module)
    outputs = {pad: port for port, (pad, _) in ports.items()}
    names = {("pad", pad): nets[bit] for bit, pad in pads.items()}
    cells = {tuple(map(int, name.split("_")[1:])): bit for bit, name in source.items() if name.startswith("MC_")}
    names.update({("mc", at): nets.get(bit) or "FB%d_%d" % (at[0] + 1, at[1] + 1) for at, bit in cells.items()})
    names.update({("mc", pad): port for pad, port in outputs.items() if pad not in cells})
    names["cells"] = {*cells, *outputs}
    return open_cpld_timing.analyse(
        open_cpld_timing.xc9500(dev, *image, names, outputs, delays), info, note, target=target)


def build(args):
    dev = Device(args.device)
    pins = read_pins(args.pcf.read_text(encoding="utf-8-sig"), dev)
    module = synthesize(args, dev)
    net = Netlist(module)
    pads, ports = assign(module, net, pins, dev)
    nodes, (blocks, sharing, routes, source), image = fit(
        net, dev, pads, ports, lambda image, source: timing(dev, image, module, pads, ports, source))
    bits = encode(dev, *image)
    raw = write_jedec(dev, bits)
    decoded, note = read_jedec(raw)
    require(decoded == bits and note == dev.part, "JEDEC round trip failed")
    combinations = verify(dev, decoded, net, pads, ports, source)
    speed, analysis = timing(dev, decode(dev, decoded), module, pads, ports, source, getattr(args, "mhz", None))
    where = {id(n): f"FB{fb + 1}_{mc + 1}" for fb, b in enumerate(blocks) for mc, n in b.items()}
    db = database()
    networks = sorted({v for n in nodes for k, v in n.settings.items()
                       if k in ("CLK_MUX", "RST_MUX", "SET_MUX", "OE_MUX") and v != "PT"})
    report = dict(part=dev.part, family=dev.family, device=dev.name, package=dev.package,
                  sha256=hashlib.sha256(raw).hexdigest(), fuses=len(bits), combinations=combinations,
                  pins=pins, macrocells=len(nodes), registers=sum(bool(n.register) for n in nodes),
                  product_terms=sum(n.need + len(n.special) for n in nodes),
                  borrowed_terms=sum(n for s in sharing for d in s.values() for _, n in d.values()),
                  block_inputs=[len(r) for r in routes], global_nets=networks,
                  outputs={port: where[id(n)] for port, (pad, _) in ports.items() for n in nodes if n.pad == pad},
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
        family = re.match(r"X[CA]95\d+(XL|XV)?", " ".join(sys.argv[sys.argv.index("--device") + 1:][:1]).upper())
        sys.exit(f"XC9500{family and family[1] or ''}: {exc}")
