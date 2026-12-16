#!/usr/bin/env python3
# trace_cmp_machxo.py <rtl trace> <gate trace> [label]   compare the traces of check_machxo.sh. As scripts/trace_cmp.py, but z is a value here: a
# 0 or 1 in the RTL must be the same in the bitstream, a z in the RTL (a released pad) must be z there, only x matches anything. So a wrong
# output enable fails. Prints one line, "CHECK PASS (...)" or "CHECK FAIL: ...", and exits 1 on failure.
import os, sys

# the fewest output changes that count as the stimulus reaching the logic; env MIN_CHANGES (default 20)
min_changes = int(os.environ.get("MIN_CHANGES", "20"))
label = sys.argv[3] + ": " if len(sys.argv) > 3 and sys.argv[3] else ""
r = [l for l in open(sys.argv[1]).read().split("\n") if l]
g = [l for l in open(sys.argv[2]).read().split("\n") if l]
if len(r) != len(g) or not r:
	print(f"CHECK FAIL: {label}{len(r)} RTL lines, {len(g)} bitstream lines")
	sys.exit(1)
known = changes = zs = 0
prev = None
for a, b in zip(r, g):
	if len(a) != len(b):
		print(f"CHECK FAIL: {label}line format differs: {a!r} / {b!r}")
		sys.exit(1)
	if a.split()[0] != b.split()[0]:
		print(f"CHECK FAIL: {label}cycle numbers differ: {a!r} / {b!r}")
		sys.exit(1)
	for x, y in zip(a.split(None, 1)[1], b.split(None, 1)[1]):
		if x in "01z":
			known += 1
			zs += x == "z"
			if x != y:
				print(f"CHECK FAIL: {label}first difference at cycle {a.split()[0]}: RTL {a}, bitstream {b}")
				sys.exit(1)
	v = a.split(None, 1)[1]
	if prev is not None and v != prev:
		changes += 1
	prev = v
if changes < min_changes:
	print(f"CHECK FAIL: {label}the outputs change only {changes} times (stimulus not reaching the logic?)")
	sys.exit(1)
total = sum(len(l.split(None, 1)[1].replace(" ", "")) for l in r)
print(f"CHECK PASS ({label}{len(r)} cycles, {changes} output changes, {100.0 * known / total:.1f} % of output bits known in RTL{f', {zs} z' if zs else ''})")
