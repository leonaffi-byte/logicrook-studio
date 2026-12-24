#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Virtex-generation images: codec, corruption, rejection, bit flips, simulation, package sweep.

  python test_open_virtex.py --yosys EXE [--iverilog EXE --vvp EXE] [--vendor DIR]
      [--sweep [--csv FILE] | --every-bit] [--only REGEX] [--jobs N]

The default run takes about a minute. --sweep builds one design for each part in
lib/open_virtex.tsv, which uses every bonded I/O pad and every clock pad, and fills two devices. --every-bit flips each
bit that the readback of a small design looks at.
--vendor holds published .bit files, see results/open-virtex/README.md.
"""
import argparse
import csv
from multiprocessing import Pool
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import open_virtex as virtex
from open_virtex_grid import virtex_grid

decode = virtex.decode
TOOLS = argparse.Namespace()
PARTS = [r["part"] for r in csv.DictReader((ROOT / "lib/open_virtex.tsv").open(), delimiter="\t")]
DIES = sorted({p.partition("-")[0] for p in PARTS})

SMALL = """module top(input clk, input rst, input en, input [3:0] d, inout io, output reg [7:0] q, output z, output reg s);
reg [7:0] c = 8'h5; reg oe = 0;
always @(posedge clk) if (rst) c <= 3; else if (en) c <= c + d;
always @(posedge clk or posedge rst) if (rst) s <= 1; else s <= ^c;
always @(posedge clk) begin q <= c - {d, d}; oe <= c[3]; end
assign io = oe ? c[0] : 1'bz;
assign z = io & en;
endmodule
"""
# Five clocks, 48-bit carry, set and reset values that differ from the start value, multiplier, memory, bus.
MIXED = """module top(input clk, input ca, input cb, input cc, input cd, input arst, input srst, input we,
  input [2:0] wa, input [2:0] ra, input [7:0] di, output reg [7:0] rd, output reg [7:0] x,
  output [3:0] many, output par, output tog, inout [7:0] bus);
