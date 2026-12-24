#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Run LogicRook's open Altera flows in a private Linux directory (also WSL)."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--toolchain", type=Path, default=Path.home() / ".local/share/logicrook/open-intel")
    p.add_argument("--device", required=True)
    p.add_argument("--top", required=True)
    p.add_argument("--pins", type=Path, required=True)
    p.add_argument("--source", action="append", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--freq", type=float, metavar="MHZ",
                   help="MAX parts: refuse an image whose estimate is slower")
    args = p.parse_args()
    prefix = args.toolchain.resolve(strict=True)
    max_cpld = args.device.startswith("EPM")
    driver = Path(__file__).resolve().with_name("open_intel_max.py" if max_cpld else "open_intel.py")
    image = "design.pof" if max_cpld else "design.rbf"
    env = dict(os.environ)
    # c10lp requires a recent Yosys. Allow a dedicated installation per prefix.
    env["PATH"] = os.pathsep.join([str(prefix / "bin"), env["PATH"]])
    with tempfile.TemporaryDirectory(prefix="lr-intel-", dir="/tmp") as tmp:
        work = Path(tmp)
        shutil.copyfile(args.pins, work / "pins.tsv")
        names = []
        for i, source in enumerate(args.source):
            ext = source.suffix.lower()
            if ext not in (".v", ".sv"):
                sys.exit("Expected Verilog or SystemVerilog source")
            names.append(f"src{i}{ext}")
            shutil.copyfile(source, work / names[-1])
        cmd = [sys.executable, "-I", "-B", str(driver), "build", "--work", str(prefix),
               "--device", args.device, "--top", args.top, "--pins", "pins.tsv", "--out", image]
        if args.freq:
            if not max_cpld:
                sys.exit("--freq is only available for the MAX parts")
            cmd += ["--freq", str(args.freq)]
        subprocess.run(cmd + names, check=True, cwd=work, env=env)
        args.out.mkdir(exist_ok=False)
        shutil.copyfile(work / "design.json", args.out / "design.json")
        shutil.copyfile(work / image, args.out / image)


if __name__ == "__main__":
    main()
