#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Verilog to Xilinx Spartan-3, 3E, 3A, 3AN and 3A DSP .bit files. Python and Yosys only.

Tile bits, wires and package pins come from Project Combine (0BSD), imported by
open_spartan3_tables.py. Packing, placement and routing are those of open_virtex.py.
The finished file is decoded again by open_spartan3_decode.py and compared with the
synthesized netlist by open_virtex_check.py before it is kept.
"""
import argparse
import csv
from functools import partial
import gc
import json
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_spartan3_blocks as blocks
import open_spartan3_decode as decode
from open_spartan3_grid import columns_of, database, pads_of, spartan3_grid
from open_spartan3_route import FastRouter, UNSEEN
import open_virtex
from open_virtex import require
import open_virtex_check
import open_virtex_pack as packer
import open_virtex_route

PARTS = Path(__file__).resolve().parents[1] / "lib/open_spartan3.tsv"
SYNTHESIS = {"Spartan-3": "xc3s", "Spartan-3E": "xc3se", "Spartan-3A": "xc3sa", "Spartan-3AN": "xc3sa",
             "Spartan-3A DSP": "xc3sda"}
STRENGTH, SLEW = 12, "SLOW"
# Registers as the maker's tools write them without options. COR0 of Spartan-3 is that of the versions since 2009.
COR0 = {"spartan3": 0x40003FE5, "spartan3e": 0x31E5}
START = {"COR2": 0x9EE, "CCLK_FREQUENCY": 0x3C0F, "COR1": 0x2F00, "MASK": 0xFFCF, "CTL0": 0x81, "POWERDOWN": 0x881,
         "HC_OPT": 0x1F, "PU_GWE": 5, "PU_GTS": 4, "MODE": 14, "GENERAL1": 0, "GENERAL2": 0, "SEU_OPT": 0x18F2,
         "RBCRC_SW": 0}
COST = {"DBL": 1.0, "HEX": 1.6, "LH": 3.0, "LV": 3.0, "OMUX": 0.4, "GCLK": 0.1, "DCM": 50.0}
MARGIN, CAP = 3, 8.0  # keep the search for the last few nets of a full device short, see Router
# Inputs end a path, except the wire that leads from the array to a clock buffer.
ENDS = tuple("IMUX_" + x for x in ("DATA", "FAN", "CLK", "SR", "CE", "IOCLK", "BUFG_SEL", "BUFG_CLK[", "MULT")) + ("PULLUP",)


def parts():
    with PARTS.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


class Device:
    def __init__(self, code, standard="LVCMOS33", vccaux=None):
        text = re.sub(r"[^A-Z0-9]", "", code.upper())
        found = None
        for row in parts():
            # XC3S200-FT256, XC3S200-4FTG256C, xc3s200ft256; G stands for lead-free
            package = re.fullmatch(r"([A-Z]+)(\d+)", row["package"])
            lead = package[1] if package[1].endswith("G") else package[1] + "G?"
            match = re.fullmatch(row["device"] + r"(\d?Q?)" + lead + package[2] + r"([CIQ]?)", text)
            if match and match[1] in ("", *row["speeds"].split(",")):
                found = row
        require(found, f"{code} is not a supported part; choose one from lib/open_spartan3.tsv such as XC3S200-FT256")
        self.part, self.family, self.name, self.package = (found[k] for k in ("part", "family", "device", "package"))
        db = database()
        self.grid = spartan3_grid(self.name.lower())
        bond = db["bonds"][db["devices"][self.name.lower()]["bonds"][self.package.lower()]]["pins"]
        self.bond = {pin.upper(): pad for pin, pad in bond.items()}
        self.synthesis = SYNTHESIS[self.family] + " -nodsp"
        self.set_pads(standard, vccaux)
        self.pads, self.tiles = pads_of(self.grid), {}
        for tile in self.grid.tiles:
            self.tiles.setdefault((tile.col, tile.row), {})[tile.kind.partition("_")[0]] = tile
        self.room = 4 * sum(t.kind == "CLB" for t in self.grid.tiles)
        # Wires behind a programmable inverter: {(tile kind, wire): (wire before it, bit)}
        self.inverters = {(kind, target): (source, bit) for kind, info in db["tiles"].items()
                          for target, source, bit in info["inv"]}
        self.inverted = {target % self.grid.count for _, target in self.inverters}
        self.find_homes()

    def set_pads(self, standard, vccaux):
        new = self.grid.new
        require(standard in ("LVCMOS33", "LVCMOS25"), "the I/O standard must be LVCMOS33 or LVCMOS25")
        require(new or vccaux in (None, "2.5"), f"{self.family} has a fixed VCCAUX of 2.5 V")
        # 3AN needs 3.3 V for its internal flash memory; the others default to 2.5 V as in the maker's tools.
        self.vccaux = vccaux or ("3.3" if self.family == "Spartan-3AN" else "2.5")
        require(self.vccaux in ("2.5", "3.3"), "VCCAUX must be 2.5 or 3.3")
        require(self.family != "Spartan-3AN" or self.vccaux == "3.3", "Spartan-3AN needs a VCCAUX of 3.3 V")
        self.standard = standard
        self.io_standard = f"{standard} {STRENGTH} mA {SLEW}" + (f", VCCAUX {self.vccaux} V" if new else "")

    def option(self, name, value):
        """A setting from the PCF, for all pads."""
        given = self.vccaux if self.grid.new else None
        self.set_pads(value if name == "io_std" else self.standard, value if name == "vccaux" else given)

    def pad(self, name):
        """(logic tile, its block, pad tile, its block)"""
        iob, buffer, ioi, logic = self.pads[name]
        return ioi, logic, iob, buffer

    def find_homes(self):
        """The clock buffers (south, number) that each pad reaches without general wires."""
        self.near, grid = {}, self.grid
        for south in (True, False):
            tile = self.tiles[grid.clk, 0 if south else grid.rows - 1]["CLK"]
            for target, _, sources, _ in grid.db["tiles"][tile.kind]["mux"]:
                name = grid.db["wires"][target % grid.count]
                if name.startswith("IMUX_BUFG_CLK["):
                    for source in sources[::2]:
                        cell, wire = divmod(source, grid.count)
                        pad = re.fullmatch(r"OUT_CLKPAD\[(\d)\]", grid.db["wires"][wire])
                        if pad:
                            col = tile.cells[cell] % grid.columns
                            self.near.setdefault(f"IOB_{'S' if south else 'N'}{col}_{pad[1]}", []).append(
                                (south, int(name[-2])))

    def homes_of(self, pad):
        return self.near.get(pad, [])

    def before(self, tile, wire):
        """(tile, wire, bit) in front of the programmable inverter of a wire, or None."""
        if wire % self.grid.count in self.inverted:
            for other, slot in self.grid.at[tile.cells[wire // self.grid.count]]:
                found = self.inverters.get((other.kind, slot * self.grid.count + wire % self.grid.count))
                if found:
                    return other, *found
        return None

    def node(self, tile, bel, pin):
        """The wire to route to. IOI and clock buffer pins have a number; the first one is used."""
        if bel.startswith(("IOI", "BUFGMUX")):
            pin = {"O": "O1", "T": "T1"}.get(pin, pin) if bel[0] == "I" else {"I": "I0"}.get(pin, pin)
        item = self.grid.db["tiles"][tile.kind]["bels"][bel]
        wire = item["in"][pin][0] if pin in item["in"] else item["out"][pin][0]
        found = self.before(tile, wire)
        return self.grid.wire_node(*found[:2]) if found else self.grid.wire_node(tile, wire)


class Bits(open_virtex.Bits):
    def __init__(self, dev):
        super().__init__(dev.grid)
        self.dev = dev

    def pin(self, tile, bel, pin, inverted, constant=False):
        """The inverter of an input, and its multiplexer for a constant (1 before the inverter)."""
        wire, *flip = self.grid.db["tiles"][tile.kind]["bels"][bel]["in"][pin]
        found = self.dev.before(tile, wire)
        if found:
            tile, wire, bit = found
            flip = [bit]
        if constant:
            for other, slot in self.grid.at[tile.cells[wire // self.grid.count]]:
                number = slot * self.grid.count + wire % self.grid.count
                for target, bits, sources, _ in self.grid.db["tiles"][other.kind]["mux"]:
                    if target == number:
                        self.put(other, bits, next(v for s, v in zip(sources[::2], sources[1::2])
                                                   if self.grid.db["wires"][s % self.grid.count] == "PULLUP"))
        require(flip or not inverted, f"{bel}.{pin} has no inverter")
        if flip:
            self.put(tile, flip, int(inverted))

    def settings(self, tile, bel, changes):
        """All settings of a block: those in `changes`, 0 or its name for the rest. Returns them."""
        item, result = self.grid.db["tiles"][tile.kind]["bels"][bel], {}
        for name in item["bits"]:
            result[name] = changes.get(name, 0)
        for name, (_, values) in item["enum"].items():
            result[name] = changes.get(name) or next(k for k, v in values.items() if v == 0)
        for name, value in result.items():
            self.set(tile, bel, name, value)
        return result


def write_body(grid, frames, registers=None):
    """Configuration data in the packet order that the maker's tools use."""
    code = int(grid.db["devices"][grid.device]["data"]["IDCODE"], 2)
    return (write_new if grid.new else write_old)(grid, frames, code, registers or {})


