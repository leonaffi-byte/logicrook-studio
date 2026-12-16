#!/usr/bin/env python3
"""Build the optional LogicRook Artix-7 router from pinned OpenXC7 sources."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
NEXT = "7077312a9a78169c8fc43bf104bebcf1c9928e05"
MIMALLOC = "02a2f5df9d7d46d30263b83832eebeeab62dc5fe"
TARGET = "nextpnr-himbaechel-xilinx"
SUFFIX = ".exe" if os.name == "nt" else ""
BINARY = "fpgaflow-xc7" + SUFFIX
PATCHES = [
    ROOT / "patches/nextpnr-common/0006-buffer-routed-json.patch",
    ROOT / "patches/nextpnr-artix7/0001-index-router-wires-by-tile.patch",
    ROOT / "patches/nextpnr-artix7/0002-buffer-fasm.patch",
    ROOT / "patches/nextpnr-artix7/0003-cache-placement-rejections.patch",
    ROOT / "patches/nextpnr-artix7/0004-reuse-wire-lookups.patch",
    ROOT / "patches/nextpnr-artix7/0005-artix-shared-dies.patch",
    ROOT / "patches/nextpnr-artix7/0006-stop-unreachable-worker-search.patch",
    ROOT / "patches/nextpnr-artix7/0007-pack-secondary-ff.patch",
    ROOT / "patches/nextpnr-artix7/0008-cache-placement-timing-weights.patch",
    ROOT / "patches/nextpnr-artix7/0009-series7-capacity.patch",
    ROOT / "patches/nextpnr-artix7/0010-zynq-single-core.patch",
    ROOT / "patches/nextpnr-artix7/0011-kintex-bonds.patch",
    ROOT / "patches/nextpnr-artix7/0012-measure-delay-sources.patch",
    ROOT / "patches/nextpnr-artix7/0013-index-routing-names.patch",
    ROOT / "patches/nextpnr-artix7/0014-skip-zero-load-lookup.patch",
    ROOT / "patches/nextpnr-artix7/0015-time-registered-products.patch",
    ROOT / "patches/nextpnr-artix7/0016-time-input-registered-products.patch",
    ROOT / "patches/nextpnr-artix7/0017-scale-fast-placement.patch",
    ROOT / "patches/nextpnr-artix7/0018-reuse-routing-timing.patch",
    ROOT / "patches/nextpnr-artix7/0019-reuse-search-costs.patch",
    ROOT / "patches/nextpnr-artix7/0020-reduce-placement-probes.patch",
    ROOT / "patches/nextpnr-artix7/0021-spread-dense-register-banks.patch",
    ROOT / "patches/nextpnr-artix7/0022-reuse-placement-equations.patch",
]


def run(*args, cwd, **kwargs):
    return subprocess.run(args, cwd=cwd, check=True, **kwargs)


def git_env():
    # Invocations from Git hooks can otherwise point at the caller's checkout.
    env = os.environ.copy()
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX"):
        env.pop(name, None)
    return env


def source(work, name, repo, commit, local, paths=()):
    """Only export committed files. Do not modify any supplied checkout."""
    destination = work / name
    destination.mkdir()
    checkout = local or work / (name + "-git")
    env = git_env()
    if local is None:
        run("git", "init", "-q", checkout, cwd=work, env=env)
    # Removable exFAT drives lack owner metadata. Scope this to the specific
    # trusted checkout/temporary repository and this git process only.
    git = ["git", "-c", "safe.directory=" + checkout.resolve().as_posix(),
           "-C", checkout, "-c", "core.autocrlf=false"]
    if local is None:
        run(*git, "fetch", "--depth=1", "https://github.com/" + repo + ".git", commit, cwd=work, env=env)
    archive = work / (name + ".tar")
    run(*git, "archive", "--format=tar", "-o", archive, commit, *paths, cwd=work, env=env)
    with tarfile.open(archive) as pack:
        pack.extractall(destination, filter="data")
    return destination


def apply_patches(src, patches):
    # git apply can silently skip all paths if a parent's .git is discovered
    # above a nested build directory. Give the private export its own root.
    env = git_env()
    run("git", "init", "-q", cwd=src, env=env)
    git = ["git", "-c", "safe.directory=" + src.resolve().as_posix(), "-c", "core.autocrlf=false"]
    prefix = run(*git, "rev-parse", "--show-prefix", cwd=src, env=env, capture_output=True)
    if prefix.stdout.strip():
        raise RuntimeError("Router patch directory is below the active Git root")
    for patch in patches:
        run(*git, "apply", "--whitespace=error", patch, cwd=src, env=env)
        run(*git, "apply", "--check", "--reverse", patch, cwd=src, env=env)


def build(args, work, kit):
    src = source(work, "nextpnr", "openXC7/nextpnr", NEXT, args.nextpnr)
    apply_patches(src, PATCHES)
    # This source tree is private to this executable. All chip databases
    # come from the matching OpenXC7 installation via --chipdb at run time.
    opts = ["-DARCH=himbaechel", "-DHIMBAECHEL_UARCH=xilinx", "-DHIMBAECHEL_SPLIT=ON",
            "-DHIMBAECHEL_XILINX_DEVICES=", "-DEXTERNAL_CHIPDB=ON",
            "-DHIMBAECHEL_PRJXRAY_DB=" + (kit / "share/nextpnr/external/prjxray-db").as_posix(),
            "-DBUILD_GUI=OFF", "-DBUILD_PYTHON=OFF", "-DUSE_IPO=OFF",
            "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_CXX_FLAGS_RELEASE=-O3 -DNDEBUG",
            "-DCURRENT_GIT_VERSION=" + NEXT[:8]]
    stage, record = compile_router(args, work, src, opts, TARGET, BINARY, NEXT, PATCHES)
    from artix7_fabric import prepare

    record["artix7_fabric"] = prepare(kit, stage)
    (stage / "build.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf8")
    return stage


def compile_router(args, work, src, opts, target, filename, revision, patches):
    """Build a single Himbaechel microarchitecture with external databases."""
    obj = work / "build"
    licenses = [(src / "COPYING", "nextpnr-COPYING.txt")]
    if target == TARGET:
        licenses.append((ROOT / "patches/nextpnr-artix7/yosys-dsp-COPYING.txt", "yosys-dsp-COPYING.txt"))
    if os.name == "nt":
        mi = source(work, "mimalloc", "microsoft/mimalloc", MIMALLOC, args.mimalloc)
        licenses.append((mi / "LICENSE", "mimalloc-LICENSE.txt"))
        (work / "new.cc").write_text('#include <mimalloc-new-delete.h>\n', encoding="utf8")
        run("gcc", "-O3", "-DNDEBUG", "-Wno-attributes", "-I", mi / "include", "-c",
            mi / "src/static.c", "-o", "mi.o", cwd=work)
        run("g++", "-O3", "-DNDEBUG", "-std=c++17", "-I", mi / "include", "-c",
            "new.cc", "-o", "new.o", cwd=work)
        opts.extend(["-DBoost_USE_STATIC_LIBS=ON", "-DCMAKE_EXE_LINKER_FLAGS=-static -s"])
        with (src / "CMakeLists.txt").open("a", encoding="utf8") as cmake:
            cmake.write('\ntarget_sources(' + target + ' PRIVATE "${CMAKE_SOURCE_DIR}/../new.o" '
                        '"${CMAKE_SOURCE_DIR}/../mi.o")\n')

    run("cmake", "-G", "Ninja", "-S", src, "-B", obj, *opts, cwd=work)
    run("cmake", "--build", obj, "--target", target, "-j", str(args.jobs), cwd=work)
    binary = obj / (target + SUFFIX)
    if os.name == "nt":
        imports = run("objdump", "-p", binary, cwd=work, capture_output=True).stdout.lower()
        for line in imports.splitlines():
            if b"dll name" in line and any(x in line for x in (b"libstdc++", b"libboost", b"libwinpthread", b"libgcc")):
                raise SystemExit(f"Unexpected shared runtime dependency: {line!r}")
    run(binary, "--version", cwd=work)
    run(binary, "--list-uarch", cwd=work)
    stage = work / "stage"
    stage.mkdir()
    shutil.copy2(binary, stage / filename)
    for original, notice in licenses:
        shutil.copyfile(original, stage / notice)
    record = {"nextpnr": revision, "mimalloc": MIMALLOC if os.name == "nt" else None,
              "patches": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in patches},
              "sha256": hashlib.sha256(binary.read_bytes()).hexdigest()}
    return stage, record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, default=ROOT / "gui/target/release/toolchain")
    parser.add_argument("--openxc7", type=Path, help="use a specific installed OpenXC7 kit")
    parser.add_argument("--work", type=Path, help="parent directory for a new private build folder")
    parser.add_argument("--nextpnr", type=Path, help="local Git repository with the pinned OpenXC7 commit")
    parser.add_argument("--mimalloc", type=Path, help="local mimalloc Git repository (Windows only)")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    if args.jobs <= 0:
        parser.error("--jobs must be positive")
    if not hasattr(tarfile, "data_filter"):
        parser.error("Python with tarfile.data_filter is required, e.g. Python 3.12")
    base = args.toolchain.resolve()
    if not base.is_dir():
        parser.error(f"Missing LogicRook toolchain at {base}")
    target = base / "xc7-router"
    if target.exists():
        parser.error(f"{target} already exists. Choose a new --toolchain or move the existing router first.")
    kit = args.openxc7 or os.environ.get("FPGAFLOW_OPENXC7") or base / "openxc7"
    if not Path(kit).is_dir() and kit == base / "openxc7" and (base / "openxc7.path").is_file():
        kit = (base / "openxc7.path").read_text(encoding="utf8").strip()
    kit = Path(kit).resolve()
    if not (kit / "BUILD-INFO.json").is_file():
        parser.error(f"Missing OpenXC7 BUILD-INFO.json at {kit}. Run scripts/install_openxc7.py first.")
    if json.loads((kit / "BUILD-INFO.json").read_bytes()).get("nextpnr-xilinx-revision") != NEXT:
        parser.error("This router requires the pinned OpenXC7 nextpnr revision.")
    if args.work:
        args.work.mkdir(parents=True, exist_ok=True)
    for key in ("nextpnr", "mimalloc"):
        if getattr(args, key):
            setattr(args, key, getattr(args, key).resolve())
    with tempfile.TemporaryDirectory(dir=args.work, prefix="build-xc7-") as folder:
        work = Path(folder).resolve()
        os.environ.update(TEMP=str(work), TMP=str(work), TMPDIR=str(work))
        stage = build(args, work, kit)
        # Copy locally before publishing. The build may be on a different drive.
        with tempfile.TemporaryDirectory(dir=base, prefix=".xc7-") as local:
            ready = Path(local) / "ready"
            shutil.copytree(stage, ready)
            ready.rename(target)
    print("Installed", target / BINARY)
    print("Test with fpgaflow build designs/counter_artix7 --seeds 1")


if __name__ == "__main__":
    main()
