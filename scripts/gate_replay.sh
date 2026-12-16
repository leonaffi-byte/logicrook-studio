# Sourced by the functional checks. Only generated testbenches understand the
# short Icarus run. The caller always runs its usual full trace comparison.
prepare_replay() {
	replay=0
	guard=()
	if [ -z "$TB" ] && [ "${SIM:-auto}" = auto ] && [ "${1:-20000}" -ge 1000 ] \
			&& command -v cc >/dev/null 2>&1; then
		replay=1
		guard=(+fpgaflow_prefix)
	fi
}

try_replay() {
	[ "$replay" = 1 ] || return 0
	! grep -qE '^HIP|FATAL|not modelled' rtl/sim.log gate/sim.log || return 1
	( cd gate && CHECK_IGNORE="${CHECK_IGNORE:-}" python3 "$ROOT/scripts/gate_replay.py" \
		"$1" "$2" "$TOP" "$CLK" "${3:-20000}" "${4:-}" ) > gate/replay.log 2>&1
}
