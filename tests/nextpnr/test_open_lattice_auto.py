#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Check the automotive catalog and replay all tested part/proxy pairs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
TABLE = ROOT / "lib/open_lattice_auto.tsv"
EVIDENCE = ROOT / "results/open-lattice/automotive.csv"
SOURCE = """module count(input clk, output led);
    reg [4:0] ctr = 0;
    always @(posedge clk) ctr <= ctr + 1;
    assign led = ctr[4];
endmodule
"""
DATABASES = {
    "ecp5": "da0b828dadc7db3b4b01274719d8b1fe76b171a806d6bce6893462c159e23416",
    "machxo2": "9ad18fb8d8e11f0ca58c264ba653fe1155d37fb99da205694806c0b62b8de538",
    "nexus": "cd6baafec7636bd6ea87f3c7a56ac71c61249c85618ba30d9de1488a88b84d5c",
}


def records(path):
    with path.open(newline="") as f:
        return list(csv.DictReader(f, delimiter="\t" if path.suffix == ".tsv" else ","))


def check_bonds(root):
    for family, digest in DATABASES.items():
        text = (root / (family + ".txt")).read_text(encoding="utf8")
        if hashlib.sha256(text.encode()).hexdigest() != digest:
            raise ValueError(f"Unexpected {family} database revision")
        combos = {}
        for model, detail in re.findall(r"^device (\S+) \{([^}]+)\}", text, re.M):
            chip = re.search(r"chip (\w+);", detail)[1]
            for pkg, bond in re.findall(r"bond (\w+) = (\w+);", detail):
                combos[model, pkg] = chip, bond
        # The new MG121/BG256/BG324 orders share their proxy bond but
        # require a different packing ID. Other new packages use BSDL maps.
        same_bond = [r for r in records(ROOT / "lib/open_lattice_machxo.tsv")
                     if r["package"] in ("CSFBGA121", "CABGA256", "CABGA324")]
        for row in records(TABLE) + same_bond:
            part = row["part"].rsplit("-", 1)[0]
            router = row["router"].rsplit("-", 1)[0]
            kind = "ecp5" if part.startswith("LAE") else "machxo2" if part.startswith(("LAM", "LCM")) else "nexus"
            if kind != family:
                continue
            package = row["package"]
            if combos[part, package] != combos[router, package]:
                raise ValueError(f"Chip or bond mismatch on {part} {package}")


def build(cli, row):
    def run(work, code):
        env = dict(os.environ, TEMP=str(work), TMP=str(work), TMPDIR=str(work))
        out = work / code
        result = subprocess.run(
            [cli, "build", work / "count.v", "--device", code, "--top", "count",
             "--freq", "50", "--seeds", "1", "--rebuild", "--auto-pins", "-o", out],
            env=env, text=True, encoding="utf-8", errors="replace", capture_output=True, timeout=180)
        if result.returncode:
            raise RuntimeError(f"{code}\n{result.stdout[-1200:]}\n{result.stderr[-800:]}")
        report = json.loads((out / "flow.json").read_text())
        assert (report["part"], report["package"]) == (code, row["package"])
        assert report["check"]["state"] == report["formal"]["state"] == "pass"
        assert report["timing"]["state"] == "met" and not report["reused"]
        image = (out / "design.bit").read_bytes()
        assert image and hashlib.sha256(image).hexdigest() == report["sha256"]
        if row["device"].startswith("LAMXO"):
            config = (Path(report["bitstream"]).parent / "design.config").read_text().splitlines()
            assert f".device {row['die']}" in config
            assert f".variant {row['router'].rsplit('-', 1)[0]}" in config
        return image, report

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "count.v").write_text(SOURCE)
        image, report = run(work, row["part"])
        assert report["device"] == row["device"]
        assert any(row["router"] in note and "automotive" in note for note in report["notes"])
        reference, _ = run(work, row["router"])
        assert reference == image, row["part"]
        print("pass", row["part"], flush=True)
        return (row["device"], row["die"], row["package"], row["part"], "pass", "pass",
                "met", len(image), report["sha256"], row["router"])


class Automotive(unittest.TestCase):
    def test_evidence(self):
        parts = records(TABLE)
        trials = records(EVIDENCE)
        self.assertEqual(len(parts), 18)
        self.assertEqual(len(trials), len(parts))
        for p, trial in zip(parts, trials):
            self.assertEqual(p, {key: trial[key] for key in p})
            self.assertEqual(trial["simulation"], "pass")
            self.assertEqual(trial["formal"], "pass")
            self.assertEqual(trial["timing"], "met")
            self.assertRegex(trial["sha256"], r"^[a-f0-9]{64}$")
            self.assertGreater(int(trial["bytes"]), 1000)
            self.assertEqual(p["part"].rsplit("-", 1)[1][:-1], p["router"].rsplit("-", 1)[1][:-1])
            self.assertTrue(p["router"].endswith("I"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, add_help=False)
    parser.add_argument("--cli", type=Path)
    parser.add_argument("--databases", type=Path)
    parser.add_argument("--output", type=Path)
    args, rest = parser.parse_known_args()
    if args.databases:
        check_bonds(args.databases)
    if args.cli:
        with ThreadPoolExecutor(3) as pool:
            rows = list(pool.map(lambda row: build(args.cli.resolve(), row), records(TABLE)))
        if args.output:
            with args.output.open("w", newline="") as stream:
                writer = csv.writer(stream, lineterminator="\n")
                writer.writerow(("device", "die", "package", "part", "simulation", "formal",
                                 "timing", "bytes", "sha256", "router"))
                writer.writerows(rows)
    unittest.main(argv=[__file__, *rest])
