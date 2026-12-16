#!/usr/bin/env python3
"""Verify counter lookahead across widths, against the same synthesized carry chain."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys

from check_artix7_pairs import audit, locations

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from analyze_artix7 import placements

WIDTHS = (12, 16, 17, 19, 20, 21, 24, 27, 28, 31, 32, 33, 35, 36, 37, 48, 64)


def run(args, sites, width, mode):
    directory = args.work / f"w{width}-{mode}"
    directory.mkdir()
    # Start near rollover to exercise upper bits during short simulations.
    reset = (1 << width) - 17
    source = f"""module counter(input clk, input rst, output [7:0] led);
    reg [{width-1}:0] count = {width}'d{reset};
    always @(posedge clk)
        count <= rst ? {width}'d{reset} : count + 1'b1;
    assign led = count[{width-1}:{width-8}];
endmodule
"""
    (directory / "counter.v").write_text(source, encoding="ascii")
    target = 450 if mode == "tight" else 100
    xdc = (ROOT / "results/artix7/counter.xdc").read_text(encoding="ascii")
    xdc = re.sub(r"-period\s+[0-9.]+", f"-period {1000 / target:.9f}", xdc)
    (directory / "pins.xdc").write_text(xdc, encoding="ascii")
    env = dict(os.environ, FPGAFLOW_OPENXC7=str(args.openxc7), OPENXC7_PYTHON=sys.executable,
               FPGAFLOW_OPENXC7_MAPPING="reference" if mode == "reference" else "auto", TEMP=str(directory), TMP=str(directory),
               TMPDIR=str(directory))
    if args.compare_frames:
        env["FPGAFLOW_OPENXC7_ASSEMBLER"] = "compare"
    command = [args.cli, "build", "counter.v", "pins.xdc", "--top", "counter", "--device",
               "xc7a35tcpg236-1", "--freq", str(target), "--seeds", "1", "--rebuild", "-o", "out"]
    if mode in ("area", "tight"):
        command.extend(["--objective", "minimum-area"])
    with (directory / "build.log").open("wb") as log:
        proc = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, cwd=directory, env=env, timeout=300)
    if proc.returncode:
        raise RuntimeError(f"Build failed, inspect {directory / 'build.log'}")
    out = directory / "out"
    report = json.loads((out / "flow.json").read_bytes())
    pack = (out / "pack.log").read_text(encoding="utf-8")
    if (report["verdict"] != "Verified" or report["reused"] or report["synthesis_reused"]
            or report["implementation_reused"] or "Image readback matched" not in pack):
        raise RuntimeError(f"Expected a fresh, verified image at {out}")
    if args.compare_frames and "Native and reference frames matched exactly." not in pack:
        raise RuntimeError(f"Missing independent assembler check in {out}")
    mapped = report["placement_input"] == "route_input.json"
    if mapped != ((width >= 28 and mode == "auto") or mode == "area"):
        raise RuntimeError(f"Unexpected mapping choice for {directory}")
    if mode in ("area", "tight"):
        search = report["optimization"]
        paired = [t for t in search["trials"] if t["mapping"].endswith(" + dual LUTs")]
        if len(paired) != 1 or (paired[0]["mapping"] == search["selected"]) != (mode == "area"):
            raise ValueError(f"Unexpected dual-output candidate selection in {out}")
        if mode == "tight" and (paired[0]["status"] != "Missed target" or paired[0]["mhz"] >= target
                                or report["timing"]["fmax"] < target):
            raise ValueError(f"Expected the faster carry chain at {target} MHz in {out}")
    pairs = audit(out, sites) if mapped else 0
    stats = json.loads((out / "route.report.json").read_bytes())
    usage = stats["utilization"]
    physical = placements(out / "post_pnr.json", usage["SLICE_LUTX"]["used"])
    count = usage["SLICE_FFX"]["used"]
    carries = usage.get("CARRY4", {}).get("used", 0)
    if count != width or (mapped and carries != 0):
        raise RuntimeError(f"Unexpected register or carry count in {directory}")
    return dict(width=width, mode=mode, target_mhz=target, sites=physical, registers=count, carries=carries,
                paired_luts=pairs, mhz=report["timing"]["fmax"], verdict=report["verdict"],
                readback=True, frames_compared=args.compare_frames,
                synth_sha256=hashlib.sha256((out / "synth.json").read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "gui/target/release" /
                        ("fpgaflow.exe" if os.name == "nt" else "fpgaflow"))
    parser.add_argument("--openxc7", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--compare-frames", action="store_true")
    args = parser.parse_args()
    args.cli = args.cli.resolve()
    args.openxc7 = args.openxc7.resolve()
    args.work = args.work.resolve()
    args.work.mkdir(parents=True)
    sites = locations(args.openxc7 / "share/nextpnr/external/prjxray-db/artix7/xc7a50t/tilegrid.json")
    jobs = []
    for width in WIDTHS:
        jobs.extend([(width, "reference"), (width, "auto")])
        if 16 <= width < 28:
            jobs.append((width, "area"))
    jobs.append((16, "tight"))
    with ThreadPoolExecutor(max_workers=args.jobs) as pool, (args.work / "results.csv").open(
            "w", encoding="utf-8", newline="") as output:
        writer = None
        originals = {}
        for row in pool.map(lambda job: run(args, sites, *job), jobs):
            # Minimum area may choose a different Yosys mapping.
            if (row["mode"] in ("reference", "auto")
                    and originals.setdefault(row["width"], row["synth_sha256"]) != row["synth_sha256"]):
                raise ValueError(f"Different synthesis at width {row['width']}")
            if writer is None:
                writer = csv.DictWriter(output, fieldnames=row)
                writer.writeheader()
            writer.writerow(row)
            output.flush()
            print(row["width"], row["mode"], row["sites"], row["mhz"], flush=True)


if __name__ == "__main__":
    main()
