#!/usr/bin/env python3
"""Replay 7-series netlists to compare placement or routing implementations."""
import argparse
import csv
import hashlib
import json
import math
from statistics import geometric_mean
from pathlib import Path
import os
import re
import shutil
import subprocess
import time

from analyze_artix7 import placements
from benchmark_artix7 import resources

ARTIX = ("xc7a35tcpg236-1", "xc7a50t")
KINTEX = ("xc7k70tfbg484-1", "xc7k70t")
CASES = {
    "multi_rv": ARTIX,
    "aes": ARTIX,
    "jpeg_idct": KINTEX,
    "pythondata-cpu-vexriscv": KINTEX,
    "sha512": ARTIX,
}
INPUTS = ("route_input.json", "pins.xdc", "s1.delay")
FIELDS = ("case part seed mode status seconds budget_s packed mhz sites lut ff carry dsp bram "
          "captures launches netlist pins delays chipdb router fasm").split()


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def coverage(cells, nets):
    """Count DSPs with synchronous captures and DSP-driven endpoints in the timing report."""
    dsps = {k: c["parameters"] for k, c in cells.items() if c["type"] == "DSP48E1_DSP48E1"}
    captures, launches = set(), set()
    for net in nets:
        if not net["event"].startswith("posedge "):
            continue
        for ep in net["endpoints"]:
            if ep["event"] != net["event"] or ep["delay"][1] <= 0:
                continue
            if net["driver"] in dsps and re.fullmatch(r"P\d+", net["port"]):
                launches.add(net["driver"])
            if ep["cell"] in dsps and re.fullmatch(r"[AB]\d+", ep["port"]):
                p = dsps[ep["cell"]]
                # An unregistered operand has a path through to P, not a setup check.
                if not any(int(p[k], 2) for k in (ep["port"][0] + "REG", "MREG", "PREG")):
                    raise ValueError("Transparent operand appeared as a register endpoint")
                captures.add(ep["cell"])
    if captures != set(dsps) or (dsps and not launches):
        raise ValueError(f"DSP timing coverage: {len(captures)}/{len(dsps)} captures, {len(launches)} launches")
    return len(captures), len(launches)


def sample(args, case, seed, mode, *, placer_flags=()):
    part, die = CASES[case]
    exe = getattr(args, mode)
    chip = args.openxc7 / f"share/nextpnr/himbaechel/xilinx/chipdb-{die}.bin"
    source = args.inputs / case
    folder = args.work / case / str(seed) / mode
    folder.mkdir(parents=True)
    for name in INPUTS[1:]:
        shutil.copyfile(source / name, folder / name)
    row = dict(case=case, part=part, seed=seed, mode=mode, budget_s=args.timeout,
               netlist=sha(source / INPUTS[0]), pins=sha(folder / INPUTS[1]),
               delays=sha(folder / INPUTS[2]), chipdb=sha(chip), router=sha(exe))
    cmd = [exe, "--chipdb", chip, "--json", source / INPUTS[0], "-o", "delay-matrix=s1.delay",
           "--device", part, "-o", "xdc=pins.xdc", "-o", "fasm=s1.fasm", "--report", "route.report.json",
           "--freq", "50", "--seed", str(seed), "--timing-allow-fail", "--write", "post_pnr.json",
           "--placer-heap-alpha", "0.8", "--placer-heap-critexp", "3", "--router2-alt-weights",
           "--detailed-timing-report"]
    fast = mode == "candidate" or args.compare_routing
    if fast:
        cmd += ["-o", "fast-build=1"]
    cmd.extend(placer_flags)
    log = folder / "route.log"
    with log.open("wb") as out:
        start = time.perf_counter()
        try:
            subprocess.run(cmd, cwd=folder, stdout=out, stderr=subprocess.STDOUT, check=True,
                           env=dict(os.environ, FPGAFLOW_COMPACT_JSON="1"), timeout=args.timeout)
        except subprocess.TimeoutExpired:
            return dict(row, status="timeout", seconds=round(time.perf_counter() - start, 3))
        row.update(seconds=round(time.perf_counter() - start, 3), status="ok")
    if sha(folder / INPUTS[2]) != row["delays"]:
        raise ValueError(f"Delay table changed during {folder}")
    report = json.loads((folder / "route.report.json").read_bytes())
    row.update(resources(report))
    path = folder / "post_pnr.json"
    cells = json.loads(path.read_bytes())["modules"]["top"]["cells"]
    packed = len(cells)
    text = log.read_text(encoding="utf8", errors="replace")
    adaptive = fast and packed >= 4096
    if ("Fast build:" in text) != adaptive:
        raise ValueError(f"Unexpected placement profile in {log}")
    if adaptive:
        alpha, power = ("0.10", 2) if packed >= 8192 else ("0.80", 3)
        if f"Fast build: {packed} packed cells, HeAP alpha {alpha}, exponent {power}," not in text:
            raise ValueError(f"Incorrect placement settings in {log}")
    if row["dsp"] and f'DSP48E1 timing: {row["dsp"]} slices, 0 cascades' not in text:
        raise ValueError(f"Incomplete multiplier timing in {log}")
    captures, launches = coverage(cells, report["detailed_net_timings"])
    if captures != row["dsp"]:
        raise ValueError(f"Wrong number of DSPs in {path}")
    return dict(row, packed=packed, captures=captures, launches=launches,
                fasm=sha(folder / "s1.fasm"), sites=placements(path, row["lut"]))


