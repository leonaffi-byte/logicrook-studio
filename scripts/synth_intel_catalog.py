#!/usr/bin/env python3
"""Rebuild the Intel synthesis name table using the Quartus device Tcl API."""
import argparse
from collections import defaultdict
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


CATALOG = Path(__file__).resolve().parents[1] / "lib/synth_intel.tsv"
FAMILIES = {
    "Cyclone IV E": "cycloneive",
    "Cyclone IV GX": "cycloneiv",
    "Cyclone 10 LP": "cyclone10lp",
    "MAX 10": "max10",
}
QUERY = r"""
load_package device
set table [open names.tsv w]
foreach family $quartus(args) {
    set parts [get_part_list -family $family]
    if {![llength $parts]} { error "Missing device support for $family" }
    foreach part $parts {
        puts $table [join [list $family [get_part_info -device $part] $part] "\t"]
    }
}
close $table
"""


def catalog(records):
    groups = defaultdict(list)
    seen = set()
    for line in records:
        family, model, part = line.split("\t")
        if (family not in FAMILIES or not re.fullmatch(r"[A-Z0-9_]+", model)
                or not re.fullmatch(r"[A-Z0-9]+", part) or part in seen):
            raise ValueError(f"Unexpected or duplicate Intel part: {line}")
        seen.add(part)
        groups[family, model].append(part)
    if {family for family, _ in groups} != FAMILIES.keys():
        raise ValueError("Install all four Intel device families before regenerating")
    rows = ["family\tdevice\taliases\tyfam"]
    for (family, model), parts in sorted(groups.items()):
        if model in seen:
            raise ValueError(f"Ambiguous Intel device: {model}")
        seen.add(model)
        rows.append("\t".join((family, model, ",".join(sorted(parts)), FAMILIES[family])))
    return "\n".join(rows) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quartus-sh", default="quartus_sh", help="Quartus shell executable")
    parser.add_argument("--check", action="store_true", help="compare without updating")
    args = parser.parse_args()
    executable = shutil.which(args.quartus_sh)
    if not executable:
        parser.error(f"Cannot find {args.quartus_sh}")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "list.tcl").write_text(QUERY, encoding="ascii")
        subprocess.run([Path(executable).resolve(), "-t", "list.tcl", *FAMILIES],
                       cwd=work, check=True)
        result = catalog((work / "names.tsv").read_text(encoding="ascii").splitlines())
    if args.check:
        if result != CATALOG.read_text(encoding="ascii"):
            raise SystemExit("Intel synthesis catalog differs from the installed device list")
    else:
        CATALOG.write_bytes(result.encode("ascii"))


if __name__ == "__main__":
    main()
