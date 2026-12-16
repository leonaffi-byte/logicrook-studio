#!/usr/bin/env python3
"""Audit routed Artix-7 LUT6_2 pairs against all 64 physical FASM INIT bits."""
import argparse
import json
from pathlib import Path
import re


def locations(grid):
    result = {}
    for tile, info in json.loads(grid.read_bytes()).items():
        for name, typ in info["sites"].items():
            m = re.fullmatch(r"SLICE_X(\d+)Y\d+", name)
            if m:
                result[name] = f"{tile}.{typ}_X{int(m[1]) % 2}"
    return result


def check_local_registers(placed, features, site, slot, lo, hi, prefix):
    """Check actual local D and Q selections for a placed split LUT6_2."""
    ff5 = placed.get(f"{site}/{slot}5FF")
    ff6 = placed.get(f"{site}/{slot}FF")
    if not ff5 or ff5["connections"]["D"] != lo["connections"]["O5"]:
        return False
    key = f"{prefix}.{slot}"
    required = {key + "5FFMUX.IN_A"}
    forbidden = {key + "5FFMUX.IN_B"}
    if ff5["connections"].get("Q"):
        required.add(key + f"OUTMUX.{slot}5Q")
    both = bool(ff6 and ff6["connections"]["D"] == hi["connections"]["O6"])
    if both:
        required.add(key + "FFMUX.O6")
    if not required.issubset(features) or forbidden.intersection(features):
        raise ValueError(f"Wrong local register mux at {site}/{slot}")
    return both


def audit(directory, sites, netlist="route_input.json", *, counts=None):
    modules = json.loads((directory / netlist).read_bytes())["modules"]
    placed = json.loads((directory / "post_pnr.json").read_bytes())["modules"]["top"]["cells"]
    power = {cell["connections"]["Y"][0] for cell in placed.values() if cell["type"] == "PSEUDO_VCC"}
    fasm = {}
    bels = {cell["attributes"]["NEXTPNR_BEL"]: cell for cell in placed.values()
            if cell["type"] == "SLICE_FFX"}
    features = set()
    local = 0
    for line in (directory / "design.fasm").read_text(encoding="utf-8").splitlines():
        if "FFMUX" in line or "OUTMUX" in line:
            features.add(line.strip())
        m = re.fullmatch(r"(\S+\.[ABCD]LUT)\.INIT\[63:0\] = 64'b([01]{64})", line.strip())
        if m:
            if m[1] in fasm:
                raise ValueError(f"Duplicate INIT for {m[1]}")
            fasm[m[1]] = int(m[2], 2)
    pairs = 0
    for module in modules.values():
        for name, lut in module.get("cells", {}).items():
            if lut["type"] != "LUT6_2" or lut["connections"].get("I5") != ["1"]:
                continue
            low, high = [placed[name + "$LUT" + half] for half in "56"]
            bel = low["attributes"]["NEXTPNR_BEL"]
            site, slot = bel.split("/")
            if slot[1:] != "5LUT" or high["attributes"]["NEXTPNR_BEL"] != f"{site}/{slot[0]}6LUT":
                raise ValueError(f"{name} did not share a LUT")
            if high["connections"]["A6"][0] not in power:
                raise ValueError(f"{name} missing tied-high selector")
            physical = fasm[f"{sites[site]}.{slot[0]}LUT"]
            truth = int(lut["parameters"]["INIT"], 2)
            for half, cell in enumerate((low, high)):
                pins = []
                for p in range(1, 6):
                    if low["connections"][f"A{p}"] != high["connections"][f"A{p}"]:
                        raise ValueError(f"{name} inputs differ")
                    # Padding inputs tied to ground can share one physical pin.
                    names = cell["attributes"].get(f"X_ORIG_PORT_A{p}", "").split()
                    pins.extend((p - 1, int(name.removeprefix("I"))) for name in names)
                if sorted(pin for _, pin in pins) != list(range(5)):
                    raise ValueError(f"{name} incomplete input permutation")
                for address in range(32):
                    original = sum(((address >> i) & 1) << pin for i, pin in pins)
                    expected = (truth >> (32 * half + original)) & 1
                    actual = (physical >> (32 * half + address)) & 1
                    if actual != expected:
                        raise ValueError(f"{name} INIT mismatch at {bel}, half {half}, bit {address}")
            local += check_local_registers(bels, features, site, slot[0], low, high, sites[site])
            pairs += 1
    if not pairs:
        raise ValueError(f"No paired LUTs found under {directory}")
    if counts is not None:
        counts.update(pairs=pairs, local_register_pairs=local)
    return pairs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tilegrid", type=Path, required=True, help="Project X-Ray tilegrid.json for the target die")
    parser.add_argument("builds", type=Path, nargs="+", help="build directories with selected dual LUT placements")
    args = parser.parse_args()
    sites = locations(args.tilegrid)
    for directory in args.builds:
        counts = {}
        pairs = audit(directory, sites, counts=counts)
        print(f"{directory}: {pairs} paired sites, {counts['local_register_pairs']} local register pairs, "
              f"{64 * pairs} matching physical INIT bits")


if __name__ == "__main__":
    main()
