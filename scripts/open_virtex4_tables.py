#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Virtex-4 subset of Project Combine's 0BSD virtex4.txt."""
import argparse
import hashlib
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from open_virtex5_block_tables import dsp_tables, ram_table

from open_virtex5_tables import REV, bits, choices, extract_bels, section, devices, clock_tables, output

SHA = "5cd6f14149e77b16001da400d2e63507c1e628f7e7cc9f75540c056a3d8f4662"


def extract(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA:
        raise ValueError(f"expected databases/virtex4.txt at {REV}")
    text = raw.decode()
    chips, packages, rows = devices(text, 4)
    db = dict(chips=chips, packages=packages, rows=rows, mux={}, links={}, bel={},
              clocks=clock_tables(text, 4),
              drive={k: choices(section(text, "row " + k + "_12", 2)) for k in ("LVCMOS25", "LVCMOS33")})
    it = section(text, "tile_class INT", 2)
    for name, field, body in re.findall(r"mux (\S+) @(.*) \{\n([^}]+)\}", it):
        db["mux"][name] = [bits(field, 80), choices(body)]
    db["inv"] = {target: [wire, bits(inv, 80)] for target, wire, inv in
                 re.findall(r"proginv (\S+) = (\S+) @(\S+);", it)}
    for d in "WESN":
        # Restrict the graph to connections common to ordinary and break tiles.
        a, b = [dict(re.findall(r"pass (\S+) = (\S+);", section(text, "connector_class " + k + d, 2)))
                for k in ("PASS_", "BRKH_" if d in "SN" else "CLB_BUFFER_")]
        db["links"][d] = {key: v for key, v in a.items() if b.get(key) == v}
    extract_bels(db, text, ("CLB", "IO"), 80)
    db["dsp"] = dsp_tables(text, 4)
    db["ram"] = ram_table(text, 4)
    return db


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--database", required=True, type=Path)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1] / "lib")
    args = ap.parse_args()
    output(extract(args.database), 4, args.out)


if __name__ == "__main__":
    main()