def write_old(grid, frames, code, registers):
    words, crc = [0xFFFFFFFF, 0xAA995566], 0
    size = grid.frame_bits // 32

    def send(register, data):
        nonlocal crc
        words.append(1 << 29 | 2 << 27 | register << 13 | (len(data) if register != 2 else 0))
        if register == 2:
            words.append(2 << 29 | 2 << 27 | len(data))
        words.extend(data)
        crc = 0 if register == 4 and data == [7] else decode.checksum_old(crc, register, data)
    send(4, [7])
    send(11, [size - 1])
    send(9, [registers.get("COR0", COR0[grid.chip["kind"]])])
    send(14, [code])
    send(6, [0])
    send(4, [9])
    send(1, [0])
    send(4, [1])
    send(2, [f >> 32 * k & 0xFFFFFFFF for f in [*frames, 0] for k in reversed(range(size))])
    words.append(crc)  # this checksum has no header
    crc = 0
    send(4, [10])
    send(4, [3])
    words += [1 << 29] * size
    send(4, [5])
    send(5, [0])
    send(0, [crc])
    crc = 0
    send(4, [13])
    words += [1 << 29] * 4
    return b"".join(w.to_bytes(4, "big") for w in words)


def write_new(grid, frames, code, registers):
    words, crc, value = [0xFFFF] * 16 + [0xAA99], 0, {**START, **registers}
    size, number = grid.frame_bits // 16, {name: n for n, name in decode.NEW.items()}
    off = value["COR1"] >> 4 & 1

    def send(name, data):
        nonlocal crc
        register = number[name]
        if name == "FDRI":
            words.extend((2 << 13 | 2 << 11 | register << 5, len(data) >> 16, len(data) & 0xFFFF))
        else:
            words.append(1 << 13 | 2 << 11 | register << 5 | len(data))
        words.extend(data)
        crc = 0 if name == "CMD" and data == [7] else decode.checksum_new(crc, register, data)

    def check():
        now = decode.OFF_NEW if off else crc
        words.extend((1 << 13 | 2 << 11 | 2, now >> 16, now & 0xFFFF))
    send("CMD", [7])
    words.append(0x2000)
    send("COR2", [value["COR2"]])
    send("CCLK_FREQUENCY", [value["CCLK_FREQUENCY"]])
    send("FLR", [size - 1])
    send("COR1", [value["COR1"]])
    send("IDCODE", [code >> 16, code & 0xFFFF])
    for name in ("MASK", "CTL0", "POWERDOWN", "HC_OPT", "PU_GWE", "PU_GTS", "MODE", "GENERAL1", "GENERAL2", "SEU_OPT"):
        send(name, [value[name]])
    send("RBCRC_SW", [value["RBCRC_SW"] >> 16, value["RBCRC_SW"] & 0xFFFF])
    send("FAR", [0, 0])
    send("CMD", [1])
    send("FDRI", [f >> 16 * k & 0xFFFF for f in [*frames, 0] for k in reversed(range(size))])
    check()
    send("CMD", [10])
    send("CMD", [3])
    words += [0x2000] * 4
    send("CMD", [5])
    send("MASK", [value["CTL0"]])
    send("CTL0", [value["CTL0"]])
    check()
    send("CMD", [13])
    words += [0x2000] * 16
    return b"".join(w.to_bytes(2, "big") for w in words)


