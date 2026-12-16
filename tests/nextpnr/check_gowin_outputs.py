#!/usr/bin/env python3
"""Build or audit matched Gowin multiplier tests with and without reset."""
import argparse
import csv
import os
from pathlib import Path
import re
import subprocess

from check_gowin_products import TARGETS, check, source
from check_gw5a_registers import ROOT, digest, read, repack


def cases():
    for target in TARGETS:
        for case, width in (("small8", 8), ("plain8", 8), ("plain16", 16), ("mul16", 16)):
            rtl = source(width)
            if case.startswith("plain"):
                rtl = rtl.replace("rst ? 0 : a*b", "a*b").replace(", rst,", ",")
            yield target, "minimum-area", case, "mul", rtl, width
        if target in TARGETS[:2]:
            for case, width in (("mulcomb", 8), ("mulinreg", 9)):
                path = ROOT / "designs" / f"cov_{case}_lifcl/cov.v"
                yield target, "fast-build", case, "cov", path.read_text(encoding="ascii"), width


def build(args, folder, target, mode, top, rtl):
    folder.mkdir(parents=True)
    name = top + ".v"
    (folder / name).write_text(rtl, encoding="ascii", newline="\n")
    env = dict(os.environ, FPGAFLOW_GOWIN=str(args.suite),
               FPGAFLOW_GOWIN_PACKER="optimized", PYTHONDONTWRITEBYTECODE="1")
    cmd = [args.cli, "build", name, "--device", target, "--top", top, "--freq", "30",
           "--objective", mode, "--auto-pins", "--seeds", "1", "--rebuild", "-o", "out"]
    with (folder / "build.log").open("xb") as log:
        result = subprocess.run(cmd, cwd=folder, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=180)
    if result.returncode != (3 if target.endswith("EES") else 0):
        raise ValueError(f"Unexpected exit code {result.returncode} in {folder}")


def measure(folder, target, mode, case, top, rtl, width, updated):
    device, part = target.split(":")
    es = part.endswith("EES")
    out = folder / "out"
    flow = read(out / "flow.json")
    post = read(out / "post_pnr.json")["modules"]["top"]
    kind = "MULT9X9" if width <= 9 else "MULT18X18"
    packed = not es and (case == "mul16" or updated)
    if top == "mul":
        check(out, part, width, mode, packed=packed)
    image = digest(out / "design.fs")
    [product] = [c for c in post["cells"].values() if c["type"].startswith("MULT")]
    registered = product["parameters"].get("OUT_REG") == "1"
    report = read(out / "route.report.json")
    if ((folder / (top + ".v")).read_text(encoding="ascii") != rtl
            or flow["part"] != part or flow["device"] != device or flow["sha256"] != image
            or flow["build"] != "ok" or post["settings"]["packer.partno"] != part
            or any(flow[k] for k in ("synthesis_reused", "implementation_reused", "verification_reused"))
            or flow["check"]["state"] != "pass" or "2000 cycles" not in flow["check"]["line"]
            or flow["formal"]["state"] != "pass" or flow["selected_seed"] != 1
            or len(flow["seeds"]) != 1 or flow["timing"]["targets"]["clock"] != 30
            or product["type"] != kind or report["utilization"][kind]["used"] != 1
            or registered != packed or (flow["placement_input"] == "route_input.json") != packed
            or "Hold/min time violation" in (out / "best.log").read_text()
            or (packed and product["parameters"] != {"OUT_REG": "1", "MULT_RESET_MODE": "SYNC"})):
        raise ValueError(f"Invalid comparison in {out}")
    mhz = flow["timing"]["fmax"]
    if es:
        if mhz is not None or report["critical_paths"] or report["fmax"]:
            raise ValueError(f"Unexpected engineering sample timing in {out}")
    else:
        [clock] = report["fmax"].values()
        if (flow["verdict"] != "Verified" or flow["timing"]["state"] != "met"
                or abs(clock["achieved"] - mhz) > .006 or clock["constraint"] != 30):
            raise ValueError(f"Unexpected clock result in {out}")
    regs = int(re.search(r"(\d+) matched registers", flow["formal"]["line"])[1])
    return dict(lut4=report["utilization"]["LUT4"]["used"], dff=report["utilization"]["DFF"]["used"],
                mhz=mhz or "", image=image, synth=digest(out / "synth.json"),
                pins=digest(out / "pins.cst"), registers=regs, dsp=kind)


def compare(args, data):
    target, mode, case, top, rtl, width = data
    path = Path(re.sub("[:/]", "_", target)) / mode / case
    if not args.compare:
        build(args, args.work / path, target, mode, top, rtl)
        return
    folder = args.work / path
    before = measure(args.compare / path, *data, False)
    after = measure(folder, *data, True)
    for field in ("synth", "pins", "registers", "dsp"):
        if before[field] != after[field]:
            raise ValueError(f"Different {field} in {path}")
    device, part = target.split(":")
    moved = 0 if part.endswith("EES") or case == "mul16" else (16 if top == "cov" else 8)
    if any(before[key] - after[key] != moved for key in ("lut4", "dff")):
        raise ValueError(f"Unexpected resource change in {path}")
    if moved:
        die = "GW1NS-4" if device == "GW1NSR-4C" else device
        if not args.audit:
            repack(args, folder, die, after["dsp"])
        control = read(folder / "out/post_pnr.json")
        for c in control["modules"]["top"]["cells"].values():
            if c["type"] == after["dsp"]:
                c["parameters"] = {}
        if (control != read(folder / "bypass.json") or digest(folder / "stock.fs") != after["image"]
                or digest(folder / "bypass.fs") == after["image"]):
            raise ValueError(f"Independent packer check failed in {path}")
    elif before != after:
        raise ValueError(f"Control changed in {path}")
    row = dict(device=device, part=part, objective=mode, design=case, width=width,
               reset="sync" if case in ("small8", "mul16") else "none",
               dsp=after["dsp"], moved=moved, registers=after["registers"])
    for field in ("lut4", "dff", "mhz", "image"):
        row["previous_" + field] = before[field]
        row[field] = after[field]
    return dict(**row, simulation="pass", formal="pass", stock_match="yes" if moved else "",
                bypass_changed="yes" if moved else "", synth=after["synth"], pins=after["pins"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--suite", type=Path, required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--cli", type=Path, help="generate the tests using this CLI and installed toolchain")
    action.add_argument("--compare", type=Path, help="previous build directory to compare with --work")
    parser.add_argument("--audit", action="store_true", help="recheck saved comparison, skipping packing")
    args = parser.parse_args()
    args.suite = args.suite.resolve()
    args.work = args.work.resolve()
    if args.cli:
        if args.audit:
            parser.error("--audit requires --compare")
        args.cli = args.cli.resolve()
    rows = [compare(args, data) for data in cases()]
    if args.compare:
        output = args.work / "results.csv"
        if args.audit:
            with output.open(newline="") as stream:
                if list(csv.DictReader(stream)) != [{k: str(v) for k, v in row.items()} for row in rows]:
                    raise ValueError("Comparison no longer matches saved builds")
        else:
            with output.open("x", newline="", encoding="ascii") as stream:
                writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)
        print(len(rows), "checked pairs")


if __name__ == "__main__":
    main()
