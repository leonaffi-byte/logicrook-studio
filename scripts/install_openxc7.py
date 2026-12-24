#!/usr/bin/env python3
"""Install the optional OpenXC7 distribution beside the native LogicRook runtime."""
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
import time
import urllib.request

RELEASE = "2026-12-13"
SHA256 = {
    "windows-amd64": "3e9a1d1def8e744ebee6fd496321353dba573601efc8c3bffbfcceda08d09ce7",
    "linux-x86-64": "03c76f7cb78688316dbbbc53c0b22bf24b3a844ab49f1cef10bf84340392c7b1",
    "darwin-arm64": "1141ee5afb58f18093037e1cfc0127483fc9db774f65f0125e1affdc0ff686ab",
}
BASE = Path(__file__).resolve().parents[1] / "gui/target/release/toolchain"


def host():
    cpu = platform.machine().lower()
    if cpu in ("amd64", "x86_64"):
        return {"win32": "windows-amd64", "linux": "linux-x86-64"}.get(sys.platform)
    if cpu == "arm64" and sys.platform == "darwin":
        return "darwin-arm64"
    return None


def verify(folder):
    suffix = ".exe" if os.name == "nt" else ""
    db = folder / "share/nextpnr"
    for path in [
        *(folder / "bin" / (tool + suffix) for tool in ("nextpnr-xilinx", "xc7frames2bit", "bitread")),
        folder / "libexec/fasm2frames",
        db / "external/prjxray-db/artix7/xc7a35tcpg236-1/part.yaml",
        *(db / f"himbaechel/xilinx/chipdb-xc7a{n}t.bin" for n in (50, 100, 200)),
    ]:
        if not path.is_file():
            raise SystemExit(f"Incomplete OpenXC7 installation. Missing {path}")
    env = dict(os.environ, PYTHONPATH=str(folder / "lib/python3.12/site-packages"))
    subprocess.run([os.environ.get("OPENXC7_PYTHON") or sys.executable, "-B",
                    folder / "libexec/fasm2frames", "--help"],
                   check=True, env=env, stdout=subprocess.DEVNULL, timeout=30)


def install(folder, archive, system):
    if folder.exists():
        raise SystemExit(f"{folder} already exists. Use --register for a trusted installation.")
    if not hasattr(tarfile, "data_filter"):
        raise SystemExit("A Python version with tarfile's data filter is required (e.g. Python 3.12).")
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as temp:
        stage = Path(temp) / "kit"
        if not archive:
            name = f"openxc7-toolchain-{system}-{RELEASE.replace('-', '')}.tgz"
            url = f"https://github.com/openXC7/distribution/releases/download/{RELEASE}/{name}"
            archive = Path(temp) / name
            print(f"Downloading {url}", flush=True)
            with urllib.request.urlopen(url, timeout=180) as src, archive.open("wb") as dst:
                shutil.copyfileobj(src, dst)
        with archive.open("rb") as stream:
            digest = hashlib.sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != SHA256[system]:
            raise SystemExit(f"SHA-256 mismatch for OpenXC7 {system} {RELEASE}. Nothing installed.")
        with tarfile.open(archive, "r:gz") as kit:
            kit.extractall(stage, filter="data")
        verify(stage)
        # Windows may retain a handle to a just-executed tool while the
        # verifier exits. Keep the checked extraction until the rename works.
        for delay in (0, .25, .5, 1, 2, 4):
            time.sleep(delay)
            try:
                stage.rename(folder)
                return
            except PermissionError:
                if os.name != "nt" or folder.exists() or delay == 4:
                    raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, default=BASE, help="LogicRook toolchain directory")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--target", type=Path, help="extract to a new folder on another drive")
    group.add_argument("--register", type=Path, help="use an already extracted, trusted OpenXC7 root")
    parser.add_argument("--file", type=Path, help="use the pinned release archive offline")
    args = parser.parse_args()
    if args.register and args.file:
        parser.error("Choose either --file or --register.")
    base = args.toolchain.resolve()
    local = base / "openxc7"
    link = base / "openxc7.path"
    path = (args.register or args.target or local).resolve()
    if not base.is_dir():
        parser.error(f"Install LogicRook first or specify --toolchain. No directory at {base}")
    if path != local and local.exists():
        parser.error(f"The local {local} takes precedence. Use FPGAFLOW_OPENXC7 for an override.")
    if link.exists() and link.read_text(encoding="utf-8").strip() != str(path):
        parser.error(f"Existing configuration in {link}. Use FPGAFLOW_OPENXC7 for an override.")
    if args.register:
        verify(path)
    else:
        if host() is None:
            parser.error("No pinned OpenXC7 package for this architecture.")
        install(path, args.file, host())
    if path != local and not link.exists():
        with link.open("x", encoding="utf-8") as stream:
            stream.write(str(path) + "\n")
    print(f"OpenXC7 ready at {path}")
    print("Test with fpgaflow build designs/counter_artix7 --seeds 1")


if __name__ == "__main__":
    main()
