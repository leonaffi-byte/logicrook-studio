#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Verilog to Xilinx CoolRunner-II (XC2C, XA2C) JEDEC. Python and Yosys only.

The fuse order, input multiplexers and package pins come from Project Combine
(0BSD), imported by open_xc2c_tables.py. The codec, block routing and synthesis
are shared with open_xpla.py. open_cpld_timing.py estimates the timing.
"""
import argparse
from collections import Counter
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_cpld_timing
import open_pld
import open_xpla
from open_gal import ID, enable_term, require
from open_pld import assign, best_form, lone, patterns, read_jedec
from open_xpla import IMS, MCS, OFF, ON, Prover, decode, encode, routes_register, write_jedec

DATABASE = Path(__file__).resolve().parents[1] / "lib/open_xc2c.json.gz"
PRIMITIVES = DATABASE.with_name("open_xc2c_prims.v")
PTS = 56
# The block-wide product term of each control, and each macrocell's own one (plus 3 for every macrocell).
SHARED = {"CLK": 4, "RST": 5, "SET": 6, "OE": 7}
OWN = {"CLK": 10, "RST": 8, "SET": 8, "OE": 9}
VOLTAGE = {"LVCMOS15": "LOW", "LVCMOS18": "LOW", "LVCMOS25": "HIGH", "LVCMOS33": "HIGH", "LVTTL": "HIGH"}
VCCO = {"LVCMOS15": "1.5V", "LVCMOS18": "1.8V", "LVCMOS25": "2.5V", "LVCMOS33": "3.3V", "LVTTL": "3.3V"}
OPTIONS = {"io_std": tuple(VOLTAGE), "pullup": ("yes", "no"), "keeper": ("yes", "no"), "schmitt": ("yes", "no"),
           "slew": ("fast", "slow")}


@lru_cache(None)
def database():
    return json.loads(gzip.decompress(DATABASE.read_bytes()))


class Device(open_xpla.Device):
    pts, fbns, fb_order, slots = PTS, 0, [], list(range(MCS))

    def __init__(self, code):
        db = database()
        m = re.fullmatch(r"(X[CA]2C\d+A?)-(\d+)-([A-Z]+\d+)", code.upper())
        require(m and m[1] in db["devices"], "choose a CoolRunner-II part with grade and package, such as XC2C64A-7-VQ44")
        entry = db["devices"][m[1]]
        require(m[3] in entry["packages"], f"{m[1]} has no {m[3]} package")
        require(int(m[2]) in entry["speeds"], f"{m[1]} has no -{m[2]} speed grade")
        self.part, self.name, self.speed, self.package = m[0], m[1], m[2], m[3]
        chip = db["chips"][entry["chip"]]
        self.blocks, self.width, self.imux = chip["blocks"], chip["width"], db["imux"][chip["imux"]]
        self.banks, self.large = chip["banks"], chip["tiles"] == "large"
        self.tiles, self.globals = {"MC": db["tiles"][chip["tiles"]], "FB": {}}, chip["globals"]
        self.orders, self.global_order = db["orders"], chip["order"]
        self.special = {k: tuple(map(int, v.split("_"))) for k, v in chip["special"].items()}
        self.starts = [0]
        for fb in range(self.blocks):
            self.starts.append(self.starts[-1] + IMS * self.width + PTS * (2 * IMS + MCS)
                               + sum(len(self.order(fb, mc)) for mc in range(MCS)))
        self.count = self.starts[-1] + len(self.global_order)
        self.layout = self.decoded = self.defaults = None  # filled on first use
        self.bond = db["bonds"][entry["packages"][m[3]]]
        self.pads = {}
        for pin, use in self.bond.items():
            if use.startswith("IOB_"):
                self.pads[pin] = tuple(map(int, use[4:].split("_")))
            elif use == "IPAD0":
                self.pads[pin] = ("IPAD0",)

    def buffered(self, fb, mc):
        """Not every macrocell of a large device has a pad."""
        return f"{fb}_{mc}" in self.banks

    def order(self, fb, mc):
        return self.orders["small" if not self.large else "large_iob" if self.buffered(fb, mc) else "large_buried"]

    @staticmethod
    def pad_source(pad):
        return pad[0] if pad[0] == "IPAD0" else "IOB_%d_%d" % pad

    @staticmethod
    def blank(key):
        """The value of a setting nobody asked for. ISE fills unused macrocells the same way."""
        if key[0] == "im":
            return "VCC"
        return {"CLK_MUX": "FCLK0", "RST_MUX": "GND", "SET_MUX": "GND", "REG_MODE": "DFF", "REG_INIT": True,
                "REG_D_MUX": "XOR", "XOR_MUX": "GND", "MC_ZIA_MUX": "NONE", "IOB_ZIA_MUX": "NONE", "MC_IOB_MUX": "XOR",
                "OE_MUX": "GND", "IBUF_MODE": "SCHMITT", "IPAD0_IBUF_MODE": "SCHMITT", "IOB_SLEW": "FAST",
                "IOB_TERM_ENABLE": True, "IPAD0_TERM_ENABLE": True, "TERM_MODE": "PULLUP", "FSR_INV": True,
                "CLKDIV_DIV": "16"}.get(key[-1], "NONE" if key[-1].startswith("FOE") else
                                        "LOW" if key[-1].endswith("BUF_VOLT") else False)


class Image(open_xpla.Image):
    """Evaluates a decoded image. PAD_a_b is a pad read straight from its pin, by a global net."""
    def __init__(self, *args):
        super().__init__(*args)
        self.nets = set()  # global nets read so far

    def logic(self, fb, mc, value, full):
        """Output of the XOR gate."""
        total, mode = 0, self.config["mc", fb, mc, "XOR_MUX"]
        for pt in self.sums[fb, mc]:
            total |= self.product(fb, pt, value, full)
        if mode.startswith("PT"):
            total ^= self.product(fb, 10 + 3 * mc, value, full)
        return total ^ (full if mode in ("VCC", "PT_INV") else 0)

    def control(self, fb, mc, kind, value, full):
        name, c = self.config["mc", fb, mc, f"{kind}_MUX"], lambda key: self.config["global", key]
        invert = kind == "CLK" and self.config["mc", fb, mc, "CLK_INV"]
        if name[0] == "F":
            self.nets.add(name)
        if name in ("GND", "VCC"):
            result = full if name == "VCC" else 0
        elif name == "PT":
            result = self.product(fb, OWN[kind] + 3 * mc, value, full)
        elif name.startswith("CT"):
            result = self.product(fb, int(name[2]), value, full)
        elif name.startswith("FCLK"):
            require(c(f"{name}_ENABLE"), f"{name} is off")
            divided = name == "FCLK2" and self.dev.large and c("CLKDIV_ENABLE")
            result = value("CLKDIV" if divided else "PAD_%d_%d" % self.dev.special["GCLK" + name[4]])
        elif name == "FSR":
            require(c("FSR_ENABLE"), "the global set/reset is off")
            result, invert = value("PAD_%d_%d" % self.dev.special["GSR"]), c("FSR_INV")
        elif name.startswith("FOE"):
            way = c(f"{name}_MUX")
            require(way.startswith("IBUF"), f"{name} has no pad")
            result, invert = value("PAD_%d_%d" % self.dev.special["GOE" + name[3]]), way == "IBUF_INV"
        else:
            raise ValueError(f"unexpected output mode {name}")
        return result ^ (full if invert else 0)


class Netlist(open_xpla.Netlist):
    """CoolRunner-II registers can start at 1. Dual-edge registers and the clock divider are primitives."""
    startup = True

    def __init__(self, module):
        self.dividers = {}  # divided clock: (ratio, input, reset)
        super().__init__(module)

    def primitive(self, kind, wire, cell):
        if re.fullmatch(r"FDDC?P?E?", kind):
            init = cell.get("parameters", {}).get("INIT", "0")
            require(set(str(init)) <= {"0", "1"}, f"undefined INIT on {kind}")
            reg = dict(C=wire["C"], D=wire["D"], Q=wire["Q"], falling=False, latch=False, ddr=True, init=str(init)[-1])
            for key, pin in (("R", "CLR"), ("S", "PRE"), ("E", "CE")):
                if pin in wire:
                    reg[key] = wire[pin]
            self.regs[wire["Q"]] = reg
        elif m := re.fullmatch(r"CLK_DIV(\d+)R?", kind):
            require(not self.dividers, "the chip has one clock divider")
            self.dividers[wire["CLKDV"]] = m[1], wire["CLKIN"], wire.get("CDRST")
        else:
            super().primitive(kind, wire, cell)


class Node(open_xpla.Node):
    """One macrocell. `own` is the use of its private product term at the XOR gate: ("XOR" or "CE", product)."""
    def __init__(self, *args):
        super().__init__(*args)
        self.nets, self.own, self.inverted = {}, None, False

    def finish(self):
        self.controls = {k: v for k, v in self.controls.items() if v not in (OFF, ON)}
        self.cubes = {*self.controls.values(), *self.terms, *([self.own[1]] if self.own else [])}
        self.signals = {abs(x) for c in self.cubes for x in c}


def global_nets(dev, net, pads, ports):
    """Pads to route on the global nets: {(kind, pad, inverted): name}.

    Every clock pad has a net of its own, with the edge chosen in each macrocell. The set/reset
    net and each output enable net have one polarity, so the one with the most users wins.
    """
    demand = {}

    def need(kind, bit, names):
        x = lone(net, bit)
        pad = pads.get(abs(x)) if x else None
        name = next((n for n in names if pad and dev.special[n] == pad), None)
        if name:
            demand.setdefault((kind, name), Counter())[x < 0] += 1

    for reg in net.regs.values():
        for key in "RS":
            need("FSR", reg.get(key, "0"), ["GSR"])
    for _, bit in ports.values():
        need("FOE", net.buffers.get(bit, (bit, "1"))[1], [f"GOE{i}" for i in range(4)])
    found = {}
    for (kind, name), users in demand.items():
        inverted = max(sorted(users), key=users.get)
        found[kind, dev.special[name], inverted] = "FSR" if kind == "FSR" else "FOE" + name[3]
    return found


def make_nodes(net, dev, pads, ports, direct=False):
    """Macrocells needed by the outputs. A cube is a sorted tuple of signed net numbers.

    With `direct`, a register that loads an input pin sits at that pin and skips the logic array.
    """
    nodes, queue = {}, []
    outputs, networks = {pad for pad, _ in ports.values()}, global_nets(dev, net, pads, ports)
    clocks = {dev.special[f"GCLK{i}"]: i for i in range(3)}
    taken = set(outputs)

    def want(bit):
        if bit not in nodes and bit not in pads:
            require(bit not in net.dividers, "a divided clock can only drive register clocks")
            require(bit in net.regs or bit in net.gates, "net without a driver")
            reg = net.regs.get(bit)
            nodes[bit] = Node(f"n{bit}", bit, reg["D"] if reg else bit, reg)
            queue.append(nodes[bit])
        return bit

    def cube(bit, invert=False):
        """A control as (product, inverted). The product None is constant 0."""
        support, truth = net.table(bit)
        columns, full = patterns(len(support))
        for flip in (False, True)[:1 + invert]:
            try:
                term = enable_term(truth ^ (full if flip else 0), {i + 1: c for i, c in enumerate(columns)}, full)
            except ValueError:
                continue
            if term is None:
                return None, flip
            if term != ():
                return tuple(sorted(support[abs(x) - 1] * (1 if x > 0 else -1) for x in term)), flip
        if not support:
            return ON
        net.cuts.add(bit)
        return (bit,), False

    def control(node, kind, bit):
        x = lone(net, bit)
        name = networks.get(("FOE" if kind == "OE" else "FSR", pads.get(abs(x)), x < 0)) if x else None
        if name:
            node.nets[kind] = name
            return
        term = cube(bit)
        node.controls[kind] = term if term in (OFF, ON) else term[0]

    def form(bit, own, root=False):
        support, truth = net.table(bit, root)
        found = best_form(len(support), truth, support.index(own) + 1 if own in support else None)
        require(found, "logic exceeds the product term budget")
        return support, found

    for port, (pad, bit) in ports.items():
        require(pad[0] != "IPAD0", f"{port} is an output on an input-only pin")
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
            x = lone(net, reg["C"])
            if x and abs(x) in net.dividers:
                node.nets["CLK"], falling = "FCLK2", x < 0
            elif x and pads.get(abs(x)) in clocks:
                index = clocks[pads[abs(x)]]
                require(index != 2 or not net.dividers, "the clock divider takes the net of the third clock pin")
                node.nets["CLK"], falling = f"FCLK{index}", x < 0
            else:
                term, falling = cube(reg["C"], True)
                require(term, "a constant clock or latch gate is not supported")
                node.controls["CLK"] = term
            node.clock_inv = False if reg.get("ddr") else falling ^ reg["falling"]
            for key, pin in (("RST", "R"), ("SET", "S")):
                control(node, key, reg.get(pin, "0"))
                require(node.controls.get(key) != ON, "register reset or set is stuck active")
            if reg["latch"]:
                node.mode = "LATCH"
            elif reg.get("E", "1") != "1":
                # The enable takes the macrocell's own product term, or one or more in the sum.
                try:
                    plain, (support, merged) = form(reg["D"], None)[1], form(net.merge(reg), reg["Q"])
                    fold = merged[0] <= plain[0] + (reg["Q"] in net.cone(reg["D"])[0])
                except ValueError:
                    fold = False
                enable = None if fold else cube(reg["E"])
                if fold or enable == OFF:
                    node.data = net.merge(reg)
                elif enable != ON:
                    node.mode, node.own = "DFFCE", ("CE", enable[0])
            pad = pads.get(node.data)
            if direct and pad and len(pad) == 2 and pad not in taken and not node.pad:
                taken.add(pad)
                node.pad, node.direct = pad, True
        if node.oe is not None:
            control(node, "OE", node.oe)
        support, _ = net.table(node.data, root=reg is None and node.bit is not None)
        bits.update(() if node.direct else support, *(c for c in node.controls.values() if c not in (OFF, ON)),
                    node.own[1] if node.own else ())
        for bit in bits:
            want(abs(bit))

    for node in queue:
        reg = node.register
        node.drive = node.controls.get("OE")
        if not node.direct:
            own = reg["Q"] if reg and node.mode == "DFF" else None
            support, found = form(node.data, own, reg is None and node.bit is not None)
            if node.own and found[2]:
                # The enable has the way to the XOR gate, so the sum has to do without it.
                columns, full = patterns(len(support))
                inverted, terms = open_pld.cover(net.table(node.data)[1], list(range(1, len(support) + 1)), full)
                found = len(terms), False, None, inverted, terms
            _, toggle, other, node.inverted, terms = found
            name = lambda x: support[abs(x) - 1] * (1 if x > 0 else -1)
            node.terms = tuple(tuple(sorted(map(name, t))) for t in terms)
            if toggle:
                node.mode = "TFF"
            if other:
                node.own = "XOR", (support[other - 1],)
        node.finish()
        for bit in node.signals:
            require(bit in nodes or bit in pads, "unplaced signal")
    require(len(queue) <= MCS * dev.blocks, f"needs {len(queue)} macrocells, {dev.name} has {MCS * dev.blocks}")
    return queue


Node.direct, Node.drive = False, None


def shared_terms(nodes):
    """(product rows needed, {control: product on the block-wide term}), or None if the block cannot hold the nodes."""
    users = {kind: Counter(n.controls[kind] for n in nodes if kind in n.controls) for kind in SHARED}
    # A macrocell whose own term is busy needs the block-wide clock.
    forced = {n.controls["CLK"] for n in nodes if n.own and "CLK" in n.controls}
    if len(forced) > 1:
        return None
    first = lambda kind: sorted(users[kind], key=lambda t: (-users[kind][t], t)) or [None]
    chosen = {"CLK": forced.pop() if forced else first("CLK")[0], "OE": first("OE")[0]}
    # Reset and set have one private term between them.
    both = {(n.controls["RST"], n.controls["SET"]) for n in nodes if "RST" in n.controls and "SET" in n.controls}
    pairs = [(users["RST"][r] + users["SET"][s], -i, -j, r, s) for i, r in enumerate(first("RST"))
             for j, s in enumerate(first("SET")) if all(r == a or s == b for a, b in both)]
    if not pairs:
        return None
    chosen["RST"], chosen["SET"] = max(pairs, key=lambda p: p[:3])[3:]
    special = {t for t in chosen.values() if t}
    count = sum(t is not None for t in chosen.values())
    for n in nodes:
        for kind, term in n.controls.items():
            if term != chosen[kind]:
                special.add(term)
                count += 1
        if n.own:
            special.add(n.own[1])
            count += 1
    count += len({t for n in nodes for t in n.terms} - special)
    return (count, chosen) if count <= PTS else None


class Block:
    """Resources one function block would need for a set of nodes."""
    def __init__(self):
        self.nodes, self.signals, self.plan = [], set(), (0, dict.fromkeys(SHARED))

    def add(self, node, room, limit):
        """The block with one more node, or None."""
        signals = self.signals | node.signals
        if len(self.nodes) >= room or len(signals) > limit:
            return None
        new = Block()
        new.nodes, new.signals = self.nodes + [node], signals
        new.plan = shared_terms(new.nodes)
        return new if new.plan else None

    def rows(self):
        return self.plan[0]


def allocate(slots, block):
    """Product rows of a block: {row: product}, {macrocell: rows of its sum}, {macrocell: product sent past the sum}."""
    needed, chosen = block.plan
    rows = {SHARED[kind]: term for kind, term in chosen.items() if term}
    busy = set()
    for mc, node in slots.items():
        for kind, term in node.controls.items():
            if term != chosen[kind]:
                rows[OWN[kind] + 3 * mc] = term
        if node.own:
            rows[10 + 3 * mc] = node.own[1]
        if 10 + 3 * mc in rows:
            busy.add(mc)
    # A function of one product goes straight to the XOR gate, which is faster than the sum.
    lone_terms, past = {}, {}
    for mc, node in slots.items():
        if len(node.terms) == 1 and mc not in busy:
            lone_terms.setdefault(node.terms[0], []).append(mc)
    spare = PTS - needed
    for term, mcs in sorted(lone_terms.items(), key=lambda t: (len(t[1]), t)):
        others = any(term in n.terms and mc not in mcs for mc, n in slots.items())
        extra = len(mcs) - (not others and term not in rows.values())
        if extra <= spare:
            spare -= extra
            for mc in mcs:
                rows[10 + 3 * mc], past[mc] = term, term
    where = {term: pt for pt, term in rows.items()}
    free, sums = [pt for pt in range(PTS) if pt not in rows], {}
    for mc, node in slots.items():
        for term in () if mc in past else node.terms:
            if term not in where:
                require(free, "product terms left over")
                where[term] = free.pop(0)
                rows[where[term]] = term
        sums[mc] = set() if mc in past else {where[term] for term in node.terms}
    return rows, sums, past


def assemble(dev, net, blocks, slots, routes):
    """Settings, product rows and sums of the logic. pad_settings() adds the pins."""
    config, products, sums = {}, {}, {}
    for fb, here in enumerate(slots):
        for im, name in routes[fb].values():
            config["im", fb, im] = name
            if name.startswith("IOB_"):
                at = tuple(map(int, name.split("_")[1:]))
                register = at[1] in slots[at[0]] and routes_register(routes[fb], im, slots[at[0]][at[1]])
                config["mc", *at, "IOB_ZIA_MUX"] = "REG" if register else "IBUF"
            elif name.startswith("MC_"):
                at = tuple(map(int, name.split("_")[1:]))
                config["mc", *at, "MC_ZIA_MUX"] = "REG" if slots[at[0]][at[1]].register else "XOR"
        rows, members, past = allocate(here, blocks[fb])
        for pt, term in rows.items():
            products[fb, pt] = {(routes[fb][abs(x)][0], x > 0) for x in term}
        for mc, node in here.items():
            put = lambda name, value: config.__setitem__(("mc", fb, mc, name), value)
            sums[fb, mc] = members[mc]
            xor = mc in past or node.own and node.own[0] == "XOR"
            put("XOR_MUX", ("PT_INV" if node.inverted else "PT") if xor else "VCC" if node.inverted else "GND")
            for kind in SHARED:
                if kind in node.controls:
                    put(f"{kind}_MUX", f"CT{SHARED[kind]}" if node.controls[kind] == blocks[fb].plan[1][kind] else "PT")
                elif kind in node.nets:
                    name = node.nets[kind]
                    put(f"{kind}_MUX", name)
                    if name == "FSR":
                        config["global", "FSR_ENABLE"] = True
                    elif name.startswith("FCLK"):
                        config["global", f"{name}_ENABLE"] = True
            if node.oe is not None and node.drive in (OFF, ON):
                put("OE_MUX", "VCC" if node.drive == ON else "GND")
            if node.register:
                put("REG_MODE", node.mode)
                put("REG_INIT", node.register["init"] == "1")
                put("CLK_INV", node.clock_inv)
                put("CLK_DDR", bool(node.register.get("ddr")))
                if node.direct:
                    put("REG_D_MUX", "IBUF")
                if node.oe is not None:
                    put("MC_IOB_MUX", "REG")
    for (ratio, _, reset) in net.dividers.values():
        config["global", "CLKDIV_ENABLE"], config["global", "CLKDIV_DIV"] = True, ratio
        if reset is None:
            # The reset pad always acts on the divider. ISE ties it to ground when it has no signal.
            config["mc", *dev.special["CDR"], "OE_MUX"] = "IS_GND"
    return config, products, sums


def pad_settings(dev, net, pads, ports, pins, options):
    """Electrical settings of the pins and the global nets that start at them."""
    config, levels = {}, {}
    used = {dev.pads[pin]: options.get(port, {}) for port, pin in pins.items()}
    inputs, outputs = set(pads.values()), {pad: bit for pad, bit in ports.values()}
    modes = {("PULLUP" if key == "pullup" else "KEEPER") for o in used.values() for key in ("pullup", "keeper")
             if o.get(key) == "yes"}
    require(len(modes) < 2, "the chip has either pull-ups or keepers, not both")
    mode = config["global", "TERM_MODE"] = modes.pop() if modes else "PULLUP"
    for pad, o in used.items():
        put = lambda name, value: config.__setitem__(("global", "IPAD0_" + name) if pad[0] == "IPAD0" else
                                                     ("mc", *pad, name), value)
        term = o.get("pullup" if mode == "PULLUP" else "keeper") == "yes"
        put("IBUF_MODE", "SCHMITT" if o.get("schmitt") == "yes" else "PLAIN")
        put("TERM_ENABLE" if pad[0] == "IPAD0" else "IOB_TERM_ENABLE", term)
        if pad in outputs:
            put("IOB_SLEW", o.get("slew", "fast").upper())
        else:
            require("slew" not in o, "slew is a setting of an output")
        if pad not in inputs:
            require(o.get("schmitt") != "yes", "schmitt is a setting of an input")
        bank = dev.banks[pad[0] if pad[0] == "IPAD0" else "%d_%d" % pad]
        explicit = "io_std" in o
        standard = o.get("io_std", "LVCMOS18")
        volt, rail = VOLTAGE[standard], (VCCO[standard] if explicit else None)
        if bank not in levels:
            levels[bank] = (volt, rail, standard)
        else:
            bvolt, brail, bstd = levels[bank]
            require(bvolt == volt, f"bank {bank} mixes {bstd} and {standard}")
            if rail is not None:
                if brail is not None:
                    require(brail == rail, f"bank {bank} mixes {bstd} and {standard}")
                else:
                    levels[bank] = (bvolt, rail, standard)
    names = {name for name, _ in dev.global_order}
    for bank in set(dev.banks.values()):
        for way in ("IBUF", "OBUF"):
            if f"BANK{bank}_{way}_VOLT" in names:
                config["global", f"BANK{bank}_{way}_VOLT"] = levels.get(bank, ("LOW",))[0]
    if "IBUF_VOLT" in names:
        # One setting for the whole chip on the first parts. On the A parts ISE still writes it beside the banks.
        whole = "HIGH" if levels and all(v == "HIGH" for v, *_ in levels.values()) else "LOW"
        config["global", "IBUF_VOLT"] = config["global", "OBUF_VOLT"] = whole
    for (kind, pad, inverted), name in global_nets(dev, net, pads, ports).items():
        if kind == "FSR":
            config["global", "FSR_INV"] = inverted
        else:
            config["global", f"{name}_MUX"] = "IBUF_INV" if inverted else "IBUF"
    return config


def verify(dev, bits, net, pads, ports, slots, wanted):
    """Prove the image equal to the netlist, one macrocell function at a time.

    Every function is compared for all values of its inputs. Inputs are pads,
    registers and macrocells whose own function is proved in the same way, and
    the netlist has no combinational loop, so the whole image is equal.
    """
    config, products, sums = decode(dev, bits)
    image = Image(dev, config, products, sums)
    inside = {(fb, mc): n.bit for fb, here in enumerate(slots) for mc, n in here.items() if n.bit is not None}
    placed = set(inside.values())
    require(len(placed) == len(inside) and not placed & set(pads), "two macrocells drive one signal")
    outside = {pad: bit for bit, pad in pads.items()}
    get = lambda fb, mc, name: config["mc", fb, mc, name]
    for key, value in wanted.items():
        require(config[key] == value, f"wrong pin setting {key[-1]}")
    grounded = {k[1:3] for k, v in config.items() if k[-1] == "OE_MUX" and v == "IS_GND"}
    clock, reset = None, None
    if dev.large:
        require(not config["global", "DGE_ENABLE"] and not config["global", "VREF_ENABLE"]
                and not config["global", "CLKDIV_DELAY_ENABLE"], "unexpected global mode")
        require(config["global", "CLKDIV_ENABLE"] == bool(net.dividers), "wrong clock divider state")
    for clock, (ratio, source_net, reset) in net.dividers.items():
        require(dev.large and config["global", "CLKDIV_DIV"] == ratio, "wrong clock divider ratio")
        require(outside.get(dev.special["GCLK2"]) == source_net, "the clock divider reads another pin")
        require(reset is None or outside.get(dev.special["CDR"]) == reset, "the divider reset reads another pin")
    require(grounded == ({dev.special["CDR"]} if clock and reset is None else set()), "unexpected grounded pin")

    def source(name):
        """The net that a decoded multiplexer choice carries, from the decoded output modes."""
        kind, *at = name.split("_")
        at = tuple(map(int, at))
        if name == "CLKDIV":
            found = clock
        elif kind in ("IPAD0", "PAD"):
            found = outside.get(at or (kind,))
        elif kind == "IOB" and get(*at, "IOB_ZIA_MUX") == "IBUF":
            found = outside.get(at)
        else:
            found = inside.get(at)
            require(get(*at, f"{kind}_ZIA_MUX") == ("REG" if found in net.regs else "XOR"), "wrong output mode")
        require(found is not None, f"unexpected source {name}")
        return found

    prover = Prover(net, source)
    same = prover.same
    outputs = {pad: net.buffers.get(bit, (bit, "1")) for pad, bit in ports.values()}
    for fb in range(dev.blocks):
        for mc in range(MCS):
            bit, pad = inside.get((fb, mc)), outputs.get((fb, mc))
            at = lambda kind: lambda v, full: image.control(fb, mc, kind, v, full)
            data = lambda v, full: image.logic(fb, mc, v, full)
            if dev.buffered(fb, mc):
                require(not dev.large or not get(fb, mc, "DGE_ENABLE"), "unexpected data gate")
                if (fb, mc) not in grounded:
                    same(pad[1] if pad else "0", at("OE"))
            if bit is None:
                if pad:
                    require(get(fb, mc, "MC_IOB_MUX") == "XOR", "registered copy")
                    same(pad[0], data)
                continue
            require(pad is None or pad[0] == bit, "pin has the wrong driver")
            reg = net.regs.get(bit)
            require(not pad or get(fb, mc, "MC_IOB_MUX") == ("REG" if reg else "XOR"), "wrong output mode")
            if not reg:
                same(bit, data, root=True)
                continue
            mode = get(fb, mc, "REG_MODE")
            require((mode == "LATCH") == reg["latch"], "wrong storage mode")
            require(get(fb, mc, "REG_INIT") == (reg["init"] == "1"), "wrong startup value")
            require(get(fb, mc, "CLK_DDR") == bool(reg.get("ddr")), "wrong clock mode")
            same(reg["C"], at("CLK"), flip=reg["falling"])
            same(reg.get("R", "0"), at("RST"))
            same(reg.get("S", "0"), at("SET"))
            enabled = reg.get("E", "1") != "1"
            if mode == "DFFCE":
                same(reg.get("E", "1"), lambda v, full: image.product(fb, 10 + 3 * mc, v, full))
            if dev.buffered(fb, mc) and get(fb, mc, "REG_D_MUX") == "IBUF":
                require(mode in ("DFF", "DFFCE", "LATCH"), "a toggle register cannot load its pin")
                data = lambda v, full: v(f"PAD_{fb}_{mc}")
            same(net.merge(reg) if enabled and mode != "DFFCE" else reg["D"], data, toggle=bit if mode == "TFF" else None)
    require(net.cuts & net.gates.keys() >= placed & net.gates.keys(), "shared gate is not a cut")
    on = {k[1].split("_")[0] for k, v in config.items() if re.fullmatch(r"(FCLK\d|FSR)_ENABLE|FOE\d_MUX", str(k[1]))
          and v not in (False, "NONE")}
    require(on == image.nets, "a global net without a reader is on")
    return prover.total


def read_pins(text, dev):
    """({port: pin}, {port: {setting: value}}) from lines like: set_io -pullup yes PORT PIN"""
    pins, options = {}, {}
    for n, line in enumerate(text.splitlines(), 1):
        line = line.partition("#")[0].strip()
        if not line:
            continue
        m = re.fullmatch(rf"set_io((?:\s+-\w+\s+\w+)*)\s+({ID}(?:\[\d+\])?)\s+([A-Za-z]{{0,2}}\d{{1,3}})", line)
        require(m, f"line {n}: expected set_io [-option value] PORT PIN")
        pin = m[3].upper()
        pin = "P" + pin if pin.isdigit() else pin
        require(pin in dev.bond, f"line {n}: {dev.package} has no pin {m[3]}")
        require(pin in dev.pads, f"line {n}: pin {m[3]} is {dev.bond[pin]}, not an I/O")
        require(m[2] not in pins and pin not in pins.values(), f"line {n}: duplicate pin or port")
        pins[m[2]] = pin
        for name, value in re.findall(r"-(\w+)\s+(\w+)", m[1]):
            value = value.upper() if name == "io_std" else value.lower()
            require(value in OPTIONS.get(name, ()), f"line {n}: unknown setting -{name} {value}")
            require(name not in options.setdefault(m[2], {}), f"line {n}: -{name} is given twice")
            options[m[2]][name] = value
    return pins, options


def fit(net, dev, pads, ports, analyse):
    """The fastest fit, or the first of equally fast ones. (nodes, placement, settings)

    Registers that load an input pin first go to that pin, and only if that does not fit or is slow anywhere.
    """
    best = reason = None
    sizes = ((16, 10), (14, 6), (16, 20), (12, 4), (10, 3), (8, 2)),
    place = lambda *args: open_xpla.place(*args, block=Block)
    for direct in (True, False) if any(reg["D"] in pads for reg in net.regs.values()) else (False,):
        make = lambda *args: make_nodes(*args, direct=direct)
        try:
            for nodes, placed in open_pld.fits(net, dev, pads, ports, sizes, make, lambda n: len(n.cubes), place):
                image = assemble(dev, net, *placed)
                result = analyse(open_pld.complete(dev, image, encode, decode), placed[1])
                if best is None or open_cpld_timing.faster(result, best[0]):
                    best = result, net.cuts, nodes, placed, image
                if not open_cpld_timing.improvable(best[0]):
                    break
        except ValueError as exc:
            reason = exc
        if best and not open_cpld_timing.improvable(best[0]):
            break
    if not best:
        raise reason
    net.cuts = best[1]
    return best[2:]


def view(dev, image):
    """A decoded image in the form that open_cpld_timing.coolrunner2() reads, which openfpga_verify.py also gives."""
    config, products, sums = image
    text = lambda v: v if isinstance(v, str) else str(int(v))
    long = lambda name: re.sub(r"_(\d+)_(\d+)$", r"_C0B\1MC\2", name)
    fbs = []
    for fb in range(dev.blocks):
        ands = [["1"] * (2 * IMS) for _ in range(PTS)]
        for pt, row in enumerate(ands):
            for im, positive in products[fb, pt]:
                row[2 * im + (not positive)] = "0"
        ors = [["0" if pt in sums[fb, mc] else "1" for mc in range(MCS)] for pt in range(PTS)]
        mcs = [{name: text(config["mc", fb, mc, name]) for name, _ in dev.order(fb, mc)} for mc in range(MCS)]
        fbs.append(([long(config["im", fb, im]) for im in range(IMS)], ands, ors, mcs))
    return SimpleNamespace(fbs=fbs, config={k[1]: text(v) for k, v in config.items() if k[0] == "global"},
                           special=dev.special)


def timing(dev, image, module, pads, ports, slots, target=None):
    """Static timing of a decoded image, with the user's names for pads and macrocells."""
    delays, info, note = open_cpld_timing.grade(dev.name, dev.speed)
    nets = open_cpld_timing.net_names(module)
    names = {pad if len(pad) == 2 else "IPAD0": nets[bit] for bit, pad in pads.items()}
    outputs = {pad: port for port, (pad, _) in ports.items()}
    names.update(outputs)
    cells = {(fb, mc): nets.get(n.bit) or outputs.get((fb, mc)) for fb, here in enumerate(slots) for mc, n in here.items()}
    return open_cpld_timing.analyse(
        open_cpld_timing.coolrunner2(view(dev, image), names, set(outputs), delays, cells), info, note,
        ["the slower of 2.5 V and 3.3 V pads"], target)


