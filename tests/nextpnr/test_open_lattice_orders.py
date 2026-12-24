#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Replay published iCE40 package orders and MachXO reel variants."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_open_lattice_machxo import ROOT, SOURCE, rows

EVIDENCE = ROOT / "results/open-lattice/orders.csv"
ENGINEERING = EVIDENCE.with_name("ice40-engineering.csv")
FIELDS = "device die package part simulation formal timing bytes sha256 router".split()


def orders():
    for group in rows(ROOT / "lib/open_lattice_ice40.tsv"):
        for code in group["codes"].split(","):
            yield dict(device=group["device"], die=group["die"], package=group["package"],
                       part=code, router=group["device"])
    yield from rows(ROOT / "lib/open_lattice_wlcsp.tsv")


def engineering():
    # Additional router packages with no published code in the reviewed
    # data sheets. Keep their model/package form separate from order codes.
    covered = {(r["device"], r["package"]) for r in orders()}
    with (ROOT / "lib/devices.tsv").open(encoding="utf8") as stream:
        for row in csv.DictReader((l for l in stream if not l.startswith("#")), delimiter="\t"):
            model = row["device"]
            if row["flow"] == "ice40":
                for pkg in row["packages"].split(","):
                    if (model, pkg) not in covered:
                        yield dict(device=model, die=row["die"], package=pkg, part=model, router=model)


def run(cli, order):
    code, model = order["part"], order["device"]
    ice = model.startswith("iCE")
    with tempfile.TemporaryDirectory() as tmp:
        w = Path(tmp)
        env = dict(os.environ, TEMP=tmp, TMP=tmp, TMPDIR=tmp)
        (w / "count.v").write_text(SOURCE)
        out = w / "out"
        package = ["--package", order["package"]] if model == code else []
        result = subprocess.run(
            [cli, "build", w / "count.v", "--top", "count", "--device", code, *package, "--auto-pins",
             "--freq", "50", "--seeds", "1", "--rebuild", "-o", out],
            env=env, text=True, encoding="utf8", errors="replace", capture_output=True, timeout=180)
        if result.returncode:
            raise RuntimeError(f"{code}\n{result.stdout[-1200:]}\n{result.stderr[-800:]}")
        report = json.loads((out / "flow.json").read_text(encoding="utf8"))
        image = (out / ("design.bin" if ice else "design.bit")).read_bytes()
        assert (report["device"], report["part"], report["package"]) == (model, code, order["package"])
        assert report["check"]["state"] == report["formal"]["state"] == "pass"
        assert report["timing"]["state"] == "met" and not report["reused"]
        assert image and sha256(image).hexdigest() == report["sha256"]
        if not ice:
            cfg = (Path(report["bitstream"]).parent / "design.config").read_text().splitlines()
            assert f".device {order['die']}" in cfg and f".comment Part: {order['router']}" in cfg
        print("pass", code, flush=True)
        return dict(order, simulation="pass", formal="pass", timing="met",
                    bytes=len(image), sha256=report["sha256"])


class PublishedOrders(unittest.TestCase):
    def test_engineering_packages(self):
        trials = rows(ENGINEERING)
        expected = list(engineering())
        self.assertEqual(len(expected), 46)
        self.assertEqual(len(trials), len(expected))
        for order, trial in zip(expected, trials):
            self.assertEqual(order, {key: trial[key] for key in order})
            self.assertEqual((trial["simulation"], trial["formal"], trial["timing"]), ("pass", "pass", "met"))
            self.assertRegex(trial["sha256"], r"^[a-f0-9]{64}$")
            self.assertGreater(int(trial["bytes"]), 1000)

    def test_counter_sweep(self):
        trials = rows(EVIDENCE)
        parts = list(orders())
        self.assertEqual(len({p["part"] for p in parts}), 162)
        self.assertEqual(len(trials), len(parts))
        by_target = {}
        for order, trial in zip(parts, trials):
            self.assertEqual(order, {key: trial[key] for key in order})
            self.assertEqual((trial["simulation"], trial["formal"], trial["timing"]), ("pass", "pass", "met"))
            self.assertRegex(trial["sha256"], r"^[a-f0-9]{64}$")
            self.assertGreater(int(trial["bytes"]), 1000)
            # Shipping suffixes must not change the configuration.
            key = order["router"], order["package"]
            self.assertEqual(by_target.setdefault(key, trial["sha256"]), trial["sha256"])
        self.assertEqual(len(by_target), 73)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--cli", type=Path)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--write-evidence", action="store_true")
    args, rest = parser.parse_known_args()
    if args.cli:
        cli = args.cli.resolve()
        with ThreadPoolExecutor(args.jobs) as pool:
            for path, cases in ((EVIDENCE, orders()), (ENGINEERING, engineering())):
                trials = list(pool.map(lambda item: run(cli, item), cases))
                if args.write_evidence:
                    with path.open("w", newline="") as f:
                        writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
                        writer.writeheader()
                        writer.writerows(trials)
    unittest.main(argv=[__file__, *rest])
