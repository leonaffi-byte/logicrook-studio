#!/usr/bin/env python3
"""Matched one-seed native and stock OpenXC7 builds on 7-series families."""
import argparse
from contextlib import ExitStack
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import statistics
import sys
from types import SimpleNamespace

from analyze_artix7 import check_cross_assembly, image_hash, placements
from benchmark_artix7 import ROOT, DESIGNS, PART, baseline, resources, run

TARGETS = {"spartan7": "xc7s50csga324-1", "kintex7": "xc7k70tfbg484-1", "zynq7": "xc7z020clg400-1"}
PARTS = dict(TARGETS, artix7=PART)


def stats(out):
    r = resources(json.loads((out / "route.report.json").read_bytes()))
    r["sites"] = placements(out / "post_pnr.json", r["lut"])
    r["image"] = image_hash(out)
    return r


def validate(out, part, fast, pins=None):
    flow = json.loads((out / "flow.json").read_bytes())
    if (flow["part"] != part or flow["build"] != "ok"
            or any(flow[k] for k in ("reused", "synthesis_reused", "implementation_reused", "reused_seeds"))
            or fast != any(n.startswith("7-series Fast build") for n in flow["notes"])):
        raise ValueError(f"Incorrect profile, part or reused result in {out}")
    if pins is not None and (out / "pins.xdc").read_bytes() != pins:
        raise ValueError(f"Changed pin constraints in {out}")
    return flow


def pair(args, family, top, variants, append):
    part = PARTS[family]
    work = args.work / family
    path = work / top
    path.mkdir(parents=True)
    name = top + ".v"
    shutil.copyfile(ROOT / "designs" / DESIGNS[top] / name, path / name)
    freq = 100 if top == "counter" else 50
    env = dict(os.environ, FPGAFLOW_OPENXC7=str(args.openxc7), OPENXC7_PYTHON=sys.executable,
               FPGAFLOW_OPENXC7_ROUTER="optimized", FPGAFLOW_OPENXC7_ASSEMBLER="auto",
               TEMP=str(path), TMP=str(path), TMPDIR=str(path))
    commands = {mode: [exe, "build", name, "--top", top, "--device", part, "--freq", str(freq),
                       "--seeds", "1", "--rebuild", "--objective", objective, "-o", "out"]
                for mode, (exe, objective) in variants.items()}
    # Generate pins once. Verify each distinct mapping outside the measured runs.
    proof = {}
    timing_comparable = {}
    pins = None
    check_env = dict(env, FPGAFLOW_OPENXC7_ASSEMBLER="compare") if args.compare_frames else env
    for mode, command in commands.items():
        folder = path if mode == "native" else path / (mode + "-check")
        if folder != path:
            folder.mkdir()
            for src in (name, "pins.xdc"):
                shutil.copyfile(path / src, folder / src)
        run([*command, "--auto-pins" if pins is None else "pins.xdc"], folder, "check.log", check_env)
        out = folder / "out"
        checked = validate(out, part, mode == "fast", pins)
        if (checked["verdict"] != "Verified" or checked["check"]["state"] != "pass"
                or checked["formal"]["state"] != "pass" or checked["verification_reused"]):
            raise ValueError(f"Unverified trial in {folder}")
        if args.compare_frames:
            check_cross_assembly((out / "pack.log").read_text(encoding="utf8"), part)
        # Stock OpenXC7 omits DSP48E1 arcs. Record the raw reports but
        # prevent a clock-speed ratio across different timing models.
        proof[mode] = stats(out)
        timing_comparable[mode] = proof[mode]["dsp"] == 0
        if pins is None:
            pins = (out / "pins.xdc").read_bytes()
            (path / "pins.xdc").write_bytes(pins)
    control = SimpleNamespace(work=work, openxc7=args.openxc7, yosys=args.yosys, apio_chipdb=None)
    times = {k: [] for k in ("stock", *commands)}
    first = {}
    # One warmup for each tool. Include process startup, synthesis, placement,
    # routing and image generation. No design-result reuse on either side.
    for i in range(args.repetitions + 1):
        order = list(times) if i % 2 == 0 else list(reversed(times))
        for mode in order:
            folder = path / f"{mode}-{i}"
            folder.mkdir()
            for src in (name, "pins.xdc"):
                shutil.copyfile(path / src, folder / src)
            if mode == "stock":
                elapsed = baseline(control, folder, top, freq, env, part, family)
                out = folder
            else:
                elapsed = run([*commands[mode], "--no-check", "pins.xdc"], folder, "build.log", env, (3,))
                out = folder / "out"
                validate(out, part, mode == "fast", pins)
            values = stats(out)
            if mode in proof and values != proof[mode]:
                raise ValueError(f"Timed and verified images differ in {out}")
            if first.setdefault(mode, values) != values:
                raise ValueError(f"Unstable placement, timing or payload in {out}")
            if i:
                times[mode].append(elapsed)
            # Reuse one measured stock run in each pair, never a native result.
            for variant in commands if mode == "stock" else [mode]:
                append(variant, "trials", dict(family=family, part=part, top=top,
                       mode="stock" if mode == "stock" else "native", sample=i,
                       seconds=round(elapsed, 6), target=freq, **values,
                       xdc=hashlib.sha256((folder / "pins.xdc").read_bytes()).hexdigest()))
    for mode in commands:
        result = summarize(family, part, top, first, times, mode)
        result["timing_comparable"] = timing_comparable[mode] and first["stock"]["dsp"] == 0
        append(mode, "summary", result)
        print(family, top, mode, result["speedup"], flush=True)


