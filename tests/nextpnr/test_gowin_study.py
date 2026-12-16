"""Verify that the diagnostic data stays separate from published order-code timing."""
import csv
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import build_gowin_router as router
from study_gowin_timing import MODELS, PATCH


def read(name):
    with (ROOT / "results/gowin" / name).open(newline="", encoding="utf8") as file:
        return list(csv.DictReader(file))


class GowinStudy(unittest.TestCase):
    def test_controls_and_hypotheses(self):
        data = read("timing_study.csv")
        trials = read("untimed_area.csv")
        timed = {row["part"]: row for row in read("area_counter.csv")
                 if row["device"] in MODELS}
        self.assertNotIn(PATCH, router.PATCHES)
        self.assertNotEqual(PATCH, router.AREA_PATCH)
        self.assertEqual(len(data), 42)
        controls = [r for r in data if r["status"] == "control"]
        self.assertEqual(len(controls), 6)
        grades = set()
        for item in controls:
            original = timed[item["part"]]
            self.assertEqual(item["model"], "control")
            self.assertEqual(item["counter_image_sha256"], original["image_sha256"])
            self.assertAlmostEqual(float(item["model_mhz"]), float(original["mhz"]), delta=0.01)
            grades.add((original["device"], original["speed"]))
        self.assertEqual(grades, {("GW1NZ-1", g) for g in ("C5/I4", "C6/I5")}
                         | {("GW2A-18", g) for g in MODELS["GW2A-18"]})
        for trial in trials:
            self.assertEqual(trial["mhz"], "")
            variants = [r for r in data if r["part"] == trial["part"]]
            self.assertEqual([r["model"] for r in variants], list(MODELS[trial["device"]]))
            self.assertEqual(len({float(r["model_mhz"]) for r in variants}), 4)
            for item in variants:
                self.assertEqual(item["status"], "unverified model")
                self.assertEqual(item["package"], trial["package"])
                self.assertEqual(item["counter_image_sha256"], trial["image_sha256"])


if __name__ == "__main__":
    unittest.main()
