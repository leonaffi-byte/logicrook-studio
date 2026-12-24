#!/usr/bin/env python3
"""Install the pinned vendor-free Spartan-3E and Spartan-6 toolchain into one private directory.

Works on Windows and Linux with no admin/root privileges and writes only inside
--prefix. Requires Node.js, npm, and git on PATH.

Installs:
  - Pinned npm packages: silinx-fpga@0.6.2 (Apache-2.0) and its exact WASM
    dependencies (@yowasp/yosys@0.71.1284, @silinx/nextpnr-himbaechel-spartan3e@1.5.2,
    @silinx/nextpnr-himbaechel-spartan6@0.7.2, @silinx/nextpnr-himbaechel-xc7@0.7.0).
  - Pinned upstream packages/silinx-fpga (Apache-2.0) from pmnmalo/Silinx at
    commit 4187f6f454b9585a6951ca68a683fa58296d3dd3 (adds XC6SLX9 CSG324 & TQG144
    device graphs, bit databases, and -2 timing model on top of 0.6.2).
  - Pinned nextpnr Spartan-6 chipdb-xc6slx9.bin.gz from pmnmalo/nextpnr-spartan
    release spartan6-v0.7.2 (SHA-256 verified).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

# Pinned upstream versions and checksums.
NPM_PACKAGES: dict[str, str] = {
    "silinx-fpga": "0.6.2",
    "@silinx/nextpnr-himbaechel-spartan3e": "1.5.2",
    "@silinx/nextpnr-himbaechel-spartan6": "0.7.2",
    "@silinx/nextpnr-himbaechel-xc7": "0.7.0",
    "@yowasp/yosys": "0.71.1284",
}

SILINX_REPO = "https://github.com/pmnmalo/Silinx.git"
SILINX_COMMIT = "4187f6f454b9585a6951ca68a683fa58296d3dd3"

CHIPDB_LX9_URL = (
    "https://github.com/pmnmalo/nextpnr-spartan/releases/download/"
    "spartan6-v0.7.2/chipdb-xc6slx9.bin.gz"
)
CHIPDB_LX9_SIZE = 2431704
CHIPDB_LX9_SHA256 = "dd1f30b36138007c160e164dd0e747bcb542ecf70efbfa07502572c1cb28ad3a"

EXPECTED_DEVICES = [
    "xc3s100ecp132-4.json.gz",
    "xc3s250ecp132-4.json.gz",
    "xc3s500efg320-4.json.gz",
    "xc3s1200efg320-4.json.gz",
    "xc6slx9csg324-3.json.gz",
    "xc6slx9tqg144-3.json.gz",
    "xc6slx16csg324-3.json.gz",
    "xc6slx45csg324-3.json.gz",
]

EXPECTED_S6_CHIPDBS = [
    "chipdb-xc6slx9.bin.gz",
    "chipdb-xc6slx16.bin.gz",
    "chipdb-xc6slx45.bin.gz",
]


def default_prefix() -> Path:
    if platform.system() == "Windows":
        return Path(os.environ["LOCALAPPDATA"]) / "LogicRook" / "silinx"
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
    return base / "logicrook" / "silinx"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def run(cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None) -> str:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise SystemExit(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\n"
            f"{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}"
        )
    return proc.stdout


def download_verified(url: str, dest: Path, expected_size: int, expected_sha256: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size == expected_size and sha256_file(dest) == expected_sha256:
        return
    part = dest.with_name(dest.name + ".part")
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "logicrook-setup-spartan"})
            with urllib.request.urlopen(req, timeout=60) as src, part.open("wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)
            break
        except OSError as exc:
            if attempt == 2:
                raise SystemExit(f"Download failed for {url}: {exc}")
            time.sleep(2)
    actual_size = part.stat().st_size
    actual_sha = sha256_file(part)
    if actual_size != expected_size or actual_sha != expected_sha256:
        part.unlink(missing_ok=True)
        raise SystemExit(
            f"Verification failed for {url}: got size={actual_size} sha256={actual_sha}, "
            f"expected size={expected_size} sha256={expected_sha256}"
        )
    part.replace(dest)


def node_flags(node_exe: str) -> list[str]:
    probe = subprocess.run(
        [node_exe, "--experimental-wasm-exnref", "-e", "process.exit(0)"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    return ["--experimental-wasm-exnref"] if probe.returncode == 0 else []


def fetch_pinned_silinx_fpga(git_exe: str, dest: Path) -> None:
    """Sparse-checkout only Apache-2.0 packages/silinx-fpga at SILINX_COMMIT."""
    with tempfile.TemporaryDirectory(prefix="silinx_sparse_") as tmp_str:
        repo = Path(tmp_str) / "repo"
        repo.mkdir()
        run([git_exe, "init", "-q"], cwd=repo)
        run([git_exe, "remote", "add", "origin", SILINX_REPO], cwd=repo)
        run([git_exe, "sparse-checkout", "init", "--cone"], cwd=repo)
        run([git_exe, "sparse-checkout", "set", "packages/silinx-fpga"], cwd=repo)
        run(
            [git_exe, "fetch", "--depth", "1", "--filter=blob:none", "origin", SILINX_COMMIT],
            cwd=repo,
        )
        run([git_exe, "checkout", "--detach", "FETCH_HEAD"], cwd=repo)
        head = run([git_exe, "rev-parse", "HEAD"], cwd=repo).strip()
        if head != SILINX_COMMIT:
            raise SystemExit(f"Unexpected Silinx commit {head}, expected {SILINX_COMMIT}")

        src_pkg = repo / "packages" / "silinx-fpga"
        pkg_meta = json.loads((src_pkg / "package.json").read_text(encoding="utf-8"))
        if pkg_meta.get("license") != "Apache-2.0":
            raise SystemExit(f"Unexpected license for packages/silinx-fpga: {pkg_meta.get('license')!r}")

        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src_pkg, dest)


def verify_install(prefix: Path, node_exe: str) -> dict[str, object]:
    # Verify exact npm package versions.
    installed_versions: dict[str, str] = {}
    for pkg, expected_ver in NPM_PACKAGES.items():
        pjson = prefix / "node_modules" / Path(*pkg.split("/")) / "package.json"
        if not pjson.is_file():
            raise SystemExit(f"Missing installed package: {pkg}")
        meta = json.loads(pjson.read_text(encoding="utf-8"))
        actual = str(meta.get("version", ""))
        if actual != expected_ver:
            raise SystemExit(f"Package {pkg} version {actual!r} != pinned {expected_ver!r}")
        installed_versions[pkg] = actual

    # Verify all 8 shipped device graphs and all 3 Spartan-6 chipdbs exist.
    dev_dir = prefix / "node_modules" / "silinx-fpga" / "devices"
    for fname in EXPECTED_DEVICES:
        if not (dev_dir / fname).is_file():
            raise SystemExit(f"Missing device graph: {dev_dir / fname}")

    s6_chipdb_dir = (
        prefix / "node_modules" / "@silinx" / "nextpnr-himbaechel-spartan6" / "chipdb"
    )
    for fname in EXPECTED_S6_CHIPDBS:
        if not (s6_chipdb_dir / fname).is_file():
            raise SystemExit(f"Missing Spartan-6 chipdb: {s6_chipdb_dir / fname}")

    # Smoke-test importing silinx-fpga in Node.js with isolated SILINX_CONFIG_DIR.
    flags = node_flags(node_exe)
    node_ver = run([node_exe, "-v"]).strip()
    smoke_js = r"""
