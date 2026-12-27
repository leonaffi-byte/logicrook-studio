#!/usr/bin/env bash
# equiv_nexus.sh <design dir> <build dir> [design.bit] [work dir]   (WSL) Nexus formal check: the Yosys netlist of a build (build.sh) and the bitstream decompiled by tools/nexus_vlog.py are
# equivalent, net by net (equiv_nexus.py, equiv_make, equiv_simple, equiv_induct). Which seed: best.txt; nextpnr runs again with --write for the net names, and must give the build's text
# configuration, which must pack to the build's bitstream. A third argument checks that bitstream (a planted error) with the same names. Prints "EQUIV PASS (n proven; ...)" or
# "EQUIV FAIL: ...". Status 0 for both, 1 for refused: TRI* cells and cells without a model. Pads with an enable (BB, OBZ) are cut and their data, enable and read-back proven (equiv_nexus.py).
# Not proven here: what the model assumes (results/nexus-coverage.md), hard cells' behaviour, which the cut leaves out, and anything the netlist got wrong against the RTL (the
# functional check, check_nexus.sh, compares with the RTL).
set -euo pipefail
prlimit --core=1 --pid $$
source "$(dirname "$0")/env.sh"
D="$(cd "$1" && pwd)"; O="$(realpath "$2")"; A="$(realpath "${3:-$O/design.bit}")"
W="$(realpath -ms "${4:-$(dirname "${3:-$2/design.bit}")/equiv}")"
CHECK_IGNORE=""; read_design_cfg "$D" TOP DEVICE PACKAGE FREQ
PNR_OPTS="${PNR_OPTS:-} ${PNR_KEPT:-}"	# PNR_KEPT: formal_nexus.sh passes the kept variant's
OXDB="${OXIDE_DB:-$OXIDE/database/LIFCL}"
export NEXUS_CACHE="${NEXUS_CACHE:-${XDG_CACHE_HOME:-${HOME:-/root}/.cache}/ice40opt/nexus}"
rm -rf "$W"; mkdir -p "$W/gate"; cd "$W"
read -r vi _ _ s _ < "$O/best.txt"
J="${SYNTH_JSON:-$O/syn0/design.json}"
if [ -z "${ROUTED:-}" ]; then
	ROUTED="$O/routed.json"
	if [ ! -s "$ROUTED" ]; then
		pnr_defaults "$NEXTPNR_NEXUS" "$O/$vi/seeds/pnr.defaults"
		"$NEXTPNR_NEXUS" --device "$DEVICE" --pdc "$D/pins.pdc" "${PNR_DEFAULTS[@]}" --fasm "$W/again.fasm" --write "$ROUTED" --json "$J" --seed "$s" --freq "$FREQ" --timing-allow-fail --log "$W/again.log" ${PNR_OPTS:-} > /dev/null 2>&1 \
			|| { echo "EQUIV FAIL: nextpnr again: $(tail -1 "$W/again.log" | cut -c1-120)"; exit 0; }
		cmp -s "$W/again.fasm" "$O/design.fasm" || { rm -f "$ROUTED"; echo "EQUIV FAIL: nextpnr with seed $s does not give $O/design.fasm again"; exit 0; }
	fi
fi
"$PRJOXIDE" pack "$O/design.fasm" repack.bit > /dev/null 2>&1
if [ "$A" = "$O/design.bit" ]; then cmp -s repack.bit "$A" || { echo "EQUIV FAIL: $O/design.fasm does not pack to $A"; exit 0; }; fi
CDIR="$(dirname "$A")/check/gate"
if [ "$A" = "$O/design.bit" ] && [ -s "$CDIR/gate_raw.v" ] && [ -s "$CDIR/vlog.sha256" ] \
	&& grep -qF "  $A" "$CDIR/vlog.sha256" && sha256sum -c --status "$CDIR/vlog.sha256" 2>/dev/null; then
	# Simulation can still be writing its log and traces. The proof reads
	# only the decoded netlist and initial RAM contents.
	( shopt -s nullglob; cp "$CDIR/gate_raw.v" "$CDIR/"*.mem gate/ )
else
	if ! python3 "$ROOT/tools/nexus_vlog.py" --db "$OXDB" --pdc "$D/pins.pdc" --package "$PACKAGE" --prjoxide "$PRJOXIDE" --work gate -n gate_raw "$A" > gate/gate_raw.v 2> gate/vlog.log; then
		m=$(tail -1 gate/vlog.log)
		case "$m" in
		*tristate*|*"no model"*|*"not modelled"*) echo "EQUIV FAIL: refused: $m"; exit 1 ;;
		*) echo "EQUIV FAIL: $m"; exit 0 ;;
		esac
	fi
fi
python3 "$ROOT/scripts/equiv_nexus.py" "$J" gate/gate_raw.v "$ROUTED" "$TOP" gate . $CHECK_IGNORE > static.txt 2> static.err \
	|| { echo "EQUIV FAIL: equiv_nexus.py: $(tail -1 static.err | cut -c1-200)"; exit 0; }
case "$(cat static.txt)" in
"STATIC ok"*) ;;
*tristate*) echo "EQUIV FAIL: refused: $(cat static.txt)"; exit 1 ;;
*) echo "EQUIV FAIL: $(cut -c1-300 static.txt)"; exit 0 ;;
esac
cp "$ROOT/tools/nexus_formal_cells.v" formal_cells.v
bash "$ROOT/scripts/equiv_cec.sh" "$YOSYS_NEXUS" "$TOP" \
	"read_verilog -lib -overwrite +/lattice/cells_bb_nexus.v; read_verilog -overwrite -icells +/lattice/cells_sim_nexus.v; read_json gold.json" \
	"read_verilog -overwrite formal_cells.v gate.v"
