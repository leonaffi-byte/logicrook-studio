# SPDX-License-Identifier: MPL-2.0
"""Run the drivers the way the app does, with stubs for the vendor tools.

The Vivado, Libero and ACE stubs evaluate the generated script and the staged constraints in a real Tcl
interpreter. The ispMACH stub answers like the Zig-LC4k fitter. No vendor tool or hardware is used.
"""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path[:0] = [str(SCRIPTS), str(ROOT / "tests/nextpnr")]
import open_gal
import test_ace
import test_libero
import test_vivado

ODD = "a b [exit 7] $x;{"

# Constraints as board files write them. The comments hold a Latin-1 character and the lines end in CR LF.
XDC = rb"""## board file, 5 \xb5s
set_property -dict { PACKAGE_PIN R4    IOSTANDARD LVCMOS33 } [get_ports { clk }]; #IO_L13P Sch=clk
create_clock -add -name sys_clk -period 10.00 -waveform {0 5} [get_ports { clk }];
set_property PACKAGE_PIN F23 [get_ports {led[0]}] ;# Bank 28
set_property PACKAGE_PIN \
    G23 [get_ports {led[1]}]
set_property IOSTANDARD LVCMOS18 [get_ports {led[*]}]
set_output_delay -clock [get_clocks sys_clk] -max 2.0 [get_ports {led[*]}]
set_false_path -to [get_ports {led[*]}]
set_clock_groups -asynchronous -group [get_clocks sys_clk]
set_property CONFIG_MODE SPIx4 [current_design]
set_property BITSTREAM.CONFIG.SPI_32BIT_ADDR YES [current_design]
""".replace(rb"\xb5", b"\xb5").replace(b"\n", b"\r\n")
PDC = b"""# board file
set_iobank -bank_name Bank0 -vcci 1.80 -fixed true
set_io -port_name clk -pin_name A1 -io_std LVCMOS18 -fixed true -IN_DELAY 1 -ODT_VALUE 50;
set_io -port_name {led[0]} -pin_name B2 \\
    -io_std LVCMOS18 -fixed true -SOURCE_TERM OFF -DIRECTION OUTPUT
reserve_pins -port_name {TDO}
""".replace(b"\n", b"\r\n")
SDC = b"""# clocks
create_clock -name {clk} -period 20 -waveform {0 10 } [ get_ports { clk } ];
create_generated_clock -name half -divide_by 2 \\
    -source [get_ports {clk}] [get_ports {clk}]
set_input_delay -clock [get_clocks {clk}] 2.0 [get_ports {led[*]}]
set_false_path -to [get_ports {led[*]}]
""".replace(b"\n", b"\r\n")
ACE_PDC = ("# board file\n\n" + test_ace.PINS).encode()

# What the stubs add to the commands of the older tests: they run the constraint files and note what they say.
COMMON = r"""
proc exit n {error "EXIT:$n"}
proc run_constraints name {
    set fh [open $name r]
    fconfigure $fh -encoding iso8859-1
    set text [read $fh]
    close $fh
    uplevel #0 $text
}
proc get_ports args {
    set found {}
    foreach port {clk {led[0]} {led[1]}} {
        foreach want [lindex $args end] {
            if {[string match [string map {[ \\[ ] \\]} $want] $port]} {lappend found $port}
        }
    }
    return $found
}
proc get_clocks args {return [expr {[info exists ::clock] ? "clk" : ""}]}
proc create_clock args {set ::clock 1}
proc set_property args {
    if {[llength $args] == 2} {set props [lindex $args 0]} else {set props [lrange $args end-2 end-1]}
    if {[lindex $args 0] eq "-dict"} {set props [lindex $args 1]}
    dict for {key value} $props {foreach item [lindex $args end] {set ::props($item,$key) $value}}
}
foreach cmd {set_output_delay set_input_delay set_false_path set_clock_groups create_generated_clock
             set_iobank set_io reserve_pins set_placement} {proc $cmd args {}}
"""
VIVADO = r"""
rename get_property fixture_property
proc get_property {name item} {
    if {$name ni {PACKAGE_PIN IOSTANDARD}} {return [fixture_property $name $item]}
    if {[info exists ::props($item,$name)]} {return $::props($item,$name)}
}
proc read_xdc {name} {run_constraints $name}
"""
LIBERO = r"""
proc create_links {pdc_flag pdc sdc_flag sdc} {run_constraints $pdc; run_constraints $sdc}
"""
ACE = r"""
proc add_project_constraints name {run_constraints $name}
"""


