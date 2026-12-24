#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Virtex-6 RTL sweep, physical readback, simulation, refusals and vendor checks."""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_open_virtex5 import block_refusals, capacity_case, product_cases, ram_cases, vendor_blocks, wide_product
import open_virtex6
from open_virtex6 import clock_site, Design, PART, cells, pins, readback, synthesize
from open_virtex6_codec import (DB, word_count, DEFAULT, LIMIT, RAMMODE, SYNC, blank, body, crc, decode, decode_frames,
                                encode, encode_frames, frame_crc, need)
from open_virtex6_route import MUX, field, origin
from open_virtex6_check import attribute

EX = ROOT / "results/open-virtex6"
def reject(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError("accepted invalid input")


def references(folder, family, codec):
    root = ROOT / f"results/open-virtex{family}"
    with (root / "references.csv").open() as f:
        rows = list(csv.DictReader(f))
    need({m for m in codec.DB["chips"] if m.startswith("XC")} == {r["device"] for r in rows}, "missing reference")
    for row in rows:
        name = row["device"]
        chip = codec.DB["chips"][name]
        need(int(row["idcode"], 16) == chip["id"] and int(row["park_far"], 16) == chip["park"], "ID or FAR")
        path = folder / (name.lower() + ".debug.bit")
        need(path.stat().st_size <= codec.LIMIT, "oversized debug image")
        raw = path.read_bytes()
        need(hashlib.sha256(raw).hexdigest() == row["sha256"], "wrong debug image")
        tiles = codec.decode(raw, debug=True, part=row["part"])
        need(tiles == codec.blank(chip), f"{name} defaults")
        print(name, sum(w for x, _, w, _ in codec.layout(chip) if x is not None), "frames, byte-exact")


def learning_projects(folder):
    """Trace both outputs and all LUT inputs in the published full adder."""
    raw = (folder / "fulladder.bit").read_bytes()
    need(hashlib.sha256(raw).hexdigest() == "f41322ecb22e998153168a41b79affdc034ae9161510dbbb823987938b457fd0", "full adder")
    tiles = decode(raw)

    def walk(node):
        for _ in range(100):
            x, y, w = node
            if w not in MUX:
                return node
            loc, opts = MUX[w]
            code = field(tiles.get((x, y), 0), loc)
            src, = [k for k, v in opts.items() if v == code]
            if src.startswith("LV["):
                # The vendor used bidirectional vertical longs. Exactly one
                # endpoint must be driving each segment. The writer avoids them.
                base = y - int(src[3:-1])
                node, = [(x, base+j, f"LV[{j}]") for j in (0, 16)
                         if field(tiles.get((x, base+j), 0), MUX[f"LV[{j}]"][0])]
            else:
                node = origin(x, y, src)
        raise ValueError("long or looping vendor path")

    bel = "clbll.SLICE[1]"
    wires = DB["bel"][bel][0]
    sources = {}
    for name, ball in (("a", "D22"), ("b", "C22"), ("ci", "L21")):
        x, y, n = DB["packages"][PART][ball]
        need(attribute(tiles, (x, y), f"io.IOB[{n}]", "IBUF_MODE") == "CMOS", ball)
        sources[x, y, DB["bel"][f"io.ILOGIC[{n}]"][0]["O"]] = name
    sources[40, 160, "TIE_1"] = "one"
    inputs = [sources[walk((40, 160, wires[f"D{i}"]))] for i in range(1, 7)]
    for ball, pin in (("AE24", "DMUX"), ("AD24", "D")):
        x, y, n = DB["packages"][PART][ball]
        need(walk((x, y, DB["bel"][f"io.OLOGIC[{n}]"][0]["D1"])) == (40, 160, wires[pin]), ball)
    need(attribute(tiles, (40, 160), bel, "MUX_DOUT") == "O5", "sum selection")
    lut = attribute(tiles, (40, 160), bel, "D6LUT")
    for i in range(8):
        levels = dict(a=i&1, b=i>>1&1, ci=i>>2, one=1)
        idx = sum(levels[name] << j for j, name in enumerate(inputs))
        need(((lut >> (idx & 31)) & 1) + 2*((lut >> idx) & 1) == i.bit_count(), "vendor full adder")

    raw = (folder / "pwm.bit").read_bytes()
    need(hashlib.sha256(raw).hexdigest() == "94a9163164a4ee22d1a818a7e73b35ab9da44916eb2fb064ca0d59ab7bc0df85", "PWM")
    tiles = decode(raw)
    lane = clock_site(DEFAULT, DB["packages"][PART]["J9"])
    slot = DB["clocks"]["slots"][0]
    need(lane == 3 and tiles[52, 118] == sum(1 << b for off, b in slot["inputs"][lane] if off == 0),
         "PWM J9 to BUFGCTRL0")
    for off, b in slot["rows"]["W"]:
        need(tiles[52, 242 if off == -1 else 80+off] >> b & 1, "PWM BUFHCE")
    for y, n in ((106, 0), (107, 1)):
        need(attribute(tiles, (40, y), f"clbll.SLICE[{n}]", "MUX_COUT") == "F7", "PWM F7")
    print("Full adder and PWM byte-exact, both outputs traced, eight sums, J9 clock")


def memories(folder):
    """ECC of LUTs in RAM or shift register mode and of filled block RAMs, against two ISE images."""
    for name, digest, counts in (
            ("topv.bit", "5c02e2f688bf8f37330f602ce98447bfbb8f3f47cd1a2b4fd5ca9cec7cb68e6d", (157, 4)),
            ("v6pcieDMA.bit", "5378fc52a5765cca07fee10002df0f164d075ea1bb50f7496170a2991befb4b6", (527, 0))):
        raw = (folder / name).read_bytes()
        need(hashlib.sha256(raw).hexdigest() == digest, name)
        tiles = decode(raw, legacy=True)
        luts = sum(bool(v & mode) for (x, y), v in tiles.items() if x != "bram" and y < DEFAULT["height"]
                   and DEFAULT["cols"][x] == "clblm" for mode in RAMMODE)
        need((luts, sum(x == "bram" for x, _ in tiles)) == counts, name + " memories")
    print("Two images with 684 memory LUTs and four filled RAM columns byte-exact")


def memory_ecc():
    """Contents of a memory LUT must not change the ECC. Contents of a logic LUT must."""
    x, y = DEFAULT["cols"].index("clblm"), 5
    for lut, mode in enumerate(RAMMODE):
        content = 0x1001 << (64*32 + 16*lut)
        for used in (0, mode):
            plain, filled = (encode_frames({(x, y): 1 | used | c}) for c in (0, content))
            need(decode_frames(filled) == {(x, y): 1 | used | content}, "memory LUT readback")
            # 81 words per frame, y = 5 lies below the ECC word in the middle.
            changed = [i for i in range(0, len(plain), 4) if plain[i:i+4] != filled[i:i+4]]
            need([i//4 % 81 for i in changed] == [10 + lut//2] + ([] if used else [40]), "memory LUT ECC")


def vendor(folder):
    learning_projects(folder)
    memories(folder)
    ref = (folder / "Virtex6UnitTest.reference.bit").read_bytes()
    need(hashlib.sha256(ref).hexdigest() == "5dae77759badcc71028a10b2f039c311e616759334ecc0a03e3e720a04446f7c", "TORC image")
    need(decode(ref, part="XC6VLX75T-FF484", legacy=True) == blank(DB["chips"]["XC6VLX75T"]), "TORC defaults")
    raw = (folder / "top.bit").read_bytes()
    need(hashlib.sha256(raw).hexdigest() == "ecea0818071125d8e6f4e116a12f40138fbf0cb628ab1bb770a8603e4f7cb612", "ML605 image")
    tiles = decode(raw)
    count = 0
    for (x, y), v in tiles.items():
        if x == "bram" or y >= DEFAULT["height"]:
            continue
        for bits, opts in MUX.values():
            value = field(v, bits)
            need(value in opts.values(), "unknown mux code")
            count += int(bool(value))
    need(count == 7517, "ML605 routing")
    for pin in "AC22 AC24 AE22 AE23 AB23 AG23 AE24 AD24 AP24 AH28 AH27 H10".split():
        x, y, n = DB["packages"][PART][pin]
        bel = f"io.IOB[{n}]"
        need(attribute(tiles, (x, y), bel, "PULL") == "NONE", pin)
        if pin == "H10":
            need(attribute(tiles, (x, y), bel, "IBUF_MODE") == "CMOS", pin)
            continue
        for key, value in (("OUTPUT_ENABLE", 3), ("V6_PDRIVE", 23), ("V6_NDRIVE", 15),
                           ("V6_PSLEW", 1), ("V6_NSLEW", 10)):
            need(attribute(tiles, (x, y), bel, key) == value, pin + key)
        for key, value in (("V5_MUX_O", "D1"), ("V5_MUX_T", "T1"), ("DDR3_BYPASS", 1),
                           ("FFT_SRVAL", 0), ("D1", 0), ("T1", 1)):
            need(attribute(tiles, (x, y), f"io.OLOGIC[{n}]", key) == value, pin + key)
    for key, value in (("A6LUT", 0xf0f0f0f000000000), ("MUX_ACY0", "O5"), ("CYINIT", "CIN"), ("MUX_AOUT", "XOR")):
        need(attribute(tiles, (17, 130), "clblm.SLICE[0]", key) == value, "ML605 carry")
    slot = DB["clocks"]["slots"][0]
    for x, positions in [(52, slot["rows"]["W"]), (0, slot["leaves"]["S"])]:
        for offset, bit in positions:
            need(tiles[x, 241 if offset == -1 else 40+offset] >> bit & 1, "ML605 clock")
    need(tiles[52, 118] >> (64*26) & 0xffffffff == 0x2b, "BUFGCTRL0 controls")
    print("TORC normal and ML605 byte-exact, 7517 ML605 INT muxes")


BENCH = """
module tb;
  reg clk=0, a=0, b=0, en=0, rst=0, drive=0;
  wire [3:0] q,r;
  wire bus,copy,z,w;
  assign bus=en ? 1'bz : drive;
  assign copy=en ? 1'bz : drive;
  top x(clk,a,b,en,rst,q,bus,z);
  chip y(clk,a,b,en,rst,r,copy,w);
  task compare;
    if ({q,bus,z} !== {r,copy,w}) $fatal(1,"counter mismatch");
  endtask
  initial begin
    #2; compare;
    repeat(1000) begin
      {a,b,en,rst,drive}=$random;
      #3; compare; clk=1; #3; compare; clk=0; #2;
    end
  end
endmodule
"""
WIDE = """
module tb;
  reg clk=0, rst=0, en=0;
  reg [5:0] a=0;
  wire [3:0] q,r;
  wire [7:0] s,u;
  wire z,w,t,v;
  top x(clk,a,rst,en,q,z,t,s);
  chip y(clk,a,rst,en,r,w,v,u);
  task compare;
    if ({q,z,t,s} !== {r,w,v,u}) $fatal(1,"wide mismatch");
  endtask
  initial begin
    #2; compare;
    repeat(1000) begin
      {a,rst,en}=$random;
      #3; compare; clk=1; #3; compare; clk=0; #2;
    end
  end
endmodule
"""


def simulate(args, folder, source, model, bench):
    (folder / "chip.v").write_text(model)
    (folder / "tb.v").write_text(bench)
    subprocess.run([args.iverilog, "-g2012", "-s", "tb", "-o", "sim", source, "chip.v", "tb.v"],
                   cwd=folder, check=True, timeout=30)
    subprocess.run([args.vvp, "sim"], cwd=folder, check=True, timeout=30)


def corrupt(raw, design, tiles, every):
    reject(decode, b"\0" * (LIMIT + 1))
    for pos in (0, raw.index(SYNC), raw.index(SYNC) + 248, len(raw)-280, len(raw)-1):
        bad = bytearray(raw)
        bad[pos] ^= 1
        reject(decode, bad, "top")
    reject(decode, raw[:-4], "top")
    # Recalculate packet CRC only. ECC must still catch this data bit.
    start = raw.index(SYNC)
    pos = raw.index(bytes.fromhex("30004000"), start) + 8
    data = bytearray(raw[pos:pos + word_count(DEFAULT)*4])
    data[0] ^= 1
    reject(decode, raw[:start] + body(data), "top")
    # Flip used physical bits after transport checks. For representative bits
    # also regenerate the entire packet stream with correct ECC and CRC.
    checks = set()
    for (xy, _, _), (bits, _) in design.settings.items():
        checks.update((xy, ~b if b < 0 else b) for b in bits)
    for xy, v in design.fixed.items():
        checks.update((xy, j) for j in range(v.bit_length()) if v >> j & 1)
    for xy, v in tiles.items():
        if xy[1] < DEFAULT["height"]:
            for bits, _ in MUX.values():
                if field(v, bits):
                    checks.update((xy, b) for b in bits)
    selected = sorted(checks)
    if not every:
        selected = random.Random(5).sample(selected, 64)
    for i, (xy, b) in enumerate(selected):
        changed = tiles.copy()
        changed[xy] = changed.get(xy, 0) ^ (1 << b)
        if not changed[xy]:
            del changed[xy]
        if i < 3:
            changed = decode(encode(changed, "top"), "top")
        reject(readback, design, changed)
    print(len(selected), "single-bit changes rejected out of", len(checks), "field bits")


def multi_source(args, folder, family, profile):
    """A flattened instance may leave Yosys $scopeinfo alongside real cells."""
    root = ROOT / f"results/open-virtex{family}"
    part = profile.PART
    source = folder / "combo.v"
    helper = folder / "half.v"
    helper.write_text("module half(input a,b,output data); assign data = a ^ b; endmodule\n")
    source.write_text("module top(input a,b,en,output z,lo,hi); wire data; half h(a,b,data); "
                      "assign z = en ? data : 1'bz; assign lo=0; assign hi=1; endmodule\n")
    pc = pins((root / (part.lower() + ".pcf")).read_text(), profile.DB, part)
    mapping = {n: pc[n] for n in ("a", "b", "en", "z")}
    mapping.update(lo=pc["q[0]"], hi=pc["q[1]"])
    args.source = [helper, source]
    module = synthesize(args, folder, f"xc{family}v")
    plan = profile.Design(module, mapping)
    raw = profile.encode(plan.build(), "top")
    model = profile.readback(plan, profile.decode(raw, "top"))
    source.write_text(helper.read_text() + source.read_text())
    simulate(args, folder, source, model, """
module tb;
  reg [2:0] i;
  wire [2:0] a,b;
  integer j;
  top x(i[0],i[1],i[2],a[0],a[1],a[2]);
  chip y(i[0],i[1],i[2],b[0],b[1],b[2]);
  initial for(j=0;j<8;j=j+1) begin
    i=j; #2; if (a !== b) $fatal(1,"combinational mismatch");
  end
endmodule
""")


def extended(args, folder, family, profile):
    root = ROOT / f"results/open-virtex{family}"
    part = profile.PART
    args.source = [EX / "dual.v"]
    module = synthesize(args, folder, f"xc{family}v")
    mapping = pins((root / "dual.pcf").read_text(), profile.DB, part)
    plan = profile.Design(module, mapping, part, "LVCMOS25")
    raw = profile.encode(plan.build(), "top")
    tiles = profile.decode(raw, "top")
    model = profile.readback(plan, tiles)
    need(len(plan.clocks.pins) == 2 and {"FDCE_1", "FDPE_1", "FDRE_1", "FDSE_1"} <=
         {k for k, _, _ in plan.items}, "clock/edge coverage")
    simulate(args, folder, args.source[0], model, """
module tb;
  reg a=0,b=0,d=0,rst=0,en=0;
  wire [4:0] x,y;
  top ref1(a,b,d,rst,en,x[3:0],x[4]);
  chip obs(a,b,d,rst,en,y[3:0],y[4]);
  initial repeat(500) begin
    {d,rst,en}=$random;
    #2; a=1; #2; b=1; #2; if(x!==y) $fatal(1,"rising edge");
    d=~d; #2; a=0; #2; b=0; #2; if(x!==y) $fatal(1,"falling edge");
  end
endmodule
""")
    for xy, value in plan.fixed.items():
        for bit in range(value.bit_length()):
            if value >> bit & 1:
                bad = tiles.copy()
                bad[xy] ^= 1 << bit
                if not bad[xy]:
                    del bad[xy]
                reject(profile.readback, plan, bad)
    for (xy, _, name), (bits, _) in plan.settings.items():
        if name in ("V6_PDRIVE", "V6_NDRIVE", "CLK") or name.startswith("IMUX_CLK_OPTINV"):
            for bit in bits:
                reject(profile.readback, plan, {**tiles, xy: tiles[xy] ^ (1 << (bit if bit >= 0 else ~bit))})
    # Exercise both same-half and opposite-half combinations.
    pads = profile.DB["packages"][part]
    for side in "SN":
        balls = [pin for pin, pad in pads.items() if (lane := clock_site(plan.chip, pad)) is not None and (lane < 4) == (side == "S")]
        same = profile.Design(module, dict(mapping, a=balls[0], b=balls[1]))
        profile.readback(same, profile.decode(profile.encode(same.build(), "top"), "top"))
    reject(profile.Design, module, dict(mapping, a=mapping["d"], d=mapping["a"]))
    extra = next(c for c in module["cells"].values() if c["type"] == "BUFG")
    reject(profile.Design, dict(module, cells=dict(module["cells"], third=extra)), mapping)
    bad_rtl = folder / "three.v"
    bad_rtl.write_text("module top(input a,b,c,d,output reg [2:0] q); "
                       "always @(posedge a) q[0]<=d; always @(posedge b) q[1]<=d; "
                       "always @(posedge c) q[2]<=d; endmodule\n")
    three = folder / "three.pcf"
    three.write_text("".join(f"set_io {name} {ball}\n" for name, ball in
                             zip(("a", "b", "c", "d", "q[0]", "q[1]", "q[2]"), mapping.values())))
    wrong = folder / "wrong.pcf"
    wrong.write_text("".join(f"set_io {name} {ball}\n" for name, ball in
                             dict(mapping, a=mapping["d"], d=mapping["a"]).items()))
    for invalid, source, pcf, message in (
            (f"XC{family}VUNKNOWN-FF668", args.source[0], root / "dual.pcf", "unsupported Virtex-6 part"),
            (part, args.source[0], root / "dual.pcf", "expected LVCMOS25"),
            (part, args.source[0], wrong, "positive global clock"),
            (part, bad_rtl, three, "at most two global")):
        out = folder / "invalid"
        result = subprocess.run([sys.executable, "-I", "-B", ROOT / f"scripts/open_virtex{family}.py", "--device", invalid,
                                 "--source", source, "--pcf", pcf, "--top", "top",
                                 "--yosys", args.yosys, "--out", out, "--iostandard",
                                 "LVCMOS33" if message.startswith("expected") else "LVCMOS25"], capture_output=True, text=True)
        need(result.returncode == 1 and message in result.stderr and not out.exists(), f"expected {message}, got {result.stderr}")
    print("dual", hashlib.sha256(raw).hexdigest(), "two clocks, both edges, CMOS25")


def small_luts(args, folder):
    source = folder / "lut.v"
    source.write_text("""
module top(input a,b,c,d, input [1:0] s, output x,y, output reg z);
  assign x = a ^ b ^ c;
  assign y = a ^ b ^ c ^ d;
  always @* case (s)
    0: z = a;
    1: z = b;
    default: z = 1'bz;
  endcase
endmodule
""")
    args.source = [source]
    module = synthesize(args, folder)
    mapping = dict(zip("a b c d s[0] s[1] x y z".split(), pins((EX / "dual.pcf").read_text()).values()))
    plan = Design(module, mapping)
    need({"LUT3", "LUT4", "OBUFT"} <= {k for k, _, _ in plan.items}, "small LUT coverage")
    model = readback(plan, decode(encode(plan.build(), "top"), "top"))
    simulate(args, folder, source, model, """
module tb;
  reg [5:0] d;
  wire [2:0] x,y;
  integer i;
  top orig(d[0],d[1],d[2],d[3],d[5:4],x[0],x[1],x[2]);
  chip rebuilt(d[0],d[1],d[2],d[3],d[5:4],y[0],y[1],y[2]);
  initial for(i=0;i<64;i=i+1) begin
    d=i; #2; if (x !== y) $fatal(1,"LUT or case high impedance mismatch");
  end
endmodule
""")


def wide_mux(args, folder):
    args.source = [EX / "mux.v"]
    args.widemux = True
    module = synthesize(args, folder)
    args.widemux = False
    mapping = pins((EX / "mux.pcf").read_text())
    design = Design(module, mapping)
    need({"MUXF7", "MUXF8"} <= {k for k, _, _ in design.items}, "missing dedicated wide mux")
    raw = encode(design.build(), "top")
    tiles = decode(raw, "top")
    model = readback(Design(module, mapping), tiles)
    simulate(args, folder, args.source[0], model, """
module tb;
  reg [15:0] d;
  reg [3:0] s;
  wire x,y;
  integer j;
  top orig(d,s,x);
  chip rebuilt(d,s,y);
  initial for(j=0;j<1024;j=j+1) begin
    s=j; d=(j<256) ? 16'b1<<(j/16) : $random;
    #2; if (x !== y) $fatal(1,"wide mux mismatch");
  end
endmodule
""")
    for (xy, _, name), (bits, _) in design.settings.items():
        if name in ("MUX_BOUT", "MUX_COUT"):
            reject(readback, design, {**tiles, xy: tiles[xy] ^ (1 << bits[0])})
    print("mux", hashlib.sha256(raw).hexdigest(), "1024 comparisons")


def scale(args, folder, family, profile):
    root = ROOT / f"results/open-virtex{family}"
    part = profile.PART
    pc = pins((root / (part.lower()+".pcf")).read_text(), profile.DB, part)
    args.source = [folder / "shift.v"]
    args.top = "top"
    for stages in (496, 1996, 4996, 4995):
        enabled = stages == 4995
        port, condition = (",en", "if(en) ") if enabled else ("", "")
        args.source[0].write_text(f"module top(input clk,d{port},output q); reg [{stages-1}:0] data=0; "
                                  f"always @(posedge clk) {condition}data<={{data[{stages-2}:0],d}}; "
                                  f"assign q=data[{stages-1}]; endmodule\n")
        start = time.perf_counter()
        module = synthesize(args, folder, f"xc{family}v")
        mapping = dict(clk=pc["clk"], d=pc["a"], q=pc["z"])
        if enabled:
            mapping["en"] = pc["en"]
        placed = time.perf_counter()
        plan = profile.Design(module, mapping)
        raw = profile.encode(plan.build(), "top")
        profile.readback(profile.Design(module, mapping), profile.decode(raw, "top"))
        end = time.perf_counter()
        need(len(plan.items) == stages+4+enabled and len(plan.clocks.regions) > 1, "scale coverage")
        print(part, len(plan.items), "cells with CE" if enabled else "cells", plan.switches, "muxes", len(plan.clocks.regions), "regions",
              round(end-start, 3), "s including Yosys,", round(end-placed, 3), "s after synthesis")


def clock_choices(profile, part, module, mapping, balls, all_clocks):
    # Every advertised clock ball must yield a distinct physical spine selection.
    choices = set()
    for ball in sorted(balls):
        updated = dict(mapping, clk=ball)
        for port, pin in mapping.items():
            if pin == ball and port != "clk":
                updated[port] = mapping["clk"]
        candidate = profile.Design(module, updated, part)
        choices.add(frozenset(candidate.fixed.items()))
        if all_clocks:
            raw = profile.encode(candidate.build(), "top", part)
            profile.readback(profile.Design(module, updated, part), profile.decode(raw, "top", part=part))
    need(len(choices) == len(balls), "aliased clock site")


def packages(args, folder, family, module, profile, rows):
    """Exercise the public driver, decode from disk, and simulate every package."""
    root = ROOT / f"results/open-virtex{family}"
    with (root / "clocks.csv").open() as f:
        clocks = {r["part"]: set((r["south"]+" "+r["north"]).split()) for r in csv.DictReader(f)}
    def one(part):
        work = folder / part
        work.mkdir()
        chip = profile.DB["chips"][part.split("-")[0]]
        need(clocks[part] == {k for k, pad in profile.DB["packages"][part].items() if clock_site(chip, pad) is not None},
             "clock list mismatch")
        pcf = root / (part.lower() + ".pcf")
        source = root / "top.v"
        out = work / "build"
        cmd = [sys.executable, "-I", "-B", ROOT / f"scripts/open_virtex{family}.py", "--device", part,
               "--source", source, "--pcf", pcf, "--top", "top", "--yosys", args.yosys, "--out", out]
        start = time.perf_counter()
        subprocess.run(cmd, check=True, timeout=120, stdout=subprocess.DEVNULL)
        elapsed = time.perf_counter() - start
        summary = json.loads((out / "summary.json").read_bytes())
        raw = (out / "design.bit").read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        need(summary["part"] == part and digest == summary["sha256"], "summary mismatch")
        mapping = pins(pcf.read_text(), profile.DB, part)
        clock_choices(profile, part, module, mapping, clocks[part], args.all_clocks)
        d = profile.Design(module, mapping, part)
        model = profile.readback(d, profile.decode(raw, "top", part=part))
        simulate(args, work, source, model, BENCH)
        row = [part, "top", len(mapping), len(d.items), summary["switches"], len(raw), digest]
        print(f"CLI {part} {elapsed:.3f} s")
        if part == profile.PART:
            need(rows[0] == row, "driver and in-process results differ")
        else:
            reject(profile.decode, raw, "top")
            return row

    with ThreadPoolExecutor(args.jobs) as pool:
        rows.extend(row for row in pool.map(one, sorted(DB["packages"])) if row)


def refusals(args, folder):
    bad = folder / "bad.v"
    bad.write_text("module top(input a, en, output reg q); always @* if(en) q=a; endmodule\n")
    pcf = folder / "bad.pcf"
    pcf.write_text("set_io a M13\nset_io en M12\nset_io q M11\n")
    out = folder / "refused"
    for part, source, expected in ((PART, bad, "unsupported Yosys primitive"),
                                   ("XC6VLX240T-FF999", bad, "unsupported Virtex-6 part")):
        result = subprocess.run([sys.executable, "-I", "-B", ROOT / "scripts/open_virtex6.py", "--device", part,
                                 "--source", source, "--pcf", pcf, "--top", "top", "--yosys", args.yosys,
                                 "--out", out], capture_output=True, text=True, timeout=120)
        need(result.returncode == 1 and expected in result.stderr and not out.exists(), result.stderr)
    reject(pins, "set_io a M13\nset_io b M13")
    reject(pins, "set_io a ZZ99")
    reject(pins, "set_io a M13 FAST")
    reject(pins, "set_io -io_std LVCMOS25 -io_std LVCMOS33 a M13")
    reject(cells, {"cells": {}, "netnames": {"pad": {"attributes": {"IOSTANDARD": "LVDS"}}}})
    reject(cells, {"cells": {"bad": {"type": "DSP48E", "connections": {}}}})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yosys", required=True)
    ap.add_argument("--iverilog", default="iverilog")
    ap.add_argument("--vvp", default="vvp")
    ap.add_argument("--vendor", type=Path)
    ap.add_argument("--all-clocks", action="store_true")
    ap.add_argument("--scale", action="store_true")
    ap.add_argument("--every-bit", action="store_true")
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--csv", type=Path)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--blocks", action="store_true", help="simulate all supported RAM widths and modes")
    ap.add_argument("--block-vendor", type=Path, help="directory with the active RAM/DSP image and boot file")
    ap.add_argument("--capacity", action="store_true", help="exercise partial logic fallback")
    args = ap.parse_args()
    if args.block_vendor:
        vendor_blocks(args.block_vendor, 6, open_virtex6)
    need(not args.all_clocks or args.sweep, "--all-clocks requires --sweep")
    for data in (bytes(324 * 3), bytes(324*65) + random.Random(1).randbytes(324) + bytes(324*67)):
        import struct
        need(crc(123, 2, struct.unpack(f">{len(data)//4}I", data)) == frame_crc(123, data), "CRC shortcut")
    for model, chip in DB["chips"].items():
        if model.startswith("XQ"):
            need(chip == DB["chips"]["XC"+model[2:]], "qualified die mismatch")
    memory_ecc()
    if args.vendor:
        vendor(args.vendor)
        if args.sweep:
            import open_virtex6_codec
            references(args.vendor, 6, open_virtex6_codec)
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        if args.blocks:
            wide_product(args, folder, 6, open_virtex6)
            block_refusals(args, folder, 6, open_virtex6)
        if args.capacity:
            capacity_case(args, folder, 6, open_virtex6)
        ram_cases(args, folder, 6, open_virtex6, args.blocks)
        product_cases(args, folder, 6, open_virtex6)
        rows = []
        for case, pcf, bench in (("top", "xc6vlx240t-ff1156.pcf", BENCH), ("wide", "wide.pcf", WIDE)):
            source = EX / (case + ".v")
            args.source, args.top = [source], "top"
            start = time.perf_counter()
            module = synthesize(args, folder)
            mapping = pins((EX / pcf).read_text())
            design = Design(module, mapping)
            raw = encode(design.build(), "top")
            tiles = decode(raw, "top")
            model = readback(Design(module, mapping), tiles)
            seconds = time.perf_counter() - start
            simulate(args, folder, source, model, bench)
            digest = hashlib.sha256(raw).hexdigest()
            print(case, digest, len(design.items), "cells", design.switches, "muxes", round(seconds, 3), "s")
            rows.append([PART, case, len(mapping), len(design.items), design.switches, len(raw), digest])
            if case == "top":
                if args.sweep:
                    packages(args, folder, 6, module, open_virtex6, rows)
                corrupt(raw, design, tiles, args.every_bit)
                reject(Design, module, {**mapping, "clk": mapping["a"]})
                reject(Design, module, {})
            else:
                need({"LUT5", "LUT6", "FDPE", "FDCE", "FDRE", "FDSE", "OBUFT", "CARRY4"}
                     <= {k for k, _, _ in design.items}, "wide coverage changed")
        multi_source(args, folder, 6, open_virtex6)
        extended(args, folder, 6, open_virtex6)
        small_luts(args, folder)
        wide_mux(args, folder)
        if args.scale:
            scale(args, folder, 6, open_virtex6)
        refusals(args, folder)
        if args.sweep:
            with (ROOT / "lib/open_virtex6.tsv").open() as f:
                need({r["part"] for r in csv.DictReader(f, delimiter="\t")} == {r[0] for r in rows}, "sweep coverage")
        if args.csv:
            need(args.sweep, "--csv requires --sweep")
            with args.csv.open("w", newline="") as f:
                writer = csv.writer(f, lineterminator="\n")
                writer.writerow(["part", "design", "pins", "cells", "muxes", "bytes", "sha256"])
                writer.writerows(rows)
        elif (EX / "sweep.csv").exists():
            with (EX / "sweep.csv").open() as f:
                saved = list(csv.reader(f))[1:]
                need(all(list(map(str, row)) in saved for row in rows), "sweep changed")
    print("Virtex-6 tests passed,", 6098 + (2001*len(DB["packages"]) if args.sweep else 0), "original simulation comparisons plus block tests")


if __name__ == "__main__":
    main()
