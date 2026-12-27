#!/usr/bin/env bash
# synth.sh <design dir> <out.json> <variant>   variants: yosys (synth_ice40), abc9, dff, abc9dff, retime, nocarry,
#   synplify (import the Synplify netlist synplify.vm as is); YOSYS=<binary> selects the Yosys version,
#   ALU_LUT=<n>: adders and comparators up to n bits as LUT logic instead of carry chains; ADDSUB1=1: P +/- x +/- y
#   with 1-bit x, y as one carry chain (lib/yosys/addsub1.cc). The UL1K series' additions (SERIES, default
#   lib/series): CMP2LOGIC=1 builds comparisons with a constant as LUT logic (yosys/cmp2logic.v),
#   FFCONST=1 turns flip-flops that never leave their init value into constants (yosys/ffconst.py).
#   CMP_TREE=<n>: comparisons with an operand of at least n bits as a comparator tree (lib/yosys/cmptree.v).
#   SHIFTNEG=1: $shift by -x as $shl by x (lib/yosys/shiftneg.cc).
#   YOSYS_PRE (design.cfg) runs before synthesis; SYNTH_EXTRA adds synth_ice40 options. The timing model of abc9 follows the device (-device hx / lp / u).
set -euo pipefail
source "$(dirname "$0")/env.sh"
D="$(cd "$1" && pwd)"; OUT="$(realpath -m "$2")"; V="${3:-yosys}"
YOSYS_PRE=""; read_design_cfg "$D" TOP DEVICE SRCS
cd "$D"
FWTMP="$(mktemp -d)"; trap 'rm -rf "$FWTMP"' EXIT
FWI="$(fw_inc "$FWTMP")"
J="$FWTMP/design.json"; ln -s "$OUT" "$J"	# $OUT for the Yosys scripts: a folder name with a space or ";" would end the file name, or start another command
SV=""; for s in "${SRC_FILES[@]}"; do case "$s" in *.sv) SV="-sv" ;; esac; done
RV="read_verilog $SV $FWI"	# fw_inc symlink: works from any user directory even when $ROOT has spaces
SY=synth_ice40; DEV=""; POST=""	# FAMILY (design.cfg, default ice40): the Yosys synthesis script; POST: after it
case "${FAMILY:-ice40}" in
ice40)
	case "$DEVICE" in
	hx*) DEV="-device hx" ;;
	lp*) DEV="-device lp" ;;
	lm*) DEV="-device lp" ;;	# no open timing model of the LM: LP's, an unverified estimate
	up5k) DEV="-device u -dsp" ;;	# multipliers in the DSPs, as Synplify does
	*)   DEV="-device u" ;;	# u4k, ul1k
	esac
	# ice40_dsp, in -dsp, resets all parameters of every SB_MAC16, also of one instantiated in the source (A_REG, MODE_8x8...): the design changes without
	# a word. Without -dsp such a design's own SB_MAC16 stay as written; its inferred multipliers become LUTs.
	if sed 's|//.*||' -- "${SRC_FILES[@]}" | grep -qw SB_MAC16; then DEV="${DEV/ -dsp/}"; fi
	# blackboxes of hard IP cells Yosys does not list, only if a source names one and design.cfg did not read them
	case "$YOSYS_PRE" in *cells_extra.v*) ;; *) if sed 's|//.*||' -- "${SRC_FILES[@]}" | grep -qwE 'SB_IR400_DRV|SB_IR500_DRV|SB_BARCODE_DRV|SB_IR_DRV|SB_SMCCLK|SB_I2C_FIFO|SB_IR_IP'; then YOSYS_PRE="read_verilog -lib \"$ROOT/tests/hardip/cells_extra.v\"; $YOSYS_PRE"; fi ;; esac ;;
ecp5) SY=synth_ecp5
	# library cells nextpnr has no type for (LUT2, INV, DPR16X4C, TRELLIS_RAM16X2): as cells it has (lib/ecp5/libcells_map.v), only if a source names one
	# (not when a source defines a module of that name itself)
	if sed 's|//.*||' -- "${SRC_FILES[@]}" | grep -qwE 'LUT2|INV|DPR16X4C|TRELLIS_RAM16X2' && ! grep -qE '^\s*module\s+(LUT2|INV|DPR16X4C|TRELLIS_RAM16X2)\b' -- "${SRC_FILES[@]}"; then YOSYS_PRE="techmap -map \"$ROOT/lib/ecp5/libcells_map.v\" t:LUT2 t:INV t:DPR16X4C t:TRELLIS_RAM16X2; $YOSYS_PRE"; fi
	# black boxes of cells Yosys does not list (lib/ecp5/cells_extra_bb.v: SEDGA), likewise
	if sed 's|//.*||' -- "${SRC_FILES[@]}" | grep -qw SEDGA && ! grep -qE '^\s*module\s+SEDGA\b' -- "${SRC_FILES[@]}"; then YOSYS_PRE="read_verilog -lib \"$ROOT/lib/ecp5/cells_extra_bb.v\"; $YOSYS_PRE"; fi ;;
