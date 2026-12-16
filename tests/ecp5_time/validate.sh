#!/usr/bin/env bash
# validate.sh <builds dir> [design ...]   (WSL) tools/ecp5_time.py against nextpnr's own report on builds made with scripts/build.sh into <builds dir>/<design>
# (default: the 7 ECP5 designs): re-runs the kept seed for nextpnr's detailed report, runs the timer in each model, compares fmax, critical path and
# every endpoint's arrival time. JOBS (default 4) timers at a time, 1.2-1.6 GB each. Exit 1 if anything differs or a job failed. KEEP=1 keeps nextpnr's
# report and routed netlist (tens of MB) and the timers' JSON; the timers' text reports stay.
set -uo pipefail
prlimit --core=1 --pid $$	# no crash dumps: "ulimit -c 0" does not stop the WSL crash handler
source "$(dirname "$0")/../../scripts/env.sh"
H="$(dirname "$(realpath "$0")")"; B="$1"; shift
[ $# = 0 ] && set -- acc8_ecp5 crc8_ecp5 uart_ecp5 fir_ecp5 rv32i_ecp5 rv1_ecp5 multi_rv2_ecp5
one() {
	local d=$1 m=$2 O="$B/$1"
	rm -f "$O/t_$m".*
	case "$m" in
	nextpnr)
		bash "$H/nextpnr_ref.sh" "$ROOT/designs/$d" "$O" > "$O/ref.out" 2>&1 || { echo "FAIL $d: re-run of the kept seed: $(tail -1 "$O/ref.out")"; return 1; }
		/usr/bin/time -f "%e s %M kB" python3 "$ROOT/tools/ecp5_time.py" --stats --config "$O/design.config" --json "$O/t_nextpnr.json" -v \
			"$O/design.bit" > "$O/t_nextpnr.txt" 2> "$O/t_nextpnr.err" || { echo "FAIL $d: timer: $(tail -1 "$O/t_nextpnr.err")"; return 1; } ;;
	db) python3 "$ROOT/tools/ecp5_time.py" --model db --config "$O/design.config" --json "$O/t_db.json" -v "$O/design.bit" > "$O/t_db.txt" 2> "$O/t_db.err" \
			|| { echo "FAIL $d: timer, model db: $(tail -1 "$O/t_db.err")"; return 1; } ;;
	f5) python3 "$ROOT/tools/ecp5_time.py" --f5-fix --config "$O/design.config" --json "$O/t_f5.json" -v "$O/design.bit" > "$O/t_f5.txt" 2> "$O/t_f5.err" \
			|| { echo "FAIL $d: timer, F5 fix: $(tail -1 "$O/t_f5.err")"; return 1; } ;;
	esac
}
export -f one; export B H ROOT
for d in "$@"; do for m in nextpnr db f5; do echo "$d $m"; done; done | xargs -P "${JOBS:-4}" -L1 bash -c 'one $0 $1'
rc=$?; [ $rc = 0 ] || { echo "a job failed (xargs: $rc)"; rc=1; }
for d in "$@"; do
	O="$B/$d"
	python3 "$H/compare.py" "$O/t_nextpnr.json" "$O/ref.log" "$d" || rc=1
	python3 "$H/endpoints.py" "$O/ref.report.json" "$O/ref.json" "$O/t_nextpnr.json" "$d" || rc=1
	python3 -c "
import json, sys
g = lambda m: json.load(open('$O/t_%s.json' % m))
print('  models: nextpnr', g('nextpnr')['worst_mhz'], ', nextpnr with F5 fix', g('f5')['worst_mhz'], ', db', g('db')['worst_mhz'])
print('  warnings:', g('nextpnr')['warnings'])
"
	python3 "$H/endpoints.py" "$O/ref.report.json" "$O/ref.json" "$O/t_f5.json" "$d, F5 fix (the check must see this)" | head -1
	tail -2 "$O/t_nextpnr.err" | sed 's/^/  /'
	[ -n "${KEEP:-}" ] || rm -f "$O/ref.json" "$O/ref.report.json" "$O"/t_*.json
done
[ $rc = 0 ] && echo "ALL MATCH" || echo "DIFFERENCES"
exit $rc
