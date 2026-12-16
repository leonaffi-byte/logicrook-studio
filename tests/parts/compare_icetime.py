#!/usr/bin/env python3
"""Compare two icetime builds on the same routed ASC files and chip database."""
import argparse
from pathlib import Path
import statistics
import subprocess
import tempfile
import time


def measure(exe, db, device, asc, flags, work):
    netlist = work / "cells.v"
    report = work / "timing.json"
    # Missing output must never appear to match a file from the previous run.
    for path in (netlist, report):
        path.unlink(missing_ok=True)
    command = [exe, "-C", db, "-d", device, "-t", *flags, "-j", report, "-o", netlist, asc]
    start = time.perf_counter()
    result = subprocess.run(command, cwd=work, capture_output=True, timeout=180)
    elapsed = time.perf_counter() - start
    if result.returncode:
        raise RuntimeError(f"{exe} failed on {asc}\n{result.stderr.decode(errors='replace')}")
    outputs = dict(stdout=result.stdout, stderr=result.stderr, json=report.read_bytes(),
                   verilog=netlist.read_bytes())
    if not all(outputs[k] for k in ("stdout", "json", "verilog")):
        raise RuntimeError(f"Incomplete timing output for {asc}")
    return elapsed, outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("device", help="icetime -d argument, e.g. hx1k")
    parser.add_argument("chipdb", type=Path)
    parser.add_argument("asc", type=Path, nargs="+")
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    executables = [p.resolve(strict=True) for p in (args.reference, args.candidate)]
    db = args.chipdb.resolve(strict=True)
    with tempfile.TemporaryDirectory() as tmp:
        for asc in args.asc:
            asc = asc.resolve(strict=True)
            for flags in (["-m", "-i"], []):
                times = [[], []]
                expected = None
                for i in range(args.repeats):
                    for index in (i % 2, 1 - i % 2):
                        elapsed, outputs = measure(executables[index], db, args.device, asc, flags, Path(tmp))
                        times[index].append(elapsed)
                        if expected is None:
                            expected = outputs
                        for key in outputs:
                            if outputs[key] != expected[key]:
                                raise RuntimeError(f"{asc} -t {' '.join(flags)} changed {key}")
                old, new = map(statistics.median, times)
                print(f"{asc.name} -t {' '.join(flags):5}  {old:.3f}s -> {new:.3f}s  {old / new:.2f}x")


if __name__ == "__main__":
    main()
