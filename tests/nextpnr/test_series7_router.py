"""Offline regression checks for the published 7-series router comparisons."""
import csv
from itertools import groupby, product
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import compare_series7_router as compare

DATA = ROOT / "results/series7/router"


def read(name):
    with (DATA / name).open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


def key(row):
    return tuple(row[col] for col in ("part", "top", "objective", "cache"))


class RouterTests(unittest.TestCase):
    def test_all_samples_and_medians(self):
        samples = read("trials.csv")
        summary = read("summary.csv")
        self.assertEqual([key(row) for row in summary], list(compare.cases()))
        self.assertEqual(len(samples), 38 * 9)
        routers = {mode: {r["router"] for r in samples if r["mode"] == mode} for mode in compare.ROUTERS}
        self.assertEqual([len(v) for v in routers.values()], [1, 1])
        grouped = []
        for case, rows in groupby(samples, key):
            rows = list(rows)
            self.assertEqual(len(rows), 9, case)
            for col in "image hdl pins synth mapped delay routed report fasm router".split():
                self.assertRegex(rows[0][col], "^[0-9a-f]{64}$")
            self.assertGreater(float(rows[0]["mhz"]), 0)
            self.assertGreater(int(rows[0]["sites"]), 0)
            grouped.append({k: str(v) for k, v in compare.summarize(rows).items()})
        self.assertEqual(grouped, summary)

    def test_reject_different_builds(self):
        rows = read("trials.csv")[:9]
        for k in "part objective hdl pins synth mapped delay routed report fasm image mhz sites router".split():
            with self.subTest(k=k), self.assertRaises(ValueError):
                compare.summarize([*rows[:-1], dict(rows[-1], **{k: "changed"})])
        for bad in [rows[:-1], rows[::-1], [dict(rows[0], measure_s="0"), *rows[1:]],
                    [*rows[:3], dict(rows[3], elapsed_s="nan"), *rows[4:]]]:
            with self.assertRaises(ValueError):
                compare.summarize(bad)

    def test_identical_libraries_and_source_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = [Path(tmp) / name for name in ("old install", "new install")]
            def netlist(folder, line):
                prefix = str(folder / "bin") + os.sep + "../share/yosys/xilinx/cells_sim.v:"
                path = folder / "test.json"
                path.write_text(json.dumps({"src": prefix + line, "cell": prefix.replace(" ", "$20") + line},
                                           ensure_ascii=False), encoding="utf8")
                return compare.netlist_digest(path, folder)
            with self.assertRaises(ValueError):
                compare.check_libraries(a, b)
            for folder in (a, b):
                target = folder / "share/yosys/xilinx/cells_sim.v"
                target.parent.mkdir(parents=True)
                target.write_text("same", encoding="utf8")
            compare.check_libraries(a, b)
            self.assertEqual(netlist(a, "2"), netlist(b, "2"))
            self.assertNotEqual(netlist(a, "2"), netlist(b, "3"))
            target.write_text("changed", encoding="utf8")
            with self.assertRaises(ValueError):
                compare.check_libraries(a, b)

    def test_catalog_matches_checked_profiles(self):
        current = read("catalog.csv")
        previous = read("../profiles/artix7.csv") + read("../profiles/counter.csv")
        self.assertEqual(len({r["part"] for r in current}), 441)
        self.assertEqual(len(current), 441)
        self.assertEqual(len(previous), len(current))
        for row, before in zip(current, previous):
            with self.subTest(part=row["part"]):
                self.assertEqual((row["formal"], row["simulation"]), ("pass", "pass"))
                self.assertEqual((row["readback"], row["reference_match"]), ("True", "True"))
                for col, value in row.items():
                    self.assertEqual(value, before.get(col, before.get("native_reference_match")), col)
        by_part = {r["part"]: r for r in current}
        for row in read("trials.csv"):
            if row["cache"] == "cold":
                ref = by_part[row["part"]]
                self.assertEqual(row["image"], ref["bit_without_timestamp_sha256"])
                self.assertEqual(row["fasm"], ref["fasm_sha256"])

    def test_warm_images_match_previous_verified_builds(self):
        previous = read("../profiles/verification.csv") + read("../profiles/picorv32.csv")
        checked = {(r["part"], r["top"], r["profile"]): r for r in previous}
        for row in read("trials.csv"):
            if row["cache"] == "warm":
                variant = "fast" if row["objective"] == "fast-build" else "native"
                ref = checked[row["part"], row["top"], variant]
                for col in ("image", "mhz", "sites", "lut", "ff", "carry", "dsp", "bram"):
                    self.assertEqual(row[col], ref[col], (key(row), col))
                self.assertEqual(row["hdl"], ref["source"])
                self.assertEqual(row["pins"], ref["xdc"])

    def test_ram_and_thread_counts(self):
        tests = read("memory.csv")
        modes = ["READ_FIRST", "WRITE_FIRST", "NO_CHANGE"]
        self.assertEqual(len(tests), 33)
        for primitive, widths in [("RAMB18E1", [1, 2, 4, 9, 18]), ("RAMB36E1", [1, 2, 4, 9, 18, 36])]:
            subset = {(int(r["width"]), r["rtl_mode"]) for r in tests if r["primitive"] == primitive}
            self.assertEqual(subset, set(product(widths, modes)))
        for row in tests:
            self.assertEqual(row["verdict"], "Verified")
            self.assertEqual(row["physical_mode"], row["rtl_mode"])
            self.assertGreater(int(row["compared"]), 0)
            self.assertRegex(row["fasm_sha256"], "^[0-9a-f]{64}$")
        rows = read("workers.csv")
        self.assertEqual(len(rows), 4)
        self.assertEqual({r["part"][3] for r in rows}, set("askz"))
        self.assertEqual({r["seed"] for r in rows}, set("2345"))
        self.assertEqual({r["threads"] for r in rows}, {"1", "2"})
        for row in rows:
            for col in ("delay", "pnr", "fasm"):
                self.assertRegex(row[col], "^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
