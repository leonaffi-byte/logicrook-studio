#!/usr/bin/env python3
"""Compare verified Minimum area or Fast build placements on the pinned secworks SHA-512 core."""
import argparse
from collections import Counter
import csv
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace

from benchmark_artix7 import EXE, ROOT, baseline, resources
from benchmark_gowin import digest, short
from benchmark_series7 import PARTS, image_hash, placements, validate
from compare_series7_carry import DIES, audit_pairs, locations

DESIGN = json.loads((ROOT / "results/series7/large/sources.json").read_bytes())["sha512"]
MODES = ("previous", "updated")


def sources(folder):
    for path, expected in DESIGN["sources"].items():
        source = folder / Path(path).name
        if digest(source) != expected:
            raise ValueError(f"Not the pinned SHA-512 RTL in {source}")
        yield source.name


def build(args, folder, part, mode, *, toolchain=None):
    exe = getattr(args, mode)
    folder.mkdir(parents=True)
    for path in DESIGN["sources"]:
        shutil.copyfile(args.rtl / path, folder / Path(path).name)
    paths = list(sources(folder))
    temp = str(short(folder))
    env = dict(os.environ, FPGAFLOW_OPENXC7=str(args.openxc7),
               FPGAFLOW_OPENXC7_ROUTER="optimized", FPGAFLOW_OPENXC7_ASSEMBLER="auto",
               OPENXC7_PYTHON=sys.executable, TEMP=temp, TMP=temp, TMPDIR=temp)
    if toolchain is not None:
        env["FPGAFLOW_TOOLCHAIN"] = str(toolchain)
    cmd = [exe, "build", *paths, "--top", DESIGN["top"], "--device", part, "--freq", "50",
           "--seeds", "1", "--objective", "fast-build" if args.fast_build else "minimum-area", "--rebuild", "--auto-pins"]
    with (folder / "build.log").open("wb") as log:
        subprocess.run(cmd, cwd=folder, env=env, stdout=log, stderr=subprocess.STDOUT,
                       check=True, timeout=1200)
    (folder / "cli.sha256").write_text(digest(exe), encoding="ascii")


