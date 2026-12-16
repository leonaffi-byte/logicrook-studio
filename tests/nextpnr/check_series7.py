#!/usr/bin/env python3
"""Verify every enabled non-Artix XC7 order code with both image writers and independent readback."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from analyze_artix7 import check_cross_assembly, image_hash, placements
from benchmark_artix7 import DESIGNS, resources

PIN_COUNTS = {"counter": 10, "crc8": 29, "acc8": 37, "fir": 30}
KINTEX_PARTS = {"xc7k355tffv901-2L", "xc7k410tffg900-3"}


def table(name):
    source = (ROOT / "lib" / name).read_text(encoding="utf8").splitlines()
    return csv.DictReader((line for line in source if not line.startswith("#")), delimiter="\t")


def cases(extended=False):
    pins = {}
    for row in table("series7_io.tsv"):
        dest = pins.setdefault((row["device"], row["package"]), {})
        for pin in row["pins"].split(","):
            if pin in dest:
                raise ValueError(f"Duplicate pin {pin} on {row['device']} {row['package']}")
            dest[pin] = row["bank"]
    for row in table("series7_packages.tsv"):
        dev, pkg = row["device"], row["package"]
        if row["grades"] == "-":
            continue
        excluded = set(row["missing_pins"].split(",")) - {"-"}
        usable = pins[dev, pkg].keys() - excluded
        if not usable or not excluded <= pins[dev, pkg].keys():
            raise ValueError(f"Inconsistent package metadata for {dev} {pkg}")
        for grade in row["grades"].split(","):
            yield dev, pkg, grade, set(pins[dev, pkg]) if extended else usable


def check(folder, dev, pkg, grade, usable, top="counter"):
    part = (dev + pkg).lower() + "-" + grade
    out = folder / "out"
    info = json.loads((out / "flow.json").read_bytes())
    if (info["part"] != part or info["device"] != dev or info["package"] != pkg or info["reused"]
            or info["implementation_reused"] or info["synthesis_reused"] or info["verdict"] != "Verified"
            or info["check"]["state"] != "pass" or info["formal"]["state"] != "pass"):
        raise ValueError(f"Unverified, mismatched or reused build for {part}")
    check_cross_assembly((out / "pack.log").read_text(), part)
    assigned = re.findall(r"^set_property PACKAGE_PIN (\S+)", (out / "pins.xdc").read_text(), re.M)
    if (len(assigned) != PIN_COUNTS[top] or len(set(assigned)) != len(assigned)
            or not set(assigned) <= usable):
        raise ValueError(f"Incorrect automatic pin assignments for {part}")
    stats = resources(json.loads((out / "route.report.json").read_bytes()))
    return dict(part=part, usable_pins=len(usable), assigned_pins=len(assigned),
                simulation=info["check"]["state"], formal=info["formal"]["state"],
                reference_match=True, readback=True, **stats,
                sites=placements(out / "post_pnr.json", stats["lut"]),
                bit_without_timestamp_sha256=image_hash(out),
                fasm_sha256=hashlib.sha256((out / "design.fasm").read_bytes()).hexdigest())


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cli", type=Path, required=True)
    ap.add_argument("--openxc7", type=Path, required=True)
    ap.add_argument("--work", type=Path, required=True, help="new directory")
    ap.add_argument("--extended-pins", action="store_true", help="include pads in the optional full I/O graphs")
    ap.add_argument("--kintex-designs", action="store_true", help="exercise three larger designs on K355T and K410T")
    ap.add_argument("--device", action="append", type=str.upper, help="test only this model (repeatable)")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--audit", action="store_true", help="check completed logs without running the CLI")
    args = ap.parse_args()
    cli, kit, work = args.cli.resolve(), args.openxc7.resolve(), args.work.resolve()
    if not args.audit:
        work.mkdir(parents=True)
    if args.jobs < 1:
        ap.error("Use a positive job count")

    def run(case):
        dev, pkg, grade, usable, top = case
        part = (dev + pkg).lower() + "-" + grade
        folder = work / (part if top == "counter" else part + "-" + top)
        try:
            if not args.audit:
                folder.mkdir()
                env = dict(os.environ, TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder),
                           FPGAFLOW_OPENXC7=str(kit), OPENXC7_PYTHON=sys.executable,
                           FPGAFLOW_OPENXC7_ROUTER="optimized", FPGAFLOW_OPENXC7_ASSEMBLER="compare")
                with (folder / "build.log").open("wb") as stream:
                    subprocess.run([cli, "build", ROOT / "designs" / DESIGNS[top] / (top + ".v"),
                                    "--device", part, "--top", top, "--freq", "100" if top == "counter" else "50",
                                    "--seeds", "1", "--auto-pins", "--rebuild", "-o", "out"],
                                   cwd=folder, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                   check=True, timeout=600)
            result = check(folder, *case)
            return dict(design=top, **result) if args.kintex_designs else result
        except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            print(f"Failed {part} in {folder}: {exc}", file=sys.stderr, flush=True)
            return None

    todo = list(cases(args.extended_pins))
    if args.device:
        if missing := set(args.device) - {c[0] for c in todo}:
            ap.error(f"Unknown or disabled devices: {sorted(missing)}")
        todo = [c for c in todo if c[0] in args.device]
    if args.kintex_designs:
        if args.device:
            ap.error("The Kintex design check uses two fixed parts")
        todo = [(*c, top) for c in todo if (c[0] + c[1]).lower() + "-" + c[2] in KINTEX_PARTS
                for top in ("crc8", "acc8", "fir")]
        if len(todo) != 6:
            ap.error("Incomplete Kintex device selection")
    else:
        todo = [(*c, "counter") for c in todo]
    if not todo:
        raise SystemExit("Empty catalog")
    if args.audit:
        recorded = list(csv.DictReader((work / "results.csv").read_text(encoding="utf8").splitlines()))
        actual = [run(case) for case in todo]
        if None in actual or recorded != [{k: str(v) for k, v in r.items()} for r in actual]:
            raise SystemExit("Archive does not match the recorded results")
    else:
        writer, passed = None, 0
        with (work / "results.csv").open("x", encoding="utf8", newline="") as stream, ThreadPoolExecutor(args.jobs) as pool:
            for row in pool.map(run, todo):
                if row is None:
                    continue
                if writer is None:
                    writer = csv.DictWriter(stream, fieldnames=row.keys(), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                passed += 1
                stream.flush()
                print(passed, row["part"], flush=True)
        if passed != len(todo):
            raise SystemExit(f"Only {passed} of {len(todo)} passed")
    print(f"Verified {len(todo)} builds")


if __name__ == "__main__":
    main()