machxo2) SY="synth_lattice -family ${YFAM:-xo2}"	# YFAM (design.cfg): xo2, xo3, xo3d
	# Yosys' IB, OB, OBZ and BB carry PULLMODE NONE; the vendor flow gives them its default (pull-down on LVCMOS), as a port without
	# a buffer: the attribute dropped (IBPU, BBPD etc. keep UP / DOWN; an LPF PULLMODE still applies in nextpnr)
	POST="setattr -unset PULLMODE t:TRELLIS_IO a:PULLMODE=NONE %i; write_json $J"
	# blackboxes of primitives Yosys does not list, only if a source names one; XO_LATCH=1 (design.cfg): $dlatch as slice latches
	if [ -n "${XO_LATCH:-}" ]; then YOSYS_PRE="read_verilog -lib \"$ROOT/lib/machxo/prims_bb.v\"; hierarchy -top $TOP; proc; techmap -map \"$ROOT/lib/machxo/latches_map.v\" t:\$dlatch; $YOSYS_PRE"
	elif sed 's|//.*||' -- "${SRC_FILES[@]}" | grep -qwE 'IDDRXE|ODDRXE|IDDRX2E|ODDRX2E|IDDRX4B|ODDRX4B|IDDRX71A|ODDRX71A|DELAYE|DQSDLLC|SEDFA|JTAGF|PCNTR|PLLREFCS|DLLDELC|EFB|EFBB'; then YOSYS_PRE="read_verilog -lib \"$ROOT/lib/machxo/prims_bb.v\"; $YOSYS_PRE"; fi ;;
nexus) SY="synth_lattice -family ${YFAM:-lifcl}" ;;	# YFAM: lifcl, lfd2nx
*) echo "unknown FAMILY $FAMILY"; exit 2 ;;
esac
# if POST writes $OUT itself, skip redundant -json $OUT inside $SY
S="$SY $DEV ${SYNTH_EXTRA:-} -top $TOP"
[ -n "$POST" ] || S="$S -json $J"
case "$V" in
yosys)   OPT="" ;;
abc9)    OPT="-abc9" ;;
dff)     OPT="-dff" ;;
abc9dff) OPT="-abc9 -dff" ;;
retime)  OPT="-retime" ;;
nocarry) OPT="-nocarry" ;;
synplify)	# Synplify netlist as is: cells mapped, flattened, no optimisation
	"$YOSYS" -q -l "$OUT.log" -p "read_verilog -lib -specify +/ice40/cells_sim.v; read_verilog \"$ROOT/lib/synplify_cells.v\" synplify.vm;
		blackbox =SB_* =SB_RAM256x16 %d; hierarchy -top $TOP; flatten; opt_clean; write_json $J" > /dev/null
	exit 0 ;;
*) echo "unknown variant $V"; exit 2 ;;
esac
S="${S/$SY/$SY $OPT}"
if [ -n "${ALU_LUT:-}" ]; then	# adders/comparators up to ALU_LUT bits as plain logic (LUTs), not carry chains
	S="${S/$SY/$SY -run begin:map_gates}; techmap -map +/techmap.v t:\$alu r:Y_WIDTH<=$ALU_LUT; ${S/$SY/$SY -run map_gates:}"
fi
M=(); MID=""; SERIES="${SERIES:-$ROOT/lib/series}"
if [ "${ADDSUB1:-0}" != 0 ]; then	# P +/- x +/- y with 1-bit x, y as one carry chain (lib/yosys/addsub1.cc), before alumacc
	case "$("$YOSYS" -V)" in *" 0.33"*) M=(-m "$ROOT/lib/yosys/addsub1-033.so") ;; *) M=(-m "$ROOT/lib/yosys/addsub1-070.so") ;; esac
	MID="$MID addsub1;"
