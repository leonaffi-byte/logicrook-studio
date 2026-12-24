"""Offline Intel catalog audit and optional Yosys / Icarus mapped simulation."""
import csv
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
from synth_intel_catalog import CATALOG, catalog


BENCH = """module tb;
  reg clk=0,rst,din;
  wire expected, actual;
  serial_crc rtl(clk,rst,din,expected);
  mapped gate(clk,rst,din,actual);
  integer i;
  initial begin
    for (i=0; i<1024; i=i+1) begin
      rst=(i==0 || i==545);
      din=^(i*3571);
      #5 clk=1;
      #5 clk=0;
      if (actual!==expected || ^actual===1'bx) $fatal(1,"cycle %d",i);
    end
    $display("PASS");
  end
endmodule
"""


class Intel(unittest.TestCase):
    def test_all_names_and_family_mappings(self):
        with CATALOG.open(encoding="ascii", newline="") as f:
            rows = list(csv.DictReader(f, delimiter="\t"))
        names = [f"{r['family']}\t{r['device']}\t{part}" for r in rows
                 for part in r["aliases"].split(",")]
        self.assertEqual(catalog(reversed(names)), CATALOG.read_text(encoding="ascii"))
        for key, models, parts in [("max10", 32, 262), ("cyclone10lp", 8, 97),
                                   ("cycloneiv", 8, 61), ("cycloneive", 9, 158)]:
            family = [r for r in rows if r["yfam"] == key]
            self.assertEqual(len(family), models)
            self.assertEqual(sum(len(r["aliases"].split(",")) for r in family), parts)
        mapping = {p: r["device"] for r in rows for p in r["aliases"].split(",")}
        self.assertEqual(mapping["EP4CGX30CF23C6"], "EP4CGX30A")
        self.assertEqual(mapping["10M02SCU324I7G"], "10M02SC_V")
        for invalid in (names + [names[0]], names[:1]):
            with self.assertRaises(ValueError):
                catalog(invalid)

    @unittest.skipUnless(os.environ.get("INTEL_TEST_TOOLS"), "set INTEL_TEST_TOOLS to the toolchain root")
    def test_mapped_serial_crc(self):
        tools = Path(os.environ["INTEL_TEST_TOOLS"]).resolve()
        ext = ".exe" if os.name == "nt" else ""
        synth, iverilog, vvp = (tools / "bin" / (name + ext)
                               for name in ("fpgaflow-synth", "iverilog", "vvp"))
        for family in ("max10", "cyclone10lp", "cycloneiv", "cycloneive"):
            with self.subTest(family=family), tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp)
                shutil.copyfile(ROOT / "tests/nextpnr/serial_crc.v", work / "crc.v")
                (work / "tb.v").write_text(BENCH, encoding="ascii")
                commands = (f"read_verilog crc.v; synth_intel -family {family} -top serial_crc; "
                            "check -assert; write_json mapped.json; rename serial_crc mapped; "
                            "write_verilog -noattr gate.v")
                subprocess.run([synth, "-q", "-p", commands], cwd=work, check=True)
                cells = json.loads((work / "mapped.json").read_text())["modules"]["serial_crc"]["cells"]
                lut = "fiftyfivenm" if family == "max10" else family
                self.assertEqual({c["type"] for c in cells.values()}, {"dffeas", f"{lut}_lcell_comb"})
                model = tools / "share/yosys/intel" / family / "cells_sim.v"
                subprocess.run([iverilog, "-g2012", "-s", "tb", "-o", "run.vvp",
                                "tb.v", "gate.v", "crc.v", model], cwd=work, check=True)
                output = subprocess.check_output([vvp, "run.vvp"], cwd=work, text=True)
                self.assertIn("PASS", output)


if __name__ == "__main__":
    unittest.main()
