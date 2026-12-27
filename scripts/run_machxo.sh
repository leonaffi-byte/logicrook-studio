#!/usr/bin/env bash
# run_machxo.sh <tag> <design ...>   (WSL) open flow on FAMILY=machxo2 and FAMILY=nexus designs, the functional check on the
# kept bitstream where there is one (check_machxo.sh; Nexus has none yet), one line per design in results/<tag>.txt:
# device, LUT and EBR use from nextpnr's log, fmax (nextpnr's own), seeds, check. Work files in /root/par/machxo-nexus/run/<tag>.
# Env as build.sh; NOCHECK=1 skips the check. Times are not printed: they are invalid while other jobs share the host.
set -uo pipefail
ulimit -c 0
source "$(dirname "$0")/env.sh"
TAG="$1"; shift
O=/root/par/machxo-nexus/run/$TAG; mkdir -p "$O"
R="$ROOT/results/$TAG.txt"
for d in "$@"; do
	D="$ROOT/designs/$d"; W="$O/$d"; rm -rf "$W"; mkdir -p "$W"
	( FAMILY=ice40; read_design_cfg "$D" DEVICE || exit 2; export FAMILY
	  /usr/bin/time -f "%e s %M kB" bash "$ROOT/scripts/build.sh" "$D" "$W" > "$W/build.txt" 2>&1; rc=$?
	  use=$(grep -E "^Info:\s+(TRELLIS_COMB|OXIDE_COMB|DP8KC|OXIDE_EBR|DP16K_MODE|MULT18_CORE|PREADD9_CORE):" "$W/best.log" 2>/dev/null | head -4 | sed -E 's/Info:\s+//; s/:\s+/:/; s/\/\s+/\//; s/\s+([0-9]+%)/,\1/' | tr '\n' ' ')
	  fm=$(cat "$W/summary.txt" 2>/dev/null)
	  if [ $rc != 0 ]; then echo "$d $DEVICE BUILD FAILED: $(grep -hE 'ERROR|error:' "$W"/syn*/*.log "$W"/v0/seeds/*.log "$W/build.txt" 2>/dev/null | head -1 | cut -c1-200)"
	  else
		ck="not run"
		if [ "$FAMILY" = machxo2 ] && [ -z "${NOCHECK:-}" ]; then ck=$(bash "$ROOT/scripts/check_machxo.sh" "$D" "$W/design.bit" "$W/check" 2> /dev/null | tail -1); fi
		echo "$d $DEVICE $use| $fm | $ck"
	  fi
	  # disk: only what the planted-error runs and a re-check need (KEEP=1 keeps everything)
	  [ -n "${KEEP:-}" ] || rm -rf "$W"/v[0-9]* "$W"/syn[0-9]* "$W/check" ) | tee -a "$R.tmp"
done
mv "$R.tmp" "$R"