def inspect(folder, family, mode, grid, fast=False):
    list(sources(folder))
    [out] = (folder / "fpgaflow_runs").glob("build_*")
    flow = validate(out, PARTS[family], fast=fast)
    opt = flow["optimization"]
    check = (out / "check.log").read_text(encoding="utf8")
    if fast:
        if opt is not None or flow["placement_input"] != "route_input.json":
            raise ValueError(f"Expected a single Fast build mapping in {out}")
    elif opt["objective"] != "minimum-area" or not opt["physical_luts"]:
        raise ValueError(f"Expected a Minimum area search in {out}")
    if (flow["verification_reused"] or flow["verdict"] != "Verified"
            or flow["timing"]["state"] != "met" or flow["check"]["state"] != "pass"
            or flow["formal"]["state"] != "pass" or "SAT" not in flow["formal"]["line"]
            or not any("Bitstream readback matched" in n for n in flow["notes"])
            or not (out / "readback.txt").stat().st_size
            or re.findall(r"^CHECK RESULT .*$", check, re.M)
            != ["CHECK RESULT cycles=2000 compared=65142 unknown=0 mismatches=0"]):
        raise ValueError(f"Missing verification in {out}")
    [seed] = flow["seeds"]
    report = json.loads((out / "route.report.json").read_bytes())
    stats = resources(report)
    sites = placements(out / "post_pnr.json", stats["lut"])
    if not fast:
        passed = [r for r in opt["trials"] if r["status"] == "Met target"]
        best = min(passed, key=lambda r: (r["cells"], -r["mhz"]))
        if (best["mapping"] != opt["selected"] or best["cells"] != sites
                or abs(stats["mhz"] - best["mhz"]) > 0.006):
            raise ValueError(f"Inconsistent area winner in {out}")
    if (seed["seed"] != 1 or seed["rc"] != "0" or flow["selected_seed"] != 1
            or next(iter(report["fmax"].values()))["constraint"] != 50
            or abs(stats["mhz"] - seed["mhz"]) > 0.006
            or digest(out / "s1.report.json") != digest(out / "route.report.json")
            or digest(out / "s1_post.json") != digest(out / "post_pnr.json")
            or digest(out / "s1.fasm") != digest(out / "design.fasm")):
        raise ValueError(f"Inconsistent placement or clock in {out}")

    def cells(name):
        return json.loads((out / name).read_bytes())["modules"][DESIGN["top"]]["cells"]

    gold = cells("synth.json")
    mapped = cells("route_input.json")
    enables = [c["connections"]["CE"][0] for name, c in mapped.items()
               if c["type"] in ("FDRE", "FDSE", "FDCE", "FDPE")
               and gold[name]["connections"]["CE"] == ["1"] and c["connections"]["CE"] != ["1"]]
    expected = sum(c["type"] == "LUT6_2" and c["connections"].get("I5") == ["1"]
                   for c in mapped.values())
    counts = {}
    if expected and audit_pairs(out, grid, counts=counts) != expected:
        raise ValueError(f"Missing dual-output LUT in {out}")
    if fast:
        settings = json.loads((out / "post_pnr.json").read_bytes())["modules"]["top"]["settings"]
        loads = Counter(enables)
        generated = {c["connections"]["O"][0] for name, c in mapped.items()
                     if name.startswith("$fpgaflow$enable_") and c["type"] == "LUT2"}
        if (generated != set(loads) or max(loads.values(), default=0) > 128
                or (enables and (float(settings["placerHeap/beta"]) != 0.38
                                 or int(settings["placerHeap/timingWeight"]) != 5))):
            raise ValueError(f"Unexpected enable loads or placement settings in {out}")
    elif bool(enables) != ("shared enables" in opt["selected"]):
        raise ValueError(f"Enable count does not match selected trial in {out}")
    cli_hash = (folder / "cli.sha256").read_text(encoding="ascii").strip()
    if not re.fullmatch("[0-9a-f]{64}", cli_hash):
        raise ValueError(f"Missing LogicRook executable digest in {folder}")
    if fast:
        pack = (out / "pack.log").read_text(encoding="utf8")
        [(assembler, seconds)] = re.findall(r"^(Native|Reference) FASM conversion in ([0-9.]+) s[.]", pack, re.M)
        profile = dict(max_load=max(loads.values(), default=0), delay=digest(out / "s1.delay"),
                       build_s=round(flow["elapsed_s"], 3), route_s=round(seed["seconds"], 3),
                       assembler=assembler, conversion_s=float(seconds),
                       beta=float(settings["placerHeap/beta"]),
                       timing_weight=int(settings["placerHeap/timingWeight"]))
    else:
        profile = dict(selected=opt["selected"], trials=len(opt["trials"]))
    return dict(family=family, part=flow["part"], mode=mode, **profile,
                banks=len(set(enables)), enabled_ff=len(enables),
                pairs=expected, local_pairs=counts.get("local_register_pairs", 0),
                init_bits=64 * expected, sites=sites, **stats, pins=digest(out / "pins.xdc"),
                synth=digest(out / "synth.json"), mapped=digest(out / "route_input.json"),
                fasm=digest(out / "design.fasm"), image=image_hash(out),
                cli=cli_hash), [] if fast else opt["trials"]


def compare_fast(previous, updated):
    a, b = previous[0], updated[0]
    if (a["cli"] == b["cli"] or a["enabled_ff"] or not b["enabled_ff"]
            or a["mapped"] == b["mapped"] or not 0 < b["max_load"] <= 128
            or any(a[key] != b[key] for key in ("part", "pins", "synth", "delay", "ff", "carry", "dsp", "bram"))):
        raise ValueError(f"Unmatched Fast build comparison on {a['part']}")
    if not all(0 < row["route_s"] < row["build_s"] for row in (a, b)):
        raise ValueError(f"Missing timing data on {a['part']}")
    return dict(**changes(a, b), build_speedup=round(a["build_s"] / b["build_s"], 3),
                route_speedup=round(a["route_s"] / b["route_s"], 3))