fi
if [ "${SHIFTNEG:-0}" != 0 ]; then	# $shift by -x (the front end's a[i] <= d) as $shl by x (lib/yosys/shiftneg.cc), first
	case "$("$YOSYS" -V)" in *" 0.33"*) M+=(-m "$ROOT/lib/yosys/shiftneg-033.so") ;; *) M+=(-m "$ROOT/lib/yosys/shiftneg-070.so") ;; esac
	MID="shiftneg; $MID"
fi
[ "${CMP2LOGIC:-0}" != 0 ] && MID="$MID techmap -map \"$SERIES/yosys/cmp2logic.v\";"
[ -n "${CMP_TREE:-}" ] && MID="$MID techmap -D CMP_MINW=$CMP_TREE -map \"$ROOT/lib/yosys/cmptree.v\";"	# comparisons of >= CMP_TREE bits as a tree
if [ "${FFCONST:-0}" != 0 ]; then	# first run up to the coarse step, ffconst.py, then the rest from the JSON
	case "$DEVICE" in hx*) DEF=ICE40_HX ;; lp*|lm*) DEF=ICE40_LP ;; *) DEF=ICE40_U ;; esac
	"$YOSYS" -q -l "$OUT.ff.log" -p "$RV $SRCS; ${YOSYS_PRE:-} ${S/$SY/$SY -run :coarse}; opt_expr;
		opt_clean; check; opt -nodffe -nosdff; delete =A:blackbox =A:whitebox; write_json $FWTMP/ff_in.json" > /dev/null
	python3 "$SERIES/yosys/ffconst.py" "$FWTMP/ff_in.json" "$FWTMP/ff_out.json" "$TOP" --lib +/ice40/cells_sim.v > "$OUT.ffconst.log"
	# nothing proven: the normal single run below (the JSON round trip alone costs the CPUs ~7 % more LUTs)
	if ! grep -q "no flip-flops with an init value" "$OUT.ffconst.log"; then
		"$YOSYS" "${M[@]}" -q -l "$OUT.log" -p "read_verilog -D $DEF -lib -specify +/ice40/cells_sim.v; read_json $FWTMP/ff_out.json;
			hierarchy -top $TOP; opt; wreduce; $MID ${S/$SY/$SY -run coarse:}" > /dev/null
		exit 0
	fi
fi
if [ "${FAMILY:-ice40}" = ice40 ] && [ "$V" = abc9 ]; then
	case "$("$YOSYS" -V)" in *" 0.33"*) ;; *) YOSYS_PRE="${YOSYS_PRE:+$YOSYS_PRE }scratchpad -copy abc9.script.flow3 abc9.script;" ;; esac
fi
[ -n "$MID" ] && S="${S/$SY/$SY -run :coarse}; opt_expr; opt_clean; wreduce; $MID ${S/$SY/$SY -run coarse:}"
"$YOSYS" "${M[@]}" -q -l "$OUT.log" -p "$RV $SRCS; ${YOSYS_PRE:-} $S${POST:+; $POST}" > /dev/null && rc=0 || rc=$?
# synth_lattice: a design whose primitive outputs feed elements of a wire array (wire [8:0] o [0:6]; .DO0(o[0][0])) is elaborated again by
# the final "hierarchy -check" once the primitive's parameterised model exists, which drops the synthesised netlist ("Module ... contains
# processes"; Yosys 0.70). Then once more: synthesis up to that stage (its last invocation run to "check"), the stage's other
# commands without the hierarchy pass (the first stage already checked the hierarchy). Designs that synthesise do not take this path.
if [ $rc != 0 ] && [[ "$SY" == synth_lattice* ]] && grep -q "contains processes" "$OUT.log"; then
	S2="${S% -json $J}"
	if [[ "$S2" =~ (.*-run\ [a-z_]+:)(\ .*)?$ ]]; then S2="${BASH_REMATCH[1]}check${BASH_REMATCH[2]}"; else S2="$S2 -run :check"; fi
	WR="${POST:+; $POST}"; [ -n "$WR" ] || WR="; write_json $J"
	"$YOSYS" "${M[@]}" -q -l "$OUT.log" -p "$RV $SRCS; ${YOSYS_PRE:-} $S2; autoname; stat; check -noinit; blackbox =A:whitebox$WR" > /dev/null && rc=0 || rc=$?
	[ $rc = 0 ] && echo "synth.sh: wire-array design synthesised without synth_lattice's final hierarchy pass" >> "$OUT.log"
fi
exit $rc
