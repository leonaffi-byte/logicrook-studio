#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Virtex-5 RTL sweep, physical readback, simulation, refusals and vendor checks."""
import argparse
import csv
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
import open_virtex5
from open_virtex5 import clock_site, Design, PART, SPINE, cells, pins, readback, synthesize
from open_virtex5_codec import DB, LIMIT, SYNC, blank, body, crc, decode, encode, frame_crc, need
from open_virtex5_route import MUX, field, write
from open_virtex5_check import attribute

EX = ROOT / "results/open-virtex5"
VENDOR = {
    "xc5vlx110t.debug.bit": "afe49554857a04517a299da25e9d3d09d8f4c2bb0bf22963d51e82dfab00acbf",
    "blink_top.bit": "60e657db32f0693b07d593def16d9850bc67abab3e6a7e8d41a9e7c0e3132458",
    "loopback_top.bit": "3577d598bf2cc7faf305205392bf08cc07349cc3c99e6602c1b336f5f185a006",
}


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
    need(set(codec.DB["chips"]) == {r["device"] for r in rows}, "missing reference")
    for row in rows:
        name = row["device"]
        chip = codec.DB["chips"][name]
        path = folder / (name.lower() + ".debug.bit")
        need(path.stat().st_size <= codec.LIMIT, "oversized debug image")
        raw = path.read_bytes()
        need(hashlib.sha256(raw).hexdigest() == row["sha256"], "wrong debug image")
        tiles = codec.decode(raw, debug=True, part=row["part"])
        need(tiles == codec.blank(chip), f"{name} defaults")
        print(name, sum(w for x, _, w, _ in codec.layout(chip) if x is not None), "frames, byte-exact")


def vendor(folder):
    for name, digest in VENDOR.items():
        path = folder / name
        need(path.stat().st_size <= LIMIT, "oversized vendor image")
        raw = path.read_bytes()
        need(hashlib.sha256(raw).hexdigest() == digest, "wrong vendor input")
        tiles = decode(raw, debug="debug" in name)
        if "debug" in name:
            need(tiles == blank(), "defaults differ")
        # Reconstruct each INT switchbox from decoded selections.
        count = 0
        for (x, y), v in tiles.items():
            if x == 64 or y >= 160:
                continue
            rebuilt = {}
            for bits, opts in MUX.values():
                value = field(v, bits)
                need(value in opts.values(), "unknown mux code")
                if value:
                    count += 1
                    write(rebuilt, (x, y), bits, value)
            mask = (1 << (26 * 64)) - 1
            need(v & mask == rebuilt.get((x, y), 0), "unexplained INT bits")
        if name == "blink_top.bit":
            need(count == 256, "blink routing")
            need(all(tiles[xy] == v for xy, v in SPINE.items()), "blink BUFGCTRL0 path")
            for x in (39, 40):
                need(tiles[x, 165] == 1 << 622, "blink HCLK[0]")
            need(attribute(tiles, (28, 54), "io.IOB[1]", "I_INV") == 0, "clock inversion")
            need(attribute(tiles, (57, 139), "io.IOB[1]", "I_INV") == 1, "active-low reset")
            for key, mode in (("V5_MUX_O", "D1"), ("V5_MUX_T", "T1"), ("D1", 0), ("T1", 1)):
                need(attribute(tiles, (28, 67), "io.OLOGIC[1]", key) == mode, "output mux")
            for pin, xy, mode in (("AH15", (28, 54), "CMOS"), ("E9", (57, 139), "CMOS"),
                                  ("AF13", (28, 67), "NONE")):
                need(DB["packages"][PART][pin] == [*xy, 1], "blink pin")
                need(attribute(tiles, xy, "io.IOB[1]", "IBUF_MODE") == mode, "blink input mode")
            for key, value in (("OUTPUT_ENABLE", 3), ("V4_PDRIVE", 9), ("V4_NDRIVE", 7),
                               ("V5_PSLEW", 0), ("V5_NSLEW", 0)):
                need(attribute(tiles, (28, 67), "io.IOB[1]", key) == value, "blink drive")
            for key, value in (("CYINIT", "CIN"), ("A6LUT", 0xffff000000000000),
                               ("MUX_ACY0", "O5"), ("MUX_AOUT", "XOR")):
                need(attribute(tiles, (40, 110), "clbll.SLICE[0]", key) == value, "counter carry")
            for key, value in (("MUX_FFA", "O6"), ("FFA_INIT", 0), ("FFA_SRVAL", 0),
                               ("FF_SR_ENABLE", 1), ("FF_SR_SYNC", 0)):
                need(attribute(tiles, (40, 111), "clbll.SLICE[1]", key) == value, "counter FF")
        if name == "loopback_top.bit":
            need(count == 734, "loopback routing")
            spine = dict(SPINE)
            for y in (70, 90):
                spine[64, y] = SPINE[64, 110]
            need({k: v for k, v in tiles.items() if k[0] == 64} == spine, "loopback region enables")
        print(name, "byte-exact payload, CRC, ECC and", count, "active INT muxes")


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
    pos = raw.index(bytes.fromhex("30004000500ed5a0"), start) + 8
    data = bytearray(raw[pos:pos + 23712*164])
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
        if xy[0] < 64 and xy[1] < 160:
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
    plan = profile.Design(module, mapping, part, "LVCMOS33")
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
    reject(profile.readback, profile.Design(module, mapping), tiles)
    for xy, value in plan.fixed.items():
        for bit in range(value.bit_length()):
            if value >> bit & 1:
                bad = tiles.copy()
                bad[xy] ^= 1 << bit
                if not bad[xy]:
                    del bad[xy]
                reject(profile.readback, plan, bad)
    for (xy, _, name), (bits, _) in plan.settings.items():
        if name in ("V4_PDRIVE", "V4_NDRIVE", "CLK") or name.startswith("IMUX_CLK_OPTINV"):
            for bit in bits:
                reject(profile.readback, plan, {**tiles, xy: tiles[xy] ^ (1 << (bit if bit >= 0 else ~bit))})
    # Exercise both same-half and opposite-half combinations.
    pads = profile.DB["packages"][part]
    for side in "SN":
        balls = [pin for pin, pad in pads.items() if (clock_site(plan.chip, pad) or ("",))[0] == side]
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
            (f"XC{family}VUNKNOWN-FF668", args.source[0], root / "dual.pcf", "only these"),
            (part, args.source[0], root / "dual.pcf", "expected LVCMOS25"),
            (part, args.source[0], wrong, "dedicated CLKPAD"),
            (part, bad_rtl, three, "at most two BUFG")):
        out = folder / "invalid"
        result = subprocess.run([sys.executable, ROOT / f"scripts/open_virtex{family}.py", "--device", invalid,
                                 "--source", source, "--pcf", pcf, "--top", "top",
                                 "--yosys", args.yosys, "--out", out, "--iostandard",
                                 "LVDS" if message.startswith("expected") else "LVCMOS25"], capture_output=True, text=True)
        need(result.returncode == 1 and message in result.stderr and not out.exists(), "incorrect refusal")
    print("dual", hashlib.sha256(raw).hexdigest(), "two clocks, both edges, CMOS33")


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
    for part in sorted(profile.DB["packages"]):
        chip = profile.DB["chips"][part.split("-")[0]]
        need(clocks[part] == {k for k, pad in profile.DB["packages"][part].items() if clock_site(chip, pad)},
             "clock list mismatch")
        pcf = root / (part.lower() + ".pcf")
        source = root / "top.v"
        out = folder / part
        cmd = [sys.executable, ROOT / f"scripts/open_virtex{family}.py", "--device", part,
               "--source", source, "--pcf", pcf, "--top", "top", "--yosys", args.yosys, "--out", out]
        start = time.perf_counter()
        subprocess.run(cmd, check=True, timeout=120, capture_output=False)
        elapsed = time.perf_counter() - start
        summary = json.loads((out / "summary.json").read_bytes())
        raw = (out / "design.bit").read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        need(summary["part"] == part and digest == summary["sha256"], "summary mismatch")
        mapping = pins(pcf.read_text(), profile.DB, part)
        clock_choices(profile, part, module, mapping, clocks[part], args.all_clocks)
        d = profile.Design(module, mapping, part)
        model = profile.readback(d, profile.decode(raw, "top", part=part))
        simulate(args, folder, source, model, BENCH)
        row = [part, "top", len(mapping), len(d.items), summary["switches"], len(raw), digest]
        print("CLI", part, round(elapsed, 3), "s")
        if part == profile.PART:
            need(rows[0] == row, "driver and in-process results differ")
        else:
            rows.append(row)
            reject(profile.decode, raw, "top")


