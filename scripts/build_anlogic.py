#!/usr/bin/env python3
"""Experimental Tang Dynasty batch build of a Verilog design for an exact Eagle 4 part."""
import argparse
import csv
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from xml.etree import ElementTree

CATALOG = Path(__file__).resolve().parents[1] / "lib/synth_other.tsv"
IDENT = r"[A-Za-z_][A-Za-z_0-9]*"
PIN = re.compile(
    rf"set_pin_assignment\s+\{{\s*({IDENT}(?:\[(?:0|[1-9]\d*)\])?)\s*\}}\s+"
    r"\{\s*LOCATION\s*=\s*([A-Z]*[1-9][0-9]*)\s*;\s*"
    r"IOSTANDARD\s*=\s*(LVCMOS(?:33|25|18|15|12))\s*;\s*\}")
CLOCK = re.compile(
    rf"create_clock\s+-name\s+({IDENT})\s+-period\s+([0-9]+(?:\.[0-9]+)?)"
    rf"\s+\[get_ports\s+(?:\{{\s*({IDENT})\s*\}}|({IDENT}))\]")


def target(part, project=None):
    with CATALOG.open(encoding="utf-8", newline="") as stream:
        models = {alias: row["device"] for row in csv.DictReader(stream, delimiter="\t")
                  if row["yfam"] == "anlogic" for alias in row["aliases"].split(",")}
    if part not in models:
        raise ValueError("Select an exact Eagle 4 package alias from lib/synth_other.tsv")
    if project is None:
        if part == "EG4S20BG256":
            return "eagle_s20.db", "BG256"
        raise ValueError(f"{part} requires --project and a matching exported TD flow Tcl file")

    # Read only a matching project and the two literal mapping lines. Never
    # run the exported Tcl or open the user's project inside TD.
    if project.suffix.lower() != ".al":
        raise ValueError("Expected a Tang Dynasty .al project")
    xml = project.read_text(encoding="utf-8-sig")
    if "<!DOCTYPE" in xml:
        raise ValueError("Unexpected DTD in project")
    root = ElementTree.fromstring(xml.replace("UsedInP&R", "UsedInP&amp;R"))
    hardware = root.findall("HardWare")
    if (len(hardware) != 1 or len(hardware[0].findall("Family")) != 1
            or hardware[0].findtext("Family", "").strip() != "EG4"
            or len(hardware[0].findall("Device")) != 1
            or hardware[0].findtext("Device", "").strip() != part):
        raise ValueError("Project must target exactly the requested EG4 part")
    lines = project.with_suffix(".tcl").read_text(encoding="utf-8-sig").splitlines()
    imports = [s.strip() for s in lines if s.lstrip().startswith("import_device")]
    opens = [s.strip() for s in lines if s.lstrip().startswith("open_project")]
    if len(imports) != 1 or len(opens) != 1:
        raise ValueError("Expected one import_device and one open_project in the TD export")
    opened = opens[0].split(maxsplit=1)
    if opened[0] != "open_project" or len(opened) != 2:
        raise ValueError("Invalid open_project line in TD export")
    path = Path(opened[1].strip('"{}').replace("\\", "/"))
    if (project.parent / path).resolve() != project.resolve():
        raise ValueError("TD export refers to a different project")
    match = re.fullmatch(r'import_device\s+([A-Za-z][A-Za-z0-9_]*\.db)\s+-package\s+([A-Z0-9]+)', imports[0])
    if not match or match[2] not in (part, part[len(models[part]):]):
        raise ValueError("TD export does not specify a literal database and matching package")
    return match.groups()


def directives(text, pattern, kind):
    for number, line in enumerate(text.splitlines(), 1):
        line = line.partition("#")[0].strip()
        if line:
            match = pattern.fullmatch(line)
            if not match:
                raise ValueError(f"Unsupported {kind} line {number}")
            yield match.groups()


def constraints(ports, adc, sdc):
    clocks = list(directives(sdc, CLOCK, "SDC"))
    if len(clocks) != 1:
        raise ValueError("Provide one create_clock constraint")
    name, period, enclosed, plain = clocks[0]
    clock = enclosed or plain
    port = ports.get(clock, {})
    if (port.get("direction") != "input" or len(port.get("bits", [])) != 1
            or not 0 < float(period) < float("inf")):
        raise ValueError("Expected a scalar input clock and a positive period")
    expected = set()
    for key, port in ports.items():
        offset, width = port.get("offset", 0), len(port["bits"])
        if width == 1 and offset == 0:
            expected.add(key)
        else:
            expected.update(f"{key}[{n}]" for n in range(offset, offset + width))
    sites, assigned, lines = set(), set(), []
    for signal, site, io in directives(adc, PIN, "ADC"):
        if signal in assigned or site in sites:
            raise ValueError(f"Duplicate assignment for {signal} or {site}")
        sites.add(site)
        assigned.add(signal)
        lines.append(f"set_pin_assignment {{{signal}}} {{ LOCATION = {site}; IOSTANDARD = {io}; }}")
    if expected != assigned:
        raise ValueError(f"ADC port mismatch. Missing {sorted(expected-assigned)}, extra {sorted(assigned-expected)}")
    return "\n".join(lines) + "\n", f"create_clock -name {name} -period {period} [get_ports {{{clock}}}]\n"


