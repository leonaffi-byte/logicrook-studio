#!/usr/bin/env python3
"""Build OpenFPGA for Linux or WSL. Requires Yosys with both legacy synthesis passes."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.request

import openfpga_tables as tables

OPENFPGA = "f9ae535d0372c246075d1bb05a409adaed0135e7"
ROOT = Path(__file__).resolve().parents[1]


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, default=Path.home() / ".local/share/logicrook/openfpga-r3")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--database", type=Path, help="pinned Project Combine coolrunner2.txt")
    args = parser.parse_args()
    prefix = args.prefix.resolve()
    if prefix.exists():
        parser.error("choose a new --prefix")
    for tool in ("git", "cmake", "c++", "cargo", "yosys"):
        if not shutil.which(tool):
            parser.error(f"install {tool} before setup")
    version = subprocess.check_output(["yosys", "-Q", "-T", "-p",
                                       "help synth_greenpak4; help synth_coolrunner2"], text=True)
    if "No such command" in version or "synth_greenpak4 [options]" not in version:
        parser.error("use a Yosys with synth_coolrunner2 and synth_greenpak4, e.g. Ubuntu 24.04 Yosys 0.33")
    with tempfile.TemporaryDirectory(prefix="openfpga-") as tmp:
        work = Path(tmp)
        dbfile = args.database
        if dbfile is None:
            dbfile = work / "coolrunner2.txt"
            url = f"https://raw.githubusercontent.com/prjunnamed/prjcombine/{tables.COMBINE}/databases/coolrunner2.txt"
            with urllib.request.urlopen(url, timeout=90) as response:
                dbfile.write_bytes(response.read())
        db = tables.database(dbfile)
        tables.require(tables.pin_table(db) == (ROOT / "lib/coolrunner2.tsv").read_text(), "Pin table mismatch")
        run("git", "init", "-q", work)
        run("git", "fetch", "--depth=1", "https://github.com/azonenberg/openfpga.git", OPENFPGA, cwd=work)
        run("git", "checkout", "-q", "--detach", OPENFPGA, cwd=work)
        run("git", "submodule", "update", "--init", "--recursive", cwd=work)
        zia = work / "src/xc2bit/src/zia.rs"
        tables.populate(db, zia)
        tables.populate_parts(db, zia.parent)
        tables.require(hashlib.sha256(zia.read_bytes()).hexdigest() ==
                       "52fac75a56b2026e27d73c0948189a0ca5d5e1de728887d36d4f4bc18eb4e83e",
                       "Generated ZIA source mismatch")
        patch = ROOT / "lib/openfpga/slg46140.patch"
        patch_data = patch.read_bytes().replace(b"\r\n", b"\n")
        run("git", "apply", "--whitespace=nowarn", "-", input=patch_data, cwd=work)
        run("cmake", "-S", ".", "-B", "build", "-DBUILD_DOC=OFF", "-DBUILD_TESTS=OFF",
            "-DBUILD_RUST=OFF", "-DENABLE_HARDWARE_TOOLS=OFF", cwd=work)
        run("cmake", "--build", "build", "--target", "gp4par", "-j", str(args.jobs), cwd=work)
        binaries = [work / "build/bin/gp4par"]
        for package, names in (("xc2par", ["xc2par"]), ("xc2bit", ["xc2jedroundtrip", "xc2jeddump"])):
            src = work / "src" / package
            shutil.copyfile(ROOT / f"lib/openfpga/{package}.lock", src / "Cargo.lock")
            flags = [item for name in names for item in ("--bin", name)]
            run("cargo", "build", "--locked", "--release", "-j", str(args.jobs), *flags,
                cwd=src, env=dict(os.environ, CARGO_TARGET_DIR=str(src / "target")))
            binaries.extend(src / "target/release" / name for name in names)
        prefix.mkdir(parents=True)
        for exe in binaries:
            shutil.copy2(exe, prefix / exe.name)
        (prefix / "yosys").symlink_to(Path(shutil.which("yosys")).resolve())
        # The build adapter runs this decoder and Yosys proof on every image.
        verifier = prefix / "openfpga_verify.py"
        verifier.write_bytes((ROOT / "scripts/openfpga_verify.py").read_bytes().replace(b"\r\n", b"\n"))
        verifier.chmod(0o755)
        (prefix / "coolrunner2.txt").write_text(db)
        patched = hashlib.sha256(patch_data + bytes.fromhex(tables.PARTS_DIGEST)).hexdigest()
        (prefix / "revision").write_text(f"{OPENFPGA}\n{tables.DIGEST}\n{patched}\n")
    print("Installed open tools at", prefix)


if __name__ == "__main__":
    main()
