#!/usr/bin/env bash
# equiv_ecp5.sh <design dir> <synth.json> <routed.json> <bitstream.bit> [work dir]   (WSL) ECP5 formal check: the Yosys netlist
# and the bitstream decompiled by Trellis' ecp_vlog (tools/ecp_vlog_run.py) are equivalent, net by net. The bitstream's nets
# are named after nextpnr's routed nets (equiv_ecp5.py); Yosys's equiv_make pairs nets of equal name, equiv_simple and
# equiv_induct prove every pair (flip-flops by induction). Block and distributed RAM, multipliers and ALUs are cut out on both
# sides: outputs paired, inputs proven, settings and contents compared against the text configuration, which must pack to
# exactly this bitstream. Prints "EQUIV PASS (n proven; ...)" or "EQUIV FAIL: ...".
set -euo pipefail
prlimit --core=1 --pid $$	# no crash dumps: ecppack aborts on a broken configuration, and "ulimit -c 0" does not stop the WSL crash handler
source "$(dirname "$0")/env.sh"
D="$(cd "$1" && pwd)"; G="$(realpath "$2")"; J="$(realpath "$3")"; A="$(realpath "$4")"
W="$(realpath -ms "${5:-$(dirname "$4")/equiv}")"
CHECK_IGNORE=""; read_design_cfg "$D" TOP DEVICE PACKAGE
rm -rf "$W"; mkdir -p "$W"; cd "$W"
CFG="${A%.bit}.config"; "$ECPPACK" "$CFG" repack.bit
cmp -s repack.bit "$A" || { echo "EQUIV FAIL: $CFG does not pack to $A"; exit 0; }
CDIR="$(dirname "$A")/check/gate"
if [ -s "$CDIR/raw.v" ] && [ -f "$CDIR/hard.v" ] && [ -s "$CDIR/names.json" ] && [ -s "$CDIR/vlog.sha256" ] \
	&& grep -qF "  $A" "$CDIR/vlog.sha256" && sha256sum -c --status "$CDIR/vlog.sha256" 2>/dev/null; then
	cp "$CDIR/raw.v" raw.v; cp "$CDIR/hard.v" hard.v; cp "$CDIR/names.json" names.json
else
	python3 "$ROOT/tools/ecp_vlog_run.py" --config "$CFG" --hard hard.v --names names.json --package "$PACKAGE" --lpf "$D/pins.lpf" \
		-n gate_raw "$A" > raw.v 2> ecp_vlog.log || { echo "EQUIV FAIL: $(tail -1 ecp_vlog.log)"; exit 0; }
fi
ECP5_LPF="$D/pins.lpf" python3 "$ROOT/scripts/equiv_ecp5.py" "$G" raw.v hard.v names.json "$J" "$TOP" . $CHECK_IGNORE > static.txt 2> static.err \
	|| { echo "EQUIV FAIL: equiv_ecp5.py: $(tail -1 static.err)"; exit 0; }
grep -q "^STATIC ok" static.txt || { echo "EQUIV FAIL: $(cat static.txt)"; exit 0; }
cp "$ROOT/lib/ecp5/formal_cells.v" "$ROOT/lib/ecp5/trellis_slice_sim.v" .	# Yosys script: no spaces in paths
Y="${YOSYS_LATTICE:-$YOSYS}"
bash "$ROOT/scripts/equiv_cec.sh" "$Y" "$TOP" \
	"read_verilog -overwrite +/ecp5/cells_sim.v; read_verilog -overwrite formal_cells.v; read_json gold.json" \
	"read_verilog -overwrite +/ecp5/cells_sim.v; read_verilog -overwrite formal_cells.v trellis_slice_sim.v gate.v"
