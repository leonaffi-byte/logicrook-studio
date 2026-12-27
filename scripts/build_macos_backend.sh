#!/usr/bin/env bash
# build_macos_backend.sh -- Native macOS (Apple Silicon arm64 & Intel x86_64) builder
# for LogicRook Studio (`LogicRook Studio.app` + standalone `fpgaflow` CLI + 4-family backend).
#
# Installs build/simulation dependencies via Homebrew, fetches the pinned sources with this
# tree's patches (scripts/fetch_sources.sh), builds the four families' tools, Yosys 0.70 (with
# the addsub1 and shiftneg passes compiled in), LogicRook Studio and the native CLI, assembles
# `LogicRook Studio.app`, and with --package produces a `.dmg` and a `.tar.gz`.
# Env: VERSION (the bundle version, X.Y.Z[-pre]; default 0.0.0-dev).
#
# Usage:
#   ./scripts/build_macos_backend.sh [--src DIR] [--out DIR] [--jobs N] [--skip-brew] [--skip-backend] [--backend-only] [--package]

set -euo pipefail

# Everything shipped must run on the macOS in Info.plist (LSMinimumSystemVersion): clang, CMake, b2 and cargo build for it
export MACOSX_DEPLOYMENT_TARGET=13.0

# A build folder configured earlier with another CMake generator (e.g. Unix Makefiles) makes
# "cmake -G Ninja" stop, and one configured for another macOS target keeps that target and its
# library paths (Homebrew Boost); clear its cache so the folder is reconfigured.
ninja_dir() {
    if [ -f "$1/CMakeCache.txt" ] && { ! grep -q '^CMAKE_GENERATOR:INTERNAL=Ninja$' "$1/CMakeCache.txt" ||
        ! grep -q "^CMAKE_OSX_DEPLOYMENT_TARGET:STRING=$MACOSX_DEPLOYMENT_TARGET\$" "$1/CMakeCache.txt"; }; then
        echo "==> $1 was configured with another generator or macOS target; reconfiguring"
        rm -rf "$1/CMakeCache.txt" "$1/CMakeFiles"
    fi
}

if [ "$(uname -s)" != "Darwin" ]; then
    echo "build_macos_backend.sh: must be run on macOS (Darwin)." >&2
    exit 1
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ARCH="$(uname -m)" # arm64 or x86_64
SRC_DIR="${SRC_DIR:-$HOME/fpgaflow-src}"
OUT_DIR="${OUT_DIR:-$ROOT/dist/macos-$ARCH}"
JOBS="${JOBS:-$(sysctl -n hw.ncpu 2>/dev/null || echo 4)}"
SKIP_BREW=0
SKIP_BACKEND=0
BACKEND_ONLY=0
DO_PACKAGE=0

while [ $# -gt 0 ]; do
    case "$1" in
        --src)          SRC_DIR="$2"; shift ;;
        --out)          OUT_DIR="$2"; shift ;;
        --jobs|-j)      JOBS="$2"; shift ;;
        --skip-brew)    SKIP_BREW=1 ;;
        --skip-backend) SKIP_BACKEND=1 ;;
        --backend-only) BACKEND_ONLY=1 ;;
        --package)      DO_PACKAGE=1 ;;
        -h|--help)      sed -n '2,13p' "$0"; exit 0 ;;
        *)              echo "build_macos_backend.sh: unknown option $1" >&2; exit 2 ;;
    esac
    shift
done

if [ "$SKIP_BACKEND" = 1 ] && [ "$BACKEND_ONLY" = 1 ]; then
    echo "build_macos_backend.sh: --skip-backend and --backend-only cannot be combined" >&2
    exit 2
fi

check_macho_dir() {
    local dir="$1" bad=0 f ext minos
    echo "==> Checking every program in $dir loads only system libraries and runs on macOS $MACOSX_DEPLOYMENT_TARGET"
    while IFS= read -r f; do
        file -b "$f" | grep -q Mach-O || continue
        ext=$(otool -L "$f" | tail -n +2 | awk '{print $1}' | grep -Ev '^(/usr/lib/|/System/)' || true)
        minos=$(otool -l "$f" | awk '/minos/ {print $2; exit}')
        [ -z "$ext" ] || { echo "  $f links outside the system: $ext" >&2; bad=1; }
        [ "$(printf '%s\n' "$minos" "$MACOSX_DEPLOYMENT_TARGET" | sort -V | tail -1)" = "$MACOSX_DEPLOYMENT_TARGET" ] || { echo "  $f needs macOS $minos" >&2; bad=1; }
    done < <(find "$dir" -type f \( -perm -u+x -o -name '*.dylib' -o -name '*.so' \))
    [ "$bad" = 0 ] || { echo "build_macos_backend.sh: the bundle is not self-contained (above)" >&2; exit 1; }
}

