"""Offline checks on the actual Quartus SOF measurements and candidate pin selection."""
import csv
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import quartus_sweep as sweep


class QuartusSweep(unittest.TestCase):
    def test_counter_identity(self):
        self.assertEqual(hashlib.sha256(sweep.SOURCE.read_bytes()).hexdigest(),
                         "26368ea2f73721adbd533b7300df5255df4601fe37860e150c2268498bb05113")

    def test_part_and_package_coverage(self):
        devices = sweep.catalog()
        with sweep.REFERENCE.open(encoding="ascii", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len({r["part"] for r in rows}), len(rows))
        self.assertEqual(len({r["sof_sha256"] for r in rows}), len(rows))
        self.assertEqual({(r["family"], r["device"]) for r in rows}, set(devices.values()))
        self.assertEqual({(r["family"], r["package"]) for r in rows},
                         {(family, sweep.package(part)) for part, (family, _) in devices.items()})
        for r in rows:
            with self.subTest(part=r["part"]):
                self.assertEqual(devices[r["part"]], (r["family"], r["device"]))
                self.assertEqual(r["package"], sweep.package(r["part"]))
                qsf = sweep.qsf_for(r["clk"], r["led0"], r["led1"])
                self.assertEqual(sweep.bridge.parse_pins(qsf, "clk"), {
                    "clk": r["clk"], "led[0]": r["led0"], "led[1]": r["led1"]})
                self.assertIn(r["io_standard"], sweep.bridge.STANDARDS)
                self.assertEqual((r["clock_mhz"], r["registers"]), ("50", "24"))
                self.assertGreater(int(r["logic_elements"]), 0)
                self.assertGreater(int(r["sof_bytes"]), 0)
                self.assertRegex(r["sof_sha256"], r"^[0-9a-f]{64}$")
                for key in ("setup_slack_ns", "hold_slack_ns"):
                    self.assertRegex(r[key], r"^-?\d+\.\d+$")
                if r["critical_warning_ids"]:
                    self.assertRegex(r["critical_warning_ids"], r"^\d+(\|\d+)*$")
                    self.assertGreater(int(r["warnings"]), 0)

    def test_pin_proposal_skips_configuration_functions(self):
        rows = [
            ("A2", "P6A1T", "DIFFIO_RX_T11n, CONF_DONE, Low_Speed"),
            ("B2", "P6A0T", "DIFFIO_RX_T11p, nSTATUS, Low_Speed"),
            ("B3", "P8A1B", "DIFFIO, CLKOUT"),
            ("C5", "P12A0R", "PLL_R_CLKOUTp, DIFFIO_RX_R23p"),
            ("D5", "P6A0R", "CLK3p, DIFFIO_RX_R12p, High_Speed"),
            ("E2", "P5A0L", "IO"),
            ("E3", "P3A1B", "DIFFIO_TX_RX_B7n, High_Speed"),
        ]
        self.assertEqual(sweep.propose(rows), ("D5", "E2", "E3"))
        with self.assertRaises(ValueError):
            sweep.propose(rows[:-1])

    def test_early_refusals(self):
        with tempfile.TemporaryDirectory() as work:
            out = Path(work) / "measurements.csv"
            cmd = [sys.executable, "-B", str(ROOT / "scripts/quartus_sweep.py"),
                   "--quartus-sh", sys.executable, "--out", str(out)]
            result = subprocess.run(cmd + ["--discover", "--part", "EP4CE22"],
                                    capture_output=True, text=True)
            self.assertIn("No matching targets", result.stderr)
            self.assertFalse(out.exists())
            out.write_bytes(b"previous results")
            result = subprocess.run(cmd + ["--part", "EP4CE22F17C6"], capture_output=True, text=True)
            self.assertIn("Cannot create results file", result.stderr)
            self.assertEqual(out.read_bytes(), b"previous results")

    @unittest.skipUnless(os.environ.get("QUARTUS_SH"), "set QUARTUS_SH for a fresh compilation")
    def test_replay(self):
        with tempfile.TemporaryDirectory() as work:
            out = Path(work) / "counter.csv"
            subprocess.run([sys.executable, "-B", str(ROOT / "scripts/quartus_sweep.py"),
                            "--quartus-sh", os.environ["QUARTUS_SH"], "--part", "EP4CE22F17C6",
                            "--out", out], check=True)
            with out.open(encoding="ascii", newline="") as stream:
                row, = csv.DictReader(stream)
            self.assertEqual((row["part"], row["clk"], row["led0"], row["led1"]),
                             ("EP4CE22F17C6", "R8", "A15", "A13"))
            self.assertGreater(int(row["sof_bytes"]), 0)


if __name__ == "__main__":
    unittest.main()
