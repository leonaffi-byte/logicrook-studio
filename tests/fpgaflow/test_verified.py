#!/usr/bin/env python3
"""End-to-end Linux CLI tests for build reuse and compiled simulation."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from gate_replay import compile_logic, connect_pads, prepare_cells, simulate


class RouteTests(unittest.TestCase):
    def test_saved_automatic_options_survive_changed_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "nextpnr"
            binary.write_text("#!/bin/sh\necho '--placer-refine-temp --router1-crit-rounds --ff-ofx'\nexit 1\n")
            binary.chmod(0o755)
            run = subprocess.run(["bash", "-c", """
                set -euo pipefail
                source "$1/scripts/env.sh"
                STOCK_PNR=0 pnr_defaults "$2"
                printf '%s\\n' "${PNR_DEFAULTS[*]}" > pnr.defaults
                STOCK_PNR=1 pnr_defaults "$2" pnr.defaults
                echo "saved=${PNR_DEFAULTS[*]}"
                STOCK_PNR=1 pnr_defaults "$2"
                printf '%s\\n' "${PNR_DEFAULTS[*]}" > pnr.defaults
                STOCK_PNR=0 pnr_defaults "$2" pnr.defaults
                echo "stock=${PNR_DEFAULTS[*]}"
            """, "rerun", ROOT, binary], cwd=tmp, check=True, text=True, stdout=subprocess.PIPE)
            self.assertEqual(run.stdout.splitlines(),
                             ["saved=--placer-refine-temp 1e-3 --ff-ofx --router1-crit-rounds 8", "stock="])


class ReplayTests(unittest.TestCase):
    def test_only_ungated_clocks_and_logic_slices(self):
        def cell(kind, params=None, pins=None):
            return {"type": kind, "connections": pins or {}, "parameters": params or {}}

        mux = cell("MACHXO_SLICE")
        clock = cell("MACHXO_DCC", pins={"CLKI": [2], "CLKO": [4]})
        ram = cell("MACHXO_EBR", pins={"CLKA": [4]})
        raw = {"cells": {"s": mux, "c": clock, "r": ram}}
        prepare_cells(raw, "machxo2")
        self.assertEqual(clock["type"], "DCCA")
        self.assertEqual(mux["connections"]["CE"], ["1"])
        self.assertEqual(mux["connections"]["LSR"], ["0"])
        self.assertNotIn("r", raw["cells"])
        for family, block in [
            ("machxo2", cell("MACHXO_DCC", pins={"CLKI": [2], "CLKO": [4], "CE": [5]})),
            ("machxo2", cell("MACHXO_SLICE", {"REGMODE": "LATCH"})),
            ("machxo2", cell("MACHXO_EBR", pins={"CLKA": [2], "DOA0": [4]})),
            ("machxo2", cell("MACHXO_GSR")),
            ("nexus", cell("NX_FF", {"SRMODE": "ASYNC"})),
            ("nexus", cell("NX_COMB", {"MODE": "DPRAM"})),
            ("ecp5", cell("ECP5_SLICE", {"MODE": "RAMW"})),
            ("ecp5", cell("ECP5_SLICE", {"LSRMUX": "INV"})),
            ("ecp5", cell("ECP5_HARD_GSR")),
        ]:
            with self.subTest(family=family, block=block), self.assertRaises(ValueError):
                prepare_cells({"cells": {"x": block}}, family)

    def test_ecp5_output_must_match_decompiled_pad(self):
        raw = {"ports": {"q$I": {"bits": [7], "direction": "output"}},
               "netnames": {"driver": {"bits": [7]}}}
        wrapper = r"gate_raw gate_raw_i(.c (clk)); assign q = gate_raw_i.\driver ;"
        self.assertIn(r".\q$I (q)", connect_pads(wrapper, raw))
        raw["netnames"]["driver"]["bits"] = [8]
        with self.assertRaises(ValueError):
            connect_pads(wrapper, raw)

    def test_reject_mismatches_before_and_after_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            rtl, gate = Path(tmp) / "rtl", Path(tmp) / "gate"
            rtl.mkdir()
            gate.mkdir()
            lines = [f"{i} {i % 2}\n" for i in range(100)]
            (rtl / "trace.txt").write_text("".join(lines))
            guard = "".join(lines[:64])
            (gate / "trace.txt").write_text(guard)
            # Use cat as an identity simulator to isolate trace validation.
            for i, reason in ((0, "Icarus"), (63, "Icarus"), (64, "RTL"), (99, "RTL")):
                changed = lines.copy()
                changed[i] = f"{i} {1 - i % 2}\n"
                (rtl / "inputs.txt").write_text("".join(changed))
                with self.assertRaisesRegex(ValueError, reason):
                    simulate("cat", rtl, gate, 99)
                self.assertEqual((gate / "trace.txt").read_text(), guard)
            (rtl / "inputs.txt").write_text("".join(lines[:-1]))
            with self.assertRaises(ValueError):
                simulate("cat", rtl, gate, 99)

    def test_accept_only_binary_single_clock_networks(self):
        ports = {"clk": {"direction": "input", "bits": [2]},
                 "d": {"direction": "input", "bits": [3]},
                 "q": {"direction": "output", "bits": [4]}}
        state = {"bits": [4], "attributes": {"init": "0"}}
        flop = {"type": "$dff", "parameters": {"CLK_POLARITY": "1"},
                "connections": {"CLK": [2], "D": [3], "Q": [4]}}
        module = {"ports": ports, "netnames": {"q": state}, "cells": {"ff": flop}}
        self.assertIn("next[0] = v[3]", compile_logic(module, ports, "clk", set()))
        for pin, bad in [("CLK", 3), ("D", 2), ("D", "x"), ("D", "z"), ("D", 99)]:
            orig = flop["connections"][pin]
            flop["connections"][pin] = [bad]
            with self.assertRaises(ValueError):
                compile_logic(module, ports, "clk", set())
            flop["connections"][pin] = orig
        state["attributes"]["init"] = "x"
        with self.assertRaises(ValueError):
            compile_logic(module, ports, "clk", set())
        state["attributes"]["init"] = "0"
        module["cells"]["loop"] = {"type": "$not", "connections": {"A": [5], "Y": [5]}}
        with self.assertRaises(ValueError):
            compile_logic(module, ports, "clk", set())


class BuildTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        # This path used to cause the synthesis cache to skip every HDL file.
        self.project = self.work / "build" / "design"
        self.project.mkdir(parents=True)
        self.build = self.work / "out"
        self.cache = self.work / "cache"
        self.env = dict(os.environ, SYN_CACHE=str(self.cache))
        for name in ("FPGAFLOW_GATE", "FPGAFLOW_NO_CACHE", "SIM", "CHECK_CYCLES"):
            self.env.pop(name, None)
        smoke = ROOT / "tests" / "smoke"
        shutil.copy(smoke / "counter.v", self.project / "counter.v")
        shutil.copy(smoke / "pins_ice40.pcf", self.project / "pins.pcf")
        (self.project / "design.cfg").write_text(
            'TOP=counter\nSRCS="counter.v"\nDEVICE=hx1k\nPACKAGE=tq144\nFREQ=12\nCLK=clk\nICE_PART=iCE40HX1K\n')

    def invoke(self, *flags, hit=False, code=0):
        command = [sys.executable, ROOT / "bin/fpgaflow", "build", self.project, "--seeds", "1",
                   "-o", self.build, *flags]
        run = subprocess.run(command, env=self.env, text=True, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=120)
        self.assertEqual(run.returncode, code, run.stdout)
        self.assertEqual("Restored verified build." in run.stdout, hit, run.stdout)
        return json.loads((self.build / "flow.json").read_text())

    def test_checksums_rebuild_and_changed_source(self):
        first = self.invoke()
        self.assertEqual(first, self.invoke(hit=True))
        bit = self.build / "design.bin"
        bit.write_bytes(b"x" * bit.stat().st_size)
        self.assertEqual(first["sha256"], self.invoke()["sha256"])
        self.assertTrue((self.build / "syn0/cached").is_file())
        next(self.cache.glob("*.json")).write_text("corrupt")
        (self.build / "check.log").write_text("damaged")
        self.assertEqual(first["sha256"], self.invoke()["sha256"])
        self.assertFalse((self.build / "syn0/cached").exists())
        self.assertEqual(first["sha256"], self.invoke("--rebuild")["sha256"])
        self.assertFalse((self.build / "syn0/cached").exists())
        self.invoke("--no-check", code=3)
        source = self.project / "counter.v"
        source.write_text(source.read_text().replace("module counter", "module changed"))
        self.invoke(code=4)
        self.assertFalse(bit.exists())

    @unittest.skipUnless(shutil.which("cc"), "C compiler needed for accelerated comparison")
    def test_replay_matches_full_icarus(self):
        self.invoke()
        gate = self.build / "check/gate"
        self.assertIn("Replayed 20001 cycles", (gate / "replay.log").read_text())
        traces = [self.build / "check" / side / "trace.txt" for side in ("gate", "rtl")]
        expected = [path.read_bytes() for path in traces]
        self.invoke("--sim", "iverilog")
        self.assertFalse((gate / "replay.log").exists())
        self.assertEqual(expected, [path.read_bytes() for path in traces])
        # A compiler may be installed but unusable. A truncated guard must
        # never be reported as successful or left behind instead of a trace.
        tools = self.work / "tools"
        tools.mkdir()
        (tools / "cc").symlink_to(shutil.which("false"))
        self.env["PATH"] = str(tools) + os.pathsep + self.env["PATH"]
        self.invoke()
        self.assertIn("Using full Icarus", (gate / "replay.log").read_text())
        self.assertEqual(expected, [path.read_bytes() for path in traces])


if __name__ == "__main__":
    unittest.main()
