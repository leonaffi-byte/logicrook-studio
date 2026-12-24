#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Small vendor-free Spartan-6 builds. See results/open-spartan6/README.md."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_spartan6_blocks as blocks
import open_tristate
from open_spartan6_check import readback
from open_spartan6_codec import DB, Chip, decode, encode, need, sources
from open_spartan6_pack import FF, pack, place, readers, separate
from open_spartan6_route import Fabric, route, write

ID = r"[A-Za-z_][A-Za-z_0-9$]*"
IO = {"IBUF": "I", "OBUF": "O", "OBUFT": "O", "IOBUF": "IO"}
STANDARD = re.compile(r"(?<=set_io)\s+-io_std\s+(\w+)")
# Published images with their constraints confirm the settings of these two.
STANDARDS = ("LVCMOS33", "LVCMOS25")
DRIVE = "12"
LIMIT = 6000


def standard(text, default):
    """The I/O standard of the image. All pads share it, because the banks of a board are not known here."""
    lines = [line for line in (line.partition("#")[0].strip() for line in text.splitlines()) if line]
    found = {m[1].upper() if (m := STANDARD.search(line)) else default for line in lines}
    need(len(found) <= 1, "give every pad the same -io_std")
    found = found.pop() if found else default
    need(found in STANDARDS, f"unsupported I/O standard {found}, expected {' or '.join(STANDARDS)}")
    return found


def pins(text, part):
    bonded, result = sources(part), {}
    for i, line in enumerate(text.splitlines(), 1):
        line = line.partition("#")[0].strip()
        if not line:
            continue
        need(len(STANDARD.findall(line)) <= 1, f"PCF line {i}: repeated I/O standard")
        m = re.fullmatch(rf"set_io\s+({ID}(?:\[\d+\])?)\s+([a-zA-Z]*\d+)", STANDARD.sub("", line))
        need(m, f"PCF line {i}: expected set_io [-io_std STANDARD] PORT BALL")
        pin = m[2].upper()
        pin = "P" + pin if pin.isdigit() else pin
        need(pin in bonded, f"{pin} is not a bonded user pad on {part}")
        need(pin not in result.values() and m[1] not in result, f"PCF line {i}: duplicate pin or port")
        result[m[1]] = pin
    return result


def synthesize(args, folder, part):
    """Netlist of the design. Only a design that uses blocks leaves the plain steps, see blocks.synthesis."""
    chip = Chip(part.split("-")[0])
    return blocks.fit(lambda *steps: any(steps) and yosys(args, folder, steps) or yosys(args, folder), chip, LIMIT)


def yosys(args, folder, steps=None):
    """One run of Yosys. With steps for memories and products it returns None if no block is worth it."""
    need(len(args.top) <= 255 and re.fullmatch(ID, args.top), "invalid top")
    need(sum(path.stat().st_size for path in args.source) <= 4 * 1024 * 1024, "sources exceed 4 MiB")
    commands = []
    for i, path in enumerate(args.source):
        need(path.suffix.lower() in (".v", ".sv"), "expected .v or .sv")
        need(path.stat().st_size <= 1024 * 1024, "source exceeds 1 MiB")
        (folder / f"s{i}.sv").write_bytes(path.read_bytes())
        commands.append(f"read_verilog -sv s{i}.sv")
    program = str(Path(args.yosys).resolve()) if Path(args.yosys).is_file() else args.yosys
    commands = open_tristate.resolve(program, folder, commands, args.top)
    command = f"synth_xilinx -family xc6s -top {args.top} -flatten -nowidelut -nosrl -nolutram -nobram -nodsp"
    commands += [f"hierarchy -check -top {args.top}",
                 *(blocks.probe("t:$mul t:$pow t:$mem*") if steps else []), "proc", "flatten", "tribuf -logic",
                 "opt_clean", "check -assert", *(blocks.synthesis(folder, command, *steps) if steps else [command]),
                 "check -assert",
                 # Keep the checked top and drop library definitions before JSON export.
                 f"delete =* {args.top} %d", "write_json net.json"]
    (folder / "blocks.log").unlink(missing_ok=True)
    (folder / "run.ys").write_text("\n".join(commands) + "\n", newline="\n")
    # Yosys on Windows picks predictable temporary names. Builds that share TEMP can mix their logic.
    done = subprocess.run([program, "-Q", "-T", "-q", "run.ys"], cwd=folder, capture_output=True,
                          text=True, errors="replace", timeout=120, stdin=subprocess.DEVNULL,
                          env=dict(os.environ, TEMP=str(folder), TMP=str(folder)))
    if done.returncode:
        log = folder / "blocks.log"
        if steps and log.is_file() and log.read_text().split()[:1] == ["0"]:
            return None
        raise ValueError("Yosys failed: " + (done.stdout + done.stderr)[-500:])
    path = folder / "net.json"
    need(path.stat().st_size < 32 * 1024 * 1024, "netlist exceeds 32 MiB")
    module = json.loads(path.read_bytes())["modules"][args.top]
    # Newer Yosys keeps source locations for flattened instances as $scopeinfo.
    module["cells"] = {name: cell for name, cell in module["cells"].items()
                       if cell["type"] != "$scopeinfo" or cell["connections"]}
    return module


