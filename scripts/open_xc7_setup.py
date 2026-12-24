#!/usr/bin/env python3
"""Install a separate, pinned VC707 open toolchain on Windows/WSL or x86-64 Linux."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

DB = "https://github.com/openXC7/database-virtex7/releases/download/device-db-2026-07-14/"
DIST = "https://github.com/openXC7/distribution/releases/download/2026-12-23/"
ROUTER = "https://codeload.github.com/openXC7/nextpnr-xilinx/tar.gz/b649145a8d9edec68d7d15dac1762c3a32d2adc7"
HOSTS = {"win32": ("windows-amd64", "126bd59193dadb43d56640e214149c1e9d44155fdab394a9acffa1ed250aaf89"),
         "linux": ("linux-x86-64", "7bc58275797da1362ee26b1b3ad61e1d3fc168dcff3212a75f56a57d5a7a3f3b")}


def fetch(url, digest, path):
    print(f"Downloading {url}", flush=True)
    with urllib.request.urlopen(url, timeout=300) as src, path.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise SystemExit(f"Wrong SHA-256 for {url}")
    return path


# Build on a Linux filesystem. The July database needs this specific router
# revision. The newer himbaEChel router in the distribution cannot load it.
BUILD = """
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
os.environ["PATH"] = "/usr/bin:/bin"
with tempfile.TemporaryDirectory(prefix="v7-router-") as d:
    src = Path(d) / "src"
    src.mkdir()
    subprocess.run(["tar", "xzf", "router.tgz", "-C", src, "--strip-components=1"], check=True)
    b = Path(d) / "b"
    subprocess.run(["cmake", "-S", src, "-B", b, "-G", "Ninja", "-DARCH=xilinx",
                    "-DBUILD_PYTHON=OFF", "-DBUILD_GUI=OFF", "-DCMAKE_BUILD_TYPE=Release",
                    "-DCMAKE_CXX_FLAGS_RELEASE=-O1"], check=True)
    subprocess.run(["cmake", "--build", b, "--parallel", sys.argv[1]], check=True)
    shutil.copy(b / "nextpnr-xilinx", "kit/nextpnr-v7")
    shutil.copyfile(src / "COPYING", "kit/nextpnr-COPYING.txt")
"""


def install(prefix, jobs):
    import zstandard
    system, digest = HOSTS[sys.platform]
    prefix.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="open-v7-stage-", dir=prefix.parent) as d:
        tmp = Path(d)
        kit = tmp / "kit"
        kit.mkdir()
        dist = fetch(DIST + f"openxc7-toolchain-{system}-20261223.tgz", digest, tmp / "tools.tgz")
        with tarfile.open(dist) as archive:
            # The stock chip databases for other families are unnecessary.
            archive.extractall(kit, members=(m for m in archive if
                               m.name.removeprefix("./").split("/")[0] in {"bin", "lib", "libexec"}),
                               filter="data")
        data = fetch(DB + "prjxray-database-virtex7.tar.zst",
                     "61ca74cd4d82d31e3738d46eab121e2834dd1b13c8afab7c7dfb3793b54c7a06", tmp / "db.zst")
        with data.open("rb") as stream, zstandard.ZstdDecompressor().stream_reader(stream) as reader:
            # The database also contains a host-specific timings symlink. It
            # is not needed by the packer. Do not extract symlinks or devices.
            with tarfile.open(mode="r|", fileobj=reader) as archive:
                archive.extractall(kit / "db", members=(m for m in archive if m.isdir() or m.isfile()),
                                   filter="data")
        chip = fetch(DB + "xc7vx485t.bin.zst",
                     "ff9c83fade5ffecc6de0181aee12de306667c06b989ca2985c453b53829b9480", tmp / "chip.zst")
        with chip.open("rb") as stream, (kit / "v7.bin").open("xb") as dst:
            zstandard.ZstdDecompressor().copy_stream(stream, dst)
        fetch(ROUTER, "eba1ca760c7d7b87a0f864243baa1fd34dc41f77724a655340b10489d11b94c2", tmp / "router.tgz")
        command = []
        if os.name == "nt":
            command = ["wsl.exe", "--distribution", os.getenv("FPGAFLOW_WSL_DISTRO", "Ubuntu-24.04"),
                       "--cd", str(tmp), "--exec"]
        subprocess.run([*command, "/usr/bin/python3", "-I", "-c", BUILD, str(jobs)], cwd=tmp, check=True)
        for filename in ("nextpnr-v7", "libexec/fasm2frames", "db/virtex7/xc7vx485tffg1761-2/part.yaml",
                         "v7.bin", "bin/xc7frames2bit" + (".exe" if os.name == "nt" else "")):
            if not (kit / filename).is_file():
                raise SystemExit(f"Missing {filename}")
        kit.rename(prefix)
    print(f"Ready. Pass --toolchain {prefix} to scripts/open_xc7.py")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    if sys.platform not in HOSTS or platform.machine().lower() not in ("x86_64", "amd64"):
        parser.error("Use x86-64 Linux or Windows with WSL")
    if args.prefix.exists() or not 1 <= args.jobs <= 16:
        parser.error("Choose a new folder and 1 to 16 jobs")
    install(args.prefix.expanduser().resolve(), args.jobs)