import { pathToFileURL } from 'node:url';
import path from 'node:path';
const prefix = process.argv[1];
const mod = await import(pathToFileURL(path.join(prefix, 'node_modules', 'silinx-fpga', 'src', 'node.js')).href);
const s6t = await import(pathToFileURL(path.join(prefix, 'node_modules', 'silinx-fpga', 'src', 'fpga', 's6', 'timing.js')).href);
const s3eParts = [
  'xc3s100ecp132-4', 'xc3s250ecp132-4', 'xc3s500efg320-4', 'xc3s1200efg320-4',
];
const s6Parts = [
  'xc6slx9csg324-2', 'xc6slx9csg324-3',
  'xc6slx9tqg144-2', 'xc6slx9tqg144-3',
  'xc6slx16csg324-2', 'xc6slx16csg324-3',
  'xc6slx45csg324-2', 'xc6slx45csg324-3',
];
for (const p of [...s3eParts, ...s6Parts]) {
  const g = mod.findDeviceGraph(p);
  if (!g) throw new Error(`findDeviceGraph failed for ${p}`);
}
for (const p of s3eParts) {
  const db = mod.loadDb(p);
  if (!db?.pads || Object.keys(db.pads).length === 0) throw new Error(`loadDb failed for ${p}`);
}
for (const p of s6Parts) {
  const db = mod.loadBitDbS6(p);
  if (!db?.iob || !db?.slices?.lut) throw new Error(`loadBitDbS6 failed for ${p}`);
  const tm = s6t.speedModelS6(p);
  const want = p.endsWith('-2') ? 0.476 : 0.408;
  if (tm?.arcs?.Tcko !== want) throw new Error(`speedModelS6 mismatch for ${p}: Tcko=${tm?.arcs?.Tcko}`);
}
console.log('OK');
"""
    with tempfile.TemporaryDirectory(prefix="spartan_smoke_") as tmp_str:
        env = dict(os.environ)
        env["SILINX_CONFIG_DIR"] = tmp_str
        out = run([node_exe, *flags, "--input-type=module", "-e", smoke_js, str(prefix)], cwd=prefix, env=env)
        if "OK" not in out:
            raise SystemExit(f"Node smoke test failed: {out}")

    return {
        "schema": 1,
        "installed_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platform": f"{platform.system()}-{platform.machine()}",
        "node_version": node_ver,
        "node_flags": flags,
        "npm_packages": installed_versions,
        "silinx_repo": SILINX_REPO,
        "silinx_commit": SILINX_COMMIT,
        "silinx_subdir": "packages/silinx-fpga",
        "silinx_license": "Apache-2.0",
        "chipdb_xc6slx9": {
            "url": CHIPDB_LX9_URL,
            "size": CHIPDB_LX9_SIZE,
            "sha256": CHIPDB_LX9_SHA256,
        },
        "devices": EXPECTED_DEVICES,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--prefix",
        type=Path,
        default=default_prefix(),
        help=f"Installation directory (default: {default_prefix()})",
    )
    ap.add_argument("--node", default="node", help="Node.js binary name or path")
    ap.add_argument("--npm", default="npm", help="npm binary name or path")
    ap.add_argument("--git", default="git", help="git binary name or path")
    ap.add_argument("--force", action="store_true", help="Reinstall into an existing directory")
    args = ap.parse_args(argv)

    node_exe = shutil.which(args.node)
    npm_exe = shutil.which(args.npm)
    git_exe = shutil.which(args.git)
    for label, exe in (("node", node_exe), ("npm", npm_exe), ("git", git_exe)):
        if not exe:
            raise SystemExit(f"Required tool not found on PATH: {label}")

    prefix = args.prefix.expanduser().resolve()
    stamp = prefix / "spartan-toolchain.json"
    if prefix.exists():
        if stamp.is_file() and not args.force:
            print(f"Already installed at {prefix} (pass --force to reinstall).")
            return 0
        if not args.force and any(prefix.iterdir()):
            raise SystemExit(f"{prefix} already exists and is not empty. Pass --force to overwrite.")
        shutil.rmtree(prefix)

    prefix.mkdir(parents=True, exist_ok=True)
    npm_cache = prefix / ".npm-cache"

    # Write pinned package.json (no ranges).
    pkg_json = {
        "name": "logicrook-spartan-toolchain",
        "version": "1.0.0",
        "private": True,
        "dependencies": NPM_PACKAGES,
    }
    (prefix / "package.json").write_text(json.dumps(pkg_json, indent=2) + "\n", encoding="utf-8")

    print(f"[1/4] Installing pinned npm packages into {prefix} ...", flush=True)
    npm_env = dict(os.environ)
    npm_env["NPM_CONFIG_CACHE"] = str(npm_cache)
    npm_env["NPM_CONFIG_AUDIT"] = "false"
    npm_env["NPM_CONFIG_FUND"] = "false"
    npm_env["NPM_CONFIG_UPDATE_NOTIFIER"] = "false"
    run(
        [npm_exe, "install", "--no-audit", "--no-fund", "--prefer-offline"],
        cwd=prefix,
        env=npm_env,
    )
    shutil.rmtree(npm_cache, ignore_errors=True)

    print(
        f"[2/4] Updating silinx-fpga (Apache-2.0) to pinned Silinx commit {SILINX_COMMIT[:12]} ...",
        flush=True,
    )
    fetch_pinned_silinx_fpga(git_exe, prefix / "node_modules" / "silinx-fpga")

    print("[3/4] Fetching SHA-256-verified chipdb-xc6slx9.bin.gz ...", flush=True)
    chipdb_dest = (
        prefix
        / "node_modules"
        / "@silinx"
        / "nextpnr-himbaechel-spartan6"
        / "chipdb"
        / "chipdb-xc6slx9.bin.gz"
    )
    download_verified(CHIPDB_LX9_URL, chipdb_dest, CHIPDB_LX9_SIZE, CHIPDB_LX9_SHA256)

    print("[4/4] Verifying installed toolchain ...", flush=True)
    manifest = verify_install(prefix, node_exe)
    # Write stamp last so a partial install is never mistaken for complete.
    stamp.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Ready. Pass --toolchain {prefix} to scripts/open_experimental_spartan.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
