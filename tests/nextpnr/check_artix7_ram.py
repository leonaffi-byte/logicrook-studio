#!/usr/bin/env python3
"""Build initialized single-port RAMs and check their Artix-7 implementations."""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
READS = {
    "READ_FIRST": "dout <= mem[addr];",
    "WRITE_FIRST": "dout <= we ? din : mem[addr];",
    "NO_CHANGE": "if (!we) dout <= mem[addr];",
}


def fixture(folder, width, mode, size):
    address = {36: 9, 18: 10, 9: 11, 4: 12, 2: 13, 1: 14}[width] + int(size == 36)
    depth = 1 << address
    source = f"""module ram(input clk, input we, input [{address-1}:0] addr,
           input [{width-1}:0] din, output reg [{width-1}:0] dout);
    (* ram_style = "block" *) reg [{width-1}:0] mem[0:{depth-1}];
    initial $readmemh("contents.hex", mem);
    always @(posedge clk) begin
        if (we) mem[addr] <= din;
        {READS[mode]}
    end
endmodule
"""
    (folder / "ram.v").write_text(source, encoding="ascii")
    with (folder / "contents.hex").open("w", encoding="ascii") as stream:
        for index in range(depth):
            # Exercise the top byte and parity bits of the wider primitive.
            stride = 0x9E3779B97 if size == 36 else 12345
            value = ((index * stride) ^ (index >> 5) ^ 0x275AD) % (1 << width)
            print(f"{value:x}", file=stream)


def run(cli, work, width, mode, size):
    folder = work / f"ram{width}_{mode.lower()}"
    folder.mkdir()
    fixture(folder, width, mode, size)
    (folder / "design.cfg").write_text(
        "FAMILY=artix7\nDEVICE=XC7A35T\nPACKAGE=CPG236\nSPEED=1\n"
        "TOP=ram\nSRCS=ram.v\nCLK=clk\nFREQ=50\n", encoding="ascii")
    env = dict(os.environ, TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder),
               FPGAFLOW_OPENXC7_ASSEMBLER="compare")
    with (folder / "build.log").open("wb") as log:
        process = subprocess.run(
            [cli, "build", folder, "--device", "xc7a35tcpg236-1", "--top", "ram",
             "--freq", "50", "--seeds", "1", "--auto-pins", "--rebuild", "-o", "out"],
            cwd=folder, stdout=log, stderr=subprocess.STDOUT, env=env, timeout=240)
    out = folder / "out"
    if process.returncode:
        raise RuntimeError(f"Build failed with exit {process.returncode}, see {folder / 'build.log'}")
    flow = json.loads((out / "flow.json").read_bytes())
    primitive = f"RAMB{size}E1"
    for name, top, kind in [("synth.json", "ram", primitive),
                            ("post_pnr.json", "top", primitive + "_" + primitive)]:
        cells = json.loads((out / name).read_bytes())["modules"][top]["cells"]
        blocks = [c for c in cells.values() if c["type"] == kind]
        if len(blocks) != 1:
            raise ValueError(f"Unexpected memory implementation in {folder / name}")
        p = blocks[0]["parameters"]
        if (int(p["WRITE_WIDTH_A"], 2) != width or int(p["READ_WIDTH_A"], 2) != width
                or p["WRITE_MODE_A"] != mode):
            raise ValueError(f"Wrong RAM configuration in {folder / name}")
    check = (out / "check.log").read_text(errors="replace")
    pack = (out / "pack.log").read_text(errors="replace")
    compared = re.search(r"cycles=2000 compared=([1-9][0-9]*) unknown=0 mismatches=0", check)
    if (flow["verdict"] != "Verified" or flow["formal"]["state"] != "pass" or not compared
            or "Native and reference frames matched exactly." not in pack or "Image readback matched" not in pack):
        raise ValueError(f"Incomplete verification in {folder}")
    return dict(primitive=primitive, width=width, rtl_mode=mode, physical_mode=p["WRITE_MODE_A"], compared=compared[1],
                verdict=flow["verdict"], fasm_sha256=hashlib.sha256((out / "design.fasm").read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "gui/target/release" / ("fpgaflow.exe" if os.name == "nt" else "fpgaflow"))
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--size", type=int, choices=(18, 36), default=18, help="primitive size in Kibits")
    parser.add_argument("--jobs", type=int, default=1, help="number of independent builds to run concurrently")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    work = args.work.resolve()
    work.mkdir(parents=True)
    widths = (36, 18, 9, 4, 2, 1) if args.size == 36 else (9, 4, 2, 1, 18)
    cases = [(width, mode) for mode in READS for width in widths]
    cli = args.cli.resolve()

    def trial(case):
        return run(cli, work, *case, args.size)

    writer = None
    with (work / "results.csv").open("w", newline="", encoding="utf8") as stream:
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            for row in pool.map(trial, cases):
                if not writer:
                    writer = csv.DictWriter(stream, fieldnames=row)
                    writer.writeheader()
                writer.writerow(row)
                stream.flush()
                print(row, flush=True)


if __name__ == "__main__":
    main()
