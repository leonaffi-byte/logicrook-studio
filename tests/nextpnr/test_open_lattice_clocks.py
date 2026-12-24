#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Exercise the additional Nexus clocks and memory modes, one router at a time."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import open_lattice as nx

FOLDER = ROOT / "results/open-lattice"
CASES = {"dual": "DCC", "osc": "OSC_CORE", "dist": "RAMW", "wide": "OXIDE_EBR",
         "async16": "OXIDE_EBR", "async32": "OXIDE_EBR", "lram": "LRAM_CORE", "pll": "PLL_CORE"}


def constraints(kind):
    lines = []
    for name, ball in [("clk", "E7"), ("pin", "F11"), ("sample", "E10")]:
        if name != "sample" and f"input {name}" not in (FOLDER / f"{kind}.v").read_text():
            continue
        if name == "clk" or name == "pin" and kind in ("dual", "async16", "async32"):
            lines.append(f"create_clock -period {20 if kind == 'pll' else 50 if name == 'clk' else 25} [get_ports {{{name}}}]")
        lines.append(f"ldc_set_location -site {{{ball}}} [get_ports {{{name}}}]")
        lines.append(f"ldc_set_port -iobuf {{IO_TYPE=LVCMOS18H}} [get_ports {{{name}}}]")
    return "\n".join(lines) + "\n"


def trial(toolchain, model, kind):
    device = model + "-8MG121C"
    with tempfile.TemporaryDirectory() as tmp:
        w = Path(tmp)
        pdc = w / "pins.pdc"
        pdc.write_text(constraints(kind))
        out = w / "out"
        cmd = [sys.executable, "-B", ROOT / "scripts/open_lattice.py", "--toolchain", toolchain,
               "--device", device, "--top", "top", "--source", FOLDER / f"{kind}.v", "--pdc", pdc,
               "--out", out, "--seeds", "1"]
        run = subprocess.run(cmd, capture_output=True, timeout=150)
        if run.returncode:
            raise RuntimeError(f"{device} {kind} {run.stderr!r}")
        info = json.loads((out / "certus.json").read_text())
        image = (out / "design.bit").read_bytes()
        domains = info["routes"][0]["domains"]
        assert len(domains) == (2 if kind in ("dual", "async16", "async32") else 1)
        assert all(d["estimated_mhz"] >= d["target_mhz"] > 0 for d in domains.values())
        assert info["cells"][CASES[kind]] >= 1
        if kind == "pll":
            assert info["checked_pll_bytes"] == 52 and info["target_mhz"] == 100
        if kind == "osc":
            assert 53 <= info["target_mhz"] < 54
        assert info["sha256"] == hashlib.sha256(image).hexdigest()
        assert int.from_bytes(image[52:56], "big") == nx.target(device)[3]
        print("pass", device, kind, flush=True)
        return [device, kind, len(domains), info["checked_ebr_bytes"], info["checked_lram_bytes"],
                info["checked_pll_bytes"], len(image), info["sha256"]]


