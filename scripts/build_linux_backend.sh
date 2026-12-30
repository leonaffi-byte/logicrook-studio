#!/usr/bin/env bash
# build_linux_backend.sh -- Standalone Linux (x86_64 / arm64) builder for LogicRook Studio.
#
# Fetches the pinned sources with this tree's patches (scripts/fetch_sources.sh), builds the
# backend (`toolchain/bin/fpgaflow-*`), the LogicRook Studio application (`fpgaflow-studio`)
# and the native CLI (`fpgaflow`) into dist/linux-<arch>/, and with --package the release archive.
#
# Prerequisites (Ubuntu 24.04 / Debian):
#   sudo apt-get install -y build-essential cmake ninja-build git pkg-config python3 python3-dev \
#     libboost-filesystem-dev libboost-thread-dev libboost-program-options-dev \
#     libboost-iostreams-dev libboost-system-dev libboost-python-dev libeigen3-dev \
#     zlib1g-dev bison flex iverilog ghdl-mcode \
#     libxkbcommon-dev libgl-dev libx11-dev libwayland-dev
#   # Plus rustc + cargo (https://rustup.rs)
#
# Usage:
#   ./scripts/build_linux_backend.sh [--src DIR] [--out DIR] [--jobs N] [--skip-backend] [--backend-only] [--package] [--no-db-packs]

set -euo pipefail

# A build folder configured earlier with another CMake generator (e.g. Unix Makefiles) makes
# "cmake -G Ninja" stop; clear its cache so the folder is reconfigured with Ninja.
ninja_dir() {
    if [ -f "$1/CMakeCache.txt" ] && ! grep -q '^CMAKE_GENERATOR:INTERNAL=Ninja$' "$1/CMakeCache.txt"; then
        echo "==> $1 was configured with another generator; reconfiguring with Ninja"
        rm -rf "$1/CMakeCache.txt" "$1/CMakeFiles"
    fi
}

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ARCH="$(uname -m)"
SRC_DIR="${SRC_DIR:-$HOME/fpgaflow-src}"
OUT_DIR="${OUT_DIR:-$ROOT/dist/linux-$ARCH}"
JOBS="${JOBS:-$(nproc 2>/dev/null || echo 4)}"
SKIP_BACKEND=0
BACKEND_ONLY=0
DO_PACKAGE=0
DO_DB_PACKS=1

while [ $# -gt 0 ]; do
    case "$1" in
        --src)          SRC_DIR="$2"; shift ;;
        --out)          OUT_DIR="$2"; shift ;;
        --jobs|-j)      JOBS="$2"; shift ;;
        --skip-backend) SKIP_BACKEND=1 ;;
        --backend-only) BACKEND_ONLY=1 ;;
        --package)      DO_PACKAGE=1 ;;
        --no-db-packs)  DO_DB_PACKS=0 ;;
        -h|--help)      sed -n '2,18p' "$0"; exit 0 ;;
        *)              echo "build_linux_backend.sh: unknown option $1" >&2; exit 2 ;;
    esac
    shift
done

if [ "$SKIP_BACKEND" = 1 ] && [ "$BACKEND_ONLY" = 1 ]; then
    echo "build_linux_backend.sh: --skip-backend and --backend-only cannot be combined" >&2
    exit 2
fi

# pins, device lists and the clone/patch steps: scripts/fetch_sources.sh (the same commits and patches as scripts/install_deps.sh)
source "$ROOT/scripts/fetch_sources.sh"

TC="$OUT_DIR/toolchain"
mkdir -p "$SRC_DIR" "$TC/bin" "$TC/lib/yosys" "$TC/share" "$OUT_DIR/lib"

