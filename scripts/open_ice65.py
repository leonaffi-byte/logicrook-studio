#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Experimental SiliconBlue iCE65 implementation. Software verification only."""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from time import perf_counter

from open_ice65_image import Geometry, require
from open_ice65_route import Graph
from open_ice65_verify import compare
import open_tristate

LIB = Path(__file__).resolve().parents[1] / "lib"


def database():
    with gzip.open(LIB / "open_ice65.json.gz") as stream:
        return json.load(stream)


def target(code):
    with (LIB / "open_ice65.tsv").open(encoding="ascii") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            if row["part"] == code:
                return row["device"].upper(), row["package"]
    raise ValueError("Unknown iCE65 order code. See open_ice65.tsv")


def constraints(text, pads):
    pins = {}
    for line in text.splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        match = re.fullmatch(r"set_io\s+([A-Za-z_]\w*(?:\[\d+\])?)\s+([A-Z]*\d+)", line)
        require(match, f"Expected set_io port ball, got {line}")
        name, ball = match.groups()
        require(ball in pads and name not in pins and ball not in pins.values(),
                f"Unavailable, reserved or duplicate assignment {line}")
        pins[name] = ball
    return pins


def number(cell, key, default="0"):
    value = cell.get("parameters", {}).get(key, default)
    require(re.fullmatch("[01]+", value), f"Undefined {key}")
    return int(value, 2)


def port(cell, key, default=None):
    value = cell["connections"].get(key, [])
    require(len(value) <= 1, f"Expected scalar {key}")
    return value[0] if value else default