def refusals(args, folder):
    bad = folder / "bad.v"
    bad.write_text("module top(input a, en, output reg q); always @* if(en) q=a; endmodule\n")
    pcf = folder / "bad.pcf"
    pcf.write_text("set_io a G22\nset_io en H13\nset_io q H19\n")
    out = folder / "refused"
    for part, source, expected in ((PART, bad, "unsupported Yosys primitive"),
                                   ("XC5VLX110T-FF999", bad, "only ")):
        result = subprocess.run([sys.executable, ROOT / "scripts/open_virtex5.py", "--device", part,
                                 "--source", source, "--pcf", pcf, "--top", "top", "--yosys", args.yosys,
                                 "--out", out], capture_output=True, text=True, timeout=120)
        need(result.returncode == 1 and expected in result.stderr and not out.exists(), result.stderr)
    reject(pins, "set_io a AH15\nset_io b AH15")
    reject(pins, "set_io a ZZ99")
    reject(pins, "set_io a G22 FAST")
    reject(cells, {"cells": {}, "netnames": {"pad": {"attributes": {"IOSTANDARD": "LVDS"}}}})
    reject(cells, {"cells": {"bad": {"type": "DSP48E", "connections": {}}}})


def vendor_blocks(folder, n, driver):
    """Check the active vendor sites before accepting the field and content maps."""
    import re
    from open_virtex5_blocks import attribute as get, contents, pin_name, sites
    name, digest = {
        4: ("ml401_caches_synplify.bit", "f838ae4361badbba120f027d3f446dbc5058735fcdede906d36b2ea5aa9392c0"),
        5: ("MIPS32-Pipelined-Hw.bit", "e6accef0997d2eb064f02b1d7da9d3165fdb4cd3ec25b6710459ffd8a0340ae7"),
        6: ("topv.bit", "5c02e2f688bf8f37330f602ce98447bfbb8f3f47cd1a2b4fd5ca9cec7cb68e6d"),
    }[n]
    raw = (folder / name).read_bytes()
    need(hashlib.sha256(raw).hexdigest() == digest, "vendor block image digest")
    tiles = driver.decode(raw, legacy=True) if n == 6 else driver.decode(raw)
    db = driver.DB
    chip, table = db["chips"][driver.PART.split("-")[0]], db["ram"]

    def selection(xy, bel, pin):
        row, w = bel["pins"][pin]
        w = db.get("buffers", {}).get(w, w)
        w = db.get("inv", {}).get(w, [w])[0]
        bits, opts = db["mux"][w]
        v = field(tiles.get((xy[0], xy[1]+row), 0), bits)
        return next(k for k, code in opts.items() if code == v)

    active = [xy for xy in sites(chip, n) if get(table, xy, tiles, "INIT_A" if n == 4 else "INIT_A_L") == 0]
    need(len(active) == (35 if n == 4 else 148), "vendor BRAM count")
    if n == 4:
        need(not any(contents(chip, table, xy, tiles) for xy in active), "ML401 RAM startup")
        need(sum(get(table, xy, tiles, "READ_WIDTH_A") == "9" for xy in active) == 30, "ML401 byte RAMs")
        need(sum(get(table, xy, tiles, "READ_WIDTH_A") == "36" for xy in active) == 4, "ML401 word RAMs")
        need(get(table, (5, 32), tiles, "WRITE_MODE_A") == "WRITE_FIRST", "ML401 write mode")
        for k in "AB":
            need(selection((5, 32), table, "CLK"+k) == "HCLK[0]", "ML401 block clock")
            need(selection((5, 32), table, "EN"+k) == "TIE_1", "ML401 block enable")
            for j in range(15):
                need((selection((5, 32), table, f"ADDR{k}[{j}]") == "PULLUP") == (j<3 or j==14),
                     "ML401 address pins")
    else:
        boot = (folder / "Boot.coe").read_bytes()
        need(hashlib.sha256(boot).hexdigest() == "755c35a56d7c391371061eed9ead78c8dd5cc7f99b538cf39ff3392976c8d117",
             "unexpected boot file")
        words = [int(x, 16) for x in re.findall(rb"[0-9a-fA-F]{8}", boot)]
        need(len(words) == 1033, "boot word count")
        # Bank order is physical X, Y in little-endian byte order.
        banks = ([(52, 5), (41, 80), (62, 125), (52, 35)] if n == 5 else
                 [(36, 165), (73, 150), (62, 210), (73, 170)])
        for xy in active:
            for k in "AB":
                for rw in ("READ", "WRITE"):
                    need(get(table, xy, tiles, rw+"_MUX_UL_"+k) == 1, "full RAM byte mode")
                    for h in "LU":
                        suffix = k+"_"+h
                        need(get(table, xy, tiles, rw+"_WIDTH_"+suffix) == "4", "half width")
                        need(get(table, xy, tiles, "WRITE_MODE_"+suffix) == "WRITE_FIRST", "vendor RAM mode")
                        need(int(get(table, xy, tiles, "DO"+k+"_REG_"+h)) == 1, "vendor RAM register")
            value = contents(chip, table, xy, tiles)
            if xy in banks:
                lane = banks.index(xy)
                expected = bytes((v >> (8*lane)) & 255 for v in words)
                need(value == int.from_bytes(expected, "little"), "vendor boot data mismatch")
            else:
                need(value == 0, "unexpected boot bank")
        need(set(banks) <= set(active), "missing boot bank")
        for k in "AB":
            for h in "LU":
                clock = selection(banks[0], table, pin_name(n, k, "CLK", h))
                need(clock.startswith("HCLK" if n == 5 else "LCLK"), "MIPS memory clock")
                for j in range(4):
                    key = pin_name(n, k, "WE", h, j)
                    need(selection(banks[0], table, key) not in ("off", "TIE_1", "PULLUP"), "MIPS write enable")
    dsps = [(xy, d) for xy in sites(chip, n, "dsp") for d in db["dsp"]
            if (get(d, xy, tiles, "UNK_ENABLE") if n == 4 else get(d, xy, tiles, "AREG") != "NONE")]
    need(len(dsps) == (4 if n == 4 else 8), "vendor DSP count")
    for xy, d in dsps:
        if n != 4:
            need(get(d, xy, tiles, "AREG") == get(d, xy, tiles, "BREG") == "_0", "MIPS DSP inputs")
            need(not get(d, xy, tiles, "MREG") and not get(d, xy, tiles, "PREG"), "MIPS DSP registers")
            need(get(d, xy, tiles, "USE_MULT") == ("MULT" if n == 5 else 1), "MIPS multiplier")
        if n != 4 or not get(d, xy, tiles, "PREG"):
            for j in (0, 2):
                pin = f"OPMODE[{j}]"
                need(not get(d, xy, tiles, "INV."+pin) and selection(xy, d, pin) in ("TIE_1", "PULLUP"),
                     "multiplier partial product selection")
    print("vendor RAM and DSP checks passed", name)


