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

def readme_text(versions):
    has_readline = "readline" in versions
    has_termcap = "termcap" in versions
    if has_readline and has_termcap:
        copyleft = (
            "Icarus Verilog, GHDL and Termcap use the GNU General Public License, version 2 or later. Its text is in\n"
            "iverilog/COPYING. GNU Readline uses version 3 or later, see readline/COPYING. LogicRook Studio starts the\n"
            "simulators as separate programs. The source packages for these four, with the MSYS2 build recipes and\n"
            "patches, are in fpgaflow-windows-sources-<version>.zip next to this download."
        )
    elif has_readline:
        copyleft = (
            "Icarus Verilog and GHDL use the GNU General Public License, version 2 or later. Its text is in\n"
            "iverilog/COPYING. GNU Readline uses version 3 or later, see readline/COPYING. LogicRook Studio starts the\n"
            "simulators as separate programs. Their source packages, with the MSYS2 build recipes and patches, are in\n"
            "fpgaflow-windows-sources-<version>.zip next to this download."
        )
    elif has_termcap:
        copyleft = (
            "Icarus Verilog, GHDL and Termcap use the GNU General Public License, version 2 or later. Its text is in\n"
            "iverilog/COPYING. LogicRook Studio starts the simulators as separate programs. Their source packages, with\n"
            "the MSYS2 build recipes and patches, are in fpgaflow-windows-sources-<version>.zip next to this download."
        )
    else:
        copyleft = (
            "Icarus Verilog and GHDL use the GNU General Public License, version 2 or later. Its text is in\n"
            "iverilog/COPYING. LogicRook Studio starts the simulators as separate programs. Their source packages, with\n"
            "the MSYS2 build recipes and patches, are in fpgaflow-windows-sources-<version>.zip next to this download."
        )
    return (
        "Notices for the MSYS2 programs and libraries in this bundle\n\n"
        "PACKAGES.csv lists every simulator and runtime DLL under toolchain/ with its package, version,\n"
        "declared license and SHA-256. The folders hold the license files that the packages install.\n\n"
        f"{copyleft}\n\n"
        "The GCC runtime libraries (libgcc, libstdc++) use version 3 or later with the GCC Runtime Library\n"
        "Exception, see libgcc/COPYING.RUNTIME.\n"
    )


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
    """Every runtime DLL under toolchain/ and every bundled MSYS2 simulator in toolchain/bin."""
    toolchain = stage / "toolchain"
    if not toolchain.is_dir():
        raise SystemExit("No staged toolchain directory found. Check the --stage directory.")
    bin_dir = toolchain / "bin"
    found = [
        p for p in toolchain.rglob("*")
        if p.is_file() and (
            p.suffix.lower() == ".dll"
            or (p.parent == bin_dir and p.name.lower() in SIMULATORS)
        )
    ]
    found.sort(key=lambda p: (0 if p.parent == bin_dir else 1, p.relative_to(toolchain).as_posix().lower()))
    if not found:
        raise SystemExit("No MSYS2 files in the staged toolchain. Check the --stage directory.")
    return found


def resolve_installed(prefix, rel, name):
    """Locate the matching MSYS2 file under prefix for a bundled toolchain relative path."""
    direct = prefix / rel
    if direct.is_file():
        return direct, f"/mingw64/{rel.as_posix()}"
    in_bin = prefix / "bin" / name
    if in_bin.is_file():
        return in_bin, f"/mingw64/bin/{name}"
    return None, None


def collect(stage, prefix):
    toolchain = stage / "toolchain"
    bin_dir = toolchain / "bin"
    out = stage / "licenses/msys2"
    if out.exists():
        shutil.rmtree(out)
    rows, versions, pkg_versions, seen_dlls = [], {}, {}, {}
    for path in bundled(stage):
        rel = path.relative_to(toolchain)
        label = path.name if path.parent == bin_dir else rel.as_posix()
        sha = digest(path)
        if path.suffix.lower() == ".dll":
            key = path.name.lower()
            prev = seen_dlls.get(key)
            if prev is not None and prev[1] != sha:
                raise SystemExit(
                    f"Shadowing DLL mismatch: toolchain/{rel.as_posix()} ({sha[:12]}) differs from "
                    f"{prev[0]} ({prev[1][:12]}). Remove duplicate DLLs from subdirectories under toolchain/."
                )
            seen_dlls.setdefault(key, (f"toolchain/{rel.as_posix()}", sha))
        installed, query_path = resolve_installed(prefix, rel, path.name)
        if installed is None:
            raise SystemExit(f"{label} is in the bundle but not installed in {prefix}")
        package, version = output("pacman", "-Qo", query_path).split()[-2:]
        name = package.removeprefix(PREFIX)
        if sha != digest(installed):
            text = f"{label} in the bundle differs from the installed {package} {version}"
            # The source archive is collected for the installed version, so these must match.
            if name in SOURCE_PACKAGES:
                raise SystemExit(text + ". Rebuild the backend, so that the source archive matches.")
            print("note:", text)
            version = "earlier than " + version
        prev_ver = pkg_versions.get(name)
        if prev_ver is not None and prev_ver != version and name in SOURCE_PACKAGES:
            raise SystemExit(f"Conflicting versions detected for {package}: {prev_ver} vs {version}")
        pkg_versions[name] = version
        versions[name] = package
        rows.append([label, package, version, license_of(package), sha])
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
    (out / "README.txt").write_text(readme_text(versions), encoding="utf-8", newline="\n")
    print(f"Added notices of {len(versions)} MSYS2 packages for {len(rows)} files")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stage", type=Path, required=True, help="Staged Windows bundle")
    args = parser.parse_args()
    collect(args.stage.resolve(strict=True), Path(output("cygpath", "-m", "/mingw64")))


if __name__ == "__main__":
    main()
