#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Certus-NX pad mapping, command/CRC checks and opt-in counter reruns."""
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import open_lattice as nx

FOLDER = ROOT / "results/open-lattice"
PART = "LFD2NX-17-8MG121C"
HEADER = ["device", "router", "idcode", "clk", "led0", "led1", "bytes", "sha256"]


def codes():
    return sorted(code for row in nx.rows("radiant_parts.tsv") if row["device"] in nx.DEVICES
                  for code in row["codes"].split(","))


def record(folder):
    report = json.loads((folder / "certus.json").read_text())
    data = (folder / "design.bit").read_bytes()
    device = report["device"]
    pins, router, fabric, expected_id, _ = nx.target(device)
    assert report["router"] == router and int(report["idcode"], 0) == expected_id
    assert report["target_mhz"] == 20 and report["estimated_mhz"] >= 20
    assert report["cells"]["OXIDE_FF"] == 24
    assert report["sha256"] == hashlib.sha256(data).hexdigest()
    assert report["status"] == "experimental-unverified"
    assert int.from_bytes(data[52:56], "big") == expected_id
    assert len(data) == (371996 if fabric == "LIFCL-17" else 807832)
    nx.encode(data, fabric, expected_id, nx.GEOMETRY[fabric][0])
    return dict(zip(HEADER, [device, router, report["idcode"], *[report["pins"][p]
                for p in ("clk", "led[0]", "led[1]")], str(len(data)), report["sha256"]]))


