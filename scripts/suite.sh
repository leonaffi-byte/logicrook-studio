#!/usr/bin/env bash
# suite.sh <tag> [design ...]   (WSL) the open flow on every benchmark (default: the 19 iCE40 benchmarks below), the functional
# and formal check on each kept bitstream, and results/scoreboard_<tag>.md. A local reference build in designs/<d>/ice/ (bitmap.bin
# or icetime.txt, times.txt; not in the repository) adds its fmax, build time and the ratio; without one those columns stay empty.
# Env as build.sh: PORTFOLIO, SEED0 (0: seeds 1-4, 4: seeds 5-8), SEEDS/SYNTH/YOSYS (PORTFOLIO=""), NEXTPNR, PNR_OPTS.
# Work files in /root/suite/<tag>.
set -uo pipefail
source "$(dirname "$0")/env.sh"
export SYN_CACHE=""	# the suite measures synthesis time: no cache
TAG="$1"; shift
if [ $# = 0 ]; then set -- acc12_hx1k acc2_lp384 acc2s_ul640 acc8_hx1k acc8_lp4k acc8s_u4k crc8_hx1k crc8_u2k fir_up5k multi_rv2 	rv1_hx8k rv1_up5k rv32i_hx4k rv32i_lp8k uart_lp1k uart_u1k uart_ul1k uart_up3k vox_ul1k; fi
O=/root/suite/$TAG; mkdir -p "$O"
R="$ROOT/results/scoreboard_$TAG.md"
{
	echo "# Scoreboard $TAG ($(date -u +%Y-%m-%d\ %H:%M) UTC)"
	echo
	echo "Open flow: portfolio '${PORTFOLIO-default of build.sh}', seeds from $(( ${SEED0:-0} + 1 )) in parallel, best kept; NEXTPNR=${NEXTPNR}; PNR_OPTS='${PNR_OPTS:-}'."
	echo "fmax by icetime -m on both bitstreams. Times in seconds (wall)."
	echo
	echo "| design | device | logic cells | reference MHz | open best | open median | ratio | open s | reference s | check | formal |"
	echo "|---|---|---|---|---|---|---|---|---|---|---|"
} > "$R.tmp"
for d in "$@"; do
	[ -n "${SUITE_GATE:-}" ] && bash "$SUITE_GATE" "${SUITE_GATE_MB:-3000}"	# wait for free memory before each design
	D="$ROOT/designs/$d"; W="$O/$d"; rm -rf "$W"; mkdir -p "$W"
	( CHECK=""; read_design_cfg "$D" DEVICE || exit 2
	  # optional local reference build: fmax of its bitstream (cached), time from its build
	  if [ ! -s "$D/ice/icetime.txt" ] && [ -s "$D/ice/bitmap.bin" ]; then
		"$ICEPACK" -u "$D/ice/bitmap.bin" "$W/ice.asc" && it_mhz $DEVICE "$W/ice.asc" > "$D/ice/icetime.txt"
	  fi
	  im=$(cat "$D/ice/icetime.txt" 2> /dev/null); it=$(awk '{s += $2} END {if (NR) printf "%.0f", s}' "$D/ice/times.txt" 2> /dev/null)
	  bash "$ROOT/scripts/build.sh" "$D" "$W" > "$W/build.txt" 2>&1
	  if [ -f "$W/best.txt" ]; then
		best=$(sed 's/.*icetime=\([0-9.]*\).*/\1/' "$W/best.txt")
		med=$(sed -n 's/.*median=\([0-9.]*\).*/\1/p' "$W/summary.txt")
		ot=$(sed -n 's/^total \([0-9.]*\)s/\1/p' "$W/times.txt")
		lc=$(grep -m1 "ICESTORM_LC:" "$W/best.log" | awk '{print $3 $4, $5}')
		if [ "${CHECK:-}" = skip ]; then chk="CHECK SKIPPED (design.cfg)"; c="n/a"
		else chk=$(bash "$ROOT/scripts/check.sh" "$D" "$W/design.asc" "$W/check" 2>&1 | tail -1)
			case "$chk" in "CHECK PASS"*) c=pass ;; *) c="**FAIL**" ;; esac
		fi
		eq=$(bash "$ROOT/scripts/formal.sh" "$D" "$W" 2>&1 | tail -1)
		case "$eq" in "EQUIV PASS"*) f=pass ;; *) f="**FAIL**" ;; esac
		ratio=$([ -n "$im" ] && awk -v a=$best -v b=$im 'BEGIN{printf "%.3f", a/b}')
		echo "| $d | $DEVICE | $lc | $im | $best | $med | $ratio | $ot | $it | $c | $f |"
		echo "$chk" > "$W/check.txt"; echo "$eq" > "$W/formal.txt"
	  else
		echo "| $d | $DEVICE | | $im | FAILED | | | | $it | | |"
	  fi
	) >> "$R.tmp"
	tail -1 "$R.tmp"
done
awk -F'|' '$8 ~ /[0-9]/ {s += log($8 + 0); n++; if ($8 + 0 < m || m == "") m = $8 + 0}
	END {if (n) printf "\nGeometric mean of the ratios: **%.3f** (%d designs, lowest %.3f).\n", exp(s / n), n, m}' "$R.tmp" >> "$R.tmp"
mv "$R.tmp" "$R"; tail -2 "$R"
