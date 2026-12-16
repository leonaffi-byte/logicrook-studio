# nextpnr option sweep (WSL, detached): DESIGN, NETLIST (json name in /root/gap/<design>), SWEEP (file: name|options per line), LOG
exec > ${LOG:-/root/sweep.log} 2>&1
P="$(cd "$(dirname "$0")/.." && pwd)"; S="$P/scripts"; D="$P/designs/$DESIGN"; W=/root/gap/$DESIGN
while IFS='|' read -r name opts; do
	[ -z "$name" ] && continue
	r=$(bash "$S/pnr.sh" "$D" $W/$NETLIST.json $W/sw_${NETLIST}_$name "1 2 3 4 5 6 7 8" -- $opts | grep SUMMARY)
	echo "$DESIGN $NETLIST $name [$opts] $r"
done < "$SWEEP"
echo DONE
