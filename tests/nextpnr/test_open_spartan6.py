#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Spartan-6 builds, readback, simulation of the image, refusals, damaged files and published images."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import hashlib
import itertools
import json
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import open_spartan6_blocks as blocks
import open_spartan6_route
from open_spartan6 import Design, clock_pads, pins, ports, run, standard, synthesize
from open_spartan6_check import Image, model, readback
from open_spartan6_codec import (CMD, DB, FDRI, FRAME, IDCODE, SYNC, Chip, crc, decode, decode_frames,
                                 encode, encode_frames, frames_crc, header, make_header, need, packets, read_header,
                                 read_packets, sources, write_packets)
from open_spartan6_route import Fabric, field

EX = ROOT / "results/open-spartan6"
CATALOG = ROOT / "lib/open_spartan6.tsv"
# Further examples with a stored PCF, as (design, part, I/O standard).
EXAMPLES = (("regs", "XC6SLX150T-FGG900", "LVCMOS25"), ("wide", "XC6SLX75-CSG484", "LVCMOS33"),
            ("clocks", "XA6SLX100-FGG484", "LVCMOS33"), ("blocks", "XC6SLX25T-CSG324", "LVCMOS33"))
# One memory and one product, shared with other families.
BLOCKS = ROOT / "results/open-virtex5/blocks.v"
CLOCKS = {"clk", "c0", "c1", "c"}
# Block RAMs and multipliers of the data sheet (DS160).
CAPACITY = {"6SLX4": (12, 8), "6SLX9": (32, 16), "6SLX16": (32, 32), "6SLX25": (52, 38), "6SLX45": (116, 58),
            "6SLX75": (172, 132), "6SLX100": (268, 180), "6SLX150": (268, 180)}
# Devices of the default run. LX4, LX9, LX16 and LX45 are not in the catalog and serve as test devices.
SAMPLE = (("XC6SLX4-TQG144", "clocks"), ("XC6SLX9-CSG324", "regs"), ("XA6SLX16-FTG256", "wide"),
          ("XC6SLX45-CSG324", "top"), ("XC6SLX4L-CPG196", "wide"), ("XC6SLX25-FTG256", "regs"),
          ("XC6SLX25T-CSG324", "clocks"), ("XA6SLX75T-FGG484", "top"), ("XC6SLX100T-FGG676", "wide"),
          ("XQ6SLX150-CSG484", "regs"), ("XC6SLX150T-FGG900", "clocks"), ("XC6SLX45T-FGG484", "wide"))


def reject(fn, *args, expect=""):
    try:
        fn(*args)
    except ValueError as exc:
        need(expect in str(exc), f"expected '{expect}', got '{exc}'")
        return
    raise AssertionError(f"accepted invalid input, expected {expect or 'a refusal'}")


def catalog():
    with CATALOG.open() as f:
        return list(csv.DictReader(f, delimiter="\t"))


def lanes(part):
    """Global clock balls of a package with their center buffer."""
    where = clock_pads(Chip(part.split("-")[0]))
    return {ball: where[spot][1] + (8 if where[spot][0] in "WS" else 0)
            for ball, spot in ((b, tuple(s)) for b, s in sources(part).items())
            if spot in where}


def assign(module, part, seed=1):
    """Pick balls for every port. Clocks get global pads with different buffers."""
    rnd, clocks = random.Random(seed), lanes(part)
    balls = sorted(sources(part))
    rnd.shuffle(balls)
    result, used = {}, set()
    labels = list(ports(module).values())
    for label in labels:
        if label.split("[")[0] in CLOCKS:
            result[label] = next(b for b in balls if b in clocks and clocks[b] not in used)
            used.add(clocks[result[label]])
    rest = iter([b for b in balls if b not in clocks])
    return {label: result.get(label) or next(rest) for label in labels}


def bench(module, top, undefined=False, narrow=False):
    """Drive the source and the image model with the same random input and compare all outputs.

    With undefined, bits that are x in the source may have any value in the image. With narrow, the addresses
    a and b often take the same few values, so that the ports of a memory meet.
    """
    lines, joins, compared, steps = ["module tb;", "integer i, bad = 0, seed = 1;"], {"a": [], "b": []}, [], []
    clocks = []
    for name, port in module["ports"].items():
        count, kind = len(port["bits"]), port["direction"]
        size = f"[{count-1}:0] "
        if kind == "input":
            lines.append(f"reg {size}{name} = 0;")
            if name in CLOCKS:
                clocks.append(name)
            elif name in ("rst", "sr"):
                steps.append(f"{name} = i < 4 || $random(seed) % 16 == 0;")
            elif narrow and name in ("a", "b"):
                steps.append(f"{name} = $random(seed) % 4 ? ($random(seed) & 3) * 14'h1555 : $random(seed);")
            else:
                steps.append(f"{name} = $random(seed);")
        else:
            compared.append(name)
            lines.append(f"wire {size}{name}_a, {name}_b;")
        if kind == "inout":
            lines += [f"reg {size}{name}_v = 0;", *(f"assign {name}_{u} = en ? {name}_v : {count}'bz;" for u in "ab")]
            steps.append(f"{name}_v = $random(seed);")
        for u in "ab":
            joins[u].append(f".{name}({name}" + ("" if kind == "input" else "_" + u) + ")")
    test = " || ".join(f"({n}_b ==? {n}_a) !== 1" if undefined else f"{n}_a !== {n}_b" for n in compared)
    toggle = " ".join(f"{c} = {c} ^ (i < 4 ? {{8{{1'b1}}}} : $random(seed) | {int(len(clocks) == 1)});" for c in clocks)
    lines += [f"{top} source({', '.join(joins['a'])});", f"chip image({', '.join(joins['b'])});", "initial begin",
              "for (i = 0; i < 2000; i = i + 1) begin", *steps, f"#5; if (i > 3 && ({test})) bad = bad + 1;", toggle,
              f"#5; if (i > 3 && ({test})) bad = bad + 1;", "end",
              'if (bad) $fatal(1, "%0d mismatches", bad); $display("same"); $finish; end endmodule']
    return "\n".join(lines) + "\n"


def simulate(tools, folder, source, module, top, text, undefined=False, narrow=False):
    (folder / "chip.v").write_text(text)
    (folder / "tb.v").write_text(bench(module, top, undefined, narrow))
    for cmd in ([tools.iverilog, "-g2012", "-s", "tb", "-o", "sim", str(Path(source).resolve()), "chip.v", "tb.v"],
                [tools.vvp, "-n", "sim"]):
        done = subprocess.run(cmd, cwd=folder, capture_output=True, text=True, timeout=60)
        need(done.returncode == 0, f"{top}: {(done.stdout + done.stderr)[-600:]}")
    need("same" in done.stdout, "simulation did not finish")


def driver(tools, part, source, pcf, top, out):
    return subprocess.run([sys.executable, "-I", "-B", ROOT / "scripts/open_spartan6.py", "--device", part, "--source",
                           source, "--pcf", pcf, "--top", top, "--yosys", tools.yosys, "--out", out],
                          capture_output=True, text=True, timeout=120)


