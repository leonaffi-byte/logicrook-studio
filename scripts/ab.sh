#!/usr/bin/env bash
# ab.sh <tag> [nextpnr options ...]   (WSL) A/B of a nextpnr change on the suite with the synthesis held fixed: the
# netlists of the final suite (/root/suite/final_s1-4/<design>/syn0), seeds 1-8 in parallel with the default flow's
# options plus the given ones (NEXTPNR selects the binary), best of seeds 1-4 and of 5-8 vs iCEcube2, functional check
# of both kept bitstreams. Output: results/ab_<tag>.txt (one line per design, geometric means at the end).
# AB_SYN: another directory of netlists (<AB_SYN>/<design>/syn0/design.json) instead of the final suite's.
# Note (2026-10-30): the default flow now also runs --carry-absorb-multi --lut-ff-copy; AB_BASE sets the base.
set -uo pipefail
source "$(dirname "$0")/env.sh"
TAG="$1"; shift
BASE="${AB_BASE:---lut-cascade --lut-cascade-crit=0.6 --router1-visit-factor=1.2 --router1-ripup-penalty=4}"
O=/root/ab/$TAG; mkdir -p "$O"; R="$ROOT/results/ab_$TAG.txt"
echo "# ab $TAG: NEXTPNR=$NEXTPNR, netlists ${AB_SYN:-/root/suite/final_s1-4}, options: $BASE $*" > "$R"
for d in ${DESIGNS:-$(cd "$ROOT/designs" && for x in */; do [ -f "$x/ice/icetime.txt" ] && echo "${x%/}"; done)}; do
	D="$ROOT/designs/$d"; J=${AB_SYN:-/root/suite/final_s1-4}/$d/syn0/design.json
	bash "$ROOT/scripts/pnr.sh" "$D" "$J" "$O/$d" "1 2 3 4 5 6 7 8" -- $BASE "$@" > /dev/null
	im=$(cat "$D/ice/icetime.txt"); line="$d"; info=""
	for h in "1 2 3 4" "5 6 7 8"; do
		b=$(for s in $h; do grep "^seed $s " "$O/$d/seeds.txt"; done | grep rc=0 | grep -v icetime=NA |
			awk '{split($6, q, "="); print q[2], $2}' | sort -g | tail -1)
		mhz=${b% *}; s=${b#* }
		c=$( [ -n "$s" ] && bash "$ROOT/scripts/check.sh" "$D" "$O/$d/s$s.asc" "$O/$d/chk$s" 2>&1 | tail -1 | cut -d' ' -f1-2)
		line="$line $(awk -v a=${mhz:-0} -v b=$im 'BEGIN{printf "%.3f", a/b}')"; info="$info ${mhz:-FAIL} MHz s$s $c;"
	done
	echo "$line |$info" | tee -a "$R"
done
awk '/^[a-z]/ && $2 > 0 && $3 > 0 {a += log($2); b += log($3); n++} END {printf "geomean %.3f / %.3f (%d designs)\n", exp(a/n), exp(b/n), n}' "$R" | tee -a "$R"
