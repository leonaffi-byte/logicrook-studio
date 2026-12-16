#!/usr/bin/env python3
# endpoints.py <ref.report.json> <ref.json> <timer.json> [name]   every endpoint of a MachXO2 / XO3 / XO3D design: nextpnr's arrival times (--report with --detailed-timing-report, bel of each
# cell from --write) against tools/machxo_time.py's. Here, unlike ECP5 (tests/ecp5_time/endpoints.py), nextpnr's arrival includes the delay of the clock network to the launching flip-flop,
# and so does the timer's. An arrival must be equal, to 2 ps of rounding. Prints the offsets met. Exit 1 on any difference.
import itertools, json, re, sys
from collections import Counter

PORT_SLICE = {"DI": "DI{i}", "M": "M{i}", "WD": "WD{i}"}


def pin_name(cell, port):
	"""Trellis' node name of a nextpnr cell port: R<y>C<x>_<bel>$<pin>"""
	x, y, bel = cell["attributes"]["NEXTPNR_BEL"].split("/")
	m = re.fullmatch(r"(SLICE[A-D])\.(K|FF)([01])", bel)
	if m:
		bel, i = m.group(1), m.group(3)
		port = PORT_SLICE.get(port, port).format(i=i)
	return f"R{y[1:]}C{x[1:]}_{bel}${port}"


def fits(x, y):
	"""nextpnr's x, the timer's y: equal"""
	return abs(x - y) <= 2


def main():
	rep = json.load(open(sys.argv[1]))
	cells = next(iter(json.load(open(sys.argv[2]))["modules"].values()))["cells"]
	tm = json.load(open(sys.argv[3]))
	name = sys.argv[4] if len(sys.argv) > 4 else sys.argv[3]
	ref = {}
	for net in rep["detailed_net_timings"]:
		for e in net["endpoints"]:
			ref.setdefault(pin_name(cells[e["cell"]], e["port"]), set()).add(round(e["delay"][1] * 1000))
	ours = {n: {round(a) for a in d["arrival"].values()} for n, d in tm["endpoints"].items() if d["arrival"]}
	both = ref.keys() & ours.keys()
	offs = Counter()
	bad = []
	for n in both:
		a, b = sorted(ref[n]), sorted(ours[n])
		if len(a) < len(b):
			# two launches of the timer that nextpnr sees at the same arrival, or the reverse: compare as sets
			a = a + [a[-1]] * (len(b) - len(a))
		elif len(b) < len(a):
			b = b + [b[-1]] * (len(a) - len(b))
		best = None
		for perm in itertools.permutations(a) if len(a) <= 5 else [a]:
			if all(fits(x, y) for x, y in zip(perm, b)):
				best = perm
				break
		if best is None:
			bad.append((n, a, b))
		else:
			offs.update(x - y for x, y in zip(best, b))
	only_ref, only_ours = sorted(ref.keys() - ours.keys()), sorted(ours.keys() - ref.keys())
	print(f"{name}: {len(both)} endpoints compared, {len(bad)} differ; offsets {sorted(offs.items())}; only in nextpnr {len(only_ref)}, only in the timer {len(only_ours)}")
	for n, a, b in sorted(bad)[:8]:
		print(f"  {n}: nextpnr {a}, timer {b}")
	if only_ref:
		print("  only in nextpnr:", only_ref[:8])
	if only_ours:
		print("  only in the timer:", only_ours[:8])
	return 1 if bad or only_ref or only_ours else 0


sys.exit(main())
