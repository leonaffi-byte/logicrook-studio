"""Collect matching signed MSYS2 source releases for the Windows simulator bundle."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile, ZIP_STORED

PACKAGES = {"iverilog": "iverilog", "ghdl-mcode": "ghdl", "readline": "readline", "termcap": "termcap"}


def download(name, directory):
    dest = directory / name
    with urlopen(f"https://repo.msys2.org/mingw/sources/{name}", timeout=120) as response:
        with dest.open("xb") as out:
            shutil.copyfileobj(response, out)
    return dest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="New source ZIP for the same release")
    args = parser.parse_args()
    args.archive.parent.mkdir(parents=True, exist_ok=True)
    index = []
    # A bare "bash" starts the Windows system32 launcher from a native Python.
    bash = subprocess.check_output(["cygpath", "-w", "/usr/bin/bash"], text=True).strip()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for short, source in PACKAGES.items():
            pkg = "mingw-w64-x86_64-" + short
            _, version = subprocess.check_output(["pacman", "-Q", pkg], text=True).split()
            name = f"mingw-w64-{source}-{version.replace(':', '~')}.src.tar.zst"
            src = download(name, folder)
            signature = download(name + ".sig", folder)
            # pacman-key refuses --verify without administrator rights on MSYS2, so call gpg with pacman's keyring.
            subprocess.run([bash, "-lc", 'cd "$1" && gpg --homedir /etc/pacman.d/gnupg --no-permission-warning '
                            '--lock-never --batch --verify "$2" "$3"', "verify", str(folder), signature.name, src.name],
                           check=True, timeout=120)
            index.append(dict(package=pkg, version=version, source=name,
                              sha256=hashlib.sha256(src.read_bytes()).hexdigest()))
        with ZipFile(args.archive, "x", compression=ZIP_STORED) as bundle:
            for item in sorted(folder.iterdir()):
                bundle.write(item, item.name)
            bundle.writestr("SOURCES.json", json.dumps(index, indent=2) + "\n")
    print("Source packages and signatures saved in", args.archive)


if __name__ == "__main__":
    main()
