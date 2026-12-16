#!/usr/bin/env python3
"""Compare two Gowin routers in fresh, alternating full CLI builds."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
from statistics import geometric_mean, median

from benchmark_gowin import DESIGNS, EXE, ROOT, TARGETS, digest, measure, run, short

MODES = ("previous", "candidate")
PATCHES = {
    "fanout": ("0013-share-source-search.patch",),
    "indexed": ("0006-index-global-routes.patch",),
    "placement": ("0010-placement-and-routing-costs.patch", "0011-model-paths.patch"),
}


def files(base):
    return {p.relative_to(base) for p in base.rglob("*") if p.is_file()}


def check_tools(args):
    records = []
    for mode in MODES:
        root = getattr(args, mode)
        router = root / "gowin-area"
        record = json.loads((router / "build.json").read_bytes())
        if digest(router / ("fpgaflow-gowin" + EXE)) != record.pop("sha256"):
            raise ValueError(f"Bad router hash in {root}")
        for patch in PATCHES[args.change]:
            if mode == "candidate":
                if record["patches"].pop(patch, None) != digest(ROOT / "patches/nextpnr-gowin" / patch):
                    raise ValueError(f"Unexpected candidate patch {patch}")
            elif patch in record["patches"]:
                raise ValueError(f"Previous router already includes {patch}")
        records.append(record)
    if records[0] != records[1]:
        raise ValueError("Other router build inputs differ")
    subdirs = ["bin", "lib", "share", "gowin-pack", "gowin-25a", "gowin-1p5"]
    if args.change in ("placement", "fanout"):
        subdirs += ["gowin-gw1n-9c", "gowin-gw2a-18c"]
    for subdir in subdirs:
        before, after = (getattr(args, mode) / subdir for mode in MODES)
        inputs = files(before)
        if inputs != files(after):
            raise ValueError(f"Different input files under {subdir}")
        for file in inputs:
            a, b = before / file, after / file
            if not a.samefile(b) and digest(a) != digest(b):
                raise ValueError(f"Different input file {subdir}/{file}")


def design_digest(path, toolchain):
    # Different toolchain roots appear in source annotations and path reports.
    # check_tools verifies all their inputs, including the Yosys libraries.
    data = json.loads(path.read_bytes())
    if path.name == "post_pnr.json":
        del data["modules"]["top"]["settings"]["cst.filename"]
    text = json.dumps(data, sort_keys=True, separators=(",", ":"))
    library = json.dumps(str(toolchain / "bin") + os.sep + "../share/yosys/")[1:-1]
    return hashlib.sha256(text.replace(library, "$YOSYS/").encode()).hexdigest()


def trial(args, family, top, mode, sample):
    die, part = TARGETS[family]
    folder = args.work / family / top
    dest = folder / f"{mode}-{sample}"
    dest.mkdir(parents=True)
    src = top + ".v"
    shutil.copyfile(ROOT / "designs" / DESIGNS[top] / src, dest / src)
    freq = 100 if top == "counter" else 50
    cmd = [args.cli, "build", src, "--top", top, "--device", die + ":" + part,
           "--freq", str(freq), "--objective", args.objective, "--seeds", "1", "--rebuild", "-o", "out"]
    pins = folder / "previous-0/out/pins.cst"
    if sample:
        shutil.copyfile(pins, dest / "pins.cst")
        cmd.append("pins.cst")
        if not args.checked:
            cmd.append("--no-check")
    else:
        cmd.append("--auto-pins")
    tmp = str(short(dest))
    env = dict(os.environ, FPGAFLOW_TOOLCHAIN=str(getattr(args, mode)), FPGAFLOW_GOWIN=str(args.suite),
               FPGAFLOW_GOWIN_PACKER="optimized", TMP=tmp, TEMP=tmp, TMPDIR=tmp, PYTHONDONTWRITEBYTECODE="1")
    seconds = run(cmd, dest, "build.log", env, (3,) if sample and not args.checked else (0,))
    return inspect(args, family, top, mode, sample, seconds)


def inspect(args, family, top, mode, sample, seconds):
    die, part = TARGETS[family]
    folder = args.work / family / top
    pins = folder / "previous-0/out/pins.cst"
    out = folder / f"{mode}-{sample}" / "out"
    freq = 100 if top == "counter" else 50
    tools = getattr(args, mode)
    values = measure(out, die, part, digest(pins), checked=args.checked or not sample, native=True)
    info = json.loads((out / "flow.json").read_bytes())
    [seed] = info["seeds"]
    if args.objective == "fast-build" and not any(n.startswith("Gowin Fast build") for n in info["notes"]):
        raise ValueError(f"Fast build was not selected in {out}")
    if (seed["seed"] != 1 or seed["rc"] != "0" or values["target"] != freq or info["verification_reused"]
            or (sample and not args.checked and any(info[k]["state"] != "not run" for k in ("check", "formal")))):
        raise ValueError(f"Unexpected settings in {out}")
    return dict(family=family, top=top, mode=mode, sample=sample, seconds=round(seconds, 6),
                route_s=round(seed["seconds"], 6), simulation=info["check"]["state"],
                formal=info["formal"]["state"], die=die, part=part, routing=seed["routing"], **values,
                synth=design_digest(out / "synth.json", tools), route=design_digest(out / "post_pnr.json", tools),
                report=design_digest(out / "route.report.json", tools))


def summarize(rows, repetitions, *, checked=False):
    grouped = {}
    for row in rows:
        case = (row["family"], row["top"])
        group = grouped.setdefault(case, {})
        key = (row["mode"], int(row["sample"]))
        if key in group:
            raise ValueError(f"Duplicate {case} {key}")
        group[key] = row
    if set(grouped) != {(f, top) for f in TARGETS for top in DESIGNS}:
        raise ValueError("Wrong design matrix")
    summary = []
    for (family, top), group in grouped.items():
        if set(group) != {(m, i) for m in MODES for i in range(repetitions + 1)}:
            raise ValueError(f"Incomplete samples for {family} {top}")
        first = group["previous", 0]
        for (mode, sample), row in group.items():
            state = "not run" if sample and not checked else "pass"
            if row["simulation"] != state or row["formal"] != state:
                raise ValueError(f"Wrong verification status for {family} {top} {mode} {sample}")
            for key in ("die", "part", "routing", "mhz", "target", "lut4", "dff", "alu", "dsp",
                        "image", "cst", "synth", "route", "report"):
                if row[key] != first[key]:
                    raise ValueError(f"{key} changed for {family} {top} {mode} {sample}")
        entry = dict(family=family, top=top)
        for key, prefix in (("seconds", ""), ("route_s", "route_")):
            times = []
            for mode in MODES:
                values = [float(group[mode, i][key]) for i in range(1, repetitions + 1)]
                if not all(math.isfinite(v) and v > 0 for v in values):
                    raise ValueError("Invalid time")
                times.append(median(values))
                entry[prefix + mode + "_s"] = round(times[-1], 6)
            entry[prefix + "speedup"] = round(times[0] / times[1], 5)
        summary.append(entry)
    return summary


def pico_source():
    """Single tile of the in-tree RV32IM benchmark, including its firmware."""
    src = ROOT / "designs/multi_rv2_ecp5"
    tile = (src / "multi_rv2.v").read_text(encoding="utf8")
    include = '`include "fw_init.vh"'
    cores = "`define NCORES 2"
    if tile.count(include) != 1 or tile.count(cores) != 1:
        raise ValueError("Unexpected multi_rv2 source")
    fw = (ROOT / "lib/fw/fw_init.vh").read_text(encoding="utf8")
    top = tile.replace(cores, "`define NCORES 1").replace(include, fw)
    return ((src / "picorv32.v").read_text(encoding="utf8") + "\n" + top).encode("utf8")


def pico_replay(args):
    """Keep the exact same synthesis and CST for both external routers."""
    if args.change != "fanout" or args.checked:
        raise ValueError("Pico replay compares only placement and routing. Use --change fanout without --checked.")
    die, part = TARGETS["gw2a"]
    work = args.work
    rtl = work / "multi_rv.v"
    rtl.write_bytes(pico_source())
    temp = str(short(work))
    env = dict(os.environ, FPGAFLOW_TOOLCHAIN=str(args.previous), FPGAFLOW_GOWIN=str(args.suite),
               FPGAFLOW_GOWIN_PACKER="optimized", TMP=temp, TEMP=temp, TMPDIR=temp, PYTHONDONTWRITEBYTECODE="1")
    cmd = [args.cli, "build", rtl.name, "--top", "multi_rv", "--device", die + ":" + part,
           "--freq", "50", "--seeds", "1", "--objective", args.objective, "--auto-pins",
           "--rebuild", "--no-check", "-o", "out"]
    run(cmd, work, "prepare.log", env, (3,))
    out = work / "out"
    synth, cst = out / "synth.json", out / "pins.cst"
    measure(out, die, part, digest(cst), native=True)
    chip = args.suite / f"share/nextpnr/himbaechel/gowin/chipdb-{die}.bin"
    # Both replay runs use one input path and the exact same constraints.
    env["FPGAFLOW_COMPACT_JSON"] = "1"
    rows = []
    for seed in (1, 2):
        for mode in (MODES if seed == 1 else MODES[::-1]):
            folder = work / f"{mode}-{seed}"
            folder.mkdir()
            exe = getattr(args, mode) / "gowin-area" / ("fpgaflow-gowin" + EXE)
            cmd = [exe, "--json", synth, "--chipdb", chip, "--device", part, "--vopt", "family=" + die,
                   "--vopt", "cst=" + str(cst), "--report", "report.json", "--freq", "50", "--seed", str(seed),
                   "--timing-allow-fail", "--write", "post_pnr.json"]
            elapsed = run(cmd, folder, "route.log", env)
            report = json.loads((folder / "report.json").read_bytes())
            [clock] = report["fmax"].values()
            if clock["constraint"] != 50 or not math.isfinite(clock["achieved"]) or clock["achieved"] <= 0:
                raise ValueError("Missing clock estimate")
            if seed == 1 and digest(folder / "report.json") != digest(out / "route.report.json"):
                raise ValueError("First seed differs from the original build")
            rows.append(dict(mode=mode, seed=seed, part=part, objective=args.objective,
                             seconds=round(elapsed, 6), mhz=round(clock["achieved"], 3),
                             lut4=report["utilization"]["LUT4"]["used"], rtl=digest(rtl),
                             pins=digest(cst), synth=digest(synth), chip=digest(chip), router=digest(exe),
                             route=digest(folder / "post_pnr.json"), report=digest(folder / "report.json")))
        for field in ("mhz", "lut4", "route", "report"):
            if rows[-1][field] != rows[-2][field]:
                raise ValueError(f"PicoRV32 seed {seed} changed {field}")
        print(f"PicoRV32 seed {seed} matched", flush=True)
    with (work / "fanout_pico.csv").open("x", newline="", encoding="utf8") as stream:
        writer = csv.DictWriter(stream, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("cli", "suite", "previous", "candidate", "work"):
        parser.add_argument("--" + name, required=True, type=lambda value: Path(value).resolve())
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--objective", choices=("minimum-area", "fast-build"), default="minimum-area")
    parser.add_argument("--change", choices=PATCHES, default="indexed")
    parser.add_argument("--checked", action="store_true", help="Run simulation and formal checks on measured builds too")
    parser.add_argument("--pico", action="store_true", help="Replay one RV32IM tile on GW2A at seeds 1 and 2")
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("At least one measured pair is required")
    check_tools(args)
    args.work.mkdir(parents=True)
    if args.pico:
        pico_replay(args)
        return
    prefix = "router" if args.change == "indexed" else args.change
    rows = []
    with (args.work / f"{prefix}_trials.csv").open("w", newline="", encoding="utf8") as stream:
        for family in TARGETS:
            for top in DESIGNS:
                for sample in range(args.repetitions + 1):
                    for mode in (MODES[::-1] if sample % 2 else MODES):
                        row = trial(args, family, top, mode, sample)
                        if not rows:
                            writer = csv.DictWriter(stream, list(row), lineterminator="\n")
                            writer.writeheader()
                        writer.writerow(row)
                        stream.flush()
                        rows.append(row)
                print(family, top, flush=True)
    results = summarize(rows, args.repetitions, checked=args.checked)
    with (args.work / f"{prefix}_summary.csv").open("w", newline="", encoding="utf8") as stream:
        writer = csv.DictWriter(stream, list(results[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    for key in ("speedup", "route_speedup"):
        print(key, geometric_mean(row[key] for row in results))


if __name__ == "__main__":
    main()
