#!/usr/bin/env python3
"""Compare verified, single-seed Fast builds using the same CLI and tools."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import sys

from benchmark_artix7 import DESIGNS, ROOT, run
from benchmark_gowin import TARGETS, digest, short
from benchmark_series7 import PARTS, image_hash


def route_hash(out, gowin):
    path = out / "post_pnr.json"
    if not gowin:
        return digest(path)
    # Gowin embeds the per-run absolute path to the constraint file.
    # Check the filename and content before normalizing just that path.
    design = json.loads(path.read_bytes())
    settings = design["modules"]["top"]["settings"]
    source = Path(settings["cst.filename"])
    if source.name != "pins.cst" or digest(source) != digest(out / "pins.cst"):
        raise ValueError(f"Unexpected Gowin constraints in {path}")
    settings["cst.filename"] = source.name
    return hashlib.sha256(json.dumps(design, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def trial(args, family, top, mode, sample):
    directory = args.work / family / top / f"{mode}-{sample}"
    directory.mkdir(parents=True)
    tmp = str(short(directory))
    gowin = family in TARGETS
    part = ":".join(TARGETS[family]) if gowin else PARTS[family]
    pins = "pins.cst" if gowin else "pins.xdc"
    rtl = top + ".v"
    shutil.copyfile(ROOT / "designs" / DESIGNS[top] / rtl, directory / rtl)
    env = dict(os.environ, TEMP=tmp, TMP=tmp, TMPDIR=tmp, OPENXC7_PYTHON=sys.executable,
               FPGAFLOW_OPENXC7_ROUTER="optimized", FPGAFLOW_OPENXC7_ASSEMBLER="auto",
               FPGAFLOW_GOWIN_PACKER="optimized")
    env.pop("FPGAFLOW_CHECK_ENGINE", None)
    if mode == "icarus":
        env["FPGAFLOW_CHECK_ENGINE"] = mode
    command = [args.cli, "build", rtl, "--auto-pins", "--top", top, "--device", part, "--freq",
               "100" if top == "counter" else "50", "--seeds", "1", "--rebuild",
               "--objective", "fast-build", "-o", "out"]
    elapsed = run(command, directory, "build.log", env)
    out = directory / "out"
    log = (directory / "build.log").read_text(encoding="utf8")
    flow = json.loads((out / "flow.json").read_bytes())
    if (flow["verdict"] != "Verified" or flow["part"] != part.split(":")[-1]
            or flow["timing"]["state"] != "met" or flow["formal"]["state"] != "pass"
            or flow["check"]["state"] != "pass" or [s["seed"] for s in flow["seeds"]] != [1]
            or any(flow[k] for k in ("reused", "synthesis_reused", "implementation_reused",
                                     "verification_reused", "reused_seeds"))
            or (not gowin and "Image readback matched" not in log)):
        raise ValueError(f"Unverified, reused or wrong trial in {directory}")
    check = (out / "check.log").read_text(encoding="utf8")
    expected = 15792 if top == "counter" else 31584
    result = f"CHECK RESULT cycles=2000 compared={expected} unknown=0 mismatches=0"
    if re.findall(r"^CHECK RESULT .*$", check, re.M) != [result]:
        raise ValueError(f"Incomplete simulation in {directory}")
    native = "native evaluation of synchronous post-route gates" in log
    if mode == "icarus" and native:
        raise ValueError(f"Expected Icarus for both sides in {directory}")
    return dict(family=family, part=flow["part"], top=top, sample=sample, mode=mode,
                native=native, seconds=round(elapsed, 6), cycles=2000, compared=expected,
                mhz=flow["timing"]["fmax"], rtl=digest(directory / rtl), pins=digest(out / pins),
                synth=digest(out / "synth.json"), route=route_hash(out, gowin),
                image=digest(out / "design.fs") if gowin else image_hash(out), cli=args.binary)


def benchmark(args):
    rows = []
    with (args.work / "trials.csv").open("x", newline="", encoding="utf8") as file:
        writer = None
        for i, family in enumerate([*PARTS, *TARGETS]):
            for j, top in enumerate(DESIGNS):
                reference = None
                for sample in range(1, args.samples + 1):
                    modes = ["icarus", "auto"]
                    if (sample + i + j) % 2 == 0:
                        modes.reverse()
                    for mode in modes:
                        row = trial(args, family, top, mode, sample)
                        fixed = {k: v for k, v in row.items() if k not in ("seconds", "mode", "native", "sample")}
                        if reference is not None and fixed != reference:
                            raise ValueError(f"Changed {family} {top} {set(fixed.items()) ^ set(reference.items())}")
                        reference = fixed
                        if writer is None:
                            writer = csv.DictWriter(file, list(row), lineterminator="\n")
                            writer.writeheader()
                        writer.writerow(row)
                        file.flush()
                        rows.append(row)
                print(family, top, "verified", flush=True)
    return rows


def summary(rows):
    for family in [*PARTS, *TARGETS]:
        for top in DESIGNS:
            pair = [r for r in rows if r["family"] == family and r["top"] == top]
            medians = [statistics.median(r["seconds"] for r in pair if r["mode"] == mode)
                       for mode in ("icarus", "auto")]
            labels = {r["native"] for r in pair if r["mode"] == "auto"}
            if len(labels) != 1:
                raise ValueError("Inconsistent simulator selection")
            yield dict(family=family, top=top, native=labels.pop(), icarus_s=round(medians[0], 6),
                       auto_s=round(medians[1], 6), speedup=round(medians[0] / medians[1], 5))


def sweep_comparison(args):
    """Isolate the proof change with native gate simulation in both executables."""
    rows = []
    old = digest(args.before_sweep)
    if old == args.binary:
        raise ValueError("Use two distinct executables for the proof comparison")
    for i, family in enumerate(PARTS):
        for j, top in enumerate(("crc8", "acc8")):
            fixed = None
            for sample in range(1, args.samples + 1):
                modes = ["before", "after"]
                if (sample + i + j) % 2 == 0:
                    modes.reverse()
                for mode in modes:
                    before = mode == "before"
                    choice = argparse.Namespace(work=args.work, cli=args.before_sweep if before else args.cli,
                                                binary=old if before else args.binary)
                    row = trial(choice, family, top, mode, sample)
                    log = args.work / family / top / f"{mode}-{sample}" / "out/formal.log"
                    proof = log.read_text(encoding="utf8", errors="replace")
                    sweep = "ABC: + ifraig -C 20000" in proof
                    if (sweep == before or not row["native"]
                            or "SAT proof finished - no model found: SUCCESS!" not in proof):
                        raise ValueError(f"Missing proof evidence in {log}")
                    identity = {k: v for k, v in row.items() if k not in ("sample", "seconds", "mode", "cli")}
                    if fixed is not None and fixed != identity:
                        raise ValueError(f"Different proof inputs for {family} {top}")
                    fixed = identity
                    row["sat_cells"] = int(re.findall(r"Imported (\d+) cells to SAT", proof)[-1])
                    rows.append(row)
            print(family, top, "verified", flush=True)
    if old != digest(args.before_sweep) or args.binary != digest(args.cli):
        raise ValueError("Executable changed during proof comparison")
    with (args.work / "sweep.csv").open("x", newline="", encoding="utf8") as file:
        writer = csv.DictWriter(file, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="New directory for all builds")
    parser.add_argument("--cli", type=Path, required=True, help="LogicRook CLI with both simulation modes")
    parser.add_argument("--samples", type=int, default=2)
    parser.add_argument("--before-sweep", type=Path, help="Compare the two proof strategies on 7-series instead")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("Use a positive number of samples")
    args.cli = args.cli.resolve(strict=True)
    args.binary = digest(args.cli)
    args.work = args.work.resolve()
    args.work.mkdir(parents=True)
    if args.before_sweep:
        args.before_sweep = args.before_sweep.resolve(strict=True)
        return sweep_comparison(args)
    results = list(summary(benchmark(args)))
    if digest(args.cli) != args.binary:
        raise ValueError("CLI changed during measurement")
    with (args.work / "summary.csv").open("x", newline="", encoding="utf8") as file:
        writer = csv.DictWriter(file, list(results[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)


if __name__ == "__main__":
    main()
