#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Generate lib/open_spld.tsv from the ordering pages of the makers' data books.

results/open-spld/README.md names the files and their SHA-256 values.
"""
import argparse
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "lib/open_spld.tsv"


def catalog():
    """Return sorted tuples of (family, device, part, layout, package, jedutil_type).

    A code is listed only if the named page prints it or prints the rule that forms it,
    and the same document shows the pinout of that package.
    """
    rows = []

    def add(family, device, part, layout, package, jedutil):
        rows.append((family, device, part, layout, package, jedutil))

    # 1. 20-pin combinational PALs. The two makers use different suffixes.
    for base in ("PAL10H8", "PAL10L8", "PAL12H6", "PAL12L6", "PAL14H4", "PAL14L4", "PAL16H2", "PAL16L2", "PAL16C1"):
        # MMI, AMD/MMI 1988 p. 5-56, pinouts pp. 5-57 and 5-58. There is no A grade.
        for suf, pkg in (("CN", "DIP20"), ("CJ", "CERDIP20"), ("CNL", "PLCC20"), ("CSG", "SOIC20")):
            add("Small PAL", base, base + suf, base, pkg, base)
        # National 1990 p. 2-13. Series A is not available in the V package.
        for grade in ("", "A", "A2"):
            for suf, pkg in (("NC", "DIP20"), ("JC", "CERDIP20"), ("VC", "PLCC20")):
                if (grade, suf) != ("A", "VC"):
                    add("Small PAL", base, base + grade + suf, base, pkg, base)

    # 2. 24-pin combinational PALs.
    for base in ("PAL12L10", "PAL14L8", "PAL16L6", "PAL18L4", "PAL20L2"):
        # MMI, AMD/MMI 1988 p. 5-147. CNL exists too, but its drawing names no pins.
        for suf, pkg in (("CNS", "DIP24"), ("CJS", "CERDIP24")):
            add("Small PAL", base, base + suf, base, pkg, base)
        # National 1990 p. 2-55, PLCC pinout p. 2-54.
        for grade in ("", "A"):
            for suf, pkg in (("NC", "DIP24"), ("JC", "CERDIP24"), ("VC", "PLCC28")):
                add("Small PAL", base, base + grade + suf, base, pkg, base)

    # 3. PAL20L10 and the exclusive-OR PALs.
    for base in ("PAL20L10", "PAL20X4", "PAL20X8", "PAL20X10"):
        fam = "Small PAL" if base == "PAL20L10" else "XOR PAL"
        # AMD 1990 p. 2-192, pinouts p. 2-191. Only the A grade is listed.
        for suf, pkg in (("CNS", "DIP24"), ("CJS", "CERDIP24"), ("CNL", "PLCC28_AB")):
            add(fam, base, f"{base}A{suf}", base, pkg, base)
        # National 1990 p. 2-72, PLCC pinout p. 2-70. The page lists no PLCC for the PAL20L10.
        for grade in ("", "A"):
            for suf, pkg in (("NC", "DIP24"), ("JC", "CERDIP24"), ("VC", "PLCC28")):
                if (base, suf) != ("PAL20L10", "VC"):
                    add(fam, base, base + grade + suf, base, pkg, base)

    # 4. AMD AmPAL18P8, AMD/MMI 1988 p. 5-203 with pinouts. AMD 1990 p. 2-99 repeats PC, DC and JC without Q.
    for grade in ("B", "A", "AL", "L", "Q"):
        for suf, pkg in (("PC", "DIP20"), ("DC", "CERDIP20"), ("DE", "CERDIP20"),
                         ("JC", "PLCC20"), ("LC", "LCC20"), ("LE", "LCC20")):
            add("Programmable-Polarity PAL", "AmPAL18P8", f"AMPAL18P8{grade}{suf}", "AMPAL18P8", pkg, "AMPAL18P8")

    # 5. PAL20RA10, AMD 1990 p. 2-155, pinouts p. 2-154. The two grades have different PLCC pinouts.
    #    3,210 fuses = GAL20RA10 without 64-bit UES.
    for grade, plcc in (("-20", ("CFN", "PLCC28")), ("", ("CNL", "PLCC28_AB"))):
        for suf, pkg in (("CNS", "DIP24"), ("CJS", "CERDIP24"), plcc):
            add("Async Registered PAL", "PAL20RA10", f"PAL20RA10{grade}{suf}", "PAL20RA10", pkg, "")

    # 6. ICT PEEL18CV8, ICT 1994 pp. 1-10 and 1-11. The -5 grade comes only in PLCC (p. 3-10).
    add("ICT PEEL", "PEEL18CV8", "PEEL18CV8J-5", "PEEL18CV8", "PLCC20", "18CV8")
    for suf, pkg in (("P", "DIP20"), ("J", "PLCC20"), ("S", "SOIC20")):
        for grade in ("-7", "-10", "-15", "-25"):
            add("ICT PEEL", "PEEL18CV8", f"PEEL18CV8{suf}{grade}", "PEEL18CV8", pkg, "18CV8")
        for grade in ("-10", "-15", "-25"):
            add("ICT PEEL", "PEEL18CV8", f"PEEL18CV8{suf}I{grade}", "PEEL18CV8", pkg, "18CV8")

    # 7. ICT PEEL22CV10A, ICT 1994 pp. 1-12 and 1-13, with the 5,828-fuse 22V10 JEDEC map.
    #    The -5 sheet (p. 3-37) is marked "Advanced", so that grade is left out.
    for suf, pkg in (("P", "DIP24"), ("J", "PLCC28"), ("S", "SOIC24")):
        for grade in ("-7", "-10", "-15", "L-15", "-25"):
            add("ICT PEEL", "PEEL22CV10A", f"PEEL22CV10A{suf}{grade}", "PEEL22CV10", pkg, "PAL22V10")
        for grade in ("-10", "-15", "-25"):
            add("ICT PEEL", "PEEL22CV10A", f"PEEL22CV10A{suf}I{grade}", "PEEL22CV10", pkg, "PAL22V10")

    # 8. Signetics FPLAs. In these codes A is a PLCC and I a ceramic DIP.
    for part, dev, pkg in (
        ("N82S153N", "82S153", "DIP20"),      # Signetics 1981 p. 63
        ("N82S153F", "82S153", "CERDIP20"),
        ("S82S153F", "82S153", "CERDIP20"),
        ("PLS153N", "PLS153", "DIP20"),       # Signetics 1987 p. 4-11
        ("PLS153AN", "PLS153A", "DIP20"),     # Signetics 1987 p. 4-17, a faster device
        ("PLS153AA", "PLS153A", "PLCC20"),
    ):
        add("Signetics FPLA", dev, part, "PLS153", pkg, "PLS153")
    for num in ("100", "101"):
        for part, pkg in (
            (f"N82S{num}N", "DIP28"),         # Signetics 1981 p. 3, and p. 17 of the 1977 book for I
            (f"N82S{num}F", "CERDIP28"),
            (f"N82S{num}I", "CDIP28"),
            (f"S82S{num}F", "CERDIP28"),
            (f"S82S{num}I", "CDIP28"),
        ):
            add("Signetics FPLA", f"82S{num}", part, f"PLS{num}", pkg, f"82S{num}")
        for part, pkg in ((f"PLS{num}N", "DIP28"), (f"PLS{num}A", "PLCC28")):  # Signetics 1987 pp. 6-4 and 6-5
            add("Signetics FPLA", f"PLS{num}", part, f"PLS{num}", pkg, f"PLS{num}")

    return sorted(rows, key=lambda r: (r[0], r[1], r[2]))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    rows = catalog()
    header = ["family", "device", "part", "layout", "package", "jedutil"]
    if args.check:
        with OUT.open() as f:
            actual = [tuple(r.values()) for r in csv.DictReader(f, delimiter="\t")]
        if actual != rows:
            raise SystemExit("lib/open_spld.tsv is out of date")
        print(f"Verified {len(rows)} SPLD order codes")
        return
    with OUT.open("w", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)
    print(f"Wrote {len(rows)} SPLD order codes across {len({r[1] for r in rows})} devices and {len({r[3] for r in rows})} layouts")


if __name__ == "__main__":
    main()
