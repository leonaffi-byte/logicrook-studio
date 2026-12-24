#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Check added MachXO2 and MachXO3D orders, pin translations and actual images."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_open_lattice_machxo import FIELDS, ROOT, SOURCE, check_package, rows, run

ORDERS = ROOT / "lib/open_lattice_extra.tsv"
PINS = ROOT / "lib/open_lattice_extra_pins.tsv"
EVIDENCE = ROOT / "results/open-lattice/extra.csv"
SWEEP = EVIDENCE.with_name("extra_pins.csv")


def counter(cli, item):
    direct_he = item["part"].startswith("LAMXO3D-9400HE")
    pins = {"CSBGA132": ("C1", "C3"), "TQFP100": ("1", "2"),
            "FTBGA256": ("B1", "C2"), "QFN72": ("6", "7"),
            "CABGA484": ("D3", "D4"), "CABGA256": ("B1", "C2")}
    return run(cli, item, None if direct_he else PINS, pins[item["package"]])


def refuse(cli):
    for part, first, second in [
            ("LCMXO3D-4300HC-6SG72C", "73", "6"),  # exposed ground
            ("LCMXO3D-4300HC-5SG72I", "6", "6"),
            ("LCMXO3D-4300HC-5FTG256I", "ZZ99", "B1"),
            ("LAMXO3D-9400ZC-2BG484E", "ZZ99", "D3"),
            ("LAMXO2-256HC-6TG100E", "1", "2"),
            ("LAMXO3D-9400HE-6BG484E", "D3", "D4")]:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "test.v").write_text(SOURCE)
            (work / "test.lpf").write_text(f'LOCATE COMP "clk" SITE "{first}";\n'
                                           f'LOCATE COMP "led" SITE "{second}";\n')
            proc = subprocess.run([cli, "build", work / "test.v", work / "test.lpf",
                                   "--top", "count", "--device", part, "--rebuild", "-o", work / "out"],
                                  capture_output=True, timeout=120)
            assert proc.returncode and not (work / "out/design.bit").exists(), part


class ExtraMachXO(unittest.TestCase):
    def test_counter_images(self):
        orders = rows(ORDERS)
        results = rows(EVIDENCE)
        self.assertEqual(len({o["part"] for o in orders}), 15)
        self.assertEqual(len(orders), len(results))
        for order, trial in zip(orders, results):
            self.assertEqual(order, {k: trial[k] for k in order})
            self.assertEqual(order["part"].split("-")[-1][0], order["router"].split("-")[-1][0])
            self.assertEqual((trial["simulation"], trial["formal"], trial["timing"]), ("pass", "pass", "met"))
            self.assertRegex(trial["sha256"], r"^[0-9a-f]{64}$")
            self.assertGreater(int(trial["bytes"]), 1000)

    def test_pad_sweeps(self):
        pads = rows(PINS)
        counts = {"FTBGA256": 176, "QFN72": 44, "CABGA484": 321}
        self.assertEqual({r["package"]: int(r["pins"]) for r in rows(SWEEP)}, counts)
        for package, count in counts.items():
            group = [p for p in pads if p["package"] == package]
            self.assertEqual(len(group), count)
            for key in ("pin", "router_pin", "site", "bel"):
                self.assertEqual(len({p[key] for p in group}), count)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--cli", type=Path)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--write-evidence", action="store_true")
    args, rest = parser.parse_known_args()
    if args.cli:
        cli = args.cli.resolve()
        refuse(cli)
        groups = sorted({(p["die"], p["package"]) for p in rows(PINS)})
        with ThreadPoolExecutor(args.jobs) as pool:
            trials = list(pool.map(lambda r: counter(cli, r), rows(ORDERS)))
            sweeps = list(pool.map(lambda g: check_package(cli, g, ORDERS, PINS), groups))
        if args.write_evidence:
            with EVIDENCE.open("w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
                writer.writeheader()
                writer.writerows(trials)
            with SWEEP.open("w", newline="") as f:
                writer = csv.writer(f, lineterminator="\n")
                writer.writerow(("die", "package", "part", "pins", "sha256"))
                writer.writerows(sweeps)
    unittest.main(argv=[__file__, *rest])
