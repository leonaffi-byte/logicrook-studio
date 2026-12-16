# synthesis variants (WSL, detached): Yosys 0.33 / 0.70 x synth_ice40 options, each through nextpnr (8 seeds parallel)
exec > /root/synth1.log 2>&1
P="$(cd "$(dirname "$0")/.." && pwd)"; S="$P/scripts"; D="$P/designs/${DESIGN:-multi_rv2}"; W=/root/gap/${DESIGN:-multi_rv2}
for yv in "y33|yosys" "y70|/opt/yosys-new/bin/yosys"; do
	IFS='|' read -r yn yb <<< "$yv"
	for v in ${VARIANTS:-yosys abc9 dff abc9dff retime}; do
		n=${yn}_$v; [ "$n" = y33_yosys ] && continue
		echo "== $n"; a=$(date +%s.%N)
		YOSYS=$yb bash "$S/synth.sh" "$D" $W/$n.json $v || { echo "SYNTH FAIL $n"; tail -5 $W/$n.json.log; continue; }
		echo "synth $(awk -v x=$(date +%s.%N) -v y=$a 'BEGIN{printf "%.1f", x-y}')s $(grep -E 'SB_LUT4|SB_CARRY' $W/$n.json.log | tail -2 | awk '{printf "%s %s ", $1, $2}')"
		bash "$S/pnr.sh" "$D" $W/$n.json $W/pnr_$n | grep SUMMARY
		grep -E "ICESTORM_LC:" $W/pnr_$n/s1.log
	done
done
echo DONE
