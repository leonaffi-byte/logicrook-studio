# common settings (WSL)
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ -f "$ROOT/scripts/env.local.sh" ]; then source "$ROOT/scripts/env.local.sh"; fi	# this machine's paths (scripts/install_deps.sh writes it; not in git)
NEXTPNR="${NEXTPNR:-/opt/ice40opt/bin/nextpnr-ice40}"	# upstream + UL1K series + patches/nextpnr
YOSYS="${YOSYS:-yosys}"
ICETIME="${ICETIME:-/opt/ice40ul-rb/bin/icetime}"
ICEPACK="${ICEPACK:-/opt/ice40ul-rb/bin/icepack}"
ICEBOX_VLOG="${ICEBOX_VLOG:-$ROOT/tools/icebox_vlog}"	# series icebox_vlog + SB_MAC16
NEXTPNR_ECP5="${NEXTPNR_ECP5:-/opt/lattice-oss/bin/nextpnr-ecp5}"	# upstream nextpnr (+ patches/nextpnr-ecp5/fix-*) + Project Trellis
ECPPACK="${ECPPACK:-/opt/lattice-oss/bin/ecppack}"
YOSYS_LATTICE="${YOSYS_LATTICE:-/opt/yosys-new/bin/yosys}"	# synth_lattice (MachXO2/3/3D, Nexus) needs Yosys 0.70
YOSYS_MACHXO="${YOSYS_MACHXO:-$YOSYS_LATTICE}"
YOSYS_NEXUS="${YOSYS_NEXUS:-/opt/par/nexus/yosys/bin/yosys}"	# Yosys 0.70 + patches/yosys: upstream's lattice_dsp_nexus deletes registers that have other loads
[ -x "$YOSYS_NEXUS" ] || YOSYS_NEXUS="$YOSYS_LATTICE"
NEXTPNR_XO="${NEXTPNR_XO:-/opt/par/machxo-nexus/bin/nextpnr-machxo2}"	# upstream nextpnr + patches/nextpnr-machxo2, all MachXO2/3/3D parts
if [ -z "${NEXTPNR_NEXUS:-}" ]; then	# upstream nextpnr + patches/nextpnr-nexus: upstream writes LUT RAM start contents in the wrong order (0002), DSP macros instantiated without register parameters were built bypassed (0004), large RAM and DCS settings and numeric INITVALs (0005-0008)
	NEXTPNR_NEXUS=/opt/par/nexus/bin/nextpnr-nexus-patched; [ -x "$NEXTPNR_NEXUS" ] || NEXTPNR_NEXUS=/opt/par/machxo-nexus/bin/nextpnr-nexus
fi
PRJOXIDE="${PRJOXIDE:-/opt/par/machxo-nexus/bin/prjoxide}"
# source checkouts: scripts/install_deps.sh clones them into FPGAFLOW_SRC (its --src, default ~/fpgaflow-src); the older hand-built layout under ~ is still found
FPGAFLOW_SRC="${FPGAFLOW_SRC:-${HOME:-/root}/fpgaflow-src}"
first_dir() { local d; for d in "$@"; do [ -d "$d" ] && { echo "$d"; return 0; }; done; echo "$1"; }
TRELLIS="${TRELLIS:-$(first_dir "$FPGAFLOW_SRC/prjtrellis" "${HOME:-/root}/lattice/prjtrellis")}"	# Project Trellis checkout: iodb.json, timing database, tools/ecp_vlog
OXIDE="${OXIDE:-$(first_dir "$FPGAFLOW_SRC/prjoxide" "${HOME:-/root}/par/machxo-nexus/prjoxide")}"	# Project Oxide checkout: iodb.json
OXIDE_DB="${OXIDE_DB:-$OXIDE/database/LIFCL}"
# fw_inc <dir>: a space-free symlink inside <dir> to $ROOT/lib/fw so Yosys -I works from any user design directory (even when $ROOT has spaces)
fw_inc() { ln -sfn "$ROOT/lib/fw" "$1/.fw_inc" && echo "-I$1/.fw_inc"; }
now() { date +%s.%N; }
dt() { awk -v x="$1" -v y="$2" 'BEGIN{printf "%.1f", x-y}'; }

