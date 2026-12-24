#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Experimental Lattice Radiant implementation for exact Nexus parts. Never programs hardware."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from xml.etree import ElementTree

CATALOG = Path(__file__).resolve().parents[1] / "lib/radiant_parts.tsv"
IDENT = r"[A-Za-z_][A-Za-z_0-9]*"
PORT = rf"{IDENT}(?:\[(?:0|[1-9][0-9]*)\])?"
GET = rf"\[get_ports\s+\{{({PORT})\}}\]"
LOCATION = re.compile(r"ldc_set_location\s+-site\s+\{([A-Z]{1,2}[1-9][0-9]*)\}\s+" + GET)
IO = re.compile(r"ldc_set_port\s+-iobuf\s+\{IO_TYPE=(LVCMOS[0-9]+H?)\}\s+" + GET)
CLOCK = re.compile(rf"create_clock\s+(?:-name\s+\{{({IDENT})\}}\s+)?"
                   r"-period\s+([0-9]+(?:\.[0-9]+)?)\s+" + GET)


def target(part):
    if re.fullmatch(r"[A-Z0-9-]+", part):
        with CATALOG.open(encoding="ascii", newline="") as stream:
            for row in csv.DictReader(stream, delimiter="\t"):
                if part in row["codes"].split(",") and part.rsplit("-", 1)[0] == row["device"]:
                    return row["device"], int(row["idcode"], 16)
    raise ValueError("Use an exact order code from lib/radiant_parts.tsv")


def constraints(text):
    """Accept static PDC records only. Never pass general Tcl commands to Radiant."""
    pins, ios, clocks = {}, {}, {}
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if match := LOCATION.fullmatch(line):
            site, port = match.groups()
            if port in pins or site in pins.values():
                raise ValueError(f"Duplicate location or port on PDC line {number}")
            pins[port] = site
        elif match := IO.fullmatch(line):
            standard, port = match.groups()
            if port in ios:
                raise ValueError(f"Duplicate IO_TYPE on PDC line {number}")
            ios[port] = standard
        elif match := CLOCK.fullmatch(line):
            name, period, port = match.groups()
            if (not re.fullmatch(IDENT, port) or not 0 < float(period) < float("inf")
                    or port in clocks or (name or port) in {c[0] for c in clocks.values()}):
                raise ValueError(f"Invalid or duplicate clock on PDC line {number}")
            clocks[port] = (name or port, period)
        else:
            raise ValueError(f"Unsupported PDC line {number}. See results/radiant/README.md")
    if not pins or pins.keys() != ios.keys() or not clocks or not clocks.keys() <= pins.keys():
        raise ValueError("Assign a location and IO_TYPE to each port and constrain at least one clock")
    lines = []
    for port, site in pins.items():
        lines.extend([f"ldc_set_location -site {{{site}}} [get_ports {{{port}}}]",
                      f"ldc_set_port -iobuf {{IO_TYPE={ios[port]}}} [get_ports {{{port}}}]"])
    for port, (name, period) in clocks.items():
        lines.append(f"create_clock -name {{{name}}} -period {period} [get_ports {{{port}}}]")
    return "\n".join(lines) + "\n", pins, ios, clocks


def project(work, device, top, sources):
    target(device)
    if not re.fullmatch(IDENT, top):
        raise ValueError("Use a simple HDL top name")
    commands = [f"prj_create -name logic -impl impl -dev {device} -synthesis lse"]
    for index, source in enumerate(sources):
        ext = source.suffix.lower()
        if ext not in {".v", ".sv", ".vhd", ".vhdl"}:
            raise ValueError(f"Unsupported HDL extension for {source}")
        staged = f"input{index}{ext}"
        shutil.copyfile(source, work / staged)
        commands.append(f"prj_add_source {staged}")
    # A fresh project in a private directory prevents an old result from
    # satisfying these stage checks if the tool reports a silent failure.
    commands.extend([
        "prj_add_source pins.pdc",
        f"prj_set_impl_opt top {top}",
        "prj_save",
        "prj_run Synthesis -impl impl -forceOne",
        "prj_run Map -impl impl",
        "require_output impl/logic_impl_map.udb",
        "prj_run PAR -impl impl",
        "require_output impl/logic_impl.udb",
        "require_output impl/logic_impl.twr",
        "prj_run Export -impl impl -task Bitgen",
        "require_output impl/logic_impl.bit",
        "prj_close",
        "set stamp [open complete.txt w]",
        f"puts $stamp {device}",
        "close $stamp",
    ])
    script = """proc require_output {f} {
    if {![file isfile $f] || [file size $f] == 0} {error "Missing output $f"}
}
if {[catch {
    """ + "\n    ".join(commands) + """
} failure]} {
    puts stderr $failure
    exit 1
}
exit 0
"""
    (work / "build.tcl").write_text(script, encoding="ascii")


