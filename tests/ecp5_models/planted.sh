#!/usr/bin/env bash
# planted.sh <build root> <work dir> [jobs] [design regex]   (WSL) planted errors in the bitstreams of the benchmark designs: <build root>/<design>
# is a build.sh result that formal_ecp5.sh has run on. Each error (scripts/mutate_ecp5.py) goes through the functional check and the formal
# check; both should fail. Prints: design kind | what was changed | check | formal. PRUNE=1: each error's work files go once its line is printed. <work dir>/jobs, if present, overrides [jobs] during the run.
set -uo pipefail
prlimit --core=1 --pid $$	# no crash dumps: ecppack aborts on a broken configuration, and "ulimit -c 0" does not stop the WSL crash handler
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../.."
source "$ROOT/scripts/env.sh"
B="$(realpath "$1")"; W="$(realpath -m "$2")"; JOBS="${3:-6}"; RE="${4:-.}"; mkdir -p "$W"
one() {
	local d=$1 m=$2 C="$W/$1/${2/:/_}" O="$B/$1" D="$ROOT/designs/$1"
	rm -rf "$C"; mkdir -p "$C"
	python3 "$ROOT/scripts/mutate_ecp5.py" "$O/design.config" "$C/design.config" "$m" > "$C/note" 2>&1 || { echo "$d $m | no such cell: $(tail -1 "$C/note")"; return; }
	"$ECPPACK" "$C/design.config" "$C/design.bit" 2> "$C/pack.log" || { echo "$d $m | does not pack, rc $?: $(tail -1 "$C/pack.log" | cut -c1-120)"; rm -rf "$C"; return; }
	local chk eq vi entry s
	chk=$(bash "$ROOT/scripts/check.sh" "$D" "$C/design.bit" "$C/chk" 2>&1 | tail -1)
	read -r vi entry _ s _ < "$O/best.txt"
	eq=$(bash "$ROOT/scripts/equiv_ecp5.sh" "$D" "$(cat "$O/$vi/synth.txt")" "$O/formal/s$s.json" "$C/design.bit" "$C/eq" 2>&1 | tail -1)
	echo "$d $m | $(tail -1 "$C/note") | ${chk:0:90} | ${eq:0:220}"
	[ "${PRUNE:-0}" = 1 ] && rm -rf "$C"
}
while read -r d kinds; do
	case "$d" in ""|\#*) continue ;; esac
	[[ "$d" =~ $RE ]] || continue
	for m in $kinds; do
		[ -f "$W/jobs" ] && JOBS=$(cat "$W/jobs")
		while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n; done
		one "$d" "$m" &
	done
done <<'EOL'
crc8_ecp5 lut lut:40 lutbit lutbit:40 pin pin:20 ffclk ffclk2 ffset ffset:30 ffsd
acc8_ecp5 lutbit:100 pin:40 ffclk ffset:10 ffsd:10
uart_ecp5 ebrpin ebrpin:5 ebrinit ebrwm ebrw ebrclk ebrce ebrrm ebrrst ebrcs fflsr ffsr ffce lutbit pin
fir_ecp5 dsppin dsppin:9 dsptie dsptie:3 dspa dsppipe dspout lutbit ffclk
rv32i_ecp5 raminit ramwck ramrad ramwad ramwd ebrinit ebrpin ebrpin:7 ebrw lutbit pin ffclk
rv32is_ecp5 raminit ramwck ramrad ramwad ramwd ebrinit ebrpin ebrpin:7 ebrw lutbit pin ffclk
EOL
wait