# Use the same automatic placer/router settings for builds, formal reruns
# and detailed timing reports. For older runs, probe the selected binary.
pnr_defaults() {
	local binary=$1 saved=${2:-} opts
	PNR_DEFAULTS=()
	if [ -n "$saved" ] && [ -f "$saved" ]; then
		opts=$(<"$saved")
	elif [ "${STOCK_PNR:-0}" = 1 ]; then
		return 0
	else
		opts=$("$binary" --help 2>&1 || true)
	fi
	# Interpret only the known switches. Never execute saved text as shell code.
	if [[ "$opts" == *--placer-refine-temp* ]]; then PNR_DEFAULTS+=(--placer-refine-temp 1e-3); fi
	if [[ "$opts" == *--ff-ofx* ]]; then PNR_DEFAULTS+=(--ff-ofx); fi
	if [[ "$opts" == *--wide-lut-selects* ]]; then PNR_DEFAULTS+=(--wide-lut-selects); fi
	if [[ "$opts" == *--router1-crit-rounds* ]]; then PNR_DEFAULTS+=(--router1-crit-rounds 8); fi
}
# LM4K: icetime with the LM timing (patches/icestorm/0001) when it has it, else LP8K's, an unverified estimate
lm_icetime() { case "$("$ICETIME" 2>&1)" in *lm4k*) return 0 ;; esac; return 1; }	# not a pipe: the tools exit 1 after their help, callers use pipefail
it_mhz() { d="$1"; [ "$d" = lm4k ] && ! lm_icetime && d=lp8k; "$ICETIME" -d "$d" -m -i "$2" 2>&1 | sed -n 's/.*(\([0-9.]*\) MHz).*/\1/p'; }
# part_tools: after design.cfg. LM4K: the nextpnr with the device (patches/nextpnr/0020), until the default binary has it, and the warning.
NEXTPNR_LM="${NEXTPNR_LM:-/opt/par/ice40-parts/bin/nextpnr-ice40}"
LM_WARN="WARNING: iCE40LM timing is LP8K's, an unverified estimate: fmax figures are not valid for this part until the timing file may be used"
LM_NOTE="NOTE: iCE40LM timing from Project Combine's open data (patches/icestorm/0001, nextpnr/0026), not checked against iCEcube2 or hardware"
# lm_timing: nextpnr ($NEXTPNR after part_npnr) and icetime both carry the LM timing; lm_msg: the line to print for an LM build
lm_timing() { lm_icetime || return 1; case "$("$NEXTPNR" --help 2>&1)" in *"LP8K's"*) return 1 ;; *--lm4k*) return 0 ;; esac; return 1; }
lm_msg() { if lm_timing; then echo "$LM_NOTE"; else echo "$LM_WARN"; fi; }
part_npnr() { [ "$NEXTPNR" = /opt/ice40opt/bin/nextpnr-ice40 ] || return 0; case "$("$NEXTPNR" --help 2>&1)" in *--lm4k*) return 0 ;; esac; [ -x "$NEXTPNR_LM" ] && NEXTPNR="$NEXTPNR_LM"; return 0; }	# nothing to do once the default binary has patches 0020-0025
part_tools() { case "${DEVICE:-}" in lm4k) part_npnr; lm_msg >&2 ;; esac
	# packages IceStorm has no table for (lib/ice40/extra_packages.txt, patches/nextpnr/0021)
	if [ "${FAMILY:-ice40}" = ice40 ] && [ -n "${DEVICE:-}" ] && [ -n "${PACKAGE:-}" ]; then local d="$DEVICE"
		case "$DEVICE" in hx1k|lp1k) d=1k ;; lp384) d=384 ;; hx4k|lp4k|hx8k|lp8k) d=8k ;; up3k|up5k) d=5k ;; u1k|u2k|u4k) d=u4k ;; esac
		if grep -q "^$d $(vlog_pkg) " "$ROOT/lib/ice40/extra_packages.txt" 2> /dev/null; then part_npnr; fi
	fi; return 0; }
# part_cap <ICE_PART>: "logic cells, block RAMs" of a part sold on a larger die (nextpnr only knows the die); RAMs as iCEcube2 counts them. part_cap_warn <nextpnr log>: over them?
part_cap() { case "$1" in iCE40LP640) echo "640 8" ;; iCE40UL640) echo "640 14" ;; iCE40LM1K|iCE5LP1K) echo "1100 16" ;; iCE40LM2K|iCE5LP2K) echo "2048 20" ;; iCE40UP3K) echo "2800 20" ;; esac; }
part_cap_warn() { c=$(part_cap "${ICE_PART:-}"); [ -n "$c" ] || return 0; set -- "$1" $c; u=$(sed -n 's/.*ICESTORM_LC: *\([0-9]*\)\/.*/\1/p' "$1" | tail -1); r=$(sed -n 's/.*ICESTORM_RAM: *\([0-9]*\)\/.*/\1/p' "$1" | tail -1); if [ "${u:-0}" -gt "$2" ] || [ "${r:-0}" -gt "$3" ]; then echo "WARNING: ${u:-0} logic cells, ${r:-0} block RAMs do not fit $ICE_PART ($2, $3): the bitstream is for the die, iCEcube2 would refuse it"; fi; return 0; }
vlog_pkg() { case "$DEVICE" in hx4k|lp4k) echo "$PACKAGE:4k" ;; *) echo "$PACKAGE" ;; esac; }	# icebox's package key (4k parts: 8k die, own pinout)
