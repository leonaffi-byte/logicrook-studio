#!/usr/bin/env python3
"""Build an unverified Xilinx .bit with a separately installed Vivado.

Use only HDL and constraints you trust, because Vivado runs the Tcl commands in an XDC file.
"""
import argparse
import csv
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

CATALOG = Path(__file__).resolve().parents[1] / "lib/synth_xilinx.tsv"
READERS = {".v": "read_verilog", ".sv": "read_verilog -sv",
           ".vhd": "read_vhdl -vhdl2008", ".vhdl": "read_vhdl -vhdl2008"}
REPORTS = ("io.rpt", "utilization.rpt", "routing.rpt", "timing.rpt", "drc.rpt")


def target_for(part):
    """Check the model boundary. Vivado must confirm the exact part, too."""
    if re.fullmatch(r"xc[a-z0-9-]+", part):
        with CATALOG.open(encoding="ascii", newline="") as stream:
            for row in csv.DictReader(stream, delimiter="\t"):
                if row["yfam"] not in {"xc7", "xcu", "xcup"}:
                    continue
                base = row["device"].lower()
                sep = "" if row["yfam"] == "xc7" else "-"
                match = re.fullmatch(re.escape(base + sep) + r"([a-z]{2,6}[0-9]{2,5})-[1-9][a-z0-9]*(?:-[a-z0-9]+)*", part)
                if match:
                    return base, match[1]
    raise ValueError("Provide a full Vivado part name for a Virtex-7, UltraScale or UltraScale+ model in synth_xilinx.tsv")


# Only generated filenames and validated HDL/part identifiers enter the Tcl.
# Constraints are trusted Vivado input, staged verbatim without Tcl rewriting. Without -unmanaged,
# read_xdc itself accepts only the XDC commands and the set, list and expr of Tcl.
FLOW = r"""
    set parts [get_parts -regexp -nocase -quiet [format {^%s$} $requested]]
    if {[llength $parts] != 1 ||
        ![string equal -nocase [get_property NAME $parts] $requested] ||
        ![string equal -nocase [get_property DEVICE $parts] $model] ||
        ![string equal -nocase [get_property PACKAGE $parts] $pkg]} {
        error "Vivado did not resolve the requested part $requested on $model in $pkg"
    }
    set part [get_property NAME $parts]
    @READERS@
    read_xdc constraints.xdc
    synth_design -part $part -top $top
    if {![string equal -nocase [get_property PART [current_design]] $requested]} {
        error "Synthesized part differs from $requested"
    }
    # Check before placement, when Vivado cannot have auto-assigned sites.
    set ports [get_ports -quiet *]
    if {![llength $ports]} {error "No external ports"}
    foreach port $ports {
        set pin [get_property PACKAGE_PIN $port]
        set io [get_property IOSTANDARD $port]
        if {$pin eq "" || $io eq "" || [string equal -nocase $io DEFAULT]} {
            error "Set an explicit PACKAGE_PIN and IOSTANDARD for $port"
        }
        if {[info exists used($pin)]} {error "Duplicate PACKAGE_PIN $pin"}
        set used($pin) $port
    }
    if {![llength [get_clocks -quiet *]]} {error "Supply a clock constraint in the XDC"}
    opt_design
    place_design
    route_design
    report_io -file io.rpt
    report_utilization -file utilization.rpt
    report_route_status -file routing.rpt
    report_timing_summary -delay_type min_max -report_unconstrained -file timing.rpt
    report_drc -ruledeck bitstream_checks -file drc.rpt
    if {![report_route_status -boolean_check ROUTED_FULLY] ||
         [report_route_status -boolean_check ERRORS_IN_ROUTES]} {
        error "Incomplete routing or routing errors"
    }
    foreach violation [get_drc_violations -quiet] {
        if {[get_property SEVERITY $violation] in {Error {Critical Warning}}} {
            error "Blocking DRC violation: $violation"
        }
    }
    foreach check {-setup -hold} {
        set paths [get_timing_paths $check -max_paths 1]
        if {![llength $paths]} {error "No constrained $check path"}
        set slack [get_property SLACK [lindex $paths 0]]
        if {![string is double -strict $slack] || !($slack >= 0 && $slack < Inf)} {
            error "Missing or failing $check timing: $slack"
        }
    }
    write_bitstream design.bit
    set stamp [open complete.txt w]
    puts $stamp [string tolower $part]
    close $stamp
} message]} {
    puts stderr "Vivado implementation failed: $message"
    exit 1
}
exit 0
"""


