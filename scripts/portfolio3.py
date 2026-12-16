#!/usr/bin/env python3
# portfolio3.py <sweep dir> [spec ...]   (WSL) choose the build portfolio from scripts/sweep.sh results: 4 parallel
# nextpnr runs split over (synthesis, nextpnr mode) pairs, the fastest kept. A spec is pair:n[+pair:n...] with the
# n summing to 4 (e.g. y033_c6:2+y070dff_nc:2); each pair runs seeds 1..n, and independently 5..4+n, so every
# spec gets two results (seeds 1-4 / 5-8). Without specs, every combination is ranked by the worse of the two
# geomeans (fmax(open)/fmax(iCEcube2) by icetime), then the lowest design. Checks: every pair's fastest bitstream
# must pass (check.txt), otherwise the pair is reported.
import glob, itertools, math, os, re, sys

sweep, specs = sys.argv[1], sys.argv[2:]
designs = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "designs")
names = sorted(os.path.basename(p) for p in glob.glob(os.path.join(sweep, "*")) if os.path.isdir(p))
ice = {d: float(open(os.path.join(designs, d, "ice", "icetime.txt")).read()) for d in names}
data = {}  # (design, pair) -> {seed: MHz}
pairs = set()
for d in names:
    for f in glob.glob(os.path.join(sweep, d, "*", "seeds.txt")):
        pair = os.path.basename(os.path.dirname(f))
        pairs.add(pair)
        r = {}
        for l in open(f):
            m = re.match(r"seed (\d+) rc=0 .*icetime=([0-9.]+)", l)
            if m:
                r[int(m.group(1))] = float(m.group(2))
        data[(d, pair)] = r
        c = os.path.join(os.path.dirname(f), "check.txt")
        ck = open(c).read().strip() if os.path.exists(c) else "missing"
        if not (ck.startswith("CHECK PASS") or ck == "n/a"):
            print("CHECK %s %s: %s" % (d, pair, ck))
pairs = sorted(pairs)


def evaluate(spec):  # spec: list of (pair, n) -> ([ratios half A], [ratios half B]) per design
    out = []
    for d in names:
        row = []
        for off in (0, 4):
            best = 0
            for pair, n in spec:
                for s in range(1 + off, 1 + off + n):
                    best = max(best, data.get((d, pair), {}).get(s, 0))
            row.append(best / ice[d])
        out.append(row)
    return out


def gm(v):
    return math.exp(sum(math.log(max(x, 1e-9)) for x in v) / len(v))


def summary(rows):
    a, b = [r[0] for r in rows], [r[1] for r in rows]
    return gm(a), gm(b), min(a), min(b)


def parse(s):
    return [(p.split(":")[0], int(p.split(":")[1])) for p in s.split("+")]


if specs:
    for s in specs:
        rows = evaluate(parse(s))
        print("spec %s" % s)
        for d, r in zip(names, rows):
            print("  %-12s %.3f / %.3f" % (d, r[0], r[1]))
        print("  geomean %.3f / %.3f, lowest %.3f / %.3f" % summary(rows))
    sys.exit(0)
cands = []
for parts in ([4], [2, 2], [3, 1], [2, 1, 1], [1, 1, 1, 1]):
    for combo in itertools.permutations(pairs, len(parts)):
        if len(parts) > 1 and len(set(parts)) == 1 and list(combo) != sorted(combo):
            continue
        spec = list(zip(combo, parts))
        ga, gb, la, lb = summary(evaluate(spec))
        cands.append((min(ga, gb), min(la, lb), ga, gb, la, lb, "+".join("%s:%d" % x for x in spec)))
cands.sort(reverse=True)
print("%-48s %7s %7s %7s %7s" % ("portfolio", "gm1-4", "gm5-8", "low1-4", "low5-8"))
for c in cands[:15]:
    print("%-48s %7.3f %7.3f %7.3f %7.3f" % (c[6], c[2], c[3], c[4], c[5]))
print("\nbest by lowest design:")
for c in sorted(cands, key=lambda c: (c[1], c[0]), reverse=True)[:5]:
    print("%-48s %7.3f %7.3f %7.3f %7.3f" % (c[6], c[2], c[3], c[4], c[5]))
