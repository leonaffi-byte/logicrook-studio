#!/usr/bin/env python3
# trace_cmp.py <rtl trace> <gate trace>   compare the traces of check.sh: every bit the RTL simulation knows (0/1) must
# be equal in the bitstream simulation; x/z in the RTL (registers before their first assignment) match anything.
# Prints "CHECK PASS (...)" or "CHECK FAIL: ..." and exits 1 on failure.
import sys

r = open(sys.argv[1]).read().split("\n")
g = open(sys.argv[2]).read().split("\n")
r = [l for l in r if l]
g = [l for l in g if l]
if len(r) != len(g) or not r:
    print("CHECK FAIL: %d RTL lines, %d bitstream lines" % (len(r), len(g)))
    sys.exit(1)
known = changes = 0
prev = None
for a, b in zip(r, g):
    if len(a) != len(b):
        print("CHECK FAIL: line format differs: %r / %r" % (a, b))
        sys.exit(1)
    if a.split()[0] != b.split()[0]:
        print("CHECK FAIL: cycle numbers differ: %r / %r" % (a, b))
        sys.exit(1)
    for x, y in zip(a.split(None, 1)[1], b.split(None, 1)[1]):
        if x in "01":
            known += 1
            if x != y:
                print("CHECK FAIL: first difference at cycle %s: RTL %s, bitstream %s" % (a.split()[0], a, b))
                sys.exit(1)
    v = a.split(None, 1)[1]
    if prev is not None and v != prev:
        changes += 1
    prev = v
if changes < 20:
    print("CHECK FAIL: the outputs change only %d times (stimulus not reaching the logic?)" % changes)
    sys.exit(1)
total = sum(len(l.split(None, 1)[1].replace(" ", "")) for l in r)
print("CHECK PASS (%d cycles, %d output changes, %.1f %% of output bits known in RTL)" % (len(r), changes, 100.0 * known / total))
