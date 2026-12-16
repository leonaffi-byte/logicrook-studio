#!/usr/bin/env python3
"""Audit the complete Artix-7 package matrix and four-device example builds."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from analyze_artix7 import image_hash, image_timings
from benchmark_artix7 import matrix_parts

PARTS = ("xc7a12tcpg238-1", "xc7a15tftg256-3", "xc7a25tcsg325-2L", "xc7a75tfgg676-2")
DESIGNS = ("bram", "fir", "lram", "multi_rv", "srl")


def builds(matrix, examples):
    for part in sorted(matrix_parts(all_grades=True)):
        yield "counter", part, matrix / part / "out"
    for design in DESIGNS:
        for part in PARTS:
            yield design, part, examples / design / part / "out"


def verify(folder, part):
    report = json.loads((folder / "flow.json").read_bytes())
    if (report["part"] != part or report["verdict"] != "Verified" or report["build"] != "ok"
            or report["formal"]["state"] != "pass" or report["check"]["state"] != "pass"
            or report["reused"] or report["implementation_reused"] or report["synthesis_reused"]):
        raise ValueError(f"Expected a fresh verified job for {part} at {folder}")
    if hashlib.sha256((folder / "design.bit").read_bytes()).hexdigest() != report["sha256"]:
        raise ValueError(f"Bitstream changed after build at {folder}")
    return image_hash(folder)


def compare_route(before, after, roots):
    def parsed(path):
        # Canonicalize only explicitly listed Yosys source-library prefixes.
        data = path.read_text(encoding="utf8")
        for root in roots:
            prefix = json.dumps(str(root / "bin") + r"\../share/yosys/")[1:-1]
            data = data.replace(prefix, "@YOSYS@/")
        return json.loads(data)

    for name in ("post_pnr.json", "route.report.json"):
        if parsed(before / name) != parsed(after / name):
            raise ValueError(f"Changed routed result at {after / name}")
    for name in ("pins.xdc", "design.fasm"):
        if (before / name).read_bytes() != (after / name).read_bytes():
            raise ValueError(f"Changed implementation at {after / name}")


def audit(matrix, examples, previous, roots):
    prior = {(design, part): folder for design, part, folder in builds(*previous)} if previous else {}
    for design, part, folder in builds(matrix, examples):
        digest = verify(folder, part)
        log = (folder / "pack.log").read_text(encoding="utf8")
        stats = image_timings(log, part)
        readback = re.search(r"Image readback matched all (\d+) configuration bits for " + re.escape(part) + r"\.", log)
        if not stats["bitstream_match"] or not readback:
            raise ValueError(f"Incomplete bitstream comparison at {folder}")
        if previous:
            old = prior[design, part]
            if old.samefile(folder) or verify(old, part) != digest:
                raise ValueError(f"Expected a separate matching reference at {old}")
            compare_route(old, folder, roots)
        yield dict(design=design, part=part, readback_bits=int(readback[1]), verification="Verified",
                   reference_bitstream_match=True, previous_bitstream_match=True if previous else None,
                   previous_route_match=True if previous else None,
                   reference_writer_s=f"{stats['reference_writer_s']:.3f}",
                   native_writer_s=f"{stats['native_writer_s']:.3f}", bit_without_timestamp_sha256=digest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matrix", type=Path, help="--matrix --all-grades --compare-frames work folder")
    parser.add_argument("examples", type=Path, help="folder containing DESIGN/PART/out")
    parser.add_argument("--previous", type=Path, nargs=2, metavar=("MATRIX", "EXAMPLES"))
    parser.add_argument("--toolchain", action="append", default=[], type=Path,
                        help="normalize this toolchain's Yosys source prefix in JSON (repeatable)")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = list(audit(args.matrix, args.examples, args.previous, args.toolchain))
    with args.output.open("x", newline="", encoding="utf8") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} verified builds match the reference writer" +
          (" and previous release" if args.previous else ""))


if __name__ == "__main__":
    main()