class Flop(packer.Flop):
    def control(self):
        """Each register has its own start and reset values, so only the wires have to agree."""
        return (self.clock, self.falling, self.enable, self.reset, "0", self.sync if self.reset != "0" else None)


class Netlist(packer.Netlist):
    flop = Flop


class Design(open_virtex.Design):
    """Slices 0 and 2 of a cell are one stack of the packer, slices 1 and 3 the other one."""
    netlist, buffer = Netlist, "BUFGMUX"
    homes = [(south, k) for south in (True, False) for k in range(4)]

    def __init__(self, dev, path, top, pins):
        super().__init__(dev, path, top, pins)
        for label, (_, bit) in self.net.ports.items():
            iob, buffer, *_ = dev.pads[self.pads[label]]
            require(bit not in self.net.drives or "OUTPUT_ENABLE" in dev.grid.db["tiles"][iob.kind]["bels"][buffer]["bits"],
                    f"port {label}: pin {pins[label]} can only be an input")

    def pack(self):
        return packer.pack(self.net, 2 * (self.dev.grid.rows - 2), self.dev.room, True)

    def connect(self):
        """A clock pad has a wire of its own to the clock buffers beside it."""
        super().connect()
        pad = {bit: self.of_bit[p] for p, bit in self.net.reads.items()}
        for out, home in self.buffers.items():
            bit = self.net.clocks.get(out)
            if home in self.dev.homes_of(pad.get(bit)):
                sink = None, home, "I"
                self.sinks[bit].remove(sink)
                if not self.sinks[bit]:
                    del self.sinks[bit]
                key = f"{pad[bit]} to clock buffer"
                self.source[key] = None, pad[bit], "CLKPAD"
                self.sinks.setdefault(key, []).append(sink)

    def place(self, seed, effort=1.0):
        """Up to twice the usual moves for a medium design: they cost less time than longer routes would."""
        more = 1.0 if len(self.slices) >= packer.LARGE else min(2.0, max(1.0, 220 * len(self.slices) / 160000))
        return super().place(seed, effort * more)

    def area(self):
        grid = self.dev.grid
        columns = [c for c, (kind, _) in enumerate(columns_of(grid.chip)) if kind == "clb"]
        rows = [r + half for r in range(1, grid.rows - 1) for half in (0.0, 0.5)]
        holes = {(c, r) for c in columns for r in rows if "CLB" not in self.dev.tiles.get((c, int(r)), ())}
        return columns, rows, holes

    def clock_tile(self, home):
        return self.dev.tiles[self.dev.grid.clk, 0 if home[0] else self.dev.grid.rows - 1]["CLK"]

    def tile(self, n):
        col, row, k = self.site[n]
        return self.dev.tiles[col, int(row)]["CLB"], f"SLICE[{k + 2 * (row != int(row))}]"

    def write(self, router):
        dev, net = self.dev, self.net
        out = Bits(dev)
        for item in open_virtex_route.settings(dev.grid, router.classes, self.routed.values()):
            out.put(*item)
        for n, s in enumerate(self.slices):
            self.write_slice(out, *self.tile(n), n, s)
        self.expect = {}
        for pad in dict.fromkeys([*net.reads, *net.drives]):
            if not isinstance(pad, blocks.Pin):
                self.write_pad(out, pad)
        self.write_blocks(out)
        for bit, home in self.buffers.items():
            if bit in net.clocks:  # selects input 0
                out.pin(self.clock_tile(home), f"BUFGMUX[{home[1]}]", "S", True, True)
        return out.frames()

    def write_blocks(self, out):
        pass

    def write_pad(self, out, pad):
        dev, name = self.dev, self.of_bit[pad]
        iob, buffer, ioi, logic = dev.pads[name]
        driven, table = pad in self.net.drives, database()["tables"]["IOB_DATA"]
        early = dev.grid.wide and not dev.grid.new
        put = {"PULL": "NONE", "DCIUPDATEMODE_ASREQUIRED": 1, "SUSPEND": "_3STATE"}
        # Rest state of the registers and delays, as the maker's tools leave them.
        rest = {k: 1 for k in ("FFI1_INIT", "FFI1_SRVAL", "FFI2_INIT", "FFI2_SRVAL", "FFO1_SRVAL", "FFO2_SRVAL", "FFO_INIT",
                               "FFT1_SRVAL", "FFT2_SRVAL", "FFT_INIT")}
        delay = {"DELAY_COMMON": 1, "I_DELAY": 7, "IQ_DELAY": 3}
        if pad in self.net.reads:
            put["IBUF_ENABLE"] = 1  # only pads without an output have this bit
            put["IBUF_MODE"] = "CMOS_HV" if early else "CMOS" if not dev.grid.new else \
                "CMOS_VCCO" if dev.standard == "LVCMOS25" and dev.vccaux == "3.3" else "CMOS_VCCAUX"
        if driven:
            data, enable = self.net.drives[pad]
            slew = table["SLEW_SLOW_3V3" if dev.standard == "LVCMOS33" else "SLEW_SLOW_LV"]
            row = {**slew, **table[dev.standard], **table[f"{dev.standard}_{STRENGTH}"]}
            side = "S3A_SN_" if name[4] in "SN" else "S3A_WE_"
            put.update({k: int(row[k], 2) for k in row if k.startswith("S3E_" if early else "S3_")})
            put.update(OUTPUT_ENABLE=3, S3A_PSLEW=int(row["S3A_PSLEW"], 2),
                       S3A_NSLEW=int(row[f"S3A_{dev.vccaux.replace('.', 'V')}_NSLEW"], 2),
                       S3A_PDRIVE=int(row[side + "PDRIVE"], 2), S3A_NDRIVE=int(row[side + "NDRIVE"], 2))
            rest.update(MUX_O="O1", MUX_T="T1")
            for pin, bit in (("O1", data if enable != "1" else "0"), ("T1", enable)):
                out.pin(ioi, logic, pin, bit == "0", bit in ("0", "1"))
        found = out.settings(iob, buffer, {**put, **delay})
        found.update(("IOI." + k, v) for k, v in out.settings(ioi, logic, {**rest, **delay}).items())
        self.expect[name] = found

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
            if half.carry is not None and half.data is not None:
                put("CY0" + f, "CONST_" + half.data if half.data in ("0", "1") else f + "1")
            if half.flop:
                put(f"D{x}MUX", "B" + x if half.direct else x)
                put(f"FF{x}_INIT", half.flop.start)
                put(f"FF{x}_SRVAL", half.flop.value)
                if half.direct:
                    out.pin(tile, bel, "B" + x, half.flop.d == "0", half.flop.d in ("0", "1"))
        if any(h.select for h in s.halves):
            put("CYINIT", "CIN" if s.start is None else "BX")
            if s.start is not None:
                out.pin(tile, bel, "BX", s.start == "0", s.start in ("0", "1"))
        if int(bel[6]) % 2 == 0:  # no memory here; SR is a set/reset, not a write enable
            put("F_RAM_ENABLE", 0)
            put("G_RAM_ENABLE", 0)
            put("FF_SR_ENABLE", 1)
        control = s.control()
        if control:
            _, falling, enable, reset, _, _ = control
            sync = next((h.flop.control()[5] for h in s.halves if h.flop), None)
            out.pin(tile, bel, "CLK", falling)
            out.pin(tile, bel, "CE", enable == "0", enable in ("0", "1"))
            out.pin(tile, bel, "SR", reset == "0", reset == "0")
            put("FF_SR_SYNC", int(bool(sync)))


