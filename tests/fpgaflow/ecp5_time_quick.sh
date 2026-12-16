#!/usr/bin/env bash
# ecp5_time_quick.sh <work dir>   the part of tests/ecp5_time/run.sh that needs no build: tools/ecp5_time.py on the routed design kept in tiny.config, whose path was
# added up by hand from the database (636.54 MHz, see that file's header), and on the same design with the capturing flip-flop's clock inverted, which must give half
# a period (318.27 MHz). The second is the planted change: a timer that does not read the bitstream cannot pass both.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; H="$ROOT/tests/ecp5_time"; source "$ROOT/scripts/env.sh"
W="$(realpath -m "${1:?work dir}")"; mkdir -p "$W"; cd "$W"
TM=(python3 "$ROOT/tools/ecp5_time.py")
"$ECPPACK" "$H/tiny.config" tiny.bit 2> /dev/null || { echo "FAIL ecppack"; exit 1; }
a=$("${TM[@]}" --mhz --config "$H/tiny.config" tiny.bit 2> tiny.err)
[ "$a" = 636.54 ] || { echo "FAIL tiny: $a MHz, expected 636.54: $(tail -1 tiny.err)"; exit 1; }
sed -e '/^\.tile R14C58:PLC2/,/^$/{s/^arc: MUXCLK0 CLK0/arc: MUXCLK0 CLK1/;s/^arc: CLK0 S1_V02N0701/arc: CLK0 S1_V02N0701\narc: CLK1 S1_V02N0701/;s/^enum: SLICEA.MODE LOGIC/enum: CLK1.CLKMUX INV\nenum: SLICEA.MODE LOGIC/}' \
	"$H/tiny.config" > inv.config
"$ECPPACK" inv.config inv.bit 2> /dev/null || { echo "FAIL ecppack, inverted clock"; exit 1; }
b=$("${TM[@]}" --mhz --config inv.config inv.bit 2> inv.err)
[ "$b" = 318.27 ] || { echo "FAIL inverted capture clock: $b MHz, expected 318.27: $(tail -1 inv.err)"; exit 1; }
echo "ecp5 timer: $a MHz by hand, $b MHz with the capture clock inverted"
