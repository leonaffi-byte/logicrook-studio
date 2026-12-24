#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Spartan-3, 3E, 3A, 3AN and 3A DSP images: codec, corruption, rejection, bit flips, simulation, package sweep.

  python test_open_spartan3.py --yosys EXE [--iverilog EXE --vvp EXE] [--vendor DIR]
      [--sweep [--csv FILE]] [--only REGEX] [--jobs N]

The default run takes about three minutes with four processes, --sweep about six. --sweep builds two designs for
each part in lib/open_spartan3.tsv: one uses every bonded I/O pad and four clock pads, one a block RAM and a
multiplier. Five more designs are large.
--vendor holds published .bit files, see results/open-spartan3/vendor_images.tsv.
The designs and most checks are those of test_open_virtex.py, which run here on the Spartan-3 modules.
"""
import argparse
import csv
from functools import partial
import hashlib
from multiprocessing import Pool
from pathlib import Path
import random
import re
import sys
import tempfile
import time
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_open_virtex as base
from test_open_virtex import EDGE, FILL, MIXED, ROOT, SMALL, TOOLS, labels, need, ports_of
import open_spartan3 as spartan
import open_spartan3_blocks as blocks
import open_spartan3_decode as decode
from open_spartan3_grid import database, spartan3_grid
from open_spartan3_route import FastRouter
import open_spartan3_tables as tables
import open_virtex
import open_virtex_decode
import open_virtex_pack as packer
import open_virtex_route

ROWS = list(csv.DictReader((ROOT / "lib/open_spartan3.tsv").open(), delimiter="\t"))
PARTS = [r["part"] for r in ROWS]
DEVICES = list(dict.fromkeys(r["device"].lower() for r in ROWS))
# The smaller Spartan-3E are not in the list, because another route builds for them. They are test devices here.
SMALLER = [n for n in database()["devices"] if tables.ELSEWHERE.fullmatch(n)]
LISTED = spartan.parts
EXTRA = list(csv.DictReader(tables.catalog(database(), SMALLER).splitlines(), delimiter="\t"))
FIVE = ("clk", "ca", "cb", "cc", "cd")


# Memories. The addresses repeat often, so that reads meet earlier writes.
RAMS = {
    # One port with enable and synchronous reset, 512 x 36, write first, with contents.
    "wide": """module top(input clk, input ce, input srst, input we, input [4:0] a, input [8:0] d, output reg [8:0] q);
reg [35:0] m [0:511]; reg [35:0] r = 0; integer i;
initial for (i = 0; i < 512; i = i + 1) m[i] = i * 36'h123456789 ^ 36'h5a5a5a5a5;
wire [8:0] at = {a[1:0], a, a[4:3]};
always @(posedge clk) if (ce) begin
  if (we) m[at] <= {d, ~d, d ^ 9'h155, d + 9'd7};
  if (srst) r <= 0; else if (we) r <= {d, ~d, d ^ 9'h155, d + 9'd7}; else r <= m[at]; end
