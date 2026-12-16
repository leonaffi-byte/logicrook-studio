"""Check GW5A DSP pin mapping and soft-logic fallbacks in the native synthesizer."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
TOOLCHAIN = Path(os.getenv("FPGAFLOW_TOOLCHAIN", ROOT / "gui/target/release/toolchain"))
SYNTH = TOOLCHAIN / "bin" / ("fpgaflow-synth.exe" if os.name == "nt" else "fpgaflow-synth")


@unittest.skipUnless(SYNTH.is_file(), "requires the LogicRook synthesizer")
class Gw5aProductTests(unittest.TestCase):
    def product(self, a, b, y, signed, constant=False):
        with tempfile.TemporaryDirectory() as name:
            work = Path(name)
            shutil.copyfile(ROOT / "gui/src/engine/gowin/mult27.v", work / "map.v")
            sign = "signed" if signed else ""
            operand = "16'd23" if constant else "b"
            (work / "dut.v").write_text(
                f"module dut(input {sign} [{a-1}:0] a, input {sign} [{b-1}:0] b,"
                f" output [{y-1}:0] y); assign y = a * {operand}; endmodule\n",
                encoding="ascii")
            script = ("read_verilog dut.v; read_verilog -lib +/gowin/cells_xtra_gw5a.v; "
                      "hierarchy -top dut; techmap -map map.v t:$mul; opt_clean; write_json dut.json")
            subprocess.run([SYNTH.resolve(), "-q", "-p", script], check=True, cwd=work, timeout=20)
            return json.loads((work / "dut.json").read_bytes())["modules"]["dut"]

    def test_sign_extension_bus_swap_and_output_truncation(self):
        for signed, a, b, y in [(True, 16, 16, 32), (True, 27, 18, 45),
                                (True, 8, 20, 21), (False, 17, 26, 43), (False, 8, 8, 9)]:
            with self.subTest(shape=(signed, a, b, y)):
                m = self.product(a, b, y, signed)
                [cell] = m["cells"].values()
                self.assertEqual(cell["type"], "MULTALU27X18")
                self.assertEqual(cell["parameters"], {"C_SEL": "0"})
                pins = cell["connections"]
                self.assertEqual(pins["DOUT"][:y], m["ports"]["y"]["bits"])
                swap = b > (18 if signed else 17)
                for name, port, width in [("A", "b" if swap else "a", 27), ("B", "a" if swap else "b", 18)]:
                    bits = m["ports"][port]["bits"]
                    padding = [bits[-1] if signed else "0"] * (width - len(bits))
                    self.assertEqual(pins[name], bits + padding)
                for key, bits in pins.items():
                    if key not in {"A", "B", "DOUT"}:
                        self.assertEqual(set(bits), {"0"}, key)

    def test_zero_extended_concatenation_is_reduced_before_mapping(self):
        with tempfile.TemporaryDirectory() as name:
            work = Path(name)
            shutil.copyfile(ROOT / "gui/src/engine/gowin/mult27.v", work / "map.v")
            shutil.copyfile(ROOT / "designs/cov_mulshared_lifcl/cov.v", work / "cov.v")
            script = ("read_verilog cov.v; hierarchy -top cov; synth_gowin -family gw5a -top cov "
                      "-run :coarse; proc; wreduce t:$mul; techmap -map map.v t:$mul; "
                      "select -assert-count 1 t:MULTALU27X18; select -assert-none t:$mul")
            subprocess.run([SYNTH.resolve(), "-q", "-p", script], check=True, cwd=work, timeout=30)

    def test_ineligible_multipliers_stay_in_the_normal_flow(self):
        for shape in [(28, 16, 44, True), (19, 19, 38, True), (18, 18, 36, False),
                      (8, 7, 15, False), (8, 8, 8, True), (16, 16, 32, False, True)]:
            with self.subTest(shape=shape):
                [cell] = self.product(*shape)["cells"].values()
                self.assertEqual(cell["type"], "$mul")