def synthesize(yosys, top, sources, work, log):
    require(re.fullmatch(r"[A-Za-z_]\w*", top, re.ASCII), "Invalid top name")
    commands = []
    for i, source in enumerate(sources):
        require(source.suffix.lower() in (".v", ".sv"), "Use standalone Verilog/SystemVerilog")
        name = f"input{i}.v"
        shutil.copyfile(source, work / name)
        commands.append("read_verilog -sv " + name)
    commands = open_tristate.resolve(yosys, work, commands, top)
    commands += [f"synth_ice40 -noabc -top {top} -json synth.json", "check -assert"]
    with log.open("xb") as stream:
        run = subprocess.run([yosys, "-q", "-p", "; ".join(commands)], cwd=work,
                             stdout=stream, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    require(not run.returncode, f"Synthesis failed, see {log}")
    module = open_tristate.clean(json.loads((work / "synth.json").read_text())["modules"][top])
    return open_tristate.echo(module, lambda bit, net: dict(
        type="SB_LUT4", parameters={"LUT_INIT": format(0xAAAA, "016b")}, attributes={},
        connections=dict(I0=[bit], I1=["0"], I2=["0"], I3=["0"], O=[net]),
        port_directions=dict(I0="input", I1="input", I2="input", I3="input", O="output")))


class Implementation:
    def __init__(self, db, model, package):
        self.db, self.model = db, model
        self.chip = chip = db["chips"][model]
        self.geom = Geometry(chip)
        self.pads = chip["pins"][package]
        self.die = "P01" if model == "ICE40LP1K" else model[-3:]
        self.family = "L04" if self.die in ("P04", "L04") else "L08"
        self.kinds, self.edges = {}, {}
        for x in range(chip["x"]):
            for y in range(chip["y"]):
                side = {0: "W", chip["x"]-1: "E"}.get(x)
                end = {0: "S", chip["y"]-1: "N"}.get(y)
                if side and end:
                    continue
                if side or end:
                    self.edges[x, y] = side or end
                    kind = f"IOI_{side or end}_{self.family}"
                elif x in chip["bram"]:
                    kind = "INT_BRAM"
                else:
                    kind = "PLB_" + ("P01" if self.die == "P01" else self.family)
                self.kinds[x, y] = kind
        self.graph = Graph(db, self.kinds)
        self.sources, self.sinks = {}, {}
        self.globals, self.inputs = {}, {}
        self.fields, self.clocks, self.ram = {}, set(), set()
        self.mux_fields = set()
        self.ram_sites, self.logic = [], []
        self.used = Counter()
        self.groups, self.fused = {}, {}
        self.control = {}
        self.center = (chip["x"]//2, chip["y"]//2)

    def field(self, loc, bits, value, label):
        key = (loc, tuple(bits))
        require(bits and 0 <= value < (1 << len(bits)), f"Invalid {label}")
        require(self.fields.setdefault(key, (value, label))[0] == value,
                f"Incompatible shared control {label} at {loc}")

    def attribute(self, loc, key, value, kind=None):
        bits, invert = self.db["tiles"][kind or self.kinds[loc]]["attr"][key]
        self.field(loc, bits, value ^ int(invert), key)

    def mux(self, loc, wire, src):
        bits, options = self.db["tiles"][self.kinds[loc]]["mux"][wire]
        self.field(loc, bits, options[src], wire + "=" + src)
        self.mux_fields.add((loc, tuple(bits)))

    def source(self, net, *nodes):
        require(net is not None and net not in self.sources, f"Duplicate or missing driver {net}")
        self.sources[net] = nodes

    def sink(self, loc, wire, net):
        require(net is not None, f"Missing connection for {wire}")
        node = (*loc, wire)
        require(self.control.setdefault(node, net) == net, f"Conflicting {wire} at {loc}")
        if net == ("1" if wire == "IMUX_CE" else "0"):
            return
        if net in self.globals and wire in ("IMUX_CLK", "IMUX_IO_ICLK", "IMUX_IO_OCLK"):
            index = self.globals[net]
            self.mux(loc, wire, f"GLOBAL[{index}]")
            self.colbuf(loc, index)
        else:
            self.sinks[node] = net

    def colbuf(self, loc, index):
        x, y = loc
        for mid, lo, hi in self.chip["colbuf"]:
            if lo <= y < hi:
                row = mid if y >= mid else mid-(2 if x in self.chip["bram"] else 1)
                side = self.edges.get((x, row))
                kind = f"COLBUF_IO_{side}" if side else "COLBUF_L01"
                bit = self.db["tiles"][kind]["buf"][int(index)][2]
                self.field((x, row), [bit], 1, f"COLBUF{index}")

    def allocate(self, controls=None, count=1):
        for loc in self.sites:
            if self.used[loc]+count > 8:
                continue
            if controls and self.groups.setdefault(loc, controls) != controls:
                continue
            slot = self.used[loc]
            self.used[loc] += count
            return loc, slot
        raise ValueError("No compatible free logic cells")

    def lc(self, loc, slot, net, init, ins, carry=False, ff=None):
        name = f"LC[{slot}]."
        self.logic.append((loc, slot, net))
        self.attribute(loc, name+"LUT_INIT", init)
        self.attribute(loc, name+"CARRY_ENABLE", int(carry))
        self.attribute(loc, name+"FF_ENABLE", int(ff is not None))
        for i, bit in enumerate(ins):
            wire = f"IMUX_LC_I{i}[{slot}]"
            if bit == "CI":
                self.mux(loc, wire, "SPECIAL_CI")
            else:
                self.sink(loc, wire, bit)
        if ff:
            clk, ce, rst, async_sr, set_value = ff
            self.attribute(loc, name+"FF_SR_ASYNC", int(async_sr))
            self.attribute(loc, name+"FF_SR_VALUE", int(set_value))
            for wire, bit in zip(("IMUX_CLK", "IMUX_CE", "IMUX_RST"), (clk, ce, rst)):
                self.sink(loc, wire, bit)
        if net is not None:
            self.source(net, (*loc, f"OUT_LC[{slot}]"))

    def carry(self, cells):
        # Start a chain at LC0. For a non-constant input, majority(x,x,0)
        # seeds it from a routed wire. Each next LUT exposes the previous
        # carry on its I3, so arbitrary fanout remains routable.
        follow = defaultdict(list)
        for c in cells:
            follow[port(c, "CI")].append(c)
        pending = {port(c, "CO"): c for c in cells}
        while pending:
            cell = next((c for c in pending.values() if port(c, "CI") not in pending), None)
            require(cell, "Cyclic carry chain")
            ci = port(cell, "CI")
            loc = next((p for p in self.sites if not self.used[p]), None)
            require(loc, "No free carry tile")
            slot = 0
            self.attribute(loc, "LC[0].MUX_CI", int(ci == "1"))
            if ci not in ("0", "1"):
                self.lc(loc, slot, None, 0, ["0", ci, ci, "0"], carry=True)
                slot += 1
            tap = None
            while cell and slot < 7:
                self.lc(loc, slot, tap, 0xff00 if tap is not None else 0,
                        ["0", port(cell, "I0"), port(cell, "I1"), "CI" if tap is not None else "0"],
                        carry=True)
                tap = port(cell, "CO")
                del pending[tap]
                slot += 1
                cell = next((c for c in follow[tap] if port(c, "CO") in pending), None)
            self.lc(loc, slot, tap, 0xff00, ["0", "0", "0", "CI"])
            self.used[loc] = slot+1

    def memory(self, cell):
        require(not number(cell, "READ_MODE") and not number(cell, "WRITE_MODE"),
                "Only 256 by 16 block RAM is available")
        site = next((p for p in self.memory_sites if p not in self.ram_sites), None)
        require(site, "No free RAM sites")
        self.ram_sites.append(site)
        x, y = site
        spec = self.db["ram"]["P01" if self.die == "P01" else "L04"]
        for portname in ("RADDR", "WADDR"):
            require(all(v in ("0", "x") for v in cell["connections"][portname][8:]),
                    "Only eight RAM address bits are supported")
        for key, (dy, wire) in spec["ports"].items():
            group, _, idx = key.partition("[")
            i = int(idx[:-1]) if idx else 0
            if group in ("WADDR", "RADDR") and i >= 8:
                continue
            values = cell["connections"].get(group, [])
            bit = values[i] if i < len(values) else None
            if group == "RDATA":
                if isinstance(bit, int):
                    self.source(bit, (x, y+dy, wire))
            else:
                if bit in (None, "x"):
                    require(group in ("MASK", "WDATA", "RCLKE", "WCLKE", "RE", "WE"),
                            f"Missing RAM {key}")
                    bit = "1" if group.endswith("CLKE") else "0"
                self.sink((x, y+dy), wire, bit)
        bank = 2*(x >= self.geom.x//2) + (y >= self.geom.y//2)
        base = ((y-(self.geom.y//2 if bank & 1 else 1))//2)*16
        for i in range(16):
            value = number(cell, f"INIT_{i:X}")
            for j in range(256):
                if value >> j & 1:
                    row, bit = divmod(spec["init"][256*i+j], 16)
                    self.ram.add((bank, row, base+bit))

    def pads_and_clocks(self, design, pins):
        io, clocks, buffers, tristate = {}, set(), {}, {}
        for cell in design["cells"].values():
            kind = cell["type"]
            if kind == "SB_IO":
                pad = port(cell, "PACKAGE_PIN")
                require(pad not in io, "Duplicate SB_IO")
                io[pad] = cell
            elif kind == "$_TBUF_":
                pad = port(cell, "Y")
                require(pad not in tristate, "Multiple tri-state drivers")
                tristate[pad] = cell
            elif kind == "SB_GB":
                buffers[port(cell, "GLOBAL_BUFFER_OUTPUT")] = port(cell, "USER_SIGNAL_TO_GLOBAL_BUFFER")
            for name in ("C", "RCLK", "WCLK", "INPUT_CLK", "OUTPUT_CLK"):
                if port(cell, name) is not None:
                    clocks.add(port(cell, name))
        ports = {}
        for name, p in design["ports"].items():
            bits = p["bits"]
            for i, bit in enumerate(bits):
                pos = p.get("offset", 0) + (len(bits)-1-i if p.get("upto") else i)
                ports[name if len(bits) == 1 and not pos else f"{name}[{pos}]"] = (bit, p["direction"])
        self.ports = ports
        require(ports and ports.keys() == pins.keys(), "Assign every port bit exactly once")
        coords = [self.pads[pins[n]][:2] for n in ports]
        self.center = tuple(sum(axis)//len(coords) for axis in zip(*coords))
        pad_sinks = []
        for name, (net, direction) in ports.items():
            x, y, z, bx, by, bz = self.pads[pins[name]]
            loc = (x, y)
            explicit = io.pop(net, None)
            if net in tristate:
                require(not explicit and direction in ("output", "inout"), "Ambiguous tri-state port")
                tri = tristate.pop(net)
                din = net if direction == "inout" else None
                dout = port(tri, "A")
                mode = 41
                pad_sinks.append((loc, f"IMUX_IO_OE[{z}]", port(tri, "E")))
            elif explicit:
                mode = number(explicit, "PIN_TYPE")
                require(not number(explicit, "NEG_TRIGGER") and not number(explicit, "PULLUP")
                        and explicit["parameters"].get("IO_STANDARD", "SB_LVCMOS") == "SB_LVCMOS"
                        and not mode & 2 and not any(port(explicit, p) is not None for p in
                                                      ("D_IN_1", "D_OUT_1", "LATCH_INPUT_VALUE")),
                        "Use single-data-rate SB_LVCMOS with no pullup or latch")
                din, dout = port(explicit, "D_IN_0"), port(explicit, "D_OUT_0")
                if mode >> 4:
                    require((mode & 12) in (4, 8) and dout is not None, "Unsupported output mode")
                if mode >> 4 >= 2:
                    pad_sinks.append((loc, f"IMUX_IO_OE[{z}]", port(explicit, "OUTPUT_ENABLE")))
                iclk = din is not None and not mode & 1
                oclk = mode >> 4 and ((mode & 12) == 4 or mode >> 4 == 3)
                if iclk:
                    pad_sinks.append((loc, "IMUX_IO_ICLK", port(explicit, "INPUT_CLK")))
                if oclk:
                    pad_sinks.append((loc, "IMUX_IO_OCLK", port(explicit, "OUTPUT_CLK")))
                if iclk or oclk:
                    pad_sinks.append((loc, "IMUX_CE", port(explicit, "CLOCK_ENABLE", "1")))
            else:
                require(direction != "inout", "Use an explicit SB_IO for bidirectional pads")
                din = net if direction == "input" else None
                dout = net if direction == "output" else None
                mode = 1 if din is not None else 25
            self.attribute(loc, f"IOI[{z}].PIN_TYPE", mode)
            if din is not None:
                self.source(din, *((x, y, f"OUT_LC[{2*z+i}]") for i in (0, 4)))
                self.inputs[din] = [x, y, z]
            if mode >> 4:
                pad_sinks.append((loc, f"IMUX_IO_DOUT0[{z}]", dout))
            side = self.edges[bx, by]
            kind = f"IOB_{side}_{self.die}"
            attrs = self.db["tiles"][kind]["attr"]
            for key, value in (("PULLUP", 0), ("IBUF_ENABLE", int(din is not None))):
                feature = f"IOB[{bz}].{key}"
                if feature in attrs:
                    self.attribute((bx, by), feature, value, kind)
            require(f"IOB[{bz}].DRIVE" not in attrs, "West differential bank is not supported")
        require(not io and not tristate, "SB_IO and tri-state drivers must connect directly to top ports")
        require(buffers.keys() <= clocks, "Use SB_GB only for clock loads")
        internal = []
        for net in sorted(clocks | buffers.keys(), key=str):
            signal = buffers.get(net, net)
            index = next((i for i, p in self.chip["gb"].items() if p == self.inputs.get(signal)), None)
            if index is None:
                if net in buffers:
                    internal.append((net, signal))
                continue
            self.globals[net] = index
            self.clocks.add(tuple(self.db["roots"][self.family][index]))
        for net, signal in internal:
            choices = [(sum(abs(a-b) for a, b in zip(self.center, loc)), str(i), tuple(loc))
                       for i, loc in enumerate(self.chip["ingress"]) if str(i) not in self.globals.values()]
            require(choices, "All global buffers are occupied")
            _, index, loc = min(choices)
            self.globals[net] = index
            self.sink(loc, "IMUX_IO_EXTRA", signal)
        for args in pad_sinks:
            self.sink(*args)

    def place(self, design, pins):
        self.design, self.pins = design, pins
        self.pads_and_clocks(design, pins)

        def distance(loc):
            return sum(abs(a-b) for a, b in zip(loc, self.center))

        self.sites = sorted((p for p, kind in self.kinds.items() if kind.startswith("PLB")), key=distance)
        self.memory_sites = sorted((p for p, kind in self.kinds.items()
                                    if kind == "INT_BRAM" and p[1] % 2), key=distance)
        cells = list(design["cells"].values())
        # A LUT whose only load is a register D input can feed that register
        # inside the same LC. Count top-level aliases and every cell terminal.
        uses = Counter(bit for c in cells for bits in c["connections"].values() for bit in bits)
        uses.update(bit for p in design["ports"].values() for bit in p["bits"])
        luts = {port(c, "O"): c for c in cells if c["type"] == "SB_LUT4"}
        for c in cells:
            if c["type"].startswith("SB_DFF"):
                data = port(c, "D")
                if data in luts and uses[data] == 2:
                    self.fused[data] = port(c, "Q")
        self.carry([c for c in cells if c["type"] == "SB_CARRY"])
        for cell in cells:
            kind = cell["type"]
            if kind in ("SB_CARRY", "SB_GB", "SB_IO", "$_TBUF_"):
                continue
            if kind == "SB_LUT4":
                if port(cell, "O") in self.fused:
                    continue
                self.lc(*self.allocate(), port(cell, "O"), number(cell, "LUT_INIT"),
                        [port(cell, f"I{i}", "0") for i in range(4)])
            elif re.fullmatch("SB_DFFE?(?:S?[RS])?", kind):
                clk, ce = port(cell, "C"), port(cell, "E", "1")
                rst = port(cell, "R", port(cell, "S", "0"))
                suffix = kind[6:].removeprefix("E")
                ff = (clk, ce, rst, suffix in ("R", "S"), suffix.endswith("S"))
                data = port(cell, "D")
                if data in self.fused:
                    lut = luts[data]
                    init = number(lut, "LUT_INIT")
                    inputs = [port(lut, f"I{i}", "0") for i in range(4)]
                else:
                    init, inputs = 0xaaaa, [data, "0", "0", "0"]
                self.lc(*self.allocate(ff[:3]), port(cell, "Q"), init, inputs, ff=ff)
            elif kind == "SB_RAM40_4K":
                self.memory(cell)
            else:
                raise ValueError(f"Unsupported cell {kind}")
        for tie in ("0", "1"):
            if tie in self.sinks.values():
                self.lc(*self.allocate(), tie, 65535 if tie == "1" else 0, ["0"]*4)
        if self.die == "P01":
            for loc in self.memory_sites:
                self.field(loc, [71], int(loc not in self.ram_sites), "RAM power")

    def encode(self):
        path, iterations = self.graph.route(self.sources, self.sinks)
        tiles = defaultdict(set)
        for (loc, bits), (value, _) in self.fields.items():
            tiles[loc].update(b for i, b in enumerate(bits) if value >> i & 1)
        for _, loc, bits in path:
            tiles[loc].update(bits)
        return self.geom.pack(tiles, self.clocks, self.ram), iterations

    def check(self, image):
        tiles, clocks, ram = self.geom.unpack(image)
        require(clocks == self.clocks, "Global input selection mismatch")
        require(ram == self.ram, "RAM initialization mismatch")
        raw = {loc: bits.copy() for loc, bits in tiles.items()}
        for (loc, bits), (value, label) in self.fields.items():
            actual = sum(1 << i for i, b in enumerate(bits) if b in tiles[loc])
            require(actual == value, f"Readback mismatch at {loc} {label}")
            if (loc, bits) not in self.mux_fields:
                tiles[loc].difference_update(bits)
        switches, actual = self.graph.decode(tiles, self.sources, self.sinks,
                                             {i: n for n, i in self.globals.items()})
        compare(self, raw, actual, ram)
        return switches


def build(args):
    start = perf_counter()
    model, package = target(args.device)
    impl = Implementation(database(), model, package)
    pins = constraints(args.pcf.read_text(encoding="utf-8-sig"), impl.pads)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        design = synthesize(args.yosys.resolve(), args.top, args.source, Path(tmp), out / "synth.log")
    routed = perf_counter()
    impl.place(design, pins)
    image, iterations = impl.encode()
    switches = impl.check(image)
    summary = dict(part=args.device, device=model, package=package, pins=pins,
                   sha256=hashlib.sha256(image).hexdigest(), bytes=len(image),
                   cells=Counter(c["type"] for c in design["cells"].values()),
                   logic_cells=len(impl.logic), fused_luts=len(impl.fused), ram_blocks=len(impl.ram_sites), globals=len(impl.globals),
                   switches=switches, iterations=iterations, implementation_seconds=perf_counter()-routed,
                   seconds=perf_counter()-start, status="experimental-unverified")
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out / "pending").write_bytes(image)
    (out / "pending").rename(out / "design.bin")
    print(f"Experimental {args.device}, {len(image)} bytes. Unverified on hardware.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", type=str.upper, required=True)
    parser.add_argument("--top", required=True)
    parser.add_argument("--source", type=Path, action="append", required=True)
    for field in ("pcf", "out", "yosys"):
        parser.add_argument("--" + field, type=Path, required=True)
    try:
        build(parser.parse_args())
    except (ValueError, KeyError, TypeError, OSError, IndexError) as exc:
        parser.exit(1, f"iCE65 implementation failed: {exc}\n")

