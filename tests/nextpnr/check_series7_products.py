#!/usr/bin/env python3
"""Isolate DSP48E1 product pairing with matched Fast builds and pin constraints."""
import argparse
from collections import Counter
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from analyze_artix7 import check_cross_assembly, placements
from benchmark_artix7 import DESIGNS, ROOT, resources, run
from benchmark_series7 import PARTS, stats, validate


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_route(path, paired):
    cells = json.loads(path.read_bytes())["modules"]["top"]["cells"].values()
    dsps = [c for c in cells if c["type"] == "DSP48E1_DSP48E1"]

    def bus(cell, name):
        return tuple(bit for i in range(48) for bit in cell["connections"].get(f"{name}{i}", []))

    sources = {bus(c, "PCOUT") for c in dsps if bus(c, "PCOUT")}
    sinks = [bus(c, "PCIN") for c in dsps if bus(c, "PCIN")]
    if (len(dsps) != 8 or len(sources) != len(sinks) or set(sinks) != sources
            or len(sinks) != (4 if paired else 0)
            or any(len(b) != 48 or len(set(b)) != 48 for b in sinks)):
        raise ValueError(f"Incorrect DSP cascade in {path}")


def check_registers(path, paired):
    # ZMREG/ZPREG are active-low enables in the pinned X-Ray database.
    # OPMODE6 is tied in the tile. Check the emitted mask on each DSP.
    by_slice = {}
    for line in path.read_text(encoding="utf8").splitlines():
        if ".DSP48." not in line:
            continue
        site, feature = line.rsplit(".", 1)
        if feature.startswith(("ZMREG[", "ZPREG[", "ZIS_OPMODE_INVERTED[")):
            by_slice.setdefault(site, []).append(feature)
    mode = "ZIS_OPMODE_INVERTED[6:0] = 7'b"
    source = (mode + "1110101", "ZMREG[0]", "ZPREG[0]")
    sink = (mode + "1010101", "ZMREG[0]")
    single = (mode + "1000101", "ZPREG[0]")
    expected = {source: 4, sink: 4} if paired else {single: 8}
    if Counter(tuple(sorted(features)) for features in by_slice.values()) != expected:
        raise ValueError(f"Unexpected DSP register configuration in {path}")


def check_family(args, family, part):
    work = args.work / family
    work.mkdir()
    src = ROOT / "designs" / DESIGNS["fir"] / "fir.v"
    pins = None
    for mode in ("off", "auto"):
        folder = work / mode
        folder.mkdir()
        shutil.copyfile(src, folder / src.name)
        env = dict(os.environ, FPGAFLOW_OPENXC7=str(args.openxc7), FPGAFLOW_TOOLCHAIN=str(args.toolchain),
                   FPGAFLOW_OPENXC7_ROUTER="optimized", FPGAFLOW_OPENXC7_MAPPING="auto",
                   FPGAFLOW_OPENXC7_ASSEMBLER="compare", FPGAFLOW_OPENXC7_PRODUCT_PAIRS=mode,
                   TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder))
        if pins is not None:
            (folder / "pins.xdc").write_bytes(pins)
        run([args.cli, "build", src.name, "--top", "fir", "--device", part, "--freq", "50",
             "--seeds", str(args.seeds), "--objective", "fast-build", "--rebuild", "-o", "out",
             "--auto-pins" if pins is None else "pins.xdc"], folder, "run.log", env)
        out = folder / "out"
        flow = validate(out, part, True, pins)
        pins = (out / "pins.xdc").read_bytes()
        if (flow["verdict"] != "Verified" or flow["verification_reused"]
                or any(flow[k]["state"] != "pass" for k in ("check", "formal"))
                or "2000 cycles, 0 mismatches" not in flow["check"]["line"]
                or "8 matching hard blocks" not in flow["formal"]["line"]
                or "no model found: SUCCESS" not in (out / "formal.log").read_text(encoding="utf8")):
            raise ValueError(f"Incomplete proof in {folder}")
        check_cross_assembly((out / "pack.log").read_text(encoding="utf8"), part)
        check_registers(out / "design.fasm", mode == "auto")
        selected = stats(out)
        chosen = int(flow["selected_seed"])
        if chosen not in range(1, args.seeds + 1):
            raise ValueError(f"Invalid seed in {folder}")
        archive = Path(flow["bitstream"]).parent
        for seed in range(1, args.seeds + 1):
            timing = f"DSP48E1 timing: 8 slices, {4 if mode == 'auto' else 0} cascades"
            if timing not in (archive / f"s{seed}.log").read_text(encoding="utf8"):
                raise ValueError(f"Missing timing coverage for {seed} in {archive}")
            path = archive / f"s{seed}_post.json"
            check_route(path, mode == "auto")
            row = resources(json.loads((archive / f"s{seed}.report.json").read_bytes()))
            row["sites"] = placements(path, row["lut"])
            if seed == chosen and any(selected[k] != v for k, v in row.items()):
                raise ValueError(f"Selected route mismatch in {folder}")
            yield dict(family=family, part=part, pairing=mode, seed=seed, selected=int(seed == chosen),
                       **row, pins_sha256=sha(out / "pins.xdc"),
                       verified_image_sha256=selected["image"] if seed == chosen else "")


