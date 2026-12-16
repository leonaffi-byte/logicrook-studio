#!/usr/bin/env bash
# equiv_cec.sh <yosys> <top> <gold_read_cmd> <gate_read_cmd>   (WSL, internal helper for equiv_{ecp5,machxo,nexus}.sh)
# Proves gold.json == gate.v in the current working directory (static.txt already passed).
# Fast path (default, disable with EQUIV_CEC=0): every matched 1-bit flip-flop is cut at its paired n.* Q wire so both
# sides become combinational (initial values, SRMODE, GSR and clocks are already verified by equiv_*.py), then Yosys builds
# a combinational miter and yosys-abc proves it with FRAIG + SAT (seconds even on multi-core CPUs).
# Any design with latches, unmatched FF cuts or missing yosys-abc falls back automatically to Yosys equiv_simple + equiv_induct.
set -euo pipefail
YBIN="$1"; TOP="$2"; GOLD_READ="$3"; GATE_READ="$4"
STAT="$(sed 's/^STATIC ok //' static.txt)"

ABC=""
if [ "${EQUIV_CEC:-1}" != 0 ]; then
	ydir="$(dirname "$(readlink -f "$YBIN")")"
	if [ -x "$ydir/yosys-abc" ]; then ABC="$ydir/yosys-abc"
	elif command -v yosys-abc >/dev/null 2>&1; then ABC="$(command -v yosys-abc)"; fi
fi

if [ -n "$ABC" ]; then
	cat > ff_cut_bb.v <<'EOF'
(* blackbox *)
module _FF_CUT (input D, output Q); endmodule
EOF
	cat > ff_cut_map.v <<'EOF'
(* techmap_celltype = "$_DFF_P_ $_DFF_N_" *)
module _ff_cut_map (input C, input D, output Q);
	_FF_CUT _TECHMAP_REPLACE_ (.D(D), .Q(Q));
endmodule
EOF
	if "$YBIN" -q -l equiv_cec.log -p "
		read_verilog -lib -overwrite ff_cut_bb.v
		$GOLD_READ
		hierarchy -top $TOP; proc; flatten; opt_clean
		async2sync; dffunmap; simplemap t:\$dff; techmap -map ff_cut_map.v t:\$_DFF_P_ t:\$_DFF_N_
		rename -hide w:* w:n.* %d i:* %d o:* %d; opt_clean
		rename -wire t:_FF_CUT; expose -evert t:_FF_CUT; opt_clean
		rename $TOP gold; design -stash gold

		read_verilog -lib -overwrite ff_cut_bb.v
		$GATE_READ
		hierarchy -top $TOP; proc; flatten; opt_clean
		async2sync; dffunmap; simplemap t:\$dff; techmap -map ff_cut_map.v t:\$_DFF_P_ t:\$_DFF_N_
		rename -hide w:* w:n.* %d i:* %d o:* %d; opt_clean
		rename -wire t:_FF_CUT; expose -evert t:_FF_CUT; opt_clean
		rename $TOP gate; design -stash gate

		design -copy-from gold -as gold gold; design -copy-from gate -as gate gate
		miter -equiv -flatten -ignore_gold_x gold gate miter
		hierarchy -top miter; opt_expr; techmap; aigmap; setundef -anyseq -undriven; opt_clean
		write_aiger -zinit miter.aig
	" >/dev/null 2>&1 && [ -s miter.aig ]; then
		"$ABC" -c "read_aiger miter.aig; print_stats; &get; &fraig; &put; sat -v" > equiv_abc.log 2>&1 || true
		lat=$(sed -n 's/.*lat =[[:space:]]*\([0-9][0-9]*\).*/\1/p' equiv_abc.log | head -1)
		if [ "$lat" = 0 ] && ! grep -qi '^Error' equiv_abc.log; then
			if grep -q 'UNSATISFIABLE' equiv_abc.log && ! grep -q '[^N]SATISFIABLE' equiv_abc.log; then
				pi=$(sed -n 's/.*i\/o =[[:space:]]*\([0-9][0-9]*\)\/.*/\1/p' equiv_abc.log | head -1)
				echo "EQUIV PASS (${pi:-0} inputs proven via CEC; $STAT)"
				exit 0
			elif grep -q '[^N]SATISFIABLE\|^SATISFIABLE' equiv_abc.log; then
				echo "EQUIV FAIL: CEC counterexample found ($STAT)"
				exit 0
			fi
		fi
	fi
fi

# Fallback: full Yosys equiv_make + equiv_simple + equiv_induct (handles latches and unmatched FF cuts)
PREP="hierarchy -top $TOP; proc; flatten; opt_clean"
"$YBIN" -q -l equiv.log -p "
	$GOLD_READ; $PREP; rename $TOP gold; design -stash gold
	$GATE_READ; $PREP; rename $TOP gate; design -stash gate
	design -copy-from gold -as gold gold; design -copy-from gate -as gate gate
	equiv_make gold gate equiv; hierarchy -top equiv; async2sync; equiv_simple -seq 2; equiv_struct; equiv_simple -seq 2; equiv_induct; equiv_status" >/dev/null 2>&1 || true
st=$(grep -E "Found [0-9]+ \\\$equiv cells|Of those cells [0-9]+ are proven and [0-9]+ are unproven" equiv.log | tail -2 | tr '\n' ' ' || true)
n=$(echo "$st" | sed -n 's/.*Found \([0-9]*\).*/\1/p'); u=$(echo "$st" | sed -n 's/.* \([0-9]*\) are unproven.*/\1/p')
if [ "$n" = 0 ]; then echo "EQUIV FAIL: refused: 0 \$equiv cells paired, nothing was compared: NOT PROVEN ($STAT)"	# an empty pairing proves nothing
elif [ -n "$n" ] && [ "$u" = 0 ]; then echo "EQUIV PASS ($n proven; $STAT)"
else echo "EQUIV FAIL: ${st:-$(grep -m1 -iE 'error' equiv.log | cut -c1-200)} ($STAT)"; fi
