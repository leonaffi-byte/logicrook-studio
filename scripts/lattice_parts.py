#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Rebuild the native Lattice order-code index from the installed routing tools."""
import argparse
import itertools
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def listed(tc, flow):
    exe = tc / "bin" / f"fpgaflow-pnr-{flow}"
    run = subprocess.run([exe, "--list-devices"], text=True, capture_output=True)
    parts = set(re.findall(r"^\s+(L[A-Z0-9-]+)\s*$", run.stdout + run.stderr, re.M))
    if not parts:
        raise ValueError(f"{exe} did not enumerate devices")
    return parts


def package_code(package):
    kind, size = re.fullmatch(r"([A-Z]+)(\d+)", package).groups()
    code = {"TQFP": "TG", "CABGA": "BG", "CSBGA": "MG", "CSFBGA": "MG",
            "QFN": "QN" if size == "84" else "SG", "FTBGA": "FTG", "FPBGA": "FG",
            "WLCSP": "UTG" if size == "69" else "UWG", "UCBGA": "UMG"}[kind]
    return code + size


def groups(tc):
    trellis = tc / "share/trellis/database"
    families = json.loads((trellis / "devices.json").read_text())["families"]
    machxo = listed(tc, "machxo2")
    for family in ("MachXO2", "MachXO3", "MachXO3D"):
        for die, db in families[family]["devices"].items():
            pads = json.loads((trellis / family / die / "iodb.json").read_text())["packages"]
            for variant, data in db["variants"].items():
                if not data.get("idcode"):
                    raise ValueError(f"Missing Trellis IDCODE for {variant}")
                model = re.match(r"[^-]+-\d+U?", variant)[0]
                for package in data["packages"]:
                    if not pads.get(package):
                        raise ValueError(f"Missing pins for {variant} {package}")
                    for grade, suffix in itertools.product(data["speeds"], data["suffixes"]):
                        code = f"{variant}-{grade}{package_code(package)}{suffix}"
                        machxo.remove(code)
                        yield model, die, package, code
    if machxo:
        raise ValueError(f"Missing Trellis variants for {sorted(machxo)}")

    oxide = tc / "share/oxide/database"
    devices = json.loads((oxide / "devices.json").read_text())["families"]["LIFCL"]["devices"]
    for code in sorted(listed(tc, "nexus")):
        die, tail = code.rsplit("-", 1)
        packages = json.loads((oxide / "LIFCL" / die / "iodb.json").read_text())["packages"]
        key = re.fullmatch(r"[789]([A-Z]+\d+)[CI](?:ES2?)?", tail)[1]
        package, = [p for p in packages if package_code(p) == key]
        # nextpnr writes oxide.device_variant="ES" for ES, "" for production
        # and ES2. Only LIFCL-40 has an ES IDCODE in the bundled database.
        variant = "ES" if code.endswith("ES") else ""
        if devices[die]["variants"].get(variant, {}).get("idcode"):
            yield die, die, package, code

    # nextpnr-ecp5 accepts die, package and grade separately. C and I are
    # spelling conventions here and do not select different timing tables.
    for die in families["ECP5"]["devices"]:
        packages = json.loads((trellis / "ECP5" / die / "iodb.json").read_text())["packages"]
        for package in packages:
            for grade in ("8" if die.startswith("LFE5UM5G") else "678"):
                for suffix in "CI":
                    yield die, die, package, f"{die}-{grade}{package_code(package)}{suffix}"


def catalog(tc):
    rows = {}
    for model, die, package, code in groups(tc):
        key = model, die, package
        rows.setdefault(key, []).append(code)

    def preference(code):
        speed = int(code.rsplit("-", 1)[1][0])
        return (code.endswith(("ES", "ES2")), speed if code.startswith("LFE5") else -speed,
                not code.endswith("C"), "HC-" not in code, code)

    yield "device\tdie\tpackage\tcodes"
    for key, parts in sorted(rows.items()):
        yield "\t".join((*key, ",".join(sorted(parts, key=preference))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("toolchain", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    target = ROOT / "lib/lattice_parts.tsv"
    text = "\n".join(catalog(args.toolchain.resolve())) + "\n"
    if args.check:
        if target.read_text() != text:
            raise SystemExit(f"{target.name} does not match the specified toolchain")
    else:
        target.write_text(text, newline="\n")
