#!/usr/bin/env python3
# portfolio2.py <suite dir> <spec> [<spec> ...]   (WSL) geomean of fmax(open)/fmax(iCEcube2) when the flow keeps the
# best of a set of runs, from portfolio suite results (<suite dir>/<tag>_s1-4|_s5-8/<design>/v<i>/seeds/seeds.txt).
# spec = run[+run...], run = tag/v<i>/<seed>, e.g. pf/v0/1+c2_6/v0/2+pf/v1/1+c2_6/v1/2. Seeds 5-8 are evaluated with
# every seed shifted by 4 (seed 1 -> 5), so each spec gives two independent results.
import glob, math, os, re, sys

suite, specs = sys.argv[1], sys.argv[2:]
designs = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "designs")


def mhz(tag, half, d, v, s):
    f = os.path.join(suite, "%s_%s" % (tag, half), d, v, "seeds", "seeds.txt")
    if os.path.exists(f):
        for l in open(f):
            m = re.match(r"seed (\d+) rc=0 .*icetime=([0-9.]+)", l)
            if m and int(m.group(1)) == s:
                return float(m.group(2))
    return None


names = sorted(os.path.basename(os.path.dirname(os.path.dirname(p))) for p in glob.glob(os.path.join(designs, "*", "ice", "icetime.txt")))
for i, s in enumerate(specs):
    print("spec %d: %s" % (i, s))
print("%-12s" % "design" + "".join("%14s" % ("spec %d" % i) for i in range(len(specs))))
tot = [[[], []] for _ in specs]
for d in names:
    ice = float(open(os.path.join(designs, d, "ice", "icetime.txt")).read())
    row = []
    for i, spec in enumerate(specs):
        cells = []
        for h, (half, off) in enumerate((("s1-4", 0), ("s5-8", 4))):
            best = None
            for run in spec.split("+"):
                tag, v, s = run.split("/")
                m = mhz(tag, half, d, v, int(s) + off)
                if m:
                    best = max(best or 0, m)
            if best:
                tot[i][h].append(best / ice)
            cells.append("%.3f" % (best / ice) if best else "-")
        row.append("/".join(cells))
    print("%-12s" % d + "".join("%14s" % c for c in row))
g = lambda t: "%.3f" % math.exp(sum(map(math.log, t)) / len(t)) if t else "-"
print("%-12s" % "geomean" + "".join("%14s" % (g(t[0]) + "/" + g(t[1])) for t in tot))
print("%-12s" % "lowest" + "".join("%14s" % ("%.3f/%.3f" % (min(t[0]), min(t[1])) if t[0] and t[1] else "-") for t in tot))
