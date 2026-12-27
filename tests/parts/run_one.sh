#!/usr/bin/env bash
# run_one.sh <design name> [work dir]   (WSL) one part matrix design: open flow build (scripts/build.sh, SEEDN seeds, default 2), scripts/check.sh and
# scripts/formal.sh, then planted faults: a LUT inverted in the bitstream (check and formal must fail), two input pins and two output pins swapped in
# the pin table given to the check (must fail), and with an iCEcube2 reference (designs/<d>/iceref/bitmap.bin) the IO configuration compared with
# tests/hardip/ipcmp.py, which covers every used and unused pad's pin type, IE and REN bits. One line "<d> | ..." on stdout and in <work>/<d>/result.txt.
# KEEP=1 keeps the work files. Faults and the check of iCEcube2's bitstream cost several check runs: only for designs in tests/parts/faults.txt (one package of every part, FAULTS=1 for any).
set -uo pipefail
prlimit --core=1 --pid $$ > /dev/null 2>&1
H="$(cd "$(dirname "$0")" && pwd)"
source "$H/../../scripts/env.sh"
export SYN_CACHE=""
d="$1"; D="$ROOT/designs/$d"; W="${2:-/root/par/ice40-parts/run}/$d"
rm -rf "$W"; mkdir -p "$W"
read_design_cfg "$D" DEVICE PACKAGE || exit 2
pins=$(wc -l < "$D/pins.pcf")
# a pass that compared almost nothing is no pass (open-drain outputs are 0 or z: about half of their bits count)
short() { case "$1" in *"CHECK PASS"*) k=$(echo "$1" | grep -oE '[0-9.]+ % of output' | cut -d' ' -f1); if awk -v k="${k:-0}" 'BEGIN{exit !(k < 60)}'; then echo "WEAK ${1:0:150}"; else echo pass; fi ;; *PASS*) echo pass ;; "") echo none ;; *) echo "FAIL ${1:0:150}" ;; esac; }
caught() { case "$1" in *PASS*) echo MISSED ;; *FAIL*) echo caught ;; *) echo "ERROR ${1:0:100}" ;; esac; }
build=FAIL; fm=-; chk=-; frm=-; flc=-; flf=-; fpi=-; fpo=-; bits=-
if SEEDN="${SEEDN:-2}" bash "$ROOT/scripts/build.sh" "$D" "$W/open" > "$W/build.txt" 2>&1; then
	build=ok; fm=$(sed -n 's/.*icetime=\([^ ]*\).*/\1/p' "$W/open/best.txt")
	chk=$(bash "$ROOT/scripts/check.sh" "$D" "$W/open/design.asc" "$W/check" 2>&1 | tail -1)
	frm=$(timeout "${FORMAL_TIMEOUT:-600}" bash "$ROOT/scripts/formal.sh" "$D" "$W/open" 2>&1 | tail -1)
	[ -n "$frm" ] || frm="EQUIV FAIL: timeout"
	read -r vi entry _ s _ < "$W/open/best.txt"
	G=$(cat "$W/open/$vi/synth.txt")
	want_faults=${FAULTS:-0}; grep -qx "$d" "$H/faults.txt" 2> /dev/null && want_faults=1
	# fault 1: a LUT inverted in the bitstream
	if [ "$want_faults" = 1 ] && [ -f "$W/check/gate/gate.v" ] && python3 "$ROOT/scripts/mutate.py" "$W/open/design.asc" "$W/lut.asc" "$W/check/gate/gate.v" 0 > "$W/mutate.log" 2>&1; then
		flc=$(caught "$(bash "$ROOT/scripts/check.sh" "$D" "$W/lut.asc" "$W/check_lut" 2>&1 | tail -1)")
		[ -f "$W/open/formal/s$s.json" ] && flf=$(caught "$(timeout "${FORMAL_TIMEOUT:-600}" bash "$ROOT/scripts/equiv.sh" "$D" "$G" "$W/open/formal/s$s.json" "$W/lut.asc" "$W/equiv_lut" 2>&1 | tail -1)")
	fi
	# fault 2: pins swapped in the table the check decompiles with (a wrong pin table seen from the check)
	for k in i o; do
		[ "$want_faults" = 1 ] || continue
		grep -q "^set_io ${k}1 " "$D/pins.pcf" || continue	# feature designs (gen_lm.py) have no such ports: no pin fault
		F="$W/swap_$k"; mkdir -p "$F"; cp "$D"/*.v "$D/design.cfg" "$F/"
		sed -E "s/^set_io ${k}0 /set_io ${k}X /; s/^set_io ${k}1 /set_io ${k}0 /; s/^set_io ${k}X /set_io ${k}1 /" "$D/pins.pcf" > "$F/pins.pcf"
		r=$(caught "$(bash "$ROOT/scripts/check.sh" "$F" "$W/open/design.asc" "$W/check_$k" 2>&1 | tail -1)")
		[ "$k" = i ] && fpi="$r" || fpo="$r"
	done
else
	build="FAIL: $(grep -hE 'ERROR|rror:' "$W"/open/v0/seeds/s1.log "$W/build.txt" 2> /dev/null | head -1 | cut -c1-200)"
fi
if [ -f "$D/iceref/ERROR.txt" ]; then bits="refused: $(grep -m1 -E 'rror|^@E|^E[0-9]' "$D/iceref/ERROR.txt" | cut -c1-140)"
elif [ -f "$D/iceref/bitmap.bin" ] && [ -f "$W/open/design.asc" ]; then
	"$ICEPACK" -u "$D/iceref/bitmap.bin" "$W/ice.asc"
	PYTHONPATH="${ICEBOX_PY:-/opt/ice40ul/bin}" python3 "$H/ipcmp_x.py" "$W/ice.asc" "$W/open/design.asc" "$(vlog_pkg)" > "$W/ipcmp.txt" 2>&1
	bits=$(tail -1 "$W/ipcmp.txt" | cut -c1-200)
	case "$d" in *_b) ;; *) ichk=$(bash "$ROOT/scripts/check.sh" "$D" "$W/ice.asc" "$W/check_ice" 2>&1 | tail -1); bits="$bits; ice check $(short "$ichk")" ;; esac
fi
[ "$DEVICE" = lm4k ] && [ "$fm" != - ] && ! lm_timing && fm="$fm (LP8K estimate, unverified)"	# lm_timing: scripts/env.sh
echo "$d | $DEVICE | $PACKAGE | $pins | build $build | fmax $fm | check $(short "$chk") | formal $(short "$frm") | lut fault: check $flc formal $flf | pin fault: in $fpi out $fpo | bits $bits" | tee "$W/result.txt"
[ "${KEEP:-0}" = 1 ] || find "$W" -mindepth 1 -maxdepth 1 ! -name result.txt ! -name ipcmp.txt ! -name ice.asc -exec rm -rf {} +
rm -f "$W/ice.asc"
