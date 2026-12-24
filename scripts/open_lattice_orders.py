#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Regenerate iCE40 and MachXO ordering tables from published package data.

Download https://www.latticesemi.com/api/document/download?id=NUMBER under
its numeric name. PyMuPDF and openpyxl are needed only for regeneration.
"""
import argparse
import csv
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
# SHA-256, one-based pages of the ordering tables. Exclude revision histories.
SOURCES = {
    49312: ("4f79ef6843e84939a632790807752c64b3121b3942d1bfc6cc8ba2735462ed14", [45, 46]),
    50152: ("bb4ee0a474aacee040b9f221ed8f48063aa020868fa582923d33e84e4b893a65", [30]),
    50666: ("34bd7fd7a0a84e5007e1e71ef289186f86df03918743710532dcbe2ba2ae140a", [39, 40]),
    50945: ("dc40607881fe2d6aa4772c1fa69fc3343caf4507c35c2b364cd303c127e66d89", [37]),
    51968: ("2ef891342e6bc31ebbdf1d3bef1fafaa2299a3a3ec66dab00ffc7f57d8547cc6", [43]),
    38834: ("091eacf681cd78a6cdd667909e82a91a89065866208906865bc9b70607eff9df", [105, 106]),
    50121: ("4f4fc6f3433ed8058b83ab12fdb5bec787b92efc7ea775d50f15db536ccacaee", [83, 84, 86, 87, 88]),
    52590: ("a473c524f2840617544487c957a4baaef7ecc4327380fdc30d6326c224ac46f7", [87]),
    49391: ("8221e88134ec3cfc6784e4258986eec92de6a78776c2a43469109592ab23046b", []),
}


def check_lp384(data, icebox):
    import openpyxl
    sheet = openpyxl.load_workbook(BytesIO(data), read_only=True)["Pinout"]
    chip = (icebox / "chipdb-384.txt").read_text()

    def pins(package):
        lines = chip.split(f".pins {package}\n")[1].split("\n\n")[0].splitlines()
        return {p: xyz for p, *xyz in map(str.split, lines)}

    # Match each available qn32 pin to the SG32 row with that number,
    # then compare its location with the same pad in the CM49 column.
    reference = pins("cm49")
    qfn = pins("qn32")
    checked = set()
    for _, _, _, sg, _, cm in sheet.values:
        if str(sg) in qfn:
            if reference.get(str(cm)) != qfn[str(sg)] or sg in checked:
                raise ValueError(f"Inconsistent SG32 pad at pin {sg}")
            checked.add(sg)
    if len(checked) != 21 or len(checked) != len(qfn):
        raise ValueError("Incomplete SG32 map")


def generate(documents, icebox):
    import fitz
    with (ROOT / "lib/devices.tsv").open(encoding="utf8") as f:
        models = {r["device"].upper(): r for r in csv.DictReader(
            (line for line in f if not line.startswith("#")), delimiter="\t") if r["flow"] == "ice40"}
    with (ROOT / "lib/lattice_parts.tsv").open() as f:
        orders = {code: r for r in csv.DictReader(f, delimiter="\t") for code in r["codes"].split(",")}
    ice, sizes = {}, {}
    xo = ["device\tdie\tpackage\tpart\trouter"]
    for num, (digest, pages) in SOURCES.items():
        data = (documents / str(num)).read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"Unexpected revision of document {num}")
        if num == 49391:
            check_lp384(data, icebox)
            continue
        with fitz.open("pdf", data) as doc:
            text = "\n".join(doc[i - 1].get_text() for i in pages).upper()
        for code, count in re.findall(r"^(ICE[45]\w+-[A-Z]+\d+\w*)\s+([\d,]+)\s+", text, re.M):
            model, suffix = code.split("-")
            row = models[model]
            cells = int(count.replace(",", ""))
            if sizes.setdefault(model, cells) != cells:
                raise ValueError(f"Inconsistent cell count for {code}")
            pkg = re.sub(r"I?TR(?:50|1K)?$|I$", "", suffix).lower()
            if pkg == "sg32" and model == "ICE40LP384":
                pkg = "qn32"
            if pkg not in row["packages"].split(",") and pkg in ("swg16", "swg25"):
                pkg += "tr"
            if pkg not in row["packages"].split(","):
                raise ValueError(f"Unknown routing package for {code}")
            ice.setdefault((row["device"], row["die"], pkg, cells), []).append(code)

        for router, reel in re.findall(r"^(LCMXO\w+-\d+\w+-\dU[TW]G\d+[CI])(TR\w*)\b", text, re.M):
            # In the XO2 PDF the superscript note number touches the code.
            if num == 38834:
                reel = {"TR1": "TR", "TR503": "TR50", "TR1K2": "TR1K"}[reel]
            if reel not in ("TR", "TR50", "TR1K"):
                raise ValueError(f"Unexpected packing suffix {reel}")
            r = orders[router]
            xo.append("\t".join((r["device"], r["die"], r["package"], router + reel, router)))
    if sum(map(len, ice.values())) != 112 or len(xo) != 51:
        raise ValueError("Incomplete order list")
    groups = ["device\tdie\tpackage\tlogic_cells\tcodes"]
    for (model, die, package, cells), codes in sorted(ice.items()):
        groups.append(f"{model}\t{die}\t{package}\t{cells}\t{','.join(codes)}")
    return {"ice40": groups, "wlcsp": xo}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("documents", type=Path)
    parser.add_argument("icebox", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for name, lines in generate(args.documents, args.icebox).items():
        path = ROOT / f"lib/open_lattice_{name}.tsv"
        text = "\n".join(lines) + "\n"
        if args.check:
            if path.read_text() != text:
                raise SystemExit(f"Stale table {path}")
        else:
            path.write_bytes(text.encode("ascii"))
        print(path.name, len(lines) - 1)
