#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Verilog to Xilinx Spartan-II, Spartan-IIE and Virtex .bit files. Python and Yosys only.

Tile bits, wires and package pins come from Project Combine (0BSD), imported by
open_virtex_tables.py. The finished file is decoded again by open_virtex_decode.py
and compared with the synthesized netlist by open_virtex_check.py before it is kept.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from open_gal import ID, check_drivers
import open_tristate
import open_virtex_check
import os
import open_virtex_decode as decode
from open_virtex_grid import database, virtex_grid
import open_virtex_pack as packer
from open_virtex_route import Router, settings

PARTS = Path(__file__).resolve().parents[1] / "lib/open_virtex.tsv"
FAMILY = {"Spartan-II": "xcv", "Virtex": "xcv", "Spartan-IIE": "xcve", "Virtex-E": "xcve"}
# Clock pads by bond name: (row is south, position in the clock tile).
CLOCK_PAD = {"CLK4": (True, 0), "CLK5": (True, 1), "CLK1": (False, 0), "CLK0": (False, 1)}
STANDARD, STRENGTH, SLEW = "LVTTL", 12, "SLOW"


def require(ok, message):
    if not ok:
        raise ValueError(message)


class Device:
    def __init__(self, code):
        text = re.sub(r"[^A-Z0-9]", "", code.upper())
        with PARTS.open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f, delimiter="\t"))
        found = None
        for row in rows:
            # XC2S50-TQ144, XC2S50-5TQ144C, xc2s50tq144
            match = re.fullmatch(row["device"] + r"(\d{0,2}Q?)" + row["package"] + r"([CIQ]?)", text)
            if match and match[1] in ("", *row["speeds"].split(",")):
                found = row
        require(found, f"{code} is not a supported part; choose one from lib/open_virtex.tsv such as XC2S50-TQ144")
        self.part, self.family, self.name, self.package = (found[k] for k in ("part", "family", "device", "package"))
        self.grid = virtex_grid(self.name.lower())
        db = database()
        bond = db["bonds"][db["devices"][self.name.lower()]["bonds"][self.package.lower()]]["pins"]
        self.bond = {pin.upper(): pad for pin, pad in bond.items()}
        self.tiles = {}
        for tile in self.grid.tiles:
            self.tiles.setdefault((tile.col, tile.row), {})[tile.kind.partition("_")[0]] = tile
        self.suffix = "VE" if self.name.endswith("E") else "V"
        self.synthesis = FAMILY[self.family]
        self.room = 2 * sum(t.kind == "CLB" for t in self.grid.tiles)
        self.io_standard = f"{STANDARD} {STRENGTH} mA {SLEW}"

    def option(self, name, value):
        """A setting from the PCF. It holds for all pads, because the banks of a board are not known here."""
        require(name == "io_std", f"{self.family} has no VCCAUX setting")
        require(value == STANDARD, f"{self.family} pads are always {STANDARD} here")

    def pad(self, name):
        """(logic tile, its block, pad tile, its block) of IOB_W3_1; (clock tile, block) of CLK4."""
        if name in CLOCK_PAD:
            south, k = CLOCK_PAD[name]
            tile = self.tiles[self.grid.mid, 0 if south else self.grid.rows - 1]["CLK"]
            return tile, f"GCLK_IOB[{k}]"
        side, at, k = re.fullmatch(r"IOB_([WESN])(\d+)_(\d)", name).groups()
        col, row = {"W": (0, int(at)), "E": (self.grid.columns - 1, int(at)), "S": (int(at), 0),
                    "N": (int(at), self.grid.rows - 1)}[side]
        here = self.tiles[col, row]
        return here["IO"], f"IOI[{k}]", here["IOB"], f"IOB[{k}]"

    def node(self, tile, bel, pin):
        item = self.grid.db["tiles"][tile.kind]["bels"][bel]
        wire = item["in"][pin][0] if pin in item["in"] else item["out"][pin][0]
        return self.grid.wire_node(tile, wire)

    def homes_of(self, pad):
        """The clock buffers that a pad reaches directly."""
        return [CLOCK_PAD[pad]] if pad in CLOCK_PAD else []


