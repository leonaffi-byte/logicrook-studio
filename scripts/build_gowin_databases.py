#!/usr/bin/env python3
"""Build optional Gowin routing and multiplier timing graphs from pinned nextpnr and Apicula."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

from build_artix7_router import ROOT, SUFFIX, apply_patches, run, source
from build_gowin_packer import SOURCE, digest
from build_gowin_router import NEXT
from gowin_catalog import DIGESTS

GRAPHS = {
    "GW1N-1": ("gowin-gw1n-1", None),
    "GW1NZ-1": ("gowin-gw1nz-1", None),
    "GW5AT-60B": ("gowin-gw5at-60b", None),
    "GW5AST-138C": ("gowin-gw5ast-138c", None),
    "GW1N-4": ("gowin-gw1n-4", "0008-multiplier-delays.patch"),
    "GW1N-9": ("gowin-gw1n-9", "0008-multiplier-delays.patch"),
    "GW1N-9C": ("gowin-gw1n-9c", "0008-multiplier-delays.patch"),
    "GW1NS-4": ("gowin-gw1ns-4", "0008-multiplier-delays.patch"),
    "GW2A-18": ("gowin-gw2a-18", "0008-multiplier-delays.patch"),
    "GW2A-18C": ("gowin-gw2a-18c", "0008-multiplier-delays.patch"),

    "GW1N-2": ("gowin-1p5", "0003-gw1n2-no-pll.patch"),
    "GW5A-25A": ("gowin-25a", "0004-product-delays.patch"),
}


def build(work, args):
    die = args.die
    name = GRAPHS[die][1]
    patch = ROOT / "patches/nextpnr-gowin" / name if name else None
    pack = args.toolchain / "gowin-pack"
    if not (pack / "build.json").is_file():
        raise ValueError("Run scripts/build_gowin_packer.py first")
    record = json.loads((pack / "build.json").read_bytes())
    package = pack / "apycula"
    if (record["sources"] != SOURCE or digest(package / f"{die}.msgpack.xz") != DIGESTS[die]
            or any(digest(package / k) != v for k, v in record["files"].items() if k.endswith((".py", ".pyc")))):
        raise ValueError("Expected the pinned Apicula installation")
    src = source(work, "nextpnr", "YosysHQ/nextpnr", NEXT, args.nextpnr)
    if patch:
        apply_patches(src, [patch])
    tool = src / "himbaechel/uarch/gowin/gowin_arch_gen.py"
    assembler = args.bbasm
    if not assembler:
        assembler = work / ("bbasm" + SUFFIX)
        run(args.cxx, "-std=c++17", "-O2", src / "bba/main.cc", "-l" + args.boost, "-o", assembler, cwd=work)
    bba = work / f"{die}.bba"
    run(record["python"], "-I", "-S", "-B", "-c",
        "import sys,runpy; sys.path.insert(0,sys.argv.pop(1)); sys.argv.pop(0); "
        "runpy.run_path(sys.argv[0],run_name='__main__')",
        pack, tool, "-d", die, "-o", bba, cwd=work)
    stage = work / "stage"
    stage.mkdir()
    graph = stage / f"chipdb-{die}.bin"
    run(assembler, "-l", bba, graph, cwd=work)
    if graph.stat().st_size < 1024:
        raise ValueError("Invalid Gowin routing database")
    shutil.copyfile(src / "COPYING", stage / "nextpnr-COPYING.txt")
    shutil.copyfile(package / "LICENSE", stage / "Apicula-LICENSE.txt")
    manifest = dict(nextpnr=NEXT, apicula=DIGESTS[die], patch=digest(patch) if patch else None,
                    sha256=digest(graph))
    (stage / "build.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")
    return stage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--die", choices=GRAPHS, required=True)
    parser.add_argument("--toolchain", type=Path, default=ROOT / "gui/target/release/toolchain")
    parser.add_argument("--nextpnr", type=Path, help="existing Git repository with pinned nextpnr commit")
    parser.add_argument("--cxx", default="g++")
    parser.add_argument("--boost", default="boost_program_options-mt" if SUFFIX else "boost_program_options")
    parser.add_argument("--bbasm", type=Path, help="BBA assembler from the pinned nextpnr release")
    args = parser.parse_args()
    for name in ("toolchain", "nextpnr", "bbasm"):
        if path := getattr(args, name):
            setattr(args, name, path.resolve(strict=True))
    dest = args.toolchain / GRAPHS[args.die][0]
    if dest.exists() or dest.is_symlink():
        parser.error(f"Existing {dest}. Use a fresh toolchain directory.")
    with tempfile.TemporaryDirectory(dir=args.toolchain, prefix="gowin-graph-") as folder:
        build(Path(folder), args).rename(dest)
    print("Installed", dest)


if __name__ == "__main__":
    main()