if [ "$SKIP_BACKEND" = 0 ]; then
    # addsub1/shiftneg are compiled into fpgaflow-synth: drop plugin copies an older build left here
    rm -f "$TC/lib/yosys"/*.so
    command -v strip >/dev/null 2>&1 || { echo "$(basename "$0"): strip is not on PATH" >&2; exit 1; }
    command -v readelf >/dev/null 2>&1 || { echo "$(basename "$0"): readelf is not on PATH" >&2; exit 1; }
    echo "==> Fetching the pinned sources into $SRC_DIR and applying patches/"
    bash "$ROOT/scripts/fetch_sources.sh" --src "$SRC_DIR" yosys-nexus icestorm prjtrellis prjoxide nextpnr-ice40 nextpnr-ecp5 nextpnr-machxo2 nextpnr-nexus
    for d in yosys-nexus icestorm prjtrellis prjoxide nextpnr-ice40 nextpnr-ecp5 nextpnr-machxo2 nextpnr-nexus; do
        [ -d "$SRC_DIR/$d/.git" ] || { echo "$(basename "$0"): source $SRC_DIR/$d is missing after the fetch" >&2; exit 1; }
    done

    echo "==> [1/8] Building Yosys 0.70 (with Nexus DSP patch + static addsub1/shiftneg) -> fpgaflow-synth"
    cp -f "$ROOT/lib/yosys/addsub1.cc" "$SRC_DIR/yosys-nexus/passes/opt/addsub1.cc"
    cp -f "$ROOT/lib/yosys/shiftneg.cc" "$SRC_DIR/yosys-nexus/passes/opt/shiftneg.cc"
    grep -q "addsub1.cc" "$SRC_DIR/yosys-nexus/passes/opt/CMakeLists.txt" || \
        printf '\nyosys_pass(addsub1 addsub1.cc)\nyosys_pass(shiftneg shiftneg.cc)\n' >> "$SRC_DIR/yosys-nexus/passes/opt/CMakeLists.txt"
    ninja_dir "$SRC_DIR/yosys-nexus/build"
    cmake -G Ninja -S "$SRC_DIR/yosys-nexus" -B "$SRC_DIR/yosys-nexus/build" \
        -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$SRC_DIR/stage-yosys" \
        -DYOSYS_ENABLE_UNIT_TESTS=OFF -DBUILD_SHARED_LIBS=OFF -DYOSYS_WITHOUT_SLANG=ON \
        -DYOSYS_WITHOUT_READLINE=ON -DYOSYS_WITHOUT_EDITLINE=ON -DYOSYS_WITHOUT_LIBFFI=ON -DYOSYS_WITHOUT_TCL=ON
    cmake --build "$SRC_DIR/yosys-nexus/build" -j"$JOBS"
    cmake --install "$SRC_DIR/yosys-nexus/build"
    strip --strip-unneeded -o "$TC/bin/fpgaflow-synth" "$SRC_DIR/stage-yosys/bin/yosys"
    strip --strip-unneeded -o "$TC/bin/yosys-abc" "$SRC_DIR/stage-yosys/bin/yosys-abc"
    # Yosys and ABC must not link readline, editline, libffi, or Tcl (YOSYS_WITHOUT_READLINE also disables ABC_USE_READLINE).
    for bin in "$TC/bin/fpgaflow-synth" "$TC/bin/yosys-abc"; do
        dyn_out="$(readelf -d "$bin")" || { echo "build_linux_backend.sh: readelf failed on $(basename "$bin")" >&2; exit 1; }
        bad_libs="$(printf '%s\n' "$dyn_out" | awk -F'[][]' '/\(NEEDED\)/ {print $2}' | grep -iE '^(libreadline|libhistory|libedit|libffi|libtcl)' || true)"
        [ -z "$bad_libs" ] || { echo "build_linux_backend.sh: $(basename "$bin") unexpectedly links disabled libraries: $bad_libs" >&2; exit 1; }
    done
    rm -rf "$TC/share/yosys" && cp -r "$SRC_DIR/stage-yosys/share/yosys" "$TC/share/yosys"

    echo "==> [2/8] Building Project IceStorm -> fpgaflow-pack-ice40, fpgaflow-time-ice40"
    make -C "$SRC_DIR/icestorm" -j"$JOBS" ICEPROG=0 PREFIX="$SRC_DIR/stage-icestorm"
    make -C "$SRC_DIR/icestorm" install ICEPROG=0 PREFIX="$SRC_DIR/stage-icestorm"
    strip --strip-unneeded -o "$TC/bin/fpgaflow-pack-ice40" "$SRC_DIR/stage-icestorm/bin/icepack"
    strip --strip-unneeded -o "$TC/bin/fpgaflow-time-ice40" "$SRC_DIR/stage-icestorm/bin/icetime"
    rm -rf "$TC/share/icebox" && cp -r "$SRC_DIR/stage-icestorm/share/icebox" "$TC/share/icebox"

    echo "==> [3/8] Building Project Trellis -> fpgaflow-pack-ecp5"
    # pytrellis (BUILD_PYTHON=ON) is needed: nextpnr-ecp5 and nextpnr-machxo2 make their chip databases with it
    ninja_dir "$SRC_DIR/prjtrellis/libtrellis/build"
    cmake -G Ninja -S "$SRC_DIR/prjtrellis/libtrellis" -B "$SRC_DIR/prjtrellis/libtrellis/build" \
        -DBUILD_PYTHON=ON -DBUILD_SHARED=OFF -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$SRC_DIR/stage-trellis"
    cmake --build "$SRC_DIR/prjtrellis/libtrellis/build" -j"$JOBS"
    cmake --install "$SRC_DIR/prjtrellis/libtrellis/build"
    # with BUILD_SHARED=OFF Trellis installs no library, but nextpnr-ecp5/-machxo2 look for pytrellis in <prefix>/lib/trellis
    mkdir -p "$SRC_DIR/stage-trellis/lib/trellis"
    cp -f "$SRC_DIR/prjtrellis/libtrellis/build"/pytrellis*.so "$SRC_DIR/stage-trellis/lib/trellis/"
    strip --strip-unneeded -o "$TC/bin/fpgaflow-pack-ecp5" "$SRC_DIR/stage-trellis/bin/ecppack"
    strip --strip-unneeded -o "$TC/bin/fpgaflow-unpack-ecp5" "$SRC_DIR/stage-trellis/bin/ecpunpack"
    strip --strip-unneeded -o "$TC/bin/fpgaflow-pll-ecp5" "$SRC_DIR/stage-trellis/bin/ecppll"
    # Trellis was built with -DBUILD_SHARED=OFF; drop any stale libtrellis.so* left by an earlier build
    rm -f "$TC/lib/libtrellis.so" "$TC/lib/libtrellis.so".*
    mkdir -p "$TC/share/trellis"
    rm -rf "$TC/share/trellis/database" && cp -r "$SRC_DIR/stage-trellis/share/trellis/database" "$TC/share/trellis/database"

    echo "==> [4/8] Building Project Oxide -> fpgaflow-pack-nexus"
    # upstream prjoxide ships no Cargo.lock: use the one pinned in this tree so every build gets the same crates
    cp -f "$ROOT/patches/prjoxide/Cargo.lock" "$SRC_DIR/prjoxide/libprjoxide/Cargo.lock"
    (cd "$SRC_DIR/prjoxide/libprjoxide" && cargo build --locked --release --bin prjoxide)
    # nextpnr-nexus runs $OXIDE_INSTALL_PREFIX/bin/prjoxide to make its chip database
    mkdir -p "$SRC_DIR/stage-oxide/bin"
    cp -f "$SRC_DIR/prjoxide/libprjoxide/target/release/prjoxide" "$SRC_DIR/stage-oxide/bin/prjoxide"
    strip --strip-unneeded -o "$TC/bin/fpgaflow-pack-nexus" "$SRC_DIR/prjoxide/libprjoxide/target/release/prjoxide"
    mkdir -p "$TC/share/oxide"
    rm -rf "$TC/share/oxide/database" && cp -r "$SRC_DIR/prjoxide/database" "$TC/share/oxide/database"

    build_nextpnr() {
        local arch="$1" dir="$2" extra="$3"
        # shellcheck disable=SC2086
        ninja_dir "$SRC_DIR/$dir/build"
        cmake -G Ninja -S "$SRC_DIR/$dir" -B "$SRC_DIR/$dir/build" -DARCH="$arch" \
            -DBUILD_GUI=OFF -DBUILD_PYTHON=OFF -DBUILD_TESTS=OFF -DCMAKE_BUILD_TYPE=Release -DEXTERNAL_CHIPDB=ON $extra
        local np_jobs="$JOBS"
        [ "$arch" = "machxo2" ] && [ "$np_jobs" -gt 2 ] && np_jobs=2
        cmake --build "$SRC_DIR/$dir/build" -j"$np_jobs"
        strip --strip-unneeded -o "$TC/bin/fpgaflow-pnr-$arch" "$SRC_DIR/$dir/build/nextpnr-$arch"
        # chip databases are files next to the program (share/nextpnr/<arch>), not built into it: they go in
        # the per-family database packs, and nextpnr finds them there (patches/nextpnr-common)
        rm -rf "$TC/share/nextpnr/$arch" && mkdir -p "$TC/share/nextpnr/$arch"
        cp -f "$SRC_DIR/$dir/build/$arch"/chipdb-*.bin "$TC/share/nextpnr/$arch/"
    }

    echo "==> [5/8] Building nextpnr-ice40 -> fpgaflow-pnr-ice40"
    build_nextpnr ice40 nextpnr-ice40 "-DICE40_DEVICES=$ICE40_DEVICES -DICESTORM_INSTALL_PREFIX=$SRC_DIR/stage-icestorm"

    echo "==> [6/8] Building nextpnr-ecp5 -> fpgaflow-pnr-ecp5"
    build_nextpnr ecp5 nextpnr-ecp5 "-DTRELLIS_INSTALL_PREFIX=$SRC_DIR/stage-trellis"

    echo "==> [7/8] Building nextpnr-machxo2 -> fpgaflow-pnr-machxo2"
    build_nextpnr machxo2 nextpnr-machxo2 "-DMACHXO2_DEVICES=$MACHXO_DEVICES -DTRELLIS_INSTALL_PREFIX=$SRC_DIR/stage-trellis"

    echo "==> [8/8] Building nextpnr-nexus -> fpgaflow-pnr-nexus"
    build_nextpnr nexus nextpnr-nexus "-DOXIDE_INSTALL_PREFIX=$SRC_DIR/stage-oxide"
fi

if [ "$BACKEND_ONLY" = 1 ]; then
    echo "==> Linux backend complete: $TC"
    exit 0
fi

echo "==> Building native Rust GUI (fpgaflow-studio) & CLI (fpgaflow)"
(cd "$ROOT/gui" && cargo build --locked --release --bins)
cp -f "$ROOT/gui/target/release/fpgaflow-studio" "$OUT_DIR/fpgaflow-studio"
cp -f "$ROOT/gui/target/release/fpgaflow"        "$OUT_DIR/fpgaflow"
cp -f "$ROOT/gui/target/release/fpgaflow"        "$TC/bin/fpgaflow"

cp -f "$ROOT/lib/devices.tsv" "$OUT_DIR/lib/devices.tsv"
cp -f "$ROOT/gui/assets/brand/app.png" "$OUT_DIR/logicrook.png"
cp -f "$ROOT/scripts/install.sh" "$OUT_DIR/install.sh"
chmod 0755 "$OUT_DIR/install.sh"
cp -f "$ROOT/scripts/70-logicrook-fpga.rules" "$OUT_DIR/70-logicrook-fpga.rules"
cp -f "$ROOT/LICENSE" "$OUT_DIR/LICENSE"
cp -f "$ROOT/THIRD_PARTY_LICENSES.md" "$OUT_DIR/THIRD_PARTY_LICENSES.md"

echo "==> Verifying Linux bundle with doctor"
"$OUT_DIR/fpgaflow" doctor

if [ "$DO_PACKAGE" = 1 ]; then
    # the chip database packs are the same on every OS: this build makes them for the release
    python3 -B "$ROOT/scripts/release_files.py" --stage "$OUT_DIR" --src "$SRC_DIR"
    if [ "$DO_DB_PACKS" = 1 ]; then
        bash "$ROOT/scripts/package_release.sh" --platform "linux-$ARCH" --stage "$OUT_DIR" --db-packs
    else
        bash "$ROOT/scripts/package_release.sh" --platform "linux-$ARCH" --stage "$OUT_DIR"
    fi
fi

echo "==> Linux build complete: $OUT_DIR"