BREW_PREFIX="$(brew --prefix 2>/dev/null || true)"
if [ -n "$BREW_PREFIX" ]; then
    export PATH="$BREW_PREFIX/opt/bison/bin:$BREW_PREFIX/opt/flex/bin:$BREW_PREFIX/bin:$PATH"
fi
if [ "$SKIP_BREW" = 0 ]; then
    command -v brew >/dev/null 2>&1 || {
        echo "Homebrew not found. Install it from https://brew.sh first." >&2
        exit 1
    }
    BREW_PREFIX="$(brew --prefix)"
    export PATH="$BREW_PREFIX/opt/bison/bin:$BREW_PREFIX/opt/flex/bin:$BREW_PREFIX/bin:$PATH"
    # Install only what this build actually uses, without upgrading preinstalled formulae from source
    # (critical on Intel macOS where Homebrew no longer ships bottles). Static Boost 1.92.0 is built below,
    # prjtrellis uses its bundled pybind11 (not boost-python3), and Yosys disables readline/libffi/Tcl.
    BREW_PKGS=()
    if [ "$SKIP_BACKEND" = 0 ]; then
        command -v cmake >/dev/null 2>&1 || BREW_PKGS+=(cmake)
        command -v ninja >/dev/null 2>&1 || BREW_PKGS+=(ninja)
        command -v pkg-config >/dev/null 2>&1 || BREW_PKGS+=(pkg-config)
        [ -d "$BREW_PREFIX/opt/eigen/include" ] || BREW_PKGS+=(eigen)
        [ -x "$BREW_PREFIX/opt/bison/bin/bison" ] || BREW_PKGS+=(bison)
        [ -x "$BREW_PREFIX/opt/flex/bin/flex" ] || BREW_PKGS+=(flex)
        python3 -c 'import os, sys, sysconfig; sys.exit(0 if sys.version_info >= (3, 7) and os.path.isfile(os.path.join(sysconfig.get_path("include") or "", "Python.h")) else 1)' 2>/dev/null || BREW_PKGS+=(python@3.12)
    fi
    if [ "$BACKEND_ONLY" = 0 ]; then
        command -v iverilog >/dev/null 2>&1 || BREW_PKGS+=(icarus-verilog)
    fi
    if [ ${#BREW_PKGS[@]} -gt 0 ]; then
        echo "==> Installing macOS build & simulation dependencies via Homebrew: ${BREW_PKGS[*]}"
        HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_UPGRADE=1 HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK=1 \
            brew install "${BREW_PKGS[@]}"
    fi
    if [ -d "$BREW_PREFIX/opt/python@3.12/bin" ]; then
        export PATH="$BREW_PREFIX/opt/python@3.12/bin:$PATH"
    fi
    if [ "$BACKEND_ONLY" = 0 ] && ! command -v ghdl >/dev/null 2>&1; then
        # GHDL (VHDL simulation) is optional; its Homebrew cask is disabled since 2026-09-01 (Gatekeeper)
        HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_UPGRADE=1 HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK=1 \
            brew install ghdl || echo "==> GHDL not installed: VHDL simulation stays optional"
    fi
fi
# The shipped tools link no Homebrew library (they must run without it): Boost is built static below,
# Yosys is built without readline/libffi/Tcl and with its bundled fmt.

# Boost for nextpnr and Trellis, static, built for $MACOSX_DEPLOYMENT_TARGET (Homebrew's is shared and built for this Mac's macOS)
BOOST_VER=1.92.0
BOOST_URL="https://github.com/boostorg/boost/releases/download/boost-$BOOST_VER/boost-$BOOST_VER-b2-nodocs.tar.xz"
BOOST_SHA256=ea7b982002cc9dfbe59b0b217b206f470dc75f3de0bb2973d844118934d82411

# pins, device lists and the clone/patch steps: scripts/fetch_sources.sh (the same commits and patches as scripts/install_deps.sh)
source "$ROOT/scripts/fetch_sources.sh"

APP_DIR="$OUT_DIR/LogicRook Studio.app"
TC="$APP_DIR/Contents/Resources/toolchain"
mkdir -p "$SRC_DIR" "$APP_DIR/Contents/MacOS" "$TC/bin" "$TC/lib" "$TC/share" "$OUT_DIR/lib"

if [ "$SKIP_BACKEND" = 0 ]; then
    install_stripped() {
        cp -f "$1" "$2"
        strip -x "$2"
    }
    echo "==> Fetching the pinned sources into $SRC_DIR and applying patches/"
    bash "$ROOT/scripts/fetch_sources.sh" --src "$SRC_DIR" yosys-nexus icestorm prjtrellis prjoxide nextpnr-ice40 nextpnr-ecp5 nextpnr-machxo2 nextpnr-nexus
    for d in yosys-nexus icestorm prjtrellis prjoxide nextpnr-ice40 nextpnr-ecp5 nextpnr-machxo2 nextpnr-nexus; do
        [ -d "$SRC_DIR/$d/.git" ] || { echo "$(basename "$0"): source $SRC_DIR/$d is missing after the fetch" >&2; exit 1; }
    done

    BOOST_PREFIX="$SRC_DIR/stage-boost-$BOOST_VER-macos$MACOSX_DEPLOYMENT_TARGET"
    if [ ! -f "$BOOST_PREFIX/lib/cmake/Boost-$BOOST_VER/BoostConfig.cmake" ]; then
        echo "==> [0/8] Building static Boost $BOOST_VER for macOS $MACOSX_DEPLOYMENT_TARGET"
        curl -fsSL -o "$SRC_DIR/boost-$BOOST_VER.tar.xz" "$BOOST_URL"
        echo "$BOOST_SHA256  $SRC_DIR/boost-$BOOST_VER.tar.xz" | shasum -a 256 -c -
        rm -rf "$SRC_DIR/boost-$BOOST_VER" && tar -xf "$SRC_DIR/boost-$BOOST_VER.tar.xz" -C "$SRC_DIR"
        (cd "$SRC_DIR/boost-$BOOST_VER" && ./bootstrap.sh --with-toolset=clang &&
            ./b2 -j"$JOBS" -d0 --prefix="$BOOST_PREFIX" toolset=clang link=static runtime-link=shared variant=release threading=multi \
                cflags="-mmacosx-version-min=$MACOSX_DEPLOYMENT_TARGET" cxxflags="-mmacosx-version-min=$MACOSX_DEPLOYMENT_TARGET" \
                linkflags="-mmacosx-version-min=$MACOSX_DEPLOYMENT_TARGET" -sNO_BZIP2=1 -sNO_ZSTD=1 -sNO_LZMA=1 \
                --with-atomic --with-chrono --with-container --with-date_time --with-filesystem --with-iostreams \
                --with-program_options --with-random --with-system --with-thread install)
    fi
    BOOST_CMAKE="-DBoost_DIR=$BOOST_PREFIX/lib/cmake/Boost-$BOOST_VER -DBoost_USE_STATIC_LIBS=ON"

    echo "==> [1/8] Building Yosys 0.70 (with Nexus DSP patch + static addsub1/shiftneg) -> fpgaflow-synth"
    cp -f "$ROOT/lib/yosys/addsub1.cc" "$SRC_DIR/yosys-nexus/passes/opt/addsub1.cc"
    cp -f "$ROOT/lib/yosys/shiftneg.cc" "$SRC_DIR/yosys-nexus/passes/opt/shiftneg.cc"
    grep -q "addsub1.cc" "$SRC_DIR/yosys-nexus/passes/opt/CMakeLists.txt" || \
        printf '\nyosys_pass(addsub1 addsub1.cc)\nyosys_pass(shiftneg shiftneg.cc)\n' >> "$SRC_DIR/yosys-nexus/passes/opt/CMakeLists.txt"
    ninja_dir "$SRC_DIR/yosys-nexus/build"
    cmake -G Ninja -S "$SRC_DIR/yosys-nexus" -B "$SRC_DIR/yosys-nexus/build" \
        -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$SRC_DIR/stage-yosys" \
        -DYOSYS_ENABLE_UNIT_TESTS=OFF -DBUILD_SHARED_LIBS=OFF -DYOSYS_WITHOUT_SLANG=ON \
        -DYOSYS_WITHOUT_READLINE=ON -DYOSYS_WITHOUT_LIBFFI=ON -DYOSYS_WITHOUT_TCL=ON -DYOSYS_USE_BUNDLED_LIBS=ON
    cmake --build "$SRC_DIR/yosys-nexus/build" -j"$JOBS"
    cmake --install "$SRC_DIR/yosys-nexus/build"
    install_stripped "$SRC_DIR/stage-yosys/bin/yosys" "$TC/bin/fpgaflow-synth"
    install_stripped "$SRC_DIR/stage-yosys/bin/yosys-abc" "$TC/bin/yosys-abc"
    rm -rf "$TC/share/yosys" && cp -r "$SRC_DIR/stage-yosys/share/yosys" "$TC/share/yosys"

    echo "==> [2/8] Building Project IceStorm -> fpgaflow-pack-ice40, fpgaflow-time-ice40"
    # make does not rebuild objects made for another macOS target: start clean when the target changed
    [ "$(cat "$SRC_DIR/stage-icestorm/.macos-target" 2>/dev/null)" = "$MACOSX_DEPLOYMENT_TARGET" ] || make -C "$SRC_DIR/icestorm" clean ICEPROG=0
    make -C "$SRC_DIR/icestorm" -j"$JOBS" ICEPROG=0 PREFIX="$SRC_DIR/stage-icestorm"
    make -C "$SRC_DIR/icestorm" install ICEPROG=0 PREFIX="$SRC_DIR/stage-icestorm"
    echo "$MACOSX_DEPLOYMENT_TARGET" > "$SRC_DIR/stage-icestorm/.macos-target"
    install_stripped "$SRC_DIR/stage-icestorm/bin/icepack" "$TC/bin/fpgaflow-pack-ice40"
    install_stripped "$SRC_DIR/stage-icestorm/bin/icetime" "$TC/bin/fpgaflow-time-ice40"
    rm -rf "$TC/share/icebox" && cp -r "$SRC_DIR/stage-icestorm/share/icebox" "$TC/share/icebox"

    echo "==> [3/8] Building Project Trellis -> fpgaflow-pack-ecp5"
    # pytrellis (BUILD_PYTHON=ON) is needed: nextpnr-ecp5 and nextpnr-machxo2 make their chip databases with it
    ninja_dir "$SRC_DIR/prjtrellis/libtrellis/build"
    cmake -G Ninja -S "$SRC_DIR/prjtrellis/libtrellis" -B "$SRC_DIR/prjtrellis/libtrellis/build" \
        -DBUILD_PYTHON=ON -DBUILD_SHARED=OFF -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$SRC_DIR/stage-trellis" $BOOST_CMAKE
    cmake --build "$SRC_DIR/prjtrellis/libtrellis/build" -j"$JOBS"
    cmake --install "$SRC_DIR/prjtrellis/libtrellis/build"
    # with BUILD_SHARED=OFF Trellis installs no library, but nextpnr-ecp5/-machxo2 look for pytrellis in <prefix>/lib/trellis
    mkdir -p "$SRC_DIR/stage-trellis/lib/trellis"
    cp -f "$SRC_DIR/prjtrellis/libtrellis/build"/pytrellis*.so "$SRC_DIR/stage-trellis/lib/trellis/"
    install_stripped "$SRC_DIR/stage-trellis/bin/ecppack" "$TC/bin/fpgaflow-pack-ecp5"
    install_stripped "$SRC_DIR/stage-trellis/bin/ecpunpack" "$TC/bin/fpgaflow-unpack-ecp5"
    install_stripped "$SRC_DIR/stage-trellis/bin/ecppll" "$TC/bin/fpgaflow-pll-ecp5"
    mkdir -p "$TC/share/trellis"
    rm -rf "$TC/share/trellis/database" && cp -r "$SRC_DIR/stage-trellis/share/trellis/database" "$TC/share/trellis/database"

    echo "==> [4/8] Building Project Oxide -> fpgaflow-pack-nexus"
    # upstream prjoxide ships no Cargo.lock: use the one pinned in this tree so every build gets the same crates
    cp -f "$ROOT/patches/prjoxide/Cargo.lock" "$SRC_DIR/prjoxide/libprjoxide/Cargo.lock"
    (cd "$SRC_DIR/prjoxide/libprjoxide" && cargo build --locked --release --bin prjoxide)
    # nextpnr-nexus runs $OXIDE_INSTALL_PREFIX/bin/prjoxide to make its chip database
    mkdir -p "$SRC_DIR/stage-oxide/bin"
    cp -f "$SRC_DIR/prjoxide/libprjoxide/target/release/prjoxide" "$SRC_DIR/stage-oxide/bin/prjoxide"
    install_stripped "$SRC_DIR/prjoxide/libprjoxide/target/release/prjoxide" "$TC/bin/fpgaflow-pack-nexus"
    mkdir -p "$TC/share/oxide"
    rm -rf "$TC/share/oxide/database" && cp -r "$SRC_DIR/prjoxide/database" "$TC/share/oxide/database"

    build_nextpnr() {
        local arch="$1" dir="$2" extra="$3"
        # shellcheck disable=SC2086
        ninja_dir "$SRC_DIR/$dir/build"
        cmake -G Ninja -S "$SRC_DIR/$dir" -B "$SRC_DIR/$dir/build" -DARCH="$arch" \
            -DBUILD_GUI=OFF -DBUILD_PYTHON=OFF -DBUILD_TESTS=OFF -DCMAKE_BUILD_TYPE=Release -DEXTERNAL_CHIPDB=ON $BOOST_CMAKE $extra
        local np_jobs="$JOBS"
        [ "$arch" = "machxo2" ] && [ "$np_jobs" -gt 2 ] && np_jobs=2
        cmake --build "$SRC_DIR/$dir/build" -j"$np_jobs"
        install_stripped "$SRC_DIR/$dir/build/nextpnr-$arch" "$TC/bin/fpgaflow-pnr-$arch"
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
    check_macho_dir "$TC"
    echo "==> macOS backend complete: $TC"
    exit 0
fi

echo "==> Building native Rust GUI (fpgaflow-studio) & CLI (fpgaflow) for macOS ($ARCH)"
(cd "$ROOT/gui" && cargo build --locked --release --bins)
cp -f "$ROOT/gui/target/release/fpgaflow-studio" "$APP_DIR/Contents/MacOS/fpgaflow-studio"
cp -f "$ROOT/gui/target/release/fpgaflow"        "$TC/bin/fpgaflow"
ln -sfn "LogicRook Studio.app/Contents/Resources/toolchain/bin/fpgaflow" "$OUT_DIR/fpgaflow"
ln -sfn "LogicRook Studio.app/Contents/Resources/toolchain"              "$OUT_DIR/toolchain"

VERSION="${VERSION:-$(sed -n 's/^version = "\(.*\)"$/\1/p' "$ROOT/gui/Cargo.toml" | head -1)}"
# CFBundleVersion / CFBundleShortVersionString: numbers only (the release version without a pre-release suffix)
PLIST_VER="${VERSION%%-*}"
case "$PLIST_VER" in *[!0-9.]*|"") echo "build_macos_backend.sh: VERSION $VERSION is not a version number" >&2; exit 2 ;; esac
cat > "$APP_DIR/Contents/Info.plist" << EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key>
    <string>LogicRook Studio</string>
    <key>CFBundleDisplayName</key>
    <string>LogicRook Studio</string>
    <key>CFBundleIconFile</key>
    <string>LogicRook.icns</string>
    <key>CFBundleIdentifier</key>
    <string>io.fpgaflow.studio</string>
    <key>CFBundleVersion</key>
    <string>$PLIST_VER</string>
    <key>CFBundleShortVersionString</key>
    <string>$PLIST_VER</string>
    <key>CFBundleExecutable</key>
    <string>fpgaflow-studio</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>LSMinimumSystemVersion</key>
    <string>13.0</string>
</dict>
</plist>
EOF

cp -f "$ROOT/lib/devices.tsv" "$OUT_DIR/lib/devices.tsv"
cp -f "$ROOT/gui/assets/brand/app.icns" "$APP_DIR/Contents/Resources/LogicRook.icns"
cp -f "$ROOT/lib/devices.tsv" "$APP_DIR/Contents/Resources/devices.tsv"
cp -f "$ROOT/LICENSE" "$OUT_DIR/LICENSE"
cp -f "$ROOT/THIRD_PARTY_LICENSES.md" "$OUT_DIR/THIRD_PARTY_LICENSES.md"

check_macho_dir "$APP_DIR"

echo "==> Verifying macOS bundle with doctor"
"$TC/bin/fpgaflow" doctor

if [ "$DO_PACKAGE" = 1 ]; then
    python3 -B "$ROOT/scripts/release_files.py" --stage "$OUT_DIR" --src "$SRC_DIR"
    bash "$ROOT/scripts/package_release.sh" --platform "macos-$ARCH" --stage "$OUT_DIR"
fi

echo "==> macOS build complete: $APP_DIR"
