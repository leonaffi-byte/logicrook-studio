#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Build and check a Virtex-II or Virtex-II Pro .bit image with Python and Yosys."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_spartan3 as s3
import open_virtex
import open_virtex2_blocks as blocks
from open_virtex import require
from open_virtex_check import Compare, Synth
from open_virtex_route import settings
from open_spartan3_route import FastRouter
from open_virtex2_codec import COR, load, part_of, write_body
from open_virtex2_decode import Image
from open_virtex2_grid import DATABASE, database, virtex2_grid

# Input muxes are endpoints. In particular, never route through the data
# input of a LUT or a carry stage to reach another cell.
ENDS = s3.ENDS + ("IMUX_CLB", "IMUX_G", "IMUX_IOI", "IMUX_TS", "IMUX_BRAM", "IMUX_TI", "IMUX_DCM")
PARTS = DATABASE.with_name("open_virtex2.tsv")


class Device(s3.Device):
    def __init__(self, code, standard="LVCMOS33"):
        with PARTS.open(encoding="utf-8", newline="") as f:
            rows = csv.DictReader(f, delimiter="\t")
            text = code.upper().replace("-", "")
            found = next((r for r in rows if any(text == r["device"] + speed + r["package"]
                                                 for speed in ["", *r["speeds"].split(",")])), None)
        require(found, f"{code} is not listed in lib/open_virtex2.tsv")
        self.part, self.family, self.name, self.package = (found[k] for k in ("part", "family", "device", "package"))
        db = database()
        self.grid = virtex2_grid(self.name.lower())
        bond = db["devices"][self.grid.device]["bonds"][self.package.lower()]
        self.bond = db["bonds"][bond]["pins"]
        self.family_code = "xc2vp" if self.name.startswith("XC2VP") else "xc2v"
        self.synthesis = self.family_code + " -nodsp"
        self.option("io_std", standard)
        self.pads, self.tiles = self.grid.pads, {}
        for tile in self.grid.tiles:
            self.tiles.setdefault((tile.col, tile.row), {})[tile.kind.partition("_")[0]] = tile
        self.room = int(found["luts"]) // 2
        self.inverters = {(kind, target): (source, bit) for kind, info in db["tiles"].items()
                          for target, source, bit in info["inv"]}
        self.inverted = {target % self.grid.count for _, target in self.inverters}
        self.find_homes()

    def option(self, name, value):
        """A setting from the PCF, for all pads."""
        require(name == "io_std", f"{self.family} has a fixed VCCAUX")
        require(value in ("LVCMOS33", "LVCMOS25"), "the I/O standard must be LVCMOS33 or LVCMOS25")
        self.standard, self.io_standard = value, value + " 12 mA SLOW"


class Bits(s3.Bits):
    def frames(self):
        # Null designs are all zero. Only write tiles changed by placement or routing.
        frames = [0] * self.grid.frames
        for tile, value in self.values.values():
            if value:
                self.grid.write(tile, self.grid.read(tile, frames) | value, frames)
        return frames


class Design(s3.Design):
    homes = [(south, k) for south in (True, False) for k in range(8)]

    netlist = blocks.Netlist

    def place(self, seed, effort=1.0):
        return open_virtex.Design.place(self, seed, effort)

    def clock_buffers(self, net):
        blocks.assign(self, net)
        super().clock_buffers(net)

    def pack(self):
        groups, stages = super().pack()
        blocks.tie_low(self, groups)
        return groups, stages

    def point(self, pad):
        if isinstance(pad, blocks.Pin):
            tile = self.blocks[pad.block]
            return tile.col, tile.row
        return super().point(pad)

    def nodes(self, end):
        if isinstance(end[1], blocks.Pin):
            p = end[1]
            return (self.dev.node(self.blocks[p.block], self.net.blocks[p.block].bel, p.pin),)
        return super().nodes(end)

    def tile(self, n):
        # Virtex-II numbers slices by column, then height. See Project Combine
        # re/xilinx/rdverify/virtex2/src/clb.rs, CIN and COUT.
        col, row, column = self.site[n]
        return self.dev.tiles[col, int(row)]["CLB"], f"SLICE[{2 * column + int(row != int(row))}]"

    def area(self):
        g = self.dev.grid
        columns = [c for c, kind in enumerate(g.chip["columns"]) if kind.startswith("clb")]
        rows = [r + half for r in range(1, g.rows - 1) for half in (0.0, 0.5)]
        holes = {(c, r) for c in columns for r in rows if "CLB" not in self.dev.tiles.get((c, int(r)), ())}
        return columns, rows, holes

    def write(self, router):
        out = Bits(self.dev)
        for item in settings(self.dev.grid, router.classes, self.routed.values()):
            out.put(*item)
        for n, s in enumerate(self.slices):
            tile, bel = self.tile(n)
            self.write_slice(out, tile, bel, n, s)
        self.expect = {}
        for pad in dict.fromkeys([*self.net.reads, *self.net.drives]):
            if not isinstance(pad, blocks.Pin):
                self.write_pad(out, pad)
        blocks.write(self, out)
        for bit, home in self.buffers.items():
            if bit in self.net.clocks:
                out.pin(self.clock_tile(home), f"BUFGMUX[{home[1]}]", "S", True, True)
        return out.frames()

    def write_pad(self, out, pad):
        dev, name = self.dev, self.of_bit[pad]
        iob, buffer, ioi, logic = dev.pads[name]
        put = {"PULL": "NONE", "DCIUPDATEMODE_ASREQUIRED": 1}
        rest = {k: 1 for k in ("FFI1_INIT", "FFI1_SRVAL", "FFI2_INIT", "FFI2_SRVAL", "FFO1_SRVAL", "FFO2_SRVAL",
                               "FFO_INIT", "FFT1_SRVAL", "FFT2_SRVAL", "FFT_INIT")}
        if pad in self.net.reads:
            put["IBUF_MODE"] = "CMOS"
        if pad in self.net.drives:
            data, enable = self.net.drives[pad]
            table = dev.grid.db["tables"]
            slew = "SLEW_SLOW_3V3" if dev.standard == "LVCMOS33" else "SLEW_SLOW_LV"
            row = {**table[slew], **table[dev.standard], **table[dev.standard + "_12"]}
            prefix = "V2P_" if dev.name.startswith("XC2VP") else "V2_"
            for attr in ("PDRIVE", "NDRIVE", "SLEW", "OUTPUT_MISC"):
                put[prefix + attr] = row[prefix + attr]
            put["OUTPUT_ENABLE"] = 3
            rest.update(MUX_O="O1", MUX_T="T1")
            for pin, bit in (("O1", data if enable != "1" else "0"), ("T1", enable)):
                out.pin(ioi, logic, pin, bit == "0", bit in ("0", "1"))
        found = out.settings(iob, buffer, put)
        found.update(("IOI." + k, v) for k, v in out.settings(ioi, logic, rest).items())
        self.expect[name] = found


