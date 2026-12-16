#!/usr/bin/env python3
# portfolio.py <suite dir> <spec> [<spec> ...]   (WSL) geomean of fmax(open)/fmax(iCEcube2) when the flow keeps the best
# of a set of (synthesis variant, seed) runs. spec = tag:seeds[+tag:seeds...], e.g. absorb:1,2,3,4 or
# absorb:1,2+y070:1,2 (same 4 parallel runs, two syntheses). Per-seed results: <suite dir>/<tag>_s1-4|_s5-8/<design>/
# seeds/seeds.txt; iCEcube2 fmax: designs/<design>/ice/icetime.txt.
import glob, math, os, re, sys

suite, specs = sys.argv[1], sys.argv[2:]
designs = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "designs")


def seeds(tag, d):
    out = {}
    for half in ("s1-4", "s5-8"):
        f = os.path.join(suite, "%s_%s" % (tag, half), d, "seeds", "seeds.txt")
        if os.path.exists(f):
            for l in open(f):
                m = re.match(r"seed (\d+) rc=0 .*icetime=([0-9.]+)", l)
                if m:
                    out[int(m.group(1))] = float(m.group(2))
    return out


names = sorted(os.path.basename(os.path.dirname(os.path.dirname(p))) for p in glob.glob(os.path.join(designs, "*", "ice", "icetime.txt")))
print("%-12s" % "design" + "".join("%14s" % s[:14] for s in specs))
tot = [[] for _ in specs]
for d in names:
    ice = float(open(os.path.join(designs, d, "ice", "icetime.txt")).read())
    row = []
    for i, spec in enumerate(specs):
        best = None
        for part in spec.split("+"):
            tag, ss = part.split(":")
            r = seeds(tag, d)
            for s in ss.split(","):
                if int(s) in r:
                    best = max(best or 0, r[int(s)])
        row.append(best / ice if best else None)
        if best:
            tot[i].append(best / ice)
    print("%-12s" % d + "".join("%14s" % ("%.3f" % v if v else "-") for v in row))
print("%-12s" % "geomean" + "".join("%14s" % ("%.3f" % math.exp(sum(map(math.log, t)) / len(t)) if t else "-") for t in tot))
print("%-12s" % "lowest" + "".join("%14s" % ("%.3f" % min(t) if t else "-") for t in tot))