def cells(module):
    # Do not silently discard physical constraints carried through synthesis.
    forbidden = {"IOSTANDARD", "DRIVE", "SLEW", "LOC", "PACKAGE_PIN", "PULLUP", "PULLDOWN", "KEEPER", "DIFF_TERM"}
    for group in ("netnames", "cells"):
        for obj in module.get(group, {}).values():
            attrs = {k.upper() for k in obj.get("attributes", {})}
            need(not attrs & forbidden, f"unsupported physical attributes: {sorted(attrs & forbidden)}")
    result = []
    for c in module["cells"].values():
        k = c["type"]
        p = {n: v[0] if len(v) == 1 else v for n, v in c["connections"].items()}
        params = c.get("parameters", {})
        if k in (blocks.MEMORY, blocks.PRODUCT):
            result.append((k, p, blocks.cell(k, p, params)))
            continue
        need(not any(n.startswith("IS_") and int(v, 2) for n, v in params.items()), "inverted primitive pin")
        if k == "INV":
            k, p, params = "LUT1", {"I0": p["I"], "O": p["O"]}, {"INIT": "01"}
        need(k[:3] not in ("LDC", "LDP"), "latches are unsupported. They also appear where an asynchronous reset value "
             "differs from the start value of a register")
        need(k in IO or k in FF or k in ("CARRY4", "BUFG") or re.fullmatch("LUT[1-6]", k),
             f"unsupported Yosys primitive {k}")
        need(not set(params) - {"INIT"}, f"unsupported {k} parameters")
        init = params.get("INIT")
        if k in FF:
            # One bit holds both the start value and the set or reset value (UG384).
            value = int(k.removesuffix("_1") in ("FDSE", "FDPE"))
            start = value if init is None or "x" in init else int(init, 2)
            need(p[FF[k]] == "0" or start == value,
                 "a Spartan-6 register starts with its set or reset value, change the initial value or the reset")
            init = start
        elif init is not None:
            init = int(init.replace("x", "0"), 2)
        result.append((k, p, init))
    need(len(result) <= LIMIT, f"design exceeds {LIMIT} cells")
    return separate(result)


def ports(module):
    labels = {}
    for name, port in module["ports"].items():
        need(re.fullmatch(ID, name), "escaped port names are unsupported")
        count = len(port["bits"])
        for i, bit in enumerate(port["bits"]):
            index = port.get("offset", 0) + (count - 1 - i if port.get("upto") else i)
            labels[bit] = name if count == 1 else f"{name}[{index}]"
    return labels


def clock_pads(chip):
    """Global clock pads with the side and lane of the center buffers they reach."""
    base = dict(W=(0, chip.mid), E=(chip.width-1, chip.mid), S=(chip.clk, 0), N=(chip.clk, chip.height-1))
    return {(base[side][0]+dx, base[side][1]+dy, n): (side, k, field, code)
            for side, lanes in DB["clocks"]["pads"].items()
            for k, (dx, dy, n, field, code) in enumerate(lanes)}


