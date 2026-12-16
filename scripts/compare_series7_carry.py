#!/usr/bin/env python3
"""Compare fresh verified 7-series builds before and after carry term sharing."""
import argparse
import csv
import json
import os
from pathlib import Path
import re
import shutil
from statistics import geometric_mean
import sys

from benchmark_artix7 import DESIGNS, ROOT, resources, run
from benchmark_gowin import digest, short
from benchmark_series7 import PARTS, image_hash, placements, validate

sys.path.insert(0, str(ROOT / "tests/nextpnr"))
from check_artix7_pairs import audit as audit_pairs, locations

DIES = dict(artix7="xc7a50t", spartan7="xc7s50", kintex7="xc7k70t", zynq7="xc7z020")
MODES = ("previous", "updated")
TOPS = ("acc8", "fir")


def inspect(folder, family, top, mode, cli, seeds, grid, objective):
    [out] = (folder / "fpgaflow_runs").glob("build_*")
    flow = validate(out, PARTS[family], objective == "fast-build")
    if objective == "minimum-area" and flow["optimization"]["objective"] != objective:
        raise ValueError(f"Wrong objective in {out}")
    if (flow["verification_reused"] or flow["verdict"] != "Verified"
            or flow["timing"]["state"] != "met" or flow["check"]["state"] != "pass"
            or flow["formal"]["state"] != "pass" or "SAT" not in flow["formal"]["line"]
            or not any("Bitstream readback matched" in s for s in flow["notes"])
            or not (out / "readback.txt").stat().st_size
            or re.findall(r"^CHECK RESULT .*$", (out / "check.log").read_text(encoding="utf8"), re.M)
            != ["CHECK RESULT cycles=2000 compared=31584 unknown=0 mismatches=0"]
            or sorted(s["seed"] for s in flow["seeds"]) != list(range(1, seeds + 1))):
        raise ValueError(f"Missing verification or seed in {out}")
    cells = json.loads((out / "route_input.json").read_bytes())["modules"][top]["cells"]
    pairs = sum(name.startswith("$carrypair$") and c["type"] == "LUT6_2" for name, c in cells.items())
    expected = sum(c["type"] == "LUT6_2" and c["connections"].get("I5") == ["1"] for c in cells.values())
    if expected and audit_pairs(out, grid) != expected:
        raise ValueError(f"Missing dual LUT audit for {out}")
    rows = []
    for seed in sorted(flow["seeds"], key=lambda s: s["seed"]):
        n = seed["seed"]
        selected = n == flow["selected_seed"]
        path = out / f"s{n}.report.json"
        report = json.loads(path.read_bytes())
        stats = resources(report)
        post = out / f"s{n}_post.json"
        sites = placements(post, stats["lut"])
        if (seed["rc"] != "0" or abs(stats["mhz"] - seed["mhz"]) > 0.006
                or next(iter(report["fmax"].values()))["constraint"] != 50
                or (selected and (digest(path) != digest(out / "route.report.json")
                                  or digest(post) != digest(out / "post_pnr.json")
                                  or digest(out / f"s{n}.fasm") != digest(out / "design.fasm")))):
            raise ValueError(f"Report mismatch in {out} seed {n}")
        rows.append(dict(family=family, part=flow["part"], top=top, mode=mode, seed=n,
                         selected=int(selected), pairs=pairs, init_bits=64 * expected if selected else 0,
                         sites=sites, **stats,
                         rtl=digest(folder / f"{top}.v"), pins=digest(out / "pins.xdc"),
                         synth=digest(out / "synth.json"), mapped=digest(out / "route_input.json"),
                         fasm=digest(out / f"s{n}.fasm"), image=image_hash(out) if selected else "",
                         cli=cli))
    return rows


