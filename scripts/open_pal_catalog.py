"""Rebuild the PAL order list from AMD 16492D/16490D and TI package tables."""
from pathlib import Path

def catalog():
    rows = []
    for count in (16, 20):
        for suffix in ("L8", "R4", "R6", "R8"):
            name = f"PAL{count}{suffix}"
            def add(code, package):
                rows.append(("Bipolar PAL", name, name + code, name, package))
            if count == 16:
                for grade in ("-5", "-7", "D/2"):
                    add(grade + "PC", "DIP20")
                    add(grade + "JC", "PLCC20")
                add("-7DC", "CERDIP20")
                add("-4JC", "PLCC28_16")
                for grade in ("B", "B-2", "A", "B-4"):
                    for ending, pkg in (("CN", "DIP20"), ("CNL", "PLCC20"), ("CJ", "CERDIP20")):
                        add(grade + ending, pkg)
            else:
                for grade in ("-5", "-7", "-10/2"):
                    add(grade + "PC", "DIP24")
                    add(grade + "JC", "PLCC28")
                add("-7DC", "CERDIP24")
                for grade in ("B-2", "B", "A"):
                    add(grade + "CNS", "DIP24")
                    add(grade + "CJS", "CERDIP24")
                    if grade == "B-2":
                        add(grade + "CFN", "PLCC28")
                    else:
                        add(grade + "CNL", "PLCC28_AB")
                continue
            # Cypress 1994 p. 2-14/15. Other speed/package codes duplicate AMD.
            for grade, pkg in (("-5DC", "CERDIP20"), ("-7DMB", "CERDIP20"),
                               ("-10DMB", "CERDIP20"), ("-7LMB", "LCC20"), ("-10LMB", "LCC20")):
                add(grade, pkg)
            cmos = "PALC16" + suffix
            for speed in (20, 30, 40):
                for pkg, code in (("CERDIP20", "DMB"), ("LCC20", "LMB"),
                                  ("LCC20", "QMB"), ("CERDIP20", "WMB")):
                    rows.append(("Cypress PALC", cmos, f"{cmos}-{speed}{code}", name, pkg))
            for speed in (25, 35):
                for variant in (cmos, cmos + "L"):
                    for code, pkg in (("PC", "DIP20"), ("WC", "CERDIP20"),
                                      ("VC", "SOJ20"), ("PI", "DIP20")):
                        if (code == "VC" and suffix == "R8") or (code == "PI" and variant != cmos):
                            continue
                        rows.append(("Cypress PALC", variant, f"{variant}-{speed}{code}", name, pkg))
    # Rows from the orderable part column only. Omit alternate markings.
    ti = {
        "16L8-15": "J", "16R4-15": "FKB JB WB",
        "16L8-20": "J FKB JB WB", "16R4-20": "FKB JB WB",
        "16R6-20": "FKB JB WB", "16R8-20": "FKB JB",
        "20R4-20": "JT JTB", "20R8-20": "JTB",
    }
    for grade, endings in ti.items():
        layout = "PAL" + grade.split("-")[0]
        for suffix in endings.split():
            pkg = {"FKB": "LCC20", "J": "CERDIP20", "JB": "CERDIP20", "WB": "FLAT20",
                   "JT": "CERDIP24", "JTB": "CERDIP24"}[suffix]
            rows.append(("TI TIBPAL", "TIB" + layout, "TIBPAL" + grade + "M" + suffix, layout, pkg))
    for code, endings in {
        "L8A-2": "FKB J JB", "L8A": "FKB J JB WB",
        "R4A-2": "FKB J", "R4A": "FKB J JB WB",
        "R6A": "FKB J JB", "R8A": "FKB J JB",
    }.items():
        for suffix in endings.split():
            pkg = {"FKB": "LCC20", "J": "CERDIP20", "JB": "CERDIP20", "WB": "FLAT20"}[suffix]
            rows.append(("TI PAL", "PAL16" + code[:3], "PAL16" + code + "M" + suffix,
                         "PAL16" + code[:2], pkg))
    return sorted(rows)


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1] / "lib/open_pal.tsv"
    path.write_bytes(("family\tdevice\tpart\tlayout\tpackage\n" +
                      "".join("\t".join(row) + "\n" for row in catalog())).encode())
