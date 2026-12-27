#!/usr/bin/env bash
# run_one.sh <design name> [work dir]   (WSL) one hard IP test design: open flow build (scripts/build.sh, SEEDN seeds, default 8), fmax of it and of
# the iCEcube2 reference (designs/<d>/iceref, icetime on both), functional check of both bitstreams against the RTL (scripts/check.sh, same
# stand-ins for the hard IP) and their simulation logs compared (HIP lines: cells without outputs), formal check of the open bitstream
# (equiv.sh), comparison of the IP's configuration bits (ipcmp.py). One line "<d> | ..." on stdout. The work dir keeps result.txt and ipcmp.txt; with
# KEEP=1 all of it (to look into one design): a run of all designs would otherwise take several GB.
set -uo pipefail
prlimit --core=1 --pid $$ 2> /dev/null	# ulimit -c 0 does not stop core dumps in WSL
[ -z "${MEMGATE:-}" ] || bash "$MEMGATE" "${MEMGATE_MB:-1000}"	# waits for free memory before this design
H="$(cd "$(dirname "$0")" && pwd)"
source "$H/../../scripts/env.sh"
export SYN_CACHE=""
d="$1"; D="$ROOT/designs/$d"; W="${2:-/root/par/ice40-hardip/run}/$d"
rm -rf "$W"; mkdir -p "$W"
TB=""; read_design_cfg "$D" DEVICE PACKAGE FREQ || exit 2
loglines() { grep '^HIP' "$1" 2> /dev/null | sort; }
open=FAIL; ofm=-; ofn=-; ochk=-; oform=-; icm=-; ichk=-; cmpr=-; logs=-
if SEEDN="${SEEDN:-8}" bash "$ROOT/scripts/build.sh" "$D" "$W/open" > "$W/build.txt" 2>&1; then
	open=ok; ofn=$(sed -n 's/.*nextpnr=\([^ ]*\).*/\1/p' "$W/open/best.txt"); ofm=$(sed -n 's/.*icetime=\([^ ]*\).*/\1/p' "$W/open/best.txt")
	ochk=$(bash "$ROOT/scripts/check.sh" "$D" "$W/open/design.asc" "$W/check_open" 2>&1 | tail -1)
	# the formal check: the kept run again with --write (scripts/formal.sh with this directory's equiv.sh)
	read -r vi entry _ s _ < "$W/open/best.txt"; IFS=':' read -r y v se pe n <<< "$entry"
	G=$(cat "$W/open/$vi/synth.txt"); F="$W/open/formal"; mkdir -p "$F"
	IFS=',' read -ra PO <<< "$pe"
	"$NEXTPNR" --$DEVICE --package $PACKAGE --pcf "$D/pins.pcf" --json "$G" --asc "$F/s$s.asc" --write "$F/s$s.json" --seed $s --freq $FREQ --timing-allow-fail \
		${PNR_OPTS:-} "${PO[@]}" --log "$F/s$s.log" > /dev/null 2>&1
	if ! cmp -s "$F/s$s.asc" "$W/open/design.asc"; then oform="EQUIV FAIL: repeated run gave a different bitstream"
	else oform=$(timeout "${FORMAL_TIMEOUT:-600}" bash "$H/equiv.sh" "$D" "$G" "$F/s$s.json" "$W/open/design.asc" "$F/equiv" 2>&1 | tail -1); [ -n "$oform" ] || oform="EQUIV FAIL: timeout"; fi
else
	open="FAIL: $(grep -hE 'ERROR|rror:' "$W"/open/v0/seeds/s1.log "$W/build.txt" 2> /dev/null | head -1 | cut -c1-200)"
fi
if [ -f "$D/iceref/bitmap.bin" ] && [ "$(tr -d '\r' < "$D/hip.v" | md5sum | cut -d' ' -f1)" != "$(cat "$D/iceref/source.md5" 2> /dev/null)" ]; then
	icm="STALE reference: built from another hip.v"
elif [ -f "$D/iceref/bitmap.bin" ]; then
	"$ICEPACK" -u "$D/iceref/bitmap.bin" "$W/ice.asc"
	icm=$(it_mhz $DEVICE "$W/ice.asc"); [ -n "$icm" ] && echo "$icm" > "$D/iceref/icetime.txt"
	ichk=$(bash "$ROOT/scripts/check.sh" "$D" "$W/ice.asc" "$W/check_ice" 2>&1 | tail -1)
	if [ -f "$W/check_open/gate/sim.log" ]; then
		logs=same
		for s in check_open check_ice; do [ "$(loglines "$W/$s/rtl/sim.log")" = "$(loglines "$W/$s/gate/sim.log")" ] || logs="DIFF $s"; done
		[ -z "$(loglines "$W/check_ice/rtl/sim.log")" ] && [ "$logs" = same ] && logs=none
	fi
	# a package IceStorm has no table for (lib/ice40/extra_packages.txt): the wrapper that adds those tables
	IPCMP="$H/ipcmp.py"; case "$DEVICE" in u1k|u2k|u4k) dd=u4k ;; up3k|up5k) dd=5k ;; *) dd=$DEVICE ;; esac
	grep -q "^$dd $(vlog_pkg) " "$ROOT/lib/ice40/extra_packages.txt" 2> /dev/null && IPCMP="$ROOT/tests/parts/ipcmp_x.py"
	[ -f "$W/open/design.asc" ] && { PYTHONPATH="${ICEBOX_PY:-/opt/ice40ul/bin}" python3 "$IPCMP" "$W/ice.asc" "$W/open/design.asc" "$(vlog_pkg)" > "$W/ipcmp.txt" 2>&1; cmpr=$(tail -1 "$W/ipcmp.txt" | cut -c1-120); }
elif [ -f "$D/iceref/ERROR.txt" ]; then icm="refused: $(grep -m1 -E 'rror' "$D/iceref/ERROR.txt" | cut -c1-120)"; fi
short() { case "$1" in *PASS*) echo pass ;; -) echo - ;; *) echo "FAIL ${1:0:160}" ;; esac; }
echo "$d | $DEVICE | open: $open | fmax open ${ofm:-NA} (nextpnr $ofn) ice ${icm:-NA} | check open $(short "$ochk") ice $(short "$ichk") | logs $logs | formal $(short "$oform") | bits $cmpr" | tee "$W/result.txt"
[ "${KEEP:-0}" = 1 ] || find "$W" -mindepth 1 -maxdepth 1 ! -name result.txt ! -name ipcmp.txt -exec rm -rf {} +
