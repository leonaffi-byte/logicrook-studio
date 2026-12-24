"""Local Tcl fixture tests, plus an opt-in Vivado run with user-supplied constraints."""
import csv
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import build_vivado as bridge

PART = "xczu7ev-ffvc1156-2-e"
HDL = """module top(input clk, output led);
reg [23:0] count = 0;
always @(posedge clk) count <= count + 1'b1;
assign led = count[23];
endmodule
"""


def image(name="zu7ev-ffvc1156"):
    def field(key, text):
        data = text.encode("ascii") + b"\0"
        return key + len(data).to_bytes(2, "big") + data
    payload = b"\xff" * 16 + b"\xaa\x99\x55\x66" + bytes(1024)
    return (bytes.fromhex("00090ff00ff00ff00ff0000001") +
            field(b"a", "fixture") + field(b"b", name) +
            field(b"c", "2026/01/01") + field(b"d", "00:00:00") +
            b"e" + len(payload).to_bytes(4, "big") + payload)


# Exercise the generated Tcl itself, including Tcl's error handling and exit
# status. No vendor tools or package files are needed for these tests.
FIXTURE = r"""
set mode $::env(FIXTURE_MODE)
proc get_parts args {
    if {$::mode eq "unknown" || ![regexp -nocase [lindex $args end] $::requested]} {return {}}
    if {$::mode eq "ambiguous"} {return {one two}}
    return exact
}
proc get_property {name obj} {
    switch $name {
        NAME - PART {if {$::mode eq $name} {return wrong}; return $::requested}
        DEVICE {if {$::mode eq $name} {return xczu7eg}; return xczu7ev}
        PACKAGE {if {$::mode eq $name} {return ffva1156}; return ffvc1156}
        PACKAGE_PIN {
            if {$obj eq "led" && $::mode eq "missing_pin"} {return ""}
            if {$obj eq "clk" || $::mode eq "duplicate_pin"} {return A1}
            return A2
        }
        IOSTANDARD {if {$::mode eq "no_io"} {return DEFAULT}; return LVCMOS18}
        SEVERITY {return $::mode}
        SLACK {if {$::mode eq $obj} {return -0.05}; return 0.03}
        default {error "Unknown property $name"}
    }
}
proc current_design {} {return design}
proc get_ports args {return {clk led}}
proc get_clocks args {if {$::mode eq "no_clock"} {return {}}; return clk}
proc get_timing_paths args {if {$::mode eq "no_paths"} {return {}}; return [lindex $args 0]}
proc get_drc_violations args {if {$::mode in {Error {Critical Warning}}} {return violation}; return {}}
proc report {args} {
    set name [lindex $args end]
    if {$name eq $::mode} return
    set fh [open $name w]
    puts $fh report
    close $fh
}
proc report_route_status args {
    if {[lindex $args 0] eq "-file"} {report {*}$args; return}
    return [expr {([lindex $args 1] eq "ROUTED_FULLY") != ($::mode eq [lindex $args 1])}]
}
foreach cmd {report_io report_utilization report_timing_summary report_drc} {
    interp alias {} $cmd {} report
}
foreach cmd {read_verilog read_vhdl read_xdc synth_design opt_design place_design route_design} {
    proc $cmd args {
        if {$::mode eq [lindex [info level 0] 0]} {error "Tool stage failed"}
        puts [info level 0]
    }
}
proc write_bitstream name {
    if {$::mode eq "no_image"} return
    file copy payload $name
    if {$::mode eq "write_error"} {error "Late failure"}
    if {$::mode eq "early_exit"} {exit 0}
}
"""


def fake_tool():
    if sys.argv[2:] != ["-mode", "batch", "-nojournal", "-nolog", "-source", "build.tcl"]:
        return 3
    mode = os.environ["FIXTURE_MODE"]
    Path("payload").write_bytes(b"invalid" if mode == "corrupt" else image())
    script = FIXTURE + "\n" + Path("build.tcl").read_text()
    if shutil.which("tclsh"):
        Path("fixture.tcl").write_text(script)
        code = subprocess.run(["tclsh", "fixture.tcl"]).returncode
    else:
        import tkinter
        interp = tkinter.Tcl()
        interp.eval('proc exit n {error "EXIT:$n"}')
        try:
            interp.eval(script)
        except tkinter.TclError as exc:
            if not str(exc).startswith("EXIT:"):
                raise
            code = int(str(exc).split(":")[1])
        else:
            raise AssertionError("Batch script omitted explicit exit")
    return 4 if mode == "bad_exit" else code


