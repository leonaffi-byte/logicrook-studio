#!/usr/bin/env python3
"""Build pinned large designs from local HDL checkouts and export replay inputs."""
import argparse
import csv
import hashlib
import re
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from analyze_artix7 import check_cross_assembly, placements
from benchmark_artix7 import resources
from benchmark_series7 import validate
from compare_series7_placement import CASES, INPUTS, sha

MANIFEST = ROOT / "results/series7/large/sources.json"


def prepare(sources, case, info, dest):
    dest.mkdir(parents=True)
    if case == "multi_rv":
        src = ROOT / "designs/rv32i_ecp5"
        fw = (ROOT / "lib/fw/fw_init_rv32i.vh").read_bytes()
        wrapper = (src / "rv32i.v").read_bytes().replace(b'`include "fw_init_rv32i.vh"', fw)
        (dest / "multi_rv.v").write_bytes((src / "picorv32.v").read_bytes() + b"\n" + wrapper)
        shutil.copyfile(ROOT / "results/artix7/multi_rv.xdc", dest / "pins.xdc")
    files = []
    for rel, expected in info["sources"].items():
        target = dest / Path(rel).name
        if case != "multi_rv":
            shutil.copyfile(sources / info["repository"] / rel, target)
        if sha(target) != expected:
            raise ValueError(f"HDL bytes differ for {rel}, check revision and line endings")
        files.append(target.name)
    return files


def inspect(case, folder, inputs):
    part, _ = CASES[case]
    out = folder / "out"
    flow = validate(out, part, True)
    check_cross_assembly((out / "pack.log").read_text(encoding="utf8"), part)
    archive = Path(flow["bitstream"]).parent
    resources_used = resources(json.loads((out / "route.report.json").read_bytes()))
    sites = placements(out / "post_pnr.json", resources_used["lut"])
    log = (out / "best.log").read_text(encoding="utf8", errors="replace")
    if ("Fast build:" in log) != (case != "multi_rv") or flow["verification_reused"]:
        raise ValueError(f"Incorrect router profile or cached verification in {folder}")
    if resources_used["dsp"] and f'DSP48E1 timing: {resources_used["dsp"]} slices' not in log:
        raise ValueError(f"Missing DSP coverage in {folder}")
    inputs.mkdir(parents=True)
    for name in INPUTS:
        shutil.copyfile(archive / name, inputs / name)
    return dict(case=case, part=part, **resources_used, sites=sites, frames="match",
                bitstream="match", readback="match", simulation=flow["check"]["state"],
                formal=flow["formal"]["state"], verdict=flow["verdict"], fasm=sha(out / "design.fasm"))


def build(args, case, info, files, folder, inputs):
    part = CASES[case][0]
    pin = "pins.xdc" if case == "multi_rv" else "--auto-pins"
    cmd = [args.cli, "build", *files, pin, "--top", info["top"], "--device", part, "--freq", "50",
           "--seeds", "1", "--objective", "fast-build", "--rebuild", "-o", "out"]
    env = dict(os.environ, FPGAFLOW_OPENXC7=str(args.openxc7), FPGAFLOW_TOOLCHAIN=str(args.toolchain),
               FPGAFLOW_OPENXC7_ROUTER="optimized", FPGAFLOW_OPENXC7_ASSEMBLER="compare",
               TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder))
    with (folder / "run.log").open("wb") as out:
        p = subprocess.run(cmd, cwd=folder, env=env, stdout=out, stderr=subprocess.STDOUT)
    if p.returncode not in (0, 1, 3):
        raise RuntimeError(f"Build failed, see {folder / 'run.log'}")
    row = inspect(case, folder, inputs)
    if p.returncode != {"Verified": 0, "Failed": 1, "Not fully verified": 3}[row["verdict"]]:
        raise ValueError(f"Unexpected exit status for {folder}")
    return row


def vex_diagnostics(args, manifest):
    """Keep the unmodified case in the benchmark. Only edit fresh copied HDL."""
    case = "pythondata-cpu-vexriscv"
    info = manifest[case]
    original = args.work / case
    records = []
    for variant in ("original", "mtvec_zero", "defined_bus"):
        folder = original if variant == "original" else args.work / "diagnostic" / variant
        if variant != "original":
            files = prepare(args.sources, case, info, folder)
            source = folder / "VexRiscv_Full.v"
            code = source.read_bytes()
            declaration = b"reg        [29:0]   CsrPlugin_mtvec_base;"
            unused = b"assign iBusWishbone_DAT_MOSI = 32'bxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx;"
            if (code.count(declaration) != 1 or code.count(unused) != 1
                    or code.count(b"assign iBusWishbone_WE = 1'b0;") != 1):
                raise ValueError("Unexpected VexRiscv startup or bus logic")
            code = code.replace(declaration, declaration[:-1] + b" = 30'd0;")
            if variant == "defined_bus":
                code = code.replace(unused, b"assign iBusWishbone_DAT_MOSI = 32'd0;")
            source.write_bytes(code)
            build(args, case, info, files, folder, args.work / "diagnostic" / "inputs" / variant)
        out = folder / "out"
        flow = json.loads((out / "flow.json").read_bytes())
        log = (out / "check.log").read_text(encoding="utf8", errors="replace")
        sample = re.search(r"CHECK RESULT cycles=2000 compared=(\d+) unknown=(\d+) mismatches=(\d+)", log)
        if not sample or not int(sample[1]):
            raise ValueError(f"No complete simulation for {variant}")
        features = [line for line in (out / "design.fasm").read_bytes().splitlines()
                    if line and not line.startswith(b"#")]
        if not features:
            raise ValueError(f"Missing FASM for {variant}")
        records.append(dict(variant=variant, compared=sample[1], unknown=sample[2], mismatches=sample[3],
                            simulation=flow["check"]["state"], formal=flow["formal"]["state"],
                            verdict=flow["verdict"], source=sha(folder / "VexRiscv_Full.v"),
                            pins=sha(out / "pins.xdc"), features=hashlib.sha256(b"\n".join(features)).hexdigest()))
    with (args.work / "vex_startup.csv").open("x", newline="", encoding="utf8") as out:
        writer = csv.DictWriter(out, fieldnames=records[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ["work", "sources", "cli", "toolchain", "openxc7"]:
        parser.add_argument("--" + name, type=lambda s: Path(s).resolve(), required=True)
    parser.add_argument("--vex-diagnostics", action="store_true",
                        help="also run two explicit startup and bus variants on copies of the pinned CPU")
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_bytes())
    args.work.mkdir(parents=True)
    results = []
    for case in CASES:
        folder = args.work / case
        info = manifest[case]
        files = prepare(args.sources, case, info, folder)
        row = build(args, case, info, files, folder, args.work / "inputs" / case)
        results.append(row)
        print(case, row["verdict"], flush=True)
    with (args.work / "verification.csv").open("x", newline="", encoding="utf8") as out:
        writer = csv.DictWriter(out, fieldnames=results[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    if args.vex_diagnostics:
        vex_diagnostics(args, manifest)
    if any(row["verdict"] != "Verified" for row in results):
        sys.exit("Some checks did not pass. See verification.csv and individual build logs.")


if __name__ == "__main__":
    main()
