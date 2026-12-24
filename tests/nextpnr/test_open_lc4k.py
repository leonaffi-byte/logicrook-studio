#!/usr/bin/env python3
"""Exercise all ispMACH packages, registered feedback and enable readback."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import open_lc4k as lc
import setup_lc4k

EX = ROOT / "results/open-lc4k"


def constraints(table):
    pads = table["pads"]
    clk = next(p for p, k in pads.items() if k == "clk")
    ios = [p for p, k in pads.items() if k == "io"]
    return "".join(f"set_io {name} {p}\n" for name, p in
                   zip(["clk", "q", "a", "b", "en", "y"], [clk] + ios[:5]))


def sweep(args):
    setup_lc4k.check(args.toolchain)
    tables = json.loads((args.toolchain / "pads.json").read_bytes())
    parts = lc.parts()
    assert len(parts) == 404 and len(set(parts.values())) == len(tables) == 27

    primary = {key: next(p for p, k in parts.items() if k == key) for key in tables}

    def build(item):
        part, key = item
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pcf = root / "pins.pcf"
            pcf.write_text(constraints(tables[key]), encoding="ascii")
            out = root / "build"
            r = lc.build(SimpleNamespace(device=part, toolchain=args.toolchain, source=[EX / "top.v"],
                                         top="top", pcf=pcf, out=out, yosys=args.yosys))
            raw = (out / "design.jed").read_bytes()
            assert r["part"] == part and r["registers"] == 2 and r["buried_registers"] == 1
            assert r["combinations"] == 64 and r["sha256"] == hashlib.sha256(raw).hexdigest()
            if primary[key] == part:
                bus = lc.build(SimpleNamespace(device=part, toolchain=args.toolchain, source=[EX / "bus.v"],
                                               top="top", pcf=pcf, out=root / "bus", yosys=args.yosys))
                assert bus["combinations"] == 64 and bus["registers"] == 1
                assert bus["buried_registers"] == 0
            return part, key, r["fuses"], r["combinations"], r["sha256"]

    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(build, parts.items()))
    assert len({r[-1] for r in rows}) == len(tables)
    with tempfile.TemporaryDirectory() as tmp:
        r = lc.build(SimpleNamespace(device="LC4064V-5TN100C", toolchain=args.toolchain,
                                    source=[EX / "wide.v"], top="top", pcf=EX / "wide.pcf",
                                    out=Path(tmp) / "wide", yosys=args.yosys))
        assert r["clocks"] == ["38", "39", "88", "89"] and r["registers"] == 32
        assert r["truth_tables"] == 32 and r["combinations"] == 72
    with args.sweep.open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["part", "layout", "fuses", "combinations", "sha256"])
        writer.writerows(rows)
    print(f"{len(rows)} images plus {len(tables)} bidirectional builds passed")


class Tests(unittest.TestCase):
    def setUp(self):
        self.layout = lc.Layout({"fuses": 8, "pads": {"2": "clk", "A1": "io", "B3": "io", "C4": "io"}})
        self.layout.clock = 1
        self.layout.hidden.add(3)

    def test_order_codes(self):
        parts = lc.parts()
        self.assertEqual((len(parts), len(set(parts.values()))), (404, 27))
        self.assertEqual(parts["LC4032V-5TN44C"], "LC4032x_TQFP44")
        self.assertNotIn("LC4032V", parts)
        self.assertNotIn("LC4064ZE-1TN48C", parts)

    def test_pins(self):
        self.assertEqual(self.layout.pins("set_io s[0] b3"), {"s[0]": 3})
        for bad in ("set_io s 1", "set_io s C4\nset_io t c4", "set_io s C4\nset_io s B3"):
            with self.assertRaises(ValueError):
                self.layout.pins(bad)

    def test_partitioning(self):
        # Twenty-four independent pad inputs, one output per input. Each
        # output uses a different pad for its tri-state enable.
        module = {"ports": {"d": dict(direction="input", bits=list(range(2, 26))),
                            "y": dict(direction="output", bits=list(range(26, 50)))},
                  "cells": {str(i): dict(type="$_TBUF_", connections=dict(
                      A=[2+i], E=[2+(i+1)%24], Y=[26+i])) for i in range(24)}}
        pins = {f"{bus}[{i}]": i+off for bus, off in (("d", 1), ("y", 25)) for i in range(24)}
        layout = lc.Layout({"fuses": 8, "pads": {str(i): "io" for i in range(1, 49)}})
        groups = lc.gal.mapped(module, pins, layout, {}, grouped=True)
        text = "\n".join(f"pad {i+25} - from_orm_active_high [ +p{1+(i+1)%24} ] positive [ +p{i+1} ]"
                         for i in range(24))
        self.assertEqual(len(groups), 24)
        lc.verify_groups(text, layout, groups)
        for bad in (text.replace("+p2 ]", "+p1 ]", 1), text + "\n" + text,
                    text.split("\n", 1)[1], text.replace("pad 25", "pad 22")):
            with self.assertRaises(ValueError):
                lc.verify_groups(bad, layout, groups)
        with self.assertRaises(ValueError):
            layout.assign_clocks({2: (1, True)})

    def test_readback(self):
        text = "pad B3 2 input_only positive [ +pA1 ]\npad C4 - from_orm_active_high [ -pA1 ] positive [ +qB3 ]"
        args = self.layout, {3: 10, 4: 12}, {3}, {2: 10, 3: 12}, 15, {4: 5}
        lc.verify(text, *args)
        for a, b in [("input_only", "output_only"), ("2 ", "- "), ("-p", "+p"), ("+q", "-q"),
                     ("+q", "+p"), ("positive", "negative")]:
            with self.assertRaises(ValueError):
                lc.verify(text.replace(a, b), *args)

    def test_checksums(self):
        raw = b"\x02LC4032x_TQFP44 *\nQP44*\nQF8*\nG0*\nF0*\nL0\n10000000\n*\nC0001*\n\x03"
        image = raw + f"{sum(raw):04X}".encode()
        lc.check_jed(image, "LC4032x_TQFP44", 8)
        corrupt = raw.replace(b"10000000", b"01000000")
        with self.assertRaises(ValueError):
            lc.check_jed(corrupt + f"{sum(corrupt):04X}".encode(), "LC4032x_TQFP44", 8)
        with self.assertRaises(ValueError):
            lc.check_jed(raw + b"0000", "LC4032x_TQFP44", 8)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--yosys", default="yosys")
    p.add_argument("--toolchain", type=Path)
    p.add_argument("--sweep", type=Path)
    args, rest = p.parse_known_args()
    if not unittest.main(argv=[sys.argv[0], *rest], exit=False).result.wasSuccessful():
        sys.exit(1)
    if args.sweep:
        sweep(args)
