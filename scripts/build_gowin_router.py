#!/usr/bin/env python3
"""Build the LogicRook Gowin router with exact-grade and explicitly untimed modes."""
import argparse
import json
import os
from pathlib import Path
import shutil
import tarfile
import tempfile

from build_artix7_router import ROOT, SUFFIX, apply_patches, compile_router, source

NEXT = "43d068fb38303d5b03f6c03e438f70b33508784c"
BINARY = "fpgaflow-gowin" + SUFFIX
PATCHES = [
    ROOT / "patches/nextpnr-common/0006-buffer-routed-json.patch",
    ROOT / "patches/nextpnr-gowin/0001-exact-speed-grades.patch",
    ROOT / "patches/nextpnr-gowin/0005-untimed-parts.patch",
    ROOT / "patches/nextpnr-gowin/0006-index-global-routes.patch",
    ROOT / "patches/nextpnr-gowin/0007-compare-models.patch",
    ROOT / "patches/nextpnr-gowin/0009-output-register.patch",
    ROOT / "patches/nextpnr-gowin/0010-placement-and-routing-costs.patch",
    ROOT / "patches/nextpnr-gowin/0011-model-paths.patch",
    ROOT / "patches/nextpnr-gowin/0012-model-margins.patch",
    ROOT / "patches/nextpnr-gowin/0013-share-source-search.patch",
]


AREA_PATCH = ROOT / "patches/nextpnr-gowin/0002-alu-registers.patch"


def build(args, work, *, extra_patches=()):
    src = source(work, "nextpnr", "YosysHQ/nextpnr", NEXT, args.nextpnr)
    area = [
        AREA_PATCH,
        ROOT / "patches/nextpnr-gowin/0014-untimed-gw5a-oreg.patch",
        ROOT / "patches/nextpnr-gowin/0015-small-output-registers.patch",
    ] if args.area else []
    patches = [*PATCHES, *area, *extra_patches]
    apply_patches(src, patches)
    opts = ["-DARCH=himbaechel", "-DHIMBAECHEL_UARCH=gowin", "-DHIMBAECHEL_SPLIT=ON",
            "-DHIMBAECHEL_GOWIN_DEVICES=", "-DEXTERNAL_CHIPDB=ON",
            "-DBUILD_GUI=OFF", "-DBUILD_PYTHON=OFF", "-DUSE_IPO=OFF",
            "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_CXX_FLAGS_RELEASE=-O3 -DNDEBUG",
            "-DCURRENT_GIT_VERSION=" + NEXT[:8]]
    stage, record = compile_router(args, work, src, opts, "nextpnr-himbaechel-gowin",
                                   BINARY, NEXT, patches)
    (stage / "build.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf8")
    return stage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, default=ROOT / "gui/target/release/toolchain")
    parser.add_argument("--work", type=Path, help="parent directory for a new private build folder")
    parser.add_argument("--nextpnr", type=Path, help="local Git repository with the pinned nextpnr commit")
    parser.add_argument("--mimalloc", type=Path, help="local mimalloc Git repository (Windows only)")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--area", action="store_true", help="install the optional ALU register placement router")
    args = parser.parse_args()
    if args.jobs <= 0:
        parser.error("--jobs must be positive")
    if not hasattr(tarfile, "data_filter"):
        parser.error("Python with tarfile.data_filter is required, e.g. Python 3.12")
    base = args.toolchain.resolve()
    if not base.is_dir():
        parser.error(f"Missing LogicRook toolchain at {base}")
    target = base / ("gowin-area" if args.area else "gowin-router")
    if target.exists():
        parser.error(f"{target} already exists. Choose a new --toolchain or move the existing router first.")
    if args.work:
        args.work.mkdir(parents=True, exist_ok=True)
    for key in ("nextpnr", "mimalloc"):
        if getattr(args, key):
            setattr(args, key, getattr(args, key).resolve())
    with tempfile.TemporaryDirectory(dir=args.work, prefix="build-gowin-") as folder:
        work = Path(folder).resolve()
        os.environ.update(TEMP=str(work), TMP=str(work), TMPDIR=str(work))
        stage = build(args, work)
        # Copy locally before publishing. The build may be on a different drive.
        with tempfile.TemporaryDirectory(dir=base, prefix=".gowin-") as local:
            ready = Path(local) / "ready"
            shutil.copytree(stage, ready)
            ready.rename(target)
    print("Installed", target / BINARY)


if __name__ == "__main__":
    main()
