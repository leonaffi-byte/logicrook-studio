# SPDX-License-Identifier: MPL-2.0
"""RAMB16 and MULT18X18 pin assignments and checks, following Project Combine
docs/src/virtex2/bram.md. One function per tile avoids the shared input pins.
"""
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from open_spartan3 import Netlist as Logic
from open_virtex import require
from open_virtex_check import Synth
from open_virtex_pack import Half, Slice, Table

RAM = re.compile(r"RAMB16_S(1|2|4|9|18|36)(?:_S(1|2|4|9|18|36))?")
ZERO = -1


class NoRoom(ValueError):
    """The design asks for more blocks than the device has."""


@dataclass(frozen=True)
class Pin:
    block: str
    pin: str


class Block:
    def __init__(self, kind, params, pins):
        self.inputs, self.outputs, self.values = {}, {}, {}
        self.bel = "MULT" if kind == "MULT18X18" else "BRAM"

        def bus(port, width):
            v = pins.get(port, [])
            bits = v if isinstance(v, list) else [v]
            require(len(bits) == width, f"{kind}.{port}: expected {width} bits")
            return ["1" if b == "x" else b for b in bits]

        def vector(table, name, source, width, offset=0):
            if source not in pins and table is self.outputs:
                return
            for i, bit in enumerate(bus(source, width)):
                table[f"{name}[{offset + i}]"] = bit

        if self.bel == "MULT":
            require(not params, "unsupported multiplier attributes")
            for port in "AB":
                vector(self.inputs, port, port, 18)
            vector(self.outputs, "P", "P", 36)
            self.values["PREG"] = 0
            return

        def value(name):
            return int(params.get(name, "0").replace("x", "0"), 2)

        match = RAM.fullmatch(kind)
        require(match, f"unsupported memory {kind}")
        known = set()
        for key, prefix, count in (("DATA", "INIT_", 64), ("DATAP", "INITP_", 8)):
            names = [f"{prefix}{i:02X}" for i in range(count)]
            self.values[key] = sum(value(n) << (256 * i) for i, n in enumerate(names))
            known.update(names)
        self.values["SAVEDATA"] = 0
        for port, width in zip("AB", match.groups()):
            if not width:
                for k in ("CLK", "EN", "RST"):
                    self.inputs[k + port] = "0"
                self.inputs["WEB[0]"] = "0"
                self.values.update(DATA_WIDTH_B="_1", WRITE_MODE_B="WRITE_FIRST", INIT_B=0, SRVAL_B=0)
                continue
            suffix = port if match[2] else ""
            size = int(width)
            parity = size // 9
            data = size - parity
            shift = data.bit_length() - 1
            self.values["DATA_WIDTH_" + port] = "_" + width
            suffix_param = "_" + suffix if suffix else ""
            mode = "WRITE_MODE" + suffix_param
            self.values["WRITE_MODE_" + port] = params.get(mode, "WRITE_FIRST")
            known.add(mode)
            for attr in ("INIT", "SRVAL"):
                key = attr + suffix_param
                known.add(key)
                v = value(key)
                self.values[attr + "_" + port] = (v >> data << 32) | (v & ((1 << data) - 1))
            for pin, name in (("CLK", "CLK"), ("EN", "EN"), ("SSR", "RST"), ("WE", "WE")):
                target = name + port + ("[0]" if name == "WE" else "")
                self.inputs[target] = bus(pin + suffix, 1)[0]
            vector(self.inputs, "ADDR" + port, "ADDR" + suffix, 14 - shift, shift)
            for group, signals in (("DI", self.inputs), ("DO", self.outputs)):
                vector(signals, group + port, group + suffix, data)
                if parity:
                    vector(signals, group + "P" + port, group + "P" + suffix, parity)
        require(not set(params) - known, f"{kind}: unsupported attributes {sorted(set(params) - known)}")


class Netlist(Logic):
    def __init__(self, path, top):
        self.blocks = {}
        super().__init__(path, top)

    def accept(self, name, kind, setting, pins):
        if not RAM.fullmatch(kind) and kind != "MULT18X18":
            return super().accept(name, kind, setting, pins)
        block = self.blocks[name] = Block(kind, setting, pins)
        # Expose block boundaries to the logic packer as independent sources and sinks.
        for pin, bit in block.outputs.items():
            self.reads[Pin(name, pin)] = bit
        for pin, bit in block.inputs.items():
            self.drives[Pin(name, pin)] = bit, "0"


def logic_synth(path, top):
    """Read back the logic separately from the block boundaries, checking for
    combinational feedback through multipliers before invoking the packer.
    """
    module = json.loads(path.read_text())["modules"][top]
    hard = {}
    for name, cell in list(module["cells"].items()):
        kind = cell["type"]
        if RAM.fullmatch(kind) or kind == "MULT18X18":
            hard[name] = Block(kind, cell.get("parameters", {}), cell["connections"])
            del module["cells"][name]
    logic = path.with_name("logic.json")
    logic.write_text(json.dumps({"modules": {top: module}}))
    synth = Synth(logic, top)
    products = {}
    for block in hard.values():
        if block.bel == "MULT":
            for bit in block.outputs.values():
                products[bit] = ("mult", 0, list(block.inputs.values()))
    synth.driver.update(products)
    synth.no_loops()
    for bit in products:
        del synth.driver[bit]
    return synth, hard


def assign(design, net):
    g = design.dev.grid
    sites = sorted((t for t in g.tiles if t.kind == "BRAM"),
                   key=lambda t: (abs(t.col - g.clk) + abs(t.row - g.mid), t.col, t.row))
    if len(net.blocks) > len(sites):
        raise NoRoom(f"need {len(net.blocks)} RAM/multiplier sites, have {len(sites)}")
    design.blocks = dict(zip(net.blocks, sites))
    for p in [*net.reads, *net.drives]:
        if isinstance(p, Pin):
            design.of_bit[p] = p


def tie_low(design, groups):
    # Only control pins have inverters. One LUT supplies zero to all data/address pins.
    need_zero = False
    for p, (bit, _) in design.net.drives.items():
        if isinstance(p, Pin) and bit == "0" and p.pin.startswith(("DI", "ADDR", "A[", "B[")):
            design.net.drives[p] = ZERO, "0"
            need_zero = True
    if need_zero:
        groups.append([Slice(Half(Table(ZERO, [], 0)))])


def write(design, out):
    for name, tile in design.blocks.items():
        block = design.net.blocks[name]
        for key, value in block.values.items():
            out.set(tile, block.bel, key, value)
        for pin in block.inputs:
            bit = design.net.drives[Pin(name, pin)][0]
            out.pin(tile, block.bel, pin, bit == "0", bit in ("0", "1"))


def verify(design, compare, blocks):
    found = {n for n, (kind, _) in compare.image.cells.items() if kind in ("BRAM", "MULT")}
    for name, block in blocks.items():
        tile = design.blocks[name]
        site = f"X{tile.col}Y{tile.row}.{block.bel}"
        require(site in found, f"{name}: missing {site}")
        found.remove(site)
        for pin, bit in block.outputs.items():
            compare.nets[site + "." + pin] = bit
    require(not found, "unexpected RAM or multiplier")
    for name, block in blocks.items():
        tile = design.blocks[name]
        site = f"X{tile.col}Y{tile.row}.{block.bel}"
        kind, decoded = compare.image.cells[site]
        require(kind == block.bel, f"{name}: wrong cell")
        for key, value in block.values.items():
            require(decoded["=" + key] == value, f"{site}: wrong {key}")
        for pin, bit in block.inputs.items():
            compare.equal(bit, decoded[pin], f"{site}.{pin}")
