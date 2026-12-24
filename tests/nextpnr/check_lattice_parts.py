#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Exercise the new MachXO package choices and representative Nexus and ECP5 parts."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SOURCE = """module count(input clk, output led);
    reg [4:0] ctr = 0;
    always @(posedge clk) ctr <= ctr + 1;
    assign led = ctr[4];
endmodule
"""


def cases():
    with (ROOT / "lib/lattice_parts.tsv").open() as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            model = row["device"]
            if (model.startswith(("LAMXO", "LCMXO3L-")) or model.endswith("U")
                    or model.replace("LCMXO3LF-", "LCMXO3-") != row["die"]
                    or (model.startswith("LFE5UM5G-") and row["package"] == "CABGA381")
                    or (model.startswith(("LIFCL", "LFD2NX")) and row["package"] == "CABGA256")):
                yield model, row["die"], row["package"], row["codes"].split(",")[0]


def run(cli, case):
    model, die, package, part = case
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        env = dict(os.environ, TEMP=tmp, TMP=tmp, TMPDIR=tmp)
        (work / "count.v").write_text(SOURCE)
        out = work / "out"
        result = subprocess.run(
            [cli, "build", work / "count.v", "--device", part, "--top", "count",
             "--freq", "50", "--seeds", "1", "--rebuild", "--auto-pins", "-o", out],
            env=env, text=True, encoding="utf-8", errors="replace", capture_output=True, timeout=180,
        )
        if result.returncode:
            raise RuntimeError(f"{part}\n{result.stdout[-1500:]}\n{result.stderr[-800:]}")
        report = json.loads((out / "flow.json").read_text())
        assert (report["device"], report["part"], report["package"]) == (model, part, package)
        assert report["check"]["state"] == report["formal"]["state"] == "pass"
        assert report["timing"]["state"] == "met" and not report["reused"]
        image = (out / "design.bit").read_bytes()
        assert image and hashlib.sha256(image).hexdigest() == report["sha256"]
        if model.startswith(("LCMXO", "LAMXO")):
            config = (Path(report["bitstream"]).parent / "design.config").read_text().splitlines()
            assert f".device {die}" in config and f".variant {part.rsplit('-', 1)[0]}" in config
        print("pass", part, flush=True)
        return (*case, report["check"]["state"], report["formal"]["state"],
                report["timing"]["state"], len(image), report["sha256"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cli", type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(lambda case: run(args.cli.resolve(), case), cases()))
    if args.output:
        with args.output.open("w", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(("device", "die", "package", "part", "simulation", "formal",
                             "timing", "bytes", "sha256"))
            writer.writerows(results)
    print(f"{len(results)} native builds passed.")
