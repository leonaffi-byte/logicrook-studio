#!/usr/bin/env python3
"""Stage the suite's Apicula with native MessagePack, NumPy and CRC extensions."""
import argparse
import hashlib
import json
import py_compile
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from gowin_catalog import DIGESTS, ROOT

SOURCE = "0cce81d02beb711b0bcf755bb1c18f852275275740007e2c3f913031ee78cf86"
LICENSE = "849889cd7ca7f58c4f63bf0102b6939450726a2a12511eda59fe75497f2f5efa"
DEPENDENCIES = ["msgspec==0.23.0", "fastcrc==0.5.0", "numpy==2.4.1"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def precompile(package):
    """Keep Python's source checks enabled even in a read-only installation."""
    hashes = {}
    for source in sorted(package.glob("*.py")):
        path = Path(py_compile.compile(
            str(source), dfile="apycula/" + source.name, doraise=True, optimize=0,
            invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH))
        hashes[path.relative_to(package).as_posix()] = digest(path)
    return hashes


def install(source, dest, wheelhouse):
    files = sorted(source.glob("*.py"), key=lambda f: f.name.lower())
    sums = "".join(f"{p.name} {digest(p)}\n" for p in files)
    if hashlib.sha256(sums.encode()).hexdigest() != SOURCE:
        raise ValueError("Expected unmodified Apicula 924a00aff sources from OSS CAD Suite")
    notice = next((f for f in source.parent.glob("apycula-*.dist-info/licenses/LICENSE")
                   if digest(f) == LICENSE), None)
    if notice is None:
        raise ValueError("Apicula MIT notice not found")
    package = dest / "apycula"
    package.mkdir(parents=True)
    shutil.copyfile(notice, package / "LICENSE")
    for f in files:
        shutil.copyfile(f, package / f.name)
    for die, expected in DIGESTS.items():
        db = source / (die + ".msgpack.xz")
        if digest(db) != expected:
            raise ValueError(f"Unexpected Apicula data for {die}")
        shutil.copyfile(db, package / db.name)
    extra = ["--no-index", "--find-links", wheelhouse.resolve()] if wheelhouse else []
    subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                    "--only-binary=:all:", "--no-deps", "--target", dest, *extra, *DEPENDENCIES], check=True)
    bytecode = precompile(package)
    subprocess.run([sys.executable, "-I", "-B", "-S", "-c",
                    "import sys; sys.path.insert(0,sys.argv[1]); import fastcrc,msgspec,numpy,apycula.gowin_pack",
                    dest], check=True)
    record = dict(python=sys.executable, dependencies=DEPENDENCIES, sources=SOURCE,
                  files={p.name: digest(p) for p in package.iterdir() if p.is_file()} | bytecode)
    (dest / "build.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, required=True, help="OSS CAD Suite root")
    parser.add_argument("--toolchain", type=Path, default=ROOT / "gui/target/release/toolchain")
    parser.add_argument("--wheelhouse", type=Path, help="use only locally downloaded wheels")
    args = parser.parse_args()
    sources = list(args.suite.glob("lib/python*/site-packages/apycula"))
    if len(sources) != 1:
        raise SystemExit("Expected one Apicula installation in the specified OSS CAD Suite")
    root = args.toolchain.resolve(strict=True)
    folder = root / "gowin-pack"
    if folder.exists() or folder.is_symlink():
        raise SystemExit(f"Refusing to replace {folder}")
    with tempfile.TemporaryDirectory(dir=root, prefix="gowin-build-") as work:
        dest = Path(work) / "stage"
        install(sources[0], dest, args.wheelhouse)
        # Windows can briefly retain handles after the test import exits.
        for attempt in range(7):
            try:
                dest.rename(folder)
                break
            except PermissionError as exc:
                if (getattr(exc, "winerror", None) not in (5, 32) or attempt == 6
                        or folder.exists() or folder.is_symlink()):
                    raise
                time.sleep(0.05 * 2**attempt)
    print("Installed", folder)


if __name__ == "__main__":
    main()