class BlockDesign(Design):
    """A design that may use block RAM and multipliers."""
    netlist = blocks.netlist_class(Netlist)

    def clock_buffers(self, net):
        zeros = net.join(self.dev.grid)
        for pin in [*net.reads, *net.drives]:
            if isinstance(pin, blocks.Pin):
                self.of_bit[pin] = pin
        self.zeros, self.blocks = zeros, blocks.Blocks(self.dev, net)
        kinds = [b.kind for b in net.blocks.values()]
        ports = lambda table: sum(not isinstance(p, blocks.Pin) for p in table)
        self.extra = dict(inputs=ports(net.reads), outputs=ports(net.drives), block_rams=kinds.count("RAM"),
                          multipliers=kinds.count("MULT"))
        super().clock_buffers(net)

    def pack(self):
        groups, stages = super().pack()
        if self.zeros:
            groups.append([packer.Slice(packer.Half(packer.Table(blocks.ZERO, [], 0)))])
        return groups, stages

    def point(self, pad):
        if isinstance(pad, blocks.Pin):
            tile = self.blocks.site[pad.block]
            return tile.col, tile.row + 1.5
        return super().point(pad)

    def place(self, seed, effort=1.0):
        """With blocks: place them for the pads, then the slices, then both again."""
        if not self.net.blocks:
            return super().place(seed, effort)
        nets = {bit: [self.source[bit], *sinks] for bit, sinks in self.sinks.items() if bit not in self.net.clocks}
        self.blocks.spread(nets, lambda end: None if end[0] is not None else self.point(end[1]))
        for part in (0.4, 0.8):
            cost = super().place(seed, effort * part)
            if part < 0.8:
                self.blocks.spread(nets, lambda end: self.site[end[0]][:2] if end[0] is not None else self.point(end[1]))
        return cost

    def nodes(self, end):
        if isinstance(end[1], blocks.Pin):
            pin = end[1]
            return (self.blocks.node(self.blocks.site[pin.block], self.net.blocks[pin.block], pin.pin),)
        return super().nodes(end)

    def write_blocks(self, out):
        self.blocks.write(out)

    def names(self):
        result = super().names()
        for pin, bit in self.net.reads.items():
            if isinstance(pin, blocks.Pin):
                result[f"{self.blocks.label(pin.block)}.{pin.pin}"] = bit
        return result


