#!/usr/bin/env python3
"""Exercise XDC I/O settings on software-only fixtures. Never program these images."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
# Known IOBs for the eight LED pins in results/artix7/counter.xdc, in bus order.
BANK = ["LIOB33_X0Y3.IOB_Y1", "LIOB33_X0Y43.IOB_Y1", "LIOB33_X0Y19.IOB_Y0",
        "LIOB33_X0Y19.IOB_Y1", "LIOB33_X0Y17.IOB_Y0", "LIOB33_X0Y3.IOB_Y0",
        "LIOB33_SING_X0Y0.IOB_Y0", "LIOB33_X0Y1.IOB_Y1"]
DRIVES = {"LVCMOS12": (4, 8, 12), "LVCMOS15": (4, 8, 12, 16),
          "LVCMOS18": (4, 8, 12, 16, 24), "LVCMOS25": (4, 8, 12, 16),
          "LVCMOS33": (4, 8, 12, 16), "LVTTL": (4, 8, 12, 16, 24)}
# X-Ray uses shared feature names for some strengths.
SHARED = {
    ("LVCMOS12", 8): "LVCMOS12_LVCMOS25.DRIVE.I8", ("LVCMOS25", 8): "LVCMOS12_LVCMOS25.DRIVE.I8",
    ("LVCMOS15", 16): "LVCMOS15_SSTL15.DRIVE.I16_I_FIXED",
    ("LVCMOS18", 8): "LVCMOS18.DRIVE.I12_I8", ("LVCMOS18", 12): "LVCMOS18.DRIVE.I12_I8",
    ("LVCMOS33", 8): "LVCMOS33_LVTTL.DRIVE.I12_I8", ("LVCMOS33", 12): "LVCMOS33_LVTTL.DRIVE.I12_I16",
    ("LVTTL", 8): "LVCMOS33_LVTTL.DRIVE.I12_I8", ("LVTTL", 12): "LVCMOS33_LVTTL.DRIVE.I12_I8",
    ("LVTTL", 16): "LVCMOS33_LVTTL.DRIVE.I12_I16",
}
for name in ("LVCMOS15", "LVCMOS18", "LVCMOS25"):
    SHARED[name, 4] = "LVCMOS15_LVCMOS18_LVCMOS25.DRIVE.I4"
for name in ("LVCMOS33", "LVTTL"):
    SHARED[name, 4] = "LVCMOS33_LVTTL.DRIVE.I4"


def build(args, name, xdc, error=None, part="xc7a35tcpg236-1"):
    work = args.work / name
    work.mkdir()
    shutil.copyfile(ROOT / "designs/counter_artix7/counter.v", work / "counter.v")
    (work / "pins.xdc").write_text(xdc, encoding="ascii")
    env = dict(os.environ, FPGAFLOW_OPENXC7=str(args.openxc7), OPENXC7_PYTHON=sys.executable,
               FPGAFLOW_OPENXC7_ASSEMBLER="compare", TEMP=str(work), TMP=str(work), TMPDIR=str(work))
    cmd = [args.cli, "build", "counter.v", "pins.xdc", "--top", "counter", "--seeds", "1",
           "--device", part, "--freq", "100", "--rebuild", "-o", "out"]
    proc = subprocess.run(cmd, cwd=work, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240)
    (work / "build.log").write_bytes(proc.stdout)
    out = work / "out"
    if error:
        if not proc.returncode or error.encode() not in proc.stdout or (out / "design.bit").exists():
            raise ValueError(f"Expected refusal containing {error!r} in {work}")
        return
    if proc.returncode:
        raise RuntimeError(f"Build failed. See {work / 'build.log'}")
    info = json.loads((out / "flow.json").read_bytes())
    pack = (out / "pack.log").read_text(encoding="utf-8")
    if (info["part"] != part or info["verdict"] != "Verified" or info["reused"] or info["implementation_reused"]
            or info["synthesis_reused"] or "Native and reference frames matched exactly." not in pack
            or "Image readback matched" not in pack):
        raise ValueError(f"Expected fresh verified image and independent frame match in {work}")
    return out


def audit(args, base, standard, strengths):
    xdc = base.replace("LVCMOS33", standard)
    settings = {}
    for i, site in enumerate(BANK):
        name = f"led[{i}]"
        ma = strengths[i % len(strengths)]
        slew = "FAST" if i % 2 == 0 else "SLOW"
        pull = ("NONE", "PULLUP", "PULLDOWN", "KEEPER")[i % 4]
        settings[name] = (site, ma, slew, pull)
        xdc += f"set_property -dict {{DRIVE {ma} SLEW {slew} PULLTYPE {pull}}} [get_ports {{{name}}}]\n"
    xdc += "set_property PULLDOWN true [get_ports rst]\n"
    out = build(args, standard, xdc)
    pads = json.loads((out / "post_pnr.json").read_bytes())["modules"]["top"]["cells"]
    data = (out / "design.fasm").read_bytes()
    fasm = {line.strip() for line in data.decode().splitlines()}
    if "LIOB33_X0Y13.IOB_Y1.PULLTYPE.PULLDOWN" not in fasm:
        raise ValueError(f"Input pulldown missing on {standard}")
    for name, (site, ma, slew, pull) in settings.items():
        want = {"IOSTANDARD": standard, "DRIVE": str(ma), "SLEW": slew, "PULLTYPE": pull}
        if not want.items() <= pads[name]["attributes"].items():
            raise ValueError(f"Incorrect pad properties for {standard} {name}")
        drive = SHARED.get((standard, ma), f"{standard}.DRIVE.I{ma}")
        for feature, suffix in (("DRIVE", drive), ("SLEW", f".SLEW.{slew}"), ("PULLTYPE", f"PULLTYPE.{pull}")):
            rows = [v for v in fasm if v.startswith(site + ".") and f".{feature}." in v]
            if len(rows) != 1 or not rows[0].endswith(suffix):
                raise ValueError(f"Expected {site} {suffix} for {standard} {name}, got {rows}")
    return dict(standard=standard, pads=len(settings), drive_ma=" ".join(map(str, strengths)),
                pull_modes=4, slew_modes=2, input_pulldown=True, frames_compared=True,
                verdict="Verified", fasm_sha256=hashlib.sha256(data).hexdigest())


def check_banks(args):
    """Use trial pins from a checked package sweep. No board is attached."""
    folders = sorted(args.matrix.glob("xc7a*t*-1"))
    if not folders:
        raise ValueError("No grade-1 builds in package matrix")
    with (args.work / "banks.csv").open("w", newline="", encoding="utf-8") as output:
        writer = None
        for folder in folders:
            part = folder.name
            info = json.loads((folder / "out/flow.json").read_bytes())
            if info["part"] != part or info["verdict"] != "Verified":
                raise ValueError(f"Not a verified package fixture at {folder}")
            xdc = (folder / "out/pins.xdc").read_text(encoding="ascii").replace("LVCMOS33", "LVCMOS18")
            if xdc.count("LVCMOS18") != 10:
                raise ValueError(f"Unexpected I/O setup at {folder}")
            xdc += "\nset_property -dict {DRIVE 8 SLEW FAST} [get_ports {led[0]}]\n"
            xdc += "set_property PULLTYPE KEEPER [get_ports rst]\n"
            out = build(args, part, xdc, part=part)
            data = (out / "design.fasm").read_bytes()
            anchors = {line for line in data.splitlines() if line.startswith(b"HCLK_IOI3_") and line.endswith(b".STEPDOWN")}
            if not anchors or b".SLEW.FAST" not in data or b".PULLTYPE.KEEPER" not in data:
                raise ValueError(f"Missing low-voltage I/O features for {part}")
            row = dict(part=part, standard="LVCMOS18", banks=len(anchors), verdict="Verified",
                       readback=True, frames_compared=True, fasm_sha256=hashlib.sha256(data).hexdigest())
            if writer is None:
                writer = csv.DictWriter(output, fieldnames=row)
                writer.writeheader()
            writer.writerow(row)
            print(row, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--openxc7", required=True, type=Path)
    parser.add_argument("--matrix", type=Path, help="also check the -1 parts in a verified --matrix --all-grades run")
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--cli", type=Path, default=ROOT / "gui/target/release" /
                        ("fpgaflow.exe" if os.name == "nt" else "fpgaflow"))
    args = parser.parse_args()
    args.cli = args.cli.resolve()
    args.openxc7 = args.openxc7.resolve()
    args.work = args.work.resolve()
    args.work.mkdir(parents=True)
    base = (ROOT / "results/artix7/counter.xdc").read_text(encoding="ascii").rstrip() + "\n"
    with (args.work / "results.csv").open("w", newline="", encoding="utf-8") as f:
        writer = None
        for standard, strengths in DRIVES.items():
            row = audit(args, base, standard, strengths)
            if writer is None:
                writer = csv.DictWriter(f, fieldnames=row)
                writer.writeheader()
            writer.writerow(row)
            print(row, flush=True)
    for n, (prop, name, error) in enumerate([
        ("DRIVE 4", "rst", "require an output"), ("SLEW MEDIUM", "led[0]", "Unsupported XDC SLEW"),
        ("DRIVE 24", "led[0]", "Unsupported DRIVE 24"), ("PULLTYPE FLOAT", "rst", "Unsupported XDC PULLTYPE"),
        ("PULLTYPE NONE", "missing", "does not exist"), ("-dict {PULLUP true PULLDOWN true}", "rst", "Conflicting"),
    ]):
        build(args, f"refusal-{n}", base + f"set_property {prop} [get_ports {{{name}}}]\n", error)
    print("All six invalid assignments refused")
    if args.matrix:
        check_banks(args)


if __name__ == "__main__":
    main()
