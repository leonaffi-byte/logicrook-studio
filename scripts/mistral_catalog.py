"""Generate the Cyclone V part and pin tables from a pinned Mistral checkout.

    python scripts/mistral_catalog.py --mistral WORK/mistral [--check]

The verified builds in results/cyclonev decide the support flags.
"""
import argparse
import csv
import hashlib
from pathlib import Path
import re
import subprocess

from build_mistral import MISTRAL

ROOT = Path(__file__).resolve().parents[1]
PROTECTED = ("config", "jtag", "hps", "hssi")
# No other published Mistral file is used. Digests are of LF-normalized text.
DIES = ("e50f", "gx25f", "gt75f", "gt150f", "gt300f", "sx50f", "sx120f")
BALLS = {"f17": 256, "f23": 484, "f27": 672, "f31": 896, "f35": 1152, "u15": 324,
         "u19": 484, "u23": 672, "m11": 301, "m13": 383, "m15": 484}
DEVICE_COLUMNS = ("family device aliases flow nextpnr yfam speed die packages tried status build check "
                  "formal timer timing_source blocked_on limits evidence").split()
LIMITS = ("Fixed 3.3 V LVTTL. Explicit fabric pins. M10K and MLAB subset, tri-state and bidirectional pads. "
          "Multipliers use logic. No PLL, HPS, transceivers, speed-grade timing or hardware validation.")


def fields(words):
    return dict(w.split(":", 1) for w in words if ":" in w)


def read_text(source, name):
    return (source / "data" / name).read_bytes().replace(b"\r\n", b"\n")


def load(source):
    digests, variants, parts = {}, {}, []
    raw = read_text(source, "models.txt")
    digests["models.txt"] = hashlib.sha256(raw).hexdigest()
    for line in raw.decode().splitlines():
        kind, name, *rest = line.split()
        info = fields(rest)
        if kind == "variant":
            variants[name] = info
        elif not name.endswith("ES"):  # Engineering samples were never production parts.
            v = variants[info["v"]]
            assert name.startswith("5C") and info["pkg"].upper() in name
            parts.append(dict(part=name, variant=info["v"], die=v["die"], package=info["pkg"].upper(),
                              idcode=v["idcode"], alm=int(v["alm"]), m10k=int(v["memory"]) // 10240,
                              gpio=int(info["gpio"])))
    pins = {}
    for die in DIES:
        name = f"{die}-pkg.txt"
        raw = read_text(source, name)
        digests[name] = hashlib.sha256(raw).hexdigest()
        for line in raw.decode().splitlines():
            words = line.split()
            if not line.startswith(" "):
                group = pins.setdefault((die, words[0].upper()), {k: [] for k in ("io", *PROTECTED, "other")})
                continue
            ball, info = words[2], fields(words[3:])
            assert re.fullmatch(r"[A-Z]{1,2}[0-9]{1,2}", ball)
            if "gpio" not in info:
                kind = "other"
            elif "hssi_input" in info or "hssi_output" in info:
                # Mistral gives these balls GPIO coordinates, but they are not GPIO.
                kind = "hssi"
            elif "jtag" in info:
                kind = "jtag"
            elif "dedicated_programming_pad" in info:
                kind = "config"
            elif "hps" in words or die.startswith("sx") and info["ioblock"][0] in "67":
                kind = "hps"
            else:
                kind = "io"
            group[kind].append(ball)
    for (die, package), group in pins.items():
        balls = [b for names in group.values() for b in names]
        assert len(balls) == len(set(balls)) == BALLS[package.lower()], (die, package, len(balls))
    for p in parts:
        group = pins[p["die"], p["package"]]
        # Mistral counts one SoC pad fewer than its package tables list.
        soc = p["die"].startswith("sx")
        assert len(group["io"]) + len(group["hps"]) == p["gpio"] + soc, p
    return parts, pins, digests


def device_rows(parts):
    records = set()
    for name in ("builds.csv", "parts.csv"):
        path = ROOT / "results/cyclonev" / name
        if path.is_file():
            with path.open(newline="", encoding="utf-8") as stream:
                records |= {r["part"] for r in csv.DictReader(stream)
                            if r["post_route"] == r["formal"] == "pass"}
    groups = {(p["idcode"], p["package"]) for p in parts if p["part"] in records}
    for p in parts:
        tested = p["part"] in records
        related = (p["idcode"], p["package"]) in groups
        flag = "yes" if tested else "same" if related else "no"
        yield dict(family="Cyclone V", device=p["part"], aliases="-", flow="cyclonev", nextpnr=p["part"],
                   yfam="cyclonev", speed="-", die=p["die"], packages=p["package"],
                   tried=p["package"] if tested else "-", status="checked" if related else "untried",
                   build=flag, check=flag, formal=flag, timer=flag,
                   timing_source="Experimental Mistral estimate", blocked_on="-", limits=LIMITS,
                   evidence="results/cyclonev/README.md")


def table(rows, columns, comment=""):
    return (comment + "\t".join(columns) + "\n"
            + "".join("\t".join(str(r[c]) for c in columns) + "\n" for r in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mistral", type=Path, required=True)
    parser.add_argument("--check", action="store_true", help="compare instead of writing")
    args = parser.parse_args()
    source = args.mistral.resolve()
    head = subprocess.check_output(["git", "-c", f"safe.directory={source.as_posix()}", "-C", source,
                                    "rev-parse", "HEAD"], text=True).strip()
    if head != MISTRAL:
        parser.error(f"Expected Mistral {MISTRAL}, found {head}")
    parts, pins, digests = load(source)
    note = ("# Generated by scripts/mistral_catalog.py from Ravenslofty/mistral " + MISTRAL + ".\n"
            "# Copyright (c) 2020-2021, Olivier Galibert. BSD-3-Clause, see results/cyclonev/LICENSE.mistral.\n"
            + "".join(f"# {n} sha256 {h}\n" for n, h in digests.items()))
    pin_rows = [dict(die=d, package=p, kind=k, pins=",".join(sorted(g[k], key=lambda b: (len(b.rstrip("0123456789")), b))))
                for (d, p), g in sorted(pins.items()) for k in ("io", *PROTECTED) if g[k]]
    outputs = {
        "cyclonev.tsv": table(device_rows(parts), DEVICE_COLUMNS),
        "cyclonev_parts.tsv": table(parts, ("part", "variant", "die", "package", "idcode", "alm", "m10k", "gpio"), note),
        "cyclonev_io.tsv": table(pin_rows, ("die", "package", "kind", "pins"), note),
    }
    for name, text in outputs.items():
        path = ROOT / "lib" / name
        if args.check:
            assert path.read_bytes() == text.encode(), f"{name} differs from the generator"
        else:
            path.write_bytes(text.encode())
    print(f"{len(parts)} parts, {len({(p['die'], p['package']) for p in parts})} package layouts, "
          f"{len({(p['idcode'], p['package']) for p in parts})} image groups")


if __name__ == "__main__":
    main()
