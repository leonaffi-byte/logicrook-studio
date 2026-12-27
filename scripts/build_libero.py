#!/usr/bin/env python3
"""Build an unverified fabric DAT with installed Libero SoC.

Use only HDL and constraints you trust, because Libero runs the Tcl commands in PDC and SDC files.
"""
import argparse
import csv
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

CATALOG = Path(__file__).resolve().parents[1] / "lib/synth_other.tsv"
RANGES = ("COM", "IND", "MIL", "EXT", "TGrade1", "TGrade2")
VOLTAGES = ("1.0", "1.05", "1.2")
SPEEDS = ("STD", "-1")


def family_for(die):
    with CATALOG.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            if row["yfam"] not in {"sf2", "polarfire"}:
                continue
            if die == row["device"] or (die != "-" and die in row["aliases"].split(",")):
                if row["yfam"] == "sf2":
                    return "SmartFusion 2" if die.startswith("M2S") else "IGLOO 2"
                return "PolarFireSoC" if "SoC" in row["family"] else "PolarFire"
    raise ValueError("Use an exact SmartFusion2, IGLOO2 or PolarFire die in synth_other.tsv")


def pins(text, polar):
    """Compare simple fixed set_io assignments, including Libero's post-route export."""
    sites = {}
    assigned = set()
    for line in re.sub(r"\\[ \t]*\r?\n", " ", text).splitlines():
        line = line.strip()
        if not re.match(r"set_io\b", line, re.I):
            continue
        tokens = re.findall(r'\{[^{}]*\}|"[^"]*"|[^\s;]+', line.split("#")[0])
        words = [item.strip('{}"') for item in tokens[1:]]
        options = {}
        if not polar and words:
            options["-port_name"] = words.pop(0)
        if len(words) % 2:
            raise ValueError(f"Unsupported set_io syntax: {line}")
        for key, value in zip(words[::2], words[1::2]):
            if not key.startswith("-") or key.lower() in options:
                raise ValueError(f"Invalid or duplicate option: {key}")
            options[key.lower()] = value
        name = options.get("-port_name", "")
        pin = options.get("-pin_name" if polar else "-pinname", "").upper()
        io = options.get("-io_std" if polar else "-iostd", "").upper()
        if (not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(?:\[[0-9]+\])?", name)
                or not re.fullmatch(r"[A-Z]*[0-9]+", pin) or io in ("", "DEFAULT")
                or options.get("-fixed", "").lower() not in {"yes", "true", "1", "on"}):
            raise ValueError(f"Expected explicit port, fixed pin and I/O standard: {line}")
        if name in sites or pin in assigned:
            raise ValueError("Duplicate PDC port or package pin")
        sites[name] = (pin, io)
        assigned.add(pin)
    if not sites:
        raise ValueError("No fixed set_io assignments")
    return sites


FLOW = r"""
    set work [pwd]
    set pdc [file join $work board.pdc]
    set sdc [file join $work clocks.sdc]
    set dest [file join $work exported]
    file mkdir $dest
    new_project -name logic -location [file join $work logic] -family $family \
        -die $die -package $pkg -speed $speed -die_voltage $voltage -part_range $range \
        -hdl $hdl -use_enhanced_constraint_flow 1
    project_settings -abort_flow_on_pdc_errors 1 -abort_flow_on_sdc_errors 1
    foreach source $sources {
        import_files -hdl_source [file join $work $source] -library work
    }
    create_links -io_pdc $pdc -sdc $sdc
    build_design_hierarchy
    set root [format {%s::work} $top]
    set_root -module $root
    organize_tool_files -tool SYNTHESIZE -file $sdc -module $root -input_type constraint
    organize_tool_files -tool PLACEROUTE -file $sdc -file $pdc -module $root -input_type constraint
    organize_tool_files -tool VERIFYTIMING -file $sdc -module $root -input_type constraint
    set states [open [file join $work states.txt] w]
    foreach tool {SYNTHESIZE PLACEROUTE VERIFYTIMING GENERATEPROGRAMMINGDATA GENERATEPROGRAMMINGFILE} {
        set rc [run_tool -name $tool]
        if {$rc ne "" && $rc ne "0"} {error "Libero $tool returned $rc"}
        set state [string trim [get_tool_state -name $tool]]
        puts $states "$tool: $state"
        flush $states
        if {$state ni {"Tool successfully run" "Tool executed" "Timing constraints have been met"
                       "Tool successfully run/Timing constraints have been met"}} {
            error "Libero $tool did not succeed: $state"
        }
        if {$tool eq "VERIFYTIMING"} {
            export_io_pdc -file [file join $work routed.pdc]
            export_pin_reports -export_dir $dest -pin_report_by_name 1 -io_report 1
        }
        if {$tool eq "GENERATEPROGRAMMINGDATA" && [string match PolarFire* $family]} {
            generate_design_initialization_data
        }
    }
    close $states
    export_bitstream_file -file_name $top -export_dir $dest -format DAT \
        -trusted_facility_file 1 -trusted_facility_file_components FABRIC
    close_project -save 1
    set stamp [open [file join $work complete.txt] w]
    puts $stamp "$die $pkg $speed $range $voltage"
    close $stamp
} message]} {
    puts stderr "Libero build failed: $message"
    exit 1
}
exit 0
"""


