#!/usr/bin/env python3
"""Recheck the verified placements and timed images of benchmark_series7.py."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys

from check_artix7_pairs import audit as audit_pairs, locations

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from benchmark_series7 import PARTS, DESIGNS, check_cross_assembly, stats, validate
from check_fpga_benchmarks import audit, read, require

DIES = {"spartan7": "xc7s50", "kintex7": "xc7k70t", "zynq7": "xc7z020", "artix7": "xc7a50t"}


def verify(work, kit):
    """Use the single shared stock control and every stored native placement."""
    profiles = {"native": ""}
    for name in ("fast", "previous"):
        if (work / f"{name}_trials.csv").exists():
            profiles[name] = name + "_"
    samples = {}
    for profile, prefix in profiles.items():
        rows = read(work / (prefix + "trials.csv"))
        audit(rows, read(work / (prefix + "summary.csv")))
        samples[profile] = rows
        control = [r for r in rows if r["mode"] == "stock"]
        require(control == [r for r in samples["native"] if r["mode"] == "stock"],
                f"Different stock measurements in {profile}")

    db = kit / "share/nextpnr/external/prjxray-db"
    grids = {}
    for case in read(work / "summary.csv"):
        family, part, top = case["family"], case["part"], case["top"]
        require(PARTS[family] == part, f"Unexpected part {part}")
        if family not in grids:
            grids[family] = locations(db / family / DIES[family] / "tilegrid.json")
        path = work / family / top
        hdl = top + ".v"
        source = (ROOT / "designs" / DESIGNS[top] / hdl).read_bytes()
        pins = (path / "pins.xdc").read_bytes()
        xdc = hashlib.sha256(pins).hexdigest()
        for mode, rows in samples.items():
            folder = path if mode == "native" else path / (mode + "-check")
            out = folder / "out"
            require((folder / hdl).read_bytes() == source, f"Changed HDL in {folder}")
            flow = validate(out, part, mode == "fast", pins)
            require(flow["verdict"] == "Verified" and flow["selected_seed"] == 1
                    and flow["formal"]["state"] == flow["check"]["state"] == "pass"
                    and not flow["verification_reused"], f"Missing proof in {out}")
            check_cross_assembly((out / "pack.log").read_text(encoding="utf8"), part)
            values = stats(out)
            usage = {r["name"]: r["used"] for r in flow["utilization"]}
            require(usage["LUT_SITES"] == values["sites"], f"Wrong physical site count in {out}")
            netlist = flow["placement_input"]
            cells = json.loads((out / netlist).read_bytes())["modules"][top]["cells"]
            expected = sum(c["type"] == "LUT6_2" and c["connections"]["I5"] == ["1"]
                           for c in cells.values())
            counts = dict(pairs=0, local_register_pairs=0)
            if expected:
                audit_pairs(out, grids[family], netlist, counts=counts)
                require(counts["pairs"] == expected, f"Missing paired LUTs in {out}")
            for row in rows:
                if row["part"] != part or row["top"] != top:
                    continue
                stock = row["mode"] == "stock"
                if stock and mode != "native":
                    continue
                trial = path / f"{'stock' if stock else mode}-{row['sample']}"
                require((trial / hdl).read_bytes() == source and (trial / "pins.xdc").read_bytes() == pins
                        and row["xdc"] == xdc, f"Different inputs in {trial}")
                trial_out = trial if stock else trial / "out"
                if not stock:
                    timed = validate(trial_out, part, mode == "fast", pins)
                    require(timed["selected_seed"] == 1 and row["image"] == values["image"],
                            f"Timed image differs from verified image in {trial_out}")
                require(all(str(v) == row[k] for k, v in stats(trial_out).items()),
                        f"Stored measurements differ in {trial_out}")
            yield dict(family=family, part=part, top=top, profile=mode, seed=1, **values, **counts,
                       simulation="pass", formal="pass", reference_match=True, readback=True,
                       source=hashlib.sha256(source).hexdigest(), xdc=xdc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--openxc7", type=Path, required=True)
    parser.add_argument("--audit", action="store_true", help="compare against an existing verification.csv")
    args = parser.parse_args()
    records = list(verify(args.work, args.openxc7))
    path = args.work / "verification.csv"
    if args.audit:
        require(read(path) == [{k: str(v) for k, v in row.items()} for row in records],
                "Verification record differs from stored results")
    else:
        with path.open("x", encoding="utf8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=records[0].keys(), lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
    print(f"Verified {len(records)} placements and {sum(r['pairs'] for r in records)} LUT pairs")


if __name__ == "__main__":
    main()
