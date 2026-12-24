"""Offline adapter tests. The fixtures are synthetic, never device images to load."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import build_radiant as radiant

PART = "LFD2NX-17-8MG121I"
PDC = """ldc_set_location -site {A1} [get_ports {clk}]
ldc_set_port -iobuf {IO_TYPE=LVCMOS33} [get_ports {clk}]
ldc_set_location -site {B2} [get_ports {led[0]}]
ldc_set_port -iobuf {IO_TYPE=LVCMOS33} [get_ports {led[0]}]
create_clock -name {sys} -period 20.0 [get_ports {clk}]
"""
PAD = """Pinout by Port Name:
| Port Name | Pin/Bank | Buffer Type | Site | Properties |
| clk       | A1/0     | LVCMOS33_IN | PL1A | |
| led[0]    | B2/1     | LVCMOS33_OUT | PB5B | |
Pinout by Pin Number:
"""
IMAGE = (b"LSCC" + bytes.fromhex("ff00 00ff ffffbdb3 ffffffff 3b000000 ffffffff e2000000 310f0043 22")
         + bytes(8192) + bytes.fromhex("5e000000 ffffffff"))


class Radiant(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        sources = [self.root / "input [unsafe].sv", self.root / "more modules.v"]
        for src in sources:
            src.write_text("module main; endmodule")
        self.args = argparse.Namespace(device=PART, top="main", source=sources, pdc=self.root / "ports.pdc",
                                       out=self.root / "out", radiant=sys.executable)
        self.args.pdc.write_text(PDC)

    def test_order_codes(self):
        with radiant.CATALOG.open(newline="") as stream:
            rows = list(csv.DictReader(stream, delimiter="\t"))
        with (ROOT / "lib/synth_other.tsv").open(newline="") as stream:
            requested = {r["device"] for r in csv.DictReader(stream, delimiter="\t")
                         if r["device"].startswith(("LIFCL-", "LFD2NX-"))}
        self.assertEqual({r["device"] for r in rows}, requested)
        self.assertEqual(len(set(r["idcode"] for r in rows)), 9)
        seen = set()
        for row in rows:
            for part in row["codes"].split(","):
                self.assertEqual(radiant.target(part), (row["device"], int(row["idcode"], 16)))
                self.assertNotIn(part, seen)
                seen.add(part)
        self.assertEqual(len(seen), 119)
        for bad in ("LFD2NX-17", "LIFCL-33-9USG84I", "LFD2NX-9-8BG196A", "LFD2NX-17-8BG256I",
                    "LFD2NX-17-8MG121IES", "LIFCL-33U-9BG256C", PART + "; exec ignored"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                radiant.target(bad)

    def test_constraints(self):
        for text in ("", PDC + "source bad.tcl", PDC.replace("A1", "B2"), PDC.replace("20.0", "0"),
                     PDC.replace("sys", "[exec bad]"), PDC + PDC, PDC.replace("clk", "clk; bad"),
                     PDC.split("create_clock")[0], PDC.replace("{clk}]", "{orphan}]", 1)):
            with self.subTest(text=text), self.assertRaises(ValueError):
                radiant.constraints(text)
        parsed = radiant.constraints(PDC)
        self.assertEqual(parsed[0], PDC)
        for wrong in (PAD.replace("A1", "A3"), PAD.replace("_IN", "_OUT"), PAD.replace("33", "18"),
                      PAD.replace("Pinout by Pin", "| extra | A2/0 | LVCMOS33_IN |\nPinout by Pin")):
            with self.assertRaises(ValueError):
                radiant.check_pads(wrong, *parsed[1:])

    def test_frame_checks(self):
        _, code = radiant.target(PART)
        radiant.check_image(IMAGE, code)
        for invalid in (b"", IMAGE[:-1], IMAGE.replace(b"LSCC", b"JUNK"), IMAGE[:40] + IMAGE[-8:],
                        IMAGE.replace(b"\xe2", b"\xff"), IMAGE.replace(b"\x5e", b"\x00")):
            with self.assertRaises(ValueError):
                radiant.check_image(invalid, code)
        with self.assertRaisesRegex(ValueError, "IDCODE"):
            radiant.check_image(IMAGE, 0x010F0043)

    def test_reject_untrusted_top_and_bad_source_extensions(self):
        with self.assertRaises(ValueError):
            radiant.project(self.root, PART, "bad; quit", self.args.source)
        with self.assertRaises(ValueError):
            radiant.project(self.root, PART, "main", [self.args.pdc])

    def test_exercise_generated_tcl(self):
        try:
            from tkinter import Tcl, TclError
        except ImportError:
            self.skipTest("Python has no Tcl interpreter")
        radiant.project(self.root, PART, "main", self.args.source)
        tcl = Tcl()
        old = tcl.call("pwd")
        self.addCleanup(tcl.call, "cd", old)
        tcl.call("cd", str(self.root))
        tcl.eval("""
            set stages {}
            foreach cmd {prj_create prj_add_source prj_set_impl_opt prj_save prj_close} {
                proc $cmd args {}
            }
            proc prj_run {stage args} {lappend ::stages $stage}
            proc exit {rc} {error "status=$rc"}
        """)
        # A missing map result must halt the script even with a zero-returning stub.
        with self.assertRaisesRegex(TclError, "status=1"):
            tcl.eval("source build.tcl")
        self.assertFalse((self.root / "complete.txt").exists())
        impl = self.root / "impl"
        impl.mkdir()
        for name in ("logic_impl_map.udb", "logic_impl.udb", "logic_impl.twr", "logic_impl.bit"):
            (impl / name).write_bytes(b"stub")
        with self.assertRaisesRegex(TclError, "status=0"):
            tcl.eval("set stages {}; source build.tcl")
        self.assertEqual(tcl.eval("set stages"), "Synthesis Map PAR Export")
        self.assertEqual((self.root / "complete.txt").read_text().strip(), PART)

    def fake(self, command, *, cwd, **kwargs):
        self.assertEqual(command[1:], ["build.tcl"])
        tcl = (cwd / "build.tcl").read_text()
        self.assertIn(f"-dev {PART} -synthesis lse", tcl)
        self.assertNotIn("unsafe", tcl)
        self.assertIn("prj_add_source input0.sv\n    prj_add_source input1.v", tcl)
        self.assertIn("prj_set_impl_opt top main", tcl)
        self.assertIn("prj_run Export -impl impl -task Bitgen", tcl)
        self.assertEqual((cwd / "pins.pdc").read_text(), PDC)
        (cwd / "complete.txt").write_text(PART)
        (cwd / "logic.rdf").write_text(f'<RadiantProject device="{PART}"/>')
        (cwd / "impl").mkdir()
        for ext, text in {"par": "PAR", "pad": PAD, "twr": "Clock sys", "bgn": "Bitgen"}.items():
            (cwd / f"impl/logic_impl.{ext}").write_text(text)
        (cwd / "impl/logic_impl.bit").write_bytes(IMAGE)
        return subprocess.CompletedProcess(command, 0)

    def test_staged_export_and_no_overwrite(self):
        with patch.object(radiant.subprocess, "run", side_effect=self.fake) as mock:
            radiant.build(self.args)
            self.assertEqual((self.args.out / "design.bit").read_bytes(), IMAGE)
            report = json.loads((self.args.out / "radiant.json").read_text())
            self.assertFalse(report["verified"])
            self.assertEqual(report["sha256"], hashlib.sha256(IMAGE).hexdigest())
            with self.assertRaises(FileExistsError):
                radiant.build(self.args)
            self.assertEqual(mock.call_count, 1)

    def test_failed_or_incomplete_tool_never_exports_an_image(self):
        for failure in ("nonzero", "complete.txt", "logic.rdf", "impl/logic_impl.bit",
                        "impl/logic_impl.pad", "impl/logic_impl.twr", "impl/logic_impl.bgn"):
            def failed(command, *, cwd, **kwargs):
                result = self.fake(command, cwd=cwd)
                if failure == "nonzero":
                    result.returncode = 1
                elif failure == "logic.rdf":
                    (cwd / failure).write_text('<RadiantProject device="LFD2NX-17-8MG121C"/>')
                elif failure.endswith("bgn"):
                    (cwd / failure).write_text("ERROR: license expired")
                else:
                    (cwd / failure).write_text("Wrong data")
                return result
            self.args.out = self.root / failure.replace("/", "_")
            with self.subTest(failure=failure), patch.object(radiant.subprocess, "run", side_effect=failed):
                with self.assertRaises(ValueError):
                    radiant.build(self.args)
                self.assertFalse((self.args.out / "design.bit").exists())


if __name__ == "__main__":
    unittest.main()
