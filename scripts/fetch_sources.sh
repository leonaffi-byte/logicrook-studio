#!/usr/bin/env bash
# fetch_sources.sh [--dry-run] [--src DIR] [--patch-root DIR] [COMPONENT ...]   clones every upstream tool of this flow at the commit the results were measured with
# into DIR (default $SRC_DIR, else ~/fpgaflow-src), resets it to that commit and applies this project's patches (patches/*), in order. A clone already there is reused
# (fetched only when the commit is missing) and reset first, so a second run gives the same tree. A missing patch stops it (exit 1). --dry-run prints every command
# and changes nothing. Default components: yosys-nexus icestorm prjtrellis prjoxide nextpnr-ice40 nextpnr-ecp5 nextpnr-machxo2 nextpnr-nexus.
# Additional components: yosys033 yosys070 mimalloc. The Windows builder also requests mimalloc.
# Used by scripts/install_deps.sh (sourced: the pins and the clone/patch steps) and by scripts/build_{win64,linux,macos}_backend.sh (run).

# ---- the versions behind the results (full commit hashes: tags can move)
YOSYS033=2584903a0605cc7ffdfc1996254ccc1f548403f2	# yosys-0.33
YOSYS070=28ba3cb926fe376fa05ebfc1b921747d011d4557	# 0.70
ICESTORM=ee340bb2cec60e0d01948076537a9bb3d08aea26
TRELLIS_REV=a31ff7042e712c0e2ad217054116ce2c4995f5c7
OXIDE_REV=ea3fe12094dec200afcecdf9ed3306f82e6e3eb2
NEXTPNR=9691ce8c43fa49cfa38c68778fdeb14bf7e4ca82
MIMALLOC_REV=02a2f5df9d7d46d30263b83832eebeeab62dc5fe	# v2.3.2
MACHXO_DEVICES="256;640;1200;2000;4000;7000;1300;2100;4300;6900;9400;4300D;9400D"
ICE40_DEVICES="384;1k;5k;u4k;8k;ul1k;lm4k"
FETCH_ALL="yosys033 yosys070 yosys-nexus icestorm prjtrellis prjoxide nextpnr-ice40 nextpnr-ecp5 nextpnr-machxo2 nextpnr-nexus mimalloc"
FETCH_DEFAULT="yosys-nexus icestorm prjtrellis prjoxide nextpnr-ice40 nextpnr-ecp5 nextpnr-machxo2 nextpnr-nexus"

# ---- steps; DRY=1 prints them only. SRC: where the clones go; PR: the tree whose patches/ are applied
run() {
	printf '+'; printf ' %q' "$@"; printf '\n'
	[ "${DRY:-0}" = 1 ] || "$@"
}
in_dir() {	# in_dir <dir> <command ...>
	local d=$1; shift
	printf '+ (cd %q &&' "$d"; printf ' %q' "$@"; printf ')\n'
	[ "${DRY:-0}" = 1 ] || ( cd "$d" && "$@" )
}
need_patch() { [ -f "$1" ] || { echo "fetch_sources.sh: patch $1 is missing" >&2; exit 1; }; }
clone() {	# clone <url> <dir> <commit> [--recursive]: <dir> at <commit>, nothing else in it (local changes, untracked files, submodule edits) but ignored build output
	if [ ! -d "$SRC/$2/.git" ]; then run git clone ${4:-} "$1" "$SRC/$2"
	elif [ "${DRY:-0}" != 1 ] && ! ( cd "$SRC/$2" && git cat-file -e "$3^{commit}" 2> /dev/null ); then in_dir "$SRC/$2" git fetch -q origin; fi
	in_dir "$SRC/$2" git checkout -q -f "$3"
	in_dir "$SRC/$2" git clean -qfd
	in_dir "$SRC/$2" git submodule update -q --init --recursive --force
	in_dir "$SRC/$2" git submodule foreach -q --recursive git clean -qfd
}
apply_patches() {	# apply_patches <dir under SRC> [--binary|--plain] <patch ...>
	local d=$1 mode=$2; shift 2
	local fl=(--binary); [ "$mode" = --plain ] && fl=()
	for p in "$@"; do need_patch "$p"; in_dir "$SRC/$d" git apply ${fl[@]+"${fl[@]}"} "$p"; done
}
nextpnr_tree() {	# a clean nextpnr checkout per variant: <dir>, then patches, in order, then patches/nextpnr-common (every variant)
	local d=$1; shift
	clone https://github.com/YosysHQ/nextpnr.git "$d" "$NEXTPNR"
	apply_patches "$d" --binary "$@" "$PR"/patches/nextpnr-common/0*.patch
}

