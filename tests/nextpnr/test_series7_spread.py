"""Keep the dense-bank comparison tied to the original CLI builds."""
import csv
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import compare_series7_spread as spread

DATA = ROOT / "results/series7/enables/spread"


def read(name):
    with (DATA / name).open(encoding="utf8", newline="") as src:
        return list(csv.DictReader(src))


class SpreadTests(unittest.TestCase):
    def test_same_mapping_and_verified_baseline(self):
        rows = read("verified.csv")
        prior = {r["family"]: r for r in read("../fast/trials.csv") if r["mode"] == "updated"}
        self.assertEqual(len(rows), 2 * len(spread.enables.PARTS))
        for family, part in spread.enables.PARTS.items():
            a, b = [r for r in rows if r["family"] == family]
            self.assertEqual((a["mode"], b["mode"]), spread.MODES)
            spread.check_build_pair(a, b)
            self.assertEqual(a["part"], part)
            for key in ("pins", "delay", "cli", "fasm", "image", "sites", "mhz"):
                self.assertEqual(a[key], prior[family][key])
            for r in (a, b):
                self.assertEqual((r["banks"], r["enabled_ff"], r["max_load"]), ("12", "1469", "128"))
                self.assertEqual((r["ff"], r["lut"], r["pairs"]), ("3674", "5872", "1076"))
                self.assertEqual((r["beta"], r["timing_weight"]), ("0.38", "5"))
                self.assertGreaterEqual(float(r["mhz"]), 50)
            with self.assertRaisesRegex(ValueError, "Different mapped"):
                spread.check_build_pair(a, dict(b, mapped="changed"))

    def test_replay_budget_and_seed_one(self):
        builds = {r["mode"]: r for r in read("verified.csv") if r["family"] == "artix7"}
        rows = read("seeds.csv")
        self.assertEqual(len(rows), 16)
        for key in ("netlist", "pins", "delays", "chipdb"):
            self.assertEqual(len({r[key] for r in rows}), 1)
            self.assertRegex(rows[0][key], "^[0-9a-f]{64}$")
        for seed in range(1, 9):
            pair = [r for r in rows if r["seed"] == str(seed)]
            spread.placement.check_pair(pair)
            for r in pair:
                build = builds[r["mode"]]
                for key in ("router", "part", "pins"):
                    self.assertEqual(r[key], build[key])
                self.assertEqual(r["delays"], build["delay"])
                self.assertEqual(r["budget_s"], "180")
                if r["mode"] == "baseline" and seed in (4, 5, 8):
                    self.assertEqual(r["status"], "timeout")
                    self.assertGreaterEqual(float(r["seconds"]), 180)
                    self.assertFalse(r["mhz"] or r["sites"] or r["fasm"])
                    continue
                self.assertEqual(r["status"], "ok")
                self.assertTrue(0 < float(r["seconds"]) < 180)
                self.assertGreaterEqual(float(r["mhz"]), 50)
                self.assertLessEqual(int(r["sites"]), int(r["lut"]))
                if seed == 1:
                    for key in ("mhz", "sites", "fasm"):
                        self.assertEqual(r[key], build[key])

    def test_smaller_control_builds(self):
        rows = read("controls.csv")
        routers = {r["mode"]: r["router"] for r in read("verified.csv")}
        self.assertEqual(len(rows), 32)
        for part in spread.enables.PARTS.values():
            for top in ("counter", "crc8", "acc8", "fir"):
                a, b = [r for r in rows if r["part"] == part and r["top"] == top]
                self.assertEqual((a["mode"], b["mode"]), spread.MODES)
                self.assertEqual((a["simulation"], a["formal"], a["readback"]), ("pass", "pass", "match"))
                for row in (a, b):
                    self.assertEqual(row["router"], routers[row["mode"]])
                self.assertEqual({k for k in a if a[k] != b[k]}, {"router", "mode"})