class CertusNX(unittest.TestCase):
    def test_catalog(self):
        self.assertEqual(len(codes()), 49)
        for code in codes():
            pins, _, _, _, _ = nx.target(code)
            self.assertEqual(len(pins), len({p["router_ball"] for p in pins.values()}))
            self.assertEqual(len(pins), len({p["pad"] for p in pins.values()}))
        for code in ["LFD2NX-17", "LFD2NX-17-8BG256C", "LFD2NX-25-8BG256C", "LIFCL-17-8MG121C"]:
            with self.assertRaises(ValueError):
                nx.target(code)

    def test_constraints(self):
        pins = nx.target(PART)[0]
        source = (FOLDER / "counter.pdc").read_text()
        pdc, clk, freq, locations, actual = nx.translate(source, pins)
        self.assertEqual((clk, freq, len(actual)), ("clk", 20, 3))
        self.assertEqual(locations["clk"], "E7")
        for bad in (source.replace("E7", "A1"), source.replace("E7", "E5"),
                    source.replace("E7", "E99"), source.replace("E7", "E10"),
                    source.replace("50 ", "0 "), source + "\nexec invalid",
                    source.replace("create_clock", "#create_clock")):
            with self.assertRaises(ValueError):
                nx.translate(bad, pins)

    def test_serialization(self):
        self.assertEqual(nx.crc16(b"123456789"), bytes.fromhex("FEE8"))
        # Empty first frame from a production Oxide LIFCL-17 image.
        head = nx.HEADER + bytes.fromhex("010F00432200000000000000B40000000000800082910020")
        self.assertEqual(nx.crc16(head[48:] + bytes(44)), bytes.fromhex("7ECE"))
        for data in (b"", head + bytes(200), head + bytes(44) + bytes.fromhex("7ECE")):
            with self.assertRaises(ValueError):
                nx.encode(data, "LIFCL-17", 0x010F0043, 0x310F0043)

    def test_route_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)

            def run(name, *_):
                if name == "route2":
                    raise ValueError("unroutable")
                value = {"route1": 80, "route3": 150, "route4": 120}[name]
                (work / name / "timing.json").write_text(
                    json.dumps({"fmax": {"clk": {"achieved": value}}}))
                for file in ("design.fasm", "routed.json"):
                    (work / name / file).write_text(name)

            best, trials = nx.route(run, work, "router", "clk", 100, 4)
            self.assertEqual(len(trials), 4)
            self.assertEqual(best["seed"], 3)
            self.assertEqual((work / "design.fasm").read_text(), "route3")
            self.assertEqual((work / "routed.json").read_text(), "route3")

    @unittest.skipUnless(os.environ.get("OPEN_LATTICE_TEST_TOOLS"), "requires Nexus tools")
    def test_clockless_and_timing_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            pdc = work / "pins.pdc"
            logic = work / "comb.v"
            logic.write_text("module top(input clk,output [1:0] led);assign led={clk,~clk};endmodule\n")
            counter = ROOT / "results/quartus/counter.v"
            constraints = (FOLDER / "counter.pdc").read_text()
            for tag, src in [("comb", logic), ("missing", counter), ("fast", counter), ("best", counter)]:
                out = work / tag
                if tag == "fast":
                    pdc.write_text(constraints.replace("50 ", "1 "))
                elif tag == "best":
                    pdc.write_text(constraints)
                else:
                    pdc.write_text(constraints.replace("create_clock", "#create_clock"))
                cmd = [sys.executable, "-B", ROOT / "scripts/open_lattice.py", "--device", PART,
                       "--source", src, "--top", "top", "--pdc", pdc, "--out", out,
                       "--toolchain", os.environ["OPEN_LATTICE_TEST_TOOLS"]]
                if tag == "best":
                    cmd += ["--seeds", "4"]
                proc = subprocess.run(cmd, capture_output=True)
                if tag in ("missing", "fast"):
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertFalse((out / "design.bit").exists())
                else:
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    report = json.loads((out / "certus.json").read_text())
                    self.assertTrue((out / "design.bit").is_file())
                    if tag == "comb":
                        self.assertIsNone(report["estimated_mhz"])
                    else:
                        self.assertEqual(len(report["routes"]), 4)
                        self.assertEqual(report["estimated_mhz"], max(r["estimated_mhz"] for r in report["routes"]))

    def test_results(self):
        with (FOLDER / "counter.csv").open() as f:
            records = list(csv.DictReader(f))
        self.assertEqual(sorted(row["device"] for row in records), codes())
        for row in records:
            code = row["device"]
            pins, router, fabric, target_id, _ = nx.target(code)
            self.assertEqual(int(row["idcode"], 0), target_id)
            self.assertEqual(row["router"], router)
            self.assertEqual(pins[row["clk"]]["clock"], "1")
            self.assertRegex(row["sha256"], "^[0-9a-f]{64}$")
            self.assertTrue({row["clk"], row["led0"], row["led1"]} <= pins.keys())
            if os.environ.get("OPEN_LATTICE_TEST_TOOLS"):
                with tempfile.TemporaryDirectory() as tmp:
                    pdc = Path(tmp) / "pins.pdc"
                    output = Path(tmp) / "out"
                    text = (FOLDER / "counter.pdc").read_text()
                    for name, old in (("clk", "E7"), ("led0", "E10"), ("led1", "E5")):
                        text = text.replace("{" + old + "}", "{" + name + "_ball}")
                    for name in ("clk", "led0", "led1"):
                        text = text.replace("{" + name + "_ball}", "{" + row[name] + "}")
                    pdc.write_text(text)
                    subprocess.run([sys.executable, "-B", ROOT / "scripts/open_lattice.py", "--device", code,
                                    "--source", ROOT / "results/quartus/counter.v", "--top", "top", "--pdc", pdc,
                                    "--out", output, "--toolchain", os.environ["OPEN_LATTICE_TEST_TOOLS"]], check=True)
                    self.assertEqual(record(output), row)
                    original = (output / "design.bit").read_bytes()
                    for pos in (52, 87):
                        bad = bytearray(original)
                        bad[pos] ^= 1
                        with self.assertRaises(ValueError):
                            nx.encode(bytes(bad), fabric, target_id, nx.GEOMETRY[fabric][0])


if __name__ == "__main__":
    unittest.main()
