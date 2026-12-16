#!/usr/bin/env python3
"""Benchmark full Linux/WSL CLI builds and verify each warm result independently."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = ["crc8_hx1k", "acc8_hx1k", "acc8_xo2", "acc8_lifcl", "acc8_ecp5"]


def hashes(directory, flow):
    files = ["design.bin" if flow == "ice40" else "design.bit",
             "check/rtl/trace.txt", "check/gate/trace.txt"]
    if flow == "machxo2":
        files += ["check/rtl2/trace.txt", "check/gate2/trace.txt"]
    return {name: hashlib.sha256((directory / name).read_bytes()).hexdigest() for name in files}


def compare_icarus(build, flow):
    """Rerun the generated gate testbenches in isolation without the prefix limit."""
    check = build / "check"
    log = (check / "gate/replay.log").read_text()
    for side in (("gate", "gate2") if flow == "machxo2" else ("gate",)):
        gate = check / side
        if f"cycles on {side}." not in log or "Using full Icarus" in log:
            raise RuntimeError(f"Expected compiled replay in {gate}")
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run(["vvp", "-n", gate / "sim"], cwd=temp, timeout=900,
                           check=True, stdout=subprocess.DEVNULL)
            if (Path(temp) / "trace.txt").read_bytes() != (gate / "trace.txt").read_bytes():
                raise RuntimeError(f"Full Icarus trace differs in {gate}")


def benchmark(root, name, repeats, compare=False):
    project = ROOT / "designs" / name
    if Path(name).name != name or not (project / "design.cfg").is_file():
        raise ValueError(name)
    folder = root / name
    folder.mkdir()
    build = folder / "build"
    env = dict(os.environ, SYN_CACHE=str(folder / "synthesis"))
    env.pop("FPGAFLOW_NO_CACHE", None)
    durations = []
    for i in range(repeats + 1):
        start = time.perf_counter()
        result = subprocess.run([sys.executable, "bin/fpgaflow", "build", project, "-o", build],
                                cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        durations.append(time.perf_counter() - start)
        log = folder / f"run-{i}.log"
        log.write_bytes(result.stdout)
        if result.returncode or (b"Restored verified build." in result.stdout) != (i > 0):
            raise RuntimeError(f"Unexpected result or cache state in {log}")
        report = json.loads((build / "flow.json").read_bytes())
        if [report[k]["state"] for k in ("check", "formal", "timing")] != ["pass", "pass", "met"]:
            raise RuntimeError(f"Incomplete verification in {log}")
        checksums = hashes(build, report["flow"])
        if report["sha256"] != checksums[Path(report["bitstream"]).name]:
            raise RuntimeError(f"Bitstream hash mismatch in {log}")
        if i == 0:
            fresh = (report, checksums)
        elif fresh != (report, checksums):
            raise RuntimeError(f"Changed output in {log}")
    if compare:
        compare_icarus(build, report["flow"])
    return dict(design=name, fresh_s=durations[0], repeat_s=durations[1:], compared_icarus=compare,
                median_repeat_s=statistics.median(durations[1:]),
                mhz=report["timing"]["fmax"], hashes=checksums)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("designs", nargs="*", default=DEFAULTS)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--compare-icarus", action="store_true",
                        help="require compiled replay and compare every cycle against full Icarus outside the timed runs")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    if args.output:
        root = args.output.resolve()
        root.mkdir(parents=True)
    else:
        root = Path(tempfile.mkdtemp(prefix="fpgaflow-linux-"))
    print(f"Logs and results in {root}", flush=True)
    with (root / "results.jsonl").open("w") as out:
        for design in args.designs:
            result = benchmark(root, design, args.repeats, args.compare_icarus)
            print(json.dumps(result), file=out, flush=True)
            print(f"{design}  {result['fresh_s']:.3f}s fresh  {result['median_repeat_s']:.3f}s repeat  "
                  f"{result['mhz']:.2f} MHz  verified", flush=True)


if __name__ == "__main__":
    main()
