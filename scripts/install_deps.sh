#!/usr/bin/env bash
# install_deps.sh [--dry-run] [--prefix DIR] [--src DIR] [--only LIST] [--jobs N] [--patch-root DIR]   builds every tool of this flow from source, at the commits the
# results were measured with, and writes scripts/env.local.sh so that the scripts find them. Ubuntu 24.04 (WSL works); needs network, about 20 GB while building and
# several GB of memory. --dry-run prints every command and changes nothing. Tested: --dry-run for everything (tests/fpgaflow/test_install_dry.sh); a real run of --only icestorm,nextpnr-ice40 (results/ice40-parts.md);
# the other trees in use here were built by hand with these commands.
# --only: comma-separated from apt, yosys033, yosys070, yosys-nexus, icestorm, trellis, oxide, nextpnr-ice40, nextpnr-ecp5, nextpnr-machxo2, nextpnr-nexus, plugins, gui, env (default all).
# The clones and patches are scripts/fetch_sources.sh's (pinned commits; nextpnr-ecp5 gets patches/nextpnr-ecp5/fix-* and 0001-0007, nextpnr-machxo2 and nextpnr-nexus
# also the shared placer and router1 patches/nextpnr-ecp5/0003-0007: the binaries the options scripts/pnr.sh enables need, results/nexus-coverage.md section 10).
# --prefix: default /opt/fpgaflow when run as root, else ~/.local/fpgaflow.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ "$(id -u 2> /dev/null || echo 1)" = 0 ]; then PREFIX=/opt/fpgaflow; else PREFIX="$HOME/.local/fpgaflow"; fi
DRY=0; SRC="$HOME/fpgaflow-src"; ONLY=""; JOBS="$(nproc 2> /dev/null || echo 4)"; PR="$ROOT"
while [ $# -gt 0 ]; do
	case "$1" in
	--dry-run) DRY=1 ;;
	--prefix) PREFIX=$2; shift ;;
	--src) SRC=$2; shift ;;
	--only) ONLY=$2; shift ;;
	--jobs) JOBS=$2; shift ;;
	--patch-root) PR=$2; shift ;;
	-h|--help) sed -n '2,9p' "$0"; exit 0 ;;
	*) echo "install_deps.sh: unknown option $1" >&2; exit 2 ;;
	esac
	shift
done
ALL="apt yosys033 yosys070 yosys-nexus icestorm trellis oxide nextpnr-ice40 nextpnr-ecp5 nextpnr-machxo2 nextpnr-nexus plugins gui env"
for w in ${ONLY//,/ }; do case " $ALL " in *" $w "*) ;; *) echo "install_deps.sh: unknown component $w; components: $ALL" >&2; exit 2 ;; esac; done
want() { [ -z "$ONLY" ] || case ",$ONLY," in *",$1,"*) return 0 ;; *) return 1 ;; esac; }

# the versions behind the results (pins), run/in_dir (DRY), and fetch_component: clone at the pin and apply the patches (SRC, PR)
source "$ROOT/scripts/fetch_sources.sh"
run mkdir -p "$SRC" "$PREFIX"

if want apt; then
	run sudo apt-get install -y build-essential clang bison flex gawk cmake git pkg-config python3 python3-dev libboost-filesystem-dev libboost-thread-dev libboost-program-options-dev libboost-iostreams-dev libboost-system-dev libeigen3-dev libftdi-dev libreadline-dev tcl-dev libffi-dev zlib1g-dev iverilog verilator ghdl-mcode
	echo "# rustc and cargo (for Project Oxide and LogicRook Studio GUI): https://rustup.rs if not installed"
fi
if want yosys033; then
	fetch_component yosys033
	in_dir "$SRC/yosys033" make -j"$JOBS" PREFIX="$PREFIX/yosys-0.33"
	in_dir "$SRC/yosys033" make install PREFIX="$PREFIX/yosys-0.33"
