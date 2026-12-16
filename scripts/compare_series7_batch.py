#!/usr/bin/env python3
"""Compare complete verified Minimum area searches with and without paired trial batching."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import sys
from time import perf_counter

from benchmark_artix7 import DESIGNS, ROOT, resources
from benchmark_gowin import digest, short
from benchmark_series7 import PARTS, image_hash, placements, validate
from compare_series7_enables import DESIGN, MODES, sources

# Family, placement seeds, repetitions, optional trials.
CASES = {
    "sha512": ("spartan7", 1, 2, 2),
    "crc8": ("artix7", 2, 4, 2),
    "crc8-high": ("artix7", 8, 1, 2),
    "crc8-kintex7": ("kintex7", 2, 1, 2),
    "crc8-zynq7": ("zynq7", 2, 1, 2),
    "counter": ("artix7", 1, 4, 0),
    "acc8": ("artix7", 1, 2, 1),
}


def concurrent(case, mode):
    # The non-iCE40 worker pool is capped at eight. One eight-seed
    # placement must stay on the per-mapping path even on a large host.
    _, seeds, _, extras = CASES[case]
    return mode == "updated" and extras > 1 and seeds < 8


def inputs(folder, case, rtl=None):
    if case == "sha512":
        if rtl:
            for name in DESIGN["sources"]:
                shutil.copyfile(rtl / name, folder / Path(name).name)
        return list(sources(folder))
    top = case.partition("-")[0]
    source = ROOT / "designs" / DESIGNS[top] / (top + ".v")
    if rtl:
        shutil.copyfile(source, folder / source.name)
    if digest(source) != digest(folder / source.name):
        raise ValueError(f"RTL mismatch in {folder}")
    return [source.name]


def build(folder, case, mode, args):
    folder.mkdir(parents=True)
    family, seeds, _, _ = CASES[case]
    exe = getattr(args, mode)
    names = inputs(folder, case, args.rtl)
    temp = str(short(folder))
    env = dict(os.environ, FPGAFLOW_OPENXC7=str(args.openxc7),
               FPGAFLOW_OPENXC7_ROUTER="optimized", FPGAFLOW_OPENXC7_ASSEMBLER="auto",
               OPENXC7_PYTHON=sys.executable, TEMP=temp, TMP=temp, TMPDIR=temp)
    cmd = [exe, "build", *names, "--top", case.partition("-")[0], "--device", PARTS[family], "--freq", "50",
           "--seeds", str(seeds), "--objective", "minimum-area", "--rebuild", "--auto-pins"]
    with (folder / "build.log").open("wb") as log:
        start = perf_counter()
        subprocess.run(cmd, cwd=folder, env=env, stdout=log, stderr=subprocess.STDOUT,
                       check=True, timeout=1200)
        elapsed = perf_counter() - start
    (folder / "elapsed.txt").write_text(str(elapsed), encoding="ascii")
    (folder / "cli.sha256").write_text(digest(exe), encoding="ascii")


def inspect(folder, case, mode, index):
    family, seeds, _, extras = CASES[case]
    inputs(folder, case)
    [out] = (folder / "fpgaflow_runs").glob("build_*")
    flow = validate(out, PARTS[family], fast=False)
    opt = flow["optimization"]
    check = (out / "check.log").read_text(encoding="utf8")
    log = (folder / "build.log").read_text(encoding="utf8")
    elapsed = float((folder / "elapsed.txt").read_text())
    if (not math.isfinite(elapsed) or elapsed <= 0 or opt["objective"] != "minimum-area"
            or not opt["physical_luts"] or len(opt["trials"]) != 4 + extras
            or any(t["status"] != "Met target" for t in opt["trials"])
            or flow["verification_reused"] or flow["verdict"] != "Verified"
            or flow["timing"]["state"] != "met" or flow["check"]["state"] != "pass"
            or flow["formal"]["state"] != "pass" or "SAT" not in flow["formal"]["line"]
            or not any("Bitstream readback matched" in n for n in flow["notes"])
            or not (out / "readback.txt").stat().st_size
            or not re.search(r"^CHECK RESULT cycles=2000 compared=[1-9]\d* unknown=0 mismatches=0$", check, re.M)
            or sorted(r["seed"] for r in flow["seeds"]) != list(range(1, seeds + 1))):
        raise ValueError(f"Missing trial or verification in {out}")
    batches = re.findall(r"^Routing 2 mappings, (\d+) seeds each, (\d+) workers total\.$", log, re.M)
    workers = 0
    if concurrent(case, mode):
        if len(batches) != 1 or int(batches[0][0]) != seeds:
            raise ValueError(f"Paired trials did not run concurrently in {folder}")
        workers = int(batches[0][1])
        if not seeds < workers <= extras * seeds:
            raise ValueError(f"Unexpected number of workers in {folder}")
    elif batches:
        raise ValueError(f"Unexpected paired batch in {folder}")
    if seeds == 8 and log.count("Place & route (nextpnr): 8 seeds,") != len(opt["trials"]):
        raise ValueError(f"Expected one seed queue per placement in {folder}")
    best = min(opt["trials"], key=lambda t: (t["cells"], -t["mhz"]))
    report = json.loads((out / "route.report.json").read_bytes())
    stats = resources(report)
    sites = placements(out / "post_pnr.json", stats["lut"])
    if (best["mapping"] != opt["selected"] or best["cells"] != sites
            or abs(stats["mhz"] - best["mhz"]) > 0.006
            or next(iter(report["fmax"].values()))["constraint"] != 50):
        raise ValueError(f"Wrong placement or clock in {out}")
    # Preserve each seed of the winning mapping, including non-selected seeds.
    routes = hashlib.sha256()
    for r in sorted(flow["seeds"], key=lambda x: x["seed"]):
        n = r["seed"]
        if r["rc"] != "0":
            raise ValueError(f"Failed seed {n} in {out}")
        for suffix, selected in [(".fasm", "design.fasm"), (".report.json", "route.report.json"),
                                 ("_post.json", "post_pnr.json")]:
            value = digest(out / f"s{n}{suffix}")
            if n == flow["selected_seed"] and value != digest(out / selected):
                raise ValueError(f"Seed promotion mismatch in {out}")
            routes.update(bytes.fromhex(value))
    return dict(case=case, part=flow["part"], mode=mode, repetition=index, seconds=round(elapsed, 5),
                seeds=seeds, trials=len(opt["trials"]), paired_workers=workers, selected=opt["selected"],
                winner=flow["selected_seed"], sites=sites, mhz=stats["mhz"],
                opt=hashlib.sha256(json.dumps(opt, sort_keys=True).encode()).hexdigest(),
                pins=digest(out / "pins.xdc"), synth=digest(out / "synth.json"),
                mapped=digest(out / "route_input.json"), routes=routes.hexdigest(), image=image_hash(out),
                cli=(folder / "cli.sha256").read_text(encoding="ascii").strip())


def summarize(rows):
    result = []
    if len(rows) != 2 * sum(r for _, _, r, _ in CASES.values()):
        raise ValueError("Wrong number of measurements")
    by_key = {(r["case"], r["mode"], int(r["repetition"])): r for r in rows}
    if len(by_key) != len(rows):
        raise ValueError("Duplicate measurement")
    binaries = {mode: {r["cli"] for r in rows if r["mode"] == mode} for mode in MODES}
    if (any(len(b) != 1 for b in binaries.values()) or binaries["previous"] == binaries["updated"]
            or any(not re.fullmatch("[a-f0-9]{64}", r["cli"]) for r in rows)):
        raise ValueError("Expected two distinct, consistent executables")
    for case, (family, seeds, runs, extras) in CASES.items():
        first = by_key[case, "previous", 1]
        times = {}
        for mode in MODES:
            samples = []
            for i in range(1, runs + 1):
                row = by_key[case, mode, i]
                seconds = float(row["seconds"])
                workers = int(row["paired_workers"])
                workers_ok = seeds < workers <= seeds * extras if concurrent(case, mode) else workers == 0
                if (not math.isfinite(seconds) or seconds <= 0 or row["part"] != PARTS[family]
                        or int(row["seeds"]) != seeds or int(row["trials"]) != 4 + extras
                        or not workers_ok
                        or any(first[k] != row[k] for k in ("sites", "mhz", "winner", "selected", "opt",
                                                            "pins", "synth", "mapped", "routes", "image"))):
                    raise ValueError(f"Changed result or incorrect run for {case} {mode} {i}")
                samples.append(seconds)
            times[mode] = median(samples)
        old, new = times["previous"], times["updated"]
        result.append(dict(case=case, family=family, seeds=seeds, repetitions=runs, extras=extras,
                           previous_s=round(old, 5), updated_s=round(new, 5),
                           speedup=round(old / new, 4), time_saved_pct=round(100 * (1 - new / old), 2)))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", action="store_true", help="Validate completed runs without building")
    for flag in ("previous", "updated", "openxc7", "rtl", "work", "results"):
        parser.add_argument("--" + flag, type=lambda s: Path(s).resolve())
    args = parser.parse_args()
    for name in ("work", "results") + (() if args.audit else ("openxc7", "rtl", *MODES)):
        if not getattr(args, name):
            parser.error(f"--{name} is required")
    rows = []
    for case, (family, _, runs, _) in CASES.items():
        for index in range(1, runs + 1):
            for mode in MODES if index % 2 else reversed(MODES):
                folder = args.work / case / family / str(index) / mode
                if not args.audit:
                    build(folder, case, mode, args)
                rows.append(inspect(folder, case, mode, index))
    summary = summarize(rows)
    args.results.mkdir(parents=True, exist_ok=True)
    for name, data in [("trials.csv", rows), ("summary.csv", summary)]:
        with (args.results / name).open("w", encoding="utf8", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=list(data[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(data)
    for row in summary:
        print(row)


if __name__ == "__main__":
    main()
