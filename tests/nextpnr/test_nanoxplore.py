"""Tests for the nxpython adapter. The nxmap module here is a stand-in, not vendor software."""
import argparse
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import build_nanoxplore as nx

PORTS = {"clk": {"direction": "input", "bits": [2]},
         "led": {"direction": "output", "bits": [3, 4]}}
GOOD = {
    "banks": {"IOB12": {"voltage": "2.5"}, "IOB1": {"voltage": "2.5"}},
    "pads": {
        "clk": {"bank": "IOB12", "location": "IOB12_D09P", "standard": "LVCMOS"},
        "led[0]": {"bank": "IOB1", "location": "IOB01_D05P", "standard": "LVCMOS", "drive": "2mA"},
        "led[1]": {"bank": "IOB1", "location": "IOB01_D05N", "standard": "LVCMOS", "drive": "2mA"}},
    "clocks": [{"port": "clk", "name": "clk", "period_ps": 40000}]}
# Records calls. MODE selects a failure. The output is not a real bitstream.
FAKE = '''
import json, os
mode = os.environ.get("MODE", "")
calls = []
class Project:
    def __getattr__(self, name):
        def call(*args):
            calls.append([name] + list(args))
            if name == "setVariantName": self.variant = args[0]
            if name == "getVariantName": return "OTHER" if mode == "variant" else self.variant
            if name == "createAnalyzer": return self
            if name == "generateBitstream":
                json.dump(calls, open("calls.json", "w"))
                if mode != "missing":
                    open(args[0], "wb").write(b"" if mode == "empty" else b"SYNTHETIC")
            return name != mode
        return call
def createProject(path): return Project()
def getPort(name): return "port:" + name
def getErrorCount(): return int(mode == "errors")
'''


class NanoXplore(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.args = argparse.Namespace(
            device="NX1H35AS", top="top", source=[ROOT / "results/quartus/counter.v"],
            constraints=self.root / "pins.json", out=self.root / "out",
            nxpython=sys.executable, yosys=sys.executable, prepare_only=False)
        self.args.constraints.write_text(json.dumps(GOOD), encoding="ascii")

    def build(self, mode="", marker=True):
        real = nx.run

        def run(command, work, log):
            if log.name == "ports.log":
                (work / "ports.json").write_text(json.dumps({"modules": {"top": {"ports": PORTS}}}))
                log.write_text("")
                return
            (work / "nxmap.py").write_text(FAKE)
            with patch.dict(os.environ, MODE=mode):
                real(command, work, log)
            if not marker:
                log.write_text("stopped early\n")
        with patch.object(nx, "run", run):
            nx.build(self.args)

    def test_devices(self):
        self.assertEqual({d: nx.target(d) for d in nx.VARIANTS},
                         {"NX1H35AS": "NG-MEDIUM", "NX1H140ATSP": "NG-LARGE", "NX2H540TSC": "NG-ULTRA"})
        for device in ("NX1H35S", "NX2H300TSA", "NG-MEDIUM", "NX1H35", ""):
            with self.subTest(device), self.assertRaises(ValueError):
                nx.target(device)

    def test_flow(self):
        self.build()
        self.assertEqual((self.args.out / "design.nxb").read_bytes(), b"SYNTHETIC")
        calls = json.loads((self.args.out / "work/calls.json").read_text())
        self.assertEqual([c[0] for c in calls], [
            "setVariantName", "getVariantName", "setTopCellName", "addFiles", "setOption", "addBanks",
            "addPads", "createClock", "synthesize", "place", "route", "save", "reportPorts",
            "reportInstances", "createAnalyzer", "launch", "generateBitstream"])
        self.assertEqual(calls[0][1], "NG-MEDIUM")
        self.assertEqual(calls[7][1:], ["port:clk", "clk", 40000])
        self.assertNotIn("bank", calls[6][1]["clk"])
        with self.assertRaises(FileExistsError):
            self.build()

    def test_failures_export_nothing(self):
        for mode in ("variant", "synthesize", "place", "route", "errors", "missing", "empty", "marker"):
            with self.subTest(mode):
                self.args.out = self.root / mode
                with self.assertRaises(ValueError):
                    self.build(mode, marker=mode != "marker")
                self.assertFalse((self.args.out / "design.nxb").exists())

    def test_constraints(self):
        def check(data, ports=PORTS, variant="NG-MEDIUM"):
            return nx.constraints(json.dumps(data), ports, variant)
        check(GOOD)
        edits = {
            "missing pad": lambda d: d["pads"].pop("led[1]"),
            "extra pad": lambda d: d["pads"].update(x=d["pads"]["clk"]),
            "duplicate site": lambda d: d["pads"]["led[1]"].update(location="IOB01_D05P"),
            "no location": lambda d: d["pads"]["clk"].pop("location"),
            "bank": lambda d: d["pads"]["clk"].update(bank="IOB3"),
            "unknown key": lambda d: d["pads"]["clk"].update(pull="up"),
            "type": lambda d: d["pads"]["clk"].update(turbo="False"),
            "standard": lambda d: d["pads"]["clk"].update(standard="LVTTL"),
            "single LVDS": lambda d: d["pads"]["clk"].update(standard="LVDS"),
            "N of pair": lambda d: d["pads"]["led[0]"].update(standard="LVDS", differential=True),
            "voltage": lambda d: d["banks"]["IOB1"].update(voltage="1.2"),
            "output clock": lambda d: d["clocks"][0].update(port="led[0]"),
            "bus clock": lambda d: d["clocks"][0].update(port="led"),
            "period": lambda d: d["clocks"][0].update(period_ps=0),
            "float period": lambda d: d["clocks"][0].update(period_ps=1.5),
            "twice": lambda d: d["clocks"].append(d["clocks"][0]),
            "no clocks key": lambda d: d.pop("clocks"),
        }
        for name, edit in edits.items():
            data = copy.deepcopy(GOOD)
            edit(data)
            with self.subTest(name), self.assertRaises(ValueError):
                check(data)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            nx.constraints('{"banks": {}, "banks": {}}', PORTS, "NG-MEDIUM")
        data = copy.deepcopy(GOOD)
        data["banks"]["IOB1"]["voltage"] = "1.2"
        check(data, variant="NG-ULTRA")

    @unittest.skipUnless(os.environ.get("NANOXPLORE_TEST_YOSYS"), "set NANOXPLORE_TEST_YOSYS")
    def test_real_ports_cli(self):
        command = [sys.executable, str(ROOT / "scripts/build_nanoxplore.py"), "--device", "NX2H540TSC",
                   "--top", "top", "--source", str(self.args.source[0]), "--constraints",
                   str(self.args.constraints), "--out", str(self.args.out), "--yosys",
                   os.environ["NANOXPLORE_TEST_YOSYS"], "--prepare-only"]
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((self.args.out / "work/build.json").read_text())["variant"], "NG-ULTRA")
        self.assertFalse((self.args.out / "design.nxb").exists())


if __name__ == "__main__":
    unittest.main()
