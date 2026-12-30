#!/usr/bin/env bash
# build_win64_backend.sh -- MSYS2 MinGW64 build of the native Windows x64 toolchain (`toolchain/`) that the
# LogicRook Studio GUI and the Rust `fpgaflow` CLI run.
#
# Run from an MSYS2 MINGW64 shell (MSYSTEM=MINGW64) with packages:
#   pacman -S --needed git mingw-w64-x86_64-gcc mingw-w64-x86_64-cmake mingw-w64-x86_64-ninja \
#     mingw-w64-x86_64-boost mingw-w64-x86_64-eigen3 mingw-w64-x86_64-python \
#     mingw-w64-x86_64-zlib bison flex \
#     mingw-w64-x86_64-pkgconf mingw-w64-x86_64-binutils
# plus cargo/rustc on PATH (Project Oxide), and mingw-w64-x86_64-readline if bundling MSYS2 iverilog/vvp.
#
# Usage:
#   ./scripts/build_win64_backend.sh [--no-fetch]
#   Env: SRC_DIR (sources, default ~/fpgaflow-src), OUT_DIR (default <repo>/toolchain), BUILD_TMP, JOBS.
#   By default the sources are fetched first at the pinned commits with this tree's patches applied
#   (scripts/fetch_sources.sh, the same as scripts/install_deps.sh). --no-fetch builds an SRC_DIR prepared
#   otherwise; every source must then be there, or the script stops before building anything.
#
# Windows-specific settings applied here:
#   1. -DUSE_IPO=OFF for all nextpnr builds (MinGW64 LTO link failures).
#   2. every nextpnr is built with -DEXTERNAL_CHIPDB=ON and its chipdb-*.bin files go to share/nextpnr/<arch>, from
#      where the per-family database packs are made (nextpnr-machxo2 would exceed the 2 GB PE32+ limit otherwise).
#   3. prjtrellis libtrellis/src/Util.cpp allocates argv one slot short on Win32 (the NULL terminator
#      overflows); fixed with a sed below. -DBoost_USE_STATIC_LIBS=OFF so libtrellis links shared Boost.
#   4. lib/yosys/{addsub1,shiftneg}.cc are compiled into Yosys 0.70 (`fpgaflow-synth.exe`): no plugin loader.
#   5. Use mimalloc for C++ allocations in Yosys and nextpnr. Set FPGAFLOW_MIMALLOC=0 for a control build.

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
SRC_DIR="${SRC_DIR:-$HOME/fpgaflow-src}"
OUT_DIR="${OUT_DIR:-$ROOT/toolchain}"
BUILD_TMP="${BUILD_TMP:-/c/tmp/win64_build}"
JOBS="${JOBS:-$(nproc 2>/dev/null || echo 8)}"
FETCH=1

while [ $# -gt 0 ]; do
    case "$1" in
        --no-fetch) FETCH=0 ;;
        -h|--help)  sed -n '2,28p' "$0"; exit 0 ;;
        *)          echo "build_win64_backend.sh: unknown option $1" >&2; exit 2 ;;
    esac
    shift
done

die() { echo "build_win64_backend.sh: $*" >&2; exit 1; }

# pins and device lists (ICE40_DEVICES, MACHXO_DEVICES, TRELLIS_REV)
source "$ROOT/scripts/fetch_sources.sh"
source "$ROOT/scripts/win64_allocator.sh"
COMPONENTS="yosys-nexus icestorm prjtrellis prjoxide nextpnr-ice40 nextpnr-ecp5 nextpnr-machxo2 nextpnr-nexus"
USE_MI=${FPGAFLOW_MIMALLOC:-1}
case "$USE_MI" in
    1) COMPONENTS+=" mimalloc" ;;
    0) ;;
    *) die "FPGAFLOW_MIMALLOC must be 0 or 1" ;;
esac

echo "==> Building Win64 LogicRook backend into: $OUT_DIR"
echo "    Sources : $SRC_DIR"
echo "    Jobs    : $JOBS"