def synthesize(args, dev, folder, smallest, cost):
    return open_virtex.synthesize(args, dev, folder, blocks.synthesis(dev, args.top, folder, smallest, cost))


def verify(dev, raw, design, path, top):
    """Decode the finished bytes and compare them with the synthesized netlist."""
    grid, frames, registers, header, _ = decode.load(raw)
    require(decode.part_of(header["b"], grid.db) == (dev.name.lower(), dev.package.lower()), "the header names another part")
    require("debug" not in registers and not registers["compressed"], "the image has another format")
    expect = {k: v for k, v in START.items() if k != "MASK"} if grid.new else \
        {"COR0": COR0[grid.chip["kind"]], "CTL0": 0, "MASK": 0}
    for name, value in expect.items():
        require(registers[name] == value, f"register {name} is {registers[name]:X}")
    require(not any(grid.read(t, frames) for t in grid.tiles if t.kind in UNSEEN), "a tile that must stay unused is in use")
    image = decode.Image3(grid, frames)
    require(not image.memory, f"slices {sorted(image.memory)[:3]} are in memory mode")
    left = image.leftovers()
    require(not left, f"{len(left)} tiles hold unexplained settings, first {left[0][0] if left else ''}")
    sites = {design.blocks.label(name): name for name in design.net.blocks}
    compare = blocks.Compare(blocks.Synth(path, top), image, design.names(), design.pads, sites, grid)
    count = compare.run(design.expect)
    require(count == sum(bool(h.flop) for s in design.slices for h in s.halves), "a flip-flop is missing")
    return compare.checked