def summarize(family, part, top, first, times, mode):
    stock, fast = first["stock"], first[mode]
    return dict(family=family, part=part, top=top,
                stock_s=round(statistics.median(times["stock"]), 5),
                native_s=round(statistics.median(times[mode]), 5),
                speedup=round(statistics.median(times["stock"]) / statistics.median(times[mode]), 4),
                stock_mhz=stock["mhz"], native_mhz=fast["mhz"],
                stock_sites=stock["sites"], native_sites=fast["sites"],
                stock_ff=stock["ff"], native_ff=fast["ff"], stock_dsp=stock["dsp"], native_dsp=fast["dsp"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ["cli", "openxc7", "yosys", "work"]:
        parser.add_argument("--" + arg, required=True, type=lambda s: Path(s).resolve())
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--family", action="append", choices=list(PARTS))
    parser.add_argument("--fast-build", action="store_true", help="also measure Fast build against the same stock runs")
    parser.add_argument("--previous-cli", type=lambda s: Path(s).resolve(), help="also measure an earlier Performance build")
    parser.add_argument("--compare-frames", action="store_true", help="compare the verified images to reference tools")
    parser.add_argument("--top", action="append", choices=list(DESIGNS))
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("Supply a positive repetition count")
    args.work.mkdir(parents=True)
    failures = []
    variants = {"native": (args.cli, "performance")}
    if args.fast_build:
        variants["fast"] = args.cli, "fast-build"
    if args.previous_cli:
        variants["previous"] = args.previous_cli, "performance"
    with ExitStack() as files:
        writers = {}

        def append(mode, table, row):
            key = mode, table
            if key not in writers:
                path = args.work / (("" if mode == "native" else mode + "_") + table + ".csv")
                stream = files.enter_context(path.open("x", newline="", encoding="utf8"))
                writer = csv.DictWriter(stream, fieldnames=row.keys(), lineterminator="\n")
                writer.writeheader()
                writers[key] = writer, stream
            writer, stream = writers[key]
            writer.writerow(row)
            stream.flush()

        for family in args.family or TARGETS:
            for top in args.top or DESIGNS:
                try:
                    pair(args, family, top, variants, append)
                except (OSError, RuntimeError, ValueError) as exc:
                    failures.append((family, top))
                    print(f"Failed {family} {top}: {exc}", flush=True)
    if failures:
        raise SystemExit(f"Failed benchmarks: {failures}")


if __name__ == "__main__":
    main()
