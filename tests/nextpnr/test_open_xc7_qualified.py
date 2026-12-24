"""Exercise every qualified and low-voltage Series-7 code with the native CLI and two frame writers."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_series7 import ROOT, check, table


def cases():
    bonds = {}
    for name in ("series7_io.tsv", "artix7_io.tsv"):
        for row in table(name):
            bonds.setdefault((row["device"], row["package"]), set()).update(row["pins"].split(","))
    for row in table("open_xc7_qualified.tsv"):
        model, package = row["device"], row["package"]
        device, ref = row["router_device"], row["router_package"]
        pins = bonds[device, ref]
        for grade, speed in zip(row["grades"].split(","), row["router_grades"].split(","), strict=True):
            yield model, package, grade, pins, (device + ref).lower() + "-" + speed


class QualifiedSeries7(unittest.TestCase):
    def test_evidence(self):
        targets = {(model + pkg).lower() + "-" + grade: (pins, reference)
                   for model, pkg, grade, pins, reference in cases()}
        self.assertEqual(len(targets), 287)
        with (ROOT / "results/open-xc7/qualified.csv").open(encoding="ascii", newline="") as f:
            records = list(csv.DictReader(f))
        self.assertEqual(len(records), len(targets))
        self.assertEqual({r["part"] for r in records}, targets.keys())
        for row in records:
            pins, reference = targets[row["part"]]
            self.assertEqual(row["router"], reference)
            self.assertEqual(len(pins), int(row["usable_pins"]))
            self.assertEqual(len(set(row["pins"].split())), 10)
            self.assertTrue(set(row["pins"].split()) <= pins)
            self.assertEqual((row["simulation"], row["formal"]), ("pass", "pass"))
            self.assertEqual((row["reference_match"], row["readback"]), ("True", "True"))
            self.assertGreater(int(row["bits_compared"]), 0)
            for field in ("bit_without_timestamp_sha256", "fasm_sha256"):
                self.assertRegex(row[field], r"^[0-9a-f]{64}$")


def run(cli, case, pin_dir):
    model, package, grade, pins, router = case
    code = (model + package).lower() + "-" + grade
    with tempfile.TemporaryDirectory(prefix="lr-xa7-") as folder:
        env = dict(os.environ, TEMP=folder, TMP=folder, TMPDIR=folder, OPENXC7_PYTHON=sys.executable,
                   FPGAFLOW_OPENXC7_ROUTER="optimized", FPGAFLOW_OPENXC7_ASSEMBLER="compare")
        work = Path(folder)
        out = work / "out"
        sample = pin_dir / ((model + package).lower() + ".xdc") if pin_dir else None
        options = ["--constraints", sample] if sample else ["--auto-pins"]
        proc = subprocess.run([cli, "build", ROOT / "designs/counter_artix7/counter.v",
                               "--device", code, "--top", "counter", "--freq", "100", "--seeds", "1",
                               "--rebuild", *options, "-o", out], cwd=ROOT, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
        log = proc.stdout.decode("utf8", errors="replace")
        if proc.returncode or f"uses {router} routing" not in log:
            raise RuntimeError(log[-2200:])
        row = check(work, model, package, grade, pins)
        bits = re.search(r"Image readback matched all (\d+) configuration bits", log)
        if not bits or not int(bits[1]):
            raise ValueError(f"Missing readback for {code}")
        return dict(**row, router=router, bits_compared=bits[1],
                    pins=" ".join(re.findall(r"PACKAGE_PIN (\w+)", (out / "pins.xdc").read_text())))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cli", type=Path, required=True)
    ap.add_argument("--csv", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--pin-dir", type=Path, help="build with explicit <model><package>.xdc files")
    ap.add_argument("--industrial", action="store_true", help="test only the XC low-voltage variants")
    ap.add_argument("--part", action="append", help="limit to one exact code, repeatable")
    args = ap.parse_args()
    wanted = set(c.upper() for c in args.part or [])
    todo = [case for case in cases() if not wanted or case[0] + case[1] + "-" + case[2] in wanted]
    if args.industrial:
        todo = [case for case in todo if case[0].startswith("XC") and case[0].endswith("I")]
    if not todo or wanted and len(todo) != len(wanted):
        ap.error("Unknown or missing qualified Series-7 part")
    cli = args.cli.resolve()

    def checked(case):
        try:
            return run(cli, case, args.pin_dir)
        except Exception as exc:
            print("Failed", case[0] + case[1] + "-" + case[2], exc, file=sys.stderr, flush=True)
            return None

    with ThreadPoolExecutor(args.jobs) as pool, args.csv.open("x", encoding="ascii", newline="") as f:
        writer, passed = None, 0
        for row in pool.map(checked, todo):
            if not row:
                continue
            if writer is None:
                writer = csv.DictWriter(f, fieldnames=row, lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            passed += 1
            f.flush()
            print(passed, row["part"], flush=True)
    if passed != len(todo):
        raise SystemExit(f"Only {passed}/{len(todo)} builds passed")
    print(f"PASS {passed} real builds")


if __name__ == "__main__":
    main()