class Vivado(unittest.TestCase):
    def test_catalog_boundary(self):
        with bridge.CATALOG.open(encoding="ascii") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                base = row["device"].lower()
                if row["yfam"] in {"xc7", "xcu", "xcup"}:
                    # Test the parser boundary only. Vivado decides package availability.
                    suffix = "ffg1761-2" if row["yfam"] == "xc7" else "-ffvc1156-2-e"
                    self.assertEqual(bridge.target_for(base + suffix)[0], base)
        for name in ("xczu7ev", "zu7ev", "xc6slx9ftg256-2", "xc7a35tcpg236-1",
                     "xczu7evx-ffvc1156-2-e", PART + ";exit", "xczu7ev-*-2-e"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                bridge.target_for(name)

    def test_bit_container(self):
        data = image()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.bit"

            def check(blob):
                path.write_bytes(blob)
                bridge.check_image(path, PART, *bridge.target_for(PART))

            check(data)
            check(image(PART))
            for bad in (b"", data[:20], data[:-4], data + b"\0", image("zu7eg-ffvc1156"),
                        image("zu7ev-ffvc900"), data.replace(b"\xaa\x99\x55\x66", b"oops")):
                with self.assertRaises(ValueError):
                    check(bad)

    def run_fixture(self, root, mode="ok", top="top"):
        tool = root / ("mock vivado.cmd" if os.name == "nt" else "mock vivado")
        if os.name == "nt":
            tool.write_text('@echo off\n"%TEST_PY%" "%TEST_FILE%" --fixture %*\nexit /b %errorlevel%\n')
        else:
            tool.write_text('#!/bin/sh\nexec "$TEST_PY" "$TEST_FILE" --fixture "$@"\n')
            tool.chmod(0o700)
        args = [sys.executable, bridge.__file__, "--vivado", str(tool),
                "--top", top, "--device", PART.upper(), "--out", str(root / "out")]
        for suffix in (".v", ".sv", ".vhd", ".vhdl", ".xdc"):
            path = root / ("data [exit 7] $name ;" + suffix)
            path.write_text("# mock input")
            args.extend(["--xdc" if suffix == ".xdc" else "--source", str(path)])
        return subprocess.run(args, text=True, capture_output=True,
                              env=dict(os.environ, TEST_PY=sys.executable,
                                       TEST_FILE=str(Path(__file__).resolve()), FIXTURE_MODE=mode))

    def test_success_and_existing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            result = self.run_fixture(root)
            self.assertEqual(result.returncode, 0, result.stderr + (out / "vivado.log").read_text())
            self.assertIn("Unverified", result.stdout)
            self.assertEqual((out / "design.bit").read_bytes(), image())
            log = (out / "vivado.log").read_text()
            for line in ("read_verilog input0.v", "read_verilog -sv input1.sv",
                         "read_vhdl -vhdl2008 input2.vhd", "read_vhdl -vhdl2008 input3.vhdl",
                         "read_xdc constraints.xdc", "opt_design", "place_design", "route_design"):
                self.assertIn(line, log)
            self.assertNotIn("[exit 7]", (out / "build.tcl").read_text())
            (out / "design.bit").write_bytes(b"existing")
            self.assertNotEqual(self.run_fixture(root).returncode, 0)
            self.assertEqual((out / "design.bit").read_bytes(), b"existing")

    def test_failures_never_export(self):
        for mode in ("unknown", "ambiguous", "NAME", "DEVICE", "PACKAGE", "PART",
                     "no_clock", "no_io", "missing_pin", "duplicate_pin", "synth_design",
                     "route_design", "ROUTED_FULLY", "ERRORS_IN_ROUTES", "Error", "Critical Warning",
                     "no_paths", "-setup", "-hold", "timing.rpt", "corrupt", "no_image",
                     "early_exit", "write_error", "bad_exit"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                result = self.run_fixture(Path(tmp), mode)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((Path(tmp) / "out/design.bit").exists())

    def test_invalid_top(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_fixture(Path(tmp), top="top;exit")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("--top", result.stderr)
            self.assertFalse((Path(tmp) / "out").exists())

    @unittest.skipUnless(os.environ.get("TEST_VIVADO"), "set TEST_VIVADO, TEST_PART and TEST_XDC for a real build")
    def test_real_vendor_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "top.v"
            source.write_text(HDL)
            result = subprocess.run([sys.executable, bridge.__file__, "--vivado", os.environ["TEST_VIVADO"],
                                     "--top", "top", "--device", os.environ["TEST_PART"], "--source", str(source),
                                     "--xdc", os.environ["TEST_XDC"], "--out", str(root / "out")],
                                    text=True, capture_output=True)
            if result.returncode:
                log = root / "out/vivado.log"
                self.fail(result.stderr + (log.read_text(errors="replace")[-2500:] if log.exists() else ""))
            self.assertIn("Unverified", result.stdout)
            self.assertTrue((root / "out/design.bit").is_file())


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fixture"]:
        sys.exit(fake_tool())
    unittest.main()
