#!/usr/bin/env python3
"""Optional external Quartus Prime compilation for an exact Intel part. Never programs hardware."""
import argparse
import csv
import math
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

from synth_intel_catalog import CATALOG, FAMILIES

SOURCE_TYPES = {".v": "VERILOG_FILE", ".sv": "SYSTEMVERILOG_FILE",
                ".vhd": "VHDL_FILE", ".vhdl": "VHDL_FILE"}
STANDARDS = ("3.3-V LVTTL", "3.3-V LVCMOS", "2.5 V", "1.8 V", "1.5 V", "1.2 V")
IDENT = r"[A-Za-z_][A-Za-z0-9_]*"
PORT = IDENT + r"(?:\[(?:0|[1-9][0-9]*)\])?"
LOCATION = re.compile(r"set_location_assignment\s+PIN_([A-Z]*[1-9][0-9]*)\s+-to\s+"
                      rf"(?:({PORT})|\{{({PORT})\}})")


def family_for(part):
    if re.fullmatch("[A-Z0-9]+", part):
        with CATALOG.open(encoding="ascii", newline="") as stream:
            for row in csv.DictReader(stream, delimiter="\t"):
                if row["family"] in FAMILIES and part in row["aliases"].split(","):
                    return row["family"]
    raise ValueError("Use an exact Quartus part from the aliases in lib/synth_intel.tsv")


def parse_pins(text, clock):
    # Never source a user's QSF. Even a bus subscript can execute Tcl in double quotes.
    pins = {}
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = LOCATION.fullmatch(line)
        if not match:
            raise ValueError(f"QSF line {n}: expected set_location_assignment PIN_<site> -to <port>")
        site, plain, braced = match.groups()
        port = plain or braced
        if port in pins or site in pins.values():
            raise ValueError(f"QSF line {n}: duplicate port or pin")
        pins[port] = site
    if not re.fullmatch(IDENT, clock) or clock not in pins:
        raise ValueError("Provide a scalar --clock input with a QSF pin")
    return pins


def check_fit(summary, pin_report, timing, part, pins, standard, clock, period):
    fields = {key.strip(): value.strip() for key, _, value in
              (line.partition(":") for line in summary.splitlines())}
    if fields.get("Device") != part or not fields.get("Fitter Status", "").startswith("Successful"):
        raise ValueError("Quartus did not fit the requested part")
    # The pin file also lists dedicated configuration pins. Check the user
    # assignments against the fitted design's *total* to catch auto-placed I/O.
    total = fields.get("Total pins", "").split("/")[0].strip().replace(",", "")
    if total != str(len(pins)) or fields.get("Total virtual pins") != "0":
        raise ValueError("Every top-level port bit needs its own physical pin assignment")
    fitted = {}
    for line in pin_report.splitlines():
        values = [col.strip() for col in line.split(":")]
        if len(values) != 7 or values[-1] != "Y":
            continue
        name, site, direction, io = values[:4]
        if (name in fitted or io != standard or direction not in {"input", "output", "bidir"}
                or (name == clock and direction != "input")):
            raise ValueError(f"Unexpected fitted port, I/O standard or clock direction on {name}")
        fitted[name] = site
    if fitted != pins:
        raise ValueError("User-assigned pins in the Quartus pin report differ from the QSF")
    for line in timing.splitlines():
        cols = [c.strip() for c in line.strip().strip(";").split(";")]
        if (len(cols) >= 4 and cols[:2] == ["primary", "Base"]
                and cols[-1].split() == ["{", clock, "}"]
                and abs(float(cols[2]) - period) <= 0.001):
            return
    raise ValueError("Quartus did not report the requested base clock, port and period")


def check_sof(image: Path, part: str):
    """Cross-check Quartus' SOF records against the fitted device before export."""
    data = image.read_bytes()
    if len(data) < 12 or data[:4] != b"SOF\0":
        raise ValueError("Invalid Quartus SOF header")
    count, = struct.unpack_from("<I", data, 8)
    offset, targets, payload = 12, [], False
    for i in range(count):
        if offset + 6 > len(data):
            raise ValueError("Truncated SOF record header")
        tag, size = struct.unpack_from("<HI", data, offset)
        offset += 6
        if offset + size > len(data):
            raise ValueError("Truncated SOF record data")
        if tag == 2:
            targets.append(data[offset:offset + size])
        elif tag == 0x11:
            payload = size > 0
        if i == count - 1 and (tag, size) != (8, 2):
            raise ValueError("Missing SOF trailer")
        offset += size
    if offset != len(data) or not payload or targets != [part.encode("ascii") + b"\0"]:
        raise ValueError("SOF target or configuration records do not match the requested device")