fi
if want yosys070; then
	fetch_component yosys070
	in_dir "$SRC/yosys070" cmake -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX/yosys-0.70" -DYOSYS_ENABLE_UNIT_TESTS=OFF -DBUILD_SHARED_LIBS=OFF -DYOSYS_WITHOUT_SLANG=ON .
	in_dir "$SRC/yosys070" cmake --build build -j"$JOBS"
	in_dir "$SRC/yosys070" cmake --install build
fi
if want yosys-nexus; then
	fetch_component yosys-nexus	# 0.70 + patches/yosys: scripts/env.sh takes this one for Nexus when it is there
	in_dir "$SRC/yosys-nexus" cmake -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX/yosys-nexus" -DYOSYS_ENABLE_UNIT_TESTS=OFF -DBUILD_SHARED_LIBS=OFF -DYOSYS_WITHOUT_SLANG=ON .
	in_dir "$SRC/yosys-nexus" cmake --build build -j"$JOBS"
	in_dir "$SRC/yosys-nexus" cmake --install build
fi
if want icestorm; then
	fetch_component icestorm	# UltraLite series, LM timing, iCE5LP IR driver and icetime indexing
	in_dir "$SRC/icestorm" make -j"$JOBS" PREFIX="$PREFIX/icestorm"
	in_dir "$SRC/icestorm" make install PREFIX="$PREFIX/icestorm"
fi
if want trellis; then
	fetch_component prjtrellis	# + patches/trellis-db (before the install copies the database) and patches/libtrellis
	in_dir "$SRC/prjtrellis/libtrellis" cmake -DCMAKE_INSTALL_PREFIX="$PREFIX/trellis" .
	in_dir "$SRC/prjtrellis/libtrellis" make -j"$JOBS"
	in_dir "$SRC/prjtrellis/libtrellis" make install
fi
if want oxide; then
	fetch_component prjoxide
	in_dir "$SRC/prjoxide/libprjoxide" cargo install --locked --root "$PREFIX/oxide" --path prjoxide
fi
if want nextpnr-ice40; then
	fetch_component nextpnr-ice40	# upstream + UltraLite series + patches/nextpnr, in order
	in_dir "$SRC/nextpnr-ice40" cmake -B build -DARCH=ice40 "-DICE40_DEVICES=$ICE40_DEVICES" -DICESTORM_INSTALL_PREFIX="$PREFIX/icestorm" -DBUILD_GUI=OFF -DBUILD_PYTHON=OFF -DBUILD_TESTS=OFF -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX/nextpnr" .
	in_dir "$SRC/nextpnr-ice40" make -C build -j"$JOBS"
	in_dir "$SRC/nextpnr-ice40" make -C build install
fi
if want nextpnr-ecp5; then
	fetch_component nextpnr-ecp5	# + patches/nextpnr-ecp5/fix-* and 0001-0007
	in_dir "$SRC/nextpnr-ecp5" cmake -B build -DARCH=ecp5 -DTRELLIS_INSTALL_PREFIX="$PREFIX/trellis" -DBUILD_GUI=OFF -DBUILD_PYTHON=OFF -DBUILD_TESTS=OFF -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX/nextpnr" .
	in_dir "$SRC/nextpnr-ecp5" make -C build -j"$JOBS"
	in_dir "$SRC/nextpnr-ecp5" make -C build install
fi
if want nextpnr-machxo2; then
	fetch_component nextpnr-machxo2	# + patches/nextpnr-machxo2, patches/nextpnr-ecp5/0003-0007
	# rebuilding all 13 MachXO chipdbs in parallel uses >10 GB/job; cap concurrency to avoid OOM
	XO_JOBS="${XO_JOBS:-$(( JOBS > 2 ? 2 : JOBS ))}"
	in_dir "$SRC/nextpnr-machxo2" cmake -B build -DARCH=machxo2 "-DMACHXO2_DEVICES=$MACHXO_DEVICES" -DTRELLIS_INSTALL_PREFIX="$PREFIX/trellis" -DBUILD_GUI=OFF -DBUILD_PYTHON=OFF -DBUILD_TESTS=OFF -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX/nextpnr" .
	in_dir "$SRC/nextpnr-machxo2" make -C build -j"$XO_JOBS"
	in_dir "$SRC/nextpnr-machxo2" make -C build install
