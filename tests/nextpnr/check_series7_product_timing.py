#!/usr/bin/env python3
"""Route stock and Fast FIR netlists with a common DSP-aware timing model."""
import argparse
import csv
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from analyze_artix7 import placements
from benchmark_artix7 import EXE, resources, run
from benchmark_series7 import PARTS, validate
from check_series7_products import check_route, sha
from check_series7_profiles import DIES


def coverage(report, path, paired):
    cells = json.loads(path.read_bytes())["modules"]["top"]["cells"]
    dsps = {k for k, c in cells.items() if c["type"] == "DSP48E1_DSP48E1"}
    links = set()
    operands = set()
    for net in report["detailed_net_timings"]:
        for end in net["endpoints"]:
            if end["cell"] not in dsps:
                continue
            pin = end["port"]
            if pin.startswith(("A", "B")) and pin[1:].isdigit():
                operands.add((end["cell"], pin[0]))
            if not pin.startswith("PCIN"):
                continue
            if (net["driver"] not in dsps or net["port"] != "PCOUT" + pin[4:]
                    or net["event"] != end["event"] or not end["event"].startswith("posedge ")
                    or end["delay"][1] <= 0):
                raise ValueError(f"Missing synchronous cascade arc at {pin} in {path}")
            links.add((end["cell"], pin))
    if len(links) != (192 if paired else 0) or len(operands) != (8 if paired else 16):
        raise ValueError(f"Unexpected timing endpoints in {path}: {len(links)}, {len(operands)}")
    return len(links)


def compare(args, family, part):
    case = args.profiles / family / "fir"
    pins = case / "pins.xdc"
    paired = case / "fast-check/out"
    flow = validate(paired, part, True, pins.read_bytes())
    if flow["verdict"] != "Verified" or (case / "stock-1/pins.xdc").read_bytes() != pins.read_bytes():
        raise ValueError(f"Missing control or checked mapping in {case}")
    delay = Path(flow["bitstream"]).parent / "s1.delay"
    chip = args.openxc7 / "share/nextpnr/himbaechel/xilinx" / ("chipdb-" + DIES[family] + ".bin")
    router = args.toolchain / "xc7-router" / ("fpgaflow-xc7" + EXE)
    for source, input_file in (("stock", case / "stock-1/synth.json"), ("fast", paired / "route_input.json")):
        for seed in range(1, args.seeds + 1):
            work = args.work / family / f"{source}-{seed}"
            work.mkdir(parents=True)
            (work / "pins.xdc").write_bytes(pins.read_bytes())
            (work / "delay.bin").write_bytes(delay.read_bytes())
            run([router, "--chipdb", chip, "--device", part, "--json", input_file,
                 "--detailed-timing-report", "--timing-allow-fail", "--freq", "50", "--seed", str(seed),
                 "-o", "xdc=pins.xdc", "-o", "delay-matrix=delay.bin", "-o", "fasm=design.fasm",
                 "--write", "route.json", "--report", "report.json"], work, "route.log", os.environ)
            log = (work / "route.log").read_text(encoding="utf8")
            marker = f"DSP48E1 timing: 8 slices, {4 if source == 'fast' else 0} cascades"
            if marker not in log or sha(work / "delay.bin") != sha(delay):
                raise ValueError(f"Changed delay matrix or missing DSP timing in {work}")
            path = work / "route.json"
            check_route(path, source == "fast")
            report = json.loads((work / "report.json").read_bytes())
            row = resources(report)
            row["sites"] = placements(path, row["lut"])
            links = coverage(report, path, source == "fast")
            yield dict(family=family, part=part, source=source, seed=seed, **row, timed_pcin_bits=links,
                       netlist_sha256=sha(input_file), pins_sha256=sha(pins), delay_sha256=sha(delay))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("profiles", "toolchain", "openxc7", "work"):
        parser.add_argument("--" + arg, type=lambda s: Path(s).resolve(), required=True)
    parser.add_argument("--seeds", type=int, default=3)
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    with (args.work / "common_router.csv").open("x", newline="", encoding="utf8") as out:
        writer = None
        for family, part in PARTS.items():
            for row in compare(args, family, part):
                if writer is None:
                    writer = csv.DictWriter(out, fieldnames=list(row), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                print(family, row["source"], row["seed"], row["mhz"], row["sites"], flush=True)


if __name__ == "__main__":
    main()
