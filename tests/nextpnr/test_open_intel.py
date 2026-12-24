# SPDX-License-Identifier: MPL-2.0
"""Tests for scripts/open_intel.py. Set OPEN_INTEL_WORK to run real builds."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/open_intel.py"
WORK = os.environ.get("OPEN_INTEL_WORK")
PART = "10CL016YU256C8G"
GRADES = ("10CL016YU256C6G", "10CL016YU256I7G", "10CL016YU256A7G")

# Written for this test. It is not one of the c10lp examples.
GRAY = """module gray(input wire clk, input wire [1:0] step, output wire lamp);
  reg [4:0] n = 0;
  wire [4:0] g = n ^ (n >> 1);
  always @(posedge clk) n <= n + {3'b0, step};
  assign lamp = g[4] ^ g[2] ^ g[0];
endmodule
"""
GRAY_PINS = "clk PIN_E2\nstep[0] PIN_N3\nstep[1] PIN_P3\nlamp PIN_T2\n"

PARITY = """module parity(input wire k, input wire a, input wire b,
              input wire c, output reg y);
  always @(posedge k) y <= a ^ b ^ c;
endmodule
"""
PARITY_PINS = "k E2\na N3\nb P3\nc R3\ny T2\n"

# Registers that start or reset to 1, in SystemVerilog.
ONES = """module ones(input logic clk, rst, d, output logic y);
  logic [3:0] s = 4'b1010;
  logic [2:0] a;
  always_ff @(posedge clk) s <= {s[2:0], s[3] ^ d};
  always_ff @(posedge clk or posedge rst)
    if (rst) a <= 3'b101; else a <= {a[1:0], a[2] ^ s[1]};
  assign y = a[0] ^ s[3];
endmodule
"""
ONES_PINS = "clk E2\nrst N3\nd P3\ny T2\n"

RAM = """module m(input wire k, input wire a, output reg q);
  reg r [0:15]; reg [3:0] n = 0;
  always @(posedge k) begin r[n] <= a; q <= r[~n]; n <= n + 1; end
endmodule
"""
RAM_PINS = "k E2\na N3\nq T2\n"

# A case table, which Yosys turns into a read-only memory.
TABLE = """module t(input wire k, output reg q);
  reg [3:0] n = 0; reg [1:0] v;
  always @* case (n)
    0: v = 1; 1: v = 3; 2: v = 0; 3: v = 2; 4: v = 2; 5: v = 1; 6: v = 3;
    7: v = 0; 8: v = 0; 9: v = 1; 10: v = 1; 11: v = 2; 12: v = 3; 13: v = 3;
    14: v = 0; default: v = 2; endcase
  always @(posedge k) begin n <= n + 1; q <= v[0] ^ v[1]; end
endmodule
"""

MULTIPLY = """module mul(input wire k, input wire [1:0] a, input wire [1:0] b,
           output reg q);
  reg [3:0] p = 0;
  always @(posedge k) begin p <= a * b; q <= p[3] ^ p[1] ^ p[0]; end
endmodule
"""
MULTIPLY_PINS = "k E2\na[0] N3\na[1] P3\nb[0] R3\nb[1] T3\nq T2\n"


@unittest.skipUnless(WORK, "OPEN_INTEL_WORK is not set")
class OpenIntel(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def build(self, source, top, pins, device=PART, suffix=".v", attempt=None):
        verilog, table = self.dir / f"in{suffix}", self.dir / "pins.tsv"
        verilog.write_text(source)
        table.write_text(pins)
        self.out = self.dir / "out.rbf"
        self.out.write_bytes(b"stale")
        return subprocess.run(
            [sys.executable, SCRIPT, "build", "--work", WORK, "--device",
             device, "--top", top, "--pins", table, "--out", self.out,
             *([] if attempt is None else ["--attempt", str(attempt)]),
             verilog], text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT)

    def accept(self, *args, **kwargs):
        result = self.build(*args, **kwargs)
        self.assertEqual(result.returncode, 0, result.stdout)
        report = json.loads(self.out.with_suffix(".json").read_text())
        self.assertEqual(self.out.stat().st_size, 510856)
        self.assertEqual(report["crc_frames"], 1966)
        self.report = report
        # A constant output would make the comparison meaningless.
        self.assertGreater(report["simulated_high"], 0)
        self.assertLess(report["simulated_high"], report["simulated_cycles"])
        return self.out.read_bytes()

    def refuse(self, text, *args, **kwargs):
        result = self.build(*args, **kwargs)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(text, result.stdout)
        self.assertFalse(self.out.exists())

    def test_registers_and_bus_ports(self):
        first = self.accept(GRAY, "gray", GRAY_PINS)
        # The image follows the source. The same placement area repeats it.
        area = self.report["attempt"]
        self.assertEqual(first, self.accept(GRAY, "gray", GRAY_PINS, attempt=area))
        self.assertEqual(self.report["attempt"], area)
        changed = GRAY.replace("g[4] ^ g[2]", "g[4] & g[2]")
        self.assertNotEqual(first, self.accept(changed, "gray", GRAY_PINS))

    def test_register_from_pins(self):
        self.accept(PARITY, "parity", PARITY_PINS)

    def test_start_values(self):
        self.accept(ONES, "ones", ONES_PINS, suffix=".sv")
        # The source is unknown only until the first reset of a.
        self.assertGreater(self.report["source_known_cycles"], 19900)

    def test_no_start_value(self):
        # The source is unknown forever here. The device starts at 0.
        self.accept(GRAY.replace(" n = 0", " n"), "gray", GRAY_PINS)
        self.assertEqual(self.report["source_known_cycles"], 0)

    def test_small_memory(self):
        self.accept(RAM, "m", RAM_PINS)

    def test_table(self):
        self.accept(TABLE, "t", "k E2\nq T2\n")

    def test_multiply(self):
        self.accept(MULTIPLY, "mul", MULTIPLY_PINS)

    def test_grades(self):
        images = {self.accept(PARITY, "parity", PARITY_PINS, device=device,
                              attempt=0) for device in (PART, *GRADES)}
        self.assertEqual(len(images), 1)

    def test_unsupported(self):
        clock = "always @(posedge k)"
        for source, text in (
                (PARITY.replace("posedge", "negedge"), "falling clock edge"),
                (PARITY.replace("posedge k", "posedge a"), "straight from"),
                (PARITY.replace(clock, "always @* if (k)"), "Latch")):
            self.refuse(text, source, "parity", PARITY_PINS)
        self.refuse("at least one register", "module w(input a, output y); "
                    "assign y = ~a; endmodule", "w", "a N3\ny T2\n")

    def test_unknown_area(self):
        result = self.build(PARITY, "parity", PARITY_PINS, attempt=8)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid choice", result.stdout)

    def test_unknown_device(self):
        for device in ("10CL016ZU256I8G", "10CL016YF484C8G",
                       "10CL006YU256C8G", "EP4CE15F17C8"):
            self.refuse("Unsupported device", PARITY, "parity", PARITY_PINS,
                        device=device)

    def test_pins(self):
        for pins, text in (
                (PARITY_PINS.replace("c R3\n", ""), "No pin for port c"),
                (PARITY_PINS.replace("R3", "N3"), "used twice"),
                (PARITY_PINS.replace("R3", "A5"), "not a supported pin"),
                (PARITY_PINS.replace("R3", "T2"), "is an output pin"),
                (PARITY_PINS + "z T3\n", "unknown ports")):
            self.refuse(text, PARITY, "parity", pins)

    def test_large_memory(self):
        source = RAM.replace("[0:15]", "[0:255]").replace("[3:0]", "[7:0]")
        self.refuse("Memory of 256 bits", source, "m", RAM_PINS)

    def test_too_large(self):
        # Every placement area fails, and no image may appear.
        source = PARITY.replace("output reg y);", """output reg y);
          reg [199:0] s = 0; reg [199:0] t = 0;
          always @(posedge k) begin
            s <= {s[198:0], a} ^ (t & {s[99:0], s[199:100]});
            t <= {t[198:0], b} + s; end""").replace("a ^ b ^ c",
                                                    "^s ^ ^t ^ c")
        self.refuse("No strict certificate", source, "parity", PARITY_PINS)


@unittest.skipUnless(WORK, "OPEN_INTEL_WORK is not set")
class ImageChecks(unittest.TestCase):
    """Damage a real image and confirm each check notices."""

    def test_damage(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import open_intel as tool
        flow = Path(WORK) / "c10lp"
        part = tool.find_part(PART)
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            (folder / "in.v").write_text(PARITY)
            (folder / "pins").write_text(PARITY_PINS)
            subprocess.run(
                [sys.executable, SCRIPT, "build", "--work", WORK, "--device",
                 PART, "--top", "parity", "--pins", folder / "pins", "--out",
                 folder / "a.rbf", folder / "in.v"], check=True,
                stdout=subprocess.DEVNULL)
            image = bytearray((folder / "a.rbf").read_bytes())
            report = json.loads((folder / "a.json").read_text())
            top = f"{tool.TOP}_{report['attempt']}"
            work = flow / "out/logicrook"
            self.assertEqual(tool.check_rbf(bytes(image), part), 1966)
            routed = json.loads(
                (flow / f"out/npnr_{top}_routed.json").read_text())
            bel = next(cell["attributes"]["NEXTPNR_BEL"]
                       for module in routed["modules"].values()
                       for cell in module["cells"].values()
                       if cell["type"] == "LUT4")
            x, rest = bel[1:].split("Y")
            y, slot = rest.split("/LE")
            sys.path.insert(0, str(flow / "lib"))
            import lutpos
            # Entry 15 is always reachable because unused inputs read as 1.
            frame, byte, bit = lutpos._predict_phys(
                int(x), int(y), 2 * int(slot.split("_")[0]))[15]
            image[32 + frame * 255 + byte] ^= 1 << bit
            with self.assertRaisesRegex(SystemExit, f"frame {frame} "):
                tool.check_rbf(bytes(image), part)
            # Repair the CRC, so only the logic is wrong now.
            start = 32 + frame * 255
            crc = tool.crc16(image[start:start + 253], 0xFE54)
            image[start + 253:start + 255] = crc.to_bytes(2, "little")
            tool.check_rbf(bytes(image), part)
            (folder / "bad.rbf").write_bytes(image)
            result = subprocess.run(
                [sys.executable, "flow/snetlist.py",
                 work / f"{top}.v", top, folder / "bad.rbf"],
                cwd=flow, env=tool.environment(), text=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("NOT PROVEN EQUIVALENT", result.stdout)
            with self.assertRaisesRegex(SystemExit, "does not match"):
                tool.simulate(work / "wrapper.v", work / "design.v",
                              [folder / "in.v"],
                              flow / f"out/decoded_{top}.v",
                              {"K", "A", "B", "C", "Q"}, folder)


if __name__ == "__main__":
    unittest.main()