def check_pair(rows):
    if sorted(r["mode"] for r in rows) != ["baseline", "candidate"]:
        raise ValueError("Expected one baseline and one candidate")
    for key in "case part seed budget_s netlist pins delays chipdb".split():
        if rows[0][key] != rows[1][key]:
            raise ValueError(f"Unmatched {key}")
    if any(r["status"] == "timeout" for r in rows):
        return
    for key in "packed lut ff carry dsp bram".split():
        if rows[0][key] != rows[1][key]:
            raise ValueError(f"Different packed resource count for {key}")
    if int(rows[0]["packed"]) < 4096 and rows[0]["fasm"] != rows[1]["fasm"]:
        raise ValueError("Small-design route changed")


def identical_route(work, case, seed):
    folder = work / case / str(seed)
    for name in ("s1.fasm", "post_pnr.json", "route.report.json"):
        if sha(folder / "baseline" / name) != sha(folder / "candidate" / name):
            raise ValueError(f"Route changed for {case} seed {seed} in {name}")


def routing_summary(data):
    """Audit an exact-output replay before aggregating paired wall times."""
    if len(data) != 4 * len(CASES):
        raise ValueError("Expected both seeds and both binaries for each design")
    for mode in ("baseline", "candidate"):
        binaries = {r["router"] for r in data if r["mode"] == mode}
        if len(binaries) != 1 or not re.fullmatch("[0-9a-f]{64}", next(iter(binaries))):
            raise ValueError(f"Expected one router per mode in {mode}")
    # Older saved comparisons predate placement breakdowns. Require complete
    # stage data if any row contains it. Strict legalisation is part of HeAP.
    stages = ("heap_s", "legal_s", "refine_s")
    has_stages = any(k in row for row in data for k in stages)
    # Keep the earlier route-only and placement-only CSV formats readable.
    has_solver = any("solve_s" in row for row in data)
    if has_solver and not has_stages:
        raise ValueError("Equation time requires placement times")
    placement = []
    equations = []
    ratios = []
    for case, (part, _) in CASES.items():
        for seed in ("1", "2"):
            pair = sorted((r for r in data if r["case"] == case and str(r["seed"]) == seed),
                          key=lambda row: row["mode"])
            check_pair(pair)
            a, b = pair
            if a["part"] != part or any(r["status"] != "ok" for r in pair):
                raise ValueError(f"Invalid route for {case} seed {seed}")
            for field in ("mhz", "sites", "captures", "launches", "fasm", "design", "report", "iterations"):
                if a[field] != b[field]:
                    raise ValueError(f"Different {field} for {case} seed {seed}")
            for field in ("netlist", "pins", "delays", "chipdb", "fasm", "design", "report"):
                if not re.fullmatch("[0-9a-f]{64}", a[field]):
                    raise ValueError(f"Invalid {field} hash for {case} seed {seed}")
            for row in pair:
                if not (0 < float(row["router_s"]) <= float(row["seconds"]) < math.inf
                        and int(row["iterations"]) > 0):
                    raise ValueError(f"Invalid timing for {case} seed {seed}")
                if has_stages:
                    heap, legal, refine = (float(row.get(k) or "nan") for k in stages)
                    if not (0 <= legal <= heap and heap > 0 and refine >= 0
                            and heap + refine + float(row["router_s"]) <= float(row["seconds"]) + 0.02):
                        raise ValueError(f"Invalid placement times for {case} seed {seed}")
                    if has_solver:
                        solve = float(row.get("solve_s") or "nan")
                        # Both components are included in HeAP, rounded to centiseconds.
                        if not (0 < solve <= heap and solve + legal <= heap + 0.02):
                            raise ValueError(f"Invalid equation time for {case} seed {seed}")
            if has_solver:
                equations.append(float(a["solve_s"]) / float(b["solve_s"]))
            if has_stages:
                old, new = (float(r["heap_s"]) + float(r["refine_s"]) for r in pair)
                placement.append(old / new)
            ratios.append((float(a["seconds"]) / float(b["seconds"]),
                           float(a["router_s"]) / float(b["router_s"])))
    place_route, router = (geometric_mean(values) for values in zip(*ratios))
    detail = f"placement {geometric_mean(placement):.3f}x | " if placement else ""
    if equations:
        detail += f"equations {geometric_mean(equations):.3f}x | "
    return (f"{len(ratios)} matched pairs | place and route {place_route:.3f}x | {detail}"
            f"Router2 {router:.3f}x | {sum(v > 1 for v, _ in ratios)} faster overall")


