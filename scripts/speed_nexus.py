#!/usr/bin/env python3
# speed_nexus.py <out.txt> <run tag> <designs, comma separated> <seeds, as 1-4> <name=options> ...   (WSL) A/B of nextpnr options on Nexus: the same Yosys netlist (from a run_nexus.sh build),
# the same seeds, one line per design and option set: best and median of nextpnr's fmax, and the geometric mean of best against the first set. Options are separated by commas inside the
# name=options argument; "base=" is no option. Keeps the text configuration of each set's best seed under /root/par/nexus/speed/<out name>/<design>/<set>/ for the check.
# Env: NEXTPNR_NEXUS, NP_<set> (a binary for that set), JOBS (default 3), MEMGATE, MB (default 1500). --freq: FREQ of design.cfg, as the build. An option fb=<x> in a set instead asks for x times
# the best fmax of the run's build (summary.txt), so that timing-driven placement has a target it cannot reach.
import math, os, re, statistics, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
out, tag, designs, seeds, *sets = sys.argv[1:]
designs = designs.split(",")
a, b = seeds.split("-")
seeds = list(range(int(a), int(b) + 1))
SETS = []
for s in sets:
	n, _, o = s.partition("=")
	SETS.append((n, [x for x in re.split(r"[, ]+", o) if x]))
NP = os.environ.get("NEXTPNR_NEXUS", "/opt/par/machxo-nexus/bin/nextpnr-nexus")
JOBS = int(os.environ.get("JOBS", "3"))
MB = os.environ.get("MB", "1500")
GATE = os.environ.get("MEMGATE")
WORK = "/root/par/nexus/speed/" + os.path.basename(out).rsplit(".", 1)[0]


def cfg(d):
	r = {}
	for l in open(f"{ROOT}/designs/{d}/design.cfg"):
		m = re.match(r'(\w+)="?([^"\n]*)"?', l)
		if m:
			r[m.group(1)] = m.group(2)
	return r


def run(job):
	d, n, opts, s = job
	c = cfg(d)
	w = f"{WORK}/{d}/{n}/s{s}"
	os.makedirs(w, exist_ok=True)
	if GATE:
		subprocess.run(["bash", GATE, MB], stdout=subprocess.DEVNULL)
	freq = float(c["FREQ"])
	rest = []
	for o in opts:
		if o.startswith("fb="):
			m = re.search(r"best=([0-9.]+)", open(f"/root/par/nexus/run/{tag}/{d}/summary.txt").read())
			freq = float(o[3:]) * float(m.group(1))
		else:
			rest += o.split("=", 1)
	cmd = [os.environ.get("NP_" + n, NP), "--device", c["DEVICE"], "--pdc", f"{ROOT}/designs/{d}/pins.pdc", "--json", f"/root/par/nexus/run/{tag}/{d}/syn0/design.json", "--fasm", f"{w}/design.fasm",
		"--seed", str(s), "--freq", f"{freq:.2f}", "--timing-allow-fail", "--log", f"{w}/n.log"] + rest
	r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
	f = None
	if r.returncode == 0:
		v = re.findall(r"Max frequency for clock.*?: ([0-9.]+) MHz", open(f"{w}/n.log", errors="replace").read())
		f = float(v[-1]) if v else None
	return (d, n, s, f)


jobs = [(d, n, o, s) for d in designs for n, o in SETS for s in seeds]
res = {}
with ThreadPoolExecutor(JOBS) as ex:
	for d, n, s, f in ex.map(run, jobs):
		res.setdefault((d, n), {})[s] = f
L = []
base = SETS[0][0]
ratios = {n: [] for n, _ in SETS}
for d in designs:
	for n, _ in SETS:
		v = {s: f for s, f in res[(d, n)].items() if f}
		if not v:
			L.append(f"{d} {n}: no result")
			continue
		best_s = max(v, key=v.get)
		med = statistics.median(v.values())
		# keep the best seed's text configuration, drop the others
		for s in seeds:
			w = f"{WORK}/{d}/{n}/s{s}"
			if s != best_s and os.path.exists(f"{w}/design.fasm"):
				os.remove(f"{w}/design.fasm")
		bb = max(res[(d, base)][s] or 0 for s in seeds)
		ratios[n].append(v[best_s] / bb if bb else 1)
		L.append(f"{d} {n}: best {v[best_s]:.2f} (seed {best_s}) median {med:.2f} n={len(v)} ratio {v[best_s] / bb:.3f}")
L.append("")
for n, _ in SETS:
	r = ratios[n]
	if r:
		L.append(f"geomean {n}: {math.exp(sum(math.log(x) for x in r) / len(r)):.3f} min {min(r):.3f} max {max(r):.3f} over {len(r)}")
open(out, "w", newline="\n").write("\n".join(L) + "\n")
print("\n".join(L[-len(SETS) - 1:]))