def check_image(path, part, base, package):
    """Check a standard Xilinx .bit container, its target field and its sync word."""
    with path.open("rb") as stream:
        def read(n):
            data = stream.read(n)
            if len(data) != n:
                raise ValueError("Truncated .bit header")
            return data

        if read(13) != b"\x00\x09" + b"\x0f\xf0" * 4 + b"\x00\x00\x01":
            raise ValueError("Bad .bit magic")
        for key in (b"a", b"b", b"c", b"d"):
            if read(1) != key:
                raise ValueError("Bad .bit header field")
            field = read(int.from_bytes(read(2), "big"))
            if not field.endswith(b"\0") or len(field) < 2:
                raise ValueError("Empty or malformed .bit field")
            if key == b"b":
                # Vivado can omit the xc prefix, separator and speed grade here.
                name = field[:-1].decode("ascii").lower().removeprefix("xc").replace("-", "")
                if name not in {base[2:] + package, part[2:].replace("-", "")}:
                    raise ValueError("Unexpected device or package in .bit header")
        if read(1) != b"e":
            raise ValueError("Missing .bit payload")
        size = int.from_bytes(read(4), "big")
        if size < 1024 or size % 4 or size != path.stat().st_size - stream.tell():
            raise ValueError("Invalid .bit payload length")
        if b"\xaa\x99\x55\x66" not in stream.read(4096):
            raise ValueError("Missing .bit synchronization word")


def build(args):
    part = args.device.lower()
    base, package = target_for(part)
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", args.top):
        raise ValueError("Use a simple HDL identifier for --top")
    exe = shutil.which(args.vivado)
    if not exe:
        raise ValueError("Install Vivado with the required device support and supply --vivado")
    out = args.out
    with tempfile.TemporaryDirectory(prefix="logicrook-vivado-") as tmp:
        work = Path(tmp)
        readers = []
        for i, path in enumerate(args.source):
            ext = path.suffix.lower()
            if ext not in READERS:
                raise ValueError(f"Unsupported source extension for {path}")
            name = f"input{i}{ext}"
            shutil.copyfile(path, work / name)
            readers.append(f"{READERS[ext]} {name}")
        shutil.copyfile(args.xdc, work / "constraints.xdc")
        if not (work / "constraints.xdc").stat().st_size:
            raise ValueError("Supply nonempty XDC constraints")
        preamble = ("if {[catch {\n"
                    f"    set requested {part}\n    set model {base}\n"
                    f"    set pkg {package}\n    set top {args.top}\n")
        script = preamble + FLOW.replace("@READERS@", "\n    ".join(readers))
        (work / "build.tcl").write_text(script, encoding="ascii")
        out.mkdir(parents=True, exist_ok=False)
        shutil.copyfile(work / "build.tcl", out / "build.tcl")
        with (out / "vivado.log").open("xb") as log:
            result = subprocess.run([Path(exe).resolve(), "-mode", "batch", "-nojournal",
                                     "-nolog", "-source", "build.tcl"], cwd=work,
                                    stdout=log, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL)
        for name in REPORTS:
            if (work / name).is_file():
                shutil.copyfile(work / name, out / name)
        if result.returncode or not (work / "complete.txt").is_file():
            raise ValueError(f"Vivado did not finish. See {out / 'vivado.log'}")
        if (work / "complete.txt").read_text(encoding="ascii").strip() != part:
            raise ValueError("Vivado completed for the wrong part")
        if not all((out / name).is_file() and (out / name).stat().st_size for name in REPORTS):
            raise ValueError("Missing or empty Vivado report")
        image = work / "design.bit"
        check_image(image, part, base, package)
        # Publish a complete file even if the output is on a different drive.
        with tempfile.TemporaryDirectory(dir=out) as staging:
            pending = Path(staging) / "image.tmp"
            shutil.copyfile(image, pending)
            pending.rename(out / "design.bit")
    print(f"Unverified Vivado bitstream for {part}: {out / 'design.bit'}. Review all reports and board wiring.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True, help="exact Vivado part, including package and speed")
    parser.add_argument("--top", required=True)
    parser.add_argument("--source", required=True, type=Path, action="append",
                        help="standalone .v, .sv, .vhd or .vhdl, repeat in compilation order")
    parser.add_argument("--xdc", required=True, type=Path,
                        help="trusted Vivado XDC with pin, I/O standard and timing constraints")
    parser.add_argument("--out", required=True, type=Path, help="new output directory")
    parser.add_argument("--vivado", default="vivado", help="installed Vivado launcher")
    try:
        build(parser.parse_args())
    except (OSError, ValueError) as exc:
        sys.exit(f"Vivado build failed: {exc}")


if __name__ == "__main__":
    main()
