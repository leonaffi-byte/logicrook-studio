#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""XC4VLX25 readback, published images, corruptions and simulation."""
import argparse
import csv
import hashlib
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
import open_virtex4
from open_virtex4 import DB, MUX, Design, field, readback
from open_virtex4_codec import PART, LIMIT, decode, encode, need
from open_virtex5 import pins, synthesize
from test_open_virtex5 import BENCH, WIDE, extended, scale, multi_source, references, packages, reject, simulate

EX = ROOT / "results/open-virtex4"
VENDOR = {
    "xc4vlx25.debug.bit": "e4081f0e91a80d10eef182cad91588ff89d4afe59e7d83713449a211a5dd41d1",
    "ml401_caches_synplify.bit": "f838ae4361badbba120f027d3f446dbc5058735fcdede906d36b2ea5aa9392c0",
}


# Measured south CLKPAD, BUFGCTRL0, GCLK and west HCLK_ROW[3], including terminations.
ML401_CLOCK = {(35, 35): 0x444e4, (35, 41): (3 << 110) | (1 << 99),
               (35, 45): (3 << 88) | 0x280, (35, 46): (15 << 86) | (1 << 7),
               (35, 0): 1 << 79, (35, 95): 1 << 79, (35, 99): 1 << 12,
               (35, 55): 0xf9832 << 120, (0, 99): 7 << 204}


def vendor(folder):
    for name, digest in VENDOR.items():
        path = folder / name
        need(path.stat().st_size <= LIMIT, "oversized vendor image")
        raw = path.read_bytes()
        need(hashlib.sha256(raw).hexdigest() == digest, "unexpected vendor input")
        tiles = decode(raw, debug="debug" in name)
        if "debug" in name:
            need(tiles == {}, "nonzero defaults")
            continue
        need(all(tiles[k] & v == v for k, v in ML401_CLOCK.items()), "ML401 clock")
        need(tiles[13, 99] >> 300 & 1, "missing HCLK[3]")
        count = outputs = 0
        # Observed direct OLOGIC bypass, clock pad and synchronous register.
        for xy, bel, key, expected in (
            ((34, 64), "io.OLOGIC[0]", "V4_MUX_O", "D1"),
            ((34, 64), "io.OLOGIC[0]", "V4_MUX_T", "T1"),
            ((34, 64), "io.OLOGIC[0]", "D1", 0),
            ((34, 64), "io.OLOGIC[0]", "T1", 1),
            ((34, 64), "io.OLOGIC[0]", "INIT_LOADCNT", 0),
            ((17, 26), "io.IOB[1]", "IBUF_MODE", "CMOS"),
            ((17, 26), "io.ILOGIC[1]", "FFI_ENABLE", 1),
            ((13, 55), "clb.SLICE[0]", "FF_SR_SYNC", 1),
            ((13, 55), "clb.SLICE[0]", "FFX_INIT", 0),
            ((13, 55), "clb.SLICE[0]", "FFX_SRVAL", 0),
        ):
            bits, opts = DB["bel"][bel][1][key]
            need(field(tiles[xy], bits) == opts.get(expected, expected), f"ML401 {key}")
        for (x, y), v in tiles.items():
            if x >= 35 or y >= 96:
                continue
            for bits, opts in MUX.values():
                code = field(v, bits)
                need(code in opts.values(), "unknown mux code")
                count += bool(code)
            if x in (0, 34):
                for i in range(2):
                    fields = DB["bel"][f"io.IOB[{i}]"][1]
                    values = [field(v, fields[a][0]) for a in
                              ("OUTPUT_ENABLE", "V4_PDRIVE", "V4_NDRIVE", "V4_PSLEW", "V4_NSLEW")]
                    outputs += values == [3, 10, 6, 0, 2]
        need(count == 84366 and outputs == 10, "ML401 decode")
        print(count, "active INT muxes,", outputs, "matching output profiles, byte-exact packets and ECC")