class Clocks:
    """Clock pad, center buffer, row buffer and leaf buffer. No general routing takes part."""
    def __init__(self, design):
        self.fixed, self.chip = design.fixed, design.chip
        self.inputs, self.outputs, self.regions, self.pins = {}, {}, set(), []
        lanes = clock_pads(self.chip)
        pads = {p["O"]: design.pins[design.labels[p["I"]]] for k, p, _ in design.items if k == "IBUF"}
        owner = {}
        for k, p, _ in design.items:
            if k != "BUFG":
                continue
            need(p["I"] in pads and p["I"] not in self.inputs, "a global clock needs its own input pad")
            ball = pads[p["I"]]
            spot = tuple(design.pads[ball])
            need(spot in lanes, f"{ball} is not a global clock input")
            side, k, field, code = lanes[spot]
            lane = k + (8 if side in "WS" else 0)
            need(lane not in owner, f"clock pins {owner.get(lane)} and {ball} share one global buffer")
            owner[lane] = ball
            line = DB["clocks"]["buffers"].index(lane)
            write(self.fixed, ("K", side), field, code)
            field, codes = DB["clocks"]["muxes"][lane]
            write(self.fixed, (self.chip.clk, self.chip.mid), field, codes[side])
            self.inputs[p["I"]] = ball
            self.outputs[p["O"]] = line
            self.pins.append(ball)

    def register(self, x, y, net):
        need(net in self.outputs, "a register clock must come from a global clock pin")
        line, region = self.outputs[net], y//16
        self.regions.add(region)
        field, code = DB["clocks"]["rows"]["W" if x <= self.chip.clk else "E"][line]
        # The row buffers use the spine bits just below the clock row.
        write(self.fixed, ("S", 16*region + 7), field, code)
        write(self.fixed, ("H", x, region), [DB["clocks"]["leaves"]["S" if y % 16 < 8 else "N"][line]], 1)
        return f"HCLK[{line}]"


