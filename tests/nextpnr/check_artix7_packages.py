#!/usr/bin/env python3
"""Check the native pin listing with OpenXC7 and optional independent package reports."""
import argparse
import csv
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def read_rows(rows):
    result = {}
    for pin, bank in rows:
        if not pin or pin in result or not bank.isdecimal():
            raise ValueError(f"Unexpected I/O pin or bank {pin!r}, {bank!r}")
        result[pin] = bank
    if not result:
        raise ValueError("No I/O pins returned")
    return result


def check(args):
    catalog = (ROOT / "lib/artix7.tsv").read_text(encoding="utf-8")
    rows = csv.DictReader((s for s in catalog.splitlines() if not s.startswith("#")), delimiter="\t")
    database = args.openxc7 / "share/nextpnr/external/prjxray-db/artix7"
    for row in rows:
        model = row["device"]
        blocked = row["status"] == "blocked"
        for package in row["packages"].split(","):
            part = (model + package).lower() + "-1"
            command = [args.cli, "devices", "--device", model, "--pins", package]
            result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=30)
            if blocked != ("pin lookup only" in result.stderr):
                raise ValueError(f"Incorrect build status for {part}")
            listing = csv.DictReader(result.stdout.splitlines(), delimiter="\t")
            pins = read_rows((r["pin"], r["bank"]) for r in listing)
            if args.vivado_pins and model in ("XC7A12T", "XC7A15T", "XC7A25T", "XC7A75T"):
                source = "Vivado"
                with (args.vivado_pins / (part + ".tsv")).open(encoding="utf8", newline="") as file:
                    expected = read_rows(csv.reader(file, delimiter="\t"))
            else:
                if model in ("XC7A12T", "XC7A25T"):
                    source = "Generated Artix-7 package"
                    path = args.toolchain / "xc7-router" / (package.lower() + ".csv")
                else:
                    source = "OpenXC7"
                    layout = part.replace("xc7a15t", "xc7a50t").replace("xc7a75t", "xc7a100t")
                    path = database / layout / "package_pins.csv"
                with path.open(encoding="utf8", newline="") as file:
                    expected = read_rows((r["pin"], r["bank"]) for r in csv.DictReader(file)
                                         if r["site"].startswith("IOB"))
            if expected is not None and expected != pins:
                difference = sorted(expected.items() ^ pins.items())
                raise ValueError(f"{part} differs from {source} at {difference[:5]}")
            yield dict(device=model, package=package, build=row["build"], pins=len(pins),
                       banks=len(set(pins.values())), reference=source, matched=expected is not None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--openxc7", type=Path, required=True)
    parser.add_argument("--vivado-pins", type=Path, help="optional output of artix7_pins.tcl")
    parser.add_argument("--toolchain", type=Path, default=ROOT / "gui/target/release/toolchain")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.cli = args.cli.resolve()
    results = list(check(args))
    count = sum(r["pins"] for r in results if r["matched"])
    print(f"{len(results)} package combinations, {count} matched I/O pins")
    with args.output.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=results[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)


if __name__ == "__main__":
    main()
