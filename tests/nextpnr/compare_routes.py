#!/usr/bin/env python3
"""Compare native Router1 builds at one fixed toolchain path, including every seed."""
import argparse
import os
from pathlib import Path
import re
import shutil
from statistics import median
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from benchmark_native import DEFAULTS, compare_netlists, compare_route_quality, compare_routes, measure


def stage_toolchain(source, target):
    """Share immutable chip data where possible. Executables are private copies."""
    share = source / "share"

    def stage(src, dst):
        if share in Path(src).parents and not Path(src).is_symlink():
            try:
                os.link(src, dst)
                return dst
            except OSError:
                pass
        return shutil.copy2(src, dst)

    shutil.copytree(source, target, copy_function=stage)


def phase_times(report, scratch, *, heap_times=False):
    """Add per-worker timings. Concurrent seeds overlap in wall time."""
    run = Path(report["bitstream"]).resolve().parent
    if scratch.resolve() not in run.parents:
        raise RuntimeError(f"Build escaped the isolated run directory: {run}")
    if not report["seeds"] or any(s["rc"] != "0" for s in report["seeds"]):
        raise RuntimeError("Every seed must finish successfully")
    phases = ["SA placement time", "Router1 time"]
    if heap_times:
        phases.extend(["HeAP Placer Time:", "solving equations:"])
    times = [0.0] * len(phases)
    for row in report["seeds"]:
        log = run / f"s{row['seed']}.log"
        text = log.read_text(encoding="utf-8", errors="replace")
        for i, phase in enumerate(phases):
            matches = re.findall(rf"{re.escape(phase)} ([0-9.]+)s", text)
            if not matches:
                raise RuntimeError(f"Missing {phase} time in {log}")
            times[i] += sum(map(float, matches))
    return times


def measure_variant(cli, project, dest, env, effort, require_met, repeats, *, heap_times=False):
    options = ("--effort", effort)
    # Only a verified fresh build can populate the cache for a repeat.
    mode = "fresh" if require_met or repeats else "fast-control"
    wall, report = measure(cli, project, dest, mode, env, options)
    times = [wall, *phase_times(report, dest.parent, heap_times=heap_times)]
    if repeats:
        samples = []
        seen = {Path(report["bitstream"]).resolve().parent}
        for _ in range(repeats):
            elapsed, hit = measure(cli, project, dest, "repeat", env, options)
            compare_routes(report, hit, project.name)
            current = Path(hit["bitstream"]).resolve().parent
            if current in seen or dest.parent.resolve() not in current.parents:
                raise RuntimeError(f"Expected a new isolated run for {project.name}")
            seen.add(current)
            samples.append(elapsed)
        times.append(median(samples))
    return report, times


def compare(cli, baseline, candidate_bin, designs, *, compare_clocks=False, effort="default", repeats=0,
            allow_existing_miss=False, heap_times=False):
    if allow_existing_miss and (not compare_clocks or repeats):
        raise ValueError("Comparing missed targets requires --compare-clocks and no repeats")
    if repeats < 0:
        raise ValueError("Repeat count must be non-negative")
    suffix = ".exe" if os.name == "nt" else ""
    names = [f"fpgaflow-pnr-{arch}{suffix}" for arch in ("ice40", "ecp5", "machxo2", "nexus")]
    bins = [baseline / "bin", candidate_bin]
    for folder in bins:
        for name in names:
            if not (folder / name).is_file():
                raise FileNotFoundError(folder / name)
    columns = ["Build", "SA placement", "Router"]
    if heap_times:
        columns += ["HeAP", "Solve (in HeAP)"]
    if repeats:
        columns.append("Median repeat")
    totals = [0.0] * (2 * len(columns))
    count = 0
    with tempfile.TemporaryDirectory(prefix="pnr-") as lab:
        tools = Path(lab) / "toolchain"
        stage_toolchain(baseline, tools)
        extra = "".join(f"  {phase} old/new (s)" for phase in columns)
        if compare_clocks:
            extra += "  Best clock old/new (MHz)"
        if allow_existing_miss:
            extra += "  Timing old/new"
        print("Design  Seeds" + extra)
        for index, design in enumerate(designs):
            project = ROOT / "designs" / design
            if Path(design).name != design or not (project / "design.cfg").is_file():
                raise ValueError(f"Unknown design: {design}")
            with tempfile.TemporaryDirectory(dir=lab) as work:
                env = dict(os.environ, TEMP=work, TMP=work, TMPDIR=work, FPGAFLOW_TOOLCHAIN=str(tools))
                if repeats:
                    env.pop("FPGAFLOW_NO_CACHE", None)
                reports = {}
                times = {}
                # Yosys writes library paths into the netlist. Hold the toolchain
                # directory fixed and swap only the four private router files.
                require_met = compare_clocks and not allow_existing_miss
                for i in (index % 2, 1 - index % 2):
                    for name in names:
                        shutil.copy2(bins[i] / name, tools / "bin" / name)
                    reports[i], times[i] = measure_variant(
                        cli, project, Path(work) / str(i), env, effort, require_met, repeats, heap_times=heap_times)
                clocks = ()
                if compare_clocks:
                    clocks = compare_route_quality(reports[0], reports[1], design,
                                                   allow_existing_miss=allow_existing_miss)
                else:
                    compare_netlists(reports[0], reports[1], design)
                row = [value for pair in zip(times[0], times[1]) for value in pair]
                seeds = len(reports[0]["seeds"])
                count += seeds
                totals = [a + b for a, b in zip(totals, row)]
                status = [reports[i]["timing"]["state"] for i in (0, 1)] if allow_existing_miss else []
                print(design, seeds, *(f"{v:.3f}" for v in row), *(f"{v:.2f}" for v in clocks), *status, flush=True)
    print("Total", count, *(f"{v:.3f}" for v in totals))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cli", type=Path, help="native fpgaflow executable")
    parser.add_argument("baseline", type=Path, help="installed toolchain directory containing bin and share")
    parser.add_argument("candidate_bin", type=Path, help="directory containing four updated fpgaflow-pnr-* binaries")
    parser.add_argument("designs", nargs="*", default=DEFAULTS)
    parser.add_argument("--effort", choices=("fast", "default", "high"), default="default",
                        help="run both backends with the same Studio effort preset (default is Normal)")
    parser.add_argument("--heap-times", action="store_true",
                        help="also total each seed's analytical placement and equation solver times")
    parser.add_argument("--compare-clocks", action="store_true",
                        help="allow rerouting, require verified builds with the same inputs and no loss of best clock")
    parser.add_argument("--allow-existing-miss", action="store_true",
                        help="with --compare-clocks, also compare designs already missing timing and show both verdicts")
    parser.add_argument("--repeats", type=int, default=0, metavar="N",
                        help="verify N unchanged builds after each verified fresh build and report median times")
    args = parser.parse_args()
    if args.allow_existing_miss and (not args.compare_clocks or args.repeats):
        parser.error("--allow-existing-miss requires --compare-clocks and no repeats")
    if args.repeats < 0:
        parser.error("--repeats must be non-negative")
    compare(args.cli.resolve(strict=True), args.baseline.resolve(strict=True),
            args.candidate_bin.resolve(strict=True), args.designs, compare_clocks=args.compare_clocks,
            effort=args.effort, repeats=args.repeats, allow_existing_miss=args.allow_existing_miss,
            heap_times=args.heap_times)
