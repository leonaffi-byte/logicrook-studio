#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Offline checks of the MAX 3000A and MAX 7000 part and timing tables."""
import collections
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "scripts"))
import open_intel_max as tool  # noqa: E402

PARTS = tool.table(tool.PARTS)
ROWS = tool.table(tool.TIMING)
# Parts whose data sheet has no internal timing for the grade.
MISSING = {
    "EPM7032V": {"12", "15", "20"}, "EPM7096": {"3"},
    "EPM7256S": {"12"}, "EPM7256": {"25"}}


def figure(row, *names):
    return sum(float(row[name]) for name in names)


class Tables(unittest.TestCase):
    def test_every_limit_follows_from_the_model(self):
        """The internal delays add up to the published pin-to-pin limits."""
        sums = {
            "xPD1": ("tIN", "tPIA", "tLAD", "tCOMB", "tOD1"),
            "xCO1": ("tIN", "tGLOB", "tRD", "tOD1"),
            "xACO1": ("tIN", "tPIA", "tIC", "tRD", "tOD1"),
            "xCNT": ("tRD", "tPIA", "tLAD", "tSU")}
        # The sheet prints 12.0 here. Its own delays add up to 10.0.
        known = {("MAX7000E", "12P", "xACO1"): -2.0}
        checked = 0
        for row in ROWS:
            values = {name: figure(row, *parts) for name, parts in sums.items()}
            values["xSU"] = figure(row, "tPIA", "tLAD", "tSU") - float(row["tGLOB"])
            for name, value in values.items():
                if row[name] == "":
                    continue
                key = row["device"], row["grade"], name
                with self.subTest(key):
                    self.assertAlmostEqual(value - float(row[name]),
                                           known.get(key, 0), delta=0.1001)
                    checked += 1
        print(f"{checked} published limits of {len(ROWS)} rows compared")
        self.assertGreater(checked, 400)

    def test_coverage(self):
        rows = {(row["device"], row["grade"]) for row in ROWS}
        self.assertEqual(len(rows), len(ROWS))
        without = set()
        for part in PARTS:
            device, grade = part["device"], part["code"].rsplit("-", 1)[1]
            if part["family"] in ("MAX7000", "MAX7000E") and device != "EPM7032V":
                device = part["family"]
            if (device, grade) not in rows:
                self.assertIn(grade, MISSING.get(part["device"], ()), part["code"])
                without.add(part["code"])
        print(f"{len(PARTS) - len(without)} of {len(PARTS)} part codes have timing")
        self.assertEqual((len(PARTS), len(without)), (419, 17))

    def test_a_slower_grade_is_not_faster(self):
        grades = collections.defaultdict(list)
        for row in ROWS:
            if row["grade"].isdigit():
                grades[row["device"]].append((int(row["grade"]), row))
        for device, items in grades.items():
            items.sort(key=lambda item: item[0])
            for (_, fast), (_, slow) in zip(items, items[1:]):
                with self.subTest(device, grade=slow["grade"]):
                    for name in ("xPD1", "xCO1", "xCNT"):
                        self.assertLessEqual(float(fast[name]), float(slow[name]))

    def test_sources(self):
        text = tool.TIMING.read_text(encoding="utf-8")
        for name in {row["source"] for row in ROWS}:
            line = re.search(rf"^# {name}: .*$", text, re.M)
            self.assertRegex(line[0], r"version .* SHA-256 [0-9a-f]{64}$")


class Codes(unittest.TestCase):
    def test_added_codes(self):
        """Each added code is a grade of a package that was already listed."""
        path = ROOT / "results/open-intel/max_codes.tsv"
        added = {row["code"]: row["notice"] for row in tool.table(path)}
        head = [line for line in path.read_text(encoding="utf-8").splitlines()
                if line.startswith("#")]
        for notice in set(added.values()):
            self.assertTrue(any(line.startswith(f"# {notice}: https://")
                                for line in head), notice)
        codes = {row["code"]: row for row in PARTS}
        self.assertEqual(len(codes), len(PARTS))
        self.assertEqual((len(added), len(codes)), (126, 419))
        split = re.compile(r"(EPM\d+[A-Z]+)[CIAM](\d+)-\d+")
        for code in added:
            pinout = codes[code]["pinout"]
            self.assertNotIn(pinout, added)
            self.assertEqual(split.fullmatch(code).groups(),
                             split.fullmatch(pinout).groups())

    def test_one_die_per_pinout(self):
        seen = {}
        for row in PARTS:
            facts = [row[name] for name in ("family", "device", "macrocells", "io")]
            self.assertEqual(seen.setdefault(row["pinout"], facts), facts)


if __name__ == "__main__":
    unittest.main()
