#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Regenerate extra MachXO3LF order codes and pad translations from public BSDL."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
# Lattice document IDs. Keep the files as downloaded, named by numeric ID.
HASHES = {
    51019: "076f5fb93530ba335226eb5bf4ddfc9692cdf15296e4d16d06c0cfba77eabe5b",
    51021: "ac6c478e86673c524e44d550e61799c3b1801f86ed5178809e4c7e1f643fd21f",
    51022: "97d3156cf593ea08e88bd4e05d191455823ed827391c234aa6de0740c1e2ee5d",
    51024: "c7027a599c2daf395dc7c427708606feae7e9f81110b81cfd06bdce6b76d003d",
    51027: "178bad75331520472cc84391f8f008b2d551d491badf171032334e6ba7a574a2",
    51028: "ed76fbe652dad410e55f86bb6643469ba142edaa1a3873458d3aa3c9e25b35ee",
    51030: "e6a63c828e66b4bcf690691135835b2ac4b370acb7f07b91b5c6f5ae07704166",
    51034: "aafe4c8e873b6a82c830b70e6922217ec7f21946849138a94f44ab61e18339ad",
    51035: "8ca60b68822009457377139ec1b381581d3698c761d5183e25afe767f3745e76",
    54396: "ea6078bf633a50a6582d42db31e72732dba3b71d00b6347f2b3b7ebe76c74120",
    54397: "58d6cb9e524ca26bc41fcd8fee26a0d47f18faf1bd5e95cde79a7f561188aa0e",
    54398: "7835867ac23ed6afed0ce62b65a5b9a2778f9c79add45631dc48af0d62ada57a",
    54399: "be42af5e5fed50b34873f32d85d9ad5b064832e49863544a2392e30a78a705b5",
}


def identity(text):
    field = re.search(r"IDCODE_REGISTER[^;]+;", text)[0]
    bits = "".join(re.findall(r'"([01]+)"', field))
    if len(bits) != 32:
        raise ValueError("Unknown or incomplete IDCODE")
    return f"0x{int(bits, 2):08x}"


def pads(text):
    chain = re.search(r"BOUNDARY_LENGTH.*is (\d+)", text)[1]
    cells = {site: index for index, site in re.findall(
        r'"(\d+) \(BC_7,\s*(P[LTRB]\d+[A-D]),\s*bidir', text)}
    return {site: (ball, chain, cells[site]) for site, ball in re.findall(
        r'"\s*(P[LTRB]\d+[A-D])\s*:\s*(\w+)', text) if site in cells}


def generate(src, trellis):
    for num, digest in HASHES.items():
        if sha256((src / str(num)).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected BSDL revision for {num}")
    orders = ["device\tdie\tpackage\tpart\trouter\tidcode"]
    pins = ["die\tpackage\tpin\trouter_pin\tsite\tbank\tbel"]
    emitted = {}
    existing = (ROOT / "lib/lattice_parts.tsv").read_text().split()
    existing = {code for row in existing for code in row.split(",")}

    def add(model, variant, die, package, suffix, router, idcode, auto=False):
        for grade, temp in ([("5", "E")] if auto else
                            [(g, t) for g in "65" for t in "CI"]):
            part = f"{model}{variant}-{grade}{suffix}{temp}"
            proxy = router.format(g=grade, t="I" if auto else temp)
            if proxy not in existing or part in existing:
                raise ValueError(f"Invalid proxy or duplicate target {part}, {proxy}")
            orders.append("\t".join((model, die, package, part, proxy, idcode)))

    def doc(num):
        return (src / str(num)).read_text(encoding="ascii")

    add("LCMXO3LF-640", "E", "LCMXO3-1300", "CSFBGA121", "MG121",
        "LCMXO3L-640E-{g}MG121{t}", identity(doc(51019)))
    for size, fabric, count, num in [(1300, 2100, 256, 51022), (2100, 2100, 256, 51027),
                                     (2100, 4300, 324, 51028), (4300, 4300, 256, 51034),
                                     (4300, 4300, 324, 51035)]:
        add(f"LAMXO3LF-{size}", "E", f"LCMXO3-{fabric}", f"CABGA{count}", f"BG{count}",
            f"LCMXO3LF-{size}C-5BG{count}I", identity(doc(num)), True)

    for size, num, ref in [(640, 54396, 51019), (1300, 54397, 51021),
                           (2100, 54398, 51024), (4300, 54399, 51030)]:
        fabric = max(size, 1300)
        die = f"LCMXO3-{fabric}"
        reference = pads(doc(ref))
        db = json.loads((trellis / "MachXO3" / die / "iodb.json").read_text())
        package = "CSFBGA121" if fabric == 1300 else "CABGA256"
        bonds = db["packages"][package]
        proxy = ("LCMXO3L-640E-{g}MG121{t}" if size == 640 else
                 "LCMXO3LF-1300E-{g}MG121{t}" if size == 1300 else
                 f"LCMXO3LF-{size}C-{{g}}BG256{{t}}")
        with ZipFile(src / str(num)) as z:
            for name in sorted(z.namelist()):
                if not name.endswith(".bsm"):
                    continue
                variant, pkg = Path(name).stem.split("_")[-2:]
                # The 1300C file lists a 2100 die ID but a 1300 boundary chain.
                if variant == "1300C":
                    continue
                suffix = {"TQFP100": "TG100", "CSFBGA132": "MG132"}[pkg]
                data = z.read(name).decode("ascii")
                target = pads(data)
                mapping = []
                for site, (pin, chain, index) in sorted(target.items()):
                    if site not in reference:
                        continue
                    ball, length, cell = reference[site]
                    if (chain, index) != (length, cell) or ball not in bonds:
                        continue
                    loc = bonds[ball]
                    x, y, pio = loc["col"], loc["row"], loc["pio"]
                    if site[2:] != f"{y if site[1] in 'LR' else x+1}{pio}":
                        raise ValueError(f"Unexpected pad {site} for {ball} on {die}")
                    meta = next(m for m in db["pio_metadata"] if loc.items() <= m.items())
                    if re.search(r"JTAG|PROGRAM|INITN|DONE|TCK|TDI|TDO|TMS|CFG|SPI|SN|MCLK|SCL|SDA", meta.get("function", "")):
                        continue
                    mapping.append(f"{die}\t{pkg}\t{pin}\t{ball}\t{site}\t{meta['bank']}\tX{x}/Y{y}/PIO{pio}")
                if not mapping or mapping != emitted.setdefault((die, pkg), mapping):
                    raise ValueError(f"Empty or conflicting translation for {name}")
                for prefix in ["LC", "LA"]:
                    add(f"{prefix}MXO3LF-{size}", variant[-1], die, pkg, suffix, proxy,
                        identity(data), prefix == "LA")
    for rows in emitted.values():
        pins.extend(rows)
    return {"machxo": orders, "machxo_pins": pins}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("documents", type=Path)
    parser.add_argument("trellis", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for name, rows in generate(args.documents, args.trellis).items():
        path = ROOT / f"lib/open_lattice_{name}.tsv"
        data = "\n".join(rows) + "\n"
        if args.check:
            if path.read_text() != data:
                raise SystemExit(f"Stale {path}")
        else:
            path.write_bytes(data.encode())
        print(path.name, len(rows) - 1)
