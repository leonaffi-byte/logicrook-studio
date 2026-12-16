#!/usr/bin/env bash
# ice_ref.sh <design name> [work dir]   (Git Bash, valid iCEcube2 licence) iCEcube2 reference build of a hard IP test
# design with scripts/ice_build.sh, on a copy of the design, so that nothing appears in designs/<d>/ice (scripts/suite.sh
# takes every design with ice/bitmap.bin into its geometric mean). Without designs/<d>/pins.pcf iCEcube2 chooses the pins, these become
# pins.pcf and the design is built again with them. Kept in designs/<d>/iceref/: bitmap.bin, times.txt, source.md5; on failure ERROR.txt
# (the first error lines of the log). The logs stay in the work dir (they name licence and host).
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
d="$1"; D="$ROOT/designs/$d"; W="${2:-${TMP:-/tmp}/hip_iceref}/$d"
rm -rf "$W"; mkdir -p "$W" "$D/iceref"; rm -f "$D/iceref/ERROR.txt"
cp "$D"/hip.v "$D"/design.cfg "$W"/; [ -f "$D/pins.pcf" ] && cp "$D/pins.pcf" "$W"/
fail() { { echo "$1"; grep -hE "^@E|^E[0-9]|[Ee]rror" "$W/ice/build_log.txt" "$W"/ice/impl/*.srr 2> /dev/null | head -12; } | tr -d '\r' | sed "s|$W|.|g" > "$D/iceref/ERROR.txt"; echo "$d: FAIL $1"; exit 1; }
bash "$ROOT/scripts/ice_build.sh" "$W" > "$W/stdout.log" 2>&1 || fail "iCEcube2 failed"
[ -f "$W/ice/bitmap.bin" ] || fail "no bitstream"
if [ ! -f "$D/pins.pcf" ]; then
	tr -d '\r' < "$W/pins.pcf" > "$D/pins.pcf"
	bash "$ROOT/scripts/ice_build.sh" "$W" > "$W/stdout.log" 2>&1 || fail "iCEcube2 failed with its own pins"
fi
cp "$W/ice/bitmap.bin" "$W/ice/times.txt" "$D/iceref/"
tr -d '\r' < "$D/hip.v" | md5sum | cut -d' ' -f1 > "$D/iceref/source.md5"	# run_one.sh refuses a reference of an older design
echo "$d: ok"