def build(args):
    """If a design wants more blocks than the device has, more of its products and memories become slices."""
    collect = gc.isenabled()
    gc.disable()  # millions of small tuples and no cycles: about a tenth of the time for a large design
    try:
        return build_with_blocks(args)
    finally:
        if collect:
            gc.enable()


def build_with_blocks(args):
    smallest, cost, failure = [9, 14, 20, 28, None], [1.0, 0.25, 0.0625], None
    while smallest and cost:
        kit = SimpleNamespace(Device=partial(Device, standard=getattr(args, "io_standard", "LVCMOS33"),
                                             vccaux=getattr(args, "vccaux", None)),
                              Design=BlockDesign, Router=partial(FastRouter, avoid=ENDS, cost=COST, margin=MARGIN, cap=CAP),
                              write_body=write_body, verify=verify, database=database, Synth=blocks.Synth,
                              synthesize=partial(synthesize, smallest=smallest[0], cost=cost[0]))
        try:
            return open_virtex.build(args, kit)
        except blocks.DoesNotFit as exc:
            failure = exc
            if exc.what == "RAM":
                cost.pop(0)
            else:
                smallest = [None] if exc.never and smallest[0] else smallest[1:]
    raise failure


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--pcf", type=Path, required=True)
    parser.add_argument("--top", required=True)
    parser.add_argument("--yosys", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--io-standard", default="LVCMOS33", help="LVCMOS33 (default) or LVCMOS25, for all pins")
    parser.add_argument("--vccaux", help="2.5 or 3.3, Spartan-3A only; it changes the slew setting of outputs")
    try:
        print(json.dumps(build(parser.parse_args())))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"Spartan-3: {exc}")