if [ "$FETCH" = 1 ]; then
    echo "==> Fetching the pinned sources and applying patches/"
    # shellcheck disable=SC2086
    bash "$ROOT/scripts/fetch_sources.sh" --src "$SRC_DIR" $COMPONENTS
fi
# every source is required: a missing one is an error, never a silently skipped tool
missing=""
for d in $COMPONENTS; do [ -d "$SRC_DIR/$d" ] || missing="$missing $d"; done
[ -z "$missing" ] || die "missing sources in $SRC_DIR:$missing (run without --no-fetch, or scripts/fetch_sources.sh --src $SRC_DIR$missing)"
for t in cmake ninja make gcc g++ python3 cargo tar strip objdump; do command -v "$t" > /dev/null 2>&1 || die "$t is not on PATH"; done
# MinGW64's Python for every CMake step: CMake on Windows also finds other installed Pythons (registry, PATH), and
# pytrellis built for one of them does not load in another (nextpnr-ecp5/-machxo2 run it to make their chip databases)
PY3="$(cygpath -m "$(command -v python3)")"
case "$PY3" in */mingw64/bin/*) ;; *) die "python3 on PATH is $PY3, not MinGW64's (install mingw-w64-x86_64-python)" ;; esac
PY_CMAKE="-DPython3_EXECUTABLE=$PY3 -DPython3_FIND_REGISTRY=NEVER"

mkdir -p "$OUT_DIR/bin" "$OUT_DIR/share" "$BUILD_TMP"
HEAP_FLAGS=()
PNR_HEAP_FLAGS=()
if [ "$USE_MI" = 1 ]; then
    build_win64_allocator "$SRC_DIR/mimalloc" "$BUILD_TMP/heap"
    HEAP_FLAGS=("-DFPGA_HEAP_DIR:PATH=$(cygpath -am "$BUILD_TMP/heap")")
    PNR_HEAP_FLAGS=("${HEAP_FLAGS[@]}" -DBoost_USE_STATIC_LIBS=ON)
    cp -f "$SRC_DIR/mimalloc/LICENSE" "$OUT_DIR/mimalloc-LICENSE.txt"
fi

# copy <src dir> <dst dir> [tar excludes]: a build copy without .git
copy_tree() {
    local from="$1" to="$2"; shift 2
    rm -rf "$to" && mkdir -p "$to"
    tar -C "$from" --exclude=.git "$@" -cf - . | tar -C "$to" -xf -
}

# 1. Yosys 0.70 (with patches/yosys + statically linked addsub1.cc & shiftneg.cc) -> fpgaflow-synth.exe
echo "==> [1/8] Yosys 0.70 -> fpgaflow-synth.exe"
S="$BUILD_TMP/yosys"
copy_tree "$SRC_DIR/yosys-nexus" "$S" --exclude=build
cp -f "$ROOT/lib/yosys/addsub1.cc" "$S/passes/opt/addsub1.cc"
cp -f "$ROOT/lib/yosys/shiftneg.cc" "$S/passes/opt/shiftneg.cc"
grep -q "addsub1.cc" "$S/passes/opt/CMakeLists.txt" || \
    printf '\nyosys_pass(addsub1 addsub1.cc)\nyosys_pass(shiftneg shiftneg.cc)\n' >> "$S/passes/opt/CMakeLists.txt"
# the copy has no .git: Yosys takes abc/.gitcommit (a "$Format:%h$" placeholder in a checkout) as ABC's release commit
git -C "$SRC_DIR/yosys-nexus/abc" rev-parse --short HEAD > "$S/abc/.gitcommit" || die "no ABC submodule in $SRC_DIR/yosys-nexus/abc"
# Only patch the private copy. The submodule in SRC_DIR stays at the pinned revision.
git -C "$S/abc" apply --no-index --ignore-space-change "$ROOT/patches/abc/0001-reduce-mapper-setup.patch"
# Link the test against the same library as the shipped mapper, without installing it.
cp "$ROOT/tests/yosys/check_abc.cpp" "$S/check_abc.cpp"
cat >> "$S/CMakeLists.txt" <<'CMAKE'

add_executable(check_abc check_abc.cpp)
target_include_directories(check_abc PRIVATE abc/src)
target_link_libraries(check_abc PRIVATE libyosys-abc)
set_target_properties(check_abc PROPERTIES YOSYS_IS_ABC ON RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}")
CMAKE
ninja_dir "$S/build"
if [ "$USE_MI" = 1 ]; then link_win64_allocator "$S" yosys; fi
cmake -G Ninja -S "$S" -B "$S/build" \
    -DCMAKE_BUILD_TYPE=Release "${HEAP_FLAGS[@]}" \
    -DCMAKE_INSTALL_PREFIX="$BUILD_TMP/stage_yosys" \
    -DYOSYS_ENABLE_UNIT_TESTS=OFF -DBUILD_SHARED_LIBS=OFF -DYOSYS_WITHOUT_SLANG=ON \
    -DYOSYS_WITHOUT_READLINE=ON -DYOSYS_WITHOUT_EDITLINE=ON -DYOSYS_WITHOUT_LIBFFI=ON -DYOSYS_WITHOUT_TCL=ON
cmake --build "$S/build" -j"$JOBS"
# SHA-256 of all four tables from unmodified ABC 6c5104934c90 on Windows x64.
"$S/build/check_abc.exe" "$S/build/abc-tables.bin"
echo '698eaf6c618300dad87774556e21444a3753a840caffcd8505a693ae25d05f34  abc-tables.bin' |
    (cd "$S/build" && sha256sum -c -)
cmake --install "$S/build"
if [ "$USE_MI" = 1 ]; then check_win64_allocator "$BUILD_TMP/stage_yosys/bin/yosys.exe"; fi
# Yosys starts separately for synthesis, gate simulation and proof jobs.
# Keep the staged build intact and omit unneeded COFF symbols in the bundle.
strip --strip-unneeded -o "$OUT_DIR/bin/fpgaflow-synth.exe" "$BUILD_TMP/stage_yosys/bin/yosys.exe"
strip --strip-unneeded -o "$OUT_DIR/bin/yosys-abc.exe" "$BUILD_TMP/stage_yosys/bin/yosys-abc.exe"
# Yosys and ABC must not link readline, editline, libffi, or Tcl (YOSYS_WITHOUT_READLINE also disables ABC_USE_READLINE).
for bin in "$OUT_DIR/bin/fpgaflow-synth.exe" "$OUT_DIR/bin/yosys-abc.exe"; do
    dll_out="$(objdump -p "$bin")" || die "objdump failed on $(basename "$bin")"
    bad_dlls="$(printf '%s\n' "$dll_out" | awk '/DLL Name:/ {print $3}' | grep -iE '^(libreadline|libhistory|libtermcap|libedit|libffi|tcl[0-9])' || true)"
    [ -z "$bad_dlls" ] || die "$(basename "$bin") unexpectedly links disabled libraries: $bad_dlls"
done
cp -f "$S/abc/copyright.txt" "$OUT_DIR/abc-copyright.txt"
rm -rf "$OUT_DIR/share/yosys" && cp -r "$BUILD_TMP/stage_yosys/share/yosys" "$OUT_DIR/share/yosys"
rm -rf "$S" "$BUILD_TMP/stage_yosys"

# 2. Project IceStorm -> fpgaflow-pack-ice40.exe + fpgaflow-time-ice40.exe + share/icebox (chip databases, timings, icebox*.py)
echo "==> [2/8] Project IceStorm -> fpgaflow-pack-ice40.exe, fpgaflow-time-ice40.exe, share/icebox"
S="$BUILD_TMP/icestorm"
copy_tree "$SRC_DIR/icestorm" "$S" --exclude='*.o'
make -C "$S/icebox" -j"$JOBS" PYTHON3=python3	# chipdb-*.txt (nextpnr-ice40 and icetime read them)
make -C "$S/icepack" -j"$JOBS" CXX=g++
make -C "$S/icetime" -j"$JOBS" CXX=g++
strip --strip-unneeded -o "$OUT_DIR/bin/fpgaflow-pack-ice40.exe" "$S/icepack/icepack.exe"
strip --strip-unneeded -o "$OUT_DIR/bin/fpgaflow-time-ice40.exe" "$S/icetime/icetime.exe"
rm -rf "$OUT_DIR/share/icebox" && mkdir -p "$OUT_DIR/share/icebox"
cp -f "$S/icebox"/chipdb-*.txt "$OUT_DIR/share/icebox/"
cp -f "$S/icebox/icebox.py" "$S/icebox/icebox_vlog.py" "$S/icebox/iceboxdb.py" "$OUT_DIR/share/icebox/"
cp -f "$S/icefuzz"/timings_*.txt "$OUT_DIR/share/icebox/"
for dev in ${ICE40_DEVICES//;/ }; do
    [ -f "$OUT_DIR/share/icebox/chipdb-$dev.txt" ] || die "icebox did not make chipdb-$dev.txt"
done
rm -rf "$S"

# 3. Project Trellis (Win32 Util.cpp fix, shared Boost, pytrellis) -> fpgaflow-{pack,unpack,pll}-ecp5.exe
#    pytrellis and share/trellis (installed to a staging prefix) are what nextpnr-ecp5 and -machxo2 make their chip databases with
echo "==> [3/8] Project Trellis -> fpgaflow-pack-ecp5.exe"
S="$BUILD_TMP/prjtrellis"
TRELLIS_STAGE="$BUILD_TMP/stage_trellis"
copy_tree "$SRC_DIR/prjtrellis" "$S" --exclude=libtrellis/build --exclude=libtrellis/CMakeCache.txt --exclude=libtrellis/CMakeFiles
sed -i 's/malloc(sizeof(char\*) \* \*argcp)/malloc(sizeof(char*) * (*argcp + 1))/' "$S/libtrellis/src/Util.cpp"
grep -q 'malloc(sizeof(char\*) \* (\*argcp + 1))' "$S/libtrellis/src/Util.cpp" || die "the Util.cpp argv fix did not apply"
rm -rf "$TRELLIS_STAGE"
ninja_dir "$S/libtrellis/build"
cmake -G Ninja -S "$S/libtrellis" -B "$S/libtrellis/build" \
    -DBUILD_PYTHON=ON -DBUILD_SHARED=OFF -DSTATIC_BUILD=OFF -DBoost_USE_STATIC_LIBS=OFF \
    -DCURRENT_GIT_VERSION="${TRELLIS_REV:0:7}" -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE="-O2 -DNDEBUG" \
    -DCMAKE_INSTALL_PREFIX="$TRELLIS_STAGE" $PY_CMAKE
cmake --build "$S/libtrellis/build" -j"$JOBS"
cmake --install "$S/libtrellis/build"
# with BUILD_SHARED=OFF Trellis installs no library, but nextpnr-ecp5/-machxo2 look for pytrellis in <prefix>/lib/trellis
mkdir -p "$TRELLIS_STAGE/lib/trellis"
cp -f "$S/libtrellis/build"/pytrellis*.pyd "$TRELLIS_STAGE/lib/trellis/"
strip --strip-unneeded -o "$OUT_DIR/bin/fpgaflow-pack-ecp5.exe" "$S/libtrellis/build/ecppack.exe"
strip --strip-unneeded -o "$OUT_DIR/bin/fpgaflow-unpack-ecp5.exe" "$S/libtrellis/build/ecpunpack.exe"
strip --strip-unneeded -o "$OUT_DIR/bin/fpgaflow-pll-ecp5.exe" "$S/libtrellis/build/ecppll.exe"
rm -rf "$OUT_DIR/share/trellis/database" && mkdir -p "$OUT_DIR/share/trellis"
cp -r "$S/database" "$OUT_DIR/share/trellis/database"
rm -rf "$S"

# 4. Project Oxide (Rust) -> fpgaflow-pack-nexus.exe; nextpnr-nexus runs <prefix>/bin/prjoxide for its chip database
echo "==> [4/8] Project Oxide -> fpgaflow-pack-nexus.exe"
S="$BUILD_TMP/prjoxide"
OXIDE_STAGE="$BUILD_TMP/stage_oxide"
copy_tree "$SRC_DIR/prjoxide" "$S" --exclude=libprjoxide/target
# upstream prjoxide ships no Cargo.lock: use the one pinned in this tree so every build gets the same crates
cp -f "$ROOT/patches/prjoxide/Cargo.lock" "$S/libprjoxide/Cargo.lock"
(
    cd "$S/libprjoxide"
    # Cargo reads Windows paths here. Remap source paths with the encoded
    # form so a user name or a checkout with spaces stays one flag.
    flags=("-Copt-level=s" "-Cstrip=symbols" "--remap-path-prefix=$(cygpath -w "$PWD")=prjoxide")
    flags+=("--remap-path-prefix=$(cygpath -w "${CARGO_HOME:-$HOME/.cargo}")=/cargo")
    if [ -n "${USERPROFILE:-}" ]; then flags+=("--remap-path-prefix=$USERPROFILE=/builder"); fi
    printf -v rustflags '%s\x1f' "${flags[@]}"
    CARGO_ENCODED_RUSTFLAGS="${rustflags%$'\x1f'}" cargo build --locked --release --bin prjoxide
)
cp -f "$S/libprjoxide/target/release/prjoxide.exe" "$OUT_DIR/bin/fpgaflow-pack-nexus.exe"
rm -rf "$OXIDE_STAGE" && mkdir -p "$OXIDE_STAGE/bin"
cp -f "$S/libprjoxide/target/release/prjoxide.exe" "$OXIDE_STAGE/bin/prjoxide.exe"
# nextpnr's FindOxide names the tool <prefix>/bin/prjoxide, without .exe, as a build input; MSYS cp takes that name
# for prjoxide.exe itself, so the native cmake makes the copy
cmake -E copy "$S/libprjoxide/target/release/prjoxide.exe" "$OXIDE_STAGE/bin/prjoxide"
rm -rf "$OUT_DIR/share/oxide" && mkdir -p "$OUT_DIR/share/oxide"
cp -r "$S/database" "$OUT_DIR/share/oxide/database"
rm -rf "$S"

# 5-8. nextpnr-{ice40,ecp5,machxo2,nexus} -> fpgaflow-pnr-*.exe
build_nextpnr() {
    local arch="$1" dir="$2" extra_flags="$3"
    echo "==> nextpnr-$arch -> fpgaflow-pnr-$arch.exe"
    local S="$BUILD_TMP/$dir"
    copy_tree "$SRC_DIR/$dir" "$S" --exclude=build
    ninja_dir "$S/build"
    if [ "$USE_MI" = 1 ]; then link_win64_allocator "$S" "nextpnr-$arch"; fi
    # shellcheck disable=SC2086
    cmake -G Ninja -S "$S" -B "$S/build" -DARCH="$arch" \
        "${PNR_HEAP_FLAGS[@]}" \
        -DBUILD_GUI=OFF -DBUILD_PYTHON=OFF -DBUILD_TESTS=OFF -DUSE_IPO=OFF -DSTATIC_BUILD=OFF \
        -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE="-O2 -DNDEBUG" -DEXTERNAL_CHIPDB=ON $PY_CMAKE \
        $extra_flags
    local np_jobs="$JOBS"
    [ "$arch" = machxo2 ] && [ "$np_jobs" -gt 2 ] && np_jobs=2	# 13 chip databases, >10 GB per job
    cmake --build "$S/build" -j"$np_jobs"
    if [ "$USE_MI" = 1 ]; then check_win64_allocator "$S/build/nextpnr-$arch.exe"; fi
    # Keep debug data in the build tree. Even release builds can inherit
    # large debug sections from libraries linked into every architecture.
    strip --strip-unneeded -o "$OUT_DIR/bin/fpgaflow-pnr-$arch.exe" "$S/build/nextpnr-$arch.exe"
    rm -rf "$OUT_DIR/share/nextpnr/$arch" && mkdir -p "$OUT_DIR/share/nextpnr/$arch"
    cp -f "$S/build/$arch"/chipdb-*.bin "$OUT_DIR/share/nextpnr/$arch/"
    if [ "$arch" = machxo2 ]; then
        [ "$(ls "$OUT_DIR/share/nextpnr/machxo2" | wc -l)" -ge 13 ] || die "nextpnr-machxo2: fewer than 13 chip databases in $S/build/machxo2"
    fi
    rm -rf "$S"
}

build_nextpnr ice40   nextpnr-ice40   "-DICE40_DEVICES=$ICE40_DEVICES -DICESTORM_INSTALL_PREFIX=$OUT_DIR"
build_nextpnr ecp5    nextpnr-ecp5    "-DTRELLIS_INSTALL_PREFIX=$TRELLIS_STAGE"
build_nextpnr machxo2 nextpnr-machxo2 "-DMACHXO2_DEVICES=$MACHXO_DEVICES -DTRELLIS_INSTALL_PREFIX=$TRELLIS_STAGE"
build_nextpnr nexus   nextpnr-nexus   "-DOXIDE_INSTALL_PREFIX=$OXIDE_STAGE"
rm -rf "$TRELLIS_STAGE" "$OXIDE_STAGE"

# Drop obsolete Yosys runtime DLLs an earlier build may have staged (Yosys/ABC disable Tcl, libffi, and Readline)
rm -f "$OUT_DIR/bin/libffi-8.dll" "$OUT_DIR/bin/tcl86.dll" "$OUT_DIR/bin/libhistory8.dll"

# Bundle required MinGW64 runtime DLLs (those not installed are skipped; a missing one shows up in `fpgaflow doctor`)
for dll in \
    libgcc_s_seh-1.dll libstdc++-6.dll libwinpthread-1.dll \
    libboost_atomic-mt.dll libboost_chrono-mt.dll libboost_filesystem-mt.dll \
    libboost_iostreams-mt.dll libboost_program_options-mt.dll libboost_thread-mt.dll \
    zlib1.dll libz-1.dll libbz2-1.dll liblzma-5.dll libzstd.dll; do
    if [ -f "/mingw64/bin/$dll" ]; then cp -f "/mingw64/bin/$dll" "$OUT_DIR/bin/$dll"; fi
done

# Simulators from MSYS2 (mingw-w64-x86_64-iverilog, mingw-w64-x86_64-ghdl-mcode), when installed. Copied as they
# are: scripts/windows_notices.py checks that they are the files of the package whose source is in the release.
for exe in iverilog vvp ghdl; do
    if [ -f "/mingw64/bin/$exe.exe" ]; then cp -f "/mingw64/bin/$exe.exe" "$OUT_DIR/bin/"; fi
done
# MSYS2's vvp.exe still links libreadline8.dll (which links libtermcap-0.dll); stage them only when vvp.exe is bundled.
if [ -f "$OUT_DIR/bin/vvp.exe" ]; then
    for dll in libreadline8.dll libtermcap-0.dll; do
        [ -f "/mingw64/bin/$dll" ] || die "vvp.exe requires /mingw64/bin/$dll (install mingw-w64-x86_64-readline)"
        cp -f "/mingw64/bin/$dll" "$OUT_DIR/bin/$dll"
    done
else
    rm -f "$OUT_DIR/bin/libreadline8.dll" "$OUT_DIR/bin/libtermcap-0.dll"
fi
for lib in ivl ghdl; do
    if [ -d "/mingw64/lib/$lib" ]; then mkdir -p "$OUT_DIR/lib" && rm -rf "$OUT_DIR/lib/$lib" && cp -r "/mingw64/lib/$lib" "$OUT_DIR/lib/$lib"; fi
done
# Purge duplicate MSYS2 runtime DLLs under lib/ivl/ so they cannot shadow toolchain/bin/ or escape notice audits.
if [ -d "$OUT_DIR/lib/ivl" ]; then
    while IFS= read -r -d '' dll; do
        base="$(basename "$dll")"
        if find "$OUT_DIR/bin" -maxdepth 1 -type f -iname "$base" -print -quit | grep -q .; then
            rm -f "$dll"
        fi
    done < <(find "$OUT_DIR/lib/ivl" -type f -iname '*.dll' -print0)
fi

echo "==> Done. Build the GUI and the native CLI with:"
echo "    cargo build --locked --release --manifest-path \"$ROOT/gui/Cargo.toml\" --bins"
