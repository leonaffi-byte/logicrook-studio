#!/usr/bin/env python3
"""Verify two optimized routers with the same CLI and prepared delay tables."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import compare_series7_router as comparison


def check(args):
    routers = comparison.router_pair(args.baseline, args.candidate)
    comparison.check_libraries(args.baseline, args.candidate)
    cli = comparison.digest(args.cli)
    cases = list(comparison.cases("installed"))

    def run(case):
        pair = []
        for mode, router in (("baseline", routers["previous"]), ("candidate", routers["fresh"])):
            # Each toolchain has its own tables. Use the prepared-table check
            # on both and the existing proof path for simulation and readback.
            work = args.work / mode
            opts = SimpleNamespace(cli=args.cli, openxc7=args.openxc7, work=work,
                                   toolchain=getattr(args, mode))
            row = comparison.build(opts, case, "fresh", "proof", router)
            out = work.joinpath(*case, "fresh", "proof", "out")
            flow = json.loads((out / "flow.json").read_bytes())
            if flow["timing"]["state"] != "met":
                raise ValueError(f"Timing target missed in {out}")
            evidence = {k: v for k, v in row.items()
                        if k not in (*comparison.METRICS, "sample", "mode", "router")}
            if pair:
                changed = [k for k, v in evidence.items() if v != pair[0][k]]
                if changed:
                    raise ValueError(f"Different results for {case} in {changed}")
            pair.append(dict(evidence, cli=cli, router=router, mode=mode, simulation=flow["check"]["state"],
                             formal=flow["formal"]["state"], readback="match"))
        return pair

    args.work.mkdir(parents=True)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pairs = list(pool.map(run, cases))
    if comparison.digest(args.cli) != cli or comparison.router_pair(args.baseline, args.candidate) != routers:
        raise ValueError("Tools changed during comparison")
    with (args.work / "placement_checks.csv").open("x", encoding="utf8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(pairs[0][0]), lineterminator="\n")
        writer.writeheader()
        for pair in pairs:
            writer.writerows(pair)
    print(f"Verified {len(pairs)} pairs across {len(comparison.PARTS)} families")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("cli", "openxc7", "baseline", "candidate", "work"):
        parser.add_argument("--" + name, required=True, type=lambda s: Path(s).resolve())
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    check(args)
