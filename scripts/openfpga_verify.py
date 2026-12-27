#!/usr/bin/env python3
"""Decode an image without OpenFPGA and compare its logic with the HDL source in Yosys.

CoolRunner-II fuses are named by the Project Combine database. GreenPAK bits follow
the register tables in the SLG46140 r116 and SLG46620 r122 datasheets.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile


MAX_JEDEC_BYTES = 8 * 1024 * 1024
MAX_JEDEC_FUSES = 524_288
MAX_GREENPAK_BYTES = 1024 * 1024


class Unsupported(Exception):
    """The image uses a function this decoder does not model."""


def require(ok, message):
    if not ok:
        raise ValueError(message)


class Netlist:
    """Collect only the logic that drives the package outputs."""

    def __init__(self):
        self.lines, self.names, self.todo = [], {}, []

    def ref(self, key, make):
        if key not in self.names:
            self.names[key] = f"n{len(self.names)}"
            self.todo.append((self.names[key], make))
        return self.names[key]

    def verilog(self, ports):
        """ports: [(package pin, None for an input or a callable giving the output)]"""
        head = [f"{'input' if out is None else 'output'} {pin}" for pin, out in ports]
        assigns = [f"assign {pin} = {out()};" for pin, out in ports if out]
        while self.todo:
            name, make = self.todo.pop()
            made = make(name)
            if made:
                self.lines.append(f"assign {name} = {made};")
        return "\n".join([f"module gate({', '.join(head)});",
                          *(f"wire {n};" for n in self.names.values()),
                          *self.lines, *assigns, "endmodule", ""])

    def pad_ports(self, pins, driven, enabled):
        """Compare output enables separately and sample an arbitrary input while released."""
        ports = []
        for pin, out in pins.items():
            if pin in enabled:
                ports.extend([(pin + "_ext", None), (pin + "_oe", lambda p=pin: enabled[p])])
            ports.append((pin, (lambda p=pin: driven(p)) if out else None))
        return self.verilog(ports)

    def ff(self, name, data, clock, init, reset="1'b0", preset="1'b0", latch=False, enable=None):
        """Emit Yosys cells directly: active high clock, reset, preset and enable."""
        q = f"{name}_q"
        self.lines.append(f"(* init = 1'b{init} *) reg {q} = 1'b{init};")
        if latch:
            self.lines.append(f"always @* if ({reset}) {q} = 1'b0; else if ({preset}) {q} = 1'b1; "
                              f"else if ({clock}) {q} = {data};")
        else:
            # Constant controls must not enter the sensitivity list.
            events, body = [f"posedge {name}_c"], ""
            self.lines.append(f"wire {name}_c = {clock};")
            for tag, ctl, val in (("r", reset, 0), ("p", preset, 1)):
                if ctl != "1'b0":
                    self.lines.append(f"wire {name}_{tag} = {ctl};")
                    events.append(f"posedge {name}_{tag}")
                    body += f"if ({name}_{tag}) {q} <= 1'b{val}; else "
            body += f"if ({enable}) " if enable else ""
            self.lines.append(f"always @({' or '.join(events)}) {body}{q} <= {data};")
        return q


def section(db, header):
    found = re.search(rf"(?m)^{header} \{{\n(.*?)^\}}", db, re.S)
    require(found, f"{header} is missing from the database")
    return found[1]


class CoolRunner:
    def __init__(self, db, part, raw):
        require(len(raw) <= MAX_JEDEC_BYTES, "JEDEC image exceeds maximum size")
        parts = part.lower().split("-")
        require(len(parts) == 3, f"invalid CoolRunner-II part {part!r}")
        model, _, package = parts
        device = section(db, f"device {model}")
        chip_m = re.search(r"chip (\w+);", device)
        bond_m = re.search(rf"bond {re.escape(package)} = (\w+);", device)
        require(chip_m is not None and bond_m is not None, f"unknown CoolRunner-II part {part!r}")
        chip = section(db, "chip " + chip_m[1])
        bond = section(db, "bond " + bond_m[1])
        self.pads = {p: (int(b), int(m)) for p, b, m in
                     re.findall(r"pin (\w+) = IOB_C0B(\d+)MC(\d+);", bond)}
        self.pads.update({p: "IPAD0" for p in re.findall(r"pin (\w+) = IPAD0;", bond)})
        self.special = {n: (int(b), int(m)) for n, b, m in
                        re.findall(r"io_special (\w+) = C0B(\d+)MC(\d+);", chip)}
        iobs = {(int(b), int(m)) for b, m in re.findall(r"io IOB_C0B(\d+)MC(\d+) =", chip)}
        self.muxes = {}
        for tile in ("MC_BITS", "GLOBAL_BITS", "IMUX_BITS"):
            body = re.search(rf"\tbstile {tile} \{{\n(.*?)\n\t\}}", chip, re.S)[1]
            for name, inv, values in re.findall(
                    r"\t([\w\[\].]+):(?: R\d+\.F\d+\.B\d+)+(?: inv ([01]+))?((?:\n\t\t[01]+: \w+)*)", body):
                self.muxes[name] = inv, dict(re.findall(r"([01]+): (\w+)", values))

        def order(text, name):
            found = re.search(rf"jedtile {name} \{{(.*?)\}}", text, re.S)
            require(found is not None, f"missing jedtile {name}")
            return re.findall(r"(\w+)\[(\d+)\]", found[1])

        width = int(re.search(r"imux_width (\d+);", chip)[1])
        blocks = 1 + max(b for b, _ in iobs)
        small = blocks <= 4
        mc_orders = {
            name: order(db, name)
            for name in ("MC_BITS_SMALL", "MC_BITS_LARGE_IOB", "MC_BITS_LARGE_BURIED")
            if re.search(rf"jedtile {name} \{{", db)
        }
        global_order = order(chip, "GLOBAL_BITS")
        expected_count = len(global_order)
        for b in range(blocks):
            expected_count += 40 * width + 56 * 80 + 56 * 16
            for m in range(16):
                tname = "MC_BITS_SMALL" if small else ("MC_BITS_LARGE_IOB" if (b, m) in iobs else "MC_BITS_LARGE_BURIED")
                expected_count += len(mc_orders[tname])

        text = raw.decode("latin-1")
        require(f"N DEVICE {part.upper()}*" in text.splitlines(), "wrong JEDEC device")
        qf = re.search(r"QF(\d+)\*", text)
        require(qf is not None, "missing JEDEC QF fuse count")
        require(len(qf[1]) <= 7, "JEDEC fuse count exceeds limit")
        count = int(qf[1])
        require(0 < count <= MAX_JEDEC_FUSES and count == expected_count, "JEDEC fuse count out of range or wrong size")
        fuses = ["0"] * count
        seen = 0
        for start, bits in re.findall(r"(?m)^L(\d+) ([01]+)\*", text):
            require(len(start) <= 7 and int(start) == seen and seen + len(bits) <= count, "missing or overlapping JEDEC fuses")
            fuses[seen:seen + len(bits)] = bits
            seen += len(bits)
        require(seen == count == len(fuses), "incomplete JEDEC image")
        fuses, at = "".join(fuses), 0

        def take(n):
            nonlocal at
            at += n
            return fuses[at - n:at]

        def tile(names):
            config = {}
            for (name, index), bit in zip(names, take(len(names))):
                config.setdefault(name, {})[int(index)] = bit
            return {n: self.value(n, "".join(b[i] for i in sorted(b, reverse=True)))
                    for n, b in config.items()}

        self.fbs = []
        for b in range(blocks):
            # The JEDEC file lists multiplexer bit 0 first. The database prints it last.
            imux = [self.value(f"IM[{i}].MUX", take(width)[::-1]) for i in range(40)]
            ands = [take(80) for _ in range(56)]
            ors = [take(16) for _ in range(56)]
            mcs = [tile(mc_orders["MC_BITS_SMALL" if small else "MC_BITS_LARGE_IOB"
                                  if (b, m) in iobs else "MC_BITS_LARGE_BURIED"]) for m in range(16)]
            self.fbs.append((imux, ands, ors, mcs))
        self.config = tile(global_order)
        require(at == count, "database and JEDEC sizes differ")
        self.net = Netlist()

    def value(self, name, bits):
        inv, values = self.muxes[name]
        if inv:
            return "".join(str(int(a) ^ int(b)) for a, b in zip(bits, inv))
        require(bits in values, f"undefined {name} setting {bits}")
        return values[bits]

    def pad(self, site):
        require(site in self.used, f"logic reads unassigned pad {site}")
        pin, out = self.used[site]
        if not out:
            return pin
        if pin in self.enabled:
            return f"({self.enabled[pin]} ? {self.output(site)} : {pin}_ext)"
        return self.output(site)

    def term(self, b, i):
        def make(_):
            imux, ands, _, _ = self.fbs[b]
            inputs = []
            for j in range(40):
                for k, sign in ((0, ""), (1, "~")):
                    if ands[i][2 * j + k] == "0":
                        inputs.append(sign + self.zia(b, j))
            return " & ".join(inputs) or "1'b1"
        return self.net.ref(("pt", b, i), make)

    def zia(self, b, j):
        source = self.fbs[b][0][j]
        if source == "VCC":
            return "1'b1"
        found = re.fullmatch(r"(IOB|MC)_C0B(\d+)MC(\d+)", source)
        if source == "IPAD0":
            return self.pad(source)
        require(found, f"unknown feedback source {source}")
        site = int(found[2]), int(found[3])
        mode = self.fbs[site[0]][3][site[1]][found[1] + "_ZIA_MUX"]
        require(mode != "NONE", f"logic reads disabled feedback {source}")
        return {"IBUF": self.pad, "REG": self.reg, "XOR": self.xor}[mode](site)

    def xor(self, site):
        def make(_):
            b, m = site
            terms = [self.term(b, i) for i in range(56) if self.fbs[b][2][i][m] == "0"]
            total = "(" + (" | ".join(terms) or "1'b0") + ")"
            mode = self.fbs[b][3][m]["XOR_MUX"]
            if mode == "GND":
                return total
            other = {"VCC": "1'b1"}.get(mode) or self.term(b, 10 + 3 * m)
            return f"{total} ^ {'~' if mode == 'PT_INV' else ''}{other}"
        return self.net.ref(("xor", site), make)

    def reg(self, site):
        def make(name):
            b, m = site
            c = self.fbs[b][3][m]
            if c["CLK_DDR"] == "1":
                raise Unsupported("double data rate")

            def control(mode, shared):
                if mode == "GND":
                    return "1'b0"
                if mode == "FSR":
                    # Project Combine and xc2par disagree on the polarity bit.
                    raise Unsupported("global set/reset")
                return self.term(b, shared if mode.startswith("CT") else 8 + 3 * m)

            mode = c["CLK_MUX"]
            if mode.startswith("FCLK"):
                require(self.config[mode + "_ENABLE"] == "1", f"{mode} is disabled")
                if mode == "FCLK2" and self.config.get("CLKDIV_ENABLE") == "1":
                    raise Unsupported("clock divider")
                clock = self.pad(self.special["GCLK" + mode[-1]])
            else:
                clock = self.term(b, 4 if mode == "CT4" else 10 + 3 * m)
            data = self.xor(site) if c.get("REG_D_MUX", "XOR") == "XOR" else self.pad(site)
            kind = c["REG_MODE"]
            if kind == "TFF":
                data = f"{name}_q ^ {data}"
            return self.net.ff(name, data, ("~" if c["CLK_INV"] == "1" else "") + clock,
                               c["REG_INIT"], control(c["RST_MUX"], 5), control(c["SET_MUX"], 6),
                               kind == "LATCH", self.term(b, 10 + 3 * m) if kind == "DFFCE" else None)
        return self.net.ref(("reg", site), make)

    def output(self, site):
        return (self.reg if self.fbs[site[0]][3][site[1]]["MC_IOB_MUX"] == "REG" else self.xor)(site)

    def verilog(self, pins):
        # The per-pad DataGATE fuse only matters while the global one is enabled.
        if self.config.get("DGE_ENABLE") == "1":
            raise Unsupported("DataGATE")
        self.enabled = {}
        self.used = {self.pads[pin]: (pin, out) for pin, out in pins.items()}
        require(not self.used.get("IPAD0", (None, False))[1], "dedicated input cannot drive an output")
        for b, fb in enumerate(self.fbs):
            for m, c in enumerate(fb[3]):
                if "OE_MUX" in c:
                    pin, out = self.used.get((b, m), (None, False))
                    mode = c["OE_MUX"]
                    if mode in ("PT", "CT7") and out:
                        self.enabled[pin] = self.term(b, 9 + 3 * m if mode == "PT" else 7)
                    else:
                        require(mode == ("VCC" if out else "GND"), f"wrong output enable at FB{b+1}_{m+1}")
        return self.net.pad_ports(pins, lambda p: self.pad(self.pads[p]), self.enabled)


def green_map(part):
    """Datasheet locations. Inputs are matrix output numbers and nets are matrix input numbers."""
    luts, ffs, pins, links, pipes = {}, {}, {}, {}, {}
    if part == "SLG46140V":
        base = [0]
        for i in range(4):
            luts[0, 1 + i] = 2 * i, 2, 848 + 4 * i, None
            luts[0, 7 + i] = 12 + 3 * i, 3, 874 + 8 * i, None
        # The select bit holds 1 for the flip-flop in a shared cell.
        for net, first, order, data, select in ((5, 8, 2, 864, 868), (6, 10, 2, 869, 873),
                                                (11, 24, 3, 906, 914), (12, 27, 3, 915, 923)):
            luts[0, net] = first, order, data, select
            ffs[0, net] = first, order == 3, data, select, False
        luts[0, 13] = 30, 4, 930, 950
        ffs[0, 14] = ffs[0, 15] = 34, True, 924, None, True
        ffs[0, 16] = ffs[0, 17] = 37, True, 927, None, True
        # pin: matrix, net, data, output enable (None for a mode field), configuration
        table = [(2, 22, None, None, 761), (3, 23, 44, 45, 766), (4, 24, 46, 47, 773),
                 (5, 25, 48, 49, 780), (6, 26, 50, None, 788), (7, 27, 51, 52, 795),
                 (9, 28, 53, 54, 802), (10, 29, 55, None, 811), (11, 30, 56, None, 820),
                 (12, 31, 57, 58, 827), (13, 32, 59, 60, 834), (14, 33, 61, 62, 841)]
        pins = {f"P{p}": (0, *rest) for p, *rest in table}
        # ADC power down is active high. The two comparator enables are active low.
        fixed = {**dict.fromkeys(range(378, 384), 1), **dict.fromkeys(range(384, 396), 0)}
    else:
        base = [0, 1024]
        for x, (lut2, lut3, lut4, pgen, ff) in enumerate((
                (576, 592, 656, 676, (677, 681, 685, 689, 692, 695)),
                (698, 714, 778, None, (794, 798, 802, 806, 809, 812)))):
            for i in range(4):
                luts[x, 1 + i] = 2 * i, 2, lut2 + 4 * i, None
            for i in range(8):
                luts[x, 5 + i] = 8 + 3 * i, 3, lut3 + 8 * i, None
            luts[x, 13] = 32, 4, lut4, pgen
            for i, (first, data) in enumerate(zip((36, 39, 42, 45, 47, 49), ff)):
                ffs[x, 14 + i] = first, i < 3, data, None, False
            luts[x, 23] = 55, 0, None, None
            # Pipe delay: clock, data and active low reset, then the taps and OUT1 polarity.
            pipes[x, 20] = pipes[x, 21] = 51, 1610 + 9 * x
            for i in range(10):
                links[x, 52 + i] = 1 - x, 85 + i
        table = [(0, 2, 24, None, None, 941), (0, 3, 25, 56, 57, 946), (0, 4, 26, 58, None, 953),
                 (0, 5, 27, 59, 60, 960), (0, 6, 28, 61, None, 967), (0, 7, 29, 62, 63, 974),
                 (0, 8, 30, 64, None, 981), (0, 9, 31, 65, 66, 988), (0, 10, 32, 67, 68, 995),
                 (1, 12, 24, 56, None, 1911), (1, 13, 25, 57, 58, 1919), (1, 14, 26, 59, 60, 1926),
                 (1, 15, 27, 61, None, 1933), (1, 16, 28, 62, 63, 1940), (1, 17, 29, 64, None, 1947),
                 (1, 18, 30, 65, 66, 1954), (1, 19, 31, 67, 68, 1961), (1, 20, 32, 69, None, 1968)]
        pins = {f"P{p}": (x, *rest) for x, p, *rest in table}
        fixed = dict.fromkeys(range(486, 492), 1)
    return base, luts, ffs, pins, links, pipes, fixed


class GreenPak:
    def __init__(self, part, raw):
        require(len(raw) <= MAX_GREENPAK_BYTES, "GreenPAK image exceeds maximum size")
        try:
            lines = raw.decode("ascii").splitlines()[1:]
        except UnicodeDecodeError as exc:
            raise ValueError("non-ASCII GreenPAK image") from exc
        self.bits = []
        for line in lines:
            parts = line.split()
            require(len(parts) >= 2 and parts[1] in ("0", "1"), "malformed GreenPAK fuse line")
            self.bits.append(int(parts[1]))
        require(len(self.bits) == (1024 if part == "SLG46140V" else 2048), "wrong image size")
        self.base, self.luts, self.ffs, self.pins, self.links, self.pipes, fixed = green_map(part)
        for i, value in fixed.items():
            require(self.bits[i] == value, f"analog power control bit {i} is wrong")
        self.net = Netlist()
        self.inputs = {self.pins[p][:2]: p for p in self.pins}

    def field(self, start, size):
        return sum(self.bits[start + i] << i for i in range(size))

    def select(self, matrix, number):
        return self.source(matrix, self.field(self.base[matrix] + 6 * number, 6))

    def source(self, x, net):
        if net in (0, 63):
            return "1'b1" if net else "1'b0"
        if (x, net) in self.inputs:
            pin = self.inputs[x, net]
            require(pin in self.used, f"logic reads unassigned {pin}")
            return pin
        if (x, net) in self.links:
            return self.select(*self.links[x, net])
        if (x, net) in self.ffs:
            first, sr, data, choice, dual = self.ffs[x, net]
            if choice is None or self.bits[choice]:
                inverted = net % 2 == 1 if dual else self.bits[data + 1]
                key = "ff", x, first
                return ("~" if dual and inverted else "") + self.net.ref(
                    key, lambda name: self.flop(name, x, first, sr, data, dual))
        if (x, net) in self.pipes:
            first, data = self.pipes[x, net]
            stages = self.net.ref(("pipe", x), lambda name: self.pipe(name, x, first))
            tap = self.field(data + 4 * (net - 20), 4)
            return ("~" if net == 21 and self.bits[data + 8] else "") + f"{stages}_s[{tap}]"
        if (x, net) in self.luts:
            return self.net.ref(("lut", x, net), lambda _: self.lut(x, net))
        raise Unsupported(f"matrix {x} signal {net}")

    def pipe(self, name, x, first):
        clock, data, nrst = (self.select(x, first + i) for i in range(3))
        self.net.lines += [f"reg [15:0] {name}_s = 16'b0;",
                           f"wire {name}_c = {clock}, {name}_r = {nrst};",
                           f"always @(posedge {name}_c or negedge {name}_r) "
                           f"if (!{name}_r) {name}_s <= 0; else {name}_s <= {{{name}_s[14:0], {data}}};"]

    def lut(self, x, net):
        first, order, data, choice = self.luts[x, net]
        if order == 0:
            return f"~{self.select(x, first)}"
        if choice is not None and self.bits[choice]:
            raise Unsupported("pattern generator")
        pins = [self.select(x, first + i) for i in range(order)]
        terms = [" & ".join(p if row >> i & 1 else f"~({p})" for i, p in enumerate(pins))
                 for row in range(1 << order) if self.bits[data + row]]
        return " | ".join(f"({t})" for t in terms) or "1'b0"

    def flop(self, name, x, first, sr, data, dual):
        mode = [self.bits[data + i] for i in range(4)]
        if dual:
            mode.insert(1, 0)  # both polarities are routed, so there is no polarity bit
        latch, inverted, setting = mode[:3]
        init = mode[3] if sr else mode[2]
        nsr = self.select(x, first) if sr else "1'b1"
        control = {"1'b1": "1'b0", "1'b0": "1'b1"}.get(nsr, f"~({nsr})")
        d, clock = (self.select(x, first + sr + i) for i in range(2))
        if inverted:
            # The datasheet does not say on which side of the polarity mux set/reset acts.
            raise Unsupported("inverted flip-flop outputs")
        return self.net.ff(name, d, f"~({clock})" if latch else clock, init,
                           "1'b0" if setting else control, control if setting else "1'b0", latch)

    def output(self, pin):
        data = self.select(self.pins[pin][0], self.pins[pin][2])
        return f"({self.enabled[pin]} ? {data} : {pin}_ext)" if pin in self.enabled else data

    def verilog(self, pins):
        self.used = pins
        self.enabled = {}
        for pin, (x, _, data, enable, config) in self.pins.items():
            if data is None:
                active = False
            elif enable is None:
                mode = self.field(config, 3)
                require(mode in (0, 1, 4), f"unsupported mode on {pin}")
                active = mode == 4
            else:
                control = self.select(x, enable)
                if control not in ("1'b0", "1'b1"):
                    self.enabled[pin] = control
                active = control != "1'b0"
                require(not active or self.field(config + 2, 2) in (0, 1), f"{pin} is not push-pull")
            require(active == bool(pins.get(pin)), f"wrong output enable on {pin}")
        return self.net.pad_ports(pins, self.output, self.enabled)


def split_tristates(module, labels, enabled):
    """Lower each external tri-state driver to explicit enable, drive and readback logic.

    A disabled pin reads the environment. An enabled pin reads back the driven
    value. Contention and analog behaviour are outside the digital model.
    """
    by_bit, extra = {}, {}
    for name, port in module["ports"].items():
        for pin, bit in zip(labels[name], port["bits"]):
            if pin in enabled:
                require(port["direction"] != "input" and isinstance(bit, int) and bit not in by_bit,
                        f"ambiguous tri-state pad {pin}")
                by_bit[bit] = pin
        if port["direction"] == "inout":
            require(set(labels[name]) <= enabled.keys(), f"missing tri-state driver on {name}")
            port["direction"] = "output"
    free = max(b for w in module["netnames"].values() for b in w["bits"] if isinstance(b, int)) + 1

    def add_port(pin, direction, bit):
        key = "__lr_" + pin
        require(key not in module["netnames"] and key not in module["ports"], f"reserved net {key}")
        module["ports"][key] = dict(direction=direction, bits=[bit])
        module["netnames"][key] = dict(hide_name=0, bits=[bit], attributes={})
        extra[key] = [pin]

    for cell in module["cells"].values():
        if cell["type"] != "$tribuf":
            continue
        con = cell["connections"]
        require(len(con["EN"]) == 1 and isinstance(con["EN"][0], int), "unsupported enable")
        external = []
        for bit in con["Y"]:
            require(bit in by_bit, "internal or multiply driven tri-state")
            pin = by_bit.pop(bit)
            add_port(pin + "_ext", "input", free)
            add_port(pin + "_oe", "output", con["EN"][0])
            external.append(free)
            free += 1
        cell.update(type="$mux", connections=dict(A=external, B=con["A"], S=con["EN"], Y=con["Y"]),
                    port_directions=dict(A="input", B="input", S="input", Y="output"))
    require(not by_bit and len(extra) == 2 * len(enabled), "missing source tri-state driver")
    labels.update(extra)


def compare(yosys, gate, sources, top, loc, folder, depth=12, timeout=60, enabled=None):
    """Return proved, bounded or a reason. Raise on a counterexample."""
    def run(script):
        return subprocess.run([yosys, "-Q", "-T", "-p", script], cwd=folder, timeout=timeout,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    folder = Path(folder)
    copies = []
    for i, source in enumerate(sources):  # Yosys scripts cannot quote paths with spaces
        copies.append(f"gold_src{i}{Path(source).suffix.lower()}")
        (folder / copies[-1]).write_bytes(Path(source).read_bytes())
    reads = "; ".join(f"read_verilog {'-sv ' if s.endswith('.sv') else ''}{s}" for s in copies)
    tri = "tribuf; " if enabled else ""
    prep = run(f"{reads}; hierarchy -check -top {top}; proc; flatten; {tri}opt_clean; memory_map; opt_clean; "
               f"write_json gold.json; setundef -init -zero; rename {top} gold_top; setattr -mod -unset top gold_top; "
               "write_rtlil gold.il")
    require(prep.returncode == 0, "cannot elaborate the source\n" + prep.stdout[-500:])
    full = json.loads((folder / "gold.json").read_text())
    module = full["modules"][top]
    undefined = any("x" in bits for c in module["cells"].values() for bits in c["connections"].values())
    ports, wires, port_labels = [], [], {}
    for name, port in module["ports"].items():
        labels = [loc[name if len(port["bits"]) == 1 and "offset" not in port
                      else f"{name}[{i + port.get('offset', 0)}]"] for i in range(len(port["bits"]))]
        if port.get("upto"):
            labels.reverse()
        port_labels[name] = labels
    if enabled:
        split_tristates(module, port_labels, enabled)
        (folder / "split.json").write_text(json.dumps(full))
        prep = run(f"read_json split.json; hierarchy -check -top {top}; check -assert; setundef -init -zero; "
                   f"rename {top} gold_top; setattr -mod -unset top gold_top; write_rtlil gold.il")
        require(prep.returncode == 0, "cannot normalize tri-state source\n" + prep.stdout[-500:])
    for name, port in module["ports"].items():
        labels = port_labels[name]
        ports += [f"{port['direction']} {p}" for p in labels]
        wires.append(f".\\{name} ({{{', '.join(reversed(labels))}}})")
    (folder / "gold.v").write_text(f"module gold({', '.join(ports)});\n\\gold_top u({', '.join(wires)});\nendmodule\n")
    (folder / "gate.v").write_text(gate)
    load = ("read_rtlil gold.il; read_verilog gold.v gate.v; proc; "
            "miter -equiv -make_outputs -flatten gold gate miter; hierarchy -top miter; "
            "clk2fflogic; opt -full; ")
    try:
        result = run(load + f"sat -verify -tempinduct -prove trigger 0 -seq 1 -maxsteps {depth} miter")
        if result.returncode == 0:
            return "proved"
    except subprocess.TimeoutExpired:
        pass
    try:
        result = run(load + f"sat -verify -prove trigger 0 -seq 1 -tempinduct-baseonly "
                            f"-maxsteps {depth} miter")
    except subprocess.TimeoutExpired:
        return "unproved: timeout"
    if "proof did fail" in result.stdout:
        if undefined:
            return "unproved: the source contains undefined values"
        raise ValueError("decoded image differs from the source\n" + result.stdout[-1500:])
    if "Reached maximum number of time steps" in result.stdout or result.returncode == 0:
        return f"bounded: {depth} samples"
    return "unproved: Yosys did not finish the comparison"


def verify(part, raw, pins, loc, sources, top, yosys, database=None, folder=None, tristate=None):
    """pins maps a package pin to True for an output. loc maps a port bit to its pin."""
    try:
        if part.startswith("SLG"):
            decoder = GreenPak(part, raw)
        else:
            decoder = CoolRunner(database, part, raw)
        gate = decoder.verilog(pins)
        enabled = decoder.enabled
        if tristate is not None:
            require(set(tristate) == set(enabled), "decoded output enables differ from the mapped design")
        if folder:
            return compare(yosys, gate, sources, top, loc, folder, enabled=enabled)
        with tempfile.TemporaryDirectory(prefix="openfpga-verify-") as tmp:
            return compare(yosys, gate, sources, top, loc, tmp, enabled=enabled)
    except Unsupported as e:
        return f"unproved: decoder does not support {e}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--part", required=True)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--pins", type=Path, required=True, help='JSON {"loc": {port: pin}, "outputs": [pin]}')
    parser.add_argument("--top", required=True)
    parser.add_argument("--source", action="append", type=Path, required=True)
    parser.add_argument("--yosys", default="yosys")
    parser.add_argument("--database", type=Path, help="pinned Project Combine coolrunner2.txt")
    args = parser.parse_args()
    try:
        spec = json.loads(args.pins.read_text())
        print(verify(args.part.upper(), args.image.read_bytes(),
                     {p: p in spec["outputs"] for p in spec["loc"].values()}, spec["loc"],
                     [p.resolve() for p in args.source], args.top, args.yosys,
                     args.database.read_text() if args.database else None, tristate=spec.get("tristate")))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as e:
        sys.exit(f"verify: {e}")


if __name__ == "__main__":
    main()