def stub(tool, args):
    """Act as the vendor tool in the driver's work folder."""
    seen = Path(os.environ["STUB_SEEN"])
    if tool == "yosys":
        ports = {"clk": {"direction": "input", "bits": [2]}, "led": {"direction": "output", "bits": [3]}}
        Path("logic.vma").write_text("module top; endmodule\n")
        Path("mapped.json").write_text(json.dumps({"modules": {"top": {"ports": ports, "cells": {}}}}))
        return 0
    if tool == "vivado":
        assert args == ["-mode", "batch", "-nojournal", "-nolog", "-source", "build.tcl"]
        # The driver must not hand over the user's terminal, where a tool could wait for an answer.
        assert sys.stdin.read() == ""
        Path("payload").write_bytes(test_vivado.image())
        fixture, extra, names = test_vivado.FIXTURE, VIVADO, ["constraints.xdc"]
    elif tool == "libero":
        assert args == ["SCRIPT:build.tcl", "LOGFILE:tool.log"]
        Path("payload").write_bytes(bytes(24) + bytes([48]) + (2048).to_bytes(4, "little") + bytes(2019))
        fixture, extra, names = "set mode ok\n" + test_libero.FIXTURE, LIBERO, ["board.pdc", "clocks.sdc"]
    else:
        assert args == ["-batch", "-script_file", "build.tcl"]
        Path("payload").write_bytes(test_ace.IMAGE)
        fixture, extra, names = test_ace.FIXTURE, ACE, ["pins.pdc", "clock.sdc"]
    for name in names:
        (seen / name).write_bytes(Path(name).read_bytes())
    (seen / "folder").write_text(os.getcwd(), encoding="utf-8")
    import tkinter
    try:
        tkinter.Tcl().eval(fixture + COMMON + extra + Path("build.tcl").read_text(encoding="ascii"))
    except tkinter.TclError as exc:
        if str(exc) != "EXIT:0":
            print(exc)
            return 1
    return 0


@pytest.fixture
def odd(tmp_path):
    """A folder with every character that Tcl treats specially. It also holds the driver's temporary files."""
    folder = tmp_path / ODD
    (folder / "seen").mkdir(parents=True)
    (folder / "tmp").mkdir()
    return folder


def launcher(folder, tool):
    path = folder / (tool + (".cmd" if os.name == "nt" else ""))
    if os.name == "nt":
        path.write_text(f'@echo off\n"%STUB_PY%" -B "%STUB_FILE%" {tool} %*\nexit /b %errorlevel%\n')
    else:
        path.write_text(f'#!/bin/sh\nexec "$STUB_PY" -B "$STUB_FILE" {tool} "$@"\n')
        path.chmod(0o700)
    return str(path)