def flow(database, package, top):
    return f"""import_device {database} -package {package}
read_verilog design.v -top {top}
read_adc pins.adc
optimize_rtl
read_sdc clock.sdc
map_macro
map
pack
start_timer
place
route
report_area -io_info -file design.area
start_timer
report_timing -mode FINAL -net_info -ep_num 7 -path_num 8 -file design.timing
bitgen -bit design.bit -version 0X0000 -g ucode:00000000000000000000000000000000
puts LOGICROOK_TD_COMPLETE
exit
"""


def check_image(data, part):
    # A comment header, blank line, then length-prefixed blocks in bits.
    separator = re.search(rb"\r?\n\r?\n", data)
    if not separator or not data.startswith(b"#") or data[separator.end():separator.end()+1] != b"\0":
        raise ValueError("Missing TD bitstream header or payload")
    header = data[:separator.start()]
    if any(not line.startswith(b"#") for line in header.splitlines()):
        raise ValueError("Invalid TD header")
    names = re.findall(rb"\bEG4[A-Z][0-9]+[A-Z]+[0-9]+B?\b", header.upper())
    if any(name != part.encode("ascii") for name in names):
        raise ValueError("Unexpected package in TD header")
    pos = separator.end()
    while pos < len(data):
        size = int.from_bytes(data[pos:pos+2], "big")
        pos += 2 + size // 8
        if not size or size % 8 or pos > len(data):
            raise ValueError("Invalid or truncated TD block")


def tool(name):
    exe = shutil.which(name)
    if not exe:
        raise ValueError(f"Cannot find {name}. Install the tool separately or pass its executable path")
    return Path(exe).resolve()


def run(command, work, log):
    with log.open("xb") as stream:
        result = subprocess.run(command, cwd=work, stdout=stream, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL)
    if result.returncode:
        raise ValueError(f"Tool exited with {result.returncode}. See {log}")


def build(args):
    database, package = target(args.device, args.project)
    if not re.fullmatch(IDENT, args.top):
        raise ValueError("Use a simple Verilog top module identifier")
    if any(p.suffix.lower() != ".v" for p in args.source):
        raise ValueError("Supply standalone .v files in compilation order")
    yosys = tool(args.yosys)
    td = None if args.prepare_only else tool(args.td)
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="eagle-") as tmp:
        work = Path(tmp)
        with (work / "design.v").open("wb") as combined:
            for source in args.source:
                combined.write(source.read_bytes() + b"\n")
        command = f"read_verilog design.v; hierarchy -check -top {args.top}; proc; check -assert; write_json ports.json"
        run([yosys, "-p", command], work, out / "ports.log")
        ports = json.loads((work / "ports.json").read_bytes())["modules"][args.top]["ports"]
        adc, sdc = constraints(ports, args.adc.read_text(encoding="utf-8-sig"),
                               args.sdc.read_text(encoding="utf-8-sig"))
        for name, data in [("pins.adc", adc), ("clock.sdc", sdc), ("build.tcl", flow(database, package, args.top))]:
            (work / name).write_bytes(data.encode("ascii"))
            shutil.copyfile(work / name, out / name)
        if td is None:
            shutil.copyfile(work / "design.v", out / "design.v")
            print(f"Prepared TD inputs for {args.device} in {out}. No bitstream built.")
            return
        run([td, "build.tcl"], work, out / "td.log")
        log = (out / "td.log").read_text(errors="replace")
        if ("LOGICROOK_TD_COMPLETE" not in log.splitlines()
                or re.search(r"(?im)^\s*(?:error|fatal)\b", log)):
            raise ValueError(f"TD did not complete cleanly. See {out / 'td.log'}")
        for report in ("design.area", "design.timing"):
            if not (work / report).read_bytes().strip():
                raise ValueError(f"Empty TD report {report}")
            shutil.copyfile(work / report, out / report)
        data = (work / "design.bit").read_bytes()
        check_image(data, args.device)
        with (out / "design.bit").open("xb") as stream:
            stream.write(data)
    print(f"Unverified TD image for {args.device} at {out / 'design.bit'}. Review pins and timing.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", type=str.upper, required=True)
    parser.add_argument("--project", type=Path, help="target metadata from a TD .al and sibling .tcl export")
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--top", required=True)
    parser.add_argument("--adc", type=Path, required=True)
    parser.add_argument("--sdc", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="new directory")
    parser.add_argument("--td", default="td")
    parser.add_argument("--yosys", default="fpgaflow-synth" if shutil.which("fpgaflow-synth") else "yosys")
    parser.add_argument("--prepare-only", action="store_true", help="check ports and emit inputs without TD")
    try:
        build(parser.parse_args())
    except (OSError, ValueError, ElementTree.ParseError, KeyError) as exc:
        sys.exit(f"Anlogic build failed: {exc}")


if __name__ == "__main__":
    main()
