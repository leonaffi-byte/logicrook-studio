"""Exercise the Libero driver with a local Tcl interpreter. No hardware access."""
import argparse
import csv
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import build_libero as bridge

RUN = subprocess.run
PF = """set_io -port_name clk -pin_name A1 -io_std LVCMOS18 -fixed true
set_io -port_name {led[0]} -pin_name B2 \\
 -io_std LVCMOS18 -fixed true -DIRECTION OUTPUT
"""
SF = """set_io clk -pinname A1 -iostd LVCMOS18 -fixed yes
set_io {led[0]} -pinname B2 -iostd LVCMOS18 -fixed yes
"""
FIXTURE = r"""
proc new_project args {
    if {$::mode eq "bad_part"} {error "Die/package combination rejected"}
    set ::created $args
}
proc run_tool args {
    set name [lindex $args 1]
    if {$name eq $::mode} {error "Tool failed"}
    lappend ::ran $name
    if {$::mode eq "tool_status"} {return 1}
    return 0
}
proc get_tool_state args {
    if {$::mode eq "stale"} {return "Tool inputs are out of date"}
    if {[lindex $args 1] eq "VERIFYTIMING"} {
        if {$::mode eq "negative"} {return "Tool has timing violations"}
        return "Tool successfully run/Timing constraints have been met"
    }
    return "Tool successfully run"
}
proc export_io_pdc args {
    set path [lindex $args 1]
    set fh [open board.pdc r]
    set text [read $fh]
    close $fh
    if {$::mode eq "moved"} {set text [string map {A1 F7} $text]}
    set fh [open $path w]
    puts $fh $text
    close $fh
}
proc export_bitstream_file args {
    if {$::ran ne "SYNTHESIZE PLACEROUTE VERIFYTIMING GENERATEPROGRAMMINGDATA GENERATEPROGRAMMINGFILE"} {
        error "Unexpected tool order"
    }
    if {[string match PolarFire* $::family] != [info exists ::init]} {error "Bad init"}
    if {[dict get $args -format] ne "DAT" || [dict get $args -trusted_facility_file_components] ne "FABRIC"} {
        error "Expected a fabric DAT"
    }
    if {$::mode eq "absent"} return
    file copy payload exported/top.dat
    if {$::mode eq "duplicate"} {file copy payload exported/top2.dat}
    if {$::mode eq "late"} {error "Failed to export"}
    if {$::mode eq "early"} {exit 0}
}
proc generate_design_initialization_data {} {set ::init 1}
foreach cmd {project_settings import_files create_links build_design_hierarchy set_root
             organize_tool_files export_pin_reports close_project} {proc $cmd args {}}
"""


def tool(mode, command, *, cwd, stdout, stderr):
    assert command[1:] == ["SCRIPT:build.tcl", "LOGFILE:tool.log"]
    payload = bytes(24) + bytes([48]) + (2048).to_bytes(4, "little") + bytes(2019)
    (cwd / "payload").write_bytes(payload[:-1] if mode == "corrupt" else payload)
    script = f"set mode {mode}\n" + FIXTURE + (cwd / "build.tcl").read_text()
    if shutil.which("tclsh"):
        (cwd / "mock.tcl").write_text(script)
        code = RUN(["tclsh", "mock.tcl"], cwd=cwd, stdout=stdout, stderr=stderr).returncode
    else:
        import tkinter
        interp = tkinter.Tcl()
        # Avoid changing the caller's working directory in the embedded Tcl.
        old = Path.cwd()
        try:
            os.chdir(cwd)
            interp.eval('proc exit n {error "EXIT:$n"}; rename puts log_puts; '
                        'proc puts args {if {[lindex $args 0] ne "stderr"} {log_puts {*}$args}}')
            try:
                interp.eval(script)
            except tkinter.TclError as exc:
                if not str(exc).startswith("EXIT:"):
                    raise
                code = int(str(exc).split(":")[1])
            else:
                raise AssertionError("No explicit exit")
        finally:
            os.chdir(old)
    return subprocess.CompletedProcess(command, 1 if mode == "failed_exit" else code)


def build(root, die="MPF100T", mode="ok", **overrides):
    polar = "MPF" in die or die.startswith("RT")
    args = argparse.Namespace(device=die, package="FCG484", speed="-1", voltage="1.0" if polar else "1.2",
                              range="IND", top="top", source=[root / "file [exit] $test.sv"],
                              pdc=root / "pin file.pdc", sdc=root / "clock file.sdc",
                              out=root / "out", libero=sys.executable)
    args.source[0].write_text("module top; endmodule")
    args.pdc.write_text(PF if polar else SF)
    args.sdc.write_text("create_clock -period 20 [get_ports {clk}]\n")
    vars(args).update(overrides)
    with patch.object(bridge.subprocess, "run", side_effect=lambda *a, **kw: tool(mode, *a, **kw)):
        bridge.build(args)


class Libero(unittest.TestCase):
    def test_catalog_boundaries(self):
        with bridge.CATALOG.open(encoding="utf-8") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                for die in [row["device"], *row["aliases"].split(",")]:
                    if die == "-" or row["yfam"] not in ("sf2", "polarfire"):
                        with self.assertRaises(ValueError):
                            bridge.family_for(die)
                    else:
                        self.assertIn(bridge.family_for(die),
                                      ["PolarFire", "PolarFireSoC", "IGLOO 2", "SmartFusion 2"])

    def test_pins(self):
        self.assertEqual(bridge.pins(PF, True), bridge.pins(SF, False))
        for text in ("", PF.replace("A1", "B2"), PF.replace("true", "false"),
                     PF.replace("LVCMOS18", "DEFAULT"), PF.replace("led[0]", "clk"),
                     PF.replace("-io_std LVCMOS18", ""), PF.replace("-pin_name A1", "")):
            with self.assertRaises(ValueError):
                bridge.pins(text, True)

    def test_export(self):
        for die in ("MPF100T", "MPFS250TL", "M2GL025T", "M2S005"):
            with self.subTest(die=die), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                build(root, die)
                out = root / "out"
                script = (out / "build.tcl").read_text()
                self.assertIn("set die {" + die + "}", script)
                self.assertNotIn("[exit]", script)
                self.assertNotIn("PROGRAMDEVICE", script)
                self.assertIn("VERIFYTIMING", (out / "states.txt").read_text())
                self.assertEqual((out / "design.dat").stat().st_size, 2048)
                with self.assertRaises(FileExistsError):
                    build(root, die)
                self.assertEqual((out / "design.dat").stat().st_size, 2048)

    def test_no_export_after_failure(self):
        for mode in ("bad_part", "SYNTHESIZE", "PLACEROUTE", "VERIFYTIMING", "GENERATEPROGRAMMINGDATA",
                     "GENERATEPROGRAMMINGFILE", "negative", "stale", "moved", "corrupt", "absent",
                     "duplicate", "late", "early", "failed_exit", "tool_status"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(ValueError):
                    build(Path(tmp), mode=mode)
                self.assertFalse((Path(tmp) / "out/design.dat").exists())

    def test_bad_arguments(self):
        for opts in ({"top": "clk;exit"}, {"package": "FCG484;exit"}, {"voltage": "1.2"},
                     {"die": "MPF100TX"}, {"die": "T4"}):
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
                build(Path(tmp), **opts)


if __name__ == "__main__":
    unittest.main()
