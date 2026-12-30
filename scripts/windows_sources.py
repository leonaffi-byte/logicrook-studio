"""Collect matching signed MSYS2 source releases for the Windows simulator bundle."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile, ZIP_STORED

PREFIX = "mingw-w64-x86_64-"
PACKAGES = {"iverilog": "iverilog", "ghdl-mcode": "ghdl", "readline": "readline", "termcap": "termcap"}
REQUIRED_PACKAGES = {"iverilog", "ghdl-mcode"}
OPTIONAL_PACKAGES = {"readline", "termcap"}


def download(name, directory):
    dest = directory / name
    with urlopen(f"https://repo.msys2.org/mingw/sources/{name}", timeout=120) as response:
        with dest.open("xb") as out:
            shutil.copyfileobj(response, out)
    return dest


def verify(bash, folder, signature, source):
    """Require a good signature from a key that pacman's keyring fully trusts."""
    # pacman-key refuses --verify without administrator rights on MSYS2, so call gpg with pacman's keyring.
    result = subprocess.run(
        [bash, "-lc", 'cd "$1" && gpg --homedir /etc/pacman.d/gnupg --no-permission-warning --lock-never '
         '--batch --status-fd 1 --verify "$2" "$3"', "verify", str(folder), signature, source],
        check=True, timeout=120, stdout=subprocess.PIPE, text=True)
    status = [line.split()[1] for line in result.stdout.splitlines()
              if line.startswith("[GNUPG:] ") and len(line.split()) > 1]
    bad = {"BADSIG", "ERRSIG", "EXPSIG", "EXPKEYSIG", "REVKEYSIG"} & set(status)
    trusted = {"TRUST_FULLY", "TRUST_ULTIMATE"} & set(status)
    if bad or "VALIDSIG" not in status or not trusted:
        raise SystemExit(f"Signature on {source} is not from a trusted MSYS2 key: {' '.join(status)}")


def installed_version(pkg):
    proc = subprocess.run(["pacman", "-Q", pkg], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if proc.returncode != 0:
        return None
    parts = proc.stdout.strip().split()
    return parts[1] if len(parts) >= 2 else None


def bundled_packages(stage):
    """Short MSYS2 package names recorded in licenses/msys2/PACKAGES.csv for a staged bundle."""
    csv_path = stage / "licenses/msys2/PACKAGES.csv"
    if not csv_path.is_file():
        raise SystemExit(f"{csv_path} is missing. Run scripts/windows_notices.py --stage {stage} first.")
    with csv_path.open(encoding="utf-8", newline="") as stream:
        return {row["package"].removeprefix(PREFIX) for row in csv.DictReader(stream) if row.get("package")}


def selected_packages(stage=None):
    """Resolve [(short, source, pkg, version)] to archive.

    Required simulator packages must always be installed. Optional runtime packages
    (readline, termcap) are required when bundled in --stage, skipped when not bundled,
    or included whenever installed if --stage is omitted.
    """
    bundled = bundled_packages(stage) if stage is not None else None
    selected = []
    for short, source in PACKAGES.items():
        pkg = PREFIX + short
        must_include = short in REQUIRED_PACKAGES or (bundled is not None and short in bundled)
        if bundled is not None and short in OPTIONAL_PACKAGES and short not in bundled:
            print(f"note: {pkg} is not in the staged bundle; skipping its source archive")
            continue
        version = installed_version(pkg)
        if version is None:
            if must_include:
                raise SystemExit(f"Required MSYS2 package {pkg} is not installed")
            print(f"note: optional MSYS2 package {pkg} is not installed; skipping its source archive")
            continue
        selected.append((short, source, pkg, version))
    return selected


def collect_sources(archive, stage=None):
    archive.parent.mkdir(parents=True, exist_ok=True)
    chosen = selected_packages(stage)
    index = []
    # A bare "bash" starts the Windows system32 launcher from a native Python.
    bash = subprocess.check_output(["cygpath", "-w", "/usr/bin/bash"], text=True).strip()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for _short, source, pkg, version in chosen:
            name = f"mingw-w64-{source}-{version.replace(':', '~')}.src.tar.zst"
            src = download(name, folder)
            signature = download(name + ".sig", folder)
            verify(bash, folder, signature.name, src.name)
            index.append(dict(package=pkg, version=version, source=name,
                              sha256=hashlib.sha256(src.read_bytes()).hexdigest()))
        with ZipFile(archive, "x", compression=ZIP_STORED) as bundle:
            for item in sorted(folder.iterdir()):
                bundle.write(item, item.name)
            bundle.writestr("SOURCES.json", json.dumps(index, indent=2) + "\n")
    print("Source packages and signatures saved in", archive)
    return index


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="New source ZIP for the same release")
    parser.add_argument("--stage", type=Path, help="Optional staged Windows bundle to match bundled MSYS2 packages")
    args = parser.parse_args()
    stage = args.stage.resolve(strict=True) if args.stage else None
    collect_sources(args.archive, stage=stage)


if __name__ == "__main__":
    main()
