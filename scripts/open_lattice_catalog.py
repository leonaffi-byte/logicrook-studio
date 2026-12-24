#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Join Project Combine bond maps to the installed Project Oxide I/O tables."""
import argparse
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
SHA256 = "cd6baafec7636bd6ea87f3c7a56ac71c61249c85618ba30d9de1488a88b84d5c"
CODES = {"CABGA196": "BG196", "CABGA256": "BG256", "CSFBGA121": "MG121"}


def catalog(path, tc):
    text = path.read_text(encoding="utf8")
    if hashlib.sha256(text.encode()).hexdigest() != SHA256:
        raise ValueError("Project Combine nexus.txt does not match the reviewed revision")
    devices = dict(re.findall(r"^device (\S+) \{([^}]+)\}", text, re.M))
    bonds = {name: dict(re.findall(r"pin (\w+) = (IOB_\w+);", body))
             for name, body in re.findall(r"^bond (\S+) \{([^}]+)\}", text, re.M)}

    def packages(model):
        return dict(re.findall(r"bond (\w+) = (\w+);", devices[model]))

    def chip(model):
        return re.search(r"chip (\w+);", devices[model])[1]

    yield "device\tpackage\tball\tpad\tfabric\trouter_package\trouter_ball\tbank\tclock"
    for model, fabric in (("LFD2NX-9", "LIFCL-17"), ("LFD2NX-17", "LIFCL-17"), ("LFD2NX-28", "LFD2NX-40")):
        if chip(model) != chip(fabric):
            raise ValueError(f"{model} and {fabric} use different dies")
        db = json.loads((tc / "share/oxide/database/LIFCL" / fabric / "iodb.json").read_text())
        for package, bond in packages(model).items():
            proxy = package if package in packages(fabric) else "CABGA256"
            index = db["packages"].index(proxy)
            pins = {p["pins"][index]: p for p in db["pads"] if p["pins"][index]}
            inverse = {pad: ball for ball, pad in bonds[packages(fabric)[proxy]].items()}
            used = set()
            for ball, pad in sorted(bonds[bond].items()):
                router = inverse[pad]
                info = pins[router]
                if pad in used:
                    raise ValueError(f"Duplicated {pad} on {model} {package}")
                used.add(pad)
                # Restrict to regular PIO. Exclude config, JTAG, serial boot,
                # MIPI, analog reference and any unclassified dual-use pads.
                allowed = ("EIO", "PCLK", "CDR_RX", "ADC_CP", "ADC_CN", "COMP", "LLC_GPLL",
                           "ULC_GPLL", "LRC_GPLL")
                if any(not f.startswith(allowed) for f in info["func"]):
                    continue
                clock = any(f.startswith("PCLKT") for f in info["func"])
                yield "\t".join((model, CODES[package], ball, pad, fabric, CODES[proxy],
                                 router, str(info["bank"]), str(int(clock))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nexus", type=Path)
    parser.add_argument("toolchain", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    table = ROOT / "lib/open_lattice.tsv"
    output = "\n".join(catalog(args.nexus, args.toolchain)) + "\n"
    if args.check:
        if table.read_text() != output:
            raise SystemExit("Certus-NX pad table needs review")
    else:
        table.write_bytes(output.encode())
