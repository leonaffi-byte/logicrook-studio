# SPDX-License-Identifier: MPL-2.0
"""Import Project Combine (0BSD) and verify the TORC null configurations."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from open_virtex_tables import parse, need, REVISION
from open_spartan3_tables import joined, compact, known_bits

ROOT = Path(__file__).resolve().parents[1]
URL = f"https://raw.githubusercontent.com/prjunnamed/prjcombine/{REVISION}/databases/virtex2.txt"
SHA = "1e732cc4226bc066748a0244327c2bc95793896850475dcd843b89b1db2c2329"


def convert(raw):
    need(hashlib.sha256(raw).hexdigest() == SHA, "unexpected Project Combine database")
    root = parse("\n".join(joined(raw.decode())))
    holes, tables = {}, {}
    for name, body in root:
        if name.startswith("chip "):
            holes[name[5:]] = [list(map(int, re.findall(r"\d+", k))) for k, _ in body if k.startswith("ppc ")]
            body[:] = [(k, v) for k, v in body if not k.startswith(("row_pci ", "ppc "))]
        if name.startswith("intdb"):
            for key, items in body:
                if key.startswith("tile_slot"):
                    items[:] = [(k, v) for k, v in items if not k.startswith(
                        ("tile_class GIGABIT10", "tile_class GLOBAL", "tile_class PPC_W", "tile_class CNR_",
                         "tile_class PPC_E", "tile_class PCI", "tile_class INTF_PPC"))]
                if key == "table IOB_DATA":
                    for row, values in items:
                        if row.startswith("row "):
                            tables[row[4:]] = {k: int(v, 2) for k, v in
                                               (s.split(" = ") for s, _ in values or [])}
    db = compact(root)
    db["tables"] = tables
    for key, chip in db["chips"].items():
        chip["ppc"] = holes[key]
    db["devices"] = {k: v for k, v in db["devices"].items() if re.fullmatch(r"xc2vp?\d+", k)}
    db["source"] = dict(url=URL, revision=REVISION, sha256=SHA, license="0BSD")
    return db


def generate(db, folder, out):
    from open_virtex2_codec import load, rebuild
    manifest = ROOT / "results/open-virtex2/vendor_images.tsv"
    hashes = {a: b for a, b, _ in (line.split("\t") for line in manifest.read_text().splitlines()[1:])}
    rows = ["family\tdevice\tpart\tpackage\tluts\tios\tclocks\tblock_rams\tspeeds"]
    used, bonds, chips = set(), set(), set()
    for name, device in db["devices"].items():
        file = folder / (name + ".debug.bit")
        raw = file.read_bytes()
        need(hashlib.sha256(raw).hexdigest() == hashes[file.name], f"{file}: unexpected SHA-256")
        decoded = load(raw, db)
        g, frames, fields, debug, _ = decoded
        need(g.device == name and debug and fields["a"] == name + ".null.ncd", f"{file}: not a null design")
        need(rebuild(decoded) == raw and not any(frames), f"{file}: expected an all-zero frame array")
        used.update(t.kind for t in g.tiles)
        chips.add(device["chip"])
        device["reference"] = hashes[file.name]
        luts = 8 * sum(t.kind == "CLB" for t in g.tiles)
        family = "Virtex-II Pro" if name.startswith("xc2vp") else "Virtex-II"
        for pkg, bond in sorted(device["bonds"].items()):
            bonds.add(bond)
            pads = [p for p in db["bonds"][bond]["pins"].values() if p.startswith("IOB_")]
            need(all(p in g.pads for p in pads), f"{name}-{pkg}: unknown pad")
            rows.append("\t".join(map(str, (family, name.upper(), f"{name}-{pkg}".upper(), pkg.upper(),
                                            luts, len(pads), 16, g.brams, ",".join(device["speeds"][pkg])))))
    for key, names in (("tiles", used), ("bonds", bonds), ("chips", chips)):
        db[key] = {k: db[key][k] for k in sorted(names)}
    # The processor and transceiver interconnect can pass general wires.
    # Preserve the input selectors and inverters, and every GT configuration bit.
    db["protected"] = {}
    for name, tile in db["tiles"].items():
        if name in ("INT_PPC", "INT_GT_CLKPAD"):
            tile = {**tile, "switch": [], "mux": [
                m for m in tile["mux"] if db["wires"][m[0]].startswith("IMUX_")]}
        elif not name.startswith(("GIGABIT_", "INTF_GT_")):
            continue
        db["protected"][name] = f"{known_bits(tile):x}"
    db["blank"] = dict.fromkeys(sorted(used), "0")
    data = json.dumps(db, separators=(",", ":"), sort_keys=True).encode()
    (out / "open_virtex2.json.gz").write_bytes(gzip.compress(data, 9, mtime=0))
    (out / "open_virtex2.tsv").write_text("\n".join(rows) + "\n", newline="\n")
    print(len(db["devices"]), "dies,", len(rows) - 1, "pairs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--references", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "lib")
    args = parser.parse_args()
    generate(convert(args.database.read_bytes()), args.references, args.out)
