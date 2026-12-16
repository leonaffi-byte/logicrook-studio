#!/usr/bin/env python3
"""Measure the default catalog after family-specific synthesis. No placement or hardware."""
from concurrent.futures import ThreadPoolExecutor
import argparse
from collections import Counter
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

FLOWS = {
    "ice40": "synth_ice40",
    "ecp5": "synth_ecp5",
    "gw1n": "synth_gowin -family gw1n -noiopads",
    "xc7": "synth_xilinx -family xc7 -noiopad",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, type=Path)
    parser.add_argument("--yosys", default="yosys")
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--families", nargs="+", choices=FLOWS, default=list(FLOWS))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ip-map-") as folder:
        rtl = Path(folder) / "rtl"
        subprocess.run([args.cli, "ip", "--export-all", rtl], stdout=subprocess.DEVNULL, check=True)
        modules = sorted(rtl.glob("*.v"))
        if len(modules) != 100:
            raise ValueError("Expected all 100 modules")

        def measure(case):
            p, family = case
            # Isolate ABC scratch names when several Yosys processes run at once.
            work = rtl / f"{p.stem}-{family}"
            work.mkdir()
            (work / p.name).write_bytes(p.read_bytes())
            netlist = work / "design.json"
            script = f"read_verilog {p.name}; {FLOWS[family]} -top {p.stem}; check -assert; write_json {netlist.name}"
            result = subprocess.run([args.yosys, "-q", "-p", script], cwd=work,
                                    env=dict(os.environ, TMP=str(work), TEMP=str(work), TMPDIR=str(work)),
                                    stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=180, text=True, errors="replace")
            if result.returncode:
                raise ValueError(f"{p.name} {family} {result.stdout[-1000:]}")
            cells = json.loads(netlist.read_bytes())["modules"][p.stem]["cells"]
            counts = Counter(cell["type"] for cell in cells.values())
            netlist.unlink()
            summary = " ".join(f"{key}={counts[key]}" for key in sorted(counts))
            return p.stem, family, summary, hashlib.sha256(p.read_bytes()).hexdigest()

        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            cases = [(module, family) for family in args.families for module in modules]
            with args.report.open("w", newline="", encoding="utf-8") as out:
                writer = csv.writer(out, lineterminator="\n")
                writer.writerow(["module", "family", "cells", "sha256"])
                for i, row in enumerate(pool.map(measure, cases), 1):
                    writer.writerow(row)
                    if i % 20 == 0:
                        out.flush()
                        print(f"{i}/{len(cases)} mapped", flush=True)


if __name__ == "__main__":
    main()