def check_dat(image):
    # SPI-DirectC guide, table 4-1. Check the header and image lengths only.
    with image.open("rb") as stream:
        header = stream.read(37)
    size = image.stat().st_size
    if (len(header) != 37 or not 37 <= header[24] < size or size < 1024
            or size not in {int.from_bytes(header[25:29], order) for order in ("little", "big")}):
        raise ValueError("Malformed or incomplete Libero DAT")


def build(args):
    die = args.device
    family = family_for(die)
    polar = family.startswith("PolarFire")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args.top):
        raise ValueError("Use a simple HDL identifier for --top")
    if not re.fullmatch(r"(?:[A-Z]+[0-9]+|[0-9]+[ _][A-Z]+)", args.package):
        raise ValueError("Use an exact Libero package name")
    if args.range not in RANGES or args.speed not in SPEEDS:
        raise ValueError("Invalid part range or speed")
    if args.voltage not in (("1.0", "1.05") if polar else ("1.2",)):
        raise ValueError("Select 1.0 or 1.05 for PolarFire, 1.2 for SmartFusion2 or IGLOO2")
    exe = shutil.which(args.libero)
    if not exe:
        raise ValueError("Install Libero SoC and provide --libero")
    out = args.out
    with tempfile.TemporaryDirectory(prefix="logicrook-libero-") as tmp:
        work = Path(tmp)
        names = []
        for i, source in enumerate(args.source):
            ext = source.suffix.lower()
            if ext not in {".v", ".sv", ".vhd", ".vhdl"}:
                raise ValueError(f"Unsupported HDL file: {source}")
            names.append(f"src{i}{ext}")
            shutil.copyfile(source, work / names[-1])
        shutil.copyfile(args.pdc, work / "board.pdc")
        shutil.copyfile(args.sdc, work / "clocks.sdc")
        expected = pins((work / "board.pdc").read_text(encoding="utf-8-sig"), polar)
        if not re.search(r"(?m)^\s*create_clock\s", (work / "clocks.sdc").read_text(encoding="utf-8-sig")):
            raise ValueError("Supply a primary create_clock constraint in the SDC")
        config = dict(family=family, die=die, pkg=args.package, speed=args.speed,
                      range=args.range, voltage=args.voltage, top=args.top,
                      hdl="VHDL" if all(n.endswith((".vhd", ".vhdl")) for n in names) else "VERILOG",
                      sources=" ".join(names))
        script = "if {[catch {\n" + "".join(f"    set {k} {{{v}}}\n" for k, v in config.items()) + FLOW
        (work / "build.tcl").write_text(script, encoding="ascii")
        out.mkdir(parents=True, exist_ok=False)
        shutil.copyfile(work / "build.tcl", out / "build.tcl")
        with (out / "libero.log").open("xb") as log:
            result = subprocess.run([Path(exe).resolve(), "SCRIPT:build.tcl", "LOGFILE:tool.log"],
                                    cwd=work, stdout=log, stderr=subprocess.STDOUT)
        for name in ("states.txt", "routed.pdc", "tool.log"):
            if (work / name).is_file():
                shutil.copyfile(work / name, out / name)
        exports = work / "exported"
        for folder in (exports, work / "logic/designer"):
            for item in folder.rglob("*"):
                if item.is_file() and item.suffix.lower() in {".rpt", ".xml", ".txt", ".csv"}:
                    dest = out / "reports" / item.relative_to(work)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(item, dest)
        stamp = work / "complete.txt"
        if result.returncode or not stamp.is_file():
            raise ValueError(f"Libero did not finish. See logs in {out}")
        if stamp.read_text().strip() != f"{die} {args.package} {args.speed} {args.range} {args.voltage}":
            raise ValueError("Wrong Libero target in completion record")
        if pins((work / "routed.pdc").read_text(encoding="utf-8-sig"), polar) != expected:
            raise ValueError("Routed pin assignments differ from the supplied PDC")
        files = [p for p in exports.iterdir() if p.is_file() and p.suffix.lower() == ".dat"]
        if len(files) != 1 or not files[0].stem.lower().startswith(args.top.lower()):
            raise ValueError("Expected exactly one fresh DAT for the selected top")
        check_dat(files[0])
        with tempfile.TemporaryDirectory(dir=out) as staging:
            pending = Path(staging) / "image.tmp"
            shutil.copyfile(files[0], pending)
            pending.rename(out / "design.dat")
    print(f"Unverified Libero fabric DAT for {die}: {out / 'design.dat'}. Review constraints and reports.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("device", "package"):
        parser.add_argument("--" + name, type=str.upper, required=True)
    parser.add_argument("--speed", choices=SPEEDS, required=True)
    parser.add_argument("--voltage", choices=VOLTAGES, required=True)
    parser.add_argument("--range", choices=RANGES, required=True)
    parser.add_argument("--top", required=True)
    parser.add_argument("--source", type=Path, action="append", required=True,
                        help="standalone .v, .sv, .vhd or .vhdl, repeat in compilation order")
    parser.add_argument("--pdc", type=Path, required=True, help="trusted fixed I/O constraints")
    parser.add_argument("--sdc", type=Path, required=True, help="trusted timing constraints")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    parser.add_argument("--libero", default="libero", help="installed Libero SoC launcher")
    try:
        build(parser.parse_args())
    except (OSError, ValueError) as exc:
        sys.exit(f"Libero build failed: {exc}")


if __name__ == "__main__":
    main()
