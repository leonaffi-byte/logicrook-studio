"""Offline pin and readback checks and an optional real Virtex-7 build."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import open_xc7 as flow

EXAMPLE = ROOT / "results/open-xc7"


class TestOpenVirtex7(unittest.TestCase):
    def test_frame_comparison(self):
        with tempfile.TemporaryDirectory() as d:
            frames = Path(d) / "frames"
            bits = Path(d) / "readback"
            row = ",".join(["0x00000001"] + ["0x00000000"] * 100)
            frames.write_text(f"0x00000012 {row}\n")
            bits.write_text("bit_00000012_000_00\n")
            self.assertEqual(flow.compare(frames, bits), 1)
            for invalid in ("", "bit_00000012_001_00\n", "bit_00000012_000_01\n",
                            "bit_00000012_000_00\n" * 2):
                bits.write_text(invalid)
                with self.assertRaises(ValueError):
                    flow.compare(frames, bits)

    def test_pin_coverage(self):
        xdc = (EXAMPLE / "pins.xdc").read_text()
        with tempfile.TemporaryDirectory() as d:
            package = Path(d) / "pins.csv"
            package.write_text("pin,site,pin_function\nAW32,IOB_X0Y26,IO_0\n"
                               "AV34,IOB_X0Y24,IO_1\nAY34,IOB_X0Y48,IO_2\n")
            ports = {n: {"bits": [i], "direction": "input" if i < 2 else "output"}
                     for i, n in enumerate(("clk", "en", "led"))}
            self.assertEqual(flow.pins(xdc, package, ports)["led"], "IOB_X0Y48")
            for bad in (xdc.replace("AY34", "AW32"), xdc.replace("AV34", "XYZ9"),
                        xdc + "\nexit\n", xdc.replace("LVCMOS18", "LVCMOS33"), ""):
                with self.assertRaises(ValueError):
                    flow.pins(bad, package, ports)

    def test_catalog(self):
        packages = {"FFG1157": 600, "FFG1158": 350, "FFG1761": 700, "FFG1927": 600, "FFG1930": 700,
                    "RF1761": 700, "RF1930": 700}
        reference = set(flow.package_sites("FFG1761").values())
        for package, count in packages.items():
            bonds = flow.package_sites(package)
            self.assertEqual(len(bonds), count)
            self.assertEqual(len(set(bonds.values())), count)
            self.assertTrue(set(bonds.values()) <= reference)
            q = package.startswith("RF")
            if q:
                self.assertEqual(bonds, flow.package_sites("FFG" + package[2:]))
            for grade in (("1I", "1M", "2I", "2L") if q else ("1", "2", "2L", "3")):
                part = ("xq7vx485t" if q else "xc7vx485t") + package.lower() + "-" + grade
                self.assertEqual(flow.target(part.swapcase()), (part, package))
        for invalid in ("XC7VX485T", "XC7VX485TFFG1761-2Q", "XC7VX485TFFG1156-2", "XC7VX330TFFG1761-2",
                        "XQ7VX485TRF1761-2", "XQ7VX485TFFG1761-1I", "XC7VX485TRF1930-2L"):
            with self.assertRaises(ValueError):
                flow.target(invalid)

    def test_translate_bonds(self):
        ports = {n: {"bits": [i], "direction": "input" if i < 3 else "output"}
                 for i, n in enumerate(("clk_p", "clk_n", "en", "led"))}
        with tempfile.TemporaryDirectory() as d:
            ref = Path(d) / "reference.csv"
            ref.write_text("pin,site,pin_function\nJ25,IOB_X1Y176,IO_L12P\nJ26,IOB_X1Y175,IO_L12N\n"
                           "AJ32,IOB_X0Y74,IO_1\nAJ33,IOB_X0Y78,IO_2\nAW32,IOB_X0Y26,IO_3\n")
            for pkg in ("FFG1157", "FFG1158", "FFG1761", "FFG1927", "FFG1930", "RF1761", "RF1930"):
                xdc = (EXAMPLE / f"counter-{pkg.lower()}.xdc").read_text()
                rendered = []
                sites = flow.pins(xdc, ref, ports, ("clk_p", "clk_n"), flow.package_sites(pkg), rendered)
                self.assertEqual(sites["clk_p"], "IOB_X1Y176")
                self.assertEqual(sites["led"], "IOB_X0Y78")
                self.assertEqual(rendered, (EXAMPLE / "counter-ffg1761.xdc").read_text().splitlines())
            xdc = (EXAMPLE / "counter-ffg1158.xdc").read_text()
            # A valid reference pad is not necessarily bonded on the target package.
            with self.assertRaises(ValueError):
                flow.pins(xdc.replace("J24", "AW32"), ref, ports, ("clk_p", "clk_n"),
                          flow.package_sites("FFG1158"))

    def test_xdc_period_and_dictionaries(self):
        pair = ("clk_p", "clk_n")
        source = (EXAMPLE / "counter-100mhz.xdc").read_text()
        text, mhz, period = flow.expand_xdc(source, pair)
        self.assertEqual((mhz, period), (100, 10))
        self.assertEqual(text.replace("{", "").replace("}", "").splitlines(),
                         (EXAMPLE / "counter-rf1761.xdc").read_text().splitlines())
        self.assertEqual(flow.expand_xdc(source, pair, 25)[1], 100)
        self.assertEqual(flow.expand_xdc(source, pair, 150)[1], 150)
        self.assertEqual(flow.expand_xdc("", ())[1], 20)
        for bad in (source + source, source.replace("10.000", "0"), source.replace("clk_p", "clk_n"),
                    source.replace("-name", "-waveform"), source.replace("10.000", "2 -period 5"),
                    source.replace("IOSTANDARD", "UNKNOWN"), source.replace("IOSTANDARD LVDS", "LVDS")):
            with self.assertRaises(ValueError):
                flow.expand_xdc(bad, pair)
        with self.assertRaises(ValueError):
            flow.expand_xdc(source, ())

    def test_clock_regions(self):
        for region in range(7):
            for ccio, offset in enumerate((26, 28, 22, 24)):
                y = 50 * region + offset
                sites = f"IOB_X1Y{y}", f"IOB_X1Y{y-1}"
                location = flow.clock_location(sites)
                self.assertEqual(location, (26 + 52 * region, ccio))
                required, bypass, gclk = flow.clock_path(location, 5)
                path = required | {f"CLK_HROW_BOT_R_X192Y26.CLK_HROW_CK_MUX_OUT_L0.CLK_HROW_R_CK_{gclk}"}
                self.assertEqual(flow.routed_clock(path, sites), (bypass, gclk))
                for feature in path:
                    with self.assertRaises(ValueError):
                        flow.routed_clock(path - {feature}, sites)
                for bad in (sites[::-1], (sites[0], "IOB_X1Y0"), ("IOB_X0Y26", "IOB_X0Y25")):
                    with self.assertRaises(ValueError):
                        flow.clock_location(bad)

    def test_wrong_part(self):
        with self.assertRaises(ValueError):
            flow.build(type("Args", (), {"device": "xc7vx485tffg1761-4"}))

    def test_clock_pair(self):
        module = {"ports": {"p": {"direction": "input", "bits": [2]},
                            "n": {"direction": "input", "bits": [3]}},
                  "cells": {"pad": {"type": "IBUFDS", "parameters": {
                                "IOSTANDARD": "LVDS", "IBUF_LOW_PWR": "FALSE", "DIFF_TERM": "FALSE"},
                                "connections": {"I": [2], "IB": [3], "O": [4]}},
                            "g": {"type": "BUFG", "connections": {"I": [4], "O": [5]}},
                            "r": {"type": "FDRE", "connections": {"C": [5]}}}}
        self.assertEqual(flow.clock_pair(module), ("p", "n"))
        for cell, field, key, wrong in [("pad", "parameters", "DIFF_TERM", "TRUE"),
                                         ("pad", "connections", "IB", [2]),
                                         ("g", "connections", "I", [7]),
                                         ("r", "connections", "C", [4])]:
            target = module["cells"][cell][field]
            previous = target[key]
            target[key] = wrong
            with self.assertRaises(ValueError):
                flow.clock_pair(module)
            target[key] = previous
        del module["cells"]["pad"]
        with self.assertRaises(ValueError):
            flow.clock_pair(module)

    def test_independent_register_cones(self):
        def cell(kind, **ports):
            return {"type": kind, "connections": {p: [b] for p, b in ports.items()},
                    "port_directions": {p: "output" if p in ("Q", "O") else "input" for p in ports}}

        a = cell("FDRE", C=2, Q=3, D=3)
        b = cell("FDRE", C=4, Q=5, D=5)
        lut = cell("LUT2", I0=3, I1=10, O=6)
        cells = [a, b, lut]
        flow.independent_cones(cells, [a, b], {2, 4})
        for port in ("D", "R", "CE"):
            crossing = cell("FDRE", C=4, Q=5, **{port: 6})
            with self.assertRaisesRegex(ValueError, "Cross-domain"):
                flow.independent_cones([a, crossing, lut], [a, crossing], {2, 4})
        lut["connections"]["I1"] = [4]
        with self.assertRaisesRegex(ValueError, "clock as data"):
            flow.independent_cones(cells, [a, b], {2, 4})

    def test_dual_clock_constraints(self):
        ports = ("a_p", "a_n", "b_p", "b_n")
        source = (EXAMPLE / "dual.xdc").read_text()
        self.assertEqual(flow.expand_xdc(source, ports)[1:], (100, {"a_p": 10, "b_p": 20}))
        self.assertEqual(flow.expand_xdc(source, ports, 125)[1], 125)
        for bad in (source.replace("b_p", "a_p"), source.replace("b_p", "b_n"),
                    source.replace("-period", "-name clk -period"), source.partition("create_clock -period 20")[0]):
            with self.assertRaises(ValueError):
                flow.expand_xdc(bad, ports)
        path = flow.CLOCK_FEATURES | {"CLK_HROW_BOT_R_X192Y26.CLK_HROW_CK_MUX_OUT_L0.CLK_HROW_R_CK_GCLK16"}
        timing = "Info: Max frequency for clock 'clock': 110.00 MHz (PASS at 100.00 MHz)\n"
        log = "Info: Routing complete.\n" + timing
        with self.assertRaisesRegex(ValueError, "post-route"):
            flow.check_clock(path, log + timing, count=2)
        self.assertEqual(flow.check_clock(path, log + timing.replace("'clock'", "'second'"), count=2)[0], 110)

    @unittest.skipUnless(os.getenv("FPGAFLOW_OPEN_V7"), "set FPGAFLOW_OPEN_V7 for hardware-free build")
    def test_real_dual_clock(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "build"
            cmd = [sys.executable, "-I", "-B", flow.__file__, "--device", flow.PART, "--top", "top",
                   "--source", EXAMPLE / "dual.v", "--xdc", EXAMPLE / "dual.xdc", "--out", out]
            if os.getenv("OPEN_XC7_YOSYS"):
                cmd += ["--yosys", os.environ["OPEN_XC7_YOSYS"]]
            subprocess.run(cmd, check=True)
            report = json.loads((out / "readback.json").read_bytes())
            self.assertEqual(report["target_mhz"], 100)
            self.assertGreaterEqual(report["estimated_mhz"], 100)
            self.assertGreater(report["bits_compared"], 0)
            self.assertEqual({p["global_clock"] for p in report["clock_paths"]}, {"GCLK0", "GCLK16"})
            raw = (out / "routed.fasm").read_text().splitlines()
            for p in report["clock_paths"]:
                raw.remove(p["always_pip"])
            self.assertEqual((out / "design.fasm").read_text().splitlines(), raw)
            # Introduce a transfer into the second domain's register enable.
            cross = Path(d) / "cross.v"
            cross.write_text((EXAMPLE / "dual.v").read_text().replace("if (en_b)", "if (en_b && a[0])"))
            refused = Path(d) / "refused"
            cmd[cmd.index("--source") + 1] = cross
            cmd[cmd.index("--out") + 1] = refused
            result = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("Cross-domain register paths", result.stderr)
            self.assertFalse((refused / "design.bit").exists())

    def test_diff_pins(self):
        ports = {n: {"bits": [i], "direction": "input" if i < 3 else "output"}
                 for i, n in enumerate(("clk_p", "clk_n", "en", "led"))}
        pair = ("clk_p", "clk_n")
        xdc = (EXAMPLE / "counter.xdc").read_text()
        with tempfile.TemporaryDirectory() as d:
            pkg = Path(d) / "pins.csv"
            pkg.write_text("pin,site,pin_function\nE19,IOB_X1Y276,IO_L12P\nE18,IOB_X1Y275,IO_L12N\n"
                           "AV34,IOB_X0Y24,IO_1\nAY34,IOB_X0Y48,IO_2\n")
            self.assertEqual(flow.pins(xdc, pkg, ports, pair)["clk_p"], "IOB_X1Y276")
            for invalid in (xdc.replace("E19", "xx").replace("E18", "E19").replace("xx", "E18"),
                            xdc.replace("LVDS", "LVCMOS18"), xdc.replace("LVCMOS18", "LVDS")):
                with self.assertRaises(ValueError):
                    flow.pins(invalid, pkg, ports, pair)

    def test_reject_missing_clock_or_timing(self):
        path = flow.CLOCK_FEATURES | {"CLK_HROW_BOT_R_X192Y26.CLK_HROW_CK_MUX_OUT_L0.CLK_HROW_R_CK_GCLK16"}
        timing = "Info: Max frequency for clock 'clock': 68.90 MHz (PASS at 20.00 MHz)"
        log = "Info: Routing complete.\n" + timing
        self.assertEqual(flow.check_clock(path, log), (68.90, flow.CLOCK_PASS, "GCLK16"))
        for feature in path:
            with self.assertRaises(ValueError):
                flow.check_clock(path - {feature}, log)
        for invalid in (timing, timing + "\nInfo: Routing complete.", log.replace("PASS", "FAIL"),
                        "failed to find a route using dedicated resources.\n" + log):
            with self.assertRaises(ValueError):
                flow.check_clock(path, invalid)

    @unittest.skipUnless(os.getenv("FPGAFLOW_OPEN_V7"), "set FPGAFLOW_OPEN_V7 for hardware-free build")
    def test_real_build(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "work"
            args = [sys.executable, "-I", "-B", flow.__file__, "--device", flow.PART, "--top", "top",
                    "--source", EXAMPLE / "top.v", "--xdc", EXAMPLE / "pins.xdc", "--out", out]
            if os.getenv("OPEN_XC7_YOSYS"):
                args += ["--yosys", os.environ["OPEN_XC7_YOSYS"]]
            subprocess.run(args, check=True)
            report = json.loads((out / "readback.json").read_text())
            self.assertGreater(report["bits_compared"], 0)
            self.assertEqual((out / "design.bit").stat().st_size, 20273543)
            self.assertEqual(report["part"], flow.PART)
            self.assertEqual(report["sites"]["clk"], "IOB_X0Y26")
            with self.assertRaises(ValueError):
                flow.validate_header(out / "design.bit", "xc7vx485tffg1158-2")
            with (out / "design.bit").open("rb+") as damaged:
                first = damaged.read(512)
                damaged.seek(first.index(bytes.fromhex("3001800103687093")) + 4)
                damaged.write(b"\x00")
            with self.assertRaises(ValueError):
                flow.validate_header(out / "design.bit", flow.PART)

    @unittest.skipUnless(os.getenv("FPGAFLOW_OPEN_V7"), "set FPGAFLOW_OPEN_V7 for hardware-free build")
    def test_real_counter(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "work"
            cmd = [sys.executable, "-I", "-B", flow.__file__, "--device", flow.PART, "--top", "top",
                   "--source", EXAMPLE / "counter.v", "--xdc", EXAMPLE / "counter.xdc", "--out", out]
            if os.getenv("OPEN_XC7_YOSYS"):
                cmd += ["--yosys", os.environ["OPEN_XC7_YOSYS"]]
            subprocess.run(cmd, check=True)
            report = json.loads((out / "readback.json").read_bytes())
            self.assertGreater(report["bits_compared"], 0)
            self.assertEqual((out / "design.bit").stat().st_size, 20273543)
            self.assertEqual(report["global_clock"], "GCLK16")
            self.assertGreaterEqual(report["estimated_mhz"], report["target_mhz"])
            raw = (out / "routed.fasm").read_text().splitlines()
            raw.remove(flow.CLOCK_PASS)
            self.assertEqual((out / "design.fasm").read_text().splitlines(), raw)


if __name__ == "__main__":
    unittest.main()
