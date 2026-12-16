#!/usr/bin/env python3
"""Check the installed accelerated router against OpenXC7 on the same synthesized Artix-7 designs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from statistics import geometric_mean
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from analyze_artix7 import placement_input, placements, refinement_seconds
from build_artix7_router import BINARY, NEXT, SUFFIX


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


# (LUT, BRAM36, DSP). Shared fabric versus limits on the sold part.
# See AMD's Artix-7 product table and OpenXC7 part_resources.cc.
LIMITS = {
    "xc7a12t": ((14600, 45, 80), (8000, 20, 40)),
    "xc7a15t": ((32600, 75, 120), (10400, 25, 45)),
    "xc7a25t": ((14600, 45, 80), (14600, 45, 80)),
    "xc7a75t": ((63400, 135, 240), (47200, 105, 180)),
}


def check_capacities(report, model, optimized):
    """Validate every changed field. All other fields must still match."""
    if model not in LIMITS:
        return
    lut, ram, dsp = LIMITS[model][int(optimized)]
    expected = dict(SLICE_LUTX=lut, SLICE_FFX=2 * lut, RAMB18E1=2 * ram,
                    RAMB36E1=ram, RAMBFIFO36E1=ram, FIFO18E1=ram, DSP48E1=dsp)
    for name, amount in expected.items():
        found = report["utilization"][name].pop("available")
        if found != amount:
            raise ValueError(f"Wrong {name} capacity for {model}: {found} vs {amount}")


def compare(reference, accelerated, part=""):
    """Compare the entire configuration and both parsed JSON structures."""
    a = reference / "design.fasm"
    if a.stat().st_size == 0 or a.read_bytes() != (accelerated / a.name).read_bytes():
        raise ValueError(f"Configuration mismatch at {accelerated}")
    for file in ("post_pnr.json", "route.report.json"):
        v = json.loads((reference / file).read_bytes())
        other = json.loads((accelerated / file).read_bytes())
        if file == "route.report.json":
            model = part.lower().partition("t")[0] + "t"
            check_capacities(v, model, False)
            check_capacities(other, model, True)
        if v != other:
            raise ValueError(f"Different {file} at {accelerated}")
    stats = json.loads((accelerated / "route.report.json").read_bytes())
    lut = stats["utilization"]["SLICE_LUTX"]["used"]
    sites = placements(accelerated / "post_pnr.json", lut)
    if len(stats["fmax"]) != 1:
        raise ValueError("Expected one clock per fixture")
    fmax = next(iter(stats["fmax"].values()))["achieved"]
    return dict(fasm_sha256=digest(a), sites=sites, mhz=round(fmax, 3))


def route(exe, kit, source, folder, part, freq, seed, delay, toolchain):
    folder.mkdir(parents=True)
    shutil.copyfile(placement_input(source), folder / "synth.json")
    shutil.copyfile(source / "pins.xdc", folder / "pins.xdc")
    # OpenXC7 includes the delay filename in the JSON settings. Keep the
    # original seed name to compare the metadata without dropping any fields.
    delay_name = f"s{seed}.delay"
    if delay is not None:
        shutil.copyfile(delay, folder / delay_name)
    model = part.lower().partition("t")[0] + "t"
    if model in ("xc7a12t", "xc7a25t"):
        # Stock nextpnr has no package data for these models. Both routers
        # use the same generated package tables for this algorithm check.
        chipdb = toolchain / "xc7-router/chipdb-xc7a25t.bin"
    else:
        die = {"xc7a15t": "xc7a50t", "xc7a35t": "xc7a50t", "xc7a75t": "xc7a100t"}.get(model, model)
        chipdb = kit / f"share/nextpnr/himbaechel/xilinx/chipdb-{die}.bin"
    cmd = [exe, "--chipdb", chipdb, "--device", part, "-o", "xdc=pins.xdc",
           "-o", "fasm=design.fasm", "-o", f"delay-matrix={delay_name}", "--json", "synth.json",
           "--freq", str(freq), "--seed", str(seed), "--timing-allow-fail",
           "--write", "post_pnr.json", "--report", "route.report.json"]
    env = dict(os.environ, TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder),
               FPGAFLOW_COMPACT_JSON="1")
    start = time.perf_counter()
    result = subprocess.run(cmd, cwd=folder, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=600)
    wall = time.perf_counter() - start
    (folder / "route.log").write_bytes(result.stdout)
    if result.returncode:
        raise RuntimeError(f"Router exited {result.returncode} in {folder}")
    times = re.findall(rb"Router2 time ([0-9.]+)s", result.stdout)
    if not times:
        raise ValueError(f"Missing router time at {folder}")
    legal = re.findall(rb"strict legalisation: +([0-9.]+)s", result.stdout)
    return round(wall, 4), round(sum(map(float, times)), 3), round(sum(map(float, legal)), 3) if legal else None


def wide_trial(args, reference, optimized, seed):
    """Time the complete 150-pad route, including failed partition searches.

    Both tools need LogicRook's package data. A combinational loopback has
    no internal clock, so verify the complete report without assuming Fmax.
    """
    from check_artix7_fabric import check_pads

    extension = args.toolchain / "xc7-router"
    chip = extension / "chipdb-xc7a25t.bin"
    part = "xc7a25tcsg325-1"
    with (extension / "csg325.csv").open(encoding="utf8", newline="") as stream:
        pads = {r["pin"]: [r["bank"], r["site"], r["tile"], r["pin_function"]] for r in csv.DictReader(stream)}
    if len(pads) != 150:
        raise ValueError("Expected all 150 user pins")
    base = args.work / str(seed)
    jobs = [("ref", reference), ("opt", optimized)]
    result = dict(design="cross-package", part=part, seed=seed)
    for key, exe in (jobs if seed % 2 else reversed(jobs)):
        folder = base / key
        check_pads(folder, exe, chip, part, pads, wide=True, timeout=900, seed=seed)
        log = (folder / "nextpnr.log").read_text(encoding="utf8")
        result[key + "_s"] = round(float((folder / "seconds.txt").read_text()), 4)
        result[key + "_router_s"] = float(re.search(r"Router2 time ([0-9.]+)s", log).group(1))
        result[key + "_legal_s"] = None
    for name in ("input.json", "pins.xdc", "design.fasm"):
        if (base / "ref" / name).read_bytes() != (base / "opt" / name).read_bytes():
            raise ValueError(f"{part} seed {seed} differs in {name}")
    for name in ("post.json", "route.report.json"):
        if json.loads((base / "ref" / name).read_bytes()) != json.loads((base / "opt" / name).read_bytes()):
            raise ValueError(f"{part} seed {seed} differs in {name}")
    result["fasm_sha256"] = digest(base / "opt/design.fasm")
    result["chipdb_sha256"] = digest(chip)
    return result


def trials(args, reference, optimized):
    if args.wide:
        for seed in range(1, args.seeds + 1):
            yield wide_trial(args, reference, optimized, seed)
        return
    if args.suite:
        sources = [(p.parent.name[2:-6], p) for p in sorted(args.suite.glob("0-*-fresh/out"))]
        if not sources:
            raise ValueError("No fresh synthesis results in the supplied benchmark suite")
    elif args.area:
        sources = [(p.parent.name[2:].removesuffix("-minimum-area"), p)
                   for p in sorted(args.area.glob("0-*-minimum-area/out"))]
        if not sources:
            raise ValueError("No Minimum area builds in the supplied benchmark directory")
    else:
        sources = [(p.parent.name, p) for p in sorted(args.matrix.glob("xc7a*/out"))]
        if not sources:
            raise ValueError("No packages found")
        # Replay each package with the other router. Compare parsed JSON
        # including metadata, just as in the two fresh runs below.
        def replay(item):
            name, source = item
            info = json.loads((source / "flow.json").read_bytes())
            if info["part"] != name or info["selected_seed"] != 1 or info["verdict"] != "Verified":
                raise ValueError(f"Expected a verified seed-one result for {name}")
            if "LogicRook optimized Artix-7 router" in info["notes"]:
                exe = reference
                ref, opt = args.work / name / "1/reference", source
                dest = ref
            elif any(note.startswith("OpenXC7 reference router") for note in info["notes"]):
                exe = optimized
                ref, opt = source, args.work / name / "1/optimized"
                dest = opt
            else:
                raise ValueError(f"Cannot identify router in {source}")
            route(exe, args.openxc7, source, dest, name, info["timing"]["targets"]["clock"], 1, None, args.toolchain)
            return dict(design=name, part=name, seed=1, **compare(ref, opt, name))

        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            yield from pool.map(replay, sources)
        return
    for seed in range(1, args.seeds + 1):
        for name, source in sources:
            info = json.loads((source / "flow.json").read_bytes())
            if args.area:
                search = info["optimization"]
                if (info["verdict"] != "Verified" or search["objective"] != "minimum-area"
                        or not search["physical_luts"] or not search["selected"]):
                    raise ValueError(f"Expected a verified Minimum area selection for {name}")
            part = info["part"]
            freq = info["timing"]["targets"]["clock"]
            stem = args.work / name / str(seed)
            ref = stem / "reference"
            opt = stem / "optimized"
            delay = args.suite / "stock-delay.bin" if args.suite else None
            cases = [("ref", reference, ref), ("opt", optimized, opt)]
            times = {}
            for key, exe, folder in cases if seed % 2 else reversed(cases):
                times[key] = route(exe, args.openxc7, source, folder, part, freq, seed, delay, args.toolchain)
            if seed == info["selected_seed"] and digest(source / "design.fasm") != digest(opt / "design.fasm"):
                raise ValueError(f"Replay disagrees with CLI at {source}")
            yield dict(design=name, part=part, seed=seed, ref_s=times["ref"][0], opt_s=times["opt"][0],
                       ref_router_s=times["ref"][1], opt_router_s=times["opt"][1],
                       ref_legal_s=times["ref"][2], opt_legal_s=times["opt"][2],
                       ref_refine_s=refinement_seconds((ref / "route.log").read_bytes()),
                       opt_refine_s=refinement_seconds((opt / "route.log").read_bytes()),
                       **compare(ref, opt, part))


def summarize(rows):
    """Keep seed pairs together. Wall time includes the complete nextpnr process."""
    for name in sorted({r["design"] for r in rows}):
        group = [r for r in rows if r["design"] == name]
        paired = geometric_mean(r["ref_s"] / r["opt_s"] for r in group)
        record = dict(design=name, seeds=len(group), paired_speedup=round(paired, 4))
        keys = ["ref_s", "opt_s", "ref_router_s", "opt_router_s", "ref_legal_s", "opt_legal_s"]
        if any("ref_refine_s" in r or "opt_refine_s" in r for r in group):
            keys.extend(("ref_refine_s", "opt_refine_s"))
        for key in keys:
            values = [r.get(key) for r in group]
            record[key] = round(sum(values), 4) if None not in values else None
        yield record


def checked_router(folder):
    binary = folder / BINARY
    manifest = json.loads((folder / "build.json").read_bytes())
    if manifest["nextpnr"] != NEXT or manifest["sha256"] != digest(binary):
        raise ValueError(f"Router revision or checksum mismatch at {folder}")
    return binary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, default=ROOT / "gui/target/release/toolchain")
    parser.add_argument("--openxc7", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path, help="new directory for results")
    parser.add_argument("--seeds", type=int)
    parser.add_argument("--previous-router", type=Path, metavar="DIR",
                        help="use a previous xc7-router directory as the reference for --suite, --area or --wide")
    parser.add_argument("--jobs", type=int, default=1, help="concurrent package replays with --matrix")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--wide", action="store_true", help="time and compare all 150 XC7A25T pin connections")
    group.add_argument("--suite", type=Path, help="completed benchmark_artix7.py --suite work directory")
    group.add_argument("--matrix", type=Path, help="completed --matrix work directory from either router")
    group.add_argument("--area", type=Path, help="completed --suite --search minimum-area work directory")
    args = parser.parse_args()
    if args.jobs < 1 or (not args.matrix and args.jobs != 1):
        parser.error("Use a positive job count. Concurrent replays require --matrix.")
    if args.matrix and args.previous_router:
        parser.error("Package replay requires the stock OpenXC7 reference.")
    args.openxc7 = args.openxc7.resolve()
    args.toolchain = args.toolchain.resolve()
    args.work = args.work.resolve()
    if args.seeds is None:
        args.seeds = 1 if args.matrix or args.area or args.wide else 4
    if args.seeds < 1 or (args.matrix and args.seeds != 1):
        parser.error("Choose a positive seed count. Package replay requires one seed.")
    kit = json.loads((args.openxc7 / "BUILD-INFO.json").read_bytes())
    if kit["nextpnr-xilinx-revision"] != NEXT:
        parser.error("OpenXC7 revision mismatch")
    accelerated = checked_router(args.toolchain / "xc7-router")
    reference = args.openxc7 / ("bin/nextpnr-xilinx" + SUFFIX)
    if args.previous_router:
        reference = checked_router(args.previous_router.resolve())
        if digest(reference) == digest(accelerated):
            parser.error("Previous and current routers are identical.")
    args.work.mkdir(parents=True)
    info = dict(nextpnr=NEXT, reference="previous" if args.previous_router else "OpenXC7",
                ref_sha256=digest(reference), opt_sha256=digest(accelerated))
    (args.work / "routers.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf8")
    with (args.work / "results.csv").open("w", encoding="utf-8", newline="") as output:
        rows = []
        writer = None
        for row in trials(args, reference, accelerated):
            if not writer:
                writer = csv.DictWriter(output, fieldnames=row)
                writer.writeheader()
            writer.writerow(row)
            output.flush()
            print(row, flush=True)
            rows.append(row)
    if not args.matrix:
        summary = list(summarize(rows))
        with (args.work / "summary.csv").open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=summary[0])
            writer.writeheader()
            writer.writerows(summary)
        paired = geometric_mean(r["ref_s"] / r["opt_s"] for r in rows)
        print(f"Paired placement and routing speedup {paired:.3f}x across {len(rows)} runs")


if __name__ == "__main__":
    main()
