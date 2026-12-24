#!/usr/bin/env python3
"""Rebuild the counter on exact Quartus targets. Fingerprint then discard every SOF."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import build_quartus as bridge

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results/quartus"
SOURCE = RESULTS / "counter.v"
REFERENCE = RESULTS / "counter.csv"

# Query only bonded sites in a local Quartus installation. The names are
# candidates. The real build still has to validate the explicit assignments.
PAD_QUERY = r"""
load_package advanced_device
load_device -part [lindex $quartus(args) 0]
set out [open pads.tsv w]
set n [get_pad_data INT_PAD_COUNT]
for {set i 0} {$i < $n} {incr i} {
    if {![get_pad_data -pad $i BOOL_IS_BONDED]} { continue }
    set row {}
    foreach key {STRING_USER_PIN_NAME STRING_IC_DESIGN_NAME STRING_AUXILIARY_FUNCTION_NAME} {
        if {[catch {get_pad_data -pad $i $key} value]} { set value "" }
        lappend row $value
    }
    puts $out [join $row "\t"]
}
close $out
unload_device
"""


def catalog():
    with bridge.CATALOG.open(encoding="ascii", newline="") as stream:
        return {part: (row["family"], row["device"])
                for row in csv.DictReader(stream, delimiter="\t")
                for part in row["aliases"].split(",")}


def package(part):
    """Extract the package token from an already catalog-validated part."""
    match = re.match(r"(?:10M\d\d[A-Z]{2}|10CL\d{3}[YZ]|EP4CGX\d+[BCD]|EP4CE\d+)"
                     r"([A-Z]\d+)[AIC]\d", part)
    if not match:
        raise ValueError(f"Unknown package spelling for {part}")
    return match[1]


def propose(rows):
    """Prefer clock-capable inputs and plain outputs without configuration functions."""
    clocks, outputs = [], []
    for site, design, aux in rows:
        if not re.fullmatch("[A-Z]*[1-9][0-9]*", site):
            continue
        if re.match(r"CLK(?:IO)?\d+p?\b", aux):
            positive = aux.split(",")[0].endswith("p") or re.search(r"DIFFCLK_\d+p", aux)
            clocks.append(("REFCLK" in aux, not positive, site))
        elif re.match(r"P\d+", design) and not re.search(
                r"PLL|CLK|JTAG|VREF|TMS|TCK|TDI|TDO|CONF|STATUS|DATA\d|DNU|nCE|nCS|NCEO|"
                r"ASDO|DEV_|CRC_ERROR|INIT_DONE|ADC", aux):
            outputs.append((aux not in ("", "IO"), site))
    if not clocks or len(outputs) < 2:
        raise ValueError("No suitable bonded clock and two outputs")
    first, second = sorted(outputs)[:2]
    return min(clocks)[-1], first[-1], second[-1]


def discover(work, part, quartus):
    cdb = quartus.with_name("quartus_cdb" + quartus.suffix)
    (work / "pads.tcl").write_text(PAD_QUERY, encoding="ascii")
    subprocess.run([cdb, "-t", "pads.tcl", part], cwd=work, check=True, stdout=subprocess.DEVNULL)
    with (work / "pads.tsv").open(encoding="ascii", newline="") as table:
        return (*propose(csv.reader(table, delimiter="\t")), "2.5 V")


def qsf_for(clk, led0, led1):
    return "".join(f"set_location_assignment PIN_{pin} -to {name}\n"
                   for pin, name in zip((clk, led0, led1), ("clk", "led[0]", "led[1]")))


def record(out, part, qsf, standard):
    family, model = catalog()[part]
    pins = bridge.parse_pins(qsf, "clk")
    summary, pad_report, timing, log = [
        (out / name).read_text(errors="replace") for name in
        ("logic.fit.summary", "logic.pin", "logic.sta.rpt", "quartus.log")]
    bridge.check_fit(summary, pad_report, timing, part, pins, standard, "clk", 20.0)
    image = out / "logic.sof"
    bridge.check_sof(image, part)
    fields = {k.strip(): v.strip() for k, _, v in (line.partition(":") for line in summary.splitlines())}
    if fields.get("Family") != family or fields.get("Top-level Entity Name") != "top":
        raise ValueError(f"Unexpected fitter target or top module on {part}")
    warnings = re.search(r"Full Compilation was successful\. 0 errors, (\d+) warning", log)
    slack = re.search(r";\s*Worst-case Slack\s*;\s*(-?\d+\.\d+)\s*;\s*(-?\d+\.\d+)\s*;", timing)
    if not warnings or not slack:
        raise ValueError(f"Missing full compilation or slack summary on {part}")
    critical = sorted(set(re.findall(r"^Critical Warning \((\d+)\)", log, re.MULTILINE)))
    return dict(family=family, device=model, part=part, package=package(part), clock_mhz=50, clk=pins["clk"],
                led0=pins["led[0]"], led1=pins["led[1]"], io_standard=standard,
                logic_elements=int(fields.get("Total logic elements", "").split("/")[0].strip().replace(",", "")),
                registers=int(fields.get("Total registers", "")), setup_slack_ns=slack[1], hold_slack_ns=slack[2],
                warnings=int(warnings[1]), critical_warning_ids="|".join(critical), sof_bytes=image.stat().st_size,
                sof_sha256=hashlib.sha256(image.read_bytes()).hexdigest())


def run_one(part, location, quartus):
    with tempfile.TemporaryDirectory(prefix="counter-") as tmp:
        work = Path(tmp)
        clk, a, b, standard = location or discover(work, part, quartus)
        qsf = qsf_for(clk, a, b)
        (work / "pins.qsf").write_bytes(qsf.encode("ascii"))
        out = work / "build"
        result = subprocess.run([
            sys.executable, "-B", str(ROOT / "scripts/build_quartus.py"),
            "--quartus-sh", quartus, "--device", part, "--source", SOURCE, "--top", "top",
            "--qsf", work / "pins.qsf", "--clock", "clk", "--mhz", "50",
            "--io-standard", standard, "--out", out], capture_output=True, text=True)
        if result.returncode:
            log = out / "quartus.log"
            if log.exists():
                for line in log.read_text(errors="replace").splitlines():
                    if line.startswith("Error ("):
                        raise ValueError(line)
            raise ValueError(result.stderr.strip())
        return record(out, part, qsf, standard)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--part", type=str.upper, action="append", help="exact Intel alias, repeat to select several")
    parser.add_argument("--discover", action="store_true", help="try new package pins via quartus_cdb")
    parser.add_argument("--quartus-sh", default="quartus_sh")
    parser.add_argument("--jobs", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--out", type=Path, required=True, help="new CSV for successful builds")
    args = parser.parse_args()
    exe = shutil.which(args.quartus_sh)
    if not exe:
        parser.error("Install Quartus or specify --quartus-sh")
    with REFERENCE.open(encoding="ascii", newline="") as stream:
        reference = csv.DictReader(stream)
        fields = reference.fieldnames
        previous = {r["part"]: (r["clk"], r["led0"], r["led1"], r["io_standard"])
                    for r in reference}
    parts = args.part or list(previous)
    unknown = set(parts) - (catalog().keys() if args.discover else previous.keys())
    if unknown:
        parser.error(f"No matching targets: {sorted(unknown)}. Use --discover for untried catalog parts.")

    def attempt(part):
        try:
            location = None if args.discover else previous[part]
            return run_one(part, location, Path(exe).resolve())
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            print(f"{part} failed: {exc}", file=sys.stderr)

    failed = False
    try:
        output = args.out.open("x", encoding="ascii", newline="")
    except OSError as error:
        parser.error(f"Cannot create results file: {error}")
    with output, ThreadPoolExecutor(args.jobs) as jobs:
        writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for result in jobs.map(attempt, sorted(set(parts))):
            if result is None:
                failed = True
                continue
            writer.writerow(result)
            output.flush()
            print(result["part"], result["sof_bytes"], "bytes", flush=True)
    if failed:
        sys.exit("At least one build failed. The CSV contains successful builds only.")


if __name__ == "__main__":
    main()
