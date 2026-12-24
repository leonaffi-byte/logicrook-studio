"""Tests for the TD adapter. No proprietary software or hardware required."""
import argparse
import csv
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
import build_anlogic as td

PART = "EG4S20BG256"
ADC = """set_pin_assignment {clk} { LOCATION = K14; IOSTANDARD = LVCMOS33; }
set_pin_assignment {led[0]} { LOCATION = R3; IOSTANDARD = LVCMOS33; }
set_pin_assignment {led[1]} { LOCATION = J14; IOSTANDARD = LVCMOS33; }
"""
SDC = "create_clock -name primary -period 41.667 [get_ports {clk}]\n"
PORTS = {"clk": {"direction": "input", "bits": [2]},
         "led": {"direction": "output", "bits": [3, 4]}}
# Synthetic container fixture, deliberately unrelated to a programmable image.
FIXTURE = b"# Device: EG4S20BG256\n\n\x00\x10ab\x00\x08c"


class Anlogic(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.args = argparse.Namespace(device=PART, source=[ROOT / "results/quartus/counter.v"],
                                       top="top", project=None, adc=self.root / "pins.adc",
                                       sdc=self.root / "clock.sdc", out=self.root / "out",
                                       td=sys.executable, yosys=sys.executable, prepare_only=False)
        self.args.adc.write_text(ADC, encoding="ascii")
        self.args.sdc.write_text(SDC, encoding="ascii")

    def test_device_mappings(self):
        self.assertEqual(td.target(PART), ("eagle_s20.db", "BG256"))
        with self.assertRaises(ValueError):
            td.target("EG4S20")
        path = self.root / "example.al"
        with td.CATALOG.open(encoding="utf-8", newline="") as stream:
            rows = [r for r in csv.DictReader(stream, delimiter="\t") if r["yfam"] == "anlogic"]
        for row in rows:
            for part in row["aliases"].split(","):
                package = part[len(row["device"]):]
                if part != PART:
                    with self.assertRaisesRegex(ValueError, "--project"):
                        td.target(part)
                path.write_text(f"<Project><HardWare><Family>EG4</Family><Device>{part}</Device>"
                                "</HardWare></Project>", encoding="ascii")
                lines = f"import_device example.db -package {package}\nopen_project example.al\n"
                path.with_suffix(".tcl").write_text(lines + "puts SHOULD_NEVER_RUN\n", encoding="ascii")
                self.assertEqual(td.target(part, path), ("example.db", package))
                self.assertNotIn("SHOULD_NEVER_RUN", td.flow(*td.target(part, path), "top"))
                for wrong in (lines.replace("example.al", "other.al"),
                              lines.replace("example.db", "[exec x]"),
                              lines.replace(package, "UNKNOWN"), lines + lines):
                    path.with_suffix(".tcl").write_text(wrong, encoding="ascii")
                    with self.assertRaises(ValueError):
                        td.target(part, path)

    def test_port_coverage_and_no_user_tcl(self):
        self.assertEqual(td.constraints(PORTS, ADC, SDC), (ADC, SDC))
        offset = dict(PORTS, led=dict(PORTS["led"], offset=2, upto=1))
        td.constraints(offset, ADC.replace("[1]", "[3]").replace("[0]", "[2]"), SDC)
        for bad in [ADC.replace("R3", "K14"), ADC.replace("led[1]", "led[2]"),
                    ADC.splitlines()[0], ADC + "source untrusted.tcl", ADC + ADC]:
            with self.assertRaises(ValueError):
                td.constraints(PORTS, bad, SDC)
        for bad in [SDC + SDC, SDC.replace("41.667", "0"), SDC.replace("clk", "led"),
                    SDC + "exit", SDC.replace("clk", "[exec x]")]:
            with self.assertRaises(ValueError):
                td.constraints(PORTS, ADC, bad)

    def test_image_checks(self):
        td.check_image(FIXTURE, PART)
        for bad in (b"", FIXTURE[:-1], FIXTURE + b"\0", FIXTURE.replace(b"BG256", b"BG256B"),
                    FIXTURE.replace(b"\x10", b"\x11"), b"# TD\n\n"):
            with self.assertRaises(ValueError):
                td.check_image(bad, PART)

    def test_process_and_publication(self):
        for mode in ("nonzero", "no_marker", "invalid", "missing_report", "ok"):
            self.args.out = self.root / mode

            def fake(argv, cwd, stdout, **kwargs):
                if argv[1] == "-p":
                    ports = {"modules": {"top": {"ports": PORTS}}}
                    (cwd / "ports.json").write_text(json.dumps(ports), encoding="ascii")
                else:
                    self.assertEqual(argv[1:], ["build.tcl"])
                    script = (cwd / "build.tcl").read_text()
                    self.assertIn("import_device eagle_s20.db -package BG256", script)
                    self.assertIn("read_verilog design.v -top top", script)
                    self.assertIn("place\nroute\n", script)
                    self.assertLess(script.index("report_timing"), script.index("bitgen"))
                    for filename in ("design.area", "design.timing"):
                        (cwd / filename).write_bytes(b"" if mode == "missing_report" else b"fixture")
                    (cwd / "design.bit").write_bytes(b"invalid" if mode == "invalid" else FIXTURE)
                    if mode != "no_marker":
                        stdout.write(b"LOGICROOK_TD_COMPLETE\n")
                    if mode == "nonzero":
                        return subprocess.CompletedProcess(argv, 1)
                return subprocess.CompletedProcess(argv, 0)

            with patch.object(td.subprocess, "run", fake), patch("builtins.print"):
                image = self.args.out / "design.bit"
                if mode == "ok":
                    td.build(self.args)
                    self.assertEqual(image.read_bytes(), FIXTURE)
                    with self.assertRaises(FileExistsError):
                        td.build(self.args)
                else:
                    with self.assertRaises(ValueError):
                        td.build(self.args)
                    self.assertFalse(image.exists())

    @unittest.skipUnless(os.environ.get("ANLOGIC_TEST_YOSYS"), "set ANLOGIC_TEST_YOSYS to check real RTL ports")
    def test_prepare_with_yosys(self):
        subprocess.run([sys.executable, "-B", str(ROOT / "scripts/build_anlogic.py"),
                        "--device", PART, "--top", "top", "--source", self.args.source[0],
                        "--adc", self.args.adc, "--sdc", self.args.sdc, "--out", self.args.out,
                        "--yosys", os.environ["ANLOGIC_TEST_YOSYS"], "--prepare-only"], check=True)
        self.assertEqual((self.args.out / "pins.adc").read_text(), ADC)
        self.assertFalse((self.args.out / "design.bit").exists())


if __name__ == "__main__":
    unittest.main()
