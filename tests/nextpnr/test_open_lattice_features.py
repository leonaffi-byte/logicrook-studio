#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Rebuild the three Certus-NX densities with RAM, a multiplier and dynamic I/O."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import open_lattice as nx

FOLDER = ROOT / "results/open-lattice"
EVIDENCE = FOLDER / "features.csv"
CASES = [(f"{model}-8MG121C", kind) for model in nx.DEVICES for kind in ("io", "tri", "init", "multi", "dsp")]


def build(toolchain, device, kind):
    with tempfile.TemporaryDirectory() as tmp:
        w = Path(tmp)
        pdc = (FOLDER / "counter.pdc").read_text().replace("led[0]", "pin").replace("led[1]", "sample")
        if device.startswith("LFD2NX-28"):
            pdc = pdc.replace("{E5}", "{F10}")
        (w / "io.pdc").write_text(pdc)
        run = subprocess.run([sys.executable, "-B", ROOT / "scripts/open_lattice.py",
                              "--toolchain", toolchain, "--device", device, "--top", "top",
                              "--source", FOLDER / f"{kind}.v", "--pdc", w / "io.pdc",
                              "--out", w / "out", "--seeds", "1"], capture_output=True, timeout=150)
        if run.returncode:
            raise RuntimeError(f"{device} {kind} {run.stderr!r}")
        report = json.loads((w / "out/certus.json").read_text())
        data = (w / "out/design.bit").read_bytes()
        assert len(report["ebr_sites"]) * 2560 == report["checked_ebr_bytes"]
        assert report["sha256"] == sha256(data).hexdigest()
        assert report["estimated_mhz"] >= 20 and int.from_bytes(data[52:56], "big") == nx.target(device)[3]
        print("pass", device, kind, flush=True)
        return (device, kind, report["tristate_pads"], report["checked_ebr_bytes"],
                report["cells"].get("MULT18_CORE", 0), len(data), report["sha256"])


class Blocks(unittest.TestCase):
    def test_records(self):
        with EVIDENCE.open(newline="") as stream:
            results = list(csv.DictReader(stream))
        self.assertEqual([(r["device"], r["case"]) for r in results], CASES)
        for r in results:
            self.assertEqual(int(r["tristate_pads"]), int(r["case"] in {"io", "tri"}))
            self.assertEqual(int(r["ebr_bytes"]), 2560 * {"init": 1, "multi": 2}.get(r["case"], 0))
            self.assertEqual(int(r["mult18"]), int(r["case"] == "dsp"))
            self.assertRegex(r["sha256"], r"^[0-9a-f]{64}$")

    def test_readback_faults(self):
        with self.assertRaisesRegex(ValueError, "MULT18X18"):
            nx.check_readback({"cells": {"dsp": {"type": "MULT18_CORE"}}}, [], "")
        with self.assertRaisesRegex(ValueError, "bidirectional"):
            nx.check_readback({"cells": {}}, ["LVCMOS18H"], "")
        params = {f"INITVAL_{i:02X}": "0x0" for i in range(64)}
        params["WID"] = "10"
        routed = {"cells": {"ram": {"type": "OXIDE_EBR", "parameters": params}}}
        decoded = "CIB.EBR1.MODE.PDPSC16K_MODE\n" + "".join(
            f"IP_UNKNOWN.0x{0x20040000+i:X}[7:0] = 8'h00;\n" for i in range(2560))
        nx.check_readback(routed, [], decoded)
        # A low bit of INITVAL_00 maps to bit 6 of bus byte 1. Use an
        # asymmetric pattern so reversing the four ten-bit slots fails.
        params["INITVAL_00"] = "0x1"
        decoded = decoded.replace("0x20040001[7:0] = 8'h00;", "0x20040001[7:0] = 8'h40;")
        nx.check_readback(routed, [], decoded)
        with self.assertRaisesRegex(ValueError, "EBR readback"):
            nx.check_readback(routed, [], decoded.replace("8'h00;", "8'h01;", 1))

    def test_split_ebr_faults(self):
        # LIFCL-17 X21/Y11 spans CIB_R11C21 and CIB_R11C22. Oxide prints
        # contradictory per-tile names for the PDPSC configuration here.
        grid = {i: dict(x=21+i, y=11, tiletype=f"EBR_{7+i}", frames=106, bits=1,
                        start_frame=2176+106*i, start_bit=120) for i in (0, 1)}
        bel = "X21/Y11/EBR2"
        cell = dict(type="OXIDE_EBR", attributes={"NEXTPNR_BEL": bel},
                    parameters=dict(WID="11", DATA_WIDTH_R="X18", DATA_WIDTH_W="X18", OUTREG="BYPASSED"))
        routed = {"cells": {"ram": cell}}
        image = bytearray(371996)

        def flip(tile, offset):
            frame = 7899 - grid[tile]["start_frame"] - offset
            image[1605 + frame * 47 + 27] ^= 0x40

        for tile, offset in [(0, 71), (0, 94), (1, 2), (1, 14),
                             (0, 80), (1, 22), (0, 30), (0, 46)]:
            flip(tile, offset)
        self.assertEqual(nx.ebr_sites(routed, image, "LIFCL-17", grid), {bel: 3})
        for tile, offset, error in [(0, 71, "mode"), (1, 2, "mode"), (0, 32, "mode"),
                                    (0, 80, "WID"), (1, 22, "WID"), (0, 30, "width"),
                                    (0, 55, "output register")]:
            flip(tile, offset)
            with self.assertRaisesRegex(ValueError, error):
                nx.ebr_sites(routed, image, "LIFCL-17", grid)
            flip(tile, offset)
        with self.assertRaisesRegex(ValueError, "Unrouted"):
            nx.ebr_sites({"cells": {}}, image, "LIFCL-17", grid)

    def test_capacity(self):
        for model, (limit, _) in nx.BLOCK_LIMITS.items():
            design = {"cells": {i: {"type": "PDPSC16K"} for i in range(limit + 1)}}
            routed = {"cells": {i: {"type": "OXIDE_EBR"} for i in range(limit + 1)}}
            with self.assertRaisesRegex(ValueError, "capacity"):
                nx.check_resources(model + "-8MG121C", design, routed, "clk")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--toolchain", type=Path)
    parser.add_argument("--write-evidence", action="store_true")
    args, rest = parser.parse_known_args()
    if args.toolchain:
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda case: build(args.toolchain, *case), CASES))
        if args.write_evidence:
            with EVIDENCE.open("w", newline="") as f:
                writer = csv.writer(f, lineterminator="\n")
                writer.writerow("device case tristate_pads ebr_bytes mult18 bytes sha256".split())
                writer.writerows(results)
    unittest.main(argv=[__file__, *rest])