def build(args):
    family = family_for(args.device)
    pins = parse_pins(args.qsf.read_text(encoding="utf-8-sig"), args.clock)
    if not re.fullmatch(IDENT, args.top):
        raise ValueError("Use a simple HDL identifier for --top")
    if not 0 < args.mhz <= 1000 or not math.isfinite(1000 / args.mhz):
        raise ValueError("Expected a positive clock frequency up to 1000 MHz")
    period = 1000 / args.mhz
    exe = shutil.which(args.quartus_sh)
    if not exe:
        raise ValueError("Install Quartus with the requested family and provide --quartus-sh")
    commands = [
        "load_package flow", "project_new logic",
        f"set_global_assignment -name FAMILY {{{family}}}",
        f"set_global_assignment -name DEVICE {args.device}",
        f"set_global_assignment -name TOP_LEVEL_ENTITY {args.top}",
        "set_global_assignment -name SDC_FILE clock.sdc",
        "set_global_assignment -name NUM_PARALLEL_PROCESSORS 2",
    ]
    with tempfile.TemporaryDirectory(prefix="logicrook-quartus-") as tmp:
        work = Path(tmp)
        for i, source in enumerate(args.source):
            ext = source.suffix.lower()
            if ext not in SOURCE_TYPES:
                raise ValueError(f"Unsupported HDL source extension: {source}")
            name = f"input{i}{ext}"
            shutil.copyfile(source, work / name)
            commands.append(f"set_global_assignment -name {SOURCE_TYPES[ext]} {name}")
        for port, site in pins.items():
            commands.append(f"set_location_assignment PIN_{site} -to {{{port}}}")
            commands.append(f"set_instance_assignment -name IO_STANDARD {{{args.io_standard}}} -to {{{port}}}")
        commands.extend(["export_assignments", "execute_flow -compile", "project_close"])
        (work / "build.tcl").write_text("\n".join(commands) + "\n", encoding="ascii")
        (work / "clock.sdc").write_text(
            f"create_clock -name primary -period {period:.6f} [get_ports {{{args.clock}}}]\n"
            "derive_clock_uncertainty\n",
            encoding="ascii")
        out = args.out
        out.mkdir(parents=True, exist_ok=False)
        with (out / "quartus.log").open("xb") as log:
            result = subprocess.run([Path(exe).resolve(), "-t", "build.tcl"], cwd=work,
                                    stdout=log, stderr=subprocess.STDOUT)
        if result.returncode:
            raise ValueError(f"Quartus failed. See {out / 'quartus.log'}")
        reports = ["logic.fit.summary", "logic.pin", "logic.sta.rpt"]
        for filename in reports + ["logic.fit.rpt", "clock.sdc", "build.tcl"]:
            shutil.copyfile(work / filename, out / filename)
        check_fit(*(work.joinpath(f).read_text(errors="replace") for f in reports),
                  args.device, pins, args.io_standard, args.clock, period)
        image = work / "logic.sof"
        check_sof(image, args.device)
        destination = out / "logic.sof"
        with image.open("rb") as source, destination.open("xb") as target:
            try:
                shutil.copyfileobj(source, target)
                target.flush()
            except BaseException:
                target.close()
                destination.unlink()
                raise
    print(f"Unverified Quartus SOF: {out / 'logic.sof'}. Review timing, warnings and board wiring.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", type=str.upper, required=True, help="exact Quartus part number")
    parser.add_argument("--top", required=True)
    parser.add_argument("--source", type=Path, action="append", required=True,
                        help="standalone .v, .sv, .vhd or .vhdl file, repeat in compilation order")
    parser.add_argument("--qsf", type=Path, required=True, help="pin locations only")
    parser.add_argument("--clock", required=True, help="scalar clock input")
    parser.add_argument("--mhz", type=float, required=True)
    parser.add_argument("--io-standard", choices=STANDARDS, required=True, help="for all assigned pins")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    parser.add_argument("--quartus-sh", default="quartus_sh")
    try:
        build(parser.parse_args())
    except (OSError, ValueError) as error:
        sys.exit(f"Quartus build failed: {error}")


if __name__ == "__main__":
    main()