class Design:
    def __init__(self, module, pinmap, part, standard="LVCMOS33"):
        self.chip = Chip(part.split("-")[0])
        self.fabric = Fabric(self.chip)
        self.pads = sources(part)
        self.levels = DB["drive"][standard][DRIVE]
        self.module, self.pins = module, pinmap
        self.items = cells(module)
        self.labels = ports(module)
        need(set(self.labels.values()) == set(pinmap) and pinmap, "PCF must cover every port exactly")
        need(all(n in self.labels for k, p, _ in self.items if k in IO for n in (p[IO[k]],)), "invalid I/O connection")
        self.drivers, self.loads, self.pulled, self.settings = {}, defaultdict(list), [], {}
        self.fixed = self.chip.blank()
        self.clocks = Clocks(self)
        limit = 2*sum(self.chip.logic(x, y) is not None for x in range(self.chip.width)
                      for y in range(self.chip.height))
        self.slices, stacks, order = pack(self.items, limit)
        spots = {i: tuple(self.pads[pinmap[self.labels[p[IO[k]]]]][:2])
                 for i, (k, p, _) in enumerate(self.items) if k in IO}
        self.blocks = blocks.place(self.items, self.chip, spots)
        spots.update((i, (x, y+1)) for i, (x, y) in self.blocks.items())
        place(self.items, self.slices, stacks, order, self.chip, spots)
        seen = set()
        for k, p, _ in self.items:
            if k in IO:
                need(p[IO[k]] not in seen, "two buffers on one pad")
                seen.add(p[IO[k]])
                self.pad(k, p, pinmap[self.labels[p[IO[k]]]])
        need(seen == set(self.labels), "port without a pad")
        for i, at in self.blocks.items():
            (self.memory if self.items[i][0] == blocks.MEMORY else self.multiplier)(i, *at)
        self.pos, self.uses = {}, readers(self.items)
        for s in self.slices:
            self.slice(s)
        need(not {*self.clocks.inputs, *self.clocks.outputs} & set(self.loads),
             "a global clock input cannot also be data")
        need(len(self.drivers) == len(set(self.drivers.values())), "overlapping outputs")

    def set(self, key, kind, bel, name, value):
        field, values = DB["bel"][kind][bel][1][name]
        self.settings[key, bel, name] = field, values[value] if values else value

    def drive(self, net, x, y, kind, bel, pin):
        need(net not in self.drivers, f"duplicate driver for {net}")
        self.drivers[net] = x, y, DB["bel"][kind][bel][0][pin]

    def load(self, net, x, y, kind, bel, pin):
        need(net != "x", "undefined signal")
        spot = x, y, DB["bel"][kind][bel][0][pin]
        if net == "1":
            self.pulled.append(spot)
        else:
            self.loads[net].append(spot)

    def pad(self, k, p, ball):
        x, y, n = self.pads[ball]
        key, iob = ("I", x, y), f"IOB[{n}]"
        kind = "IOI_WE" if x in (0, self.chip.width-1) else "IOI_SN"
        output = k != "IBUF"
        self.set(key, "IOB", iob, "PULL", "NONE")
        for name, value in (("PDRIVE", self.levels["PDRIVE"]), ("NDRIVE", self.levels["NDRIVE_2V5"])):
            self.set(key, "IOB", iob, name, value if output else 0)
        for name in ("PSLEW", "NSLEW"):
            self.set(key, "IOB", iob, name, self.levels[name])
        self.set(key, "IOB", iob, "OUTPUT_ENABLE", int(output))
        self.set(key, "IOB", iob, "IBUF_MODE", "NONE" if k in ("OBUF", "OBUFT") else "CMOS_VCCAUX")
        if k in ("IBUF", "IOBUF"):
            if p["O"] in self.clocks.inputs:
                need(k == "IBUF", "a clock pad must be input only")
            else:
                self.set((x, y), kind, f"ILOGIC[{n}]", "ENABLE", 1)
                self.set((x, y), kind, f"ILOGIC[{n}]", "I_DELAY_ENABLE", 0)
                self.drive(p["O"], x, y, kind, f"ILOGIC[{n}]", "FABRICOUT")
        if output:
            bel, t = f"OLOGIC[{n}]", p.get("T", "0")
            for name, value in (("ENABLE", 1), ("FFO_RANK1_BYPASS", 1), ("MUX_O", "D1")):
                self.set((x, y), kind, bel, name, value)
            self.load(p["I"], x, y, kind, bel, "D1")
            if t != "0":
                self.set((x, y), kind, bel, "FFT_RANK1_BYPASS", 1)
                self.set((x, y), kind, bel, "MUX_T", "T1")
                self.load(t, x, y, kind, bel, "T1")

    def table(self, cell, order):
        """Contents of a six-input table. Position j of order names the net on input j."""
        _, p, init = cell
        own = [p[f"I{j}"] for j in range(len(p) - 1)]
        value = 0
        for address in range(64):
            levels = {net: address >> j & 1 for j, net in enumerate(order)}
            levels.update({"0": 0, "1": 1})
            index = sum(levels[net] << j for j, net in enumerate(own))
            value |= (init >> index & 1) << address
        return value

    def slice(self, s):
        x, y, n = s.at
        kind, bel, key = self.chip.logic(x, y), f"SLICE[{n}]", (x, y)
        at = x, y, kind, bel
        for j, a in enumerate("ABCD"):
            lut, ff = s.luts[j], s.ffs[j]
            if s.carry is None and lut is not None:
                order = [net for pin, net in sorted(self.items[lut][1].items()) if pin != "O" and isinstance(net, int)]
                order = list(dict.fromkeys(order))
                for i, net in enumerate(order):
                    self.load(net, *at, f"{a}{i+1}")
                self.set(key, kind, bel, a + "6LUT", self.table(self.items[lut], order))
            if lut is not None:
                self.pos[lut] = *s.at, j
                self.drive(self.items[lut][1]["O"], *at, a)
            if ff:
                i, source = ff
                k, p, init = self.items[i]
                self.pos[i] = *s.at, j
                self.drive(p["Q"], *at, a + "Q")
                self.set(key, kind, bel, f"FF{a}_SRINIT", init)
                self.set(key, kind, bel, "MUX_FF" + a, a + "X" if source == "X" else source)
                if source == "X":
                    self.load(p["D"], *at, a + "X")
        if s.ctrl:
            clock, edge, ce, sr, sync = s.ctrl
            wire = DB["bel"][kind][bel][0]["CLK"]
            field, codes = self.fabric.muxes(x, y)[wire]
            self.settings[key, "INT", wire] = field, codes[self.clocks.register(x, y, clock)]
            for name, value in (("CLK", int(edge)), ("FF_CE_ENABLE", int(ce is not None)), ("FF_LATCH", 0),
                                ("FF_SR_ENABLE", int(sr is not None)), ("FF_SR_SYNC", int(bool(sync)))):
                self.set(key, kind, bel, name, value)
            for pin, net in (("CE", ce), ("SR", sr)):
                if net is not None:
                    self.load(net, *at, pin)
        if s.carry is not None:
            self.carry(s, at)

    def carry(self, s, at):
        x, y, kind, bel = at
        key = x, y
        k, p, _ = self.items[s.carry]
        self.pos[s.carry] = s.at
        if p["CI"] != "0":
            self.set(key, kind, bel, "CYINIT", "CIN")
        elif p["CYINIT"] in ("0", "1"):
            self.set(key, kind, bel, "PRECYINIT", "CONST_" + p["CYINIT"])
        else:
            self.set(key, kind, bel, "PRECYINIT", "AX")
            self.load(p["CYINIT"], *at, "AX")
        packed = {self.items[f[0]][1]["D"]: f[0] for f in s.ffs if f}
        for j, a in enumerate("ABCD"):
            select, data = ("0" if p[pin][j] == "x" else p[pin][j] for pin in ("S", "DI"))
            lut = s.luts[j]
            cell = self.items[lut] if lut is not None else ("LUT1", {"I0": select, "O": None}, 2)
            nets = [net for pin, net in sorted(cell[1].items()) if pin != "O"] + [data]
            order = list(dict.fromkeys(net for net in nets if isinstance(net, int)))
            need(len(order) <= 5, "carry table is too wide")
            for i, net in enumerate(order):
                self.load(net, *at, f"{a}{i+1}")
            # With input 6 high, O6 is the upper half (select) and O5 the lower half (data).
            upper = self.table(cell, order) & 0xffffffff
            lower = self.table(("LUT1", {"I0": data, "O": None}, 2), order) & 0xffffffff
            self.set(key, kind, bel, a + "6LUT", upper << 32 | lower)
            self.set(key, kind, bel, f"MUX_{a}CY0", "O5")
            wire = DB["bel"][kind][bel][0][a + "6"]
            field, codes = self.fabric.muxes(x, y)[wire]
            self.settings[key, "INT", wire] = field, codes["TIE_1"]
            self.pulled.append((x, y, wire))
            exits = [(net, mode) for net, mode in ((p["O"][j], "XOR"), (p["CO"][j], "CY"))
                     if any(u[0] != packed.get(net) and u[1] != "CI" for u in self.uses[net])]
            need(len(exits) < 2, "sum and carry share one output")
            for net, mode in exits:
                self.set(key, kind, bel, f"MUX_{a}OUT", mode)
                self.drive(net, *at, a + "MUX")

    def configure(self, kind, side, x, y, values):
        """Settings of a block. Their bits spread over the four cells."""
        table = DB["blocks"][kind][side][1]
        for name, value in values.items():
            field, options = table[name]
            value = options[value] if options else value
            for j, (row, bit) in enumerate(reversed(field)):
                self.settings[(x, y+row), f"{kind}[{side}]", (name, j)] = [bit], value >> j & 1

    def connect(self, kind, x, y, name, net):
        row, wire = blocks.pin(kind, name)
        if name.startswith(("DO", "P[")):
            need(net not in self.drivers, f"duplicate driver for {net}")
            self.drivers[net] = x, y+row, wire
        elif net in ("1", "x"):
            self.pulled.append((x, y+row, wire))
        elif name in blocks.CLOCKS:
            field, codes = self.fabric.muxes(x, y+row)[wire]
            self.settings[(x, y+row), "INT", wire] = field, codes[self.clocks.register(x, y+row, net)]
        else:
            self.loads[net].append((x, y+row, wire))

    def memory(self, i, x, y):
        _, p, ram = self.items[i]
        ports = ram["ports"]
        if ram["contents"]:
            wide = any(width == 36 for width, _ in ports.values())
            self.fixed["B", x, y] = blocks.pack_contents(ram["contents"], wide)
        for side in (0, 1):
            self.configure("BRAM", side, x, y, blocks.settings(ports, self.chip.model.endswith("L")))
        for port in "AB":
            self.connect("BRAM", x, y, "RST" + port, "0")
            self.connect("BRAM", x, y, "EN" + port, p["EN" + port] if port in ports else "0")
            if port not in ports:
                continue
            width = ports[port][0]
            self.connect("BRAM", x, y, "CLK" + port, p["CLK" + port])
            for j in range(4):
                self.connect("BRAM", x, y, f"WE{port}[{j}]", p["WE" + port][j])
            for j in range(blocks.address(width), 14):
                self.connect("BRAM", x, y, f"ADDR{port}[{j}]", p["ADDR" + port][j])
            for j in range(width):
                self.connect("BRAM", x, y, blocks.lane(port, "DI", j), p["DI" + port][j])
                self.connect("BRAM", x, y, blocks.lane(port, "DO", j), p["DO" + port][j])

    def multiplier(self, i, x, y):
        _, p, _ = self.items[i]
        self.configure("DSP", 0, x, y, blocks.PRODUCT_SETTINGS)
        for name, level in blocks.PRODUCT_TIES.items():
            self.connect("DSP", x, y, name, level)
        for name in "ABP":
            for j, net in enumerate(p[name]):
                self.connect("DSP", x, y, f"{name}[{j}]", net)

    def configured(self):
        result = dict(self.fixed)
        for (key, _, _), (field, value) in self.settings.items():
            write(result, key, field, value)
        return result

    def build(self):
        tiles = self.configured()
        self.switches = route(self.fabric, self.drivers, self.loads, self.pulled, tiles)
        return tiles


