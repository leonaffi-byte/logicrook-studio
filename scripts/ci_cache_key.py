"""Compute deterministic CI cache keys and stage upstream license notices for Release builds."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

COMMON_BACKEND_FILES = (
    "scripts/fetch_sources.sh",
    "scripts/ci_cache_key.py",
    "lib/yosys/addsub1.cc",
    "lib/yosys/shiftneg.cc",
)

COMMON_PATCH_DIRS = (
    "patches/yosys",
    "patches/icestorm",
    "patches/ul1k",
    "patches/trellis-db",
    "patches/libtrellis",
    "patches/prjoxide",
    "patches/nextpnr-common",
    "patches/nextpnr",
    "patches/nextpnr-ecp5",
    "patches/nextpnr-machxo2",
    "patches/nextpnr-nexus",
)

LINUX_BACKEND_DEBS = (
    "libboost-filesystem-dev",
    "libboost-thread-dev",
    "libboost-program-options-dev",
    "libboost-iostreams-dev",
    "libboost-system-dev",
    "libboost-python-dev",
    "libeigen3-dev",
    "libreadline-dev",
    "tcl-dev",
    "libffi-dev",
    "zlib1g-dev",
)

LINUX_RUST_DEBS = (
    "libgtk-3-dev",
    "libxkbcommon-dev",
    "libgl-dev",
    "libx11-dev",
    "libwayland-dev",
)

WINDOWS_REQUIRED_PKGS = (
    "mingw-w64-x86_64-gcc",
    "mingw-w64-x86_64-boost",
    "mingw-w64-x86_64-eigen3",
    "mingw-w64-x86_64-python",
    "mingw-w64-x86_64-readline",
    "mingw-w64-x86_64-termcap",
    "mingw-w64-x86_64-tcl",
    "mingw-w64-x86_64-libffi",
    "mingw-w64-x86_64-zlib",
    "mingw-w64-x86_64-iverilog",
    "mingw-w64-x86_64-ghdl-mcode",
)

WINDOWS_OPTIONAL_PKGS = (
    "mingw-w64-x86_64-bzip2",
    "mingw-w64-x86_64-xz",
    "mingw-w64-x86_64-zstd",
)


def run_first_line(cmd):
    out = subprocess.check_output(cmd, text=True).strip()
    return out.splitlines()[0] if out else ""


def add_record(records, label, value):
    records.append(f"{label}={value}")


def add_file(records, rel_path):
    path = ROOT / rel_path
    if not path.is_file():
        raise SystemExit(f"ci_cache_key.py: missing required input file: {rel_path}")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    records.append(f"file:{path.relative_to(ROOT).as_posix()}={digest}")


def add_dir(records, rel_dir):
    base = ROOT / rel_dir
    if not base.is_dir():
        raise SystemExit(f"ci_cache_key.py: missing required input directory: {rel_dir}")
    files = sorted(p for p in base.rglob("*") if p.is_file())
    if not files:
        raise SystemExit(f"ci_cache_key.py: input directory is empty: {rel_dir}")
    for path in files:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        records.append(f"file:{path.relative_to(ROOT).as_posix()}={digest}")


def linux_os_release():
    info = {}
    path = Path("/etc/os-release")
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                info[k] = v.strip().strip('"')
    return f"{info.get('ID', 'linux')}-{info.get('VERSION_ID', 'unknown')}"


def dpkg_versions(packages):
    out = subprocess.check_output(
        ["dpkg-query", "-W", "-f=${Package}=${Version}\n", *packages],
        text=True,
    )
    return sorted(line.strip() for line in out.splitlines() if line.strip())


def pacman_version(pkg, required=True):
    proc = subprocess.run(
        ["pacman", "-Q", pkg],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if proc.returncode != 0:
        if required:
            raise SystemExit(f"ci_cache_key.py: required MSYS2 package not installed: {pkg}")
        return f"{pkg}=absent"
    parts = proc.stdout.strip().split()
    return f"{parts[0]}={parts[1]}" if len(parts) >= 2 else f"{pkg}={proc.stdout.strip()}"


def digest_records(prefix, records, verbose):
    payload = "\n".join(records) + "\n"
    if verbose:
        sys.stderr.write(f"--- {prefix} inputs ---\n{payload}")
    return f"{prefix}-{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:32]}"


def backend_key(plat, verbose):
    records = []
    add_record(records, "schema", "release-backend-v1")
    add_record(records, "platform", plat)
    for rel in COMMON_BACKEND_FILES:
        add_file(records, rel)
    for rel in COMMON_PATCH_DIRS:
        add_dir(records, rel)
    add_record(records, "rustc", run_first_line(["rustc", "-V"]))

    if plat == "linux-x86_64":
        add_file(records, "scripts/build_linux_backend.sh")
        add_file(records, "scripts/archive_upstreams.py")
        add_record(records, "os", f"{platform.system()}-{platform.machine()}-{linux_os_release()}")
        add_record(records, "cxx", run_first_line(["g++", "--version"]))
        for entry in dpkg_versions(LINUX_BACKEND_DEBS):
            add_record(records, "dpkg", entry)
    elif plat in ("macos-arm64", "macos-x86_64"):
        add_file(records, "scripts/build_macos_backend.sh")
        add_record(records, "os", f"{platform.system()}-{platform.machine()}")
        add_record(records, "cxx", run_first_line(["clang++", "--version"]))
        add_record(records, "sdk", run_first_line(["xcrun", "--show-sdk-version"]))
    elif plat == "windows-x64":
        add_file(records, "scripts/build_win64_backend.sh")
        add_file(records, "scripts/win64_allocator.sh")
        add_file(records, "tests/yosys/check_abc.cpp")
        add_dir(records, "patches/abc")
        add_record(records, "mimalloc", os.environ.get("FPGAFLOW_MIMALLOC", "1"))
        add_record(records, "cxx", run_first_line(["g++", "--version"]))
        for pkg in WINDOWS_REQUIRED_PKGS:
            add_record(records, "msys2", pacman_version(pkg, required=True))
        for pkg in WINDOWS_OPTIONAL_PKGS:
            add_record(records, "msys2", pacman_version(pkg, required=False))
    else:
        raise SystemExit(f"ci_cache_key.py: unsupported platform: {plat}")

    return digest_records(f"release-backend-v1-{plat}", records, verbose)


def db_packs_key(bkey, version, verbose):
    records = []
    add_record(records, "schema", "release-db-packs-v1")
    add_record(records, "backend_key", bkey)
    add_record(records, "version", version)
    add_file(records, "scripts/package_release.sh")
    add_file(records, "scripts/ci_cache_key.py")
    return digest_records(f"release-db-packs-v1-{version}", records, verbose)


def rust_key(plat, verbose):
    records = []
    add_record(records, "schema", "release-rust-v1")
    add_record(records, "platform", plat)
    add_file(records, "scripts/ci_cache_key.py")
    add_file(records, "gui/Cargo.toml")
    add_file(records, "gui/Cargo.lock")
    add_file(records, "gui/build.rs")
    add_record(records, "rustc", run_first_line(["rustc", "-V"]))

    if plat == "linux-x86_64":
        add_record(records, "os", f"{platform.system()}-{platform.machine()}-{linux_os_release()}")
        add_record(records, "cxx", run_first_line(["g++", "--version"]))
        for entry in dpkg_versions(LINUX_RUST_DEBS):
            add_record(records, "dpkg", entry)
    elif plat in ("macos-arm64", "macos-x86_64"):
        add_record(records, "os", f"{platform.system()}-{platform.machine()}")
        add_record(records, "cxx", run_first_line(["clang++", "--version"]))
        add_record(records, "sdk", run_first_line(["xcrun", "--show-sdk-version"]))
        add_record(records, "macos_deployment_target", os.environ.get("MACOSX_DEPLOYMENT_TARGET", "13.0"))
    elif plat == "windows-x64":
        add_record(records, "cxx", run_first_line(["g++", "--version"]))
        add_record(records, "msys2", pacman_version("mingw-w64-x86_64-binutils", required=True))
    else:
        raise SystemExit(f"ci_cache_key.py: unsupported platform: {plat}")

    return digest_records(f"release-rust-v1-{plat}", records, verbose)


def stage_licenses(src_dir, out_dir):
    src = Path(src_dir).resolve(strict=True)
    out = Path(out_dir)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)

    required = [
        "yosys-nexus/COPYING",
        "yosys-nexus/abc/copyright.txt",
        "icestorm/COPYING",
        "prjtrellis/COPYING",
        "prjoxide/COPYING",
        "nextpnr-ice40/COPYING",
    ]
    copied = 0
    for rel in required:
        s = src / rel
        if not s.is_file():
            raise SystemExit(f"ci_cache_key.py: missing upstream license file: {s}")
        d = out / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(s, d)
        copied += 1

    for name in ("prjtrellis", "prjoxide"):
        db_dir = src / name / "database"
        matches = sorted(p for p in db_dir.glob("COPYING*") if p.is_file())
        if not matches:
            raise SystemExit(f"ci_cache_key.py: missing COPYING* in {db_dir}")
        for s in matches:
            d = out / name / "database" / s.name
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(s, d)
            copied += 1

    print(f"Staged {copied} upstream license files in {out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_be = sub.add_parser("backend", help="Print the pinned backend cache key")
    p_be.add_argument("--platform", required=True)
    p_be.add_argument("--verbose", action="store_true")

    p_db = sub.add_parser("db-packs", help="Print the chip database packs cache key")
    p_db.add_argument("--backend-key", required=True)
    p_db.add_argument("--version", required=True)
    p_db.add_argument("--verbose", action="store_true")

    p_rs = sub.add_parser("rust", help="Print the Rust GUI/CLI build cache key")
    p_rs.add_argument("--platform", required=True)
    p_rs.add_argument("--verbose", action="store_true")

    p_lic = sub.add_parser("stage-licenses", help="Copy upstream COPYING notices needed by release_files.py")
    p_lic.add_argument("--src", required=True)
    p_lic.add_argument("--out", required=True)

    args = ap.parse_args()
    if args.cmd == "backend":
        print(backend_key(args.platform, args.verbose))
    elif args.cmd == "db-packs":
        print(db_packs_key(args.backend_key, args.version, args.verbose))
    elif args.cmd == "rust":
        print(rust_key(args.platform, args.verbose))
    elif args.cmd == "stage-licenses":
        stage_licenses(args.src, args.out)


if __name__ == "__main__":
    main()