def check_pads(report, pins, ios, clocks):
    """Compare the post-route port table, including unexpected automatically placed pins."""
    rows = report.partition("Pinout by Port Name")[2].split("Pinout by Pin Number")[0]
    fitted = {}
    for row in rows.splitlines():
        fields = [s.strip() for s in row.strip().strip("|").split("|")]
        if len(fields) < 3 or "/" not in fields[1] or fields[0] == "Port Name":
            continue
        port, pin_bank, buffer = fields[:3]
        site = pin_bank.split("/")[0].strip()
        if (port not in ios or port in fitted or not buffer.startswith(ios[port] + "_")
                or (port in clocks and not buffer.endswith("_IN"))):
            raise ValueError(f"Unexpected port, buffer or clock direction on {port}")
        fitted[port] = site
    if fitted != pins:
        raise ValueError("Routed PAD assignments differ from the PDC")


def check_image(data, idcode):
    """Check the plain Nexus stream envelope and the first Verify ID command."""
    preamble = data.find(bytes.fromhex("ffffbdb3"), 4, 65536)
    if not data.startswith(b"LSCC") or preamble < 0:
        raise ValueError("Expected an unencrypted LSCC Nexus bitstream")
    header = re.match(rb"\xff{4,}(?:\x3b\0\0\0\xff{4,})+\xe2\0\0\0(.{4})\x22",
                      data[preamble+4:preamble+256], re.DOTALL)
    if not header or int.from_bytes(header[1], "big") != idcode:
        raise ValueError("Nexus bitstream has a missing or mismatched device IDCODE")
    if len(data) - preamble < 4096 or not re.search(rb"\x5e\x00\x00[\x00-\x03]\xff{4,}\Z", data[-1024:]):
        raise ValueError("Truncated Nexus bitstream or missing PROGRAM_DONE")


def build(args):
    model, idcode = target(args.device)
    pdc, pins, ios, clocks = constraints(args.pdc.read_text(encoding="utf-8-sig"))
    found = shutil.which(args.radiant)
    if not found or "diamond" in {name.lower() for name in Path(found).resolve().parts}:
        raise ValueError("Provide --radiant with Radiant pnmainc.exe (Windows) or radiantc (Linux)")
    with tempfile.TemporaryDirectory(prefix="logicrook-radiant-") as tmp:
        work = Path(tmp)
        project(work, args.device, args.top, args.source)
        (work / "pins.pdc").write_text(pdc, encoding="ascii")
        out = args.out
        out.mkdir(parents=True, exist_ok=False)
        for name in ("build.tcl", "pins.pdc"):
            shutil.copyfile(work / name, out / name)
        with (out / "radiant.log").open("xb") as log:
            run = subprocess.run([Path(found).resolve(), "build.tcl"], cwd=work, stdout=log,
                                 stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        stamp = work / "complete.txt"
        if run.returncode or not stamp.is_file() or stamp.read_text().strip() != args.device:
            raise ValueError(f"Radiant did not complete. Inspect {out / 'radiant.log'}")
        project_file = work / "logic.rdf"
        if ElementTree.parse(project_file).getroot().get("device") != args.device:
            raise ValueError("Radiant selected a different target part")
        shutil.copyfile(project_file, out / project_file.name)
        reports = {}
        for ext in ("par", "pad", "twr", "bgn"):
            path = work / "impl" / ("logic_impl." + ext)
            reports[ext] = path.read_text(errors="replace")
            shutil.copyfile(path, out / path.name)
            if not reports[ext].strip() or re.search(r"(?im)^\s*(?:fatal\s+)?error\s*:", reports[ext]):
                raise ValueError(f"Radiant reported an error or empty report in {path.name}")
        check_pads(reports["pad"], pins, ios, clocks)
        for name, _ in clocks.values():
            if not re.search(rf"\b{re.escape(name)}\b", reports["twr"]):
                raise ValueError(f"Clock {name} missing from the post-route timing report")
        data = (work / "impl" / "logic_impl.bit").read_bytes()
        check_image(data, idcode)
        info = {"device": args.device, "model": model, "top": args.top, "idcode": f"0x{idcode:08X}",
                "sha256": hashlib.sha256(data).hexdigest(), "timing": "review logic_impl.twr",
                "verified": False}
        (out / "radiant.json").write_text(json.dumps(info, indent=2) + "\n", encoding="ascii")
        with (out / "design.bit").open("xb") as image:
            try:
                image.write(data)
                image.flush()
            except BaseException:
                image.close()
                (out / "design.bit").unlink()
                raise
    print(f"Unverified Radiant image {out / 'design.bit'}. Review timing, routing and board wiring.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True, type=str.upper, help="exact part from lib/radiant_parts.tsv")
    parser.add_argument("--source", required=True, type=Path, action="append", help="standalone HDL, repeat in order")
    parser.add_argument("--top", required=True)
    parser.add_argument("--pdc", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path, help="new directory")
    parser.add_argument("--radiant", default=os.environ.get("FPGAFLOW_RADIANT",
                                                            "pnmainc.exe" if os.name == "nt" else "radiantc"))
    try:
        build(parser.parse_args())
    except (OSError, ValueError, ElementTree.ParseError) as error:
        sys.exit(f"Radiant build failed: {error}")


if __name__ == "__main__":
    main()
