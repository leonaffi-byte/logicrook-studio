#!/usr/bin/env python3
"""Compare two 7-series routers in fresh LogicRook builds with and without a measured delay table."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
from statistics import median
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from benchmark_artix7 import DESIGNS, PART, run, router_pair
from benchmark_series7 import PARTS, stats, validate
from analyze_artix7 import check_cross_assembly

# One counter per graph, including the optional small, extended I/O and Kintex databases.
COLD = """xc7a12tcpg238-1 xc7a15tcpg236-1 xc7a75tcsg324-1 xc7a200tfbg484-1
xc7s6cpga196-1 xc7s25csga225-1 xc7s50csga324-1 xc7s75fgga484-1
xc7k70tfbg484-1 xc7k160tfbg484-1 xc7k325tfbg676-1 xc7k355tffg901-1 xc7k410tfbg676-1 xc7k420tffg1156-1
xc7z007sclg225-1 xc7z012sclg485-1 xc7z014sclg400-1 xc7z030fbg484-1 xc7z035fbg676-1 xc7z100ffg1156-1""".split()
METRICS = ("elapsed_s", "pnr_s", "measure_s", "route_s")
ROUTERS = ("previous", "fresh")


def cases(group=None):
    if group == "installed":
        for part in PARTS.values():
            for top in DESIGNS:
                yield part, top, "fast-build", "installed"
        return
    for part in COLD:
        yield part, "counter", "performance", "cold"
    for part in PARTS.values():
        for top in DESIGNS:
            yield part, top, "fast-build", "warm"
    for objective in ("performance", "fast-build"):
        yield PART, "multi_rv", objective, "warm"


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def check_libraries(previous, updated):
    """Normalize source locations only after checking the installed FPGA library."""
    def library(toolchain):
        root = toolchain / "share/yosys"
        return {file.relative_to(root): digest(file) for file in root.rglob("*") if file.is_file()}

    expected = library(previous)
    if not any(path.parts[0] == "xilinx" for path in expected) or expected != library(updated):
        raise ValueError("Missing or different Xilinx library")


def netlist_digest(path, toolchain):
    # The same Yosys cells have absolute source locations in separate installations.
    # Retain file names, line numbers, logic, placement and all other metadata.
    data = path.read_bytes()
    prefix = str(toolchain / "bin") + os.sep + "../share/yosys/"
    # Yosys also embeds the path in generated identifiers, escaping spaces as $20.
    encoded = json.dumps(prefix, ensure_ascii=False)[1:-1].encode()
    data = data.replace(encoded, b"@YOSYS@/").replace(encoded.replace(b" ", b"$20"), b"@YOSYS@/")
    return hashlib.sha256(data).hexdigest()


def build(args, case, mode, sample, router):
    part, top, objective, cache = case
    base = args.work / part / top / objective / cache / mode
    folder = base / str(sample)
    folder.mkdir(parents=True)
    temp = base if cache == "warm" else folder
    toolchain = args.previous_toolchain if mode == "previous" else args.toolchain
    proof = sample == "proof"
    env = dict(os.environ, FPGAFLOW_OPENXC7=str(args.openxc7), OPENXC7_PYTHON=sys.executable,
               FPGAFLOW_TOOLCHAIN=str(toolchain), FPGAFLOW_OPENXC7_ROUTER="optimized",
               FPGAFLOW_OPENXC7_ASSEMBLER="compare" if proof else "auto",
               TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp))
    env.pop("FPGAFLOW_NO_CACHE", None)
    source = folder / (top + ".v")
    if top == "multi_rv":
        src = ROOT / "designs/rv32i_ecp5"
        wrapper = (src / "rv32i.v").read_bytes()
        include = b'`include "fw_init_rv32i.vh"'
        if wrapper.count(include) != 1:
            raise ValueError("Unexpected firmware include")
        firmware = (ROOT / "lib/fw/fw_init_rv32i.vh").read_bytes()
        source.write_bytes((src / "picorv32.v").read_bytes() + b"\n" + wrapper.replace(include, firmware))
        pins = ROOT / "results/artix7/multi_rv.xdc"
    else:
        source.write_bytes((ROOT / "designs" / DESIGNS[top] / source.name).read_bytes())
        pins = "--auto-pins"
    cmd = [args.cli, "build", source.name, pins, "--device", part, "--top", top,
           "--freq", "100" if top == "counter" else "50", "--seeds", "1", "--rebuild",
           "--objective", objective, "-o", "out"]
    elapsed = run(cmd if proof else cmd + ["--no-check"], folder, "build.log", env, (0,) if proof else (3,))
    return inspect_trial(args, case, mode, str(sample), router, elapsed)


def inspect_trial(args, case, mode, sample, router, elapsed):
    part, top, objective, cache = case
    folder = args.work / part / top / objective / cache / mode / sample
    source = folder / (top + ".v")
    toolchain = args.previous_toolchain if mode == "previous" else args.toolchain
    proof = sample == "proof"
    out = folder / "out"
    info = validate(out, part, objective == "fast-build")
    log = (out / "best.log").read_text(encoding="utf8")
    packed = (out / "pack.log").read_text(encoding="utf8")
    if (info["selected_seed"] != 1 or len(info["seeds"]) != 1 or "Image readback matched" not in packed
            or not any(n.startswith("LogicRook optimized") and "router" in n for n in info["notes"])):
        raise ValueError(f"Missing seed, accelerated router or readback in {folder}")
    if proof:
        if (info["verdict"] != "Verified" or info["verification_reused"]
                or info["formal"]["state"] != "pass" or info["check"]["state"] != "pass"):
            raise ValueError(f"Missing verification in {folder}")
        check_cross_assembly(packed, part)
    measured = re.findall(r"offsets measured from [0-9]+ sources in ([0-9.]+)s", log)
    loaded = "Delay matrix: loaded" in log
    expect_loaded = (cache == "warm" and sample != "0") or (cache == "installed" and mode == "fresh")
    if loaded != expect_loaded or len(measured) != int(not loaded):
        raise ValueError(f"Unexpected delay matrix use in {folder}")
    delay = Path(info["bitstream"]).parent / "s1.delay"
    return dict(part=part, top=top, objective=objective, cache=cache, mode=mode, sample=sample,
                elapsed_s=round(elapsed, 6), pnr_s=round(info["seeds"][0]["seconds"], 6),
                measure_s=float(measured[0]) if measured else 0,
                route_s=float(re.search(r"Router2 time ([0-9.]+)s", log)[1]), **stats(out),
                hdl=digest(source), pins=digest(out / "pins.xdc"), synth=netlist_digest(out / "synth.json", toolchain),
                mapped=netlist_digest(out / info["placement_input"], toolchain), delay=digest(delay),
                routed=netlist_digest(out / "post_pnr.json", toolchain), report=netlist_digest(out / "route.report.json", toolchain),
                fasm=digest(out / "design.fasm"), router=router)


def summarize(rows):
    """Require exact placement, report and payload agreement including the checked run."""
    skip = set(METRICS) | {"sample", "mode", "router"}
    def signature(r):
        return {k: v for k, v in r.items() if k not in skip}
    if not rows or any(signature(r) != signature(rows[0]) for r in rows):
        changed = {k for r in rows for k in signature(r) if r[k] != rows[0].get(k)}
        raise ValueError(f"Builds differ in {sorted(changed)}")
    if len(rows) < 5 or len(rows) % 2 != 1:
        raise ValueError("Missing measurement or proof")
    n = (len(rows) - 1) // 2
    expected = [(m, str(i)) for i in range(n) for m in (ROUTERS if i % 2 == 0 else reversed(ROUTERS))]
    if [(r["mode"], str(r["sample"])) for r in rows] != expected + [("fresh", "proof")]:
        raise ValueError("Missing measurement or unexpected sample order")
    versions = {m: {r["router"] for r in rows if r["mode"] == m} for m in ROUTERS}
    same = rows[0]["cache"] == "installed"
    if any(len(v) != 1 for v in versions.values()) or (versions["previous"] == versions["fresh"]) != same:
        raise ValueError("Unexpected router versions for this comparison")
    for r in rows:
        measured = r["cache"] == "cold" or str(r["sample"]) == "0"
        if same:
            measured = r["mode"] == "previous"
        if (r["cache"] not in ("cold", "warm", "installed") or measured != (float(r["measure_s"]) > 0)
                or not all(math.isfinite(float(r[k])) and float(r[k]) >= 0 for k in METRICS)):
            raise ValueError("Unexpected matrix timing")
    summary = {k: rows[0][k] for k in ("part", "top", "objective", "cache", "mhz", "sites", "image")}
    for mode in ROUTERS:
        samples = [r for r in rows if r["mode"] == mode and str(r["sample"]) not in ("0", "proof")]
        for key in METRICS:
            values = [float(r[key]) for r in samples]
            if key in ("elapsed_s", "pnr_s") and min(values) <= 0:
                raise ValueError("Invalid time")
            summary[mode + "_" + key] = median(values)
    return summary


def selected_cases(args):
    selected = [case for case in cases(args.group)
                if (not args.group or args.group == case[-1])
                and (not args.part or args.part == case[0])
                and (not args.top or case[1] in args.top)]
    if not selected:
        raise ValueError("No benchmark cases match these filters")
    return selected


def audit(args, hashes):
    """Re-read every exported build, including the checked runs and delay cache."""
    with (args.work / "trials.csv").open(encoding="utf8", newline="") as f:
        trials = list(csv.DictReader(f))
    with (args.work / "summary.csv").open(encoding="utf8", newline="") as f:
        summaries = list(csv.DictReader(f))
    expected = selected_cases(args)
    count = 2 * (args.repetitions + 1) + 1
    if len(summaries) != len(expected) or len(trials) != count * len(expected):
        raise ValueError("Incomplete benchmark")
    for i, case in enumerate(expected):
        rows = trials[i * count:(i + 1) * count]
        result = summarize(rows)
        if {k: str(v) for k, v in result.items()} != summaries[i]:
            raise ValueError(f"Summary mismatch for {case}")
        for row in rows:
            mode = row["mode"]
            actual = inspect_trial(args, case, mode, row["sample"], hashes[mode], float(row["elapsed_s"]))
            if {k: str(v) for k, v in actual.items()} != row:
                raise ValueError(f"Trial mismatch for {case}, {mode}, sample {row['sample']}")
    print(f"Verified {len(trials)} builds across {len(expected)} comparisons")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ["cli", "openxc7", "previous-toolchain", "toolchain", "work"]:
        parser.add_argument("--" + name, required=True, type=lambda x: Path(x).resolve())
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--group", choices=["cold", "warm", "installed"])
    parser.add_argument("--part", help="Only this complete order code")
    parser.add_argument("--top", action="append", help="Limit the designs, may be repeated")
    parser.add_argument("--audit", action="store_true", help="recheck the saved builds in an existing work folder")
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("Use at least one timed pair")
    installed = args.group == "installed"
    if installed and ((args.previous_toolchain / "xc7-delays").exists()
                      or not (args.toolchain / "xc7-delays").is_dir()):
        parser.error("Only the second toolchain should contain xc7-delays")
    hashes = router_pair(args.previous_toolchain, args.toolchain, same_router=installed)
    check_libraries(args.previous_toolchain, args.toolchain)
    if args.audit:
        audit(args, hashes)
        return
    args.work.mkdir(parents=True)
    with (args.work / "trials.csv").open("x", newline="", encoding="utf8") as raw, \
            (args.work / "summary.csv").open("x", newline="", encoding="utf8") as results:
        trials = overview = None
        for case in selected_cases(args):
            rows = []
            order = [(m, i) for i in range(args.repetitions + 1)
                     for m in (ROUTERS if i % 2 == 0 else reversed(ROUTERS))]
            for mode, sample in order + [("fresh", "proof")]:
                row = build(args, case, mode, sample, hashes[mode])
                rows.append(row)
                if trials is None:
                    trials = csv.DictWriter(raw, fieldnames=list(row), lineterminator="\n")
                    trials.writeheader()
                trials.writerow(row)
                raw.flush()
            result = summarize(rows)
            if overview is None:
                overview = csv.DictWriter(results, fieldnames=list(result), lineterminator="\n")
                overview.writeheader()
            overview.writerow(result)
            results.flush()
            print(*case, round(result["previous_elapsed_s"] / result["fresh_elapsed_s"], 3), flush=True)


if __name__ == "__main__":
    main()