def check_fixtures(args):
    # Generate the same RTL as the gate-level tests, without accepting an
    # arbitrary source or directory from the archived results.
    sys.path.insert(0, str(ROOT / "tests/yosys"))
    from check_xc7_products import CASES, example
    from analyze_artix7 import image_hash

    part = PARTS["kintex7"]
    for width, extra, kind in CASES:
        name = f"{kind}_{width}_{extra}"
        folder = args.work / name
        folder.mkdir()
        (folder / "dot.v").write_text(example(width, extra, kind), encoding="utf8")
        env = dict(os.environ, FPGAFLOW_OPENXC7=str(args.openxc7), FPGAFLOW_TOOLCHAIN=str(args.toolchain),
                   FPGAFLOW_OPENXC7_ROUTER="optimized", FPGAFLOW_OPENXC7_MAPPING="auto",
                   FPGAFLOW_OPENXC7_ASSEMBLER="compare", FPGAFLOW_OPENXC7_PRODUCT_PAIRS="auto",
                   TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder))
        run([args.cli, "build", "dot.v", "--top", "dot", "--device", part, "--freq", "50",
             "--seeds", "1", "--objective", "fast-build", "--rebuild", "--auto-pins", "-o", "out"],
            folder, "run.log", env)
        out = folder / "out"
        flow = validate(out, part, True)
        pairs = int(kind in ("chain", "pair"))
        marker = f"DSP48E1 timing: 2 slices, {pairs} cascades"
        usage = {item["name"]: item["used"] for item in flow["utilization"]}
        if (flow["verdict"] != "Verified" or flow["verification_reused"]
                or usage.get("DSP48E1", usage.get("DSP48E1_DSP48E1")) != 2
                or any(flow[k]["state"] != "pass" for k in ("check", "formal"))
                or "2000 cycles, 0 mismatches" not in flow["check"]["line"]
                or marker not in (out / "best.log").read_text(encoding="utf8")):
            raise ValueError(f"Unexpected registered product result in {folder}")
        check_cross_assembly((out / "pack.log").read_text(encoding="utf8"), part)
        yield dict(part=part, kind=kind, width=width, extra=extra, pairs=pairs, sites=usage["LUT_SITES"],
                   ff=usage["SLICE_FFX"], dsp=2, simulation=flow["check"]["state"], formal=flow["formal"]["state"],
                   cycles=2000, verified_image_sha256=image_hash(out))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("cli", "toolchain", "openxc7", "work"):
        parser.add_argument("--" + arg, type=lambda s: Path(s).resolve(), required=True)
    parser.add_argument("--seeds", type=int, default=3)
    parser.add_argument("--fixtures", action="store_true", help="route the small arithmetic cases on Kintex-7")
    args = parser.parse_args()
    if args.seeds < 1:
        parser.error("Supply a positive seed count")
    args.work.mkdir(parents=True)
    if args.fixtures:
        with (args.work / "fixtures.csv").open("x", newline="", encoding="utf8") as out:
            for i, row in enumerate(check_fixtures(args)):
                if not i:
                    writer = csv.DictWriter(out, fieldnames=list(row), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                print(row["kind"], row["width"], row["pairs"], row["sites"], flush=True)
                out.flush()
        return
    with (args.work / "routes.csv").open("x", newline="", encoding="utf8") as out:
        writer = None
        for family, part in PARTS.items():
            for row in check_family(args, family, part):
                if writer is None:
                    writer = csv.DictWriter(out, fieldnames=list(row), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                if row["selected"]:
                    print(family, row["pairing"], row["mhz"], row["sites"], flush=True)
                out.flush()


if __name__ == "__main__":
    main()
