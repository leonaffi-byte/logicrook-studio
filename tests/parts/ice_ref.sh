#!/usr/bin/env bash
# ice_ref.sh <design name> [work dir]   (Git Bash, valid iCEcube2 licence) iCEcube2 build of a part matrix design with scripts/ice_build.sh, run normally,
# on a copy of the design: nothing appears in designs/<d>/ice. Pins come from designs/<d>/pins.pcf. Kept in designs/<d>/iceref/: bitmap.bin, times.txt,
# source.md5; if iCEcube2 refuses the design, ERROR.txt (first error lines). Logs stay in the work dir; only the bitstream is used.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
d="$1"; D="$ROOT/designs/$d"; W="${2:-${TMP:-/tmp}/part_iceref}/$d"
rm -rf "$W"; mkdir -p "$W" "$D/iceref"; rm -f "$D/iceref/ERROR.txt" "$D/iceref/bitmap.bin"
cp "$D"/part.v "$D"/design.cfg "$D"/pins.pcf "$W"/
fail() { { echo "$1"; grep -hE "^@E|^E[0-9]|[Ee]rror" "$W/ice/build_log.txt" "$W"/ice/impl/*.srr 2> /dev/null | head -12; } | tr -d '\r' | sed "s|$W|.|g" > "$D/iceref/ERROR.txt"; echo "$d: refused: $(sed -n 2p "$D/iceref/ERROR.txt" | cut -c1-160)"; exit 1; }
bash "$ROOT/scripts/ice_build.sh" "$W" > "$W/stdout.log" 2>&1 || fail "iCEcube2 failed"
[ -f "$W/ice/bitmap.bin" ] || fail "no bitstream"
cp "$W/ice/bitmap.bin" "$W/ice/times.txt" "$D/iceref/"
tr -d '\r' < "$D/part.v" | md5sum | cut -d' ' -f1 > "$D/iceref/source.md5"
echo "$d: ok $(stat -c %s "$D/iceref/bitmap.bin") bytes"
[ "${KEEP:-0}" = 1 ] || rm -rf "$W"