def summarize(rows, seeds):
    trials = {(r["family"], r["top"], r["mode"], int(r["seed"])): r for r in rows}
    required = {(f, t, m, n) for f in PARTS for t in TOPS for m in MODES for n in range(1, seeds + 1)}
    if seeds < 1 or len(trials) != len(rows) or set(trials) != required:
        raise ValueError("Incomplete or duplicate carry comparison")
    result = []
    for family, part in PARTS.items():
        for top in TOPS:
            first = trials[family, top, "previous", 1]
            summary = dict(family=family, top=top)
            for mode in MODES:
                runs = [trials[family, top, mode, i] for i in range(1, seeds + 1)]
                chosen = [r for r in runs if int(r["selected"])]
                if len(chosen) != 1 or float(chosen[0]["mhz"]) + 0.011 < max(float(r["mhz"]) for r in runs):
                    raise ValueError("Wrong selected seed")
                for r in runs:
                    if (r["part"] != part or int(r["selected"]) not in (0, 1)
                            or (int(r["pairs"]) > 0) != (mode == "updated")
                            or int(r["init_bits"]) < 64 * int(r["selected"]) * int(r["pairs"])
                            or int(r["init_bits"]) % 64 or (not int(r["selected"]) and int(r["init_bits"]))
                            or not 0 < int(r["sites"]) <= int(r["lut"]) or not 50 <= float(r["mhz"]) < float("inf")
                            or bool(r["image"]) != bool(int(r["selected"]))
                            or any(r[k] != first[k] for k in ("rtl", "pins", "synth", "ff", "dsp", "bram", "carry"))
                            or any(r[k] != runs[0][k] for k in ("mapped", "pairs", "cli"))):
                        raise ValueError(f"Unmatched carry comparison for {family} {top}")
                for field in ("sites", "mhz", "seed"):
                    summary[f"{mode}_{field}"] = chosen[0][field]
            result.append(summary)
    return result


def build(cli, folder, family, top, seeds, objective):
    folder.mkdir(parents=True)
    rtl = f"{top}.v"
    shutil.copyfile(ROOT / "designs" / DESIGNS[top] / rtl, folder / rtl)
    tmp = str(short(folder))
    env = dict(os.environ, TEMP=tmp, TMP=tmp, TMPDIR=tmp, OPENXC7_PYTHON=sys.executable,
               FPGAFLOW_OPENXC7_ROUTER="optimized", FPGAFLOW_OPENXC7_ASSEMBLER="auto",
               FPGAFLOW_OPENXC7_MAPPING="auto", FPGAFLOW_OPENXC7_PRODUCT_PAIRS="auto")
    cmd = [cli, "build", rtl, "--device", PARTS[family], "--top", top, "--freq", "50",
           "--seeds", str(seeds), "--rebuild", "--objective", objective, "--auto-pins"]
    run(cmd, folder, "build.log", env)
    (folder / "cli.sha256").write_text(digest(cli), encoding="ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in MODES:
        parser.add_argument("--" + name, type=lambda s: Path(s).resolve())
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--objective", choices=("fast-build", "minimum-area"), default="fast-build")
    parser.add_argument("--seeds", type=int, default=7)
    parser.add_argument("--openxc7", type=Path, required=True, help="OpenXC7 root for the chip and tile grid")
    parser.add_argument("--audit", action="store_true", help="Check outputs of a saved run")
    args = parser.parse_args()
    if args.seeds < 1:
        parser.error("At least one seed is required")
    if not args.audit and not (args.previous and args.updated):
        parser.error("--previous and --updated are required to build")
    args.work = args.work.resolve()
    if not args.audit:
        args.work.mkdir(parents=True)
    rows = []
    root = args.openxc7.resolve()
    os.environ["FPGAFLOW_OPENXC7"] = str(root)
    for family in PARTS:
        grid = locations(root / "share/nextpnr/external/prjxray-db" / family / DIES[family] / "tilegrid.json")
        for top in TOPS:
            for mode in MODES:
                folder = args.work / mode / family / top
                if not args.audit:
                    build(getattr(args, mode), folder, family, top, args.seeds, args.objective)
                cli = (folder / "cli.sha256").read_text(encoding="ascii")
                rows.extend(inspect(folder, family, top, mode, cli, args.seeds, grid, args.objective))
                print(family, top, mode, flush=True)
    summary = summarize(rows, args.seeds)
    prefix = "area_" if args.objective == "minimum-area" else ""
    for filename, data in ((prefix + "trials.csv", rows), (prefix + "summary.csv", summary)):
        path = args.work / filename
        if args.audit:
            with path.open(encoding="utf8") as stream:
                if list(csv.DictReader(stream)) != [{k: str(v) for k, v in r.items()} for r in data]:
                    raise ValueError(f"Changed results in {path}")
        else:
            with path.open("x", encoding="utf8", newline="") as stream:
                writer = csv.DictWriter(stream, list(data[0]), lineterminator="\n")
                writer.writeheader()
                writer.writerows(data)
    for k in ("sites", "mhz"):
        print(k, geometric_mean(r["updated_" + k] / r["previous_" + k] for r in summary))


if __name__ == "__main__":
    main()