def block_synth(args, folder, family):
    if family == 7:
        import open_virtex7
        return open_virtex7.synthesize(args, folder)
    return synthesize(args, folder, f"xc{family}v")


def block_clock(driver, family):
    name = "top.pcf" if family == 7 else driver.PART.lower()+".pcf"
    return pins((ROOT / f"results/open-virtex{family}" / name).read_text(), driver.DB, driver.PART)["clk"]


def column_cases(family, driver):
    """Fill adjacent sites on each side of the HCLK word, above and below the die center."""
    from open_virtex5_blocks import contents, sites
    chip = driver.DB["chips"][driver.PART.split("-")[0]]
    table = driver.DB["ram"]
    step = 4 if family == 4 else 5
    height = {4: 16, 5: 20, 6: 40, 7: 50}[family]
    possible = set(sites(chip, family))
    rows = range(chip["mid"]-height, chip["mid"]+height, step)
    x = next(x for x in range(len(chip["cols"])) if all((x, y) in possible for y in rows))
    rng = random.Random(456)
    expected = {(x, y): rng.getrandbits(16384 if family == 4 else 32768) for y in rows}
    tiles = {}
    for xy, data in expected.items():
        contents(chip, table, xy, tiles, data)
    decoded = driver.decode(driver.encode(tiles, "test"), "test")
    for xy, data in expected.items():
        need(contents(chip, table, xy, decoded) == data, "RAM crossing HCLK or frame boundary")


