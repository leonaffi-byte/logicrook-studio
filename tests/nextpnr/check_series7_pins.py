#!/usr/bin/env python3
"""Exercise every package ball restored by --extended-pins. Offline use only."""
import argparse
import csv
import json
import os
from pathlib import Path
import subprocess

from check_series7 import check_cross_assembly, image_hash, table

# Known stock clock and data inputs from the counter builds. Leave all of
# the additional pads available as outputs so each is physically exercised.
INPUTS = {"FGGA484": ("AA14", "A21"), "FGGA676": ("AA10", "AA17"),
          "FFG900": ("AB27", "AA13"), "FFV900": ("AB27", "AA13")}


def design(model, package, missing, folder):
    n = len(missing)
    clk, data = INPUTS[package]
    ports = {"clk": clk, "din": data}
    ports.update({f"q[{i}]": ball for i, ball in enumerate(missing)})
    if n != (150 if model.startswith("XC7S") else 12) or len(set(ports.values())) != n + 2:
        raise ValueError(f"Check expected package omissions on {model} {package}")
    if folder is None:
        return ports
    rtl = f"""module pads(input clk, input din, output reg [{n-1}:0] q);
    always @(posedge clk)
        q <= {{q[{n-2}:0], din}};
endmodule
"""
    xdc = []
    for port, ball in ports.items():
        xdc.append(f"set_property PACKAGE_PIN {ball} [get_ports {{{port}}}]")
        xdc.append(f"set_property IOSTANDARD LVCMOS33 [get_ports {{{port}}}]")
    (folder / "pads.v").write_text(rtl, encoding="ascii")
    (folder / "trial.xdc").write_text("\n".join(xdc) + "\n", encoding="ascii")
    return ports


def check(out, db, part, ports):
    info = json.loads((out / "flow.json").read_bytes())
    if (info["part"] != part or info["check"]["state"] != "pass" or info["formal"]["state"] != "pass"
            or info["verdict"] != "Verified" or info["reused"] or info["implementation_reused"]
            or info["synthesis_reused"]):
        raise ValueError(f"Unverified, mismatched or reused build for {part}")
    check_cross_assembly((out / "pack.log").read_text(), part)
    with (db / part / "package_pins.csv").open(newline="") as stream:
        sites = {row["pin"]: row["site"] for row in csv.DictReader(stream)}
    cells = json.loads((out / "post_pnr.json").read_bytes())["modules"]["top"]["cells"]
    pads = {name: c["attributes"] for name, c in cells.items() if c["type"] == "PAD"}
    if pads.keys() != ports.keys():
        raise ValueError(f"Missing or extra pads on {part}")
    for name, ball in ports.items():
        pad = pads[name]
        if pad["PACKAGE_PIN"] != ball or pad["NEXTPNR_BEL"].split("/")[0] != sites[ball]:
            raise ValueError(f"Wrong I/O location on {part} {name}")
    return dict(part=part, restored_outputs=len(ports) - 2, checked_pads=len(ports),
                simulation="pass", formal="pass", reference_match=True, readback=True,
                bit_without_timestamp_sha256=image_hash(out))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cli", required=True, type=Path)
    ap.add_argument("--toolchain", required=True, type=Path)
    ap.add_argument("--openxc7", required=True, type=Path)
    ap.add_argument("--work", required=True, type=Path)
    ap.add_argument("--audit", action="store_true")
    args = ap.parse_args()
    work = args.work.resolve()
    if not args.audit:
        work.mkdir(parents=True)
    result = []
    for row in table("series7_packages.tsv"):
        if row["missing_pins"] == "-":
            continue
        model, pkg = row["device"], row["package"]
        part = (model + pkg).lower() + "-1"
        folder = work / part
        family = "spartan7" if model.startswith("XC7S") else "zynq7"
        if not args.audit:
            folder.mkdir()
        ports = design(model, pkg, row["missing_pins"].split(","), None if args.audit else folder)
        if not args.audit:
            env = dict(os.environ, FPGAFLOW_TOOLCHAIN=str(args.toolchain.resolve()),
                       FPGAFLOW_OPENXC7=str(args.openxc7.resolve()), FPGAFLOW_OPENXC7_ROUTER="optimized",
                       FPGAFLOW_OPENXC7_ASSEMBLER="compare", TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder))
            cmd = [args.cli.resolve(), "build", "pads.v", "--device", part, "--constraints", "trial.xdc",
                   "--top", "pads", "--freq", "50", "--seeds", "1", "--rebuild", "-o", "out"]
            with (folder / "build.log").open("wb") as log:
                subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env,
                               cwd=folder, check=True, timeout=600)
        result.append(check(folder / "out", args.toolchain / "xc7-pins" / family, part, ports))
        print(part, "verified", len(ports) - 2, "restored pins", flush=True)
    if len(result) != 8 or sum(r["restored_outputs"] for r in result) != 648:
        raise ValueError("Incomplete coverage")
    output = work / "results.csv"
    if args.audit:
        rows = list(csv.DictReader(output.read_text().splitlines()))
        if rows != [{k: str(v) for k, v in r.items()} for r in result]:
            raise ValueError("Results do not match the saved artifact checks")
    else:
        with output.open("x", newline="", encoding="ascii") as stream:
            writer = csv.DictWriter(stream, fieldnames=result[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(result)


if __name__ == "__main__":
    main()