def run(args):
    part = args.device.upper()
    need(part in DB["packages"], f"unsupported Spartan-6 part {part}, see open_spartan6.tsv")
    need(not args.out.exists(), "output directory already exists")
    need(args.pcf.stat().st_size <= 1024 * 1024, "PCF exceeds 1 MiB")
    text = args.pcf.read_text()
    pinmap = pins(text, part)
    args.iostandard = standard(text, args.iostandard)
    with tempfile.TemporaryDirectory() as temp:
        module = synthesize(args, Path(temp), part)
    design = Design(module, pinmap, part, args.iostandard)
    raw = encode(design.build(), args.top, part, design.chip)
    readback(design, decode(raw, args.top, part), part)
    result = dict(part=part, family="Spartan-6", readback=True,
                  sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw), pins=len(pinmap),
                  switches=design.switches, cells=Counter(k for k, _, _ in design.items), slices=len(design.slices),
                  block_rams=sum(k == blocks.MEMORY for k, _, _ in design.items),
                  multipliers=sum(k == blocks.PRODUCT for k, _, _ in design.items),
                  clocks=len(design.clocks.pins), clock_pin=next(iter(design.clocks.pins), None),
                  clock_pins=design.clocks.pins, clock_regions=sorted(design.clocks.regions),
                  iostandard=args.iostandard, drive_ma=int(DRIVE), slew="SLOW")
    args.out.mkdir(parents=True)
    try:
        (args.out / "summary.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", newline="\n")
        (args.out / "design.bit").write_bytes(raw)
    except OSError:
        (args.out / "design.bit").unlink(missing_ok=True)
        raise
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", required=True)
    ap.add_argument("--iostandard", default="LVCMOS33")
    ap.add_argument("--source", type=Path, action="append", required=True)
    ap.add_argument("--pcf", type=Path, required=True)
    ap.add_argument("--top", required=True)
    ap.add_argument("--yosys", required=True)
    ap.add_argument("--out", required=True, type=Path)
    try:
        print(json.dumps(run(ap.parse_args()), sort_keys=True))
    except (ValueError, OSError, KeyError, IndexError, TypeError, StopIteration, subprocess.SubprocessError) as exc:
        sys.exit(f"Spartan-6: {exc}")


if __name__ == "__main__":
    main()
