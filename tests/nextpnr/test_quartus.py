"""Offline safeguards and opt-in real builds for the standalone Quartus bridge."""
import os
from pathlib import Path
import subprocess
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import build_quartus as bridge


VERILOG = """module top(input clk, output [1:0] led);
reg [23:0] count = 0;
always @(posedge clk) count <= count + 24'd1;
assign led = count[23:22];
endmodule
"""
VHDL = """library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
entity top is port (clk: in std_logic; led: out std_logic_vector(1 downto 0)); end;
architecture rtl of top is
  signal count: unsigned(23 downto 0) := (others => '0');
begin
  process(clk) begin
    if rising_edge(clk) then count <= count + 1; end if;
  end process;
  led <= std_logic_vector(count(23 downto 22));
end;
"""


def locations(clk, a, b):
    return (f"set_location_assignment PIN_{clk} -to clk\n"
            f"set_location_assignment PIN_{a} -to led[0]\n"
            f"set_location_assignment PIN_{b} -to {{led[1]}}\n")


def run_build(root, exe, part, ext, pins, standard):
    source = root / ("input file" + ext)
    source.write_text(VHDL if ext == ".vhd" else VERILOG, encoding="ascii")
    qsf = root / "pins.qsf"
    qsf.write_text(pins, encoding="ascii")
    return subprocess.run([sys.executable, str(ROOT / "scripts/build_quartus.py"),
                           "--quartus-sh", exe, "--device", part, "--top", "top",
                           "--source", str(source), "--qsf", str(qsf), "--clock", "clk",
                           "--mhz", "50", "--io-standard", standard, "--out", str(root / "out")],
                          capture_output=True, text=True)


class Quartus(unittest.TestCase):
    def test_sof_must_contain_the_exact_part_and_payload(self):
        def record(tag, payload):
            return struct.pack("<HI", tag, len(payload)) + payload
        header = struct.pack("<4sII", b"SOF\0", 0, 3)
        part = record(2, b"10M50DAF484C7G\0")
        trailer = record(8, b"\0\0")
        sample = header + part + record(0x11, b"data") + trailer
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "logic.sof"
            image.write_bytes(sample)
            bridge.check_sof(image, "10M50DAF484C7G")
            for invalid in (b"", b"bad" + sample[3:], sample[:-1], sample + b"extra",
                            sample.replace(b"C7G", b"C8G"), header + part * 2 + trailer,
                            header + part + record(0x11, b"") + trailer, sample[:-6] + part):
                image.write_bytes(invalid)
                with self.assertRaises(ValueError):
                    bridge.check_sof(image, "10M50DAF484C7G")

    def test_exact_parts_only(self):
        self.assertEqual(bridge.family_for("10M50DAF484C7G"), "MAX 10")
        self.assertEqual(bridge.family_for("EP4CE22F17C6"), "Cyclone IV E")
        for part in ["10M50DA", "10M50DAF484C7X", "EP4CE22", "EP4CE22F17C6;exit"]:
            with self.assertRaises(ValueError):
                bridge.family_for(part)

    def test_no_tcl_or_duplicates(self):
        pins = locations("P11", "A8", "A9")
        self.assertEqual(bridge.parse_pins(pins, "clk"),
                         {"clk": "P11", "led[0]": "A8", "led[1]": "A9"})
        for tail in ["source x.tcl", "set_location_assignment PIN_A8 -to foo",
                     "set_location_assignment PIN_B1 -to led[1]",
                     "set_location_assignment PIN_B1 -to led[exit]",
                     "set_location_assignment PIN_B1 -to sw; exit"]:
            with self.assertRaises(ValueError):
                bridge.parse_pins(pins + tail, "clk")
        with self.assertRaises(ValueError):
            bridge.parse_pins(pins, "missing")

    def test_fit_requires_exact_user_assignments_and_clock(self):
        summary = ("Fitter Status : Successful\nDevice : EP4CE22F17C6\n"
                   "Total pins : 2 / 154\nTotal virtual pins : 0")
        report = ("clk : R8 : input : 3.3-V LVTTL : : 4 : Y\n"
                  "led : A15 : output : 3.3-V LVTTL : : 7 : Y\n"
                  "~ALTERA_TCK~ : K1 : input : 2.5 V : : 4 : N")
        timing = "; primary ; Base ; 20.000 ; 50.0 MHz ; { clk } ;"

        def validate(s=summary, r=report, t=timing):
            bridge.check_fit(s, r, t, "EP4CE22F17C6", {"clk": "R8", "led": "A15"},
                             "3.3-V LVTTL", "clk", 20)

        validate()
        for bad in ({"s": summary.replace("2 /", "3 /")}, {"s": summary.replace("C6", "C7")},
                    {"s": summary.replace(": 0", ": 1")}, {"r": report.replace("R8", "R7")},
                    {"r": report.replace("Y", "N")}, {"r": report.replace("input", "output")},
                    {"r": report.replace("3.3-V LVTTL", "2.5 V")},
                    {"t": timing.replace("clk", "led")}, {"t": timing.replace("20.", "25.")}):
            with self.assertRaises(ValueError):
                validate(**bad)

    def test_old_image_is_never_reused_or_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            args = (root, sys.executable, "10M50DAF484C7G", ".v",
                    locations("P11", "A8", "A9"), "3.3-V LVTTL")
            out = root / "out"
            out.mkdir()
            image = out / "logic.sof"
            image.write_bytes(b"old")
            self.assertNotEqual(run_build(*args).returncode, 0)
            self.assertEqual(image.read_bytes(), b"old")
            self.assertFalse((out / "quartus.log").exists())

    @unittest.skipUnless(os.environ.get("QUARTUS_SH"), "set QUARTUS_SH to opt into real builds")
    def test_quartus_matrix(self):
        for part, ext, pins, standard in [
            ("10M50DAF484C7G", ".v", ("P11", "A8", "A9"), "3.3-V LVTTL"),
            ("EP4CE22F17C6", ".v", ("R8", "A15", "A13"), "3.3-V LVTTL"),
            # Artificial package pins from an earlier fit. No board claimed.
            ("10CL025YU256C8G", ".sv", ("E2", "A6", "L7"), "2.5 V"),
            ("EP4CGX15BF14C6", ".vhd", ("J7", "A7", "A8"), "2.5 V"),
        ]:
            with self.subTest(part=part), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                result = run_build(root, os.environ["QUARTUS_SH"], part, ext,
                                   locations(*pins), standard)
                out = root / "out"
                if result.returncode:
                    log = out / "quartus.log"
                    self.fail(result.stderr + (log.read_text(errors="replace")[-2000:] if log.exists() else ""))
                print(part, (out / "logic.sof").stat().st_size, "bytes", flush=True)
                self.assertTrue((out / "logic.sof").stat().st_size)
                self.assertIn("Unverified", result.stdout)

    @unittest.skipUnless(os.environ.get("QUARTUS_SH"), "set QUARTUS_SH to opt into real builds")
    def test_quartus_rejects_missing_or_illegal_pin(self):
        partial = locations("P11", "A8", "A9").rsplit("set_location_assignment", 1)[0]
        for pins, expected in [(partial, "Every top-level port bit"),
                               (locations("P11", "Z99", "A9"), "Quartus failed.")]:
            with self.subTest(pins=pins), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                result = run_build(root, os.environ["QUARTUS_SH"], "10M50DAF484C7G",
                                   ".v", pins, "3.3-V LVTTL")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stderr)
                self.assertFalse((root / "out/logic.sof").exists())


if __name__ == "__main__":
    unittest.main()
