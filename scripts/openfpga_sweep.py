#!/usr/bin/env python3
"""Rebuild an XOR, registered XOR or bidirectional pin on every OpenFPGA target."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from pathlib import Path
import tempfile

from openfpga_build import GREEN, PREFIX, build, parts

SAMPLES = Path(__file__).resolve().parents[1] / "results/openfpga"


def run(case):
    part, pins = case
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        pads = ["P3", "P4", "P5", "P6"] if part in GREEN else list(pins)[:4]
        if args.bidirectional:
            # Cover every dedicated input available on the 32-macrocell parts.
            if "IPAD0" in pins.values():
                pads[0] = next(p for p, site in pins.items() if site == "IPAD0")
        pads = pads[:len(ports)]
        pcf = folder / "pins.pcf"
        pcf.write_text("".join(f"set_io {n} {p}\n" for n, p in zip(ports, pads)))
        try:
            result = build(part, "top", [SAMPLES / source], pcf, folder / "out", args.toolchain)
        except Exception as e:
            raise RuntimeError(f"{part} {pads}: {e}") from e
        if args.bidirectional and result["tristate_pins"] != [pads[2]]:
            raise RuntimeError(f"{part}: wrong tri-state output")
        if result["equivalence"] != "proved":
            raise RuntimeError(f"{part}: {result['equivalence']}")
        return [part, *pads, result["image"], result["bytes"], result["sha256"], "proved"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, default=PREFIX)
    parser.add_argument("--csv", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--registered", action="store_true")
    mode.add_argument("--bidirectional", action="store_true")
    args = parser.parse_args()
    if args.bidirectional:
        source, ports = "bidirectional.v", ["data", "enable", "pad", "sampled"]
    else:
        source = "registered.v" if args.registered else "xor.v"
        ports = ["a", "b", "y"] + (["clk"] if args.registered else [])
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(run, parts()))
    with args.csv.open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["part", *ports,
                         "image", "bytes", "sha256", "equivalence"])
        writer.writerows(rows)
    print(len(rows), "images built and proved equivalent")