def simulate(toolchain, kind):
    lib = toolchain / "share/yosys/lattice"
    with tempfile.TemporaryDirectory() as tmp:
        w = Path(tmp)
        src = (FOLDER / f"{kind}.v").read_text()
        (w / "input.v").write_text(src)
        ports = "".join(f",.{n}({n})" for n in ("clk", "pin") if f"input {n}" in src)
        tb = (FOLDER / "compare.v").read_text().replace("/*PORTS*/", ports)
        if kind == "pll":
            # This ideal integer-ratio model verifies digital behavior only.
            declarations = ", ".join(f'parameter {k}="{v}"' for k, v in nx.PLL_PROFILE.items())
            tb = tb.replace("always #5 clk", "always #10 clk")
            tb += f"""
module PLL #({declarations})(input REFCK,PLLRESET,FBKCK,output CLKOS5,output reg CLKOP);
    assign CLKOS5=REFCK;
    initial CLKOP=0;
    always @(posedge REFCK) if (!PLLRESET) begin
        CLKOP<=1;
        #5 CLKOP<=0;
        #5 CLKOP<=1;
        #5 CLKOP<=0;
    end
endmodule
"""
        (w / "tb.v").write_text(tb)

        def run(tool, *args):
            exe = shutil.which(str(toolchain / "bin" / tool))
            subprocess.run([exe, *args], cwd=w, check=True, timeout=90)

        run("fpgaflow-synth", "-q", "-p", "read_verilog input.v; synth_lattice -family lfd2nx "
            "-top top -json synth.json; rename top mapped; write_verilog -noattr mapped.v")
        design = json.loads((w / "synth.json").read_text())["modules"]["top"]
        for c in design["cells"].values():
            typ = c["type"]
            if typ not in ("DPSC512K", "PDP16K", "PDPSC16K", "DP16K"):
                continue
            # Interpret the actual mapped initializer with the fixture model.
            # EBR stores a pad bit per nine data bits, LRAM has a byte of padding.
            words = []
            per = {"DPSC512K": 128, "DP16K": 16}.get(typ, 8)
            for i in range(512 // per):
                val = int(c["parameters"][f"INITVAL_{i:02X}"], 16)
                for j in range(per):
                    raw = val >> ((20 if per == 16 else 40)*j)
                    word = raw & 0xffffffff if per == 128 else sum(
                        ((raw >> (10*k)) & 511) << (9*k) for k in range(2 if per == 16 else 4))
                    words.append(f"{word:x}\n")
            (w / "init.hex").write_text("".join(words))
            path = w / "mapped.v"
            text, count = re.subn(typ + r" #\(.*?\n  \) ", typ + " ", path.read_text(), flags=re.S)
            assert count == 1
            path.write_text(text)
        run("iverilog", "-g2012", "-I", lib, "-s", "tb", "-o", "sim", lib / "cells_sim_nexus.v",
            "input.v", "mapped.v", "tb.v")
        run("vvp", "sim")


def sweep(toolchain, write):
    rows = [trial(toolchain, model, kind) for model in nx.DEVICES for kind in CASES]
    if write:
        with (FOLDER / "clocks.csv").open("w", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow("device case clocks ebr_bytes lram_bytes pll_bytes bytes sha256".split())
            writer.writerows(rows)
    else:
        with (FOLDER / "clocks.csv").open() as stream:
            assert list(csv.reader(stream))[1:] == [list(map(str, row)) for row in rows]


class Clocks(unittest.TestCase):
    def test_multi(self):
        pins = nx.target("LFD2NX-17-8MG121C")[0]
        text = constraints("dual")
        _, names, targets, _, _ = nx.translate(text, pins)
        self.assertEqual(names, ["clk", "pin"])
        self.assertEqual(targets, {"clk": 20, "pin": 40})
        with self.assertRaises(ValueError):
            nx.translate(text + "create_clock -period 10 [get_ports {pin}]\n", pins)
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)

            def run(name, *_):
                freqs = {"clk": {"achieved": 200}, "pin": {"achieved": 39}}
                (work / name / "timing.json").write_text(json.dumps({"fmax": freqs}))
                for filename in ("design.fasm", "routed.json"):
                    (work / name / filename).touch()

            with self.assertRaisesRegex(ValueError, "Setup timing failed"):
                nx.route(run, work, "router", names, targets, 1)

    def test_readback_faults(self):
        def cell(kind, site, **params):
            return dict(type=kind, parameters=params, attributes={"NEXTPNR_BEL": "X1/Y2/" + site})

        osc = cell("OSC_CORE", "OSC_CORE", HFOUTENMUX="1", HF_CLK_DIV="8")
        decoded = "".join("CIB_R2C1__OSC.OSC_CORE." + opt + "\n" for opt in
                          ("HF_OSC_EN.ENABLED", "HFDIV_FABRIC_EN.ENABLED", "HF_CLK_DIV[7:0] = 8'b00001000"))
        nx.check_readback({"cells": {"osc": osc}}, [], decoded)
        with self.assertRaisesRegex(ValueError, "Oscillator"):
            nx.check_readback({"cells": {"osc": osc}}, [], decoded.replace("1000", "1010"))
        with self.assertRaisesRegex(ValueError, "Clock buffer"):
            nx.check_readback({"cells": {"dcc": cell("DCC", "DCC_B0")}}, [], "")
        lut = cell("OXIDE_COMB", "SLICEA_LUT0", MODE="DPRAM", INIT="1"*16)
        with self.assertRaisesRegex(ValueError, "initialization"):
            nx.check_readback({"cells": {"lut": lut}}, [], "")
        with self.assertRaisesRegex(ValueError, "LRAM"):
            nx.check_readback({"cells": {"mem": cell("LRAM_CORE", "LRAM1")}}, [], "")
        with self.assertRaisesRegex(ValueError, "PLL"):
            nx.check_pll(cell("PLL_CORE", "PLL_LLC"), "", {}, {}, "")

    def test_dual_port_bits(self):
        # X21/Y11 lane 2. DP X18 with read-only B and PDP X18 both
        # clear the common-clock selector in the right tile.
        grid = {i: dict(x=21+i, y=11, tiletype=f"EBR_{7+i}", frames=106, bits=1,
                        start_frame=2176+106*i, start_bit=120) for i in (0, 1)}
        image = bytearray(371996)

        def flip(tile, offset):
            frame = 7899 - grid[tile]["start_frame"] - offset
            image[1605 + frame*47 + 27] ^= 0x40

        for tile, offset in [(0, 71), (0, 94), (1, 14), (0, 80), (0, 30), (0, 46)]:
            flip(tile, offset)
        params = dict(MODE="DP16K", DATA_WIDTH_A="X18", DATA_WIDTH_B="X18",
                      OUTREG_A="BYPASSED", OUTREG_B="BYPASSED", WID="10")
        cell = dict(type="OXIDE_EBR", attributes={"NEXTPNR_BEL": "X21/Y11/EBR2"}, parameters=params)
        design = {"cells": {"mem": cell}}
        self.assertEqual(nx.ebr_sites(design, image, "LIFCL-17", grid), {"X21/Y11/EBR2": 2})
        for tile, offset, error in [(1, 2, "mode"), (0, 94, "mode"), (0, 46, "width"),
                                    (0, 23, "register")]:
            flip(tile, offset)
            with self.assertRaisesRegex(ValueError, error):
                nx.ebr_sites(design, image, "LIFCL-17", grid)
            flip(tile, offset)
        params.update(MODE="PDP16K", DATA_WIDTH_W="X36", DATA_WIDTH_R="X36", OUTREG="BYPASSED")
        flip(0, 30)
        flip(0, 46)
        self.assertEqual(nx.ebr_sites(design, image, "LIFCL-17", grid), {"X21/Y11/EBR2": 2})
        flip(1, 2)
        with self.assertRaisesRegex(ValueError, "mode"):
            nx.ebr_sites(design, image, "LIFCL-17", grid)

    def test_catalog(self):
        with (FOLDER / "clocks.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([(r["device"], r["case"]) for r in rows],
                         [(model+"-8MG121C", kind) for model in nx.DEVICES for kind in CASES])
        for r in rows:
            self.assertEqual(int(r["clocks"]), 2 if r["case"] in ("dual", "async16", "async32") else 1)
            self.assertEqual(int(r["ebr_bytes"]), 2560 if r["case"] in ("wide", "async16", "async32") else 0)
            self.assertEqual(int(r["lram_bytes"]), 73728 if r["case"] == "lram" else 0)
            self.assertEqual(int(r["pll_bytes"]), 52 if r["case"] == "pll" else 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--toolchain", type=Path)
    parser.add_argument("--write-evidence", action="store_true")
    args = parser.parse_args()
    if args.toolchain:
        for kind in CASES:
            simulate(args.toolchain.resolve(), kind)
        sweep(args.toolchain.resolve(), args.write_evidence)
    unittest.main(argv=[__file__])

