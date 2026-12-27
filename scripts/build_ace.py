#!/usr/bin/env python3
"""Experimental Speedster22i implementation with Yosys and a separate ACE install.

Use only HDL and constraints you trust, because ACE runs the Tcl commands in PDC and SDC files.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

# ACE User Guide for Speedster22i, UG001, sections on project, flow and
# bitstream Tcl commands. Use a new project and never run the download step.
FLOW = r"""
set requested @PART@
set top @TOP@
set folder [pwd]
set idx [lsearch -exact -nocase [get_part_names] $requested]
if {$idx < 0} {error "This ACE installation does not provide $requested"}
set part [lindex [get_part_names] $idx]
create_project [file join $folder design.acxprj] -impl impl_1
set_impl_option partname $part
add_project_netlist [file join $folder logic.vma]
add_project_constraints [file join $folder pins.pdc]
add_project_constraints [file join $folder clock.sdc]
disable_flow_step fpga_download
enable_flow_step final_drc_checks
enable_flow_step report_timing_final
run -stop_at_step report_timing_final
if {![string equal -nocase $part [get_current_partname]]} {error "Wrong device loaded"}
if {$top ne [get_current_design]} {error "Wrong top loaded"}
report_pins -csv -outputfile [file join $folder design_pins.csv]
report_placement -text -outputfile [file join $folder placement.txt]
write_bitstream -outputfile [file join $folder design.jam]
set done [open [file join $folder finished] w]
puts $done [get_current_partname]
close $done
"""


def model(part):
    # AC22iHD1000-F53C3 is documented in UG034. Do not infer availability
    # from the prefix. The exact part must appear in get_part_names.
    match = re.fullmatch(r"AC22I(HD680|HD1000|HD1500)-[A-Z]+[0-9]+[A-Z][0-9][A-Z0-9]*", part.upper())
    if not match:
        raise ValueError("Give the full ACE part including package and grade, e.g. AC22iHD1000-F53C3")
    return match[1]


def constraints(text, ports):
    """Require a fixed ball and explicit standard on every mapped port bit."""
    names = set()
    for name, port in ports.items():
        if port["direction"] not in ("input", "output"):
            raise ValueError("Bidirectional ports are unsupported")
        width = len(port["bits"])
        offset = port.get("offset", 0)
        if width == 1 and offset == 0:
            names.add(name)
        else:
            names.update(f"{name}[{offset + i}]" for i in range(width))
    placements, standards = {}, {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        pin = re.fullmatch(r"set_placement\s+\{p:([^{}]+)\}\s+\{b:([A-Za-z]+\d+)\}\s+-fixed", line)
        io = re.fullmatch(r'set_property\s+IOSTANDARD\s+\{"([A-Za-z0-9_.-]+)"\}\s+\{p:([^{}]+)\}', line)
        if pin and pin[1] not in placements and pin[2].upper() not in placements.values():
            placements[pin[1]] = pin[2].upper()
        elif io and io[2] not in standards:
            standards[io[2]] = io[1]
        else:
            raise ValueError(f"Unsupported or duplicate PDC assignment: {line}")
    if not names or names != placements.keys() or names != standards.keys():
        raise ValueError("Specify a fixed ball and IOSTANDARD for every port bit")
    return placements


def invoke(executable, args, work, log):
    tool = shutil.which(executable)
    if not tool:
        raise ValueError(f"Cannot find {executable}")
    with log.open("xb") as stream:
        result = subprocess.run([Path(tool).resolve(), *args], cwd=work, stdout=stream,
                                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    if result.returncode:
        raise ValueError(f"Tool exited with {result.returncode}. See {log}")


def publish(work, out, device, pins):
    if (work / "finished").read_text().strip().upper() != device.upper():
        raise ValueError("Missing ACE completion or wrong target")
    report = (work / "design_pins.csv").read_text(errors="replace").upper()
    for name, ball in pins.items():
        port = re.compile(rf"(?<![\w$]){re.escape(name.upper())}(?![\w$\[])")
        if not any(port.search(line) and re.search(rf"\b{ball}\b", line) for line in report.splitlines()):
            raise ValueError(f"ACE pin report does not confirm {name} on {ball}")
    for name in ("design_pins.csv", "placement.txt", "build.tcl", "logic.vma"):
        src = work / name
        if not src.is_file() or not src.stat().st_size:
            raise ValueError(f"Missing ACE result {name}")
        shutil.copyfile(src, out / name)
    for i, report in enumerate(sorted(work.rglob("*.rpt"))):
        if report.is_file() and not report.is_symlink():
            shutil.copyfile(report, out / f"{i}_{report.name}")
    image = (work / "design.jam").read_bytes()
    if (len(image) < 1024 or not re.search(rb"\bACTION\s+PROGRAM\b", image, re.I)
            or not re.search(rb"\bCRC\s+[0-9A-F]{4}\s*;\s*$", image, re.I)):
        raise ValueError("Missing STAPL PROGRAM action or CRC trailer")
    staged = out / "pending"
    staged.write_bytes(image)
    staged.rename(out / "design.jam")


def build(args):
    model(args.device)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args.top):
        raise ValueError("Expected a plain top module name")
    if not re.search(r"(?m)^\s*create_clock\s", args.sdc.read_text(encoding="utf-8-sig")):
        raise ValueError("Provide a trusted SDC with create_clock")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="logicrook-ace-") as tmp:
        work = Path(tmp)
        reads = []
        for i, path in enumerate(args.source):
            ext = path.suffix.lower()
            if ext not in (".v", ".sv"):
                raise ValueError("Use standalone .v or .sv sources")
            name = f"src{i}{ext}"
            shutil.copyfile(path, work / name)
            reads.append(("read_verilog -sv " if ext == ".sv" else "read_verilog ") + name)
        commands = reads + [f"synth_achronix -top {args.top} -vout logic.vma",
                            "check -assert", "write_json mapped.json"]
        invoke(args.yosys, ["-p", "; ".join(commands)], work, out / "yosys.log")
        data = json.loads((work / "mapped.json").read_text())["modules"][args.top]
        unexpected = {cell["type"] for cell in data["cells"].values()} - {"PADIN", "PADOUT", "LUT4", "DFF"}
        if unexpected:
            raise ValueError(f"Unexpected primitives {sorted(unexpected)}")
        pdc = args.pdc.read_text(encoding="utf-8-sig")
        pins = constraints(pdc, data["ports"])
        (work / "pins.pdc").write_text(pdc, encoding="utf-8")
        shutil.copyfile(args.sdc, work / "clock.sdc")
        script = FLOW.replace("@PART@", args.device).replace("@TOP@", args.top)
        (work / "build.tcl").write_text(script, encoding="ascii")
        invoke(args.ace, ["-batch", "-script_file", "build.tcl"], work, out / "ace.log")
        publish(work, out, args.device, pins)
    print(f"Unverified ACE STAPL for {args.device}. Review constraints, timing and reports.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True)
    parser.add_argument("--top", required=True)
    parser.add_argument("--source", action="append", type=Path, required=True)
    for name in ("pdc", "sdc", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--ace", default=os.environ.get("FPGAFLOW_ACE", "ace"))
    parser.add_argument("--yosys", default="fpgaflow-synth" if shutil.which("fpgaflow-synth") else "yosys")
    try:
        build(parser.parse_args())
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"Speedster22i build failed: {exc}\n")


if __name__ == "__main__":
    main()