def compare(previous, updated):
    a, trials = previous
    b, new_trials = updated
    if (a["cli"] == b["cli"] or a["enabled_ff"] or new_trials[:len(trials)] != trials
            or any(a[key] != b[key] for key in ("part", "pins", "synth", "ff", "carry", "dsp", "bram"))
            or len(new_trials) != len(trials) + 1 or "shared enables" not in new_trials[-1]["mapping"]):
        raise ValueError(f"Expected identical original trials plus one enable trial on {a['part']}")
    return dict(**changes(a, b), enable_trial=new_trials[-1]["status"])


def changes(a, b):
    return dict(family=a["family"], previous_sites=a["sites"], updated_sites=b["sites"],
                site_reduction_pct=round(100 * (1 - b["sites"] / a["sites"]), 2),
                previous_mhz=a["mhz"], updated_mhz=b["mhz"],
                frequency_change_pct=round(100 * (b["mhz"] / a["mhz"] - 1), 2))


def stock(args, family, previous):
    folder = args.work / family / "stock"
    if not args.audit:
        folder.mkdir()
        ref = folder.with_name("previous")
        for name in sources(ref):
            shutil.copyfile(ref / name, folder / name)
        [out] = (ref / "fpgaflow_runs").glob("build_*")
        shutil.copyfile(out / "pins.xdc", folder / "pins.xdc")
        tools = SimpleNamespace(work=folder, openxc7=args.openxc7, yosys=args.yosys, apio_chipdb=None)
        (folder / "yosys.sha256").write_text(digest(args.yosys), encoding="ascii")
        router = args.openxc7 / "bin" / ("nextpnr-xilinx" + EXE)
        (folder / "router.sha256").write_text(digest(router), encoding="ascii")
        baseline(tools, folder, DESIGN["top"], 50, os.environ,
                 PARTS[family], family, list(sources(folder)))
    list(sources(folder))
    report = json.loads((folder / "route.report.json").read_bytes())
    if (digest(folder / "pins.xdc") != previous["pins"]
            or next(iter(report["fmax"].values()))["constraint"] != 50):
        raise ValueError(f"Inconsistent stock constraints in {folder}")
    stats = resources(report)
    sites = placements(folder / "post_pnr.json", stats["lut"])
    return dict(family=family, part=PARTS[family], sites=sites, **stats, pins=previous["pins"],
                synth=digest(folder / "synth.json"), fasm=digest(folder / "design.fasm"),
                image=image_hash(folder), yosys=(folder / "yosys.sha256").read_text().strip(),
                router=(folder / "router.sha256").read_text().strip())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fast-build", action="store_true", help="Check the single Fast build mapping")
    parser.add_argument("--audit", action="store_true", help="Recheck saved builds without rerouting")
    for arg in ("previous", "updated", "openxc7", "work", "rtl", "results", "yosys"):
        parser.add_argument("--" + arg, type=lambda p: Path(p).resolve())
    args = parser.parse_args()
    for name in ("work", "openxc7", "results") + (() if args.audit else (*MODES, "rtl", "yosys")):
        if not getattr(args, name):
            parser.error(f"--{name} is required")
    rows, summary, reference = [], [], []
    for index, (family, part) in enumerate(PARTS.items()):
        grid = locations(args.openxc7 / "share/nextpnr/external/prjxray-db" / family
                         / DIES[family] / "tilegrid.json")
        pair = []
        if not args.audit:
            # Run one process at a time. Alternate which CLI goes first.
            for mode in (MODES[::-1] if args.fast_build and index % 2 else MODES):
                build(args, args.work / family / mode, part, mode)
        for mode in MODES:
            folder = args.work / family / mode
            pair.append(inspect(folder, family, mode, grid, args.fast_build))
            rows.append(pair[-1][0])
        summary.append(compare_fast(*pair) if args.fast_build else compare(*pair))
        reference.append(stock(args, family, pair[0][0]))
        print(summary[-1])
    args.results.mkdir(parents=True, exist_ok=True)
    for file, data in [("trials.csv", rows), ("summary.csv", summary), ("stock.csv", reference)]:
        with (args.results / file).open("w", encoding="utf8", newline="") as dest:
            writer = csv.DictWriter(dest, fieldnames=list(data[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(data)


if __name__ == "__main__":
    main()