def read_pins(text, dev):
    """{port: pin}. `set_io -io_std STANDARD` and `set_vccaux VOLTS` go to the device."""
    pins, standards = {}, set()
    for n, line in enumerate(text.splitlines(), 1):
        line = line.partition("#")[0].strip()
        if not line:
            continue
        volts = re.fullmatch(r"set_vccaux\s+(\d\.\d)", line)
        if volts:
            dev.option("vccaux", volts[1])
            continue
        m = re.fullmatch(rf"set_io\s+(?:-io_std\s+(\w+)\s+)?({ID}(?:\[\d+\])?)\s+([A-Za-z]{{0,2}}\d{{1,3}})", line)
        require(m, f"line {n}: expected set_io [-io_std STANDARD] PORT PIN")
        standard, port, name = m.groups()
        standards.add(standard and standard.upper())
        pin = name.upper()
        pin = "P" + pin if pin.isdigit() else pin
        require(pin in dev.bond, f"line {n}: {dev.package} has no pin {name}")
        pad = dev.bond[pin]
        require(pad.startswith("IOB_") or pad in CLOCK_PAD, f"line {n}: pin {name} is {pad}, not an I/O")
        require(port not in pins and pin not in pins.values(), f"line {n}: duplicate pin or port")
        pins[port] = pin
    require(len(standards) < 2, "give every pad the same -io_std")
    if standards - {None}:
        dev.option("io_std", standards.pop())
    return pins


def synthesize(args, dev, folder, mapping=None):
    """`mapping`: commands that take the place of the plain synth_xilinx run."""
    require(re.fullmatch(ID, args.top), "invalid top")
    commands = []
    for n, file in enumerate(args.source):
        ext = file.suffix.lower()
        require(ext in (".v", ".sv"), "expected standalone Verilog or SystemVerilog")
        (folder / f"s{n}{ext}").write_bytes(file.read_bytes())
        commands.append(f"read_verilog -sv s{n}{ext}")
    commands = open_tristate.resolve(args.yosys, folder, commands, args.top)
    mapping = mapping or [f"synth_xilinx -family {dev.synthesis} -flatten -nowidelut -nosrl -nolutram -nobram "
                          f"-top {args.top}"]
    commands += [f"hierarchy -check -top {args.top}", "proc", "flatten", "write_json early.json", "tribuf -logic",
                 "opt_clean", "check -assert", *mapping, "check -assert", "write_json net.json"]
    (folder / "run.ys").write_text("\n".join(commands) + "\n")
    # Yosys on Windows picks predictable temporary names.
    # Builds that share TEMP can mix their logic.
    done = subprocess.run([args.yosys, "-Q", "-T", "-q", "run.ys"], cwd=folder, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=600,
                          env=dict(os.environ, TEMP=str(folder), TMP=str(folder)))
    if done.returncode:
        lines = [x for x in (done.stdout + done.stderr).splitlines() if "ERROR" in x or "Warning" in x]
        lines = [x for x in lines if "ERROR" in x] or lines
        raise ValueError("Yosys: " + (lines[-1] if lines else f"exit code {done.returncode}"))
    check_drivers(folder, args.top)
    return folder / "net.json"