def byte_cases(args, folder, family, driver):
    """Independent write and read clocks, then both write ports on a common clock."""
    from open_virtex5_blocks import pin_name
    root = ROOT / f"results/open-virtex{family}"
    clock = pins((root / "dual.pcf").read_text(), driver.DB, driver.PART)
    chip = driver.DB["chips"][driver.PART.split("-")[0]]
    pads = driver.DB["packages"][driver.PART]
    available = sorted((k for k, (x, y, _) in pads.items() if k not in (clock["a"], clock["b"])
                        and (family != 7 or y%50 not in (0, 49))
                        and (family != 6 or x > chip["cols"].index("cfg"))),
                       key=lambda k: abs(pads[k][1]-chip["mid"]))
    for width in (16, 32):
        for independent in (True, False):
            lanes = width//8
            labels = [f"{key}[{j}]" for key, count in (("a", 9), ("b", 9), ("we", lanes),
                                                       ("d", width), ("q", width)) for j in range(count)]
            mapping = dict(zip(labels, available), wc=clock["a"])
            if independent:
                mapping["rc"] = clock["b"]
            other_write = "" if independent else (
                f"for(i=0;i<{lanes};i=i+1) if(!we[i]) m[b][8*i+:8]<=~d[8*i+:8];")
            src = folder / "bytes.v"
            src.write_text(f"""module top(input wc,{"rc," if independent else ""} input [8:0] a,b,
 input [{lanes-1}:0] we, input [{width-1}:0] d, output reg [{width-1}:0] q);
reg [{width-1}:0] m[0:511];
integer i;
initial for(i=0;i<512;i=i+1) m[i]=i*32'h51a34bc7;
always @(posedge wc)
 for(i=0;i<{lanes};i=i+1) if(we[i]) m[a][8*i+:8]<=d[8*i+:8];
always @(posedge {"rc" if independent else "wc"}) begin
 {other_write}
 q<=m[b];
end
endmodule
""")
            args.source, args.top = [src], "top"
            module = block_synth(args, folder, family)
            design = driver.Design(module, mapping)
            ram, = design.blocks.values()
            need(len(ram.ports) == 2 and len(design.clocks.outputs) == 1+independent, "RAM clock count")
            need(sum(len(set(ram.p["WE"+k])) == lanes for k in ram.ports) == 2-independent, "byte enables")
            print("byte RAM", family, width, "independent" if independent else "common", flush=True)
            tiles = driver.decode(driver.encode(design.build(), "top"), "top")
            model = driver.readback(driver.Design(module, mapping), tiles)
            if independent and width == 32:
                for port in ram.ports:
                    for signal, j in (("CLK", None), ("WE", 1)):
                        name = pin_name(family, port, signal, ram.halves[0], j)
                        x, y, wire = ram.node(name)
                        if wire in driver.DB.get("inv", {}):
                            wire = driver.DB["inv"][wire][0]
                        bits, opts = driver.DB["mux"][wire]
                        bad = dict(tiles)
                        if signal == "CLK":
                            leaf = design.clocks.outputs[ram.p["CLK"+port]][1]
                            prefix = "LCLK" if family >= 6 else "HCLK"
                            other = next(g for _, g in design.clocks.outputs.values() if g != leaf)
                            diff = opts[f"{prefix}[{leaf}]"] ^ opts[f"{prefix}[{other}]"]
                        else:
                            diff = 1
                        for i, bit in enumerate(reversed(bits)):
                            if diff >> i & 1:
                                bad[x, y] = bad.get((x, y), 0) ^ (1 << (bit if bit >= 0 else ~bit))
                        reject(driver.readback, design, driver.decode(driver.encode(bad, "top"), "top"))
                bad = dict(tiles)
                row, bit = ram.table["attrs"]["WRITE_MODE_A"+("" if family == 4 else "_L")][0][0]
                xy = ram.xy[0], ram.xy[1]+row
                bad[xy] = bad.get(xy, 0) ^ (1 << (bit if bit >= 0 else ~bit))
                reject(driver.readback, design, driver.decode(driver.encode(bad, "top"), "top"))
            ports = "wc,rc" if independent else "wc"
            simulate(args, folder, src, model, f"""
module tb;
reg wc=0,rc=0;
reg [8:0] a,b;
reg [{lanes-1}:0] we;
reg [{width-1}:0] d;
wire [{width-1}:0] q,z;
top ref1({ports},a,b,we,d,q);
chip dut({ports},a,b,we,d,z);
integer j;
initial begin
 for(j=0;j<2048;j=j+1) begin
   a=$random & 31; b=(a+1)&31; d=$random; we=j;
   #2 wc=1; #2 wc=0;
   if(j>0 && q!==z) $fatal(1,"write edge %d",j);
   #1 rc=(j%3!=1); #2 rc=0;
   if(q!==z) $fatal(1,"read edge %d",j);
 end
 $finish;
end
endmodule
""")