def verify(dev, raw, design, path, top):
    g, frames, fields, debug, cor = load(raw)
    require(part_of(fields["b"], g.db) == (dev.grid.device, dev.package.lower()), "wrong device or package")
    require(not debug and not g.fixups and cor == COR and fields["a"] == top, "wrong header or startup settings")
    masks = {k: int(v, 16) for k, v in g.db["protected"].items()}
    for tile in g.tiles:
        if tile.kind in masks:
            require(not g.read(tile, frames) & masks[tile.kind], f"non-idle PowerPC or RocketIO at {tile}")
    image = Image(g, frames)
    require(not image.memory, "unexpected memory mode")
    left = image.leftovers()
    require(not left, f"unexplained bits in {len(left)} frames, first {left[0][0] if left else ''}")
    synth, hard = blocks.logic_synth(path, top) if design.blocks else (Synth(path, top), {})
    names = {name: bit for name, bit in design.names().items() if bit != blocks.ZERO}
    compare = Compare(synth, image, names, design.pads)
    blocks.verify(design, compare, hard)
    count = compare.run(design.expect)
    require(count == sum(bool(h.flop) for s in design.slices for h in s.halves), "missing register")
    return compare.checked


def build(args):
    clock, spent = time.perf_counter(), {}

    def lap(name):
        nonlocal clock
        now = time.perf_counter()
        spent[name] = round(spent.get(name, 0) + now - clock, 3)
        clock = now
    dev = Device(args.device, getattr(args, "io_standard", "LVCMOS33"))
    pins = open_virtex.read_pins(args.pcf.read_text(encoding="utf-8-sig"), dev)
    require(not args.out.exists(), f"{args.out} exists already")
    lap("startup")
    with tempfile.TemporaryDirectory() as tmp:
        # Block RAM and multipliers as far as the device has them, else logic: first the products, then the memories.
        full = None
        for step, less in enumerate(("", " -nodsp", " -nodsp -nobram")):
            folder = Path(tmp) / str(step)
            folder.mkdir()
            # The shared front end resolves tri-states and isolates TEMP/TMP before invoking Yosys.
            path = open_virtex.synthesize(args, dev, folder, [
                f"synth_xilinx -family {dev.family_code}{less} -flatten -nowidelut -nosrl -nolutram -top {args.top}"])
            lap("synthesis")
            blocks.logic_synth(path, args.top)  # refuses loops, on which packing would not end
            try:
                design = Design(dev, path, args.top, pins)
                break
            except blocks.NoRoom as exc:
                full = exc
        else:
            raise full
        design.connect()
        lap("packing")
        failure = None
        for attempt in range(3):
            start, end = design.place(attempt + 1, 1.0 + attempt)
            lap("placement")
            router = FastRouter(dev.grid, avoid=ENDS, cost=s3.COST, margin=3, cap=8.0)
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
        raw = open_virtex.write_bit(args.top, (dev.name[2:] + dev.package).lower(), write_body(dev.grid, frames))
        lap("writing")
        checked = verify(dev, raw, design, path, args.top)
        lap("readback")
    halves = [h for s in design.slices for h in s.halves]
    source = database()["source"]
    report = dict(part=dev.part, family=dev.family, device=dev.name, package=dev.package,
                  sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw), slices=len(design.slices),
                  slices_available=dev.room,
                  luts=sum(bool(h.table and (h.table.ins or h.select or h.table.out == blocks.ZERO)) for h in halves),
                  registers=sum(bool(h.flop) for h in halves), carry_stages=design.stages,
                  global_clocks=sum(o in design.net.clocks for o in design.buffers),
                  inputs=sum(isinstance(p, int) for p in design.net.reads),
                  outputs=sum(isinstance(p, int) for p in design.net.drives), nets=len(design.sinks),
                  block_rams=sum(b.bel == "BRAM" for b in design.net.blocks.values()),
                  multipliers=sum(b.bel == "MULT" for b in design.net.blocks.values()),
                  wires=sum(len(p) for p, _ in design.routed.values()), routing_rounds=router.turns,
                  wire_length=dict(first=start, final=end), functions_checked=checked, pins=pins, pads=design.pads,
                  io_standard=dev.io_standard, seconds=spent, database=source,
                  unused_image_sha256=database()["devices"][dev.grid.device]["reference"],
                  timing="none: the database has no delay data", status="unverified on hardware")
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
    parser.add_argument("--io-standard", default="LVCMOS33", help="LVCMOS33 (default) or LVCMOS25, for all pins")
    try:
        print(json.dumps(build(parser.parse_args())))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"Virtex-II: {exc}")
