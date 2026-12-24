"""Offline process tests with synthetic XML, reports and non-programmable HEX."""
import argparse
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import build_efinity as efx

PROJECT = """<efx:project name="blinky" location="old" xmlns:efx="http://www.efinixinc.com/enf_proj">
<efx:device_info>
  <efx:family name="Titanium"/><efx:device name="Ti60F225"/><efx:timing_model name="C4"/>
</efx:device_info>
<efx:design_info unified_flow="false">
  <efx:top_module name="counter"/><efx:design_file name="src/counter.sv"/>
</efx:design_info>
<efx:constraint_info><efx:sdc_file name="clk.sdc"/></efx:constraint_info>
</efx:project>"""
PERI = """<efxpt:design_db name="blinky" device_def="Ti60F225"
 xmlns:efxpt="http://www.efinixinc.com/peri_design_db">
  <efxpt:gpio_info>
    <efxpt:comp_gpio name="led" gpio_def="GPIOR_P_07" mode="output" io_standard="1.2 V LVCMOS"/>
  </efxpt:gpio_info>
</efxpt:design_db>"""
RUNNER = r"""
import sys
from pathlib import Path
assert sys.argv[1:] == ['blinky.xml', '--flow', 'compile']
assert Path('src/counter.sv').is_file()
assert Path('clk.sdc').is_file()
assert Path('blinky.peri.xml').is_file()
assert 'location="old"' not in Path('blinky.xml').read_text()
out = Path('outflow')
out.mkdir()
for report in ('map.rpt', 'pinout.rpt', 'pnr.rpt', 'timing.rpt'):
    (out / ('blinky.' + report)).write_text('fixture')
data = b'Device: Ti60F225\n' + bytes(range(256)) * 25
(out / 'blinky.hex').write_text(''.join('%02X\n' % b for b in data))
"""


class Efinity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="efinity test ")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.project = self.base / "blinky.xml"
        self.peri = self.base / "blinky.peri.xml"
        self.project.write_text(PROJECT)
        self.peri.write_text(PERI)
        (self.base / "src").mkdir()
        (self.base / "src/counter.sv").write_text("module counter(); endmodule")
        (self.base / "clk.sdc").write_text("create_clock -period 10 [get_ports clk]")
        self.runner = self.base / "efx_run.py"
        self.runner.write_text(RUNNER)
        self.args = argparse.Namespace(project=self.project, device="Ti60F225",
                                       out=self.base / "output", efx_run=self.runner)

    def test_catalog(self):
        with efx.CATALOG.open(encoding="utf-8", newline="") as f:
            rows = [r for r in csv.DictReader(f, delimiter="\t") if r["family"].startswith("Efinix ")]
        self.assertEqual(len(rows), 29)
        for row in rows:
            # Synthetic package suffix tests only the catalog model boundary.
            self.assertEqual(efx.target(row["device"] + "X000"),
                             (row["family"].split()[1], row["device"]))
        for bad in ("Ti60", "Ti601F225", "Ti60F225;cmd", "Ti60F225/../", "T40LP", "Tz12X200"):
            with self.assertRaises(ValueError):
                efx.target(bad)

    def test_compile_isolated(self):
        (self.base / "outflow").mkdir()
        (self.base / "outflow/blinky.hex").write_text("stale")
        image = efx.build(self.args)
        self.assertEqual(image.name, "design.hex")
        self.assertEqual(image.read_bytes(), (self.args.out / "project/outflow/blinky.hex").read_bytes())
        self.assertEqual((self.base / "outflow/blinky.hex").read_text(), "stale")
        self.assertEqual(self.project.read_text(), PROJECT)
        self.assertEqual(json.loads((self.args.out / "build.json").read_text())["top"], "counter")
        with self.assertRaises(FileExistsError):
            efx.build(self.args)

    def test_invalid_projects(self):
        for old, new in (("Titanium", "Trion"), ("Ti60F225", "Ti60F256"),
                         ("src/counter.sv", "../other.sv"), ("src/counter.sv", "outflow/stale.v"),
                         ("clk.sdc", "unused.sdc"), ('name="counter"', 'name=""'),
                         ('unified_flow="false"', 'unified_flow="true"')):
            with self.subTest(new=new), self.assertRaises(ValueError):
                self.project.write_text(PROJECT.replace(old, new))
                efx.build(self.args)
        self.assertFalse(self.args.out.exists())

    def test_missing_or_wrong_constraints(self):
        for old, new in (("Ti60F225", "Ti60F256"), ("GPIOR_P_07", ""), ("blinky", "other")):
            with self.subTest(new=new), self.assertRaises(ValueError):
                self.peri.write_text(PERI.replace(old, new))
                efx.build(self.args)
        self.peri.write_text(PERI)
        (self.base / "clk.sdc").write_text("# create_clock -period 10 [get_ports clk]")
        with self.assertRaises(ValueError):
            efx.build(self.args)

    def test_bad_output(self):
        for i, script in enumerate((RUNNER.replace("Ti60F225", "Ti60F256"),
                                     RUNNER.replace("timing.rpt", "old.rpt"),
                                     RUNNER.replace("blinky.hex", "other.hex"),
                                     RUNNER.replace("%02X", "ZZ%02X"),
                                     RUNNER.replace("* 25", "* 1"))):
            self.args.out = self.base / str(i)
            self.runner.write_text(script)
            with self.subTest(i=i), self.assertRaises(ValueError):
                efx.build(self.args)
            self.assertFalse((self.args.out / "design.hex").exists())

    def test_nonzero_after_writing_output(self):
        self.runner.write_text(RUNNER + "\nsys.exit(1)")
        with self.assertRaises(subprocess.CalledProcessError):
            efx.build(self.args)
        self.assertFalse((self.args.out / "design.hex").exists())


if __name__ == "__main__":
    unittest.main()