def ram_cases(args, folder, family, driver, full):
    if full:
        byte_cases(args, folder, family, driver)
    column_cases(family, driver)
    from open_virtex5_blocks import sites
    with (ROOT / f"lib/open_virtex{family}.tsv").open() as f:
        for row in csv.DictReader(f, delimiter="\t"):
            chip = driver.DB["chips"][row["device"]]
            if row["device"] == "XC7VX550T":
                # DS180 reduced device. Placement is more conservative than the catalog.
                span = driver.placement_chip(row["part"])
                need(0 < len(sites(span, family)) <= int(row["block_rams"]), "VX550T RAM capacity")
                continue
            need(len(sites(chip, family)) == int(row["block_rams"]), "RAM site count")
    part = driver.PART
    pads = driver.DB["packages"][part]
    chip = driver.DB["chips"][part.split("-")[0]]
    clock = block_clock(driver, family)
    available = sorted((k for k in pads if k != clock and (family != 7 or pads[k][1]%50 not in (0, 49)) and
                        (family != 6 or pads[k][0] > chip["cols"].index("cfg"))),
                       key=lambda k: abs(pads[k][1]-chip["mid"]))
    height = {4: 16, 5: 20, 6: 40, 7: 50}[family]
    widths = ([1] if family == 4 else []) + [2, 4, 8, 16, 32]
    cases = [(w, m) for w in widths for m in ("read", "write", "simple", "dual")]
    for width, case in (cases if full else [(8, "read")]):
        abits = (14 if family == 4 else 15) - (width.bit_length()-1)
        second = case in ("simple", "dual")
        ports = f"input clk,en,we,input [{abits-1}:0] a,input [{width-1}:0] d,output reg [{width-1}:0] q"
        signals = ["en", "we"]
        buses = [("a", abits), ("d", width), ("q", width)]
        if second:
            ports += f",input [{abits-1}:0] b"
            buses.append(("b", abits))
        if case == "dual":
            ports += f",input wb,output reg [{width-1}:0] r"
            signals.append("wb")
            buses.append(("r", width))
        labels = signals + [key if w == 1 else f"{key}[{j}]" for key, w in buses for j in range(w)]
        mapping = dict(zip(labels, available))
        mapping["clk"] = clock
        if family == 6 and width == 32 and case == "dual":
            mapping["en"] = "A31"  # cross the configuration hole
        read = {"read": "m[a]", "write": "we ? d : m[a]", "simple": "m[b]", "dual": "m[a]"}[case]
        other = "always @(posedge clk) if(en) begin if(wb) m[b]<=~d; r<=m[b]; end" if case == "dual" else ""
        src = folder / "memory.v"
        if family == 7:
            rng = random.Random(700+width)
            (folder / "init.hex").write_text("".join(f"{rng.getrandbits(width):x}\n" for _ in range(2**abits)))
            init = 'initial $readmemh("init.hex",m);'
        else:
            init = f"""integer i;
initial begin
 for(i=0;i<256;i=i+1) m[i]=i*32'h416339c5+32'hfea1235b;
 m[{2**abits-1}]=32'hdaedbeef;
end"""
        src.write_text(f"""module top({ports});
reg [{width-1}:0] m[0:{2**abits-1}];
{init}
always @(posedge clk) if(en) begin if(we) m[a]<=d; q<={read}; end
{other}
endmodule
""")
        args.source, args.top = [src], "top"
        module = block_synth(args, folder, family)
        design = driver.Design(module, mapping)
        need(len(design.blocks) == 1, f"RAM inference failed {case} {width}")
        block, = design.blocks.values()
        modes = [block.params["MODE_"+k] for k in block.ports]
        print("RAM", family, width, case, modes, flush=True)
        need(all(int(block.params["WIDTH_"+k], 2) == width for k in block.ports), "unexpected width")
        need(len(modes) == 1+second, "RAM port count")
        if case in ("read", "write"):
            need(modes == [case.upper()+"_FIRST"], "RAM collision mode")
        raw = driver.encode(design.build(), "top")
        tiles = driver.decode(raw, "top")
        model = driver.readback(driver.Design(module, mapping), tiles)
        if case == "read":
            xy = block.xy
            row, bit = block.table["attrs"]["READ_WIDTH_A" + ("" if family == 4 else "_L")][0][0]
            key = xy[0], xy[1]+row
            bad = dict(tiles)
            bad[key] = bad.get(key, 0) ^ (1 << bit)
            reject(driver.readback, design, driver.decode(driver.encode(bad, "top"), "top"))
            bad = dict(tiles)
            if family == 4:
                key = next(key for key in tiles if key[0] > len(chip["cols"]))
                bad[key] ^= 1
            else:
                key = next(key for key in tiles if key[0] == "bram")
                # Flip the first logical data bit in this site, even when
                # the placement is above the HCLK word in a nonempty column.
                local = xy[1] % height
                bit = block.table["data"]["DATA_L"][0]
                offset = local*8 + 4*(local >= height//2) + (bit//8 ^ 3)
                payload = bytearray(bad[key])
                payload[offset] ^= 1 << (bit%8)
                bad[key] = bytes(payload)
                from open_virtex5_blocks import contents
                need(contents(chip, block.table, xy, bad) == block.init ^ 1, "RAM fault location")
            reject(driver.readback, design, driver.decode(driver.encode(bad, "top"), "top"))
        extra = ",b" if second else ""
        top_args = extra + (",wb,r" if case == "dual" else "")
        chip_args = extra + (",wb,s" if case == "dual" else "")
        compare = " || r!==s" if case == "dual" else ""
        simulate(args, folder, src, model, f"""
module tb;
reg clk=0,en=1,we=0,wb=0;
reg [{abits-1}:0] a=0,b=1;
reg [{width-1}:0] d=0;
wire [{width-1}:0] q,z,r,s;
integer j;
top ref1(clk,en,we,a,d,q{top_args});
chip dut(clk,en,we,a,d,z{chip_args});
initial begin
 for(j=0;j<{2*2**abits+512};j=j+1) begin
   if(j<{2**abits}) begin a=j; b=(j+1)&255; we=({int(family != 7)} && j>=256 && j!={2**abits-1}); d=$random; end
   else if(j<{2*2**abits}) begin a=j; b=~a; we=0; end
   else begin a=$random & 31; b=(a+1)&31; d=$random; en=$random; we=$random; wb=$random; end
   if({int(case == "simple")} && j>={2*2**abits} && j%2) b=a;
   #2 clk=1; #2 clk=0;
   if(({int(family == 7)} || j<256 || j>={2**abits-1}) && (q!==z{compare})) $fatal(1,"RAM mismatch %d %h %h",j,q,z);
 end
 $finish;
end
endmodule
""")


def wide_product(args, folder, family, driver):
    # Exercise all operand pins and the most significant P outputs.
    width = 18 if family == 4 else 25
    source = folder / "wide_product.v"
    source.write_text(f"""module top(input signed [{width-1}:0] a, input signed [17:0] b,
output signed [{width+17}:0] q);
assign q=a*b;
endmodule
""")
    args.top, args.source = "top", [source]
    module = block_synth(args, folder, family)
    part = driver.PART
    chip = driver.DB["chips"][part.split("-")[0]]
    balls = driver.DB["packages"][part]
    available = sorted((k for k in balls if (family != 7 or balls[k][1]%50 not in (0, 49)) and
                        (family != 6 or balls[k][0] > chip["cols"].index("cfg"))),
                       key=lambda k: abs(balls[k][1]-chip["mid"]))
    labels = [f"{key}[{j}]" for key, w in (("a", width), ("b", 18), ("q", width+18)) for j in range(w)]
    mapping = dict(zip(labels, available))
    design = driver.Design(module, mapping)
    need(design.n_product == 1, "full-width DSP")
    raw = driver.encode(design.build(), "top")
    model = driver.readback(driver.Design(module, mapping), driver.decode(raw, "top"))
    simulate(args, folder, source, model, f"""
module tb;
reg signed [{width-1}:0] a;
reg signed [17:0] b;
wire [{width+17}:0] q,z;
integer j;
top ref1(a,b,q);
chip dut(a,b,z);
initial begin
 for(j=0;j<4096;j=j+1) begin
   a=$random; b=$random;
   if(j==0) begin a=1<<{width-1}; b=1<<17; end
   if(j==1) begin a=-1; b=1<<17; end
   #1;
   if(q!==z) $fatal(1,"wide multiply mismatch %d %h %h",j,q,z);
 end
 $finish;
end
endmodule
""")


def block_refusals(args, folder, family, driver):
    for kind in ("RAMB16", "RAMB18", "RAMB36", "RAMB36E1", "FIFO18", "FIFO36E1", "DSP48", "DSP48E", "DSP48E1"):
        reject(driver.cells, {"cells": {"bad": {"type": kind, "connections": {}}}})
    # A direct, registered-output primitive must never produce a partial image.
    primitive = {4: "RAMB16", 5: "RAMB36", 6: "RAMB36E1", 7: "RAMB36E1"}[family]
    clock, output = ("CLKARDCLK", "DOADO") if family >= 6 else ("CLKA", "DOA")
    source = folder / "unsupported.v"
    source.write_text(f"""module top(input clk, output [31:0] q);
{primitive} #(.DOA_REG(1)) u (.{clock}(clk), .{output}(q));
endmodule
""")
    out = folder / "registered-memory"
    source_pcf = ROOT / f"results/open-virtex{family}/blocks.pcf"
    mapping = pins(source_pcf.read_text(), driver.DB, driver.PART)
    available = [v for k, v in mapping.items() if k != "clk"]
    pcf = folder / "unsupported.pcf"
    pcf.write_text(f"set_io clk {mapping['clk']}\n" +
                   "".join(f"set_io q[{j}] {v}\n" for j, v in enumerate(available[:32])))
    result = subprocess.run([sys.executable, "-I", "-B", ROOT / f"scripts/open_virtex{family}.py",
                             "--device", driver.PART, "--source", source, "--pcf", pcf, "--top", "top",
                             "--yosys", args.yosys, "--out", out], capture_output=True, text=True, timeout=120)
    need(result.returncode == 1 and primitive in result.stderr and not out.exists(), result.stderr)


def capacity_case(args, folder, family, driver):
    """Replay overflow with a restricted inventory, while keeping real synthesis and placement."""
    from open_virtex5_blocks import fit, RAM, PRODUCT
    src = folder / "capacity.v"
    src.write_text("""module top(input clk, we, input [9:0] a, input [7:0] d,
 output reg [7:0] q,r, output [15:0] u,v, output [7:0] w);
reg [7:0] big[0:1023], small_mem[0:31];
always @(posedge clk) begin
 if(we) begin big[a]<=d; small_mem[a[4:0]]<=d; end
 q<=big[a]; r<=small_mem[a[4:0]];
end
assign u=d*a[7:0];
assign v=d*a[9:2];
assign w=d[3:0]*a[3:0];
endmodule
""")
    args.top, args.source = "top", [src]
    # Only fit() sees this artificial inventory. No fabricated chip is encoded.
    db = {"chips": {"LIMIT": dict(cols=["cfg", "bram", "dsp"], height=4 if family == 4 else 5,
                                  mid=0, holes=[], ram_holes=[])}, "ram": {"family": family}}
    attempts = []

    def run(opts, work, architecture):
        module = block_synth(opts, work, family)
        kinds = [cell["type"] for cell in module["cells"].values()]
        attempts.append((kinds.count(RAM), kinds.count(PRODUCT)))
        return module

    module = fit(args, "xc7" if family == 7 else f"xc{family}v", db, "LIMIT", run)
    need(attempts[0] == (2, 3) and attempts[-1] == (1, 2), f"unexpected capacity retry {attempts}")
    print("RAM and DSP overflow", attempts)
    part = driver.PART
    chip = driver.DB["chips"][part.split("-")[0]]
    balls = driver.DB["packages"][part]
    clock = block_clock(driver, family)
    available = sorted((k for k in balls if k != clock and (family != 7 or balls[k][1]%50 not in (0, 49)) and
                        (family != 6 or balls[k][0] > chip["cols"].index("cfg"))),
                       key=lambda k: abs(balls[k][1]-chip["mid"]))
    labels = ["we"] + [f"{key}[{j}]" for key,w in (("a",10), ("d",8), ("q",8), ("r",8),
                                                    ("u",16), ("v",16), ("w",8)) for j in range(w)]
    mapping = dict(zip(labels, available), clk=clock)
    design = driver.Design(module, mapping)
    raw = driver.encode(design.build(), "top")
    model = driver.readback(driver.Design(module, mapping), driver.decode(raw, "top"))
    simulate(args, folder, src, model, """
module tb;
reg clk=0,we=1;
reg [9:0] a;
reg [7:0] d;
wire [7:0] q,r,w,x,y,z;
wire [15:0] u,v,s,t;
integer j;
top ref1(clk,we,a,d,q,r,u,v,w);
chip dut(clk,we,a,d,x,y,s,t,z);
initial begin
 for(j=0;j<2048;j=j+1) begin
   a=j; d=$random; if(j>=1024) we=$random;
   #2 clk=1; #2 clk=0;
   if({u,v,w}!=={s,t,z} || (j>=1024 && {q,r}!=={x,y})) $fatal(1,"capacity mismatch %d",j);
 end
 $finish;
end
endmodule
""")


def product_cases(args, folder, family, driver):
    from open_virtex5_blocks import PRODUCT
    example = ROOT / f"results/open-virtex{family}"
    source = ROOT / "results/open-virtex5/blocks.v"
    mapping = pins((example / "blocks.pcf").read_text(), driver.DB, driver.PART)
    args.top, args.source = "top", [source]
    module = block_synth(args, folder, family)
    design = driver.Design(module, mapping)
    need((design.n_ram, design.n_product) == (1, 1), "combined RAM and DSP inference")
    raw = driver.encode(design.build(), "top")
    tiles = driver.decode(raw, "top")
    model = driver.readback(driver.Design(module, mapping), tiles)
    print("blocks", hashlib.sha256(raw).hexdigest(), design.switches, "muxes")
    simulate(args, folder, source, model, """
module tb;
reg clk=0,en=1,we=0;
reg [9:0] addr=0;
reg signed [7:0] a=0,b=0;
wire [15:0] q,z;
integer j;
top ref1(clk,en,we,addr,a,b,q);
chip dut(clk,en,we,addr,a,b,z);
initial begin
 for(j=0;j<4096;j=j+1) begin
   if(j<3) addr=(j==2)?1023:j;
   else begin addr=$random&1; a=$random; b=$random; en=$random; we=$random; end
   #2 clk=1; #2 clk=0;
   if(q!==z) $fatal(1,"product RAM mismatch %d %h %h",j,q,z);
 end
 $finish;
end
endmodule
""")
    block, = [b for i,b in design.blocks.items() if design.items[i][0] == PRODUCT]
    row, pos = block.table["attrs"]["AREG"][0][0]
    key = block.xy[0], block.xy[1]+row
    bad = dict(tiles)
    bad[key] = bad.get(key, 0) ^ (1 << pos)
    reject(driver.readback, design, driver.decode(driver.encode(bad, "top"), "top"))
    source = folder / "products.v"
    source.write_text("""module top(input clk, input [7:0] a,b, output reg [15:0] q, output [15:0] p);
always @(posedge clk) q<=a*b;
assign p=$signed(a)*$signed(b);
endmodule
""")
    args.source = [source]
    module = block_synth(args, folder, family)
    pads = {k:v for k,v in mapping.items() if k == "clk" or k.startswith(("a[", "b[", "q["))}
    available = [k for k in driver.DB["packages"][driver.PART] if k not in pads.values()]
    chip = driver.DB["chips"][driver.PART.split("-")[0]]
    def distance(ball):
        x,y,_ = driver.DB["packages"][driver.PART][ball]
        return (family == 6 and x < chip["cols"].index("cfg"), abs(y-chip["mid"]))
    pads.update({f"p[{j}]":v for j,v in enumerate(sorted(available, key=distance)[:16])})
    design = driver.Design(module, pads)
    need(design.n_product == 2, "expected both DSP slots")
    raw = driver.encode(design.build(), "top")
    model = driver.readback(driver.Design(module, pads), driver.decode(raw, "top"))
    simulate(args, folder, source, model, """
module tb;
reg clk=0;
reg [7:0] a,b;
wire [15:0] q,r,p,s;
integer j;
top ref1(clk,a,b,q,p);
chip dut(clk,a,b,r,s);
initial begin
 for(j=0;j<65536;j=j+1) begin
   {a,b}=j; #2 clk=1; #2 clk=0;
   if(q!==r || p!==s) $fatal(1,"multiply mismatch %d %h %h %h %h",j,q,r,p,s);
 end
 $finish;
end
endmodule
""")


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
    ap.add_argument("--blocks", action="store_true", help="simulate all supported RAM widths and modes")
    ap.add_argument("--block-vendor", type=Path, help="directory with the active RAM/DSP image and boot file")
    ap.add_argument("--capacity", action="store_true", help="exercise partial logic fallback")
    args = ap.parse_args()
    if args.block_vendor:
        vendor_blocks(args.block_vendor, 5, open_virtex5)
    need(not args.all_clocks or args.sweep, "--all-clocks requires --sweep")
    for data in (bytes(164 * 3), bytes(164*65) + random.Random(1).randbytes(164) + bytes(164*67)):
        import struct
        need(crc(123, 2, struct.unpack(f">{len(data)//4}I", data)) == frame_crc(123, data), "CRC shortcut")
    if args.vendor:
        vendor(args.vendor)
        if args.sweep:
            import open_virtex5_codec
            references(args.vendor, 5, open_virtex5_codec)
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        if args.blocks:
            wide_product(args, folder, 5, open_virtex5)
            block_refusals(args, folder, 5, open_virtex5)
        if args.capacity:
            capacity_case(args, folder, 5, open_virtex5)
        ram_cases(args, folder, 5, open_virtex5, args.blocks)
        product_cases(args, folder, 5, open_virtex5)
        rows = []
        for case, pcf, bench in (("top", "xc5vlx110t-ff1136.pcf", BENCH), ("wide", "wide.pcf", WIDE)):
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
                need({k: z for k, z in design.fixed.items() if k[0] == 64} == SPINE,
                     "clock rule differs from blink")
                if args.sweep:
                    packages(args, folder, 5, module, open_virtex5, rows)
                corrupt(raw, design, tiles, args.every_bit)
                reject(Design, module, {**mapping, "clk": "F5"})
                reject(Design, module, {})
            else:
                need({"LUT5", "LUT6", "FDPE", "FDCE", "FDRE", "FDSE", "OBUFT", "CARRY4"}
                     <= {k for k, _, _ in design.items}, "wide coverage changed")
        multi_source(args, folder, 5, open_virtex5)
        extended(args, folder, 5, open_virtex5)
        if args.scale:
            scale(args, folder, 5, open_virtex5)
        refusals(args, folder)
        if args.sweep:
            with (ROOT / "lib/open_virtex5.tsv").open() as f:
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
    print("Virtex-5 tests passed,", 5010 + (2001*len(DB["packages"]) if args.sweep else 0), "original simulation comparisons plus block tests")


if __name__ == "__main__":
    main()