def drive(odd, tool, constraints):
    """Run the main() of a driver. Returns the finished process, the output folder and what the tool saw."""
    pytest.importorskip("tkinter")
    source = odd / f"top {ODD}.v"
    source.write_text("module top(input clk, output led); endmodule\n")
    args = [sys.executable, "-B", str(SCRIPTS / f"build_{tool}.py"), "--top", "top", "--source", str(source),
            "--out", str(odd / "out"), f"--{tool}", launcher(odd, tool)]
    args += {"vivado": ["--device", test_vivado.PART],
             "libero": ["--device", "MPF100T", "--package", "FCG484", "--speed=-1", "--range", "IND", "--voltage", "1.0"],
             "ace": ["--device", test_ace.PART, "--yosys", launcher(odd, "yosys")]}[tool]
    for kind, data in constraints.items():
        path = odd / f"board {ODD}.{kind}"
        path.write_bytes(data)
        args += [f"--{kind}", str(path)]
    temp = str(odd / "tmp")
    env = dict(os.environ, TMPDIR=temp, TEMP=temp, TMP=temp, FIXTURE_MODE="ok", STUB_PY=sys.executable,
               STUB_FILE=str(Path(__file__).resolve()), STUB_SEEN=str(odd / "seen"))
    run = subprocess.run(args, env=env, input="unread\n", capture_output=True, text=True, timeout=100)
    return run, odd / "out", odd / "seen"


CASES = {"vivado": ({"xdc": XDC}, {"constraints.xdc": XDC}, "design.bit"),
         "libero": ({"pdc": PDC, "sdc": SDC}, {"board.pdc": PDC, "clocks.sdc": SDC}, "design.dat"),
         "ace": ({"pdc": ACE_PDC, "sdc": SDC}, {"clock.sdc": SDC}, "design.jam")}


@pytest.mark.parametrize("tool", CASES)
def test_ordinary_constraints_reach_the_tool_unchanged(odd, tool):
    given, staged, image = CASES[tool]
    run, out, seen = drive(odd, tool, given)
    log = "".join(f.read_text(errors="replace") for f in out.glob("*.log"))
    assert run.returncode == 0, run.stderr + log
    assert (out / image).stat().st_size > 1024
    for name, data in staged.items():
        assert (seen / name).read_bytes() == data
    # The tool worked below the odd folder, and nothing of its name or of the files' names is in the script.
    assert ODD in (seen / "folder").read_text(encoding="utf-8")
    assert "exit 7" not in (out / "build.tcl").read_text()


@pytest.mark.parametrize("tool, kind, old, new, message", [
    ("vivado", "xdc", b"create_clock", b"# create_clock", "Supply a clock constraint"),
    ("vivado", "xdc", b"set_property PACKAGE_PIN F23", b"# ", "Set an explicit PACKAGE_PIN and IOSTANDARD for led[0]"),
    ("vivado", "xdc", b"G23", b"F23", "Duplicate PACKAGE_PIN F23"),
    ("vivado", "xdc", XDC, b"", "Supply nonempty XDC constraints"),
    ("libero", "sdc", b"create_clock", b"# create_clock", "Supply a primary create_clock"),
    ("libero", "pdc", b"B2", b"A1", "Duplicate PDC port or package pin"),
    ("libero", "pdc", b"-pin_name A1", b"", "Expected explicit port, fixed pin and I/O standard"),
    ("ace", "sdc", b"create_clock", b"# create_clock", "Provide a trusted SDC with create_clock"),
    ("ace", "pdc", b"{b:B2}", b"{b:A1}", "Unsupported or duplicate PDC assignment"),
    ("ace", "pdc", b"set_property", b"# set_property", "Specify a fixed ball and IOSTANDARD for every port bit"),
])
def test_missing_pins_and_clocks_are_refused(odd, tool, kind, old, new, message):
    given = dict(CASES[tool][0])
    assert old in given[kind]
    given[kind] = given[kind].replace(old, new)
    run, out, _ = drive(odd, tool, given)
    log = "".join(f.read_text(errors="replace") for f in out.glob("*.log"))
    assert run.returncode == 1
    assert message in run.stderr + log
    assert not (out / CASES[tool][2]).exists()


@pytest.mark.parametrize("tool, name, files", [
    ("vivado", "Vivado", "an XDC file"), ("libero", "Libero", "PDC and SDC files"), ("ace", "ACE", "PDC and SDC files")])
