#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Import the Project Combine CoolRunner-II text database (0BSD) for open_xc2c.py.

Usage: open_xc2c_tables.py databases/coolrunner2.txt REVISION

The dump prints fuse sets most significant bit first. All strings stored here
are in fuse index order, which is also the order used in a JEDEC file.
"""
import csv
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from open_xpla_tables import LIB, parse, site

# The database has a delay record for this grade, but no source says that it was ever sold.
UNCONFIRMED = {("XC2C32", 3)}


def convert(text, revision):
    root = parse(text)
    chips, bonds, speeds, devices, muxes, tiles = {}, {}, {}, {}, {}, {}
    for name, c in root.items():
        if name.startswith("chip "):
            width, small = int(c["imux_width"]), "io_special DGE" not in c
            imux = []
            for i in range(40):
                field = c["bstile IMUX_BITS"][f"IM[{i}].MUX"]
                if field["width"] != width:
                    raise ValueError("input multiplexer width")
                imux.append({site(k): v for k, v in field["values"].items()})
            # A revised chip has the interconnect of the first one, so each table is stored once.
            key = hashlib.sha256(json.dumps(imux, sort_keys=True).encode()).hexdigest()[:8]
            muxes[key] = imux
            kind = "small" if small else "large"
            if tiles.setdefault(kind, c["bstile MC_BITS"]) != c["bstile MC_BITS"]:
                # Only the place of a fuse in the device differs, and that is not stored.
                raise ValueError("macrocell settings differ between chips of one kind")
            order = c["jedtile GLOBAL_BITS"]["order"]
            used = {n for n, _ in order}
            banks = {re.sub(r"IOB_C0B(\d+)MC(\d+)", r"\1_\2", k[3:]): int(re.match(r"bank BANK(\d+) ", v)[1])
                     for k, v in c.items() if k.startswith("io ")}
            chips[name.split()[1]] = {
                "idcode": c["idcode_part"], "blocks": 1 + max(int(k.split("_")[0]) for k in banks if k != "IPAD0"),
                "width": width, "imux": key, "tiles": kind, "banks": banks,
                "special": {k.split()[1]: site(v) for k, v in c.items() if k.startswith("io_special ")},
                "globals": {k: v for k, v in c["bstile GLOBAL_BITS"].items() if k in used}, "order": order}
        elif name.startswith("bond "):
            bonds[name.split()[1]] = {k[4:]: site(v) for k, v in root[name].items() if k.startswith("pin ")}
    # Speed grades have no names inside a device record; the dump names them in comments.
    for comment, _ in re.findall(r"^// (.*)\nspeed (\S+) \{", text, re.M):
        for item in comment.split():
            device, _, grade = item.partition("--")
            speeds.setdefault(device, []).append(int(grade))
    for name, d in root.items():
        if name.startswith("device "):
            code = name.split()[1]
            devices[code.upper()] = {
                "chip": d["chip"], "speeds": sorted(s for s in speeds[code] if (code.upper(), s) not in UNCONFIRMED),
                "packages": {k[5:].upper(): v for k, v in d.items() if k.startswith("bond ")}}
    return {"source": "https://github.com/prjunnamed/prjcombine databases/coolrunner2.txt",
            "revision": revision, "license": "0BSD", "sha256": hashlib.sha256(text.encode()).hexdigest(),
            "chips": chips, "bonds": bonds, "devices": devices, "imux": muxes, "tiles": tiles,
            "orders": {k: root["jedtile MC_BITS_" + k.upper()]["order"] for k in ("small", "large_iob", "large_buried")}}


def main():
    text = Path(sys.argv[1]).read_bytes().decode().replace("\r\n", "\n")
    db = convert(text, sys.argv[2])
    raw = json.dumps(db, sort_keys=True, separators=(",", ":")).encode()
    (LIB / "open_xc2c.json.gz").write_bytes(gzip.compress(raw, 9, mtime=0))
    with (LIB / "open_xc2c.tsv").open("w", newline="") as stream:
        out = csv.writer(stream, delimiter="\t", lineterminator="\n")
        out.writerow(["family", "device", "part", "package", "speed", "macrocells", "ios", "inputs", "banks"])
        for device, d in db["devices"].items():
            chip = db["chips"][d["chip"]]
            for package, bond in sorted(d["packages"].items()):
                uses = list(db["bonds"][bond].values())
                for speed in d["speeds"]:
                    out.writerow(["CoolRunner-II", device, f"{device}-{speed}-{package}", package, speed,
                                  16 * chip["blocks"], sum(u.startswith("IOB_") for u in uses), uses.count("IPAD0"),
                                  1 + max(chip["banks"].values())])


if __name__ == "__main__":
    main()
