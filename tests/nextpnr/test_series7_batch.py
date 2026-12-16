"""Check complete, repeatable, verified paired-placement measurements."""
import csv
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import compare_series7_batch as bench


def read(name):
    with (ROOT / "results/series7/batch" / name).open(encoding="utf8", newline="") as src:
        return list(csv.DictReader(src))


class ScheduleTests(unittest.TestCase):
    def test_verified_results_match_and_recompute(self):
        rows = read("trials.csv")
        summary = bench.summarize(rows)
        for row in rows:
            for field in ("opt", "pins", "synth", "mapped", "routes", "image"):
                self.assertRegex(row[field], r"^[0-9a-f]{64}$")
            self.assertGreater(int(row["sites"]), 0)
            self.assertGreaterEqual(float(row["mhz"]), 50)
            self.assertIn(int(row["winner"]), range(1, int(row["seeds"]) + 1))
        expected = [{k: str(v) for k, v in row.items()} for row in summary]
        self.assertEqual(read("summary.csv"), expected)

    def test_reject_changed_route_or_unmeasured_concurrency(self):
        data = read("trials.csv")
        index = next(i for i, row in enumerate(data)
                     if row["mode"] == "updated" and row["case"] == "crc8")
        for key, value in (("paired_workers", "2"), ("paired_workers", "5"),
                           ("seconds", "nan"), ("opt", "changed"),
                           ("routes", "changed"), ("image", "changed")):
            rows = list(data)
            rows[index] = dict(data[index], **{key: value})
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                bench.summarize(rows)
        with self.assertRaises(ValueError):
            bench.summarize(data[:-1])


if __name__ == "__main__":
    unittest.main()
