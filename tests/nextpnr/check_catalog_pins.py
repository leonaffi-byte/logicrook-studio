#!/usr/bin/env python3
"""Exercise the installed native CLI's exact-part and offline package lookup."""
import argparse
import csv
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
RESERVED = set("TMS TDI TCK TDO JTAGSEL_N RECONFIG_N DONE READY CFGBVS VCCEN".split())


def table(name):
    with (ROOT / "lib" / (name + ".tsv")).open(encoding="utf8") as f:
        yield from csv.DictReader((line for line in f if not line.startswith("#")), delimiter="\t")


def catalog():
    pins = defaultdict(list)
    for name in ("artix7_io", "series7_io"):
        for r in table(name):
            pins[r["device"], r["package"]].extend(f'{pin}\t{r["bank"]}' for pin in r["pins"].split(","))
    for r in table("gowin_io"):
        flag = "_" in r["pin"] or bool(RESERVED.intersection(r["functions"].split(",")))
        fields = [r[k] for k in ("pin", "bank", "site", "functions")]
        pins[r["device"], r["package"]].append("\t".join(fields + [str(flag).lower()]))
    parts = {}
    for r in table("artix7"):
        for package in r["packages"].split(","):
            for grade in ("1", "2", "2L", "3"):
                parts[r["device"] + package + "-" + grade] = (r["device"], package, grade, "yes")
    for r in table("series7_packages"):
        if r["grades"] != "-":
            for grade in r["grades"].split(","):
                parts[r["device"] + r["package"] + "-" + grade] = (r["device"], r["package"], grade, "yes")
    for r in table("gowin_parts"):
        parts[r["device"] + ":" + r["part"]] = (r["device"], r["package"], r["speed"], r["build"])
    if (len(parts) != 759 or sum(item[-1] == "yes" for item in parts.values()) != 750
            or sum(item[-1] == "untimed" for item in parts.values()) != 9):
        raise ValueError("Review catalog coverage")
    return parts, pins


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, type=Path)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    cli = args.cli.resolve()
    parts, pins = catalog()

    def invoke(name, *options, error=None):
        p = subprocess.run([cli, "devices", "--device", name, *options], capture_output=True,
                           text=True, encoding="utf8", timeout=20)
        if error:
            if p.returncode == 0 or p.stdout or error.lower() not in p.stderr.lower():
                raise ValueError(f"Expected refusal for {name} {options} ({p.stderr})")
        elif p.returncode:
            raise ValueError(f"Lookup failed for {name} {options} ({p.stderr})")
        return p.stdout.splitlines(), p.stderr

    def check(code):
        model, package, grade, build = parts[code]
        untimed = build == "untimed"
        expected = pins[model, package]
        header = "pin\tbank"
        if model.startswith("GW"):
            header += "\tsite\tfunctions\treserved"
        actual, warnings = invoke(code.lower(), "--pins")
        if not expected or actual != [header, *expected]:
            raise ValueError(f"Pin mismatch for {code}")
        if untimed != ("Untimed build" in warnings) or "Pin lookup only" in warnings:
            raise ValueError(f"Wrong timing status for {code}")
        details, _ = invoke(code)
        labels = [s for s in details if s.startswith(("order code", "untimed", "pin map only"))]
        label = "untimed" if untimed else "order code"
        if labels != [f"{label:<14} {code}  {package}  {grade}"]:
            raise ValueError(f"Wrong detail for {code}: {labels}")
        for name, value in (("packages", package), ("build", "yes"), ("status", "checked"),
                            ("timer", "no" if untimed else "yes")):
            if f"{name:<14} {value}" not in details:
                raise ValueError(f"Wrong {name} for {code}")
        return len(expected)

    invoke("XC7A12T", "--pins", error="supply")
    invoke("XC7A12TCPG238-1", "--pins", "CSG325", error="conflicts")
    invoke("XC7A12TCPG238-9", "--pins", error="unsupported")
    invoke("GW1NZ-ZV1FN32I2", "--pins", "QFN32F", error="conflicts")
    invoke("GW1NR-LV9QN88PC6/I5", "--pins", error="ambiguous")
    for code, package in [("XC7A12T-1CPG238C", "CPG238"), ("GW1NZ-ZV1FN32I2", "QFN32")]:
        if invoke(code, "--pins") != invoke(code, "--pins", package.lower()):
            raise ValueError(f"Inconsistent package handling for {code}")
    with ThreadPoolExecutor(max_workers=args.jobs) as workers:
        count = sum(workers.map(check, parts))
    print(f"Verified {len(parts)} exact order codes and {count} pin rows including 9 untimed grades")


if __name__ == "__main__":
    main()
