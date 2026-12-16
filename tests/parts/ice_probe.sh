#!/usr/bin/env bash
# ice_probe.sh   (Git Bash, valid iCEcube2 licence) does iCEcube2 accept a part and package name? A small design, pins left to the tool, built normally; only "accepted" or the first
# error line is kept (<stdout>). The bitstream and the tool's pin choice are thrown away: nothing here is used to learn a pin table.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
W="${TMP:-/tmp}/part_probe"
while read -r part pkg dev lib tech; do
	[ -n "$part" ] || continue
	d="$W/${part}_$pkg"; rm -rf "$d"; mkdir -p "$d"
	cat > "$d/t.v" <<'V'
module t (input clk, input a, output reg q);
	always @(posedge clk) q <= a;
endmodule
V
	cat > "$d/design.cfg" <<C
TOP=t
SRCS="t.v"
CLK=clk
FREQ=12
ICE_DEV=$dev.dev
ICE_LIB=$lib.lib
ICE_PART=$part
ICE_PKG=$pkg
ICE_TECH=$tech
C
	if bash "$ROOT/scripts/ice_build.sh" "$d" > "$d/stdout.log" 2>&1 && [ -f "$d/ice/bitmap.bin" ]; then r="accepted"
	else r="refused: $(grep -hE '^@E|^E[0-9]|[Ee]rror' "$d/ice/build_log.txt" "$d"/ice/impl/*.srr 2> /dev/null | grep -v '^@END' | head -1 | tr -d '\r' | cut -c1-140)"; fi
	echo "$part $pkg ($dev): $r"
	rm -rf "$d"
done