def build(tools, folder, source, top, part, level="LVCMOS33", mapping=None):
    module = synthesize(SimpleNamespace(top=top, source=[source], yosys=tools.yosys), folder, part)
    design = Design(module, mapping or assign(module, part), part, level)
    raw = encode(design.build(), top, part, design.chip)
    return design, raw, decode(raw, top, part)


def sample(job):
    """Build in process, read back, simulate, and check with the decoder of open_spartan_decode.py."""
    tools, part, top = job
    with tempfile.TemporaryDirectory() as temp:
        temp, source = Path(temp), EX / f"{top}.v"
        design, raw, tiles = build(tools, temp, source, top, part, "LVCMOS25" if top == "regs" else "LVCMOS33")
        image = readback(design, tiles, part)
        text = model(design, image)
        simulate(tools, temp, source, design.module, top, text)
        at = text.index("assign ", text.rindex("always")) if "always" in text else text.index("assign ")
        wrong = text[:at] + re.sub(r"= (.*);", r"= ~(\1);", text[at:], count=1)
        reject(simulate, tools, temp, source, design.module, top, wrong, expect="mismatches")
        note = ""
        if tools.database:
            note = second_opinion(tools.database, design, raw, part)
    return part, top, len(design.items), design.switches, note


def second_opinion(database, design, raw, part):
    """The older decoder shares the database but no code. It knows neither XA nor XQ nor transceiver holes."""
    import open_spartan_decode as other
    folder = database.parent
    plain = "XC" + part[2:] if part[:2] in ("XA", "XQ") else part
    report = other.decode_bitstream(raw, db_dir=folder, device_hint=plain, include_routes=True)
    need(report["crc_ok"] and not report["unexplained_set_bits"] and not report["invalid_feature_count"],
         f"{part}: second decoder disagrees")
    if design.chip.holes:
        return "second decoder: all bits known"
    routes = other.S6Routes(report, plain.split("-")[1], folder)
    count = 0
    for net, sinks in design.loads.items():
        for sink in sinks:
            if net != "0":
                need(routes.source(*sink) == design.drivers[net], f"{part}: other source at {sink}")
                count += 1
    return f"second decoder: all bits known, {count} connections traced"


def codec(tools):
    """Checksums, headers and frames without a design."""
    rnd = random.Random(2)
    for data in (bytes(FRAME*70), bytes(FRAME*33) + rnd.randbytes(FRAME) + bytes(FRAME*80), rnd.randbytes(FRAME*40)):
        need(frames_crc(12345, data) == crc(12345, FDRI, data), "fast checksum")
    rows = catalog()
    need(len({r["part"] for r in rows}) == len(rows) == 91 and len({r["device"] for r in rows}) == 29, "catalog size")
    need(all(r["part"] in DB["packages"] for r in rows), "catalog entry without data")
    need(not any(r["device"][2:] in ("6SLX4", "6SLX9", "6SLX16", "6SLX45") for r in rows), "part of the older route")
    for name in DB["models"]:
        chip = Chip(name)
        tiles = chip.blank()
        # Random settings in every kind of frame have to survive the way through the image.
        cells = [(x, y) for x in range(chip.width) for y in range(chip.height) if chip.logic(x, y)]
        for key in rnd.sample(cells, 40):
            tiles[key] = tiles.get(key, 0) | rnd.getrandbits(64*30)
        for key in rnd.sample(sorted(k for k in chip.io if k[0] == "I"), 20):
            tiles[key] = rnd.getrandbits(128) | 1
        for y in range(0, chip.height, 4):
            tiles["B", rnd.choice(chip.ram), y] = rnd.randbytes(FRAME*18)
        need(decode_frames(encode_frames(tiles, chip), chip) == tiles, f"{name}: frames")
    for name in DB["models"]:
        found = tuple(len(blocks.sites(Chip(name), kind)) for kind in ("bram", "dsp"))
        need(found == CAPACITY[name[2:].rstrip("LT")], f"{name}: number of blocks")
    if tools.database:
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run([sys.executable, "-I", "-B", ROOT / "scripts/open_spartan6_tables.py", "--database",
                            tools.database, "--out", temp], check=True, timeout=60, stdout=subprocess.DEVNULL)
            for name in ("open_spartan6.json.gz", "open_spartan6.tsv"):
                again, stored = (folder / name for folder in (Path(temp), ROOT / "lib"))
                need(again.read_bytes() == stored.read_bytes(), f"{name} is not reproducible")
    need(all((int(r["block_rams"]), int(r["multipliers"])) == CAPACITY[r["device"][2:].rstrip("LT")] for r in rows),
         "catalog blocks")
    for wide in (False, True):
        value = rnd.getrandbits(blocks.SIZE)
        need(blocks.unpack_contents(blocks.pack_contents(value, wide), wide) == value, "block RAM contents")
        need(blocks.unpack_contents(blocks.pack_contents(value, wide), not wide) != value, "block RAM layouts")
    return f"codec: {len(DB['models'])} models" + (", tables reproduced" if tools.database else "")


