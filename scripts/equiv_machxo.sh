#!/usr/bin/env bash
# equiv_machxo.sh <design dir> <synth.json> <routed.json> <bitstream.bit> [work dir]   (WSL) formal check for MachXO2 / XO3 / XO3D, as equiv_ecp5.sh: the
# Yosys netlist and the bitstream decompiled by tools/machxo_vlog.py are equivalent, net by net. The bitstream's nets are named after nextpnr's routed nets
# (equiv_machxo.py); Yosys' equiv_make pairs nets of equal name, equiv_simple and equiv_induct prove every pair (flip-flops by induction). Block and distributed
# RAM, oscillator, PLL, clock mux, global reset, IO registers and latches are cut out on both sides: outputs paired, inputs proven, settings and contents compared
# against the text configuration, which must pack to exactly this bitstream. A pad's data and enable are proven as outputs. Anything else is refused, reported as not checked.
# Prints "EQUIV PASS (n proven; ...)" or "EQUIV FAIL: ...". Limits: results/machxo-coverage.md.
set -euo pipefail
prlimit --core=1 --pid $$	# no crash dumps: ecppack aborts on a broken configuration, and "ulimit -c 0" does not stop the WSL crash handler
source "$(dirname "$0")/env.sh"
D="$(cd "$1" && pwd)"; G="$(realpath "$2")"; J="$(realpath "$3")"; A="$(realpath "$4")"
W="$(realpath -ms "${5:-$(dirname "$4")/equiv}")"
CHECK_IGNORE=""; read_design_cfg "$D" TOP DEVICE PACKAGE
rm -rf "$W"; mkdir -p "$W"; cd "$W"
Y="${YOSYS_MACHXO:-$YOSYS_LATTICE}"
CFG="${A%.bit}.config"
# packed plain or compressed (scripts/build.sh compresses MachXO2/3), with usercode and CONFIG_SECURE=ON
uc=$(sed -n 's/^\.sysconfig USERCODE \(0x[0-9A-Fa-f]*\).*/\1/p' "$CFG" | head -1)
sec() { if grep -q '^\.sysconfig CONFIG_SECURE ON' "$CFG"; then python3 "$ROOT/tools/machxo_jed.py" --secure repack.bit > /dev/null; fi; }
z1=--compress; z2=""
if grep -q '^\.sysconfig COMPRESS_CONFIG OFF' "$CFG"; then z1=""; z2=--compress; fi
"$ECPPACK" $z1 ${uc:+--usercode $((uc))} "$CFG" repack.bit; sec
cmp -s repack.bit "$A" || { "$ECPPACK" $z2 ${uc:+--usercode $((uc))} "$CFG" repack.bit; sec; cmp -s repack.bit "$A"; } ||
	{ echo "EQUIV FAIL: $CFG does not pack to $A"; exit 0; }
CDIR="$(dirname "$A")/check/gate"
if [ -s "$CDIR/raw.v" ] && [ -f "$CDIR/hard.v" ] && [ -s "$CDIR/names.json" ] && [ -s "$CDIR/vlog.sha256" ] \
	&& grep -qF "  $A" "$CDIR/vlog.sha256" && sha256sum -c --status "$CDIR/vlog.sha256" 2>/dev/null; then
	cp "$CDIR/raw.v" raw.v; cp "$CDIR/hard.v" hard.v; cp "$CDIR/names.json" names.json
else
	python3 "$ROOT/tools/machxo_vlog.py" --config "$CFG" --hard hard.v --names names.json --package "$PACKAGE" --lpf "$D/pins.lpf" \
		-n gate_raw "$A" > raw.v 2> vlog.log || { echo "EQUIV FAIL: $(tail -1 vlog.log)"; exit 0; }
fi
python3 "$ROOT/scripts/equiv_machxo.py" "$G" raw.v hard.v names.json "$J" "$TOP" . $CHECK_IGNORE > static.txt 2> static.err \
	|| { echo "EQUIV FAIL: equiv_machxo.py: $(tail -1 static.err)"; exit 0; }
grep -q "^STATIC ok" static.txt || { echo "EQUIV FAIL: $(cat static.txt)"; exit 0; }
cp "$ROOT/lib/ecp5/formal_cells.v" "$ROOT/lib/machxo/formal_slice.v" .	# Yosys script: no spaces in paths
L=+/lattice/cells_sim_${YFAM:-xo2}.v
bash "$ROOT/scripts/equiv_cec.sh" "$Y" "$TOP" \
	"read_verilog -overwrite -D NO_INCLUDES $L; read_verilog -overwrite formal_cells.v; read_json gold.json" \
	"read_verilog -overwrite -D NO_INCLUDES $L; read_verilog -overwrite formal_cells.v formal_slice.v gate.v"
