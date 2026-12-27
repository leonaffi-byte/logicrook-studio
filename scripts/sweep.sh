#!/usr/bin/env bash
# sweep.sh <out dir> <design> [seeds]   (WSL) per-seed results of every (synthesis, nextpnr mode) pair, for choosing
#   the portfolio (scripts/portfolio3.py). SYN (default below): name=yosys:variant:ADDSUB1 entries separated by ";",
#   PNR: name=ARG,ARG entries separated by ";" (nextpnr options --opt / --opt=value, or VAR=VAL environment).
#   Seeds run in parallel per pair.
#   Output: <out>/<design>/<syn>/design.json, <out>/<design>/<syn>_<pnr>/seeds.txt (+ s<seed>.asc/.log), check.txt
#   (functional check of the fastest bitstream of the pair).
set -uo pipefail
source "$(dirname "$0")/env.sh"
OUT="$1"; d="$2"; SEEDS="${3:-1 2 3 4 5 6 7 8}"
SYN="${SYN:-y033=yosys:yosys:1;y033abc9=yosys:abc9:1;y033dff=yosys:dff:1;y070dff=/opt/yosys-new/bin/yosys:dff:1}"
PNR="${PNR:-nc=;c6=--lut-cascade,--lut-cascade-crit=0.6}"
D="$ROOT/designs/$d"; CHECK=""; read_design_cfg "$D" || exit 2
W="$OUT/$d"; mkdir -p "$W"
IFS=';' read -ra SS <<< "$SYN"; IFS=';' read -ra PP <<< "$PNR"
for s in "${SS[@]}"; do
	n=${s%%=*}; e=${s#*=}; IFS=':' read -r y v a <<< "$e"; mkdir -p "$W/$n"
	ADDSUB1=$a YOSYS=$y bash "$ROOT/scripts/synth.sh" "$D" "$W/$n/design.json" "$v" &
done
wait
for s in "${SS[@]}"; do n=${s%%=*}
	for p in "${PP[@]}"; do m=${p%%=*}; e=${p#*=}
		( IFS=',' read -ra EV <<< "$e"; PO=()
		  for x in "${EV[@]}"; do case "$x" in --*) PO+=("$x") ;; *) export "$x" ;; esac; done
		  bash "$ROOT/scripts/pnr.sh" "$D" "$W/$n/design.json" "$W/${n}_$m" "$SEEDS" -- "${PO[@]}" > /dev/null
		  b=$(grep 'rc=0' "$W/${n}_$m/seeds.txt" | grep -v 'icetime=NA' | sort -t= -k4 -g | tail -1 | awk '{print $2}')
		  if [ "$CHECK" = skip ] || [ -z "$b" ]; then echo "n/a" > "$W/${n}_$m/check.txt"
		  else bash "$ROOT/scripts/check.sh" "$D" "$W/${n}_$m/s$b.asc" "$W/${n}_$m/chk" 2>&1 | tail -1 > "$W/${n}_$m/check.txt"; fi )
	done
done