def flips(design, tiles, every):
    checks = set()
    for (xy, _, _), (bits, _) in design.settings.items():
        checks.update((xy, ~b if b < 0 else b) for b in bits)
    for xy, v in design.fixed.items():
        checks.update((xy, j) for j in range(v.bit_length()) if v >> j & 1)
    for xy, v in tiles.items():
        if xy[0] < 35 and xy[1] < 96:
            for bits, _ in MUX.values():
                if field(v, bits):
                    checks.update((xy, b) for b in bits)
    selected = sorted(checks)
    if not every:
        selected = random.Random(4).sample(selected, 64)
    for i, (xy, b) in enumerate(selected):
        changed = tiles.copy()
        changed[xy] = changed.get(xy, 0) ^ (1 << b)
        if not changed[xy]:
            del changed[xy]
        if i < 3:
            changed = decode(encode(changed, "top"), "top")
        reject(readback, design, changed)
    print(len(selected), "single-bit changes rejected out of", len(checks))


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
        vendor_blocks(args.block_vendor, 4, open_virtex4)
    need(not args.all_clocks or args.sweep, "--all-clocks requires --sweep")
    if args.vendor:
        vendor(args.vendor)
        if args.sweep:
            import open_virtex4_codec
            references(args.vendor, 4, open_virtex4_codec)
    rows = []
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        if args.blocks:
            wide_product(args, folder, 4, open_virtex4)
            block_refusals(args, folder, 4, open_virtex4)
        if args.capacity:
            capacity_case(args, folder, 4, open_virtex4)
        ram_cases(args, folder, 4, open_virtex4, args.blocks)
        product_cases(args, folder, 4, open_virtex4)
        for case, pcf, bench in (("top", "xc4vlx25-ff668.pcf", BENCH), ("wide", "wide.pcf", WIDE)):
            source = EX / "top.v" if case == "top" else ROOT / "results/open-virtex5/wide.v"
            args.source, args.top = [source], "top"
            start = time.perf_counter()
            module = synthesize(args, folder, "xc4v")
            mapping = pins((EX / pcf).read_text(), DB, PART)
            design = Design(module, mapping)
            raw = encode(design.build(), "top")
            tiles = decode(raw, "top")
            model = readback(Design(module, mapping), tiles)
            elapsed = time.perf_counter() - start
            simulate(args, folder, source, model, bench)
            digest = hashlib.sha256(raw).hexdigest()
            print(case, digest, len(design.items), "cells", design.switches, "muxes", round(elapsed, 3), "s")
            rows.append([PART, case, len(mapping), len(design.items), design.switches, len(raw), digest])
            if case == "top":
                need({k: z for k, z in design.fixed.items() if k[0] in (0, 35)} == ML401_CLOCK,
                     "clock rule differs from ML401")
                if args.sweep:
                    packages(args, folder, 4, module, open_virtex4, rows)
                flips(design, tiles, args.every_bit)
                reject(Design, module, {**mapping, "clk": "K21"})
                reject(Design, module, {})
                reject(decode, bytes(LIMIT+1))
                reject(decode, raw[:-1], "top")
                for pos in (0, 140, 5200, 120000, len(raw)-112, len(raw)-1):
                    bad = bytearray(raw)
                    bad[pos] ^= 1
                    reject(decode, bad, "top")
            else:
                need({"LUT4", "FDPE", "FDCE", "FDSE", "FDRE", "OBUFT"} <= {k for k, _, _ in design.items},
                     "missing primitive coverage")
        multi_source(args, folder, 4, open_virtex4)
        extended(args, folder, 4, open_virtex4)
        if args.scale:
            scale(args, folder, 4, open_virtex4)
        out = folder / "bad"
        result = subprocess.run([sys.executable, ROOT / "scripts/open_virtex4.py", "--device", PART,
                                 "--source", EX / "top.v", "--pcf", EX / "wide.pcf", "--top", "top",
                                 "--yosys", args.yosys, "--out", out], capture_output=True, text=True, timeout=120)
        need(result.returncode == 1 and "PCF must cover" in result.stderr and not out.exists(), result.stderr)
    if args.sweep:
        with (ROOT / "lib/open_virtex4.tsv").open() as f:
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
    print("Virtex-4 tests passed,", 5010 + (2001*len(DB["packages"]) if args.sweep else 0), "original simulation comparisons plus block tests")


if __name__ == "__main__":
    main()