def test_help_and_readme_say_that_constraints_are_commands(tool, name, files):
    sentence = f"Use only HDL and constraints you trust, because {name} runs the Tcl commands in {files}."
    run = subprocess.run([sys.executable, "-B", str(SCRIPTS / f"build_{tool}.py"), "--help"],
                         capture_output=True, text=True, timeout=100)
    assert sentence in " ".join(run.stdout.split())
    assert sentence in (ROOT / f"results/{tool}/README.md").read_text(encoding="utf-8")


def fitter(command, *, cwd, **_):
    """Zig-LC4k: read the netlist, write a JEDEC file and describe it on stderr."""
    key, *rows = (cwd / "netlist").read_text().splitlines()
    text = []
    for row in rows:
        label, clock, driven, inverted, terms, *words = row.split()
        line = ["pad", label, clock, "output_only" if driven == "1" else "input_only",
                "negative" if inverted == "1" else "positive"]
        for _ in range(int(terms)):
            count = int(words.pop(0))
            line += ["[", *words[:count], "]"]
            del words[:count]
        text.append(" ".join(line))
    body = f"\x02{key} *\nQP100*\nQF74000*\nG0*\nF0*\nL0\n{'0' * 74000}\n*\nC0000*\n\x03".encode()
    (cwd / "image.jed").write_bytes(body + b"%04X" % (sum(body) & 65535))
    return subprocess.CompletedProcess(command, 0, b"", "\n".join(text).encode())


def test_ispmach_enable_with_56_loads_meets_150_mhz(tmp_path, monkeypatch, capsys):
    """One register enables 56 others. The LC4128 has 8 logic blocks, so block loading adds at most 7 x 0.05 ns."""
    pads = {str(n): "io" for n in range(1, 61)} | {"89": "clk"}
    (tmp_path / "pads.json").write_text(json.dumps({"LC4128x_TQFP100": {"fuses": 74000, "pads": pads}}))
    names = ["d", "en"] + [f"q[{i}]" for i in range(56)]
    (tmp_path / "top.pcf").write_text("set_io clk 89\n" + "".join(f"set_io {n} {i}\n" for i, n in enumerate(names, 1)))
    # reg run; always @(posedge clk) begin run <= en; if (run) q <= {q[54:0], d}; end
    clk, d, en, run, q, nxt = 2, 3, 4, 5, range(100, 156), range(200, 256)
    cells = {"run": {"type": "$_DFF_P_", "connections": {"C": [clk], "D": [en], "Q": [run]}}}
    for i in range(56):
        cells[f"q{i}"] = {"type": "$_DFF_P_", "connections": {"C": [clk], "D": [nxt[i]], "Q": [q[i]]}}
        cells[f"m{i}"] = {"type": "$_MUX_", "connections": {"A": [q[i]], "B": [q[i - 1] if i else d],
                                                            "S": [run], "Y": [nxt[i]]}}
    ports = {n: {"direction": "input", "bits": [b]} for n, b in (("clk", clk), ("d", d), ("en", en))}
    ports["q"] = {"direction": "output", "bits": list(q)}

    def synthesize(args):
        args.out.mkdir()
        return {"ports": ports, "cells": cells}

    monkeypatch.setattr(open_gal, "synthesize", synthesize)
    monkeypatch.setattr(subprocess, "run", fitter)
    monkeypatch.setattr(sys, "argv", [
        "open_lc4k.py", "--device", "LC4128V-75T100C", "--top", "top", "--source", "top.v", "--mhz", "150",
        "--pcf", str(tmp_path / "top.pcf"), "--out", str(tmp_path / "out"), "--toolchain", str(tmp_path)])
    runpy.run_path(str(SCRIPTS / "open_lc4k.py"), run_name="__main__")
    assert (tmp_path / "out/design.jed").is_file()
    report = json.loads(capsys.readouterr().out)
    assert report["registers"] == 57 and report["estimated_mhz"] == 158.73
    assert "BLA 0.35 " in json.dumps(report["timing"]["critical_path"])


if __name__ == "__main__":
    sys.exit(stub(sys.argv[1], sys.argv[2:]))
