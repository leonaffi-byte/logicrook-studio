#!/usr/bin/env python3
"""Build the pinned native ispMACH 4000 fitter. No system installs."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "open_lc4k.zig"
ZIG = "0.17.1"
REVISIONS = {
    "Zig-LC4k": "1e32e187ec9946e7dd012370211fd5bce6d30c5b",
    "Zig-ConsoleHelper": "5e62f78e284b6c37e0a6e8e6d3526e2da6312b0d",
}
BINARY = "lr-lc4k.exe" if sys.platform == "win32" else "lr-lc4k"


def package_data(library):
    with (HERE.parent / "lib/open_lc4k.tsv").open() as f:
        layouts = sorted({r["layout"] for r in csv.DictReader(f, delimiter="\t")})
    result = {}
    for key in layouts:
        src = (library / "src/device" / (key + ".zig")).read_text(encoding="utf8")
        w, h = re.search(r"jedec_dimensions = Fuse_Range.init_from_dimensions\((\d+), (\d+)\)", src).groups()
        pads = re.findall(r'Pin\.init_(oe|io|clk|input)\(\d+, "(\w+)"', src)
        if len(dict((p, kind) for kind, p in pads)) != len(pads) or not any(k == "clk" for k, _ in pads):
            raise ValueError(f"invalid package metadata: {key}")
        result[key] = {"fuses": int(w) * int(h), "pads": {p: k for k, p in pads}}
    return result


def stamp(prefix):
    return dict(REVISIONS, zig=ZIG, bridge=hashlib.sha256(SOURCE.read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
                **{name: hashlib.sha256((prefix / name).read_bytes()).hexdigest() for name in (BINARY, "pads.json")})


def check(prefix):
    if json.loads((prefix / "revision.json").read_bytes()) != stamp(prefix):
        raise ValueError("outdated or incomplete ispMACH kit, choose a fresh prefix")


def compiler(tmp):
    for candidate in (["zig"], [sys.executable, "-m", "ziglang"]):
        if shutil.which(candidate[0]):
            r = subprocess.run(candidate + ["version"], capture_output=True, text=True)
            if r.returncode == 0 and r.stdout.strip() == ZIG:
                return candidate
    subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", "--only-binary=:all:",
                    "--target", tmp / "compiler", "ziglang==" + ZIG], check=True)
    return [tmp / "compiler/ziglang" / ("zig.exe" if sys.platform == "win32" else "zig")]


def setup(prefix):
    prefix = prefix.resolve()
    if prefix.exists():
        raise ValueError("choose a new prefix")
    prefix.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=prefix.parent) as work:
        tmp = Path(work)
        dst = tmp / "install"
        dst.mkdir()
        for name, rev in REVISIONS.items():
            folder = tmp / name
            url = f"https://github.com/bcrist/{name}.git"
            subprocess.run(["git", "init", "-q", folder], check=True)
            subprocess.run(["git", "fetch", "-q", "--depth=1", url, rev], cwd=folder, check=True)
            subprocess.run(["git", "checkout", "-q", "--detach", rev], cwd=folder, check=True)
            if subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=folder).decode().strip() != rev:
                raise ValueError(f"wrong revision of {name}")
            shutil.copyfile(folder / "license", dst / (name + ".LICENSE"))
        (dst / "pads.json").write_text(json.dumps(package_data(tmp / "Zig-LC4k")), encoding="ascii")
        subprocess.run(compiler(tmp) + ["build-exe", "-O", "ReleaseSmall", "-fllvm", "--stack", "16777216",
                       "--dep", "lc4k", f"-Mroot={SOURCE}", "--dep", "console", "-Mlc4k=Zig-LC4k/src/lc4k.zig",
                       "-Mconsole=Zig-ConsoleHelper/console.zig", "-femit-bin=install/" + BINARY], cwd=tmp, check=True)
        (tmp / "netlist").write_bytes(b"LC4032x_TQFP44 2 39 1 0 1 1 +p3\n")
        test = subprocess.run([dst / BINARY], cwd=tmp, check=True, capture_output=True)
        if b"pad 2 39 output_only positive [ +p3 ]" not in test.stderr:
            raise ValueError(f"unexpected JEDEC readback {test.stderr[:180]!r}")
        (dst / "revision.json").write_text(json.dumps(stamp(dst), indent=2), encoding="ascii")
        check(dst)
        dst.rename(prefix)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, required=True)
    setup(parser.parse_args().prefix)
