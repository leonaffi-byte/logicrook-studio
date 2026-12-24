#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Virtex-7 RTL, readback, simulation, package sweep and independent evidence."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import hashlib
import json
from pathlib import Path
import random
import re
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
EX = ROOT / "results/open-virtex7"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_open_virtex5 import block_refusals, capacity_case, product_cases, ram_cases, wide_product
import open_virtex7
from open_virtex7 import Design, PART, DB, MUX, pins, synthesize, readback, io_kind
from open_virtex7_codec import (RAMMODE, SYNC, crc, decode, decode_openxc7, encode, encode_frames, decode_frames,
                                frame_crc, need, word_count, layout)
from open_virtex7_check import attribute
from open_virtex7_route import origin
from open_virtex6_route import field, write


def reject(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError(f"accepted invalid input in {fn.__name__}")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def evidence(folder, name):
    with (EX / "sources.csv").open() as f:
        row, = [r for r in csv.DictReader(f) if r["file"] == name]
    raw = (folder / name).read_bytes()
    need(digest(raw) == row["sha256"], f"unexpected revision of {name}")
    return raw


def vendor_blocks(folder):
    from open_virtex5_blocks import contents, attribute as setting
    program = evidence(folder, "clock_control_program.vhd").decode("latin1")
    body = program.split("kcpsm6_rom: RAMB36E1")[1].split("port map")[0]
    init = dict(re.findall(r'INIT_([0-9A-F]{2}) => X"([0-9A-F]{64})"', body))
    expected = sum(int(init[f"{i:02X}"], 16) << (256*i) for i in range(128))
    tiles = decode(evidence(folder, "vc709_10g_interface.bit"))
    xy = 31, 185
    need(contents(DB["chips"]["XC7VX690T"], DB["ram"], xy, tiles) == expected, "PicoBlaze program")
    for half in "LU":
        need(setting(DB["ram"], xy, tiles, "EN_PWRGATE_"+half) == "NONE", "PicoBlaze power gating")
    for suffix in ("A_L", "A_U", "B_L", "B_U"):
        for key, value in (("READ_WIDTH", "9"), ("WRITE_WIDTH", "9"), ("WRITE_MODE", "WRITE_FIRST")):
            need(setting(DB["ram"], xy, tiles, key+"_"+suffix) == value, "PicoBlaze RAM mode")
    print("VC709 PicoBlaze RAM, 32768 data bits matched")


def vendor(folder):
    for name, model, dynamic, blocks in (("vc709_10g_interface.bit", "XC7VX690T", 940, 1),
                                         ("reference_nic.bit", "XC7VX690T", 2274, 1),
                                         ("ip_clk.bit", "XC7VX485T", 0, 0)):
        raw = evidence(folder, name)
        tiles = decode(raw, part=model+"-FFG1761")
        chip = DB["chips"][model]
        luts = sum(bool(v & mode) for (x, y), v in tiles.items() if x != "bram" and y < chip["height"]
                   and chip["cols"][x] == "clblm" for mode in RAMMODE)
        need((luts, sum(x == "bram" for x, _ in tiles)) == (dynamic, blocks), "memory coverage")
        print(name, "byte-exact,", luts, "memory LUTs,", blocks, "filled RAM columns")
        if name == "reference_nic.bit":
            for y in (251, 256, 401, 407, 102, 75):
                n = int(y%2 == 0)
                need(attribute(tiles, (117, y), f"io_hp_pair.ILOGIC[{n}]", "ZINV_D"), "right-bank input")
    # ip_clk.xdc and BOND30. AV40 is reset. LED[0:7] are AM39, AN39, AR37,
    # AT37, AR35, AP41, AP42, AU39. AR35 is the north singleton of bank 13.
    need(attribute(tiles, (32, 124), "io_hp_pair.IOB[1]", "IBUF_MODE") == "CMOS", "AV40")
    need(attribute(tiles, (32, 124), "io_hp_pair.ILOGIC[1]", "ZINV_D"), "AV40 polarity")
    for i, y in enumerate((138, 137, 140, 139, 49, 134, 133, 128)):
        n = int(y%2 == 0)
        site = io_kind(chip, 32, y)
        bel = f"{site}.IOB[{n}]"
        for key, value in (("PULL", "NONE"), ("OUTPUT_ENABLE", 3), ("V7_PDRIVE", 44),
                           ("V7_NDRIVE", 40), ("V6_PSLEW", 0), ("V6_NSLEW", 0)):
            need(attribute(tiles, (32, y), bel, key) == value, f"LED{i} {key}")
        bel = f"{site}.OLOGIC[{n}]"
        for key, value in (("V5_MUX_O", "D1"), ("V5_MUX_T", "T1"), ("RANK3_USED", 0), ("T1", 1)):
            need(attribute(tiles, (32, y), bel, key) == value, f"LED{i} {key}")
        node = 32, y, DB["bel"][bel][0]["D1"]
        x, row, wire = walk(tiles, node)
        sources = [(b, pin) for b in ("clblm.SLICE[0]", "clblm.SLICE[1]") for pin in "ABCD"
                   if DB["bel"][b][0][pin+"Q"] == wire]
        (bel, pin), = sources
        need(chip["cols"][x] == "clblm", "expected CLBLM")
        for key in ("FF"+pin+"_INIT", "FF"+pin+"_SRVAL"):
            need(attribute(tiles, (x, row), bel, key) == (i == 0), "LED reset pattern")
        need(not attribute(tiles, (x, row), bel, "FF_SR_SYNC"), "asynchronous reset")
    print("Traced eight VC707 LED outputs to registers and checked the one-hot reset pattern")


def walk(tiles, node):
    seen = set()
    while node[2] in MUX:
        need(node not in seen, "reference route loop")
        seen.add(node)
        x, row, w = node
        bits, choices = MUX[w]
        code = field(tiles.get((x, row), 0), bits)
        src, = [k for k, v in choices.items() if v == code]
        node = origin(x, row, src)
    return node


def openxc7(path):
    """A specific CRC-free xc7frames2bit reference. Require the known payload hash."""
    raw = path.read_bytes()
    payload = raw[raw.index(SYNC):]
    need(digest(payload) == "9c450c9ca26cef086959fb70f7552cc68b0802a8fd4aeb89d03e18fb732c4379",
         "unexpected OpenXC7 payload")
    tiles = decode_openxc7(raw)
    need(sum(v.bit_count() for v in tiles.values()) == 88, "OpenXC7 bit count")
    bel = "clblm.SLICE[0]"
    sources = [walk(tiles, (31, 25, DB["bel"][bel][0][f"C{i}"])) for i in range(1, 7)]
    tie = (31, 25, "TIE_1")
    need(sources == [(32, 24, "OUT[18]"), tie, tie, tie, (32, 26, "OUT[18]"), tie], "OpenXC7 inputs")
    need(walk(tiles, (32, 48, "IMUX_IMUX[34]")) == (31, 25, "OUT[14]"), "OpenXC7 output")
    lut = attribute(tiles, (31, 25), bel, "C6LUT")
    for i in range(64):
        need(lut >> i & 1 == (i ^ i >> 4) & 1, "OpenXC7 XOR")
    print("OpenXC7 XOR, 88 configuration bits and all three routes verified")


def xray(folder):
    """Check absolute bit locations in the pinned OpenXC7 database."""
    checked = 0

    def table(name):
        records = {}
        for line in evidence(folder, "segbits_" + name + ".db").decode().splitlines():
            key, *bits = line.split()
            records[key.split(".", 1)[1]] = {tuple(map(int, s.split("_"))) for s in bits if not s.startswith("!")}
        return records

    def compare(actual, expected, label):
        nonlocal checked
        need(actual == expected, f"{label}: {actual} != {expected}")
        checked += 1

    def encoding(info, key):
        bits, choices = info
        val = choices[key] if choices else key
        return {divmod(~b if b < 0 else b, 64) for j, b in enumerate(reversed(bits))
                if (val >> j & 1) ^ (b < 0)}

    for side in "lr":
        for kind in ("clblm", "clbll"):
            seg = table(kind+"_"+side)
            for n in (0, 1):
                prefix = ("SLICEM" if kind == "clblm" and not n else "SLICEL") + f"_X{n}."
                attrs = DB["bel"][f"{kind}.SLICE[{n}]"][1]
                for letter in "ABCD":
                    for j, b in enumerate(reversed(attrs[letter+"6LUT"][0])):
                        key = prefix + f"{letter}LUT.INIT[{j:02}]"
                        compare({divmod(b, 64)}, seg[key], key)
                for name, val, suffix in (("CLK", 1, "CLKINV"), ("FF_SR_SYNC", 1, "FFSYNC"),
                                          ("FF_CE_ENABLE", 1, "CEUSEDMUX"), ("FF_SR_ENABLE", 1, "SRUSEDMUX"),
                                          ("FFA_INIT", 0, "AFF.ZINI"), ("FFA_SRVAL", 0, "AFF.ZRST"),
                                          ("MUX_FFA", "AX", "AFFMUX.AX"), ("MUX_COUT", "F7", "COUTMUX.F7"),
                                          ("MUX_BOUT", "F8", "BOUTMUX.F8"), ("CYINIT", "CIN", "PRECYINIT.CIN")):
                    compare(encoding(attrs[name], val), seg[prefix+suffix], prefix+suffix)
        seg = table("int_"+side)
        for i in range(48):
            for source, code in MUX[f"IMUX_IMUX[{i}]"][1].items():
                m = re.fullmatch(r"DBL_([NSEW]{2})2\[(\d+)\]", source)
                if m:
                    key = ("IMUX_L" if side == "l" else "IMUX") + f"{i}.{m[1]}2END{m[2]}"
                    if key in seg:
                        compare(encoding(MUX[f"IMUX_IMUX[{i}]"], source), seg[key], key)
        for i in (0, 1):
            key = f"CLK_L1.GCLK_L_B{i}" if side == "l" else f"CLK1.GCLK_B{i}_EAST"
            compare(encoding(MUX["IMUX_CLK[1]"], f"LCLK[{i}]"), seg[key], key)
        io, logic = table(side+"iob18"), table(side+"ioi")
        for n in (0, 1):
            attr = DB["bel"][f"io_hp_pair.IOB[{n}]"][1]
            ol = DB["bel"][f"io_hp_pair.OLOGIC[{n}]"][1]
            for name, val, key, f in (("PULL", "NONE", "PULLTYPE.NONE", io),
                                      ("IBUF_MODE", "CMOS", "LVCMOS12_LVCMOS15_LVCMOS18.IN", io),
                                      ("RANK3_USED", 0, "OQUSED", logic), ("V5_MUX_O", "D1", "OMUX.D1", logic),
                                      ("T1", 0, "ZINV_T1", logic)):
                prefix = "IOB" if f is io else "OLOGIC"
                expected = f[f"{prefix}_Y{1-n}.{key}"]
                bits = encoding((attr if f is io else ol)[name], val)
                compare({(m, b+64*n) for m, b in bits}, expected, key)
    buf, row, leaf, repeat = map(table, ("clk_bufg_bot_r", "clk_hrow_bot_r", "hclk_r", "clk_bufg_rebuf"))
    for i, slot in enumerate(DB["clocks"]):
        prefix = f"BUFGCTRL.BUFGCTRL_X0Y{i}."
        expected = set().union(*(buf[prefix+k] for k in ("IN_USE", "ZINV_S0", "ZINV_CE0", "IS_IGNORE1_INVERTED")))
        expected |= buf[f"CLK_BUFG_BUFGCTRL{i}_I0.CLK_BUFG_IMUX{24+i}_0"]
        expected |= buf[f"CLK_BUFG_CK_GCLK{i}.CLK_BUFG_BUFGCTRL{i}_O"]
        compare({divmod(b, 64) for off, b in slot["inputs"]}, expected, "BUFG")
        for n, side in enumerate("WE"):
            prefix = f"BUFHCE.BUFHCE_X{n}Y{i}."
            mux = f"CLK_HROW_CK_MUX_OUT_{'LR'[n]}{i}.CLK_HROW_R_CK_GCLK{i}"
            expected = row[prefix+"IN_USE"] | row[prefix+"ZINV_CE"] | row[mux] | row[f"CLK_HROW_R_CK_GCLK{i}_ACTIVE"]
            actual = {(b//32, 256+b%32) if off == -1 else (b//64, off*64+b%64) for off, b in slot["rows"][side]}
            compare(actual, expected, "HROW")
        for side, name, enable in (("S", "BOT", "ABOVE"), ("N", "TOP", "BELOW")):
            expected = leaf[f"ENABLE_BUFFER.HCLK_CK_BUFHCLK{i}"] | leaf[f"HCLK_LEAF_CLK_B_{name}{i}.HCLK_CK_BUFHCLK{i}"]
            compare({divmod(b, 32) for off, b in slot["leaves"][side] if off == 1}, expected, "HCLK")
            compare({divmod(slot["repeat"]["enable"+side][1], 64)}, repeat[f"GCLK{i}_ENABLE_{enable}"], "REBUF")
    print(checked, "Project X-Ray comparisons")


def hr_xray(folder):
    """Check both IOB33 halves against the shared 7-series Artix database."""
    def table(name):
        result = {}
        for line in evidence(folder, f"segbits_{name}.db").decode().splitlines():
            name, *tokens = line.split()
            result[name] = {tuple(map(int, b.split("_"))) for b in tokens if not b.startswith("!")}
        return result

    io, logic, hclk = map(table, ("liob33", "lioi3", "hclk_ioi3"))
    bits, value = DB["bias"]
    need({divmod(b, 32) for i, b in enumerate(reversed(bits)) if value >> i & 1} ==
         hclk["HCLK_IOI3.STEPDOWN"], "bank driver bias")
    for n in (0, 1):
        prefix = f"LIOB33.IOB_Y{1-n}."

        def expect(fields, target, kind="IOB"):
            v = {}
            for key, val in fields.items():
                bits, enum = DB["bel"][f"io_hr_pair.{kind}[{n}]"][1][key]
                write(v, 0, bits, enum[val] if enum else val)
            actual = {(b//64, b%64+64*n) for b in range(v.get(0, 0).bit_length()) if v[0] >> b & 1}
            need(actual == target, f"HR {n} {fields}: {actual} != {target}")

        expect({"ZINV_D": 1}, logic[f"LIOI3.ILOGIC_Y{1-n}.ZINV_D"], "ILOGIC")
        expect({"LOW_VOLTAGE": 1}, io[prefix+"LVCMOS12_LVCMOS15_LVCMOS18_SSTL135_SSTL15.STEPDOWN"])
        expect({"IBUF_MODE": "CMOS"}, io[prefix+"LVCMOS12_LVCMOS15_LVCMOS18.IN"])
        expect({"IBUF_MODE": "CMOS_HV"}, io[prefix+"LVCMOS25_LVCMOS33_LVTTL.IN"])
        expect({"PULL": "NONE"}, io[prefix+"PULLTYPE.NONE"])
        for std, tag in (("LVCMOS18", "LVCMOS18.DRIVE.I12_I8"), ("LVCMOS25", "LVCMOS25.DRIVE.I12"),
                         ("LVCMOS33", "LVCMOS33_LVTTL.DRIVE.I12_I16")):
            codes = DB["drive"]["hr"][std]
            expect({"OUTPUT_ENABLE": 3, "HR_PDRIVE": codes["PDRIVE"], "HR_NDRIVE": codes["NDRIVE"],
                    "HR_OUTPUT_MISC": codes["OUTPUT_MISC"]}, io[prefix+tag])
            expect({"HR_PSLEW": codes["PSLEW_SLOW"], "HR_NSLEW": codes["NSLEW_SLOW"]},
                   io[prefix+"LVCMOS12_LVCMOS15_LVCMOS18_LVCMOS25_LVCMOS33_LVTTL_SSTL135_SSTL15.SLEW.SLOW"])
    print("23 HR comparisons, two halves, three voltages and bank bias")


def check_codec():
    data = bytes(404*65) + random.Random(1).randbytes(404) + bytes(404*67)
    need(crc(123, 2, struct.unpack(f">{len(data)//4}I", data)) == frame_crc(123, data), "CRC shortcut")
    for model, chip in DB["chips"].items():
        if model.startswith("XQ"):
            need(chip == DB["chips"]["XC"+model[2:]], "qualified device mismatch")
        fars = [far for x, r, w, far in layout(chip) if x is not None]
        need(len(set(fars)) == len(fars) and fars[0] == 0, "FAR overlap")
    chip = DB["chips"][PART.split("-")[0]]
    x = chip["cols"].index("clblm")
    pos = x, chip["mid"]
    # Dynamic RAM and static LUT contents share frames but only static bits affect ECC.
    ram = DB["bel"]["clblm.SLICE[0]"][1]["ARAMMODE"][0][-1]
    data = encode_frames({pos: (1 << ram) | (1 << (32*64))})
    start = sum(w for col, r, w, far in list(layout())[:x]) + 32
    need(struct.unpack_from(">I", data, start*404+200)[0] == 0, "dynamic LUT ECC")
    data[start*404+1] ^= 1
    reject(decode_frames, data)


def mapping(part, case="top", bank="hp"):
    names = pins((EX / f"{case}.pcf").read_text(), DB, PART)
    if part == PART and bank == "hp":
        return names
    pads = DB["packages"][part]
    chip = DB["chips"][part.split("-")[0]]
    balls = [b for b, (x, y, _) in pads.items()
             if y%50 not in (0, 49) and chip["banks"][f"{x},{y//50}"] == bank]
    balls.sort(key=lambda b: (abs(pads[b][1]-chip["mid"]-25) + abs(pads[b][0]-chip["cols"].index("clk")), b))
    return dict(zip(names, balls))


def simulate(folder, args, case, model):
    (folder / "chip.v").write_text(model, newline="\n")
    (folder / "tb.v").write_text(BENCH[case], newline="\n")
    subprocess.run([args.iverilog, "-g2012", "-s", "tb", "-o", "sim", EX / f"{case}.v", "chip.v", "tb.v"],
                   cwd=folder, check=True, timeout=30)
    subprocess.run([args.vvp, "sim"], cwd=folder, check=True, timeout=30)


def build(args, module, part, case="top", std="LVCMOS18", bank="hp"):
    pinmap = mapping(part, case, bank)
    design = Design(module, pinmap, part, std)
    raw = encode(design.build(), "top", part)
    tiles = decode(raw, "top", part)
    model = readback(Design(module, pinmap, part, std), tiles)
    with tempfile.TemporaryDirectory() as tmp:
        simulate(Path(tmp), args, case, model)
    if part == PART and case == "top":
        corrupt(raw, design, tiles)
    name = case if bank == "hp" else f"{case}-{std}"
    row = [part, name, len(pinmap), len(design.items), design.switches, len(raw), digest(raw)]
    print(*row, flush=True)
    return row


def corrupt(raw, design, tiles):
    reject(decode, raw[:-1], "top")
    reject(decode, raw, "wrong")
    reject(decode, raw, "top", "XC7VX690T-FFG1157")
    start = raw.index(SYNC)
    for index in (0, start, start+len(SYNC)+19*4, start+len(SYNC)+46*4, -524*4+7, -1):
        bad = bytearray(raw)
        bad[index] ^= 1
        reject(decode, bad, "top")
    for xy, value in design.fixed.items():
        while value:
            bit = value & -value
            reject(readback, design, {**tiles, xy: tiles[xy] ^ bit})
            value ^= bit
    for (xy, _, name), (bits, _) in design.settings.items():
        if name in ("V7_PDRIVE", "CLK", "A6LUT", "ZINV_D", "T1", "FFA_INIT", "PULL"):
            for b in bits:
                reject(readback, design, {**tiles, xy: tiles.get(xy, 0) ^ (1 << (b if b >= 0 else ~b))})
    # A valid packet and ECC cannot rescue a disconnected sink.
    x, y, wire = next(iter(design.loads.values()))[0]
    bad = tiles.copy()
    write(bad, (x, y), MUX[wire][0], 0)
    reject(readback, design, decode(encode(bad, "top"), "top"))


def refusals(args, folder, module):
    reject(Design, module, {})
    reject(Design, module, dict(mapping(PART), clk=mapping(PART)["a"]))
    pad = next(ball for ball, (_, y, _) in DB["packages"][PART].items() if y%50 == 0)
    reject(Design, module, dict(mapping(PART), clk=pad))
    reject(Design, module, mapping(PART), PART, "LVCMOS33")
    reject(Design, module, mapping(PART), PART, "LVCMOS25")
    bad = folder / "invalid.v"
    bad.write_text("module top(input a, output q); ODDR u(.D1(a),.Q(q)); endmodule\n", newline="\n")
    pcf = folder / "invalid.pcf"
    pcf.write_text("set_io a AV38\nset_io q AU38\n", newline="\n")
    three = folder / "three.v"
    three.write_text("module top(input a,b,c,d,output reg [2:0] q); "
                     "always @(posedge a) q[0]<=d; always @(posedge b) q[1]<=d; "
                     "always @(posedge c) q[2]<=d; endmodule\n", newline="\n")
    three_pcf = folder / "three.pcf"
    three_pcf.write_text("".join(f"set_io {name} {ball}\n" for name, ball in
                                 zip("a b c d q[0] q[1] q[2]".split(), mapping(PART).values())), newline="\n")
    out = folder / "out"
    for part, source, constraint, std, message in (
            ("XC7VX485T-FFG1761", bad, pcf, "LVCMOS18", "unsupported Virtex-7"),
            ("XC7VX1140T-FLG1926", bad, pcf, "LVCMOS18", "unsupported Virtex-7"),
            (PART, bad, pcf, "LVCMOS18", "ODDR"),
            (PART, three, three_pcf, "LVCMOS18", "at most two global"),
            (PART, EX / "top.v", EX / "top.pcf", "LVCMOS33", "HP pads require")):
        result = subprocess.run([sys.executable, "-I", "-B", ROOT / "scripts/open_virtex7.py", "--device", part,
                                 "--source", source, "--top", "top", "--pcf", constraint, "--iostandard", std,
                                 "--out", out, "--yosys", args.yosys], capture_output=True, text=True, timeout=150)
        need(result.returncode == 1 and message in result.stderr and not out.exists(), result.stderr)
    for text in ("set_io foo A999", "set_io a AV38\nset_io b AV38", "set_io a AV38\nset_io a AU38"):
        reject(pins, text, DB, PART)


def block_packages(args, folder):
    from open_virtex5_blocks import sites
    from test_open_virtex5 import simulate as compare
    source = ROOT / "results/open-virtex5/blocks.v"
    args.source = [source]
    module = synthesize(args, folder)
    labels = pins((EX / "blocks.pcf").read_text())
    with (ROOT / "lib/open_virtex7.tsv").open() as f:
        parts = [r["part"] for r in csv.DictReader(f, delimiter="\t")]
    halves = set()
    for part in parts:
        chip = open_virtex7.placement_chip(part)
        x, y = sites(chip, 7)[0]
        pads = DB["packages"][part]
        bank = "hr" if "585T" in part and "1761" in part else "hp"
        balls = sorted((k for k, (u, v, _) in pads.items()
                        if v%50 not in (0, 49) and chip["banks"][f"{u},{v//50}"] == bank),
                       key=lambda k: abs(x-pads[k][0])+abs(y-pads[k][1]))
        mapping = dict(zip(labels, balls))
        design = Design(module, mapping, part)
        need((design.n_ram, design.n_product) == (1, 1), "block coverage")
        ram, = (b for b in design.blocks.values() if b.label == "BRAM")
        halves.add(ram.xy[1] < chip["mid"])
        raw = encode(design.build(), "top", part)
        model = readback(Design(module, mapping, part), decode(raw, "top", part))
        print(part, bank, "blocks", digest(raw), flush=True)
        compare(args, folder, source, model, """
module tb;
reg clk=0,en=1,we=0;
reg [9:0] addr=0;
reg signed [7:0] a=0,b=0;
wire [15:0] q,z;
integer j;
top ref1(clk,en,we,addr,a,b,q);
chip dut(clk,en,we,addr,a,b,z);
initial for(j=0;j<1024;j=j+1) begin
  addr=j&1; a=$random; b=$random; we=$random;
  #2 clk=1; #2 clk=0;
  if(q!==z) $fatal(1,"product RAM mismatch %d",j);
end
endmodule
""")
    need(halves == {True, False}, "RAM coverage on both sides of the die center")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yosys", default="yosys")
    ap.add_argument("--iverilog", default="iverilog")
    ap.add_argument("--vvp", default="vvp")
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--csv", type=Path)
    ap.add_argument("--jobs", type=int, choices=range(1, 5), default=3)
    ap.add_argument("--vendor", type=Path)
    ap.add_argument("--blocks", action="store_true")
    ap.add_argument("--block-vendor", type=Path)
    ap.add_argument("--xray", type=Path)
    ap.add_argument("--openxc7", type=Path)
    ap.add_argument("--hr-xray", type=Path)
    args = ap.parse_args()
    args.top = "top"
    need(not args.csv or args.sweep, "--csv requires --sweep")
    check_codec()
    if args.block_vendor:
        vendor_blocks(args.block_vendor)
    if args.vendor:
        vendor(args.vendor)
    if args.hr_xray:
        hr_xray(args.hr_xray)
    if args.openxc7:
        openxc7(args.openxc7)
    if args.xray:
        xray(args.xray)
    rows = []
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        if args.blocks:
            wide_product(args, folder, 7, open_virtex7)
            block_refusals(args, folder, 7, open_virtex7)
            capacity_case(args, folder, 7, open_virtex7)
            if args.sweep:
                block_packages(args, folder)
        ram_cases(args, folder, 7, open_virtex7, args.blocks)
        product_cases(args, folder, 7, open_virtex7)
        for case, required in (
                ("top", {"FDCE", "CARRY4", "IOBUF", "BUFG"}),
                ("wide", {"FDRE", "FDSE", "FDCE", "FDPE", "CARRY4", "LUT5", "LUT6", "OBUFT"}),
                ("dual", {"FDPE_1", "FDCE_1", "FDRE_1", "FDSE_1", "FDRE"}),
                ("small", {"INV", "LUT2", "LUT3", "LUT4", "LUT5", "LUT6", "OBUFT"}),
                ("mux", {"MUXF7", "MUXF8"})):
            args.source = [EX / f"{case}.v"]
            args.widemux = case == "mux"
            with tempfile.TemporaryDirectory(dir=folder) as work:
                module = synthesize(args, Path(work))
            need(required <= {c["type"] for c in module["cells"].values()}, f"{case} coverage")
            if case == "wide":
                need(sum(c["type"] == "CARRY4" for c in module["cells"].values()) >= 2, "carry cascade")
            rows.append(build(args, module, PART, case))
            if case == "top":
                refusals(args, folder, module)
                if args.sweep:
                    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
                        tasks = [pool.submit(build, args, module, part) for part in sorted(DB["packages"]) if part != PART]
                        rows.extend(task.result() for task in tasks)
            if case == "small":
                for std in ("LVCMOS18", "LVCMOS25", "LVCMOS33"):
                    rows.append(build(args, module, "XC7V585T-FFG1761", case, std, "hr"))
    if args.sweep:
        with (ROOT / "lib/open_virtex7.tsv").open() as f:
            catalog = {r["part"] for r in csv.DictReader(f, delimiter="\t")}
        need(catalog == {r[0] for r in rows if r[1] == "top"}, "sweep coverage")
    if args.csv:
        with args.csv.open("w", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow("part design pins cells muxes bytes sha256".split())
            writer.writerows(rows)
    elif (EX / "sweep.csv").exists():
        with (EX / "sweep.csv").open() as f:
            saved = list(csv.reader(f))[1:]
        need(all(list(map(str, row)) in saved for row in rows), "sweep changed")
    print("Virtex-7 tests passed,", len(rows), "builds and simulations")


BENCH = {
    "wide": """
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
""",
    "top": """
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
""",
    "dual": """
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
""",
    "mux": """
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
""",
    "small": """
module tb;
  reg [5:0] d;
  wire [6:0] x,y;
  integer i;
  top orig(d,x[5:0],x[6]);
  chip rebuilt(d,y[5:0],y[6]);
  initial for(i=0;i<64;i=i+1) begin
    d=i; #2; if (x !== y) $fatal(1,"LUT or floating output mismatch");
  end
endmodule
""",
}


if __name__ == "__main__":
    main()
