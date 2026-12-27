# benchmark suite (WSL, detached): per design and synthesis variant, 8 nextpnr seeds in parallel; iCEcube2 bitstream by icetime
# DESIGNS, VARIANTS ("name|yosys binary|synth.sh variant"), LOG selectable
exec > ${LOG:-/root/suite.log} 2>&1
P="$(cd "$(dirname "$0")/.." && pwd)"; S="$P/scripts"; source "$S/env.sh"
for d in ${DESIGNS:-multi_rv2 rv1_hx8k rv1_up5k}; do
	D="$P/designs/$d"; W=/root/gap/$d; mkdir -p $W; read_design_cfg "$D" DEVICE || continue
	iceunpack "$D/ice/bitmap.bin" $W/vendor.asc 2>/dev/null
	echo "== $d iCEcube2 icetime=$(it_mhz $DEVICE $W/vendor.asc)"
	while IFS='|' read -r n yb v; do
		[ -z "$n" ] && continue
		a=$(now); YOSYS=$yb bash "$S/synth.sh" "$D" $W/$n.json $v || { echo "$d $n SYNTH FAIL"; continue; }
		st=$(dt $(now) $a)
		r=$(bash "$S/pnr.sh" "$D" $W/$n.json $W/pnr_$n | grep SUMMARY)
		echo "$d $n synth=${st}s $r $(grep -E 'ICESTORM_LC:' $W/pnr_$n/s1.log | awk '{print $2, $3}')"
	done <<< "${VARIANTS:-y33|yosys|yosys
y70|/opt/yosys-new/bin/yosys|yosys
y70dff|/opt/yosys-new/bin/yosys|dff}"
done
echo DONE
