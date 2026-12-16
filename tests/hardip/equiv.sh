#!/usr/bin/env bash
# equiv.sh <design dir> <synth.json> <routed.json> <bitstream.asc> [work dir]   (WSL) scripts/equiv.sh with every hard IP
# cell of the tests as a black box (equiv_bb.py next to this file): the IP's outputs are paired by name, its inputs proven, its
# parameters compared; tristate pads likewise (enable and data proven). What a black box does is not looked at. Prints "EQUIV PASS (n proven)" or "EQUIV FAIL: ...".
set -euo pipefail
H="$(cd "$(dirname "$0")" && pwd)"
source "$H/../../scripts/env.sh"
D="$(cd "$1" && pwd)"; G="$(realpath "$2")"; J="$(realpath "$3")"; A="$(realpath "$4")"
W="$(realpath -m "${5:-$(dirname "$A")/equiv}")"
YOSYS_PRE=""; source "$D/design.cfg"
rm -rf "$W"; mkdir -p "$W"; cd "$W"
python3 -c "import json, sys; j = json.load(open(sys.argv[1])); j[\"modules\"] = {n: m for n, m in j[\"modules\"].items() if \"blackbox\" not in m.get(\"attributes\", {})}; json.dump(j, open(\"gold.json\", \"w\"))" "$G"; G="$W/gold.json"
# the ports on SB_IO_OD in the netlist: the bitstream does not say so on the iCE5LP and UltraPlus (tools/icebox_vlog.py)
OD=$(python3 - "$G" <<'PY'
import json, sys
j = json.load(open(sys.argv[1]))
m = [v for v in j["modules"].values() if v.get("attributes", {}).get("top")][0]
names = {b: (n if len(p["bits"]) == 1 else "%s[%d]" % (n, i)) for n, p in m["ports"].items() for i, b in enumerate(p["bits"])}
print(" ".join(names[c["connections"]["PACKAGEPIN"][0]] for c in m["cells"].values() if c["type"] == "SB_IO_OD" and c["connections"].get("PACKAGEPIN", [None])[0] in names))
PY
)
ICEBOX_OD_PORTS="$OD" "$ICEBOX_VLOG" -n "$TOP" -d "$(vlog_pkg)" -p "$D/pins.pcf" "$A" > gate.v
python3 "$ROOT/scripts/equiv_names.py" gate.v "$J" > gate_named.v 2> names.log
python3 "$H/equiv_bb.py" "$G" gate_named.v > gate_bb.v 2> bb.log
CELLS="SB_SMCCLK SB_RAM40_4K SB_RAM40_4KNR SB_RAM40_4KNW SB_RAM40_4KNRNW SB_MAC16 SB_SPRAM256KA SB_PLL40_CORE SB_PLL40_PAD SB_PLL40_2_PAD SB_PLL40_2F_CORE SB_PLL40_2F_PAD SB_WARMBOOT SB_HFOSC SB_LFOSC SB_RGBA_DRV SB_RGB_DRV SB_LED_DRV_CUR SB_I2C SB_SPI SB_LEDDA_IP SB_FILTER_50NS SB_IR400_DRV SB_IR500_DRV SB_BARCODE_DRV SB_IR_DRV SB_I2C_FIFO SB_IR_IP"
HARD=""; for c in $CELLS; do HARD="$HARD t:$c"; done
IGN=""; for p in ${CHECK_IGNORE:-}; do IGN="$IGN delete -port $TOP/$p;"; done
SHARE="$(dirname "$(readlink -f "$(command -v "$YOSYS")")")/../share/yosys"
python3 - "$SHARE/ice40/cells_sim.v" $CELLS <<'PY'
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
# A tristate pad: "proc" folds the reference model's OE ? d : 1'bz to d, the output enable is lost and the pad differs while it is disabled. So tribuf first,
# on both sides, and each tristate a black box named after the net it drives: enable and data proven, the pad's value a shared input.
PREP="hierarchy -top $TOP; tribuf; proc; flatten; $IGN opt_clean; techmap -map tri.v t:\$tribuf; opt_clean; rename -wire t:HIP_TRI; expose -evert $HARD t:HIP_TRI; opt_clean; splitnets -ports; opt_clean"
cp "$H/cells_extra.v" .; cat > tri.v <<'TRI'
(* techmap_celltype = "$tribuf" *) module _hip_tri (A, EN, Y); parameter WIDTH = 1; input [WIDTH-1:0] A; input EN; output [WIDTH-1:0] Y; HIP_TRI _TECHMAP_REPLACE_ (.A(A), .E(EN), .Y(Y)); endmodule
TRI
cat >> cells_extra.v <<'TRI'
(* blackbox *) module HIP_TRI (input A, input E, output Y); endmodule
TRI
LIB="read_verilog -lib cells_extra.v"
"$YOSYS" -q -l equiv.log -p "
	read_json $G; read_verilog -lib -overwrite -D NO_ICE40_DEFAULT_ASSIGNMENTS -D EQUIV cells_bb_only.v; read_verilog -overwrite -D NO_ICE40_DEFAULT_ASSIGNMENTS -D EQUIV cells_logic.v; $LIB; $PREP; rename $TOP gold; design -stash gold
	read_verilog -lib -D NO_ICE40_DEFAULT_ASSIGNMENTS -D EQUIV cells_bb_only.v; read_verilog -D NO_ICE40_DEFAULT_ASSIGNMENTS -D EQUIV cells_logic.v; $LIB; read_verilog gate_bb.v; $PREP; rename $TOP gate; design -stash gate
	design -copy-from gold -as gold gold; design -copy-from gate -as gate gate
	equiv_make -inames gold gate equiv; hierarchy -top equiv; async2sync;
	equiv_simple -short; equiv_induct -seq 1; equiv_struct; equiv_simple -seq 2; equiv_induct; equiv_status" > /dev/null 2>&1 || true
st=$(grep -E "Found [0-9]+ \\\$equiv cells|Of those cells [0-9]+ are proven and [0-9]+ are unproven" equiv.log | tail -2 | tr '\n' ' ' || true)
n=$(echo "$st" | sed -n 's/.*Found \([0-9]*\).*/\1/p'); u=$(echo "$st" | sed -n 's/.* \([0-9]*\) are unproven.*/\1/p')
if ! grep -q "^BB ok" bb.log; then echo "EQUIV FAIL: $(cat bb.log)"
elif [ -n "$n" ] && [ "$u" = 0 ]; then echo "EQUIV PASS ($n proven; $(cat names.log | sed 's/equiv_names.py: //'); $(cat bb.log))"
else echo "EQUIV FAIL: ${st:-$(grep -m1 -iE 'error' equiv.log)}"; fi
