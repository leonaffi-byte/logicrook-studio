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
# read_design_cfg <design dir> [KEY ...]: the KEY=VALUE lines of its design.cfg as shell variables, with the values "source" would give. A project can come from
# anywhere, so no line is ever run: shell code in it is refused, status 2, and so is a value that could become an option or a command further on. The KEYs named
# must have a value. A key the flow does not use is left out, with a note. The sources, wildcards expanded: SRC_FILES seen from the design directory, SRC_PATHS
# with the directory. bin/fpgaflow has the same rules in Python (CFG_FORMS, parse_cfg_text); tests/test_flow_scripts.py compares the two. Plain Bash 3.2.
# nextpnr's options with a value. It runs any other word that is not an option as a Python script.
PNR_VALUES='-l|--(log|asc|basecfg|override-basecfg|device|package|speed|top|json|write|read|pcf|lpf|pdc|sdc|sdf|fasm|textcfg|report|placed-svg|routed-svg|seed|freq|threads|placer|router|starttemp|cstrweight|slack_redist_iter|carry-lutff-ratio|estimate-delay-mult|lut-cascade-crit|lut-ff-copy-crit|xo2-iol-q|placer-refine-temp|placer-heap-(alpha|beta|critexp|timingweight|cell-placement-timeout)|router1-(crit-decay|crit-rounds|crit-thresh|ripup-penalty|visit-factor)|router2-heatmap)'
read_design_cfg() {
	local LC_ALL=C IFS=$' \t\n' cfg="$1/design.cfg" n=0 err="" unused="" line key val quote rest list form hint env w words cmd before
	local entry='^([A-Za-z_][A-Za-z0-9_]*)=(.*)$' after='^([[:blank:]]+(#.*)?)?$' number='([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]+)?'
	[ -f "$cfg" ] || { echo "$1 has no design.cfg" >&2; return 2; }
	while [ -z "$err" ] && { IFS= read -r line || [ -n "$line" ]; }; do
		n=$((n + 1)); line="${line%$'\r'}"
		[ "$n" != 1 ] || line="${line#$'\xef\xbb\xbf'}"	# a byte order mark, as Windows editors write it
		line="${line#"${line%%[! $'\t']*}"}"
		case "$line" in "" | \#*) continue ;; esac
		[[ "$line" =~ $entry ]] || { err="not a KEY=VALUE line. The file is read as plain KEY=VALUE lines, shell commands in it are not run"; continue; }
		key="${BASH_REMATCH[1]}"; val="${BASH_REMATCH[2]}"
		list=""; hint=""	# list: the form is that of each word
		case "$key" in
		TOP|CLK) form='[A-Za-z_][A-Za-z0-9_$]*' ;;
		DEVICE|PACKAGE|FAMILY|YFAM|SPEED|FLOW_PART|DIA_PART|ICE_PART|ICE_DEV|ICE_LIB|ICE_PKG|ICE_TECH|CHECK) form='[A-Za-z0-9_.+][A-Za-z0-9_.+-]*' ;;
		FREQ) form="$number"; hint="a number in MHz" ;;
		FLOW_TARGET|XO_LATCH|CHECK_RST|CHECK_RST_EVERY|CHECK_PULSE_PERIOD|CHECK_CYCLES|ICE_MAX_GB) form='[0-9]+'; hint="a whole number" ;;
		TB) form='.+' ;;
		SRCS) list=1; form='[^-#"`;$\\][^"`;$\\]*'; hint='a file name without " ` ; $ \ that does not start with - or #: rename the file' ;;
		CHECK_IGNORE) list=1; form='[A-Za-z_][A-Za-z0-9_$]*(\[[0-9]+\])?'; hint="the name of an output" ;;
		FLOW_CLOCKS) list=1; form='[^"'\''`;=\\(){}]+='"$number"; hint="<clock>=<MHz>" ;;
		PNR_OPTS) list=1; form='[A-Za-z0-9_.=+-]+'; hint="a nextpnr option without a path" ;;
		SYNTH_EXTRA) list=1; form='[A-Za-z0-9_.:=+-]+'; hint="a synthesis option without a path" ;;
		YOSYS_PRE) list=1; form='"[^"`\\]*"|[^"#`\\][^"`\\]*'; hint="a word Yosys can take here (no spaces inside quotes, no comment)" ;;
		*) unused="$unused $key"; continue ;;
		esac
		quote=""; case "$val" in \"* | \'*) quote="${val:0:1}"; val="${val:1}" ;; esac
		if [ -n "$quote" ]; then
			[[ "$val" == *"$quote"* ]] || { err="$key: the closing $quote is missing (a value is on one line)"; continue; }
			rest="${val#*"$quote"}"; val="${val%%"$quote"*}"
		else rest="${val#"${val%%[ $'\t']*}"}"; val="${val%%[ $'\t']*}"; fi
		[[ "$rest" =~ $after ]] || { err="$key: text after the value. A value with spaces needs quotes around all of it, a comment a space before the #"; continue; }
		# the one expansion there is: fpgaflow new writes PNR_OPTS="${PNR_OPTS:-} ...", which keeps the options of the environment
		env=""; if [ "$key$quote" = 'PNR_OPTS"' ]; then case "$val " in '${PNR_OPTS:-} '*) env="${PNR_OPTS:-}"; val="${val#'${PNR_OPTS:-}'}" ;; esac; fi
		if [ "$quote" != "'" ]; then
			case "$key:$val" in
			*[\`\\]*) err="$key: \` and \\ are shell code, which is not run. Single quotes around the value keep them as they are" ;;
			TOP:* | CLK:* | CHECK_IGNORE:* | FLOW_CLOCKS:*) ;;	# a $ is part of a Verilog name
			*\$*) err="$key: \$ is shell code, which is not run. Single quotes around the value keep it as it is" ;;
			esac
			if [ -z "$quote" ]; then case ":$val" in *[\;\&\|\<\>\(\)\"\']* | *:\~*) err="$key: put quotes around the value" ;; esac; fi
			[ -z "$err" ] || continue
		fi
		[[ "${val//$'\t'/}" != *[[:cntrl:]]* ]] || { err="$key: a control character in the value"; continue; }
		words=("$val"); [ -z "$list" ] || read -r -a words <<< "$val"
		cmd=1 before=""	# YOSYS_PRE: the word starts a command. PNR_OPTS: the word before
		for w in ${words[@]+"${words[@]}"}; do
			if [ "$key" = YOSYS_PRE ]; then
				rest="$w"; while [ "${w%;}" != "$w" ]; do w="${w%;}"; done
				if [ -n "$cmd" ]; then case "$w" in "" | read_verilog | delete | setattr | chparam | blackbox | opt_clean | rename | hierarchy | flatten | proc | opt) ;;
					*) err="YOSYS_PRE: the Yosys command $w is not allowed here"; break ;; esac; fi
				[ -z "$w" ] || cmd=""; [ "$rest" = "$w" ] || cmd=1
			fi
			[ -z "$w" ] || [[ "$w" =~ ^($form)$ ]] || { err="$key: '$w' is not ${hint:-a valid value}"; break; }
			case "$key:$w" in SYNTH_EXTRA:-blif | SYNTH_EXTRA:-edif | SYNTH_EXTRA:-json | SYNTH_EXTRA:-vlog | SYNTH_EXTRA:-exe | SYNTH_EXTRA:-script | SYNTH_EXTRA:-[ofa] | \
				PNR_OPTS:--ru* | PNR_OPTS:--pre* | PNR_OPTS:--pos* | PNR_OPTS:--on-f*)
				err="$key: $w is not allowed here: it writes files or runs a script"; break ;;
			PNR_OPTS:- | PNR_OPTS:--) err="$key: $w is not an option"; break ;;	# after -- each word is a script
			PNR_OPTS:-*) [[ ! "$before" =~ ^($PNR_VALUES)$ ]] || break; before="$w" ;;	# as a value, it would leave the next word alone
			PNR_OPTS:*) [[ "$before" =~ ^($PNR_VALUES)$ ]] || { err="$key: '$w' does not belong to an option. Write a value as --option=value"; break; }; before="" ;; esac
		done
		[ "$key" != PNR_OPTS ] || [ -n "$err" ] || [[ ! "$before" =~ ^($PNR_VALUES)$ ]] || err="$key: $before needs a value"
		[ -n "$err" ] || printf -v "$key" '%s' "$env$val"
	done < "$cfg"
	[ -z "$err" ] || { echo "$cfg:$n: $err" >&2; return 2; }
	if [ -n "$unused" ] && [ "${CFG_NOTED:-}" != "$cfg" ]; then
		echo "note: $cfg: not used by this flow and ignored:$unused" >&2; export CFG_NOTED="$cfg"	# once, not in every script of a build
	fi
	SRC_FILES=(); SRC_PATHS=(); read -r -a words <<< "${SRCS:-}"
	for w in ${words[@]+"${words[@]}"}; do case "$w" in /*) SRC_PATHS+=($w) ;; *) SRC_PATHS+=("$1"/$w) ;; esac; done
	# only HDL, also from a wildcard: Icarus loads a .vpi file as a program, and Verilator compiles a .cpp file
	local hdl='\.([sS]?[vV][hHpP]?|[vV][mMoO]|[vV][lL][oO]?[gG]|[vV][eE][rR][iI][lL][oO][gG]|[iI][nN][cC]|[vV][hH][dD][lL]?)$'
	for w in ${SRC_PATHS[@]+"${SRC_PATHS[@]}"}; do
		w="${w#"$1"/}"; SRC_FILES+=("$w")
		[[ "$w" =~ $hdl ]] || { echo "$cfg: SRCS: '$w' is not an HDL file. The name must end in .v, .sv, .vh, .vhd or similar" >&2; return 2; }
	done
	shift; for w in "$@"; do [[ "${!w:-}" == *[!$' \t']* ]] || { echo "$cfg: $w is not set" >&2; return 2; }; done
}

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
# kept_run <build dir>: the nextpnr run a build kept, from its best.txt: vi (v<number>), s (the seed), and of its portfolio entry KEPT_PO (nextpnr options)
# and KEPT_ENV (VAR=VAL). A build folder can come with a project, so the options follow the rules of PNR_OPTS in design.cfg. Its environment settings, and options outside those rules, are taken
# only when PORTFOLIO names the same entry now. Otherwise "EQUIV FAIL: refused: ...", status 1.
kept_run() {
	local LC_ALL=C entry="" e pe own="" items=()
	vi="" s="" KEPT_PO=() KEPT_ENV=()
	[ ! -f "$1/best.txt" ] || read -r vi entry _ s _ < "$1/best.txt" || true
	[[ "$vi" =~ ^v[0-9]+$ && "$s" =~ ^[0-9]+$ ]] || { echo "EQUIV FAIL: refused: $1/best.txt does not name a run of build.sh"; return 1; }
	case ";${PORTFOLIO:-};" in *";$entry;"*) own=1 ;; esac
	IFS=':' read -r _ _ _ pe _ <<< "$entry"
	IFS=',' read -r -a items <<< "$pe"
	for e in ${items[@]+"${items[@]}"}; do
		if [ -z "$own" ]; then
			if [[ ! "$e" =~ ^--[A-Za-z0-9_-]+(=[A-Za-z0-9_.+-]+)?$ || "$e" =~ ^--(ru|pre|pos|on-f) || "$e" =~ ^($PNR_VALUES)$ ]]; then
				echo "EQUIV FAIL: refused: $1/best.txt: '$e' is taken only from PORTFOLIO. Set PORTFOLIO as for the build"; return 1
			fi
		fi
		case "$e" in --*) KEPT_PO+=("$e") ;; ?*) KEPT_ENV+=("$e") ;; esac
	done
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
