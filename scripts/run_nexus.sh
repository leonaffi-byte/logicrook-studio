#!/usr/bin/env bash
# run_nexus.sh <tag> <design ...>   (WSL) open flow on FAMILY=nexus designs, the functional check (check_nexus.sh) on the kept bitstream, one line per design in
# results/<tag>.txt: device, nextpnr's fmax over the seeds, check. Work files in /root/par/nexus/run/<tag>. Env as build.sh; JOBS parallel designs (default 3), MB the
# memory asked of the gate for each (default 1500; the gate is memgate.sh, set MEMGATE to it). NOCHECK=1 skips the check. KEEP=1 keeps seeds and the check's files.
set -uo pipefail
prlimit --core=1 --pid $$
source "$(dirname "$0")/env.sh"
TAG="$1"; shift
O=/root/par/nexus/run/$TAG; mkdir -p "$O"
R="$ROOT/results/$TAG.txt"
JOBS="${JOBS:-3}"; MB="${MB:-1500}"
export NEXUS_CACHE="${NEXUS_CACHE:-/root/par/nexus/cache}"
one() {
	local d="$1" D="$ROOT/designs/$1" W="$O/$1"
	rm -rf "$W"; mkdir -p "$W"
	[ -z "${MEMGATE:-}" ] || bash "$MEMGATE" "$MB" > /dev/null
	( FAMILY=ice40; read_design_cfg "$D" DEVICE || exit 2; export FAMILY
	  bash "$ROOT/scripts/build.sh" "$D" "$W" > "$W/build.txt" 2>&1; rc=$?
	  if [ $rc != 0 ]; then echo "$d $DEVICE BUILD FAILED: $(grep -hE 'ERROR|error:' "$W"/syn*/*.log "$W"/v0/seeds/*.log "$W/build.txt" 2> /dev/null | head -1 | cut -c1-200)"; exit; fi
	  ck="not run"
	  [ -n "${NOCHECK:-}" ] || ck=$(bash "$ROOT/scripts/check_nexus.sh" "$D" "$W/design.bit" "$W/check" 2> /dev/null | tail -1 | cut -c1-200)
	  echo "$d $DEVICE | $(cat "$W/summary.txt" 2> /dev/null) | $ck"
	  # disk: what the planted-error runs and the formal check need
	  if [ -z "${KEEP:-}" ]; then rm -rf "$W/check"; find "$W/v0/seeds" -type f ! -name '*.fasm' ! -name '*.log' -delete 2> /dev/null; fi )
}
running=0
for d in "$@"; do
	one "$d" >> "$R.tmp" &
	running=$((running + 1))
	if [ "$running" -ge "$JOBS" ]; then wait -n; running=$((running - 1)); fi
done
wait
sort "$R.tmp" > "$R"; rm -f "$R.tmp"
cat "$R"