always @(posedge clk) q <= r[35:27] ^ {r[17:9], 1'b0} ^ r[26:18] ^ r[8:0];
endmodule
""",
    # Two ports that both read and write, read first, 1024 x 18 and 2048 x 9.
    "dual": """module top(input clk, input wa, input wb, input [3:0] a, input [3:0] b, input [8:0] d,
  output reg [8:0] qa, output reg [8:0] qb);
reg [17:0] m [0:1023]; reg [17:0] ra, rb; reg [8:0] n [0:2047]; reg [8:0] sa, sb; integer i;
initial begin for (i = 0; i < 1024; i = i + 1) m[i] = i * 18'h2f35b; for (i = 0; i < 2048; i = i + 1) n[i] = i * 9'h9d; end
wire [9:0] pa = {a, 2'b0, a}, pb = {b, 2'b0, b} ^ 1;
always @(posedge clk) begin
  if (wa) m[pa] <= {d, ~d}; ra <= m[pa]; if (wa) n[{pa, 1'b1}] <= d; sa <= n[{pa, 1'b1}]; end
always @(posedge clk) begin
  if (wb & pb != pa) m[pb] <= {d + 9'd1, d}; rb <= m[pb]; if (wb) n[{pb, 1'b0}] <= ~d; sb <= n[{pb, 1'b0}]; end
always @(posedge clk) begin qa <= ra[17:9] ^ ra[8:0] ^ sa; qb <= rb[17:9] ^ {rb[7:0], rb[8]} ^ sb; end
endmodule
""",
    # One write and one read port with a clock each, written 32 bits wide and read 8 bits wide.
    "mixed": """module top(input clk, input ca, input we, input re, input [3:0] a, input [5:0] b, input [7:0] d, output reg [7:0] q);
reg [7:0] m [0:2047]; wire [8:0] at = {a, 1'b1, a}; wire [10:0] bt = {b[5:2], 1'b1, b}; integer k, i;
initial for (i = 0; i < 2048; i = i + 1) m[i] = i ^ i >> 5;
always @(posedge clk) if (we) for (k = 0; k < 4; k = k + 1) m[{at, 2'b0} + k] <= d + k * 8'd37;
always @(posedge ca) if (re) q <= m[bt];
endmodule
""",
    # Deep and narrow: 16384 x 1, 4096 x 4 and 8192 x 2, one of them written on the falling edge.
    "deep": """module top(input clk, input we, input [6:0] a, input [3:0] d, output reg [2:0] q, output reg o);
reg m [0:16383]; reg [3:0] n [0:4095]; reg [1:0] p [0:8191]; reg r; reg [3:0] s; reg [1:0] t; integer i;
initial for (i = 0; i < 128; i = i + 1) begin  // only the places that are used, Yosys is slow with long loops
  m[i * 129] = ^(i * 5 ^ i >> 3); n[(i * 129 >> 1) & 4095] = i * 11 >> 2; p[i * 129 >> 1] = i * 7 >> 4; end
wire [13:0] at = {a, a};
always @(posedge clk) begin if (we) m[at] <= d[0]; r <= m[at]; if (we) p[at[13:1]] <= d[3:2]; t <= p[at[13:1]]; end
always @(negedge clk) begin if (we) n[at[12:1]] <= d; else s <= n[at[12:1]]; end
always @(posedge clk) begin q <= s[2:0] ^ {t, r}; o <= s[3]; end
endmodule
""",
    # Contents that are only read, a memory with byte enables, and one that is too small for a block.
    "table": """module top(input clk, input [1:0] we, input [9:0] a, input [15:0] d, output reg [15:0] q, output reg [3:0] z);
reg [17:0] rom [0:1023]; reg [15:0] m [0:1023]; reg [3:0] few [0:7]; reg [17:0] r; reg [15:0] s; integer i;
initial begin for (i = 0; i < 1024; i = i + 1) begin rom[i] = i * i * 3 + 17; m[i] = i * 251; end
  for (i = 0; i < 8; i = i + 1) few[i] = 15 - i; end
always @(posedge clk) begin r <= rom[a]; if (we[0]) m[a & 31][7:0] <= d[7:0]; if (we[1]) m[a & 31][15:8] <= d[15:8];
  s <= m[a & 31]; if (we[0]) few[a[2:0]] <= d[3:0]; z <= few[a[5:3]]; q <= r[15:0] ^ {r[17:16], 14'b0} ^ s; end
endmodule
"""}
# Products: a stored one with enable and reset, a plain one, one from four blocks, a constant factor.
MULTIPLY = """module top(input clk, input ce, input srst, input [8:0] a, input [7:0] b, output reg [8:0] q, output [7:0] y);
wire signed [8:0] sa = a; reg signed [17:0] x = 3; reg [23:0] u = 24'h13579b; reg [17:0] v = 5;
always @(posedge clk) begin x <= {x[8:0], a} ^ x >>> 5; u <= {u[15:0], b} + u; v <= v * 5 + b; end
reg signed [35:0] p = 0, s = 0; reg [47:0] w = 0; reg [15:0] t = 0;
always @(posedge clk) if (srst) p <= 0; else if (ce) p <= x * $signed({v[16:0], 1'b1});
always @(posedge clk) begin s <= x * sa; w <= u * {u[7:0], b, v[7:0]}; t <= b * u[7:0]; end
always @(posedge clk) q <= p[35:27] ^ p[26:18] ^ p[17:9] ^ p[8:0] ^ s[26:18] ^ s[8:0] ^ w[47:39] ^ w[30:22] ^ w[8:0] ^ t[15:7];
assign y = (b * v[7:0]) >> 5;
endmodule
"""


# One memory and one stored product; small enough for every package.
# Registered products with every mix of enable and synchronous reset.
CONTROL = """module top(input clk, input ce, input srst, input [7:0] d, output reg [8:0] q);
reg signed [8:0] a = 1, b = 3; always @(posedge clk) begin a <= {a, d[3:0]} ^ d; b <= {b, d[7:2]} + d; end
reg signed [17:0] p = 0, r = 0, s = 0, t = 0, u = 0; wire [17:0] x = p ^ r ^ s ^ t ^ u;
always @(posedge clk) begin
  if (srst) p <= 0; else if (ce) p <= a * b;
  if (ce) r <= srst ? 0 : a * $signed(b ^ 9'd85);
  if (ce) s <= a * $signed(b ^ 9'd51);
  if (srst) t <= 0; else t <= a * $signed(b ^ 9'd15);
  u <= a * $signed(b ^ 9'd170); q <= x[17:9] ^ x[8:0]; end
endmodule
"""
BOTH = """module top(input clk, input we, input [3:0] a, input [7:0] d, output reg [8:0] q);
reg [17:0] m [0:1023]; reg [17:0] r; reg [6:0] c = 0; reg signed [26:0] p = 0; integer i;
initial for (i = 0; i < 1024; i = i + 1) m[i] = i * 18'h1d2c3 ^ i >> 3;
wire [9:0] at = {a, c[6:5], c[3:0]};
always @(posedge clk) begin c <= c + 1; if (we) m[at] <= {d, a[1:0], ~d}; r <= m[at];
  p <= $signed(r) * $signed({a[0], d}); q <= p[26:18] ^ p[17:9] ^ p[8:0]; end
endmodule
"""
# A register with an asynchronous reset cannot go into a multiplier.
STORED = """module top(input clk, input arst, input [7:0] d, output reg [8:0] q);
reg [8:0] a = 1, b = 3; reg [17:0] p; always @(posedge clk) begin a <= {a, d[3:0]} ^ d; b <= {b, d[7:2]} + d; end
always @(posedge clk or posedge arst) if (arst) p <= 0; else p <= a * b;
always @(posedge clk) q <= p[17:9] ^ p[8:0];
endmodule
"""
# Every RAM and nearly every multiplier of a device in one chain.
EVERY = """module top(input clk, input we, input [7:0] d, output reg [8:0] q);
wire [17:0] x [0:COUNT]; assign x[0] = {d, 1'b1, d, we}; reg [5:0] c = 0; always @(posedge clk) c <= c + 1;
wire [35:0] y [0:COUNT]; assign y[0] = 1;
genvar i; generate for (i = 0; i < COUNT; i = i + 1) begin : g
  reg [17:0] m [0:1023]; reg [17:0] r; reg signed [35:0] p = 0; integer k;
  wire [5:0] e = c ^ (i & 3); initial for (k = 0; k < 64; k = k + 1) m[k * 65 & 1023] = k * 2077 + i;
  always @(posedge clk) begin if (we) m[{c[3:0], c}] <= x[i]; r <= m[{e[3:0], e}]; end assign x[i + 1] = r ^ i;
  always @(posedge clk) p <= $signed(x[(i * 7) % COUNT + 1]) * $signed(y[i][17:0]); assign y[i + 1] = p ^ i; end endgenerate
always @(posedge clk) q <= x[COUNT][8:0] ^ x[COUNT][17:9] ^ y[COUNT][35:27] ^ y[COUNT][8:0];
endmodule
"""
# Four RAM ports that write 36 bits take the input wires of all multipliers of an XC3S50.
TIGHT = """module top(input clk, input we, input [7:0] d, output reg [8:0] q);
reg [5:0] c = 0; reg signed [17:0] u = 7, v = 9; reg signed [35:0] p = 0; wire [35:0] x [0:4]; assign x[0] = {4{d, we}};
always @(posedge clk) begin c <= c + 1; u <= {u, d} ^ u; v <= v + d; p <= u * v; end
genvar i; generate for (i = 0; i < 4; i = i + 1) begin : g reg [35:0] m [0:511]; reg [35:0] r; integer k;
  initial for (k = 0; k < 64; k = k + 1) m[k * 65 & 511] = k * 36'h987654321 ^ i;
  always @(posedge clk) begin if (we) m[{c[2:0], c}] <= x[i]; r <= m[{c[2:0], c}]; end assign x[i + 1] = r + i; end endgenerate
always @(posedge clk) q <= x[4][35:27] ^ x[4][26:18] ^ x[4][17:9] ^ x[4][8:0] ^ p[35:27] ^ p[8:0];
endmodule
"""


def can_drive(dev, pad):
    iob, buffer, *_ = dev.pads[pad]
    return "OUTPUT_ENABLE" in dev.grid.db["tiles"][iob.kind]["bels"][buffer]["bits"]


def pins_for(part, source, clocks):
    """PCF text: `clocks` on clock pads, inputs on pads that cannot drive first, the rest spread out."""
    dev = spartan.Device(part)
    pads = sorted((p for p, v in dev.bond.items() if v in dev.near), key=lambda p: dev.near[dev.bond[p]][0])
    homes, chosen = set(), {}
    for name in clocks:  # each clock on a pad with a buffer of its own
        pin = next(p for p in pads if not homes & set(dev.homes_of(dev.bond[p])))
        homes |= set(dev.homes_of(dev.bond[pin]))
        chosen[name] = pin
    ios = [p for p, v in sorted(dev.bond.items(), key=lambda x: x[1]) if v in dev.pads and p not in chosen.values()]
    ways = {f"{n}[{i}]" if w else n: d for d, n, w in ports_of(source) for i in range(w or 1)}
    outs = [x for x in labels(ports_of(source)) if x not in chosen and ways[x] != "input"]
    ins = [x for x in ways if x not in chosen and ways[x] == "input"]
    full = [p for p in ios if can_drive(dev, dev.bond[p])]
    need(len(outs) <= len(full) and len(ins) + len(outs) <= len(ios), f"{part} has too few pins")
    chosen.update((x, full[i * len(full) // len(outs)]) for i, x in enumerate(outs))
    left = sorted(set(ios) - set(chosen.values()), key=lambda p: (can_drive(dev, dev.bond[p]), dev.bond[p]))
    if len(ins) < sum(not can_drive(dev, dev.bond[p]) for p in left):
        left = left[:len(ins)]
    chosen.update((x, left[i * len(left) // len(ins)]) for i, x in enumerate(ins))
    return "".join(f"set_io {a} {b}\n" for a, b in chosen.items())


LAST = {}  # the report of the last build in this process


def build(args):
    LAST.clear()
    LAST.update(spartan.build(args))
    return dict(LAST)


# The checks of test_open_virtex.py read these names from their module.
base.virtex_grid = spartan3_grid
base.pins_for = pins_for
base.decode = SimpleNamespace(**{
    **vars(open_virtex_decode), "Image": decode.Image3, "read_packets": lambda body: decode.read_packets(body)[1],
    "read_frames": decode.read_frames, "part_of": lambda text: decode.part_of(text, database()),
    "verilog": partial(open_virtex_decode.verilog, models=blocks.MODELS)})
base.virtex = SimpleNamespace(**{
    **vars(open_virtex), "Device": spartan.Device, "Design": spartan.BlockDesign, "verify": spartan.verify,
    "build": build, "synthesize": partial(spartan.synthesize, smallest=9, cost=1.0), "write_body": spartan.write_body, "decode": base.decode,
    "Router": partial(FastRouter, avoid=spartan.ENDS, cost=spartan.COST,
                      margin=spartan.MARGIN, cap=spartan.CAP)})


def codec(device):
    """Random frames survive writing and reading, each bit belongs to one tile, damaged files are refused."""
    grid, rng = spartan3_grid(device), random.Random(device)
    frames = [rng.getrandbits(grid.frame_bits) for _ in range(grid.frames)]
    body = spartan.write_body(grid, frames)
    need(decode.read_frames(grid, base.decode.read_packets(body))[0] == frames, "frames changed")
    owner, masks = [0] * grid.frames, {}
    for tile in grid.tiles + grid.parked:
        if tile.kind not in masks:
            masks[tile.kind] = base.named_bits(grid.db["tiles"][tile.kind])
        need(not grid.read(tile, owner) & masks[tile.kind], f"{tile} overlaps another tile")
        grid.write(tile, grid.read(tile, owner) | masks[tile.kind], owner)
    tries = max(6, 4_000_000 // len(body))
    for _ in range(tries):
        spot = rng.randrange(18, len(body) - 40)
        broken = bytearray(body)
        broken[spot] ^= 1 << rng.randrange(8)
        try:
            decode.read_frames(grid, base.decode.read_packets(bytes(broken)))
        except ValueError:
            continue
        raise AssertionError(f"a flipped bit in byte {spot} went unnoticed")
    return f"codec {device}: {grid.frames} frames, {tries} damaged files rejected"


SHIFT = """reg [15:0] line = 0; always @(posedge clk) if (en) line <= {line, d[0]};"""
BAD = [
    ("unknown part", "XC3S6000-FG900", SMALL, None, {}, "not a supported part"),
    ("Spartan-3E of the other route", "XC3S500E-FG320", SMALL, None, {}, "not a supported part"),
    ("Spartan-3E package of the other route", "XC3S1600E-FT256", SMALL, None, {}, "not a supported part"),
    ("package of another device", "XC3S50-FT256", SMALL, None, {}, "not a supported part"),
    ("speed grade that does not exist", "XC3S50-7TQ144", SMALL, None, {}, "not a supported part"),
    ("no such pin", "XC3S50-TQ144", SMALL, ("q[0]", "P145"), {}, "has no pin"),
    ("supply pin", "XC3S50-TQ144", SMALL, ("q[0]", "{GND}"), {}, "not an I/O"),
    ("pin used twice", "XC3S50-TQ144", SMALL, ("q[0]", "{q[1]}"), {}, "duplicate"),
    ("port without a pin", "XC3S50-TQ144", SMALL, ("q[0]", None), {}, "has no pin"),
    ("output on a pin that can only be an input", "XC3S50A-TQ144", SMALL, ("q[0]", "{IP}"), {}, "can only be an input"),
    ("bidirectional pin that can only be an input", "XC3SD1800A-CS484", SMALL, ("io", "{IP}"), {}, "can only be an input"),
    ("output on a Spartan-3E pin that can only be an input", "XC3S1600E-FG320", SMALL, ("q[0]", "{IP}"), {}, "can only be an input"),
    ("I/O standard without data", "XC3S50-TQ144", SMALL, None, {"io_standard": "LVDS_25"}, "I/O standard"),
    ("supply that the family does not have", "XC3S50-TQ144", SMALL, None, {"vccaux": "3.3"}, "fixed VCCAUX"),
    ("supply that Spartan-3E does not have", "XC3S1600E-FG320", SMALL, None, {"vccaux": "3.3"}, "fixed VCCAUX"),
    ("supply that the flash memory does not allow", "XC3S50AN-TQG144", SMALL, None, {"vccaux": "2.5"}, "3.3 V"),
    ("I/O standard without data in the PCF", "XC3S50-TQ144", SMALL, "-io_std LVDS_25", {}, "I/O standard"),
    ("supply that the flash memory does not allow, in the PCF", "XC3S50AN-TQG144", SMALL, "set_vccaux 2.5", {}, "3.3 V"),
    ("supply that the family does not have, in the PCF", "XC3S50-TQ144", SMALL, "set_vccaux 3.3", {}, "fixed VCCAUX"),
    ("latch", "XC3S50-TQ144", SMALL.replace("assign z", "reg l; always @* if (en) l = io; assign z = l ^ 1; wire u"),
     None, {}, "not supported"),
    ("set and reset on one register", "XC3S50-TQ144", SMALL.replace(
        "if (rst) s <= 1; else s", "if (rst) s <= 1; else if (en) s <= 0; else s").replace(
        "posedge rst)", "posedge rst or posedge en)"), None, {}, ""),
    ("vendor block", "XC3S50-TQ144", SMALL.replace("assign z =", """wire m; RAMB16_S1 r(.CLK(clk), .ADDR({14{en}}),
     .DI(d[0]), .DO(m), .EN(1'b1), .WE(en), .SSR(1'b0)); assign z = m ^"""), None, {}, "RAMB16_S1"),
    ("vendor multiplier", "XC3SD1800A-CS484", SMALL.replace("assign z =", """wire [35:0] m;
     MULT18X18 r(.A({18{d[0]}}), .B({18{d[1]}}), .P(m)); assign z = ^m ^"""), None, {}, "MULT18X18"),
    ("Spartan-3E multiplier", "XC3S1600E-FG320", SMALL.replace("assign z =", """wire [35:0] m; MULT18X18SIO r(.A({18{d[0]}}),
     .B({18{d[1]}}), .P(m), .CLK(clk), .CEA(1'b1), .CEB(1'b1), .CEP(1'b1)); assign z = ^m ^"""), None, {}, "MULT18X18SIO"),
    ("too many block RAMs", "XC3S50A-TQ144", SMALL.replace("assign z =", """wire [3:0] x; assign z = ^x ^ io ^""").replace(
        "endmodule", """genvar i; generate for (i = 0; i < 4; i = i + 1) begin : g reg [35:0] m [0:511], r;
     always @(posedge clk) begin if (en) m[{c, d[i]}] <= {c, q, q, c, d}; r <= m[{d[i], c}]; end assign x[i] = ^r; end
     endgenerate endmodule"""), None, {}, "4 block RAMs, the device has 3"),
    ("too large", "XC3S50-TQ144", SMALL.replace("assign z =", """reg [1999:0] big = 0;
     always @(posedge clk) big <= {big, ^big[99:0] ^ d[0]}; assign z = big[1999] ^"""), None, {}, "slices"),
    ("two drivers", "XC3S50-TQ144", SMALL.replace("assign z =", "assign z = 1'b1; assign z ="), None, {}, ""),
    ("loop", "XC3S50-TQ144", SMALL.replace("assign z =", "wire l = ~(l & en); assign z = l ^"), None, {}, ""),
]


def refusal(case):
    """The build stops with a message and leaves no output folder."""
    name, part, source, change, options, words = case
    pcf = pins_for(part if part in PARTS else "XC3S50-TQ144", SMALL, ["clk"])
    if isinstance(change, str):
        pcf = pcf.replace("set_io", "set_io " + change) if change[0] == "-" else change + "\n" + pcf
    elif change:
        dev, at = spartan.Device(part), dict(line.split()[1:] for line in pcf.splitlines())
        table = {**at, "GND": next(p for p, v in dev.bond.items() if v == "GND"),
                 "IP": next((p for p, v in dev.bond.items() if v in dev.pads and not can_drive(dev, v)
                             and p not in at.values()), None)}
        port, pin = change
        at[port] = table[pin[1:-1]] if pin and pin[0] == "{" else pin
        need(pin is None or at[port], f"{name}: no such pin in {part}")
        pcf = "".join(f"set_io {a} {b}\n" for a, b in at.items() if b)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "top.v").write_text(source)
        (folder / "top.pcf").write_text(pcf)
        args = argparse.Namespace(device=part, source=[folder / "top.v"], pcf=folder / "top.pcf", top="top",
                                  yosys=TOOLS.yosys, out=folder / "out", **options)
        try:
            spartan.build(args)
        except ValueError as exc:
            need(words in str(exc), f"{name}: unexpected message {exc}")
            need(not (folder / "out").exists(), f"{name}: output was left behind")
            return f"refused {name}: {str(exc)[:150]}"
    raise AssertionError(f"{name}: accepted")


def existing(_):
    """An output folder that exists is left alone."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "out").mkdir()
        (folder / "out/keep").write_text("mine")
        try:
            base.build(folder, "XC3S50-TQ144", SMALL, pins_for("XC3S50-TQ144", SMALL, ["clk"]))
        except (ValueError, OSError) as exc:
            need([p.name for p in (folder / "out").iterdir()] == ["keep"], "the folder was changed")
            return f"refused existing output folder: {str(exc)[-80:]}"
    raise AssertionError("an existing output folder was accepted")


def options(part):
    """The I/O standard and VCCAUX of the PCF have the effect of the command line options."""
    plain, seen = pins_for(part, SMALL, ["clk"]), []
    marked = plain.replace("set_io", "set_io -io_std lvcmos25")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "top.v").write_text(SMALL)
        cases = [(plain, {}), (plain, {"io_standard": "LVCMOS25"}), (marked, {})]
        if spartan.Device(part).grid.new:
            cases += [(plain, {"io_standard": "LVCMOS25", "vccaux": "3.3"}), ("set_vccaux 3.3\n" + marked, {})]
        for n, (pcf, given) in enumerate(cases):
            (folder / "top.pcf").write_text(pcf)
            report = spartan.build(argparse.Namespace(device=part, source=[folder / "top.v"], pcf=folder / "top.pcf", top="top",
                                                      yosys=TOOLS.yosys, out=folder / str(n), **given))
            seen.append((report["io_standard"], report["sha256"]))
    need(seen[1] == seen[2] and seen[3:4] == seen[4:] and len(set(seen)) == len(cases) // 2 + 1, f"PCF options differ: {seen}")
    return f"PCF options on {part}: {seen[-1][0]}"


def placing(full):
    """The placer for large designs on a made-up device, `full` percent full: every slice has a place of its own."""
    rng, columns = random.Random(full), [c for c in range(2, 40) if c % 13]
    rows = [r + half for r in range(1, 41) for half in (0.0, 0.5)]
    holes = {(c, r) for c in columns if 10 < c < 18 for r in rows if 12 <= r < 20}
    room, sizes = 2 * (len(columns) * len(rows) - len(holes)), []
    while sum(sizes) < room * full // 100 - 16:
        sizes.append(rng.choice((1,) * 40 + (4, 16)))
    groups, count = [[None] * n for n in sizes], sum(sizes)
    nets = [([n, *(max(0, n - rng.randrange(1, 60)) for _ in range(rng.randrange(1, 5)))], []) for n in range(count)]
    nets += [([rng.randrange(count)], [(rng.choice((0, 41)), rng.randrange(1, 41))]) for _ in range(40)]
    need(count >= packer.LARGE, f"only {count} slices")
    site, first, final = packer.place(groups, columns, rows, nets, 1, 1.0, holes)
    need(site == packer.place(groups, columns, rows, nets, 1, 1.0, holes)[0], "two runs differ")
    need(len(set(site)) == count and not holes & {s[:2] for s in site}, "slices share a place or sit where none is")
    need({s[0] for s in site} <= set(columns) and {s[1] for s in site} <= set(rows), "a slice is outside")
    at = 0
    for size in sizes:
        foot = rows.index(site[at][1])
        need(site[at:at + size] == [(site[at][0], rows[foot + k], site[at][2]) for k in range(size)], "a chain is torn")
        at += size
    large, packer.LARGE = packer.LARGE, count + 1
    try:
        plain = packer.place(groups, columns, rows, nets, 1, 1.0, holes)[2]
    finally:
        packer.LARGE = large
    need(final < 0.9 * plain, f"nets of {final:.0f} tiles, {plain:.0f} the plain way")
    return f"placed {count} slices on {room} places: nets of {final:.0f} tiles, {plain:.0f} the plain way"


def limit(part):
    """The search for wires ends with a message when it takes too long, and leaves no output."""
    effort, open_virtex_route.EFFORT = open_virtex_route.EFFORT, (10, 0)
    try:
        return refusal(("a search that takes too long", part, SMALL, None, {}, "does not route: too many wires in one place"))
    finally:
        open_virtex_route.EFFORT = effort


def every_pad(part):
    """Registers from input pads to output pads, in four clock domains, with a counter mixed in."""
    dev = spartan.Device(part)
    drive = [can_drive(dev, v) for v in dev.bond.values() if v in dev.pads]
    clocks = [line.split()[2] for line in pins_for(part, "module top(input [3:0] ck);", CLOCKS).splitlines()]
    spent = sum(can_drive(dev, dev.bond[p]) for p in clocks)
    outs = min(len(drive) // 2, sum(drive) - spent)
    ins = len(drive) - 4 - outs
    return f"""module top(input [3:0] ck, input [{ins - 1}:0] a, output reg [{outs - 1}:0] q);
reg [{ins - 1}:0] r = 0; reg [15:0] c = 0;
always @(posedge ck[0]) c <= c + 16'h1235;
genvar i; generate
for (i = 0; i < {ins}; i = i + 1) begin : in always @(posedge ck[i % 4]) r[i] <= a[i]; end
for (i = 0; i < {outs}; i = i + 1) begin : out initial q[i] = i % 3 == 0;
  always @(posedge ck[(i + 1) % 4]) q[i] <= r[i % {ins}] ^ r[(i + 7) % {ins}] ^ c[i % 16]; end
endgenerate
endmodule
"""


CLOCKS = tuple(f"ck[{i}]" for i in range(4))


def pads(part):
    return base.behaviour(("every pad", every_pad(part), part, CLOCKS, 4, 400))


def hard(job):
    """A design with memories or products: the expected number of blocks, readback and simulation."""
    name, part, rams, products = job
    source = {"multiply": MULTIPLY, "control": CONTROL, "both": BOTH, "tight": TIGHT, "stored": STORED}.get(name) or (
        EVERY.replace("COUNT", name[6:]) if name.startswith("every") else RAMS[name])
    row = base.behaviour((name, source, part, ("clk", "ca") if "input ca" in source else ("clk",), 2, 3000))
    need((LAST["block_rams"], LAST["multipliers"]) == (rams, products),
         f"{name} on {part}: {LAST['block_rams']} block RAMs and {LAST['multipliers']} multipliers")
    return row


def hard_flips(job):
    """As flips, for a design with a block RAM and a multiplier."""
    plain, base.SMALL = base.SMALL, BOTH
    try:
        return base.flips(job)
    finally:
        base.SMALL = plain


def contents(name, image):
    """Two published images whose memory contents are published as well: do they sit where we put them?"""
    ram = lambda site: image.cells[site + ".BRAM"][1]
    if name == "d70c4a00dbd5":  # Staszek1903/VHDL_VGA_driver, ipcore_dir/graphic_ram.mif, three RAMs 16384 x 1
        bits = [ram(s)["=DATA"] for s in ("X9Y5", "X9Y9", "X9Y1")]
        text = "\n".join("".join(str(b >> i & 1) for b in bits) for i in range(1232))
        need(hashlib.sha256(text.encode()).hexdigest() ==
             "51ca10276b4988b62e0f02f7bb9d6bbbe0f6116be89edb6ff606a6e00648771f", "other memory contents")
        return ", 1232 words of 3 bits as published"
    if name == "7cda2263ce66":  # cronof/Homebrew-Computer, Precess-CPU/program1.coe, 256 x 16 in one RAM 512 x 36
        program = [0x10A0, 0x1001, 0x1012, 0x4011, 0x5020, 0xB070, 0xA030, 0xF100, 0xD000]
        rows = [ram("X28Y9")["=DATA"] >> 32 * i & 0xFFFFFFFF for i in range(512)]
        words = [sum((rows[2 * n + k // 4] >> 8 * (k % 4) & 3) << 2 * k for k in range(8)) for n in range(256)]
        need(words == program + [0] * 247 and not any(r & ~0x03030303 for r in rows), "other memory contents")
        return ", 256 words of 16 bits as published"
    return ""


def vendor(path):
    """A published image: checksums, frames, one driver per wire, and the same bytes when written again.

    Compressed images and debug images, which repeat the address of each frame, are only decoded."""
    raw = path.read_bytes()
    grid, frames, registers, header, packets = decode.load(raw)
    name = header.get("b", "image without a header")
    if registers["compressed"] or "debug" in registers:
        same = "compressed" if registers["compressed"] else "debug image"
    else:
        names = set(spartan.START) if grid.new else {"COR0"}
        need(spartan.write_body(grid, frames, {k: v for k, v in registers.items() if k in names and k != "MASK"}) ==
             (open_virtex_decode.read_header(raw)[1] if header else raw), f"{path.name}: other bytes after writing it again")
        same = "same bytes"
    try:
        image, kinds = decode.Image3(grid, frames), {}
    except ValueError as exc:
        need(re.search("latches in pads|linked input registers", str(exc)), f"{path.name}: {exc}")
        return f"vendor {name}: {same}, not decoded further: {exc}"
    left = image.leftovers()
    for kind, _ in image.cells.values():
        kinds[kind] = kinds.get(kind, 0) + 1
    return f"vendor {name}: {sum(kinds.values())} cells {kinds}, {len(left)} tiles with other settings, {same}" + \
        contents(hashlib.sha256(raw).hexdigest()[:12], image)


def run(job):
    kind, item = job
    spartan.parts = LISTED if kind == "refusal" else lambda: ROWS + EXTRA
    try:
        result = (globals().get(kind) or getattr(base, kind))(item)
        if isinstance(result, dict):
            result.update({k: LAST[k] for k in ("block_rams", "multipliers")}, sha256=result.pop("sha256"))
        return True, result
    except Exception as exc:
        return False, f"FAIL {kind} {item if isinstance(item, (str, Path, int)) else item[0]}: {type(exc).__name__}: {str(exc)[-500:]}"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yosys", required=True)
    parser.add_argument("--iverilog")
    parser.add_argument("--vvp")
    parser.add_argument("--vendor", type=Path)
    parser.add_argument("--sweep", action="store_true")
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--only", default="")
    parser.add_argument("--jobs", type=int, default=4)
    parser.parse_args(namespace=TOOLS)
    if TOOLS.sweep:
        jobs = [("behaviour", (f"fill {n}", FILL.replace("STAGES", str(n)), p, ("clk",), 1, 1000))
                for n, p in ((20, "XC3S50A-TQ144"), (100, "XC3S1000-FG456"), (150, "XC3S2000-FG456"), (150, "XC3S5000-FG900"))]
        jobs += [("pads", p) for p in PARTS]
        jobs += [("hard", ("every 84", "XC3SD1800A-CS484", 84, 83))] + [("hard", ("both", p, 1, 1)) for p in PARTS]
    else:
        jobs = [("codec", d) for d in sorted(DEVICES + SMALLER, key=lambda d: -spartan3_grid(d).frames)]
        jobs += [("refusal", c) for c in BAD] + [("existing", "folder")]
        jobs += [("placing", n) for n in (30, 60, 95)] + [("limit", "XC3S50-TQ144")]
        jobs += [("options", p) for p in ("XC3S50A-VQ100", "XC3S250E-VQ100")]
        jobs += [("flips", (p, n, 60)) for n, p in enumerate(("XC3S50-VQ100", "XC3S50A-VQ100", "XC3S100E-VQ100"))]
        jobs += [("hard_flips", (p, n, 60)) for n, p in enumerate(
            ("XC3S50-VQ100", "XC3S50A-VQ100", "XC3SD1800A-CS484", "XC3S100E-VQ100"))]
        # Each family has other widths and multipliers. Only Spartan-3E has words of 2 bits, so "deep" needs one block less.
        four = "XC3S200-FT256", "XC3S700A-FG400", "XC3SD1800A-CS484", "XC3S500E-FG320"
        jobs += [("hard", (n, p, rams, 0)) for n, counts in (
            ("wide", (1, 1, 1, 1)), ("dual", (2, 2, 2, 2)), ("mixed", (1, 1, 1, 1)), ("deep", (4, 4, 7, 3)), ("table", (3, 3, 3, 3)))
            for p, rams in zip(four, counts)] + [("hard", ("multiply", p, 0, n)) for p, n in zip(four, (8, 8, 3, 8))]
        jobs += [("hard", ("control", p, 0, 5)) for p in four]
        jobs += [("hard", x) for x in (("every 12", "XC3S200-FT256", 12, 11), ("every 3", "XC3S50A-TQ144", 3, 2),
                                       ("tight", "XC3S50-TQ144", 4, 0), ("both", "XC3S1600E-FG320", 1, 1), ("both", "XC3S5000-FG900", 1, 1),
                                       ("every 4", "XC3S100E-VQ100", 4, 3), ("stored", "XC3S50A-VQ100", 0, 1),
                                       ("stored", "XC3SD1800A-FG676", 0, 0))]
        jobs += [("behaviour", job) for job in (
            ("small", SMALL, "XC3S50-CP132", ("clk",), 1, 2000), ("small", SMALL, "XC3S200AN-FTG256", ("clk",), 1, 2000),
            ("mixed", MIXED, "XC3S200-FT256", FIVE, 5, 1000), ("mixed", MIXED, "XC3S700A-FG400", FIVE, 5, 1000),
            ("mixed", MIXED, "XC3SD1800A-CS484", FIVE, 5, 1000), ("edge", EDGE, "XC3S400-TQ144", ("clk", "slow"), 1, 2000),
            ("edge", EDGE, "XC3S50A-VQ100", ("clk", "slow"), 1, 2000),
            ("fill 60", FILL.replace("STAGES", "60"), "XC3S1000-FG456", ("clk",), 1, 300),
            ("small", SMALL, "XC3S1600E-FG484", ("clk",), 1, 2000), ("small", SMALL, "XC3S4000-FG676", ("clk",), 1, 2000),
            ("mixed", MIXED, "XC3S500E-FG320", FIVE, 5, 1000), ("edge", EDGE, "XC3S250E-VQ100", ("clk", "slow"), 1, 2000))]
        if TOOLS.vendor:
            jobs += [("vendor", p) for p in sorted(TOOLS.vendor.glob("*.bit"))]
    jobs = [j for j in jobs if re.search(TOOLS.only, f"{j[0]} {j[1]}")]
    began, results = time.perf_counter(), []
    with Pool(TOOLS.jobs, initializer=base.share, initargs=(vars(TOOLS),)) as pool:
        for ok, line in pool.imap(run, jobs, chunksize=1):
            results.append((ok, line))
            print(line if isinstance(line, str) else "built " + ", ".join(
                f"{k} {v}" for k, v in line.items() if k != "sha256"), flush=True)
    rows = [r for ok, r in results if isinstance(r, dict)]
    failed = [r for ok, r in results if not ok]
    print(f"{len(results) - len(failed)}/{len(jobs)} checks passed in {time.perf_counter() - began:.0f} s")
    if TOOLS.csv and not failed:
        with TOOLS.csv.open("w", newline="") as stream:
            out = csv.DictWriter(stream, rows[0], lineterminator="\n")
            out.writeheader()
            out.writerows(rows)
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
