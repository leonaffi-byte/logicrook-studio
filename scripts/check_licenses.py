"""Check the source license inventory offline. This does not approve binary distribution."""
import csv
from pathlib import Path
import re
import tomllib

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    with (ROOT / "licenses" / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def check():
    with (ROOT / "gui/Cargo.toml").open("rb") as file:
        studio_license = tomllib.load(file)["package"]["license"]
    if studio_license != "MPL-2.0" or not (ROOT / "LICENSE").read_bytes().startswith(
            b"Mozilla Public License Version 2.0"):
        raise SystemExit("Check the Studio license and Cargo metadata")
    ip_license = (ROOT / "lib/ip/LICENSE").read_bytes()
    if not ip_license.startswith(b"ISC License") or ip_license != (ROOT / "licenses/ISC.txt").read_bytes():
        raise SystemExit("The original ISC notice and IP library license must match")
    locked = {}
    for location in ("gui/Cargo.lock", "patches/prjoxide/Cargo.lock"):
        with (ROOT / location).open("rb") as file:
            for pkg in tomllib.load(file)["package"]:
                if "source" in pkg:
                    key = (pkg["name"], pkg["version"], pkg["checksum"])
                    locked.setdefault(key, []).append(location)
    rust = load("rust.csv")
    recorded = {(r["crate"], r["version"], r["checksum"]): r["lockfiles"].split() for r in rust}
    if len(recorded) != len(rust) or recorded != locked:
        raise SystemExit("Update licenses/rust.csv against both lockfiles and inspect new crates")
    required = {"gui/assets/fonts/Inter-OFL.txt", "gui/assets/fonts/JetBrainsMono-OFL.txt",
                "designs/vox_ul1k/LICENSE", "patches/nextpnr-artix7/yosys-dsp-COPYING.txt",
                # Libraries inside the packaged tools, and the Tcl notice that windows_notices.py adds
                "licenses/notices/yosys-libs.txt", "licenses/notices/yosys-abc-libs.txt",
                "licenses/notices/nextpnr-libs.txt", "licenses/notices/boost.txt", "licenses/notices/tcl.txt"}
    for row in rust:
        if not row["declared_license"]:
            raise SystemExit(f"Missing license for {row['crate']}")
        if row["supplement"]:
            required.add("licenses/" + row["supplement"])
        elif not row["crate_notices"] and (row["crate"], row["version"]) not in {
                ("dispatch", "0.2.0"), ("r-efi", "5.3.0"), ("r-efi", "6.0.0")}:
            raise SystemExit(f"Review the missing notice for {row['crate']}")
    recipe = (ROOT / "scripts/fetch_sources.sh").read_text(encoding="utf-8")
    pins = dict(re.findall(r"(?m)^([A-Z0-9_]+)=([a-f0-9]{40})\b", recipe))
    sources = {r["path"]: r for r in load("upstreams.csv")}
    for name, key in (("yosys", "YOSYS070"), ("icestorm", "ICESTORM"),
                      ("prjtrellis", "TRELLIS_REV"), ("prjoxide", "OXIDE_REV"),
                      ("nextpnr", "NEXTPNR"), ("mimalloc", "MIMALLOC_REV")):
        if sources[name]["revision"] != pins[key]:
            raise SystemExit(f"Review new upstream license and submodules for {name}")
    for row in sources.values():
        if row["local_copy"]:
            required.add("licenses/" + row["local_copy"])
    for name in sorted(required):
        if not (ROOT / name).is_file() or not (ROOT / name).read_bytes().strip():
            raise SystemExit(f"Missing notice {name}")
    print(f"Checked {len(rust)} locked crate versions, {len(sources)} Git inventory entries "
          f"and {len(required)} notice files")


if __name__ == "__main__":
    check()