def damage(tools):
    """Changed files and changed settings must not pass."""
    part, top = "XC6SLX25-FTG256", "top"
    with tempfile.TemporaryDirectory() as temp:
        design, raw, tiles = build(tools, Path(temp), EX / "top.v", top, part)
    chip, start = design.chip, raw.index(SYNC)
    rnd = random.Random(3)
    for pos in (0, 20, start, start+len(SYNC)+4, start+4000, len(raw)//2, len(raw)-40, len(raw)-1):
        bad = bytearray(raw)
        bad[pos] ^= 1
        reject(decode, bytes(bad), top, part)
    for bad in (raw[:-2], raw[:len(raw)//2], raw[:start], raw + b"\x20\0", b"", bytes(9 << 20)):
        reject(decode, bad, top, part)
    reject(decode, raw, "other", part)
    for other in ("XC6SLX25-CSG324", "XC6SLX25T-CSG324", "XC6SLX25L-FTG256", "XC6SLX9-FTG256"):
        reject(decode, raw, top, other)
    # Neither the header nor the IDCODE tells XC, XA and XQ parts apart. ISE omits the prefix too.
    need(decode(raw, top, "XA6SLX25-FTG256") == tiles, "XA image")
    # Valid checksums around wrong contents.
    frames = encode_frames(tiles, chip)

    def wrap(items):
        payload = bytes(write_packets(items))
        return header(top, len(payload), part) + payload

    good = packets(chip, frames)
    need(wrap(good) == raw, "packets")
    reject(decode, wrap([(IDCODE, bytes(4)) if i and i[0] == IDCODE else i for i in good]), top, part)
    reject(decode, wrap([i for i in good if i != (CMD, b"\0\5")]), top, part)
    for pos in (FRAME*chip.stride - 1, len(frames) - 1):
        bad = bytearray(frames)
        bad[pos] ^= 1
        reject(decode, wrap(packets(chip, bad)), top, part)
    used = {(key, abs(b) if b >= 0 else ~b) for (key, _, _), (bits, _) in design.settings.items() for b in bits}
    used |= {(key, b) for key, v in tiles.items() if key[0] != "B" for b in range(v.bit_length()) if v >> b & 1}
    chosen = sorted(used, key=str)
    if not tools.every_bit:
        chosen = rnd.sample(chosen, 400)
    logic = [(x, y) for x in range(chip.width) for y in range(chip.height) if chip.logic(x, y)]
    stray = [(rnd.choice(logic), rnd.randrange(64*30)) for _ in range(100)]
    stray = [(key, bit) for key, bit in stray if (key, bit) not in used]
    for i, (key, bit) in enumerate(chosen + stray):
        changed = {**tiles, key: tiles.get(key, 0) ^ 1 << bit}
        if i % 40 == 0:
            changed = decode(encode({k: v for k, v in changed.items() if v}, top, part), top, part)
        try:
            readback(design, changed, part)
        except ValueError:
            continue
        raise AssertionError(f"accepted a flipped bit {bit} at {key}")
    return f"damage: {len(chosen)} of {len(used)} setting bits and {len(stray)} unused bits flipped, all rejected"


# Name, ports, body and expected message of designs that have to be refused.
BAD = (
    ("latch", "input clk, input d, output reg q", "always @* if (clk) q = d;", "latches are unsupported"),
    ("start value", "input clk, input d, input r, output reg q",
     "initial q = 1; always @(posedge clk or posedge r) if (r) q <= 0; else q <= d;", "latches are unsupported"),
    ("gated clock", "input clk, input d, input r, output reg q", "always @(posedge (clk & r)) q <= d;",
     "a global clock needs its own input pad"),
    ("clock as data", "input clk, input d, output reg q, output z", "always @(posedge clk) q <= d; assign z = clk ^ d;",
     "a global clock input cannot also be data"),
    ("size", "input clk, input d, output q", "reg [6999:0] s; always @(posedge clk) s <= {s, d}; assign q = s[6999];",
     "exceeds 6000 cells"),
    ("attribute", 'input clk, (* LOC = "A1" *) input d, output reg q', "always @(posedge clk) q <= d;",
     "physical attributes"),
    ("primitive", "input clk, input d, output q",
     "wire t; DSP48A1 x(.CLK(clk), .CARRYIN(d), .CARRYOUT(t)); assign q = t;", "DSP48A1"),
    ("RAM primitive", "input clk, input d, output q",
     "RAMB16BWER x(.CLKA(clk), .ENA(d), .DOA(q));", "RAMB16BWER"),
    ("memory size", "input clk, input d, output reg q", "reg m [0:1048575]; reg [19:0] a = 0; always @(posedge clk) "
     "begin a <= a + 1; m[a] <= d; q <= m[a ^ 1]; end", "the device has 52 and the rest is too large for slices"),
    ("distributed memory", "input clk, input [5:0] d, output reg q", '(* ram_style = "distributed" *) reg m [0:63]; '
     "always @(posedge clk) begin m[d] <= d[0]; q <= m[d]; end", "no valid mapping found for memory"),
    ("falling memory clock", "input clk, input d, output reg q", "reg m [0:1023]; reg [9:0] a = 0; "
     "always @(posedge clk) a <= a + 1; always @(negedge clk) begin m[a] <= d; q <= m[a ^ 1]; end", "global clock"),
    ("syntax", "input clk, input d, output q", "assign q = ;", "Yosys failed"),
)


def refusal(job):
    tools, (name, head, body, expect) = job
    part = "XC6SLX25-FTG256"
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        (temp / "t.v").write_text(f"module t({head}); {body} endmodule\n")
        module = {"ports": {}}
        for port in head.split(", "):
            size = int(found[1]) + 1 if (found := re.search(r"\[(\d+):0\]", port)) else 1
            module["ports"][port.split()[-1]] = {"bits": [f"{port}{i}" for i in range(size)]}
        (temp / "t.pcf").write_text("".join(f"set_io {n} {b}\n" for n, b in assign(module, part).items()))
        done = driver(tools, part, temp / "t.v", temp / "t.pcf", "t", temp / "out")
        need(done.returncode == 1 and expect in done.stderr and "Traceback" not in done.stderr,
             f"{name}: exit {done.returncode}, {done.stderr[-300:]}")
        need(not (temp / "out").exists(), f"{name}: output left behind")
    return f"refused {name}: {done.stderr.strip()[:110]}"


def arguments(tools):
    """Refusals that depend on the constraints and arguments."""
    part = "XC6SLX25-FTG256"
    balls, clocks = sorted(sources(part)), lanes(part)
    plain = [b for b in balls if b not in clocks]
    for text, expect in ((f"set_io a {plain[0]}\nset_io b {plain[0]}", "duplicate"),
                         (f"set_io a {plain[0]}\nset_io a {plain[1]}", "duplicate"), ("set_io a ZZ99", "not a bonded"),
                         (f"set_io a {plain[0]} FAST", "expected set_io"),
                         (f"set_io -pullup yes a {plain[0]}", "expected set_io"),
                         (f"set_io -io_std LVCMOS33 -io_std LVCMOS33 a {plain[0]}", "expected set_io")):
        reject(pins, text, part, expect=expect)
    reject(standard, "set_io -io_std LVCMOS18 a A1", "LVCMOS33", expect="unsupported I/O standard")
    reject(standard, "set_io -io_std LVCMOS25 a A1\nset_io b A2", "LVCMOS33", expect="same -io_std")
    need(standard("set_io -io_std lvcmos25 a A1", "LVCMOS33") == "LVCMOS25", "standard name")
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        module = synthesize(SimpleNamespace(top="regs", source=[EX / "regs.v"], yosys=tools.yosys), temp, part)
        good = assign(module, part)
        reject(Design, module, {k: v for k, v in good.items() if k != "sr"}, part, expect="every port")
        swapped = dict(good, c0=good["d[0]"], **{"d[0]": good["c0"]})
        reject(Design, module, swapped, part, expect="not a global clock input")
        limit, open_spartan6_route.EFFORT = open_spartan6_route.EFFORT, 50
        reject(Design(module, good, part).build, expect="too many wires in one place")
        open_spartan6_route.EFFORT = limit
        same = next((a, b) for a in clocks for b in clocks if a < b and clocks[a] == clocks[b])
        moved = {k: v for k, v in good.items() if k not in ("c0", "c1")}
        reject(Design, module, dict(moved, c0=same[0], c1=same[1]), part, expect="share one global buffer")
        pcf = temp / "regs.pcf"
        pcf.write_text("".join(f"set_io {k} {v}\n" for k, v in good.items()))
        args = dict(source=[EX / "regs.v"], pcf=pcf, top="regs", yosys=tools.yosys, iostandard="LVCMOS33")
        for device in ("XC6SLX25-CPG196", "XC6SLX25-FTG256-2", "XC7A35T-CPG236"):
            reject(run, SimpleNamespace(device=device, out=temp / "no", **args), expect="unsupported Spartan-6 part")
            need(not (temp / "no").exists(), "output left behind")
        (temp / "old").mkdir()
        reject(run, SimpleNamespace(device=part, out=temp / "old", **args), expect="already exists")
        need(not list((temp / "old").iterdir()), "existing folder changed")
    # Yosys never asks for these. READ_FIRST is not safe with two clocks.
    nets = dict(CLKA=1, CLKB=2)
    values = {f"{name}_{p}": value for p in "AB" for name, value in (("USED", "1"), ("WIDTH", "1001"),
                                                                     ("MODE", "READ_FIRST"))}
    values["CONTENTS"] = "0"*blocks.SIZE
    need(blocks.cell(blocks.MEMORY, dict(nets, CLKB=1), values)["contents"] == 0, "one clock")
    reject(blocks.cell, blocks.MEMORY, nets, values, expect="READ_FIRST needs one clock")
    for change in (dict(WIDTH_A="1000"), dict(MODE_B="NO_CHANGE")):
        reject(blocks.cell, blocks.MEMORY, dict(nets, CLKB=1), {**values, **change}, expect="unsupported RAM port")
    return "arguments: 19 refusals"


def measured(path):
    """Compare settings and contents with what Silinx measured (bitdb/s6/xc6slx*-hard.json).

    Silinx counts the bits of a frame from the top. Its frames start at the column.
    """
    types = json.loads(path.read_bytes())
    types = types.get("types", types)

    def bits(texts):
        return {tuple(map(int, text.split(","))) for text in texts}

    def raw(kind, side, values):
        result = set()
        for name, value in values.items():
            places, options = DB["blocks"][kind][side][1][name]
            value = options[value] if options else value
            for j, (row, bit) in enumerate(reversed(places)):
                if (value >> j & 1) ^ (bit < 0):
                    bit = ~bit if bit < 0 else bit
                    result.add((bit//64, 63 - 64*row - bit % 64))
        return result

    slot = types["DSP48A1"]["slots"][0]
    base, count = raw("DSP", 0, blocks.PRODUCT_SETTINGS), 0
    need(base == bits(slot["base"]), "multiplier settings")
    for text, change in (slot.get("alone") or slot["options"]).items():
        name, value = text.split("=")
        if name in blocks.PRODUCT_SETTINGS:
            other = raw("DSP", 0, {**blocks.PRODUCT_SETTINGS, name: int(value) if value.isdigit() else value})
            need((other - base, base - other) == (bits(change["set"]), bits(change["clear"])), f"multiplier {text}")
            count += 1
    slot = types["RAMB16BWER"]["slots"][0]
    options, modes = slot.get("alone") or slot["options"], 0
    for ports in itertools.product([(0, "WRITE_FIRST"), *itertools.product(blocks.WIDTHS, blocks.MODES)], repeat=2):
        used = {p: port for p, port in zip("AB", ports) if port[0]}
        if not used:
            continue
        expected = bits(slot["base"])
        for p, (width, mode) in zip("AB", ports):
            for text in ([f"DATA_WIDTH_{p}={width}"] if width != 36 else []) + \
                    ([f"WRITE_MODE_{p}={mode}"] if mode != "WRITE_FIRST" else []):
                expected = expected - bits(options[text]["clear"]) | bits(options[text]["set"])
            if width:
                expected |= bits(slot["pins"]["CLK" + p])
        values = blocks.settings(used, False)
        need(raw("BRAM", 0, values) | raw("BRAM", 1, values) == expected, f"RAM settings {used}")
        modes += 1
    ram = types["RAMB16BWER"]["bram"]
    for wide, order in ((False, ram["narrow"]), (True, ram)):
        for i in range(2048):
            for b, place in enumerate([*order["data"][8*i:8*i+8], order["parity"][i]]):
                found = int.from_bytes(blocks.pack_contents(1 << 9*i + b, wide), "big")
                need(found == 1 << 18575 - place, f"contents bit {b} of byte {i}")
    return f"{path.name}: {modes} RAM settings, {2*blocks.SIZE} contents bits and {count+1} multiplier settings agree"


# SHA-256 of the character table in TextGraphic.v of github.com/Giako68/Hello at commit 47592cfbf97548ca, in bytes of
# nine bits with the parity on top. Two of the published images hold it in a block RAM.
FONT = "cef1e13f14b169b6dbea349a1e8c292eb1299065eaaaf8afbbc2780e121cfd1f"


def ise_blocks(tiles, chip, name):
    """Block RAMs of an ISE image with both halves in use: all, those with exactly these settings, and the contents."""
    # Designs with clock managers change one of the default settings.
    known = {**tiles, **{key: tiles.get(key, 0) | value for key, value in chip.blank().items()}}
    image, used, same, filled = Image(known, name, chip), 0, 0, []
    for x, y in blocks.sites(chip, "bram"):
        halves = [image.settings("BRAM", side, x, y) for side in (0, 1)]
        # Simple dual-port mode only exists for pairs of 9 Kbit RAMs.
        if not all(h["BW_EN_A"] and h["COMBINE"] and h["RAM_MODE"] == "TDP" for h in halves):
            continue
        ports = {p: (int(halves[0]["DATA_WIDTH_" + p]), halves[0]["WRITE_MODE_" + p]) for p in "AB"
                 if halves[0]["DATA_WIDTH_" + p] != "0"}
        wrong = {k for h in halves for k, v in blocks.settings(ports, chip.model.endswith("L")).items() if h[k] != v}
        # Two projects switch the reset of the output off. One connects the clock of a port without data.
        need(wrong <= {"EN_RSTRAM_A", "EN_RSTRAM_B"} | {f"CLK{p}_INV" for p in "AB" if p not in ports},
             f"{name}: other block RAM settings {sorted(wrong)}")
        used, same = used + 1, same + (not wrong)
        if block := tiles.get(("B", x, y)):
            contents = blocks.unpack_contents(block, any(width == 36 for width, _ in ports.values()))
            filled.append(hashlib.sha256(contents.to_bytes(blocks.SIZE//8, "little")).hexdigest())
    return used, same, filled


def published(job):
    """Rebuild a published image byte by byte and trace its routing."""
    path, row = job
    raw = path.read_bytes()
    if row:
        need(hashlib.sha256(raw).hexdigest() == row["sha256"], f"{path.name}: wrong file")
    fields, start = read_header(raw)
    name = max((m for m in DB["models"] if m.startswith("XC") and fields[1].startswith(m[2:].lower())), key=len)
    chip = Chip(name)
    items = read_packets(raw, start)
    need([i[1] for i in items if i and i[0] == IDCODE] == [chip.id.to_bytes(4, "big")], f"{path.name}: IDCODE")
    if row and row["kind"] == "compressed":
        reject(decode_frames, next(i[1] for i in items if i and i[0] == FDRI), chip)
        return f"{path.name}: {name} is compressed and refused"
    big = next(i[1] for i in items if i and i[0] == FDRI)
    tiles = decode_frames(big, chip)
    again = bytes(encode_frames(tiles, chip))
    items = [(FDRI, again) if i and i[0] == FDRI and i[1] is big else i for i in items]
    need(make_header(fields, len(raw)-start) + bytes(write_packets(items)) == raw, f"{path.name}: not byte-exact")
    if row and row["kind"] == "empty":
        settings = {k: v for k, v in tiles.items() if k != (chip.width-1, 0)}
        need(settings == {k: v for k, v in chip.blank().items() if k != (chip.width-1, 0)}, f"{path.name}: defaults")
        return f"{path.name}: {name} byte-exact, default settings"
    fabric, active, count, high = Fabric(chip), {}, 0, 0
    for key, value in tiles.items():
        if isinstance(key[0], str) or key in chip.holes:
            continue
        for wire, (bits, codes) in fabric.muxes(*key).items():
            if code := field(value, bits):
                active[(*key, wire)] = next((s for s, c in codes.items() if c == code), None)
    for (x, y, wire), source in active.items():
        need(source, f"{path.name}: unknown switch at X{x}Y{y} {wire}")
        count += 1
        if not source.startswith(("TIE", "HCLK", "PULLUP")):
            root = fabric.origin(x, y, source)
            need(root, f"{path.name}: open wire at X{x}Y{y}")
            # An input without a selected source reads high. ISE uses that as a constant.
            if not root[2].startswith("OUT[") and root not in active:
                need(root[2].startswith("IMUX_LOGICIN"), f"{path.name}: {root} has no source")
                high += 1
    used, same, filled = ise_blocks(tiles, chip, name)
    need(FONT in filled or not path.name.startswith("hello_"), f"{path.name}: character table")
    note = f", {used} block RAMs ({same} with the settings of this driver)" if used else ""
    return (f"{path.name}: {name} byte-exact, {count} switches traced, {high} constant inputs{note}"
            + (", published contents found" if FONT in filled else ""))


def example(tools, name, part, pcf, level):
    """One build through the command line, decoded again from disk and simulated."""
    source, top = (BLOCKS, "top") if name == "blocks" else (EX / f"{name}.v", name)
    start = time.perf_counter()
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        done = driver(tools, part, source, pcf, top, temp / "out")
        need(done.returncode == 0, f"{part}: {done.stderr}")
        seconds = time.perf_counter() - start
        raw = (temp / "out/design.bit").read_bytes()
        summary = json.loads((temp / "out/summary.json").read_bytes())
        digest = hashlib.sha256(raw).hexdigest()
        need([summary[k] for k in ("part", "sha256", "readback", "iostandard")] == [part, digest, True, level],
             f"{part}: summary")
        need((summary["block_rams"], summary["multipliers"]) == ((1, 1) if name == "blocks" else (0, 0)),
             f"{part}: number of blocks")
        module = synthesize(SimpleNamespace(top=top, source=[source], yosys=tools.yosys), temp, part)
        mapping = pins(pcf.read_text(), part)
        design = Design(module, mapping, part, level)
        image = readback(design, decode(raw, top, part), part)
        # The shared source leaves most of its memory undefined.
        simulate(tools, temp, source, module, top, model(design, image), undefined=name == "blocks")
    row = [part, name, len(mapping), sum(summary["cells"].values()), summary["switches"], len(raw), digest]
    return row, seconds, module, mapping


def pair(job):
    """One catalog entry with the counter example. All its clock pads have to select different settings."""
    tools, part, stored = job
    if stored is None:
        top, part, level = part
        return example(tools, top, part, EX / f"{top}.pcf", level)[:2]
    row, seconds, module, mapping = example(tools, "top", part, EX / f"{part.lower()}.pcf", "LVCMOS33")
    clocks = lanes(part)
    need(stored == " ".join(sorted(clocks)), f"{part}: clock list")
    seen = set()
    for ball in sorted(clocks):
        moved = dict(mapping, clk=ball)
        if other := next((k for k, v in mapping.items() if v == ball and k != "clk"), None):
            moved[other] = mapping["clk"]
        design = Design(module, moved, part)
        seen.add(frozenset(design.fixed.items()))
        if tools.all_clocks:
            readback(design, decode(encode(design.build(), "top", part), "top", part), part)
    need(len(seen) == len(clocks), f"{part}: two clock pads look the same")
    return row, seconds


def memories(folder, kind, widths, old):
    """Source with one full-size memory per data width and random start contents in every bit.

    The kinds are single (one port), dual (write a, read b), true (two full ports), two (dual with two clocks),
    twotrue (true with two clocks), bytes (a write enable per byte) and mixed (another width on the read port).
    old selects what a port reads while it writes.
    """
    rnd, full = random.Random(f"{kind}{widths}{old}"), kind in ("true", "twotrue")
    clocks = ("c0", "c1") if kind.startswith("two") else ("clk", "clk")
    lanes = 4 if kind == "bytes" else 1
    head = [f"input {c}" for c in dict.fromkeys(clocks)]
    head += [f"input ea, eb, input [{lanes-1}:0] wa", "input [13:0] a, b", "input [35:0] d"]
    head += ["input wb", "input [35:0] e"] if full else []
    body = ["integer i;"]
    for w, r in widths:
        deep, low = 16384*8//(w//9*8 or w)//8, (w*8//9 if w > 8 else w).bit_length() - 1
        (folder / f"m{w}_{r}.hex").write_text("\n".join(f"{rnd.getrandbits(w):x}" for _ in range(deep)) + "\n")
        m, q, p = f"m{w}_{r}", f"q{w}_{r}", f"p{w}_{r}"
        body += [f"reg [{w-1}:0] {m} [0:{deep-1}];", f'initial begin $readmemh("{m}.hex", {m}); {q} = 0; end']

        def port(enable, write, address, data, output):
            word = f"{m}[{address}[13:{low}]]"
            read = word if old else f"{write} ? {data}[{w-1}:0] : {word}"
            return f"if ({enable}) begin if ({write}) {word} <= {data}[{w-1}:0]; {output} <= {read}; end"

        head.append(f"output reg [{r-1}:0] {q}")
        if kind == "bytes":
            body.append(f"always @(posedge clk) if (ea) begin {q} <= {m}[a[13:{low}]];")
            body += [f"if (wa[{j}]) {m}[a[13:{low}]][{9*j} +: 9] <= d[{9*j} +: 9];" for j in range(w//9)] + ["end"]
        elif kind == "single" or full:
            body.append(f"always @(posedge {clocks[0]}) begin {port('ea', 'wa', 'a', 'd', q)}")
            if full:
                head.append(f"output reg [{w-1}:0] {p}")
                # With one clock the second port wins when both write to one address.
                body += [f"end always @(posedge {clocks[1]}) begin" if kind == "twotrue" else "",
                         port("eb", "wb", "b", "e", p), f"end initial {p} = 0; initial begin"]
            body.append("end")
        else:
            step = (r//w).bit_length() - 1
            word = f"{m}[b[13:{low}]]" if r == w else \
                "{" + ", ".join(f"{m}[{{b[13:{low+step}], {step}'d{j}}}]" for j in reversed(range(r//w))) + "}"
            body += [f"always @(posedge {clocks[0]}) if (wa) {m}[a[13:{low}]] <= d[{w-1}:0];",
                     f"always @(posedge {clocks[1]}) if (eb) {q} <= {word};"]
    (folder / "m.v").write_text(f"module m({', '.join(head)});\n" + "\n".join(body) + "\nendmodule\n")


ALL = tuple((w, w) for w in blocks.WIDTHS)
MIXED = ((1, 32), (2, 4), (4, 16), (9, 36), (9, 18), (18, 36))
# Kind, data widths of the source (write, read), old data on a write, part.
MEMORIES = (("single", ALL, True, "XC6SLX9-CSG324"), ("single", ALL, False, "XC6SLX25L-FGG484"),
            ("dual", ALL, True, "XC6SLX45T-FGG484"), ("two", ALL, True, "XC6SLX100T-FGG676"),
            ("true", ALL[:4], True, "XC6SLX150T-FGG900"), ("true", ALL[4:], True, "XC6SLX25T-FGG484"),
            ("true", ALL[2:5], False, "XC6SLX75-FGG676"), ("twotrue", ALL[1:5], False, "XC6SLX45T-FGG484"),
            ("twotrue", ALL[5:], False, "XC6SLX16-CSG324"), ("bytes", ALL[4:], True, "XC6SLX45-CSG324"),
            ("mixed", MIXED, True, "XC6SLX75T-FGG676"))


def memory(job):
    """Build memories, read their blocks back and simulate them beside the source."""
    tools, (kind, widths, old, part) = job
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        memories(temp, kind, widths, old)
        design, _, tiles = build(tools, temp, temp / "m.v", "m", part)
        image = readback(design, tiles, part)
        simulate(tools, temp, temp / "m.v", design.module, "m", model(design, image), narrow=True)
    need(len(image.rams) == len(design.blocks) >= len(widths), f"{part} {kind}: {len(image.rams)} block RAMs")
    seen = {(tuple(p.get(k, dict(width=0))["width"] for k in "AB"), tuple(sorted({q["mode"] for q in p.values()})),
             len({q["clock"] for q in p.values()})) for p, _ in image.rams.values()}
    return part, kind, len(image.rams), len(design.items), seen


PRODUCTS = """module t(input clk, input signed [17:0] a, b, input [17:0] k, output signed [35:0] p,
  output reg signed [35:0] q = 0, output [35:0] r, output [63:0] t, output reg [36:0] u = 0, output [7:0] v);
wire signed [31:0] e = {a, k[13:0]}, f = {k[13:0], b};
assign p = a * b; assign r = k[16:0] * b[16:0] ^ k * $unsigned(a); assign t = e * f; assign v = a[3:0] * k[3:0];
always @(posedge clk) begin q <= a * $signed(k); u <= u + a * b; end
endmodule
"""


PRODUCT_PARTS = ("XC6SLX100T-FGG676", "XC6SLX150L-FGG676", "XC6SLX45-FGG676")


def multipliers(job):
    """Signed, unsigned, wide and registered products."""
    tools, part = job
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        (temp / "t.v").write_text(PRODUCTS)
        design, _, tiles = build(tools, temp, temp / "t.v", "t", part)
        image = readback(design, tiles, part)
        simulate(tools, temp, temp / "t.v", design.module, "t", model(design, image))
    need(len(image.products) >= 9, f"{part}: {len(image.products)} multipliers")
    return f"{part}: {len(image.products)} multipliers, simulation equal"


def overflow(tools):
    """More memories and products than the smallest device has."""
    part, used = "XC6SLX4-CSG225", []
    rams = "".join(f"reg [3:0] m{i} [0:4095]; reg [3:0] q{i} = 0; initial $readmemh(\"m.hex\", m{i}); always @(posedge "
                   f"clk) begin if (w[{i%4}]) m{i}[a ^ {i}] <= d; q{i} <= m{i}[a]; end\n" for i in range(11))
    rams += "".join(f"reg [4:0] n{i} [0:31]; reg [4:0] r{i} = 0; initial $readmemh(\"n.hex\", n{i}); always @(posedge "
                    f"clk) begin if (w[{i}]) n{i}[a[4:0]] <= d + {i}; r{i} <= n{i}[a[9:5]]; end\n" for i in range(3))
    rams += "assign o = " + " ^ ".join([f"q{i}" for i in range(11)] + [f"r{i}" for i in range(3)]) + ";\n"
    products = "".join(f"wire signed [17:0] a{i} = x ^ {i}, b{i} = y + {i}; wire signed [35:0] p{i} = a{i} * b{i};\n"
                       for i in range(7))
    products += "".join(f"wire signed [11:0] p{i} = $signed(x[{i-2}:{i-7}]) * $signed(y[5:0]);\n" for i in range(7, 10))
    products += "assign z = " + " ^ ".join(f"p{i}" for i in range(10)) + ";\n"
    cases = (("input clk, input [3:0] d, w, input [11:0] a, output [4:0] o", rams, 11, 0),
             ("input [17:0] x, y, output [35:0] z", products, 0, 7))
    for head, body, ram, dsp in cases:
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            (temp / "t.v").write_text(f"module t({head});\n{body}endmodule\n")
            for name, count, size in (("m", 4096, 16), ("n", 32, 32)):
                (temp / f"{name}.hex").write_text("\n".join(f"{i*7 % size:x}" for i in range(count)) + "\n")
            design, _, tiles = build(tools, temp, temp / "t.v", "t", part)
            image = readback(design, tiles, part)
            simulate(tools, temp, temp / "t.v", design.module, "t", model(design, image))
            count = len(image.rams), len(image.products)
            need(count == (ram, dsp), f"overflow: {count}")
            used.append(f"{ram or dsp} of {14 if ram else 10} {'memories' if ram else 'products'}")
    return f"overflow {part}: blocks for {' and '.join(used)}, the rest in slices, simulation equal"


def planted(tools):
    """Errors in the settings, contents, routes and connections of blocks must not pass."""
    part, rnd = "XC6SLX25T-CSG324", random.Random(4)
    body = """module t(input c0, c1, ea, eb, input [3:0] wa, input wb, input [13:0] a, b, input [17:0] d,
      output reg [35:0] q, output reg [8:0] r, s, output [35:0] p);
      reg [35:0] m [0:511]; reg [8:0] n [0:2047];
      always @(posedge c0) begin if (ea) q <= m[a[8:0]]; if (wa[0]) m[a[8:0]][8:0] <= d;
        if (wa[1]) m[a[8:0]][17:9] <= b;
        if (wa[2]) m[a[8:0]][26:18] <= a; if (wa[3]) m[a[8:0]][35:27] <= d[17:9]; end
      always @(posedge c0) if (ea) begin if (wb) n[a[10:0]] <= d; r <= n[a[10:0]]; end
      always @(posedge c0) if (eb) s <= n[b[10:0]];
      initial begin $readmemh("m.hex", m); $readmemh("n.hex", n); end
      assign p = $signed(d) * $signed({a, b[3:0]}); reg x = 0; always @(posedge c1) x <= wb; assign y = x; endmodule
    """.replace("output [35:0] p);", "output [35:0] p, output y);")
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        (temp / "t.v").write_text(body)
        for name, width, deep in (("m", 36, 512), ("n", 9, 2048)):
            (temp / f"{name}.hex").write_text("\n".join(f"{rnd.getrandbits(width):x}" for _ in range(deep)))
        design, _, tiles = build(tools, temp, temp / "t.v", "t", part)
    readback(design, tiles, part)
    places = {(x, y+row): kind for i, (x, y) in design.blocks.items() for row in range(4)
              for kind in [design.items[i][0]]}
    need(len(places) == 12 and set(places.values()) == {blocks.MEMORY, blocks.PRODUCT}, "planted: blocks")
    # Every setting bit of the blocks, every selected switch next to them, and unused bits.
    bits = [(key, abs(b) if b >= 0 else ~b) for (key, _, _), (field_bits, _) in design.settings.items()
            if key in places for b in field_bits]
    bits += [(key, b) for key in places for b in range(tiles[key].bit_length()) if tiles[key] >> b & 1]
    bits = sorted(set(bits))
    if not tools.every_bit:
        bits = rnd.sample(bits, 300)
    bits += [(key, rnd.randrange(64*24)) for key in places for _ in range(8)]
    for key, bit in bits:
        changed = {**tiles, key: tiles.get(key, 0) ^ 1 << bit}
        reject(readback, design, {k: v for k, v in changed.items() if v}, part)
    # Contents: bits of both memories, the unused ends of the block, a missing, an additional and a swapped block.
    full = [("B", *design.blocks[i]) for i, (k, _, _) in enumerate(design.items) if k == blocks.MEMORY]
    spots = [rnd.randrange(8*len(tiles[full[0]])) for _ in range(40)] + [0, 143, 144, 18575, 18576, 18719]
    for key in full:
        for bit in spots:
            block = bytearray(tiles[key])
            block[bit//8] ^= 1 << bit % 8
            reject(readback, design, {**tiles, key: bytes(block)}, part)
        reject(readback, design, {k: v for k, v in tiles.items() if k != key}, part)
    other = next(("B", *xy) for xy in blocks.sites(design.chip, "bram") if ("B", *xy) not in full)
    reject(readback, design, {**tiles, other: tiles[full[0]]}, part)
    reject(readback, design, {**tiles, full[0]: tiles[full[1]], full[1]: tiles[full[0]]}, part)
    # Complete images of a slightly different netlist. Each is consistent in itself.
    count = 0

    def variant(kind, change):
        nonlocal count
        module = json.loads(json.dumps(design.module))
        need(any(c["type"] == kind and change(c) is not None for c in module["cells"].values()),
             f"planted: nothing to change for {change.__name__}")
        wrong = Design(module, design.pins, part)
        found = wrong.build()
        readback(wrong, found, part)
        try:
            readback(design, found, part)
        except ValueError:
            count += 1
            return
        raise AssertionError(f"accepted another netlist: {kind} {change.__name__}")

    def used(cell, pin):
        """The pins of this kind at the ports in use, outputs only where something reads them."""
        if cell["type"] == blocks.PRODUCT:
            return [cell["connections"][pin]]
        found = [cell["connections"][pin + p] for p in "AB" if int(cell["parameters"]["USED_" + p], 2)]
        return [nets for nets in found if pin != "DO" or nets[2] in design.loads]

    def swap(pin, i, j):
        def change(cell):
            for nets in used(cell, pin):
                if nets[i] != nets[j]:
                    nets[i], nets[j] = nets[j], nets[i]
                    return cell
        change.__name__ = f"swap {pin}[{i}] {pin}[{j}]"
        return change

    def always(cell):
        for nets in used(cell, "EN"):
            if nets != ["1"]:
                nets[:] = ["1"]
                return cell

    def mode(cell):
        for p in "AB":
            if int(cell["parameters"]["USED_" + p], 2) and cell["parameters"]["MODE_" + p] == "READ_FIRST":
                cell["parameters"]["MODE_" + p] = "WRITE_FIRST"
                return cell

    def contents(cell):
        text = cell["parameters"]["CONTENTS"]
        cell["parameters"]["CONTENTS"] = text[:-100] + str(1 - int(text[-100])) + text[-99:]
        return cell

    second = next(net for net, line in design.clocks.outputs.items()
                  if net not in [c["connections"]["CLKA"][0] for c in design.module["cells"].values()
                                 if c["type"] == blocks.MEMORY])
    for change in (swap("ADDR", 6, 7), swap("DI", 0, 1), swap("DO", 2, 3), swap("WE", 0, 1), always, mode, contents):
        variant(blocks.MEMORY, change)
    for change in (swap("A", 0, 1), swap("B", 3, 17), swap("P", 0, 35)):
        variant(blocks.PRODUCT, change)

    def clock(cell):
        for p in "AB":
            cell["connections"]["CLK" + p] = [second]
        return cell

    variant(blocks.MEMORY, clock)
    return (f"planted: {len(bits)} setting and switch bits, {len(full)*(len(spots)+1) + 2} changed contents and "
            f"{count} images of other netlists, all rejected")


def scale(job):
    """Large and tangled designs on the largest device, and nearly full small devices."""
    tools, part, kind, n = job
    rams, products, n = (*n, 2) if kind == "blocks" else (0, 0, n)
    text = {
        "blocks": f"module s(input clk, we, input [7:0] d, output [7:0] q); reg [8:0] c = 0; genvar i; "
                  f"always @(posedge clk) c <= c + 1; wire [35:0] w [0:{rams}]; assign w[0] = {{4{{d, 1'b1}}}}; "
                  f"for (i = 0; i < {rams}; i = i + 1) begin : r reg [35:0] m [0:511]; reg [35:0] o = 0; "
                  "initial $readmemh(\"m.hex\", m); always @(posedge clk) begin if (we) m[c ^ w[i][8:0]] <= w[i]; "
                  "o <= m[c]; end assign w[i+1] = {o[0], o[35:1]}; end "
                  f"wire signed [17:0] v [0:{products}]; assign v[0] = w[{rams}][17:0]; "
                  f"for (i = 0; i < {products}; i = i + 1) begin : p reg signed [17:0] y = 0; "
                  f"wire signed [35:0] x = v[i] * $signed(w[i % {rams} + 1][35:18]); "
                  "always @(posedge clk) y <= x[26:9]; assign v[i+1] = y; end "
                  f"assign q = v[{products}][7:0] ^ v[{products}][15:8]; endmodule",
        "shift": f"module s(input clk, d, output q); reg [{n-1}:0] r = 0; always @(posedge clk) r <= {{r, d}}; "
                 f"assign q = r[{n-1}]; endmodule",
        "adders": f"module s(input clk, rst, input [7:0] d, output [7:0] q); reg [31:0] a [0:{n-1}]; integer i; "
                  f"always @(posedge clk) if (rst) for (i = 0; i < {n}; i = i + 1) a[i] <= 0; else begin "
                  f"a[0] <= a[{n-1}] + d; for (i = 1; i < {n}; i = i + 1) "
                  f"a[i] <= a[i] + {{a[i-1][15:0], a[i-1][31:16]}}; end assign q = a[{n-1}][31:24]; endmodule",
        "tangle": f"module s(input clk, rst, en, input [7:0] d, output [7:0] q); reg [{n-1}:0] r; integer i; "
                  f"always @(posedge clk) if (rst) r <= 0; else if (en) for (i = 0; i < {n}; i = i + 1) r[i] <= "
                  f"r[(i+1)%{n}] ^ (r[(i*7+3)%{n}] & r[(i*13+5)%{n}]) ^ d[i%8]; assign q = r[7:0] ^ r[{n-1}:{n-8}]; "
                  "endmodule"}[kind]
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        (temp / "s.v").write_text(text + "\n")
        (temp / "m.hex").write_text("\n".join(f"{j*j*7919 % 2**36:x}" for j in range(512)) + "\n")
        start = time.perf_counter()
        design, _, tiles = build(tools, temp, temp / "s.v", "s", part)
        readback(design, tiles, part)
        seconds = time.perf_counter() - start
    need(len(design.items) > 3500 or len(design.blocks) == rams + products > 0, "scale coverage")
    return (f"scale {part} {kind}: {len(design.items)} cells, {len(design.blocks)} blocks, "
            f"{len(design.slices)} slices, {design.switches} switches, {seconds:.1f} s")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yosys", required=True)
    ap.add_argument("--iverilog", default="iverilog")
    ap.add_argument("--vvp", default="vvp")
    ap.add_argument("--database", type=Path, help="spartan6.txt: reproduce the tables, ask the older decoder")
    ap.add_argument("--vendor", type=Path, help="folder with the images of references.csv")
    ap.add_argument("--silinx", type=Path, help="folder with PART/out/design.bit of the older route")
    ap.add_argument("--silinx-tables", type=Path, help="folder with xc6slx*-hard.json of Silinx (bitdb/s6)")
    ap.add_argument("--every-bit", action="store_true", help="flip every setting bit of two images")
    ap.add_argument("--scale", action="store_true", help="large and dense designs")
    ap.add_argument("--sweep", action="store_true", help="every pair of the catalog")
    ap.add_argument("--all-clocks", action="store_true", help="with --sweep, route every clock pad")
    ap.add_argument("--csv", type=Path, help="with --sweep, write the results")
    ap.add_argument("--jobs", type=int, default=4)
    tools = ap.parse_args()
    need(tools.sweep or not (tools.csv or tools.all_clocks), "--csv and --all-clocks need --sweep")
    start, rows = time.perf_counter(), []
    with (EX / "clocks.csv").open() as f:
        clocks = {r["part"]: r["pins"] for r in csv.DictReader(f)}
    with ProcessPoolExecutor(tools.jobs) as pool:
        jobs = [pool.submit(damage, tools), pool.submit(codec, tools), pool.submit(arguments, tools)]
        jobs += [pool.submit(refusal, (tools, bad)) for bad in BAD]
        jobs += [pool.submit(planted, tools), pool.submit(overflow, tools)]
        jobs += [pool.submit(multipliers, (tools, part)) for part in PRODUCT_PARTS]
        rams = [pool.submit(memory, (tools, case)) for case in MEMORIES]
        samples = [pool.submit(sample, (tools, part, top)) for part, top in SAMPLE]
        if tools.scale:
            for size in (("XC6SLX150T-FGG900", "shift", 5900), ("XC6SLX150T-FGG900", "adders", 80),
                         ("XC6SLX150T-FGG900", "tangle", 2900), ("XC6SLX4L-CSG225", "tangle", 2200),
                         ("XC6SLX9L-TQG144", "tangle", 1900), ("XC6SLX9-TQG144", "blocks", (32, 16)),
                         ("XC6SLX25T-CSG324", "blocks", (52, 38)), ("XC6SLX150T-FGG676", "blocks", (160, 100))):
                jobs.append(pool.submit(scale, (tools, *size)))
        if tools.vendor:
            with (EX / "references.csv").open() as f:
                jobs += [pool.submit(published, (tools.vendor / r["file"], r)) for r in csv.DictReader(f)]
        if tools.silinx:
            images = sorted(tools.silinx.glob("X?6SLX*/out/design.bit"))
            need(images, "no images of the older route")
            older = [pool.submit(published, (path, None)) for path in images]
        if tools.silinx_tables:
            jobs += [pool.submit(measured, path) for path in sorted(tools.silinx_tables.glob("xc6slx*-hard.json"))]
        for job in jobs:
            print(job.result(), flush=True)
        seen = set()
        for job in rams:
            part, kind, count, cells, found = job.result()
            seen |= found
            print(f"{part} memories, {kind}: {count} block RAMs, {cells} cells, simulation equal", flush=True)
        pairs = {pair for pair, _, _ in seen}
        need(pairs >= {(w, 0) for w in blocks.WIDTHS} | {(w, w) for w in blocks.WIDTHS} | {(1, 36), (9, 36), (18, 36)}
             and {(mode, clocks) for _, modes, clocks in seen for mode in modes} ==
             {("READ_FIRST", 1), ("WRITE_FIRST", 1), ("WRITE_FIRST", 2)}, "memory coverage")
        if tools.silinx:
            for path, job in zip(images, older):
                print(path.parts[-3], job.result().split(": ", 1)[1], flush=True)
        for job in samples:
            part, top, cells, switches, note = job.result()
            print(f"{part} {top}: {cells} cells, {switches} switches, simulation equal. {note}", flush=True)
        if tools.sweep:
            names = [r["part"] for r in catalog()]
            need(set(clocks) == set(names), "clock list coverage")
            for row, seconds in pool.map(pair, [(tools, part, clocks[part]) for part in names]
                                         + [(tools, entry, None) for entry in EXAMPLES]):
                print(*row[:5], row[-1][:16], f"{seconds:.1f} s", flush=True)
                rows.append(row)
    if tools.csv:
        with tools.csv.open("w", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(["part", "design", "pins", "cells", "muxes", "bytes", "sha256"])
            writer.writerows(rows)
    elif rows:
        with (EX / "sweep.csv").open() as f:
            need(list(csv.reader(f))[1:] == [list(map(str, r)) for r in rows], "sweep changed")
    print(f"Spartan-6 tests passed, "
          f"{len(samples) + len(rams) + len(PRODUCT_PARTS) + 2 + len(rows)} images simulated, "
          f"{time.perf_counter()-start:.0f} s")


if __name__ == "__main__":
    main()