class Bits:
    """Tile settings, starting from the state of an unused device."""
    def __init__(self, grid):
        self.grid, db = grid, grid.db
        missing = sorted({t.kind for t in grid.tiles if t.rects and t.kind not in db["blank"]})
        require(not missing, f"the unused state of {', '.join(missing)} is not known")
        self.blank = {k: int(v, 16) for k, v in db["blank"].items()}
        self.values = {}

    def put(self, tile, bits, value):
        """`bits` most significant first; ~n is an inverted bit."""
        now = self.values.get(id(tile), (tile, self.blank.get(tile.kind, 0)))[1]
        for k, bit in enumerate(reversed(bits)):
            level = value >> k & 1
            if bit < 0:
                bit, level = ~bit, 1 - level
            now = now & ~(1 << bit) | level << bit
        self.values[id(tile)] = tile, now

    def set(self, tile, bel, name, value):
        item = self.grid.db["tiles"][tile.kind]["bels"][bel]
        if name in item["enum"]:
            bits, names = item["enum"][name]
            self.put(tile, bits, names[value])
        else:
            self.put(tile, item["bits"][name], value)

    def pin(self, tile, bel, pin, inverted, constant=False):
        """The inverter of an input, and its multiplexer for a constant (1 before the inverter)."""
        wire, *flip = self.grid.db["tiles"][tile.kind]["bels"][bel]["in"][pin]
        if constant:
            for target, bits, sources, _ in self.grid.db["tiles"][tile.kind]["mux"]:
                if target == wire:
                    up = next(v for s, v in zip(sources[::2], sources[1::2])
                              if self.grid.db["wires"][s % self.grid.count] == "PULLUP")
                    self.put(tile, bits, up)
        require(flip or not inverted, f"{bel}.{pin} has no inverter")
        if flip:
            self.put(tile, flip, int(inverted))

    def frames(self):
        frames = [0] * self.grid.frames
        for tile in self.grid.tiles + self.grid.parked:
            if tile.rects:
                value = self.values.get(id(tile), (tile, self.blank.get(tile.kind, 0)))[1]
                # The two tiles of a pad share one rectangle, each with bits of its own.
                self.grid.write(tile, self.grid.read(tile, frames) ^ value, frames)
        return frames


def crc_table():
    """CRC-16 (x16 + x15 + x2 + 1), least significant bit first, eight bits at a time."""
    table = []
    for n in range(256):
        for _ in range(8):
            n = n >> 1 ^ 0xA001 if n & 1 else n >> 1
        table.append(n)
    return table


def write_body(grid, frames):
    """Configuration data in the packet order that the maker's tools use."""
    table, words, crc = crc_table(), [0xFFFFFFFF, 0xAA995566], 0
    size = (grid.frame_bits + 31) // 32 + 1
    empty = [0] * size

    def send(register, data, long=False):
        nonlocal crc
        words.append(1 << 29 | 2 << 27 | register << 13 | (0 if long else len(data)))
        if long:
            words.append(2 << 29 | 2 << 27 | len(data))
        words.extend(data)
        for word in data:
            for _ in range(4):
                crc = crc >> 8 ^ table[(crc ^ word) & 255]
                word >>= 8
            tail = (crc ^ register) & 15
            for _ in range(4):
                tail = tail >> 1 ^ 0xA001 if tail & 1 else tail >> 1
            crc = crc >> 4 ^ tail
        if register == 4 and data == [7]:
            crc = 0

    def frame(i):
        value = frames[i] << 32 * (size - 1) - grid.frame_bits
        return [value >> 32 * k & 0xFFFFFFFF for k in reversed(range(size - 1))] + [0]
    main = sum(a >> 25 == 0 for a in grid.far)
    send(4, [7])
    send(11, [size - 1])
    send(9, [0x00803F2D])
    send(6, [0])
    send(4, [9])
    send(1, [0])
    send(4, [1])
    send(2, [w for i in range(main) for w in frame(i)] + empty, True)
    starts = [i for i in range(main, grid.frames) if grid.far[i] >> 9 & 255 == 0]
    for n, i in enumerate(starts):
        send(1, [grid.far[i]])
        end = starts[n + 1] if n + 1 < len(starts) else grid.frames
        send(2, [w for k in range(i, end) for w in frame(k)] + (empty if end < grid.frames else []))
    send(0, [crc])
    crc = 0
    send(4, [3])
    send(2, empty)
    send(4, [5])
    send(5, [0])
    send(0, [crc])
    words += [0] * 4
    return b"".join(w.to_bytes(4, "big") for w in words)