fetch_component() {	# fetch_component <name>: clone at the pin, then the patches
	local NP=() p
	case "$1" in
	mimalloc) clone https://github.com/microsoft/mimalloc.git mimalloc "$MIMALLOC_REV" ;;
	yosys033) clone https://github.com/YosysHQ/yosys.git yosys033 "$YOSYS033" ;;
	yosys070)	# Shared optimizations, without the Nexus DSP changes
		clone https://github.com/YosysHQ/yosys.git yosys070 "$YOSYS070"
		apply_patches yosys070 --binary "$PR"/patches/yosys/0004-faster-memory-elaboration.patch \
			"$PR"/patches/yosys/0005-skip-out-of-range-ram-slices.patch \
			"$PR"/patches/yosys/0006-compact-synthesis-json.patch \
			"$PR"/patches/yosys/0007-measure-windows-pass-time.patch \
			"$PR"/patches/yosys/0008-stream-json-input.patch \
			"$PR"/patches/yosys/0009-flatten-primitive-connections.patch \
			"$PR"/patches/yosys/0010-reuse-expression-graph-indices.patch \
			"$PR"/patches/yosys/0011-reduce-cleanup-work.patch \
			"$PR"/patches/yosys/0012-emit-simulation-lookup-tables.patch \
			"$PR"/patches/yosys/0013-launch-bundled-abc9-directly.patch \
			"$PR"/patches/yosys/0014-group-simulation-registers.patch \
			"$PR"/patches/yosys/0015-skip-empty-xilinx-init-slices.patch \
			"$PR"/patches/yosys/0016-load-xc7-templates-on-demand.patch \
			"$PR"/patches/yosys/0017-xc7-distributed-memory-delay.patch \
			"$PR"/patches/yosys/0018-xc7-registered-product-pairs.patch ;;
	yosys-nexus)	# 0.70 + patches/yosys: scripts/env.sh takes this one for Nexus when it is there
		clone https://github.com/YosysHQ/yosys.git yosys-nexus "$YOSYS070"
		apply_patches yosys-nexus --binary "$PR"/patches/yosys/0*.patch ;;
	icestorm)	# UltraLite series, then LM timing, iCE5LP IR driver and icetime indexing
		need_patch "$PR/patches/ul1k/icestorm-ul1k.patch"
		clone https://github.com/YosysHQ/icestorm.git icestorm "$ICESTORM"
		apply_patches icestorm --binary "$PR/patches/ul1k/icestorm-ul1k.patch" "$PR"/patches/icestorm/0*.patch ;;
	prjtrellis)
		clone https://github.com/YosysHQ/prjtrellis.git prjtrellis "$TRELLIS_REV" --recursive
		# database fixes (patches/trellis-db/README.md), before an install copies the database
		apply_patches prjtrellis/database --plain "$PR"/patches/trellis-db/0*.patch
		# libtrellis fixes (patches/libtrellis/README.md): MachXO3/3D-9400 corner pads, MachXO edge clocks and center cells
		apply_patches prjtrellis --plain "$PR"/patches/libtrellis/0*.patch ;;
	prjoxide) clone https://github.com/gatecat/prjoxide.git prjoxide "$OXIDE_REV" --recursive ;;
	nextpnr-ice40)
		# upstream + UltraLite series + this project's patches, in order. The default flow here was measured with 0001-0007; the hard IP tests need the later ones
		NP=("$PR/patches/ul1k/nextpnr-ul1k.patch")
		for p in "$PR"/patches/nextpnr/0*.patch; do NP+=("$p"); done
		[ ${#NP[@]} -ge 8 ] || { echo "fetch_sources.sh: patches/nextpnr is missing or short" >&2; exit 1; }
		nextpnr_tree nextpnr-ice40 "${NP[@]}" ;;
	nextpnr-ecp5)
		NP=("$PR"/patches/nextpnr-ecp5/fix-*.patch)	# fixes (same results otherwise: patches/nextpnr-ecp5/README.md)
		for p in "$PR"/patches/nextpnr-ecp5/000[1-7]-*.patch; do NP+=("$p"); done
		nextpnr_tree nextpnr-ecp5 "${NP[@]}" ;;
	nextpnr-machxo2)
		for p in "$PR"/patches/nextpnr-machxo2/0*.patch "$PR"/patches/nextpnr-ecp5/000[3-7]-*.patch; do NP+=("$p"); done
		need_patch "${NP[0]}"
		nextpnr_tree nextpnr-machxo2 "${NP[@]}" ;;
	nextpnr-nexus)
		for p in "$PR"/patches/nextpnr-nexus/0*.patch "$PR"/patches/nextpnr-ecp5/000[3-7]-*.patch; do NP+=("$p"); done
		need_patch "${NP[0]}"
		nextpnr_tree nextpnr-nexus "${NP[@]}" ;;
	*) echo "fetch_sources.sh: unknown component $1; components: $FETCH_ALL" >&2; exit 2 ;;
	esac
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
	set -euo pipefail
	ROOT="$(cd "$(dirname "$0")/.." && pwd)"
	DRY=0; SRC="${SRC_DIR:-$HOME/fpgaflow-src}"; PR="$ROOT"; WANT=()
	while [ $# -gt 0 ]; do
		case "$1" in
		--dry-run) DRY=1 ;;
		--src) SRC=$2; shift ;;
		--patch-root) PR=$2; shift ;;
		-h|--help) sed -n '2,7p' "$0"; exit 0 ;;
		-*) echo "fetch_sources.sh: unknown option $1" >&2; exit 2 ;;
		*) WANT+=("$1") ;;
		esac
		shift
	done
	[ ${#WANT[@]} -gt 0 ] || read -ra WANT <<< "$FETCH_DEFAULT"
	for w in "${WANT[@]}"; do case " $FETCH_ALL " in *" $w "*) ;; *) echo "fetch_sources.sh: unknown component $w; components: $FETCH_ALL" >&2; exit 2 ;; esac; done
	command -v git > /dev/null || { echo "fetch_sources.sh: git is not installed" >&2; exit 1; }
	run mkdir -p "$SRC"
	for w in "${WANT[@]}"; do echo "==> $w"; fetch_component "$w"; done
	[ "$DRY" = 1 ] && echo "dry run: nothing was changed" || echo "sources ready in $SRC"
fi