def routing_results(work):
    """Summarize matched routes only after checking all output digests."""
    with (work / "samples.csv").open(encoding="utf8", newline="") as src:
        inputs = list(csv.DictReader(src))
    if len(inputs) != 4 * len(CASES):
        raise ValueError("Expected two seeds and two routers per case")
    data = []
    for case in CASES:
        for seed in ("1", "2"):
            pair = sorted((r for r in inputs if r["case"] == case and r["seed"] == seed), key=lambda r: r["mode"])
            check_pair(pair)
            if any(r["status"] != "ok" for r in pair):
                raise ValueError(f"Incomplete comparison for {case} seed {seed}")
            identical_route(work, case, seed)
            folder = work / case / seed
            for row in pair:
                trial = folder / row["mode"]
                log = (trial / "route.log").read_text(encoding="utf8", errors="replace")
                [seconds] = re.findall(r"Router2 time ([0-9.]+)s", log)
                [heap] = re.findall(r"HeAP Placer Time: ([0-9.]+)s", log)
                [solve] = re.findall(r"of which solving equations: ([0-9.]+)s", log)
                [legal] = re.findall(r"strict legalisation: ([0-9.]+)s", log)
                [refine] = re.findall(r"SA placement time ([0-9.]+)s", log)
                data.append(dict(row, router_s=seconds, iterations=log.count("archfail="),
                                 heap_s=heap, solve_s=solve, legal_s=legal, refine_s=refine,
                                 design=sha(trial / "post_pnr.json"), report=sha(trial / "route.report.json")))
    summary = routing_summary(data)
    with (work / "routing.csv").open("x", encoding="utf8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(data[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(data)
    print(summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    replay_args = ("inputs", "openxc7", "baseline", "candidate", "work")
    for name in replay_args:
        parser.add_argument("--" + name, type=lambda s: Path(s).resolve())
    parser.add_argument("--audit-routing", type=Path, metavar="CSV",
                        help="check a saved routing comparison and report paired speed ratios")
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--compare-routing", action="store_true",
                        help="Enable Fast build on both routers and require byte-identical output")
    args = parser.parse_args()
    if args.audit_routing:
        with args.audit_routing.open(encoding="utf8", newline="") as src:
            print(routing_summary(list(csv.DictReader(src))))
        return
    for name in replay_args:
        if getattr(args, name) is None:
            parser.error(f"--{name} is required for replay")
    args.work.mkdir(parents=True)
    with (args.work / "samples.csv").open("x", encoding="utf8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        modes = ["baseline", "candidate"]
        for case in CASES:
            for seed in (1, 2):
                rows = []
                for mode in (modes if seed == 1 else reversed(modes)):
                    row = sample(args, case, seed, mode)
                    writer.writerow(row)
                    out.flush()
                    rows.append(row)
                    print(case, seed, mode, row["status"], row["seconds"], row.get("mhz"), flush=True)
                check_pair(rows)
                if args.compare_routing:
                    if any(r["status"] != "ok" for r in rows):
                        raise RuntimeError(f"Routing comparison timed out on {case}, seed {seed}")
                    identical_route(args.work, case, seed)
                if any(r["mode"] == "candidate" and r["status"] != "ok" for r in rows):
                    raise RuntimeError(f"New router timed out on {case}, seed {seed}")
    if args.compare_routing:
        routing_results(args.work)


if __name__ == "__main__":
    main()
