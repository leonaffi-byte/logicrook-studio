#!/usr/bin/env bash
# equiv.sh <design dir> <synth.json> <routed.json> <bitstream.asc> [work dir]   (WSL) formal check: the Yosys netlist
# and the decompiled bitstream (tools/icebox_vlog) are equivalent, net by net. The bitstream's nets are named after
# nextpnr's routed nets (equiv_names.py); Yosys's equiv_make pairs nets of equal name, equiv_simple and
# equiv_induct prove every pair (flip-flops by induction). RAM, DSP and PLL cells are black boxes on both sides: their
# outputs are paired by name, their inputs proven. Prints "EQUIV PASS (n proven)" or "EQUIV FAIL: ...".
set -euo pipefail
source "$(dirname "$0")/env.sh"
D="$(cd "$1" && pwd)"; G="$(realpath "$2")"; J="$(realpath "$3")"; A="$(realpath "$4")"
W="$(realpath -m "${5:-$(dirname "$A")/equiv}")"
YOSYS_PRE=""; source "$D/design.cfg"
rm -rf "$W"; mkdir -p "$W"; cd "$W"
# the netlist without the cell library modules Yosys 0.70 writes into it (box models with $buf cells 0.33 cannot read)
python3 -c "import json, sys; j = json.load(open(sys.argv[1])); j[\"modules\"] = {n: m for n, m in j[\"modules\"].items() if \"blackbox\" not in m.get(\"attributes\", {})}; json.dump(j, open(\"gold.json\", \"w\"))" "$G"; G="$W/gold.json"
"$ICEBOX_VLOG" -n "$TOP" -d "$(vlog_pkg)" -p "$D/pins.pcf" "$A" > gate.v
python3 "$ROOT/scripts/equiv_names.py" gate.v "$J" > gate_named.v 2> names.log
python3 "$ROOT/scripts/equiv_bb.py" "$G" gate_named.v > gate_bb.v 2> bb.log
BB_MODS="SB_RAM40_4K SB_RAM40_4KNR SB_RAM40_4KNW SB_RAM40_4KNRNW SB_MAC16 SB_SPRAM256KA SB_PLL40_CORE SB_PLL40_PAD SB_PLL40_2_PAD SB_PLL40_2F_CORE SB_PLL40_2F_PAD"
HARD="t:SB_RAM40_4K* t:SB_MAC16 t:SB_PLL40_* t:SB_SPRAM256KA"
IGN=""; for p in ${CHECK_IGNORE:-}; do IGN="$IGN delete -port $TOP/$p;"; done	# outputs the source leaves undefined
# Split +/ice40/cells_sim.v into logic cells vs hard-IP blackbox stubs so Yosys skips elaborating huge unused RAM/DSP sim models (~40s -> <1s)
SHARE="$(dirname "$(readlink -f "$(command -v "$YOSYS")")")/../share/yosys"
python3 - "$SHARE/ice40/cells_sim.v" $BB_MODS <<'PY'
import re, sys
src, bbs = open(sys.argv[1]).read(), set(sys.argv[2:])
ms = list(re.finditer(r'(?ms)^[ \t]*(?:\(\*[^*]*\*\)[ \t]*\n)*[ \t]*module[ \t]+(\w+)\b.*?^[ \t]*endmodule\b[^\n]*\n?', src))
pre = src[:ms[0].start()] if ms else ""
logic, bb = [], [pre]
pos = 0
for m in ms:
    logic.append(src[pos:m.start()])
    (bb if m.group(1) in bbs else logic).append(m.group(0))
    pos = m.end()
logic.append(src[pos:])
open("cells_logic.v", "w").write("".join(logic))
open("cells_bb_only.v", "w").write("".join(bb))
PY
# tristate pads: `proc` folds OE ? d : 1'bz to d, losing the enable. tribuf keeps them; each becomes a black box named after
# its net, so enable and data are proven and the pad's value is a shared input (results/ice40-hardip.md)
cat > tri.v <<'TRI'
(* techmap_celltype = "$tribuf" *) module _eq_tri (A, EN, Y); parameter WIDTH = 1; input [WIDTH-1:0] A; input EN; output [WIDTH-1:0] Y; EQ_TRI _TECHMAP_REPLACE_ (.A(A), .E(EN), .Y(Y)); endmodule
TRI
echo '(* blackbox *) module EQ_TRI (input A, input E, output Y); endmodule' > tri_bb.v
PREP="read_verilog -lib tri_bb.v; hierarchy -top $TOP; tribuf; proc; flatten; $IGN opt_clean; techmap -map tri.v t:\$tribuf; opt_clean; rename -wire t:EQ_TRI; expose -evert $HARD t:EQ_TRI; opt_clean; splitnets -ports; opt_clean"
"$YOSYS" -q -l equiv.log -p "
	read_json $G; read_verilog -lib -overwrite -D NO_ICE40_DEFAULT_ASSIGNMENTS cells_bb_only.v; read_verilog -overwrite -D NO_ICE40_DEFAULT_ASSIGNMENTS cells_logic.v; $PREP; rename $TOP gold; design -stash gold
	read_verilog -lib -D NO_ICE40_DEFAULT_ASSIGNMENTS cells_bb_only.v; read_verilog -D NO_ICE40_DEFAULT_ASSIGNMENTS cells_logic.v; read_verilog gate_bb.v; $PREP; rename $TOP gate; design -stash gate
	design -copy-from gold -as gold gold; design -copy-from gate -as gate gate
	equiv_make -inames gold gate equiv; hierarchy -top equiv; async2sync;
	equiv_simple -short; equiv_induct -seq 1; equiv_struct; equiv_simple -seq 2; equiv_induct; equiv_status" > /dev/null 2>&1 || true
st=$(grep -E "Found [0-9]+ \\\$equiv cells|Of those cells [0-9]+ are proven and [0-9]+ are unproven" equiv.log | tail -2 | tr '\n' ' ' || true)
n=$(echo "$st" | sed -n 's/.*Found \([0-9]*\).*/\1/p'); u=$(echo "$st" | sed -n 's/.* \([0-9]*\) are unproven.*/\1/p')
if ! grep -q "^BB ok" bb.log; then echo "EQUIV FAIL: $(cat bb.log)"
elif [ "$n" = 0 ]; then echo "EQUIV FAIL: refused: 0 \$equiv cells paired, nothing was compared: NOT PROVEN"	# an empty pairing proves nothing
elif [ -n "$n" ] && [ "$u" = 0 ]; then echo "EQUIV PASS ($n proven; $(cat names.log | sed 's/equiv_names.py: //'))"
else echo "EQUIV FAIL: ${st:-$(grep -m1 -iE 'error' equiv.log)}"; fi