def build(args):
    dev = Device(args.device)
    pins, options = read_pins(args.pcf.read_text(encoding="utf-8-sig"), dev)
    module = open_xpla.synthesize(args, PRIMITIVES)
    net = Netlist(module)
    pads, ports = assign(module, net, pins, dev)
    for ratio, source, reset in net.dividers.values():
        require(dev.large, f"{dev.name} has no clock divider")
        require(pads.get(source) == dev.special["GCLK2"], "the clock divider only reads the third clock pin")
        if reset is None:
            require(dev.special["CDR"] not in {dev.pads[p] for p in pins.values()},
                    "without a reset, the clock divider needs its reset pin tied to ground: leave that pin free")
        else:
            require(pads.get(reset) == dev.special["CDR"], "the clock divider only takes its own reset pin")
    settings = lambda: pad_settings(dev, net, pads, ports, pins, options)

    def analyse(image, slots):
        image[0].update(settings())
        return timing(dev, image, module, pads, ports, slots)
    nodes, (blocks, slots, routes), image = fit(net, dev, pads, ports, analyse)
    wanted = settings()
    image[0].update(wanted)
    bits = encode(dev, *image)
    raw = write_jedec(dev, bits, "CoolRunner-II")
    decoded, note = read_jedec(raw)
    require(decoded == bits and note == dev.part, "JEDEC round trip failed")
    combinations = verify(dev, decoded, net, pads, ports, slots, wanted)
    speed, analysis = timing(dev, decode(dev, decoded), module, pads, ports, slots, getattr(args, "mhz", None))
    where = {n.pad: f"FB{fb + 1}_{mc + 1}" for fb, here in enumerate(slots) for mc, n in here.items() if n.pad}
    db = database()
    report = dict(part=dev.part, family="CoolRunner-II", device=dev.name, package=dev.package,
                  sha256=hashlib.sha256(raw).hexdigest(), fuses=len(bits), combinations=combinations,
                  pins=pins, pin_settings=options, macrocells=len(nodes), registers=sum(bool(n.register) for n in nodes),
                  product_terms=len(image[1]), block_inputs=[len(r) for r in routes],
                  global_nets=sorted({name for n in nodes for name in n.nets.values()}),
                  tristate_pins=sorted(pins[p] for p, (pad, bit) in ports.items() if bit in net.buffers),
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
        sys.exit(f"CoolRunner-II: {exc}")
