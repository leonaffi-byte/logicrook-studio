"""Keep the SHA-512 shared-enable measurements and their controls together."""
import csv
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import compare_series7_enables as study

DATA = ROOT / "results/series7/enables"


def read(name):
    with (DATA / name).open(encoding="utf8", newline="") as src:
        return list(csv.DictReader(src))


class EnableTests(unittest.TestCase):
    def test_same_inputs_and_accounting(self):
        rows = read("trials.csv")
        reference = read("stock.csv")
        summary = read("summary.csv")
        self.assertEqual(len(rows), 2 * len(study.PARTS))
        self.assertEqual(len(reference), len(study.PARTS))
        self.assertEqual(len(summary), len(study.PARTS))
        for family, part in study.PARTS.items():
            pair = {r["mode"]: r for r in rows if r["family"] == family}
            self.assertEqual(set(pair), set(study.MODES))
            old, new = pair["previous"], pair["updated"]
            [stock] = [r for r in reference if r["family"] == family]
            [result] = [r for r in summary if r["family"] == family]
            self.assertEqual({r["part"] for r in (old, new, stock)}, {part})
            self.assertEqual({r["pins"] for r in (old, new, stock)}, {old["pins"]})
            self.assertNotEqual(old["cli"], new["cli"])
            for key in ("synth", "ff", "carry", "dsp", "bram"):
                self.assertEqual(old[key], new[key])
            self.assertEqual(int(new["trials"]), int(old["trials"]) + 1)
            self.assertEqual(int(old["enabled_ff"]), 0)
            self.assertEqual(int(new["enabled_ff"]) > 0, "shared enables" in new["selected"])
            self.assertLessEqual(int(new["sites"]), int(old["sites"]))
            for row in (old, new, stock):
                self.assertGreater(int(row["sites"]), 0)
                self.assertLessEqual(int(row["sites"]), int(row["lut"]))
                for field in ("image", "pins", "fasm", "synth"):
                    self.assertRegex(row[field], r"^[0-9a-f]{64}$")
            for row in (old, new):
                self.assertGreaterEqual(float(row["mhz"]), 50)
                self.assertEqual(int(row["init_bits"]), 64 * int(row["pairs"]))
                self.assertLessEqual(int(row["local_pairs"]), int(row["pairs"]))
                for field in ("sites", "mhz"):
                    self.assertEqual(result[f"{row['mode']}_{field}"], row[field])
            saved = 100 * (1 - int(new["sites"]) / int(old["sites"]))
            delta = 100 * (float(new["mhz"]) / float(old["mhz"]) - 1)
            self.assertAlmostEqual(float(result["site_reduction_pct"]), saved, delta=0.005)
            self.assertAlmostEqual(float(result["frequency_change_pct"]), delta, delta=0.005)

    def test_fast_build_single_mapping_and_matching_inputs(self):
        trials = read("fast/trials.csv")
        summary = read("fast/summary.csv")
        self.assertEqual(len(trials), 2 * len(study.PARTS))
        self.assertEqual(len(summary), len(study.PARTS))
        self.assertEqual(read("fast/stock.csv"), read("stock.csv"))
        for family, part in study.PARTS.items():
            pair = {r["mode"]: r for r in trials if r["family"] == family}
            self.assertEqual(set(pair), set(study.MODES))
            a, b = pair["previous"], pair["updated"]
            [stock] = [r for r in read("stock.csv") if r["family"] == family]
            [result] = [r for r in summary if r["family"] == family]
            self.assertEqual(a["part"], part)
            self.assertEqual(b["pins"], stock["pins"])
            for field in ("synth", "part", "pins", "delay", "ff", "carry", "bram", "dsp"):
                self.assertEqual(a[field], b[field])
            for field in ("cli", "mapped", "fasm", "image"):
                self.assertNotEqual(a[field], b[field])
            self.assertEqual(int(a["enabled_ff"]), 0)
            self.assertEqual((int(b["enabled_ff"]), int(b["banks"]), int(b["max_load"])),
                             (1469, 12, 128))
            self.assertEqual((float(b["beta"]), int(b["timing_weight"])), (0.38, 5))
            self.assertEqual(a["assembler"], "Reference" if family == "zynq7" else "Native")
            self.assertEqual(b["assembler"], "Native")
            for row in (a, b):
                self.assertGreater(float(row["conversion_s"]), 0)
                self.assertLess(float(row["conversion_s"]), float(row["build_s"]))
            self.assertGreater(int(b["pairs"]), int(a["pairs"]))
            self.assertLess(int(b["sites"]), int(a["sites"]))
            for row in (a, b):
                self.assertGreaterEqual(float(row["mhz"]), 50)
                self.assertLess(float(row["route_s"]), float(row["build_s"]))
                self.assertEqual(int(row["init_bits"]), 64 * int(row["pairs"]))
                for field in ("sites", "mhz"):
                    self.assertEqual(result[f"{row['mode']}_{field}"], row[field])
            for key in ("route", "build"):
                speedup = float(a[key + "_s"]) / float(b[key + "_s"])
                self.assertAlmostEqual(float(result[key + "_speedup"]), speedup, delta=0.0005)
            saved = 100 * (1 - int(b["sites"]) / int(a["sites"]))
            change = 100 * (float(b["mhz"]) / float(a["mhz"]) - 1)
            self.assertAlmostEqual(float(result["site_reduction_pct"]), saved, delta=0.005)
            self.assertAlmostEqual(float(result["frequency_change_pct"]), change, delta=0.005)

    def test_fast_comparison_rejects_changed_inputs_or_excessive_loads(self):
        a = dict(part="example", cli="a", pins="pins", synth="gold", mapped="first",
                 ff=129, carry=1, dsp=0, bram=0, family="test", sites=140, mhz=55,
                 enabled_ff=0, delay="table", route_s=5, build_s=9)
        b = dict(a, cli="b", mapped="second", enabled_ff=129, max_load=65, sites=80)
        self.assertEqual(study.compare_fast((a, []), (b, []))["route_speedup"], 1)
        for bad in (dict(b, max_load=129), dict(b, delay="other"), dict(b, pins="other"),
                    dict(b, synth="other"), dict(b, enabled_ff=0), dict(b, route_s=0)):
            with self.assertRaises(ValueError):
                study.compare_fast((a, []), (bad, []))

    def test_extra_trial_cannot_replace_a_control(self):
        row = dict(part="example", cli="a", pins="one", synth="two", ff=8, carry=0, dsp=0,
                   bram=0, family="test", sites=9, mhz=55, enabled_ff=0)
        alt = dict(mapping="shared enables", status="Missed target")
        tests = [dict(mapping="previous", status="Met target")]
        current = dict(row, cli="b")
        control = (row, tests)
        trial = (current, tests + [alt])
        self.assertEqual(study.compare(control, trial)["site_reduction_pct"], 0)
        for bad in ((current, [alt]), (dict(current, pins="other"), trial[1]),
                    (dict(current, synth="other"), trial[1]), (current, tests)):
            with self.assertRaises(ValueError):
                study.compare(control, bad)


if __name__ == "__main__":
    unittest.main()