reg [47:0] wide = 0; reg [7:0] file [0:7]; reg [15:0] prod = 0; reg [2:0] st = 3'b001; reg [7:0] hold = 0;
reg ta = 0, tb = 0, tc = 0, td = 0;
always @(posedge clk) begin
  wide <= wide + {40'h0123456789, di};
  if (we) file[wa] <= di;
  rd <= file[ra];
  prod <= di * wide[15:8];
  if (srst) hold <= 8'hf0; else if (we & ~ra[0]) hold <= hold ^ bus;
  x <= wide[47:40] ^ prod[7:0] ^ hold;
end
always @(posedge clk or posedge arst)
  if (arst) st <= 3'b010; else case (st) 1: st <= 2; 2: st <= we ? 4 : 2; default: st <= 1; endcase
always @(posedge ca) ta <= ~ta;
always @(posedge cb) tb <= ta ^ tb;
always @(negedge cc) tc <= ~tc;
always @(posedge cd or posedge arst) if (arst) td <= 1; else td <= ~td;
assign many = {ta, tb, tc, td}, par = ^wide ^ ^prod ^ ^st, tog = (di == 8'h5a) || (wide[7:0] < di);
assign bus = st[1] ? hold : 8'hzz;
endmodule
"""
# Shift registers with feedback and adders between them, to fill a device.
FILL = """module top(input clk, input en, input [7:0] d, output reg [15:0] q);
wire [31:0] x [0:STAGES]; assign x[0] = {4{d}};
genvar i; generate for (i = 0; i < STAGES; i = i + 1) begin : g
  reg [31:0] a = 32'h1 << i % 32, s = 0;
  always @(posedge clk) if (en) begin a <= {a[30:0], a[31] ^ a[21] ^ a[1] ^ a[0] ^ x[i][5]};
    s <= s + (a ^ {x[i][15:0], x[i][31:16]}); end
  assign x[i + 1] = s;
end endgenerate
always @(posedge clk) q <= x[STAGES][15:0] ^ x[STAGES][31:16] ^ x[STAGES / 2][15:0];
endmodule
"""
# A clock on an ordinary pad, a divided clock, a clock pad read as data, constants, an open-drain pin.
EDGE = """module top(input clk, input slow, input s, input r_n, input d, input unused, output reg q, output reg p,
  output reg both, output same, output off, output one, output zero, output [3:0] k, inout od);
reg [3:0] div = 9; reg [3:0] n = 0; reg [1:0] m = 2'b10;
always @(posedge clk) div <= div + 1;
always @(posedge div[2]) n <= n + 1;
always @(posedge slow) begin q <= d ^ clk; p <= n[1]; end
always @(posedge clk) if (!r_n) both <= 0; else if (s) both <= 1; else if (d) both <= ~both;
always @(negedge slow or negedge r_n) if (!r_n) m <= 2'b01; else m <= {m[0], m[1] ^ d};
assign same = d, off = 1'bz, one = 1, zero = 0, k = n ^ {2'b0, m}, od = s ? 1'b0 : 1'bz;
endmodule
"""


def need(ok, message):
    if not ok:
        raise AssertionError(message)


def ports_of(source):
    """[(direction, name, width)] of module top."""
    head = re.search(r"module\s+top\s*\((.*?)\);", source, re.S)[1]
    return [(m[1], m[3], int(m[2]) + 1 if m[2] else 0)
            for m in re.finditer(r"\b(input|output|inout)\s+(?:reg\s+)?(?:\[(\d+):0\]\s*)?(\w+)", head)]


def labels(ports):
    return [f"{n}[{i}]" if w else n for _, n, w in ports for i in range(w or 1)]


def pins_for(part, source, clocks):
    """PCF text: `clocks` on clock pads as far as they go, everything else spread over the package."""
    dev = virtex.Device(part)
    pads = sorted((p for p, v in dev.bond.items() if v in virtex.CLOCK_PAD), key=lambda p: dev.bond[p])
    ios = [p for p, v in sorted(dev.bond.items(), key=lambda x: x[1]) if v.startswith("IOB_")]
    chosen = dict(zip(clocks, pads))
    rest = [x for x in labels(ports_of(source)) if x not in chosen]
    need(len(rest) <= len(ios), f"{part} has too few pins")
    chosen.update((x, ios[i * len(ios) // len(rest)]) for i, x in enumerate(rest))
    return "".join(f"set_io {a} {b}\n" for a, b in chosen.items())


def build(folder, part, source, pcf):
    (folder / "top.v").write_text(source)
    (folder / "top.pcf").write_text(pcf)
    out = folder / "out"
    args = argparse.Namespace(device=part, source=[folder / "top.v"], pcf=folder / "top.pcf", top="top",
                              yosys=TOOLS.yosys, out=out)
    report = virtex.build(args)
    return report, (out / "design.bit").read_bytes()


def simulate(folder, source, raw, pads, clocks, cycles):
    """Decoded image beside the source, random inputs. Returns (comparisons, output changes)."""
    header, body = decode.read_header(raw)
    grid = virtex_grid(decode.part_of(header["b"])[0])
    image = decode.Image(grid, decode.read_frames(grid, decode.read_packets(body))[0])
    (folder / "chip.v").write_text(decode.verilog(image, pads))
    ports = ports_of(source)
    ins = [(n, w or 1) for d, n, w in ports if d == "input"]
    outs = [(n, w or 1) for d, n, w in ports if d != "input"]
    both = [(n, w or 1) for d, n, w in ports if d == "inout"]
    text = ["`timescale 1ns/1ps", "module tb;"]
    text += [f"reg [{w - 1}:0] {n} = {int(n.endswith('_n'))};" for n, w in ins]
    text += [f"wire [{w - 1}:0] a_{n}, b_{n};" for n, w in outs]
    text += [f"reg [{w - 1}:0] d_{n} = 0; assign (pull1, pull0) a_{n} = d_{n}; assign (pull1, pull0) b_{n} = d_{n};"
             for n, w in both]
    text.append("top u_source(" + ", ".join(f".{n}({'' if d == 'input' else 'a_'}{n})" for d, n, _ in ports) + ");")
    text.append("chip u_image(" + ", ".join(
        f".\\{n}{f'[{i}]' if w else ''} ({'' if d == 'input' else 'b_'}{n}{f'[{i}]' if w else ''})"
        for d, n, w in ports for i in range(w or 1)) + ");")
    total = sum(w for _, w in outs)
    text.append(f"wire [{total - 1}:0] a_all = {{{', '.join('a_' + n for n, _ in outs)}}};")
    text.append(f"wire [{total - 1}:0] b_all = {{{', '.join('b_' + n for n, _ in outs)}}};")
    text.append(f"reg [{total - 1}:0] last = 0; integer i, k, bad = 0, moves = 0, seen = 0;")
    text.append(f"""task check; begin
  seen = seen + 1; if (a_all !== last) moves = moves + 1; last = a_all;
  for (k = 0; k < {total}; k = k + 1) if (a_all[k] !== 1'bx && a_all[k] !== b_all[k]) begin
    bad = bad + 1; if (bad < 5) $display("bit %0d at %0t: source %b image %b", k, $time, a_all[k], b_all[k]); end
end endtask""")
    free = [(n, w) for n, w in ins if n not in {c.partition("[")[0] for c in clocks}]
    text.append(f"initial begin #5; for (i = 0; i < {cycles}; i = i + 1) begin")
    text += [f"{n} = " + (f"($random % 5) != 0 ^ {int(not n.endswith('_n') and 'rst' in n)};" if w == 1 else
                          "{" + ", ".join(["$random"] * (w // 32 + 1)) + "};") for n, w in free]
    text += [f"d_{n} = $random;" for n, _ in both] + ["#10; check;"]
    text += [f"{c} = 1; #7; check; {c} = 0; #7; check;" for c in clocks]
    text.append('end $display("RESULT %0d %0d %0d", seen, bad, moves); $finish; end endmodule')
    (folder / "tb.v").write_text("\n".join(text) + "\n")
    subprocess.run([TOOLS.iverilog, "-g2012", "-o", "tb.vvp", "tb.v", "chip.v", "top.v"], cwd=folder, check=True,
                   capture_output=True, timeout=120)
    log = subprocess.run([TOOLS.vvp, "-n", "tb.vvp"], cwd=folder, capture_output=True, text=True, timeout=300).stdout
    seen, bad, moves = map(int, re.search(r"RESULT (\d+) (\d+) (\d+)", log).groups())
    need(bad == 0, f"{bad} differences in simulation\n{log[:400]}")
    need(moves > cycles // 4, f"the outputs moved only {moves} times")
    return seen, moves


# Checks. Each one returns a line for the log.
def named_bits(info):
    """Mask of the bits that a tile class gives a meaning."""
    bits = {b for m in info["mux"] for b in m[1]} | {s[3] for s in info["switch"]}
    for bel in info["bels"].values():
        bits |= {b for x in bel["bits"].values() for b in x} | {b for x in bel["enum"].values() for b in x[0]}
        bits |= {b for x in bel["in"].values() for b in x[1:]}
    return sum(1 << b for b in {max(b, ~b) for b in bits})


def codec(die):
    """Random frames survive writing and reading; every bit belongs to one tile."""
    grid, rng = virtex_grid(die.lower()), random.Random(die)
    frames = [rng.getrandbits(grid.frame_bits) for _ in range(grid.frames)]
    body = virtex.write_body(grid, frames)
    need(decode.read_frames(grid, decode.read_packets(body))[0] == frames, "frames changed")
    owner, masks = [0] * grid.frames, {}
    for tile in grid.tiles + grid.parked:
        if tile.kind not in masks:
            masks[tile.kind] = named_bits(grid.db["tiles"][tile.kind])
        need(not grid.read(tile, owner) & masks[tile.kind], f"{tile} overlaps another tile")
        grid.write(tile, grid.read(tile, owner) | masks[tile.kind], owner)
    for _ in range(40):
        spot = rng.randrange(8, len(body) - 16)
        broken = bytearray(body)
        broken[spot] ^= 1 << rng.randrange(8)
        try:
            decode.read_frames(grid, decode.read_packets(bytes(broken)))
        except ValueError:
            continue
        raise AssertionError(f"a flipped bit in byte {spot} went unnoticed")
    return f"codec {die}: {grid.frames} frames, 40 damaged files rejected"


BAD = [
    ("unknown part", "XC2S50-BG560", SMALL, None, "not a supported part"),
    ("part without data", "XCV50E-PQ240", SMALL, None, "not a supported part"),
    ("speed grade that does not exist", "XC2S50-9TQ144", SMALL, None, "not a supported part"),
    ("no such pin", "XC2S15-VQ100", SMALL, ("set_io q[0] .*", "set_io q[0] P101"), "has no pin"),
    ("other I/O standard", "XC2S15-VQ100", SMALL, ("set_io q[0]", "set_io -io_std LVCMOS33 q[0]"), "every pad the same"),
    ("supply pin", "XC2S15-VQ100", SMALL, ("set_io q[0] .*", "set_io q[0] GND"), "expected set_io"),
    ("supply pin by number", "XC2S15-VQ100", SMALL, ("set_io q[0] .*", "set_io q[0] {GND}"), "not an I/O"),
    ("pin used twice", "XC2S15-VQ100", SMALL, ("set_io q[0] .*", "set_io q[0] {q[1]}"), "duplicate"),
    ("port without a pin", "XC2S15-VQ100", SMALL, ("set_io q[0] .*", ""), "has no pin"),
    ("pin without a port", "XC2S15-VQ100", SMALL, ("set_io q[0] ", "set_io other {free}\nset_io q[0] "), "no port other"),
    ("output on a clock pad", "XC2S15-VQ100", SMALL, ("set_io q[0] .*", "set_io q[0] {CLK5}"), "can only be an input"),
    ("option that is not supported", "XC2S15-VQ100", SMALL, ("set_io q[0] ", "set_io -pullup yes q[0] "), "expected"),
    ("latch", "XC2S15-VQ100", SMALL.replace("assign z", "reg l; always @* if (en) l = io; assign z = l ^ 1; wire u"),
     None, "not supported"),
    ("asynchronous set with reset", "XC2S15-VQ100", SMALL.replace(
        "if (rst) s <= 1; else s", "if (rst) s <= 1; else if (en) s <= 0; else s").replace("posedge rst)", "posedge rst or posedge en)"),
     None, ""),
    ("too large", "XC2S15-VQ100", SMALL.replace("assign z =", """reg [499:0] big = 0;
     always @(posedge clk) big <= {big, ^big ^ d[0]}; assign z = big[499] ^"""), None, "slices"),
    ("two drivers", "XC2S15-VQ100", SMALL.replace("assign z =", "assign z = 1'b1; assign z ="), None, ""),
    ("loop", "XC2S15-VQ100", SMALL.replace("assign z =", "wire l = ~(l & en); assign z = l ^"), None, ""),
]


def refusal(case):
    name, part, source, change, words = case
    good = "XC2S15-VQ100" if change is None else part
    pcf = pins_for(good, SMALL, ["clk"])
    if change:
        dev, at = virtex.Device(good), dict(line.split()[1:] for line in pcf.splitlines())
        table = {**at, "GND": next(p for p, v in dev.bond.items() if v == "GND"),
                 "CLK5": next(p for p, v in dev.bond.items() if v == "CLK5"),
                 "free": next(p for p, v in dev.bond.items() if v.startswith("IOB") and p not in at.values())}
        old, new = change
        for key, value in table.items():
            new = new.replace("{" + key + "}", value)
        pattern = re.escape(old).replace(r"\.\*", ".*").replace("\\ ", " ")
        pcf, count = re.subn(pattern, lambda _: new, pcf)
        need(count == 1, f"{name}: the test did not change the pins")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        try:
            build(folder, part, source, pcf)
        except ValueError as exc:
            need(words in str(exc), f"{name}: unexpected message {exc}")
            need(not (folder / "out").exists(), f"{name}: output was left behind")
            return f"refused {name}: {exc}"
    raise AssertionError(f"{name}: accepted")


def prepare(part):
    """A verified design with what the readback needs."""
    tmp = tempfile.TemporaryDirectory()
    folder, dev = Path(tmp.name), virtex.Device(part)
    (folder / "top.v").write_text(SMALL)  # also read by simulate
    args = argparse.Namespace(source=[folder / "top.v"], top="top", yosys=TOOLS.yosys)
    path = virtex.synthesize(args, dev, folder)
    design = virtex.Design(dev, path, "top", virtex.read_pins(pins_for(part, SMALL, ["clk"]), dev))
    design.connect()
    design.place(1)
    router = virtex.Router(dev.grid)
    design.route(router)
    return tmp, dev, design, path, design.write(router)


def flips(job):
    """Flip one configuration bit at a time, with correct checksums, and expect a refusal.

    Some changes keep the function and pass, such as an input that takes the same net from another
    wire. If the decoded netlist changed at all, it has to match the source in a simulation as well.
    `count` None tries every bit that the readback looks at, one shard of four for each seed.
    """
    part, seed, count = job
    tmp, dev, design, path, frames = prepare(part)
    grid, rng = dev.grid, random.Random(seed)
    name = (dev.name[2:] + dev.package).lower()
    virtex.verify(dev, virtex.write_bit("top", name, virtex.write_body(grid, frames)), design, path, "top")
    empty = virtex.Bits(grid).frames()
    busy = [(i, b) for i, (x, y) in enumerate(zip(frames, empty)) for b in range(grid.frame_bits) if (x ^ y) >> b & 1]
    tiles = [t for t in grid.tiles if t.rects and grid.read(t, frames) != grid.read(t, empty)]
    original = decode.Image(grid, frames)
    original.leftovers()
    every = []
    if count is None:
        seen = [0] * grid.frames
        for tile in grid.tiles:
            grid.write(tile, grid.read(tile, seen) | original.touched.get(id(tile), 0), seen)
        every = [(i, b) for i in range(grid.frames) for b in range(grid.frame_bits)
                 if (seen[i] | frames[i] ^ empty[i]) >> b & 1][seed::4]
        count = len(every)
    missed, equal, compared = [], 0, 0
    for n in range(count):
        if every:
            frame, bit = every[n]
        elif n % 3 == 0:    # a bit that the design set or cleared
            frame, bit = rng.choice(busy)
        elif n % 3 == 1:  # any bit of a tile that the design uses
            tile = rng.choice(tiles)
            k = rng.randrange(len(tile.rects))
            (first, low), (_, width, height) = tile.rects[k], grid.db["tiles"][tile.kind]["rects"][k]
            frame, bit = first + rng.randrange(width), low + rng.randrange(height)
        else:             # any bit of the device
            frame, bit = rng.randrange(grid.frames), rng.randrange(grid.frame_bits)
        changed = list(frames)
        changed[frame] ^= 1 << bit
        try:
            virtex.verify(dev, virtex.write_bit("top", name, virtex.write_body(grid, changed)), design, path, "top")
        except ValueError:
            continue
        after = decode.Image(grid, changed)
        differ = [c for c in {**after.cells, **original.cells} if after.cells.get(c) != original.cells.get(c)]
        equal += 1
        if differ or after.pads != original.pads:
            need(TOOLS.iverilog, "this check needs --iverilog and --vvp")
            compared += 1
            try:
                body = virtex.write_bit("top", name, virtex.write_body(grid, changed))
                simulate(path.parent, SMALL, body, design.pads, ("clk",), 500)
            except AssertionError:
                missed.append((frame, bit, differ[:3]))
    tmp.cleanup()
    need(not missed, f"{len(missed)} of {count} flipped bits went unnoticed: {missed[:5]}")
    return (f"flipped {count} bits in {part}: {count - equal} rejected, {equal} keep the function "
            f"({equal - compared} the same netlist, {compared} simulated)")


def behaviour(job):
    """Build, read back and simulate one design."""
    name, source, part, clocks, on_pads, cycles = job
    began = time.perf_counter()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        report, raw = build(folder, part, source, pins_for(part, source, clocks[:on_pads]))
        seen = moves = 0
        if TOOLS.iverilog:
            seen, moves = simulate(folder, source, raw, report["pads"], clocks, cycles)
    s = report["seconds"]
    return {"design": name, "part": part, "slices": report["slices"], "luts": report["luts"],
            "registers": report["registers"], "carry_stages": report["carry_stages"],
            "clocks": report["global_clocks"], "pads": report["inputs"] + report["outputs"],
            "wires": report["wires"], "functions_checked": report["functions_checked"], "simulated": seen,
            "output_changes": moves, "place_s": s["placement"], "route_s": s["routing"],
            "total_s": round(time.perf_counter() - began, 1), "sha256": report["sha256"]}


def every_pad(part):
    """Registers from half of the pads to the other half, in four clock domains, with a counter mixed in."""
    dev = virtex.Device(part)
    count = sum(v.startswith("IOB_") for v in dev.bond.values())
    ins = count // 2
    outs = count - ins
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


def vendor(path):
    """A published image: checksums, frames, one driver per wire, and the same bytes when written again."""
    header, body = decode.read_header(path.read_bytes())
    die, package = decode.part_of(header["b"])
    grid, packets = virtex_grid(die), decode.read_packets(body)
    frames, registers = decode.read_frames(grid, packets)
    loose = []
    image = decode.Image(grid, frames, loose)
    same = virtex.write_body(grid, frames) == body
    kinds = {}
    for kind, _ in image.cells.values():
        kinds[kind] = kinds.get(kind, 0) + 1
    need(same or registers.get("MASK"), f"{path.name}: other bytes after writing it again")
    return (f"vendor {die}-{package}: {sum(kinds.values())} cells {kinds}, "
            f"{'same bytes' if same else 'same bytes except the control register that this file sets'}")


def run(job):
    kind, item = job
    try:
        return True, globals()[kind](item)
    except Exception as exc:
        return False, f"FAIL {kind} {item if isinstance(item, str) else item[0]}: {type(exc).__name__}: {str(exc)[-500:]}"


def share(values):
    vars(TOOLS).update(values)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yosys", required=True)
    parser.add_argument("--iverilog")
    parser.add_argument("--vvp")
    parser.add_argument("--vendor", type=Path)
    parser.add_argument("--sweep", action="store_true")
    parser.add_argument("--every-bit", action="store_true")
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--only", default="")
    parser.add_argument("--jobs", type=int, default=4)
    parser.parse_args(namespace=TOOLS)
    if TOOLS.sweep:
        jobs = [("behaviour", ("every pad", every_pad(p), p, tuple(f"ck[{i}]" for i in range(4)), 4, 400))
                for p in PARTS]
        jobs = [("behaviour", (f"fill {n}", FILL.replace("STAGES", str(n)), p, ("clk",), 1, 1000))
                for n, p in ((20, "XC2S50-PQ208"), (45, "XC2S200-FG456"))] + jobs
        jobs = [j for j in jobs if re.search(TOOLS.only, f"{j[1][0]} {j[1][2]}")]
    elif TOOLS.every_bit:
        jobs = [("flips", ("XC2S15-VQ100", n, None)) for n in range(4)]
    else:
        five = ("clk", "ca", "cb", "cc", "cd")
        jobs = [("codec", d) for d in DIES] + [("refusal", c) for c in BAD]
        jobs += [("flips", ("XC2S15-VQ100", n, 120)) for n in range(3)] + [("flips", ("XC2S50E-TQ144", 3, 60))]
        jobs += [("behaviour", job) for job in (
            ("small", SMALL, "XC2S15-CS144", ("clk",), 1, 2000), ("mixed", MIXED, "XC2S15-VQ100", five, 4, 1500),
            ("mixed", MIXED, "XC2S50-TQ144", five, 4, 1500), ("mixed", MIXED, "XC2S50E-PQ208", five, 4, 1500),
            ("mixed", MIXED, "XCV50-BG256", five, 4, 1500), ("edge", EDGE, "XC2S30-VQ100", ("clk", "slow"), 1, 2000),
            ("edge", EDGE, "XC2S50E-FT256", ("clk", "slow"), 1, 2000))]
        if TOOLS.vendor:
            jobs += [("vendor", p) for p in sorted(TOOLS.vendor.glob("*.bit"))]
        jobs = [j for j in jobs if re.search(TOOLS.only, f"{j[0]} {j[1]}")]
    began, results = time.perf_counter(), []
    with Pool(TOOLS.jobs, initializer=share, initargs=(vars(TOOLS),)) as pool:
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
