#!/usr/bin/env python3
"""Repeat the explicit-pin serial CRC trials on the nine untimed Gowin codes."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from check_gowin import ROOT, cases, readback


def run(args, row, target, die, pins, alternate=False):
    code = target["part"]
    name = code + ("-alternate" if alternate else "")
    folder = args.work / row["objective"] / name
    folder.mkdir(parents=True)
    locs = {k: row[k] for k in ("clk", "rst", "din", "dout")}
    if alternate:
        # D3 is a global-capable pad. nextpnr warns about the data net.
        locs["din"] = "D3"
    if len(set(locs.values())) != 4 or not set(locs.values()) <= pins.keys():
        raise ValueError(f"Bad pin assignment for {code}")
    cst = "".join(f'IO_LOC "{k}" {v};\nIO_PORT "{k}" IO_TYPE=LVCMOS33;\n' for k, v in locs.items())
    (folder / "design.cst").write_text(cst, encoding="ascii")
    shutil.copyfile(ROOT / "tests/nextpnr/serial_crc.v", folder / "serial_crc.v")
    cmd = [args.cli, "build", "serial_crc.v", "design.cst", "--top", "serial_crc",
           "--device", f"{die}:{code}", "--objective", row["objective"], "--freq", "101",
           "--seeds", "2", "--rebuild", "-o", "out"]
    env = dict(os.environ, TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder))
    with (folder / "build.log").open("xb") as log:
        proc = subprocess.run(cmd, cwd=folder, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=600)
    if proc.returncode != 3:
        raise ValueError(f"Expected an untimed result in {folder}")
    out = folder / "out"
    info = json.loads((out / "flow.json").read_bytes())
    if (info["part"] != code or info["package"] != row["package"] or info["device"] != die
            or info["build"] != "ok" or info["verdict"] != "Not fully verified"
            or info["check"]["state"] != "pass" or info["formal"]["state"] != "pass"
            or info["timing"]["state"] != "not run" or info["timing"]["fmax"] is not None
            or any(info[k] for k in ("reused", "synthesis_reused", "implementation_reused", "verification_reused"))):
        raise ValueError(f"Unexpected status in {out}")
    if (sorted(s["seed"] for s in info["seeds"]) != [1, 2]
            or any(s["rc"] != "0" or s["mhz"] is not None or "untimed" not in s["routing"] for s in info["seeds"])):
        raise ValueError(f"Missing or timed route in {out}")
    cst = (out / "pins.cst").read_text(encoding="utf8")
    if dict(re.findall(r'^IO_LOC "([^"]+)" ([A-Z0-9]+);$', cst, re.M)) != locs:
        raise ValueError(f"Pins changed in {out}")
    routed = json.loads((out / "post_pnr.json").read_bytes())["modules"]["top"]
    wires = routed["netnames"]["clk_IBUF_I_O"]["attributes"]["ROUTING"].split(";")[::3]
    notes = "\n".join(info["notes"])
    log = (out / "best.log").read_text(encoding="utf8", errors="replace")
    failed = re.search(r"Failed to route net '([^']+)' from .+ using dedicated routing\.", log)
    if alternate:
        if (not failed or not re.fullmatch(r"din_IBUF_I_O\[\d+\]", failed[1])
                or f"dedicated routing for net '{failed[1]}'" not in notes):
            raise ValueError(f"Data pin warning disagrees with router log in {out}")
    elif failed or "dedicated routing for net" in notes:
        raise ValueError(f"Unexpected dedicated routing warning in {out}")
    if (not any("/SPINE" in w for w in wires) or "clock routing fell back" in notes
            or "both a global spine" in notes or "frame CRCs" not in notes):
        raise ValueError(f"Incorrect routing or file checks in {out}")
    image = hashlib.sha256((out / "design.fs").read_bytes()).hexdigest()
    used = {item["name"]: item["used"] for item in info["utilization"]}
    if (image != info["sha256"] or used["IOB"] != 4 or used["DFF"] != int(row["ff"])
            or used["LUT4"] != int(row["lut4"])
            or not alternate and (image != row["image_sha256"] or info["selected_seed"] != int(row["selected_seed"]))):
        raise ValueError(f"Image, seed or utilization mismatch in {out}")
    if args.readback:
        readback(out, target, die)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--readback", type=Path, help="Accelerated gowin-pack directory for fuse comparisons")
    args = parser.parse_args()
    args.cli = args.cli.resolve()
    args.work = args.work.resolve()
    if args.readback:
        if not __debug__ or not (args.readback / "apycula/bslib.py").is_file():
            parser.error("Use a gowin-pack directory with Python assertions enabled")
        sys.path.insert(0, str(args.readback.resolve()))
    jobs = {part["part"]: (part, die, pins) for part, die, pins in cases(untimed=True)}
    with (ROOT / "results/gowin/untimed_serial.csv").open(encoding="utf8", newline="") as src:
        rows = list(csv.DictReader(src))
    expected = {(part, mode) for part in jobs for mode in ("performance", "minimum-area")}
    if len(rows) != 18 or {(r["part"], r["objective"]) for r in rows} != expected:
        raise ValueError("Incomplete serial CRC trial matrix")
    for row in rows:
        job = jobs[row["part"]]
        run(args, row, *job)
        if row["package"] == "WLCSP16":
            run(args, row, *job, alternate=True)
    print("Checked 18 explicit-pin trials and four alternate data pin warnings")


if __name__ == "__main__":
    main()