def write_bit(name, part, body):
    """A .bit file. The date is fixed so that equal designs give equal files."""
    raw = bytes.fromhex("00090ff00ff00ff00ff0000001")
    for key, text in zip("abcd", (name, part, "2000/01/01", "00:00:00")):
        data = text.encode() + b"\0"
        raw += key.encode() + len(data).to_bytes(2, "big") + data
    return raw + b"e" + len(body).to_bytes(4, "big") + body


class Design:
    """Packed netlist, its connections and its place on the device."""
    netlist, buffer = packer.Netlist, "BUFGCE"
    homes = [(south, k) for south in (True, False) for k in (0, 1)]  # clock buffers

    def __init__(self, dev, path, top, pins):
        self.dev, self.net = dev, self.netlist(path, top)
        net = self.net
        for label in net.ports:
            require(label in pins, f"port {label} has no pin")
        extra = sorted(set(pins) - set(net.ports))
        require(not extra, f"the design has no port {extra[0] if extra else ''}")
        self.pads = {label: dev.bond[pins[label]] for label in net.ports}
        self.of_bit = {bit: self.pads[label] for label, (_, bit) in net.ports.items()}
        self.clock_buffers(net)
        self.groups, self.stages = self.pack()
        self.slices = [s for g in self.groups for s in g]
        for label, (_, bit) in net.ports.items():
            require(bit not in net.drives or self.pads[label] not in CLOCK_PAD,
                    f"port {label}: clock pin {pins[label]} can only be an input")

    def pack(self):
        return packer.pack(self.net, self.dev.grid.rows - 2, self.dev.room)

    def clock_buffers(self, net):
        """Give the global lines to the clocks that need them most."""
        net.simplify()
        load = {}
        for f in net.flops:
            load[f.clock] = load.get(f.clock, 0) + 1
        order = sorted(net.clocks, key=lambda o: (-load.get(o, 0), o))
        for out in order[len(self.homes):]:
            net.same[out] = net.clocks.pop(out)
        self.buffers, free = {}, list(self.homes)
        pad = {bit: self.of_bit[p] for p, bit in net.reads.items()}
        for direct in (True, False):
            for out in order[:len(self.homes)]:
                near = [h for h in self.dev.homes_of(pad.get(net.bit(net.clocks[out]))) if h in free]
                if out not in self.buffers and (near or not direct):
                    self.buffers[out] = near[0] if near else free[0]
                    free.remove(self.buffers[out])

    def connect(self):
        """Sources and sinks: {bit: (slice or None, pin, node maker)} before placement."""
        self.source, self.sinks = {}, {}
        net = self.net

        def read(bit, *sink):
            if bit not in ("0", "1", None):
                self.sinks.setdefault(bit, []).append(sink)
        for n, s in enumerate(self.slices):
            for h, half in enumerate(s.halves):
                name = "XY"[h]
                if half.table and half.table.out is not None:
                    self.source[half.table.out] = n, name
                if half.sum is not None:
                    self.source[half.sum] = n, name
                if half.carry is not None:
                    self.source[half.carry] = n, name + "B"
                if half.flop:
                    self.source[half.flop.q] = n, name + "Q"
                    if half.direct:
                        read(half.flop.d, n, "B" + name)
                if half.table:
                    pinned = half.data not in (None, "0", "1")
                    for i, bit in enumerate(half.table.ins):
                        read(bit, n, "FG"[h], (1,) if pinned and i == 0 else (2, 3, 4) if pinned else (1, 2, 3, 4), i)
            if s.start is not None:
                read(s.start, n, "BX")
            control = s.control()
            if control:
                clock, _, enable, reset, reverse, _ = control
                read(clock, n, "CLK")
                read(enable, n, "CE")
                read(reset, n, "SR")
                read(reverse, n, "BY")
        for pad, bit in net.reads.items():
            self.source[bit] = None, self.of_bit[pad], "I"
        for pad, (data, off) in net.drives.items():
            if off != "1":
                read(data, None, self.of_bit[pad], "O")
            read(off, None, self.of_bit[pad], "T")
        for out, home in self.buffers.items():
            if out in net.clocks:
                self.source[out] = None, home, "O"
                read(net.clocks[out], None, home, "I")
        # A carry output only counts as a net if something outside the chain reads it.
        for bit in self.sinks:
            require(bit in self.source, f"net {bit} is read but never driven")

    def point(self, pad):
        tile = self.clock_tile(pad) if isinstance(pad, tuple) else self.dev.pad(pad)[0]
        return tile.col, tile.row

    def clock_tile(self, home):
        return self.dev.tiles[self.dev.grid.mid, 0 if home[0] else self.dev.grid.rows - 1]["CLK"]

    def place(self, seed, effort=1.0):
        nets = []
        for bit, sinks in self.sinks.items():
            if bit in self.net.clocks:
                continue
            ends = [self.source[bit], *sinks]
            nets.append(([e[0] for e in ends if e[0] is not None], [self.point(e[1]) for e in ends if e[0] is None]))
        columns, rows, holes = self.area()
        self.site, *cost = packer.place(self.groups, columns, rows, nets, seed, effort, holes)
        return cost

    def area(self):
        """Columns and rows with slices, and the places in them that have none."""
        grid = self.dev.grid
        return [c for c in range(1, grid.columns - 1) if c not in grid.chip["bram"]], list(range(1, grid.rows - 1)), ()

    def tile(self, n):
        col, row, k = self.site[n]
        return self.dev.tiles[col, row]["CLB"], f"SLICE[{k}]"

    def nodes(self, end):
        """The routing nodes of one end of a net."""
        dev = self.dev
        if end[0] is None:
            _, place, pin = end
            if isinstance(place, tuple):
                return (dev.node(self.clock_tile(place), f"{self.buffer}[{place[1]}]", pin),)
            return (dev.node(*dev.pad(place)[:2], pin),)
        tile, bel = self.tile(end[0])
        if end[1] in ("F", "G"):
            return tuple(dev.node(tile, bel, f"{end[1]}{p}") for p in end[2])
        return (dev.node(tile, bel, end[1]),)

    def route(self, router):
        nets = {bit: (self.nodes(self.source[bit])[0], [self.nodes(s) for s in sinks])
                for bit, sinks in self.sinks.items()}
        self.routed = router.route(nets)
        self.input_of = {}
        for bit, sinks in self.sinks.items():
            for sink, end in zip(sinks, self.routed[bit][1]):
                if sink[0] is not None and sink[1] in ("F", "G"):
                    pin = sink[2][self.nodes(sink).index(end)]
                    self.input_of.setdefault((sink[0], sink[1]), {})[pin] = sink[3]

    def write(self, router):
        dev, net = self.dev, self.net
        out = Bits(dev.grid)
        for item in settings(dev.grid, router.classes, self.routed.values()):
            out.put(*item)
        for n, s in enumerate(self.slices):
            tile, bel = self.tile(n)
            self.write_slice(out, tile, bel, n, s)
        for pad, bit in net.reads.items():
            self.write_input(out, self.of_bit[pad], bit in self.sinks)
        table = database()["tables"]["IOB_DATA_" + dev.suffix]
        drive, off = table[f"{STANDARD}_{STRENGTH}"], table["OFF"]
        self.expect = {}
        kind = dev.suffix + "_"
        for pad, bit in list(net.reads.items()) + [(p, None) for p in net.drives]:
            name = self.of_bit[pad]
            if name in CLOCK_PAD:
                continue
            driven, seen = pad in net.drives, pad in net.reads
            want = {"PDRIVE": int((drive if driven else off)["PDRIVE"], 2),
                    "NDRIVE": int((drive if driven else off)["NDRIVE"], 2),
                    kind + "SLEW": int(drive["SLEW_" + SLEW], 2) if driven else 0,
                    kind + "OUTPUT_MISC": int(drive["OUTPUT_MISC"], 2) if driven else 0,
                    kind + "IOSTD_MISC": int(drive["IOSTD_MISC"], 2), "VREF": 0, "READBACK_I": 0,
                    "PULL": "NONE", "IBUF_MODE": "CMOS" if seen else "NONE"}
            self.expect[name] = want
            _, _, iob, bel = dev.pad(name)
            for key, value in want.items():
                out.set(iob, bel, key, value)
        for pad, (data, enable) in net.drives.items():
            ioi, logic, iob, bel = dev.pad(self.of_bit[pad])
            for pin, bit in (("O", data if enable != "1" else "0"), ("T", enable)):
                out.set(ioi, logic, "MUX_" + pin, pin)
                out.set(iob, bel, "MUX_" + pin, pin)
                fixed = bit in ("0", "1")
                out.pin(ioi, logic, pin, bit == "0", fixed)
        for bit, home in self.buffers.items():
            if bit in net.clocks:
                out.pin(self.clock_tile(home), f"BUFGCE[{home[1]}]", "CE", False, True)
        return out.frames()

    def write_input(self, out, name, used):
        if name in CLOCK_PAD:
            tile, bel = self.dev.pad(name)
            out.set(tile, bel, "IBUF_MODE", "CMOS")
            out.set(tile, bel, "DELAY", 0)
        else:
            tile, bel = self.dev.pad(name)[:2]
            out.set(tile, bel, "I_DELAY_ENABLE", 0)

    def write_slice(self, out, tile, bel, n, s):
        put = lambda name, value: out.set(tile, bel, name, value)
        for h, half in enumerate(s.halves):
            f, x = "FG"[h], "XY"[h]
            if half.table:
                pins, init = self.input_of.get((n, f), {}), 0
                for index in range(16):
                    old = sum((index >> pin - 1 & 1) << i for pin, i in pins.items())
                    init |= (half.table.init >> old & 1) << index
                put(f, init)
            if half.sum is not None or (half.table and half.table.out is not None):
                put(f"{f}{x}MUX", f + "XOR" if half.sum is not None else f)
            if half.select == "one" or half.carry is not None:
                put("CYSEL" + f, f if half.select == "table" else "CONST_1")
            if half.flop:
                put(f"D{x}MUX", "B" + x if half.direct else x)
                put(f"FF{x}_INIT", half.flop.start)
                if half.direct:
                    out.pin(tile, bel, "B" + x, half.flop.d == "0", half.flop.d in ("0", "1"))
        if any(h.select for h in s.halves):
            put("YBMUX", "GCY")
            data = {h.data for h in s.halves if h.carry is not None} - {None}
            if data:
                constant = data & {"0", "1"}
                put("CY0", "CONST_" + constant.pop() if constant else "F1_G1")
            put("CYINIT", "CIN" if s.start is None else "BX")
            if s.start is not None:
                out.pin(tile, bel, "BX", s.start == "0", s.start in ("0", "1"))
        control = s.control()
        if control:
            _, falling, enable, reset, reverse, sync = control
            sync = next((h.flop.control()[5] for h in s.halves if h.flop and h.flop.control()[5] is not None), sync)
            out.pin(tile, bel, "CLK", falling)
            out.pin(tile, bel, "CE", enable == "0", enable in ("0", "1"))
            out.pin(tile, bel, "SR", reset == "0", reset == "0")
            put("FF_LATCH", 0)
            put("FF_SR_ENABLE", 1)
            put("FF_SR_SYNC", int(bool(sync)))
            put("FF_REV_ENABLE", int(reverse != "0"))
            if reverse != "0":
                out.pin(tile, bel, "BY", False)

    def names(self):
        """{decoded cell: netlist bit}"""
        result = {}
        for n, s in enumerate(self.slices):
            tile, bel = self.tile(n)
            site = f"X{tile.col}Y{tile.row}.{bel}."
            for h, half in enumerate(s.halves):
                f, x = "FG"[h], "XY"[h]
                for suffix, bit in ((f, half.table and half.table.out), (f + "XOR", half.sum), (f + "CY", half.carry),
                                    ("FF" + x, half.flop and half.flop.q)):
                    if bit is not None:
                        result[site + suffix] = bit
        for out, home in self.buffers.items():
            if out in self.net.clocks:
                tile = self.clock_tile(home)
                result[f"X{tile.col}Y{tile.row}.{self.buffer}[{home[1]}]"] = out
        return result


