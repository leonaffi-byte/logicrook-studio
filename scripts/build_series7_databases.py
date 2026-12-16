#!/usr/bin/env python3
"""Build optional 7-series routing and I/O tables without modifying OpenXC7."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import urllib.request

import artix7_io
import kintex_layout
import series7_pins

from build_artix7_router import NEXT, ROOT, SUFFIX, apply_patches, run, source

XRAY = "8a0a5e656e49d292fd845bceab11401158aa2559"
META = "6a3545861879366eba686aabf45a447d1fc7dfcf"
PATCH = ROOT / "patches/nextpnr-artix7/generator-sparse-nodes.patch"
DIES = {"xc7s15": "spartan7", "xc7k480t": "kintex7"}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def stage(dest, src, xray, meta, chips, layouts=None):
    dest.mkdir()
    for folder, notice in [(src, "COPYING"), (xray, "LICENSE"), (meta, "COPYING")]:
        shutil.copyfile(folder / notice, dest / (folder.name + "-LICENSE.txt"))
    files = {}
    for die, path in chips.items():
        name = f"chipdb-{die}.bin"
        if path.stat().st_size < 1024:
            raise ValueError(f"Invalid database for {die}")
        shutil.copyfile(path, dest / name)
        files[name] = digest(dest / name)
    if "xc7s15" in chips:
        # Stock X-Ray includes the order codes but lacks the S15 tile map.
        # Keep its replacement in a separate search root for this fabric.
        directory = dest / "spartan7"
        directory.mkdir()
        for item in (xray / "spartan7").iterdir():
            if item.is_file():
                shutil.copyfile(item, directory / item.name)
            elif item.name in {"mapping", "xc7s15"} or item.name.startswith(("xc7s6", "xc7s15")):
                shutil.copytree(item, directory / item.name)
    record = dict(nextpnr=NEXT, xray=XRAY, meta=META, patch=digest(PATCH), files=files)
    if layouts is not None:
        if set(chips) == set(kintex_layout.MODELS):
            generator, families = kintex_layout, ["kintex7"]
        elif set(chips) == set(series7_pins.DIES):
            generator, families = series7_pins, series7_pins.MODELS
        else:
            raise ValueError("Incomplete database set")
        record["combine"] = artix7_io.REV
        record["generator"] = digest(Path(generator.__file__))
        for family in families:
            shutil.copytree(layouts / family, dest / family)
            for file in (dest / family).glob("*/*"):
                if file.name in {"part.yaml", "part.json", "package_pins.csv", "tilegrid.json"}:
                    files[file.relative_to(dest).as_posix()] = digest(file)
        (dest / "PROJECT-COMBINE.txt").write_text(
            f"Project Combine contributors (0BSD)\n{artix7_io.SOURCE}\n", encoding="utf8")
    (dest / "build.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf8")


def build(args, work):
    if args.extended_pins:
        devices = series7_pins.DIES
    elif args.kintex_layouts:
        devices = {die: "kintex7" for die in kintex_layout.MODELS}
    else:
        devices = {die: DIES[die] for die in args.die or DIES}
    src = source(work, "nextpnr", "openXC7/nextpnr", NEXT, args.nextpnr)
    apply_patches(src, [PATCH])
    families = sorted(set(devices.values()))
    paths = ["LICENSE", *families]
    if "kintex7" in families:
        # This upstream generator uses the Artix timing tables for Kintex.
        paths.append("artix7/timings")
    xray = source(work, "prjxray-db", "openXC7/prjxray-db", XRAY, args.xray, paths)
    meta = source(work, "nextpnr-xilinx-meta", "openXC7/nextpnr-xilinx-meta", META, args.meta,
                  ["COPYING", *families])
    layouts = None
    if args.kintex_layouts or args.extended_pins:
        if args.source:
            raw = args.source.read_bytes()
        else:
            with urllib.request.urlopen(artix7_io.SOURCE, timeout=120) as response:
                raw = response.read()
        layouts = work / "generated"
        if args.extended_pins:
            series7_pins.generate(layouts, xray, raw)
        else:
            kintex_layout.generate(layouts / "kintex7", xray / "kintex7", raw)
            shutil.copytree(xray / "artix7/timings", layouts / "artix7/timings")
    assembler = args.bbasm
    if assembler is None:
        assembler = work / ("bbasm" + SUFFIX)
        run(args.cxx, "-std=c++17", "-O2", src / "bba/main.cc", "-l" + args.boost,
            "-o", assembler, cwd=work)
    fpga = src / "himbaechel/uarch/xilinx"
    chips = {}
    for die, family in devices.items():
        bba = work / (die + ".bba")
        chips[die] = work / ("chipdb-" + die + ".bin")
        run(sys.executable, "-B", fpga / "gen/xilinx_gen.py", "--xray", (layouts or xray) / family,
            "--metadata", meta / family, "--device", die, "--constids", fpga / "constids.inc",
            "--bba", bba, cwd=work)
        run(assembler, "-l", bba, chips[die], cwd=work)
        bba.unlink()
    stage(work / "stage", src, xray, meta, chips, layouts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, default=ROOT / "gui/target/release/toolchain")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--die", action="append", choices=list(DIES), help="default: S15 and K480T")
    group.add_argument("--kintex-layouts", action="store_true",
                       help="build the separate K355T and K410T extension")
    group.add_argument("--extended-pins", action="store_true",
                       help="build full package graphs for S75/S100 and Z035/Z045")
    parser.add_argument("--source", type=Path, help="local copy of Project Combine virtex7.txt")
    for key in ("nextpnr", "xray", "meta"):
        parser.add_argument("--" + key, type=Path, help="existing git checkout with pinned commit")
    parser.add_argument("--bbasm", type=Path, help="existing BBA assembler from the pinned nextpnr")
    parser.add_argument("--cxx", default="g++")
    parser.add_argument("--boost", default="boost_program_options-mt" if SUFFIX else "boost_program_options")
    args = parser.parse_args()
    for name in ("nextpnr", "xray", "meta", "bbasm"):
        if value := getattr(args, name):
            setattr(args, name, value.resolve(strict=True))
    base = args.toolchain.resolve(strict=True)
    name = "xc7-kintex" if args.kintex_layouts else "xc7-extra"
    dest = base / ("xc7-pins" if args.extended_pins else name)
    if dest.exists() or dest.is_symlink():
        raise SystemExit(f"Refusing to overwrite {dest}. Build in a fresh toolchain directory.")
    with tempfile.TemporaryDirectory(dir=base, prefix="xc7-build-") as scratch:
        work = Path(scratch)
        build(args, work)
        (work / "stage").rename(dest)
    print(f"Installed {dest}")


if __name__ == "__main__":
    main()
