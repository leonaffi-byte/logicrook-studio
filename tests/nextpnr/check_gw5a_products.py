#!/usr/bin/env python3
"""Verify GW5A-25A products and grade-specific timing in both build objectives."""
import argparse
import csv
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from benchmark_gowin import PRODUCTS, ROOT, TARGETS, digest, measure, product_arcs


def check(folder, top, mode, die, part):
    out = folder / "out"
    values = measure(out, die, part, digest(out / "pins.cst"), checked=True)
    if values["dsp"] != (4 if top in ("dot", "dotsgn") else 1):
        raise ValueError(f"Unexpected multiplier use on {top}")
    log = (out / "best.log").read_text(errors="replace")
    if "Hold/min time violation" in log or "using dedicated routing." in log:
        raise ValueError(f"Clock route or hold failure on {top}")
    arcs = product_arcs(out, part[-5:])
    if top != "mulout" and not arcs:
        raise ValueError(f"No multiplier on the timed path for {top}")
    if top == "mulout":
        # The multiplier is fed directly by the input pads. The internal
        # register-to-register Fmax does not describe that path.
        values["mhz"] = ""
    delays = ",".join(f"{step['delay']:.3f}" for step in arcs)
    return dict(design=top, objective=mode, part=part, path_delay_ns=delays,
                simulation="pass", formal="pass", **values)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--grade", choices=["C1/I0", "C2/I1"], default="C2/I1")
    args = parser.parse_args()
    work = args.work.resolve()
    if not args.audit:
        work.mkdir(parents=True)
    die, part = TARGETS["gw5a"]
    part = part.removesuffix("C2/I1") + args.grade
    rows = []
    for name in (*PRODUCTS, "mulout"):
        for mode in ("performance", "minimum-area"):
            folder = work / mode / name
            if not args.audit:
                folder.mkdir(parents=True)
                source = ROOT / "designs" / f"cov_{name}_lifcl" / "cov.v"
                cmd = [args.cli.resolve(), "build", source, "--top", "cov", "--device", f"{die}:{part}",
                       "--freq", "50", "--seeds", "1", "--objective", mode, "--rebuild", "-o", "out"]
                if mode == "performance":
                    cmd.append("--auto-pins")
                else:
                    cmd.extend(["--constraints", work / "performance" / name / "out/pins.cst"])
                env = dict(os.environ, FPGAFLOW_GOWIN=str(args.suite.resolve()),
                           FPGAFLOW_GOWIN_PACKER="optimized", FPGAFLOW_GW5A_OUTPUT_REGISTERS="off",
                           TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder))
                with (folder / "build.log").open("xb") as stream:
                    subprocess.run(cmd, stdout=stream, stderr=subprocess.STDOUT, cwd=folder,
                                   env=env, check=True, timeout=300)
            rows.append(check(folder, name, mode, die, part))
        if rows[-1]["cst"] != rows[-2]["cst"]:
            raise ValueError(f"Pin assignments differ on {name}")
        print(name, "passed both objectives", flush=True)
    output = work / "results.csv"
    if args.audit:
        expected = list(csv.DictReader(output.read_text().splitlines()))
        if expected != [{k: str(v) for k, v in row.items()} for row in rows]:
            raise ValueError("Product evidence differs from the saved results")
    else:
        with output.open("x", newline="", encoding="ascii") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