def verify(dev, raw, design, path, top):
    """Decode the finished bytes and compare them with the synthesized netlist."""
    header, body = decode.read_header(raw)
    require(decode.part_of(header["b"]) == (dev.name.lower(), dev.package.lower()), "the header names another part")
    grid = virtex_grid(dev.name.lower())
    frames, _ = decode.read_frames(grid, decode.read_packets(body))
    image = decode.Image(grid, frames)
    left = image.leftovers()
    require(not left, f"{len(left)} tiles hold unexplained settings, first {left[0][0] if left else ''}")
    compare = open_virtex_check.Compare(open_virtex_check.Synth(path, top), image, design.names(), design.pads)
    registers = compare.run(design.expect)
    require(registers == sum(bool(h.flop) for s in design.slices for h in s.halves), "a flip-flop is missing")
    return compare.checked


def build(args, kit=sys.modules[__name__]):
    """`kit` is the module of the device family: open_spartan3.py has one of its own."""
    clock, spent = time.perf_counter(), {}

    def lap(name):
        nonlocal clock
        now = time.perf_counter()
        spent[name] = round(spent.get(name, 0) + now - clock, 3)
        clock = now
    dev = kit.Device(args.device)
    pins = read_pins(args.pcf.read_text(encoding="utf-8-sig"), dev)
    require(not args.out.exists(), f"{args.out} exists already")
    lap("startup")
    with tempfile.TemporaryDirectory() as tmp:
        path = getattr(kit, "synthesize", synthesize)(args, dev, Path(tmp))
        lap("synthesis")
        getattr(kit, "Synth", open_virtex_check.Synth)(path, args.top)  # refuses loops, on which packing would not end
        design = kit.Design(dev, path, args.top, pins)
        design.connect()
        lap("packing")
        failure = None
        for attempt in range(3):
            start, end = design.place(attempt + 1, 1.0 + attempt)
            lap("placement")
            router = kit.Router(dev.grid)
            try:
                design.route(router)
                failure = None
            except ValueError as exc:
                failure = exc
            lap("routing")
            if not failure or router.hopeless():
                break
        if failure:
            raise failure
        frames = design.write(router)
        raw = write_bit(args.top, (dev.name[2:] + dev.package).lower(), kit.write_body(dev.grid, frames))
        lap("writing")
        checked = kit.verify(dev, raw, design, path, args.top)
        lap("readback")
    halves = [h for s in design.slices for h in s.halves]
    source = kit.database()["source"]
    report = dict(part=dev.part, family=dev.family, device=dev.name, package=dev.package,
                  sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw), slices=len(design.slices),
                  slices_available=dev.room,
                  luts=sum(bool(h.table and (h.table.ins or h.select)) for h in halves),
                  registers=sum(bool(h.flop) for h in halves), carry_stages=design.stages,
                  global_clocks=sum(o in design.net.clocks for o in design.buffers),
                  inputs=len(design.net.reads), outputs=len(design.net.drives), nets=len(design.sinks),
                  wires=sum(len(p) for p, _ in design.routed.values()), routing_rounds=router.turns,
                  wire_length=dict(first=start, final=end), functions_checked=checked, pins=pins, pads=design.pads,
                  io_standard=dev.io_standard, seconds=spent, database=source,
                  timing="none: the database has no delay data", status="unverified on hardware")
    report.update(getattr(design, "extra", {}))
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    (args.out / "design.bit").write_bytes(raw)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--pcf", type=Path, required=True)
    parser.add_argument("--top", required=True)
    parser.add_argument("--yosys", required=True)
    parser.add_argument("--out", type=Path, required=True)
    try:
        print(json.dumps(build(parser.parse_args())))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"Virtex: {exc}")
