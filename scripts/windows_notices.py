"""Add the notices of the MSYS2 packages whose files the Windows bundle contains.

Run it in the MSYS2 shell that staged the toolchain. It finds the package that owns each bundled
simulator and DLL, checks that the bundled file is the installed one and copies the package's license
files to licenses/msys2. A file without a known package or notice stops the packaging.
"""
import argparse
import csv
import hashlib
from pathlib import Path
import shutil
import subprocess

from windows_sources import PACKAGES as SOURCE_PACKAGES

ROOT = Path(__file__).resolve().parent.parent
PREFIX = "mingw-w64-x86_64-"
# Packages that install no license file of their own
SUPPLEMENTS = {"tcl": ROOT / "licenses/notices/tcl.txt"}
SIMULATORS = {"iverilog.exe", "vvp.exe", "ghdl.exe"}

README = """Notices for the MSYS2 programs and libraries in this bundle

PACKAGES.csv lists every simulator and runtime DLL in toolchain/bin with its package, version,
declared license and SHA-256. The folders hold the license files that the packages install.

Icarus Verilog, GHDL and Termcap use the GNU General Public License, version 2 or later. Its text is in
iverilog/COPYING. GNU Readline uses version 3 or later, see readline/COPYING. LogicRook Studio starts the
simulators as separate programs. The source packages for these four, with the MSYS2 build recipes and
patches, are in fpgaflow-windows-sources-<version>.zip next to this download.

The GCC runtime libraries (libgcc, libstdc++) use version 3 or later with the GCC Runtime Library
Exception, see libgcc/COPYING.RUNTIME.
"""


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def output(*command):
    return subprocess.check_output(command, text=True).strip()


def license_of(package):
    for line in output("pacman", "-Qi", package).splitlines():
        if line.startswith("Licenses"):
            return line.split(":", 1)[1].strip()
    raise SystemExit(f"pacman gives no license for {package}")


def bundled(stage):
    """The files in toolchain/bin that come from MSYS2 and not from this project's own build."""
    found = [p for p in sorted((stage / "toolchain/bin").iterdir())
             if p.suffix.lower() == ".dll" or p.name.lower() in SIMULATORS]
    if not found:
        raise SystemExit("No MSYS2 files in the staged toolchain. Check the --stage directory.")
    return found


def collect(stage, prefix):
    out = stage / "licenses/msys2"
    if out.exists():
        shutil.rmtree(out)
    rows, versions = [], {}
    for path in bundled(stage):
        installed = prefix / "bin" / path.name
        if not installed.is_file():
            raise SystemExit(f"{path.name} is in the bundle but not installed in {prefix}")
        package, version = output("pacman", "-Qo", f"/mingw64/bin/{path.name}").split()[-2:]
        name = package.removeprefix(PREFIX)
        sha = digest(path)
        if sha != digest(installed):
            text = f"{path.name} in the bundle differs from the installed {package} {version}"
            # The source archive is collected for the installed version, so these must match.
            if name in SOURCE_PACKAGES:
                raise SystemExit(text + ". Rebuild the backend, so that the source archive matches.")
            print("note:", text)
            version = "earlier than " + version
        versions[name] = package
        rows.append([path.name, package, version, license_of(package), sha])
    for name in versions:
        source = prefix / "share/licenses" / name
        files = [p for p in source.rglob("*") if p.is_file()] if source.is_dir() else []
        target = out / name
        if files:
            shutil.copytree(source, target)
        elif name in SUPPLEMENTS:
            target.mkdir(parents=True)
            shutil.copyfile(SUPPLEMENTS[name], target / "LICENSE.txt")
        else:
            raise SystemExit(f"{versions[name]} installs no license file. Add its notice to SUPPLEMENTS.")
    with (out / "PACKAGES.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["file", "package", "version", "license", "sha256"])
        writer.writerows(rows)
    (out / "README.txt").write_text(README, encoding="utf-8", newline="\n")
    print(f"Added notices of {len(versions)} MSYS2 packages for {len(rows)} files")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stage", type=Path, required=True, help="Staged Windows bundle")
    args = parser.parse_args()
    collect(args.stage.resolve(strict=True), Path(output("cygpath", "-m", "/mingw64")))


if __name__ == "__main__":
    main()
