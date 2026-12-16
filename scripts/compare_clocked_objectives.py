#!/usr/bin/env python3
"""Paired release checks across 7-series and Gowin, including the secworks SHA-512 core."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
from time import perf_counter

from benchmark_artix7 import ROOT, DESIGNS
from benchmark_gowin import TARGETS, digest, short
from benchmark_series7 import PARTS, image_hash
from compare_clocked_checks import route_hash
from compare_series7_enables import DESIGN, MODES, sources

# Objective, family and input. Repeat in reverse executable order on pass two.
CASES = {
    "sha512": ("fast-build", "spartan7", "sha512"),
    "artix-filter": ("performance", "artix7", "fir"),
    "spartan-filter": ("minimum-area", "spartan7", "fir"),
    "kintex-math": ("performance", "kintex7", "acc8"),
    "zynq-math": ("minimum-area", "zynq7", "acc8"),
    "gw1n-filter": ("minimum-area", "gw1n", "fir"),
    "gw2a-math": ("performance", "gw2a", "acc8"),
    "gw5a-filter": ("minimum-area", "gw5a", "fir"),
    "gw5a-crc": ("performance", "gw5a", "crc8"),
    "small": ("performance", "artix7", "counter"),
}
NATIVE = "native evaluation of synchronous post-route gates"


def device(family):
    return ":".join(TARGETS[family]) if family in TARGETS else PARTS[family]


def build(folder, case, exe, rtl):
    objective, family, top = CASES[case]
    folder.mkdir(parents=True)
    if top == "sha512":
        for name in DESIGN["sources"]:
            shutil.copyfile(rtl / name, folder / Path(name).name)
        names = list(sources(folder))
    else:
        names = [top + ".v"]
        shutil.copyfile(ROOT / "designs" / DESIGNS[top] / names[0], folder / names[0])
    temp = str(short(folder))
    env = dict(os.environ, TEMP=temp, TMP=temp, TMPDIR=temp, OPENXC7_PYTHON=sys.executable,
               FPGAFLOW_OPENXC7_ROUTER="optimized", FPGAFLOW_OPENXC7_ASSEMBLER="auto")
    for key in ("FPGAFLOW_CHECK_ENGINE", "FPGAFLOW_GW5A_OUTPUT_REGISTERS"):
        env.pop(key, None)
    cmd = [exe, "build", *names, "--top", top, "--device", device(family), "--freq", "50",
           "--seeds", "1", "--objective", objective, "--rebuild", "--auto-pins"]
    binary = digest(exe)
    with (folder / "build.log").open("xb") as stream:
        start = perf_counter()
        subprocess.run(cmd, cwd=folder, env=env, stdout=stream, stderr=subprocess.STDOUT,
                       check=True, timeout=1200)
        elapsed = perf_counter() - start
    if digest(exe) != binary:
        raise ValueError("CLI changed during measurement")
    (folder / "cli.sha256").write_text(binary, encoding="ascii")
    (folder / "elapsed.txt").write_text(str(elapsed), encoding="ascii")


def inspect(folder, case, mode, sample):
    objective, family, top = CASES[case]
    if top == "sha512":
        names = list(sources(folder))
    else:
        names = [top + ".v"]
        if digest(folder / names[0]) != digest(ROOT / "designs" / DESIGNS[top] / names[0]):
            raise ValueError(f"Wrong input in {folder}")
    rtl = hashlib.sha256("".join(digest(folder / name) for name in names).encode()).hexdigest()
    [out] = (folder / "fpgaflow_runs").glob("build_*")
    log = (folder / "build.log").read_text(encoding="utf8")
    flow = json.loads((out / "flow.json").read_bytes())
    gowin = family in TARGETS
    part = device(family).split(":")[-1]
    image = out / ("design.fs" if gowin else "design.bit")
    if (flow["part"] != part or flow["verdict"] != "Verified" or flow["build"] != "ok"
            or flow["timing"]["state"] != "met" or flow["timing"]["targets"]["clock"] != 50
            or flow["formal"]["state"] != "pass" or "SAT" not in flow["formal"]["line"]
            or flow["check"]["state"] != "pass" or flow["sha256"] != digest(image)
            or [s["seed"] for s in flow["seeds"]] != [1]
            or any(flow[k] for k in ("reused", "synthesis_reused", "implementation_reused",
                                     "verification_reused", "reused_seeds"))
            or (not gowin and ("Image readback matched" not in log or not (out / "readback.txt").stat().st_size))):
        raise ValueError(f"Incomplete verification or reused build in {folder}")
    if not gowin:
        optimization = flow["optimization"] or {}
        if ((objective == "minimum-area") != (optimization.get("objective") == "minimum-area")
                or (objective == "fast-build") != ("7-series Fast build uses" in log)):
            raise ValueError(f"Wrong 7-series objective in {folder}")
    elif (objective == "minimum-area") != ("Gowin Minimum area uses" in log):
        raise ValueError(f"Wrong Gowin objective in {folder}")
    compared = {"sha512": 65142, "counter": 15792}.get(top, 31584)
    check = (out / "check.log").read_text(encoding="utf8")
    expected = f"CHECK RESULT cycles=2000 compared={compared} unknown=0 mismatches=0"
    if re.findall(r"^CHECK RESULT .*$", check, re.M) != [expected]:
        raise ValueError(f"Unexpected comparison coverage in {folder}")
    native = NATIVE in log
    if mode == "previous" and native:
        raise ValueError(f"Unexpected baseline simulator in {folder}")
    [seconds] = re.findall(r"0 mismatches \(([0-9.]+) s\)", log)
    return dict(case=case, family=family, objective=objective, top=top, part=part,
                mode=mode, sample=sample, native=native,
                seconds=round(float((folder / "elapsed.txt").read_text()), 6),
                check_s=float(seconds), cycles=2000, compared=compared, mhz=flow["timing"]["fmax"],
                rtl=rtl, pins=digest(out / ("pins.cst" if gowin else "pins.xdc")),
                synth=digest(out / "synth.json"), route=route_hash(out, gowin),
                gates=digest(out / "gate_check.v"), proof=flow["formal"]["line"],
                image=flow["sha256"] if gowin else image_hash(out),
                cli=(folder / "cli.sha256").read_text().strip())


def summarize(rows):
    for case in CASES:
        group = [r for r in rows if r["case"] == case]
        if (len(group) != 4 or {(r["mode"], r["sample"]) for r in group} !=
                {(m, s) for m in MODES for s in (1, 2)}):
            raise ValueError(f"Incomplete or duplicate trials on {case}")
        for key in group[0]:
            if key not in {"mode", "sample", "native", "check_s", "seconds", "cli"}:
                if len({r[key] for r in group}) != 1:
                    raise ValueError(f"Changed {key} on {case}")
        for mode in MODES:
            if len({(r["native"], r["cli"]) for r in group if r["mode"] == mode}) != 1:
                raise ValueError(f"Inconsistent simulator selection or binary for {mode} on {case}")
        before, after = [statistics.median(r["seconds"] for r in group if r["mode"] == m) for m in MODES]
        native = next(r["native"] for r in group if r["mode"] == "updated")
        yield dict(case=case, objective=group[0]["objective"], family=group[0]["family"],
                   native=native, previous_s=round(before, 6), updated_s=round(after, 6),
                   speedup=round(before / after, 5), saved_pct=round(100 * (1 - after / before), 2),
                   mhz=group[0]["mhz"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("previous", "updated", "rtl", "work"):
        parser.add_argument("--" + name, type=lambda p: Path(p).resolve(), required=True)
    parser.add_argument("--audit", action="store_true")
    args = parser.parse_args()
    binaries = {m: digest(getattr(args, m)) for m in MODES}
    if len(set(binaries.values())) != 2:
        parser.error("Choose two different CLI builds")
    rows = []
    for i, case in enumerate(CASES):
        for sample in (1, 2):
            for mode in MODES if (i + sample) % 2 else reversed(MODES):
                folder = args.work / case / f"{mode}-{sample}"
                if not args.audit:
                    build(folder, case, getattr(args, mode), args.rtl)
                row = inspect(folder, case, mode, sample)
                if row["cli"] != binaries[mode]:
                    raise ValueError(f"Wrong release in {folder}")
                rows.append(row)
                print(case, sample, mode, row["seconds"], row["native"], flush=True)
    summary = list(summarize(rows))
    for name, data in [("trials", rows), ("summary", summary)]:
        path = args.work / (name + ".csv")
        if args.audit:
            actual = list(csv.DictReader(path.read_text(encoding="utf8").splitlines()))
            if actual != [{k: str(v) for k, v in row.items()} for row in data]:
                raise ValueError(f"Evidence differs in {path}")
        else:
            with path.open("x", newline="", encoding="utf8") as stream:
                writer = csv.DictWriter(stream, fieldnames=data[0], lineterminator="\n")
                writer.writeheader()
                writer.writerows(data)
    ratio = math.exp(statistics.mean(math.log(r["updated_s"] / r["previous_s"]) for r in summary))
    print(f"Geometric mean time saved across all cases {100 * (1 - ratio):.2f}%")


if __name__ == "__main__":
    main()
