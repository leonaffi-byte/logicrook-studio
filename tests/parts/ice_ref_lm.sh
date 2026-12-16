#!/usr/bin/env bash
# ice_ref_lm.sh <design name> [work dir]   (Git Bash, valid iCEcube2 licence) iCEcube2 build of an LM feature design (gen_lm.py), run normally, on a copy of the design. Without
# pins.pcf iCEcube2 chooses the pins, these become pins.pcf and the design is built again with them. Kept in designs/<d>/iceref/: bitmap.bin, source.md5; on refusal ERROR.txt.
# Logs stay in the work dir; only the bitstream and the error lines are used.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
d="$1"; D="$ROOT/designs/$d"; W="${2:-${TMP:-/tmp}/part_iceref}/$d"
rm -rf "$W"; mkdir -p "$W" "$D/iceref"; rm -f "$D/iceref/ERROR.txt" "$D/iceref/bitmap.bin"
cp "$D"/*.v "$D"/design.cfg "$W"/; [ -f "$D/pins.pcf" ] && cp "$D/pins.pcf" "$W"/
fail() { { echo "$1"; grep -hE "^@E|^E[0-9]|[Ee]rror" "$W/ice/build_log.txt" "$W"/ice/impl/*.srr 2> /dev/null | head -12; } | tr -d '\r' | sed "s|$W|.|g" > "$D/iceref/ERROR.txt"; echo "$d: refused: $(sed -n 2,3p "$D/iceref/ERROR.txt" | tr '\n' ' ' | cut -c1-200)"; exit 1; }
bash "$ROOT/scripts/ice_build.sh" "$W" > "$W/stdout.log" 2>&1 || fail "iCEcube2 failed"
[ -f "$W/ice/bitmap.bin" ] || fail "no bitstream"
if [ ! -f "$D/pins.pcf" ]; then
	tr -d '\r' < "$W/pins.pcf" > "$D/pins.pcf"
	bash "$ROOT/scripts/ice_build.sh" "$W" > "$W/stdout.log" 2>&1 || fail "iCEcube2 failed with its own pins"
fi
cp "$W/ice/bitmap.bin" "$W/ice/times.txt" "$D/iceref/"
cat "$D"/*.v | tr -d '\r' | md5sum | cut -d' ' -f1 > "$D/iceref/source.md5"
echo "$d: ok $(stat -c %s "$D/iceref/bitmap.bin") bytes"
