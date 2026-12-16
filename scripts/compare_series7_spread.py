#!/usr/bin/env python3
"""Check Fast build clock-enable placement with two LogicRook router installations."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from pathlib import Path
import re
import shutil
from types import SimpleNamespace

import compare_series7_enables as enables
import compare_series7_placement as placement
import compare_series7_router as routers

MODES = ("baseline", "candidate")
FLAGS = ("--placer-heap-beta", "0.38", "--placer-heap-timingweight", "5")
MARKER = "Fast build: spreading dense banks across columns."


def full_build(args, family, mode, hashes):
    folder = args.work / "verified" / family / mode
    kit = getattr(args, mode)
    part = enables.PARTS[family]
    if not args.audit:
        opts = SimpleNamespace(cli=args.cli, openxc7=args.openxc7, fast_build=True, rtl=args.rtl)
        enables.build(opts, folder, part, "cli", toolchain=kit)
        (folder / "router.sha256").write_text(hashes[mode], encoding="ascii")
    grid = enables.locations(args.openxc7 / "share/nextpnr/external/prjxray-db" / family
                             / enables.DIES[family] / "tilegrid.json")
    row, _ = enables.inspect(folder, family, mode, grid, fast=True)
    [out] = (folder / "fpgaflow_runs").glob("build_*")
    log = (out / "s1.log").read_text(encoding="utf8")
    if (row["cli"] != placement.sha(args.cli)
            or (folder / "router.sha256").read_text(encoding="ascii").strip() != hashes[mode]
            or ("Delay matrix: loaded" not in log) or ((MARKER in log) != (mode == "candidate"))
            or row["enabled_ff"] != 1469 or row["banks"] != 12 or row["max_load"] != 128):
        raise ValueError(f"Wrong tools, mapping or delay profile in {folder}")
    # Only absolute library path prefixes may differ between installations.
    for key, name in (("synth", "synth.json"), ("mapped", "route_input.json")):
        row[key] = routers.netlist_digest(out / name, kit)
    row["router"] = hashes[mode]
    row.pop("build_s")
    row.pop("route_s")
    row.pop("conversion_s")
    return row, out


def check_build_pair(a, b):
    for key in ("family", "part", "pins", "delay", "cli", "synth", "mapped", "enabled_ff",
                "banks", "max_load", "pairs", "lut", "ff", "carry", "bram", "dsp"):
        if a[key] != b[key]:
            raise ValueError(f"Different {key} in {a['family']}")
    if a["router"] == b["router"]:
        raise ValueError("Two distinct routers are required")


def check_seed(row, path, expected):
    if any(row[k] != v for k, v in expected.items()):
        raise ValueError(f"Replay inputs changed in {path}")
    if placement.sha(path / "s1.delay") != row["delays"] or placement.sha(path / "pins.xdc") != row["pins"]:
        raise ValueError(f"Changed constraints in {path}")
    log = (path / "route.log").read_text(encoding="utf8")
    if ((MARKER in log) != (row["mode"] == "candidate") or "Delay matrix: loaded" not in log
            or not re.search(r"Fast build: \d+ packed cells, HeAP alpha 0.10, exponent 2,", log)):
        raise ValueError(f"Wrong placer in {path}")
    if row["status"] == "timeout":
        if (row["seconds"] < row["budget_s"] or "Running main router loop" not in log
                or "Program finished normally" in log or (path / "route.report.json").exists()
                or any(k in row for k in ("mhz", "sites", "fasm"))):
            raise ValueError(f"Invalid router timeout in {path}")
        return
    if row["status"] != "ok" or "Program finished normally" not in log or not row["seconds"] > 0:
        raise ValueError(f"Invalid router result in {path}")
    report = json.loads((path / "route.report.json").read_bytes())
    stats = placement.resources(report)
    post = path / "post_pnr.json"
    if (any(row[k] != v for k, v in stats.items()) or row["mhz"] < 50
            or next(iter(report["fmax"].values()))["constraint"] != 50
            or row["sites"] != placement.placements(post, row["lut"])
            or row["fasm"] != placement.sha(path / "s1.fasm")):
        raise ValueError(f"Invalid route, resource count or timing in {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("cli", "openxc7", "baseline", "candidate", "work", "results", "rtl"):
        parser.add_argument("--" + name, type=lambda s: Path(s).resolve(), required=name != "rtl")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--audit", action="store_true")
    args = parser.parse_args()
    if (not args.audit and not args.rtl) or min(args.timeout, args.jobs) < 1:
        parser.error("Supply --rtl for live runs, positive --timeout and --jobs")
    routers.check_libraries(args.baseline, args.candidate)
    pair = routers.router_pair(args.baseline, args.candidate)
    hashes = dict(baseline=pair["previous"], candidate=pair["fresh"])
    builds = []
    inputs = args.work / "inputs"
    for family in enables.PARTS:
        for mode in MODES:
            row, out = full_build(args, family, mode, hashes)
            builds.append(row)
            if family == "artix7" and mode == "baseline":
                if not args.audit:
                    (inputs / "sha512").mkdir(parents=True)
                    for name in placement.INPUTS:
                        shutil.copyfile(out / name, inputs / "sha512" / name)
                if any(placement.sha(out / f) != placement.sha(inputs / "sha512" / f)
                       for f in placement.INPUTS):
                    raise ValueError("Artix-7 replay differs from the verified baseline")
        check_build_pair(*builds[-2:])
    replay = SimpleNamespace(openxc7=args.openxc7, inputs=inputs, work=args.work / "seeds",
                             timeout=args.timeout, compare_routing=True)
    for mode in MODES:
        setattr(replay, mode, getattr(args, mode) / "xc7-router" / ("fpgaflow-xc7" + enables.EXE))
    chip = args.openxc7 / "share/nextpnr/himbaechel/xilinx/chipdb-xc7a50t.bin"
    expected = dict(case="sha512", part=enables.PARTS["artix7"], budget_s=args.timeout,
                    chipdb=placement.sha(chip), netlist=placement.sha(inputs / "sha512/route_input.json"),
                    pins=placement.sha(inputs / "sha512/pins.xdc"), delays=placement.sha(inputs / "sha512/s1.delay"))

    def seed_pair(seed):
        rows = []
        for mode in MODES:
            path = replay.work / "sha512" / str(seed) / mode
            record = path / "sample.json"
            if not args.audit:
                row = placement.sample(replay, "sha512", seed, mode, placer_flags=FLAGS)
                record.write_text(json.dumps(row), encoding="utf8")
            row = json.loads(record.read_bytes())
            check_seed(row, path, dict(expected, mode=mode, seed=seed, router=hashes[mode]))
            if seed == 1:
                proof = next(x for x in builds if x["family"] == "artix7" and x["mode"] == mode)
                if any(row.get(k) != proof[k] for k in ("mhz", "sites", "fasm")):
                    raise ValueError("Seed 1 differs from the verified CLI route")
            rows.append(row)
        placement.check_pair(rows)
        return rows

    with ThreadPoolExecutor(args.jobs) as pool:
        seeds = [row for rows in pool.map(seed_pair, range(1, 9)) for row in rows]
    if routers.router_pair(args.baseline, args.candidate) != pair:
        raise ValueError("A router changed during the comparison")
    args.results.mkdir(parents=True, exist_ok=True)
    for name, rows, fields in (("verified", builds, list(builds[0])), ("seeds", seeds, placement.FIELDS)):
        with (args.results / (name + ".csv")).open("w", encoding="utf8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    for mode in MODES:
        print(mode, sum(r["status"] == "ok" for r in seeds if r["mode"] == mode), "of 8 Artix-7 routes")


if __name__ == "__main__":
    main()
