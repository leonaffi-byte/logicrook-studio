#!/usr/bin/env bash
# run_all.sh [quick|full]   every test of this tree, one summary line each, exit status 0 only if nothing failed. A test that cannot run is a failure, not a pass.
# quick (default): the fpgaflow tests (these first six need no FPGA tools: tests in CI run them with RUN_ALL_ONLY), the Yosys pass proofs, one small case of each large test, a smoke test per family (build, timing, check,
#   formal where the table has it, and a planted error that must be caught). tests/nextpnr is left out and listed as SKIP.
# full: tests/yosys, tests/nextpnr/run.sh, all of tests/hardip, tests/ecp5_models with planted errors and formal, tests/ecp5_time, the smoke tests.
#   Needs many GB and hours: read each test's header first.
# Env: RUN_ALL_WORK (default ${TMPDIR:-/tmp}/fpgaflow_tests), RUN_ALL_GATE (program called with a size in MB before heavy steps, it may wait),
#   RUN_ALL_ONLY (regex of step names), RUN_ALL_PLANT=1 (adds a step that fails, to show that the exit status follows).
set -uo pipefail
prlimit --core=1 --pid $$ 2> /dev/null	# no crash dumps from the tools
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODE="${1:-quick}"
case "$MODE" in quick|full) ;; *) echo "usage: run_all.sh [quick|full]"; exit 2 ;; esac
W="${RUN_ALL_WORK:-${TMPDIR:-/tmp}/fpgaflow_tests}"; mkdir -p "$W"
export FPGAFLOW_GATE="${RUN_ALL_GATE:-}"
SUM="$W/summary.txt"; : > "$SUM"
nfail=0; npass=0; nskip=0

gate() { [ -n "${RUN_ALL_GATE:-}" ] && bash "$RUN_ALL_GATE" "$1"; return 0; }

step() {	# step <name> <MB> <command ...>: exit status 0 PASS, 77 SKIP (the last output line says why), anything else FAIL
	local name=$1 mb=$2; shift 2
	if [ -n "${RUN_ALL_ONLY:-}" ] && ! [[ "$name" =~ $RUN_ALL_ONLY ]]; then return; fi
	gate "$mb"
	local t0=$SECONDS log="$W/$name.log" rc
	"$@" > "$log" 2>&1; rc=$?
	local dt=$((SECONDS - t0)) r
	case $rc in
	0) r=PASS; npass=$((npass + 1)) ;;
	77) r=SKIP; nskip=$((nskip + 1)) ;;
	*) r="FAIL (exit $rc)"; nfail=$((nfail + 1)) ;;
	esac
	printf '%-22s %-14s %5d s  %s\n' "$name" "$r" "$dt" "$(tail -1 "$log" | cut -c1-110)" | tee -a "$SUM"
	if [ "$r" != PASS ] && [ "$r" != SKIP ]; then sed 's/^/    /' "$log" | tail -15; fi
}

skip() {	# skip <name> <why>
	if [ -n "${RUN_ALL_ONLY:-}" ] && ! [[ "$1" =~ $RUN_ALL_ONLY ]]; then return; fi
	nskip=$((nskip + 1)); printf '%-22s %-14s %5s    %s\n' "$1" SKIP - "$2" | tee -a "$SUM"
}

hardip_one() {	# one hard IP design: built, checked, formal; tests/hardip/run.sh's own exit status does not tell
	WORK="$W/hardip" SEEDN=1 bash "$ROOT/tests/hardip/run.sh" "$1" > /dev/null || return 1
	local l; l=$(cat "$W/hardip/$1/result.txt" 2> /dev/null); echo "$l"
	case "$l" in *"open: ok"*"check open pass"*"formal pass"*) return 0 ;; *) return 1 ;; esac
}

hardip_all() {
	WORK="$W/hardip" bash "$ROOT/tests/hardip/run.sh" > /dev/null || return 1
	local bad; bad=$(grep -c -E "FAIL|no result" "$W/hardip/results.txt"); echo "$(wc -l < "$W/hardip/results.txt") designs, $bad with a failure, see $W/hardip/results.txt"
	[ "$bad" = 0 ]
}

ecp5_models_one() {	# one case with its planted errors
	local o; o=$(bash "$ROOT/tests/ecp5_models/run.sh" -m -p -j 1 "$W/ecp5_models" "^$1\$"); echo "$o"
	case "$o" in *FAIL*|"") return 1 ;; esac
	case "$o" in *"CHECK PASS"*"planted 2/2 caught"*) return 0 ;; *) return 1 ;; esac
}

ecp5_models_all() {
	local o; o=$(bash "$ROOT/tests/ecp5_models/run.sh" -m -f -p "$W/ecp5_models"); echo "$o"
	[ -n "$o" ] && ! echo "$o" | grep -q -E "FAIL|survivors"
}

plant() { echo "planted failure of this runner"; return 1; }

step fpgaflow_table 200 bash "$ROOT/tests/fpgaflow/test_table.sh"
step fpgaflow_constraints 200 python3 "$ROOT/tests/fpgaflow/test_constraints.py"
step install_deps_dry 200 bash "$ROOT/tests/fpgaflow/test_install_dry.sh"
step install_sh 200 bash "$ROOT/tests/fpgaflow/test_install.sh"
step package_release 200 bash "$ROOT/tests/fpgaflow/test_package.sh"
step windows_notices 200 python3 "$ROOT/tests/fpgaflow/test_windows_notices.py"
step fpgaflow_cli 2500 bash "$ROOT/tests/fpgaflow/test_cli.sh" "$W/cli"
step fpgaflow_verified 2500 python3 "$ROOT/tests/fpgaflow/test_verified.py"
step privacy_scan 200 bash "$ROOT/scripts/privacy_scan.sh"
step yosys_cmptree 500 bash "$ROOT/tests/yosys/cmptree_equiv.sh"
step yosys_addsub1 500 bash "$ROOT/tests/yosys/addsub1_equiv.sh"
step yosys_shiftneg 500 bash "$ROOT/tests/yosys/shiftneg_equiv.sh"
for f in ice40 ecp5 machxo2 nexus; do
	step smoke_$f 500 bash "$ROOT/tests/smoke/run.sh" $f "$W/smoke"
done
if [ "$MODE" = quick ]; then
	step ecp5_time_tiny 1500 bash "$ROOT/tests/fpgaflow/ecp5_time_quick.sh" "$W/ecp5_time"
	step ecp5_models_one 1500 ecp5_models_one lutramneg
	step hardip_one 1500 hardip_one hip_gb_hx1k
	skip nextpnr "full mode only (tests/nextpnr/run.sh); needs the experiment build it compares with"
	skip hardip_all "full mode only: 204 designs, one design ran here"
	skip ecp5_models_all "full mode only: one case ran here"
	skip ecp5_time_all "full mode only: the hand-checked path ran here"
else
	step nextpnr 8000 bash "$ROOT/tests/nextpnr/run.sh"
	step hardip_all 8000 hardip_all
	step ecp5_models_all 8000 ecp5_models_all
	step ecp5_time_all 8000 env W="$W/ecp5_time" bash "$ROOT/tests/ecp5_time/run.sh"
fi
[ -n "${RUN_ALL_PLANT:-}" ] && step planted 0 plant

echo
echo "$MODE: $npass passed, $nfail failed, $nskip skipped (logs in $W)"
[ "$nfail" = 0 ]
