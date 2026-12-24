"""Offline ACE flow tests. The optional Yosys run uses the actual Speedster22i pass."""
from argparse import Namespace
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import build_ace as ace

PART = "AC22iHD1000-F53C3"
PINS = """set_placement {p:clk} {b:A1} -fixed
set_placement {p:led} {b:B2} -fixed
set_property IOSTANDARD {"LVCMOS18"} {p:clk}
set_property IOSTANDARD {"LVCMOS18"} {p:led}
"""
IMAGE = b"ACTION PROGRAM = DoProgram;\n" + b" " * 1024 + b"\nCRC 1234;\n"
HDL = """module top(input clk, output led);
reg [3:0] n;
always @(posedge clk) n <= n + 1'b1;
assign led = n[3];
endmodule
"""

# Execute the generated Tcl against fake commands. No download command is provided.
FIXTURE = r"""
proc get_part_names {} {return {AC22iHD1000-F53C3}}
proc get_current_partname {} {return $::selected}
proc get_current_design {} {return top}
proc create_project args {}
proc set_impl_option {option part} {set ::selected $part}
proc add_project_netlist path {if {![file exists $path]} {error "no netlist"}}
proc add_project_constraints path {if {![file exists $path]} {error "no constraints"}}
proc disable_flow_step step {if {$step eq "fpga_download"} {set ::no_download 1}}
proc enable_flow_step step {set ::enabled($step) 1}
proc run {flag step} {
    if {$flag ne "-stop_at_step" || $step ne "report_timing_final" || !$::no_download ||
        !$::enabled(final_drc_checks) || !$::enabled(report_timing_final)} {error "unsafe flow"}
    set ::routed 1
}
proc report_pins {type flag path} {
    set f [open $path w]
    puts $f "clk,A1\nled,B2"
    close $f
}
proc report_placement {type flag path} {
    set f [open $path w]
    puts $f placed
    close $f
}
proc write_bitstream {flag path} {
    if {!$::routed} {error "not routed"}
    file copy payload $path
}
"""


class TestAce(unittest.TestCase):
    def test_target(self):
        self.assertEqual(ace.model(PART), "HD1000")
        for part in ("HD680", "AC22iHD1000", "AC22iHD1010-F53C3", PART + ";exit"):
            with self.assertRaises(ValueError):
                ace.model(part)

    def test_pins(self):
        ports = {"clk": {"direction": "input", "bits": [2]}, "led": {"direction": "output", "bits": [3]}}
        self.assertEqual(ace.constraints(PINS, ports), {"clk": "A1", "led": "B2"})
        for bad in (PINS + "exit", PINS.replace("B2", "A1"), PINS.replace("led", "wrong"),
                    PINS.splitlines()[0], PINS.replace(" -fixed", "")):
            with self.assertRaises(ValueError):
                ace.constraints(bad, ports)

    def test_tcl(self):
        import tkinter
        with tempfile.TemporaryDirectory() as d:
            old = Path.cwd()
            try:
                os.chdir(d)
                for name in ("logic.vma", "pins.pdc", "clock.sdc"):
                    Path(name).write_text("fixture")
                Path("payload").write_bytes(IMAGE)
                script = FIXTURE + ace.FLOW.replace("@PART@", PART).replace("@TOP@", "top")
                with self.assertRaises(tkinter.TclError):
                    tkinter.Tcl().eval(script.replace("set requested " + PART, "set requested Other"))
                tkinter.Tcl().eval(script)
                self.assertEqual(Path("design.jam").read_bytes(), IMAGE)
                self.assertEqual(Path("finished").read_text().strip(), PART)
            finally:
                os.chdir(old)

    def test_export_guards(self):
        with tempfile.TemporaryDirectory() as d:
            work = Path(d)
            out = work / "out"
            out.mkdir()
            for path in ("build.tcl", "placement.txt", "logic.vma"):
                (work / path).write_text("fixture")
            for part, report, image in [("wrong", "clk,A1", IMAGE), (PART, "wrong_clk,A1", IMAGE),
                                        (PART, "clk,A10", IMAGE), (PART, "clk,A1", IMAGE[:-8])]:
                (work / "finished").write_text(part)
                (work / "design_pins.csv").write_text(report)
                (work / "design.jam").write_bytes(image)
                with self.assertRaises(ValueError):
                    ace.publish(work, out, PART, {"clk": "A1"})
                self.assertFalse((out / "design.jam").exists())

    @unittest.skipUnless(os.environ.get("ACE_TEST_YOSYS"), "set ACE_TEST_YOSYS to test actual mapping")
    def test_real_mapping_simulated_ace(self):
        invoke = ace.invoke

        def fake(tool, args, work, log):
            if tool != "mock-ace":
                return invoke(tool, args, work, log)
            self.assertEqual(args, ["-batch", "-script_file", "build.tcl"])
            netlist = (work / "logic.vma").read_text()
            for cell in ("DFF", "PADIN", "PADOUT", "LUT4"):
                self.assertIn(cell, netlist)
            (work / "design.jam").write_bytes(IMAGE)
            (work / "finished").write_text(PART)
            (work / "placement.txt").write_text("fixture")
            (work / "design_pins.csv").write_text("clk,A1\nled,B2\n")

        with tempfile.TemporaryDirectory() as d, patch.object(ace, "invoke", fake):
            root = Path(d)
            args = Namespace(top="top", device=PART, out=root / "out", source=[root / "top.v"],
                             pdc=root / "pins.pdc", sdc=root / "clock.sdc",
                             ace="mock-ace", yosys=os.environ["ACE_TEST_YOSYS"])
            args.source[0].write_text(HDL)
            args.pdc.write_text(PINS)
            args.sdc.write_text("create_clock -period 20 [get_ports clk]")
            ace.build(args)
            self.assertEqual((args.out / "design.jam").read_bytes(), IMAGE)
            with self.assertRaises(FileExistsError):
                ace.build(args)


if __name__ == "__main__":
    unittest.main()