fi
if want nextpnr-nexus; then
	fetch_component nextpnr-nexus	# + patches/nextpnr-nexus, patches/nextpnr-ecp5/0003-0007
	in_dir "$SRC/nextpnr-nexus" cmake -B build -DARCH=nexus -DOXIDE_INSTALL_PREFIX="$PREFIX/oxide" -DBUILD_GUI=OFF -DBUILD_PYTHON=OFF -DBUILD_TESTS=OFF -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX/nextpnr" .
	in_dir "$SRC/nextpnr-nexus" make -C build -j"$JOBS"
	in_dir "$SRC/nextpnr-nexus" make -C build install
fi
if want plugins; then
	# lib/yosys/build.sh with this prefix's Yosys: the flow's two passes, for both versions
	for v in 033:0.33 070:0.70; do
		for pass in addsub1 shiftneg; do
			in_dir "$ROOT/lib/yosys" "$PREFIX/yosys-${v#*:}/bin/yosys-config" --build "$pass-${v%%:*}.so" "$pass.cc"
		done
	done
fi
if want gui; then
	in_dir "$ROOT/gui" cargo build --locked --release --bins
fi
if want env; then
	E="$ROOT/scripts/env.local.sh"
	echo "+ write $E"
	if [ "$DRY" = 0 ]; then
		cat > "$E.tmp" <<EOF
# written by scripts/install_deps.sh: where this machine's tools are (not in git)
export PATH="$PREFIX/yosys-0.33/bin:$PREFIX/icestorm/bin:$PREFIX/nextpnr/bin:$PREFIX/trellis/bin:\$PATH"
export YOSYS="\${YOSYS:-$PREFIX/yosys-0.33/bin/yosys}"
export YOSYS_LATTICE="\${YOSYS_LATTICE:-$PREFIX/yosys-0.70/bin/yosys}" YOSYS_MACHXO="\${YOSYS_MACHXO:-$PREFIX/yosys-0.70/bin/yosys}" YOSYS_LARGE="\${YOSYS_LARGE:-$PREFIX/yosys-0.70/bin/yosys}" YOSYS_NEXUS="\${YOSYS_NEXUS:-$PREFIX/yosys-nexus/bin/yosys}"
export ICEPACK="\${ICEPACK:-$PREFIX/icestorm/bin/icepack}" ICETIME="\${ICETIME:-$PREFIX/icestorm/bin/icetime}" ICEBOX_PY="\${ICEBOX_PY:-$PREFIX/icestorm/bin}"
export NEXTPNR="\${NEXTPNR:-$PREFIX/nextpnr/bin/nextpnr-ice40}" NEXTPNR_ECP5="\${NEXTPNR_ECP5:-$PREFIX/nextpnr/bin/nextpnr-ecp5}" NEXTPNR_XO="\${NEXTPNR_XO:-$PREFIX/nextpnr/bin/nextpnr-machxo2}" NEXTPNR_NEXUS="\${NEXTPNR_NEXUS:-$PREFIX/nextpnr/bin/nextpnr-nexus}"
export ECPPACK="\${ECPPACK:-$PREFIX/trellis/bin/ecppack}" PRJOXIDE="\${PRJOXIDE:-$PREFIX/oxide/bin/prjoxide}"
export TRELLIS="\${TRELLIS:-$SRC/prjtrellis}" PYTRELLIS="\${PYTRELLIS:-$PREFIX/trellis/lib/trellis}" OXIDE="\${OXIDE:-$SRC/prjoxide}" OXIDE_DB="\${OXIDE_DB:-$SRC/prjoxide/database/LIFCL}" IODB="\${IODB:-$SRC/prjtrellis/database/ECP5/LFE5U-25F/iodb.json}"
EOF
		mv "$E.tmp" "$E"
	fi
fi
[ "$DRY" = 1 ] && echo "dry run: nothing was changed" || echo "done. Next: bin/fpgaflow test quick"
