#!/usr/bin/env bash
# tristate.sh <work dir> [check script]   (WSL) do the ECP5 checks see a tristate pad? tristate.v is built as it is and with a planted error, with and without read-back; each
# bitstream goes through scripts/check.sh (or the script given) and scripts/equiv_ecp5.sh against its correct design. Prints: variant | check | exit code | formal | exit code.
# A PASS on a planted error is a blind spot; the same failure on the correct design and on the error says nothing about the error.
set -uo pipefail
prlimit --core=1 --pid $$	# no crash dumps: "ulimit -c 0" does not stop the WSL crash handler
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../.."
source "$ROOT/scripts/env.sh"
W="$(realpath -m "${1:?work dir}")"; CHECK="$(realpath "${2:-$ROOT/scripts/check.sh}")"; rm -rf "$W"; mkdir -p "$W"
IODB="${IODB:-/root/lattice/prjtrellis/database/ECP5/LFE5U-25F/iodb.json}"
for v in good BADOE BADRB NORB NORB+BADOE; do
	D="$W/$v/d"; mkdir -p "$D"
	cp "$HERE/tristate.v" "$D/"
	: > "$D/params.vh"
	for m in ${v//+/ }; do [ $m = good ] || echo "\`define $m 1" >> "$D/params.vh"; done
	printf 'TOP=top\nFREQ=25\nSRCS="params.vh tristate.v"\nCLK=clk\nFAMILY=ecp5\nDEVICE=25k\nPACKAGE=CABGA256\nSPEED=6\nCHECK_RST=1\n' > "$D/design.cfg"
	( cd "$D" && yosys -q -p "read_verilog params.vh tristate.v; hierarchy -top top; proc; write_json ports.json" > /dev/null 2>&1 &&
		python3 "$ROOT/scripts/ecp5_pins.py" ports.json top "$IODB" CABGA256 clk > pins.lpf; rm -f ports.json )
	SEEDN=1 SYN_CACHE="" timeout -k 5 600 bash "$ROOT/scripts/build.sh" "$D" "$W/$v/b" > "$W/$v/build.log" 2>&1 || { echo "$v | build failed: $(tail -1 "$W/$v/build.log" | cut -c1-120)"; continue; }
	bash "$ROOT/scripts/formal_ecp5.sh" "$D" "$W/$v/b" > "$W/$v/self.txt" 2>&1
done
for pair in good:good BADOE:good BADRB:good NORB:NORB NORB+BADOE:NORB; do
	v=${pair%:*}; G="$W/${pair#*:}"; B="$W/$v/b"; [ -f "$B/design.bit" ] || continue
	read -r vi _ < "$G/b/best.txt"; SYN="$(cat "$G/b/$vi/synth.txt")"
	read -r _ _ _ s _ < "$B/best.txt"
	c=$(bash "$CHECK" "$G/d" "$B/design.bit" "$W/$v/chk" 2>&1); crc=$?
	e=$(bash "$ROOT/scripts/equiv_ecp5.sh" "$G/d" "$SYN" "$B/formal/s$s.json" "$B/design.bit" "$W/$v/eq" 2>&1); erc=$?
	echo "$v | $(echo "$c" | tail -1 | cut -c1-170) | $crc | $(echo "$e" | tail -1 | cut -c1-200) | $erc"
done
