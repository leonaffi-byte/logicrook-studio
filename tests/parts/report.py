#!/usr/bin/env python3
# report.py <results.txt> [probe log]   (WSL) the matrix of results/ice40-parts.md: one row per part and package, variants a, b and c merged.
import os, re, sys, importlib.util

H = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(H))
spec = importlib.util.spec_from_file_location("gen_parts", os.path.join(H, "gen_parts.py"))
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)

TIMING = {"lp384": "lp384", "lp640": "lp1k (die's)", "lp1k": "lp1k", "hx640": "hx1k (die's)", "hx1k": "hx1k", "lp4k": "lp8k (die's)", "lp8k": "lp8k", "hx4k": "hx8k (borrowed)", "hx8k": "hx8k",
          "lm1k": "lm4k (open data)", "lm2k": "lm4k (open data)", "lm4k": "lm4k (open data)", "u1k": "u4k (die's)", "u2k": "u4k (die's)", "u4k": "u4k",
          "ul640": "ul1k (die's)", "ul1k": "ul1k", "up3k": "up5k (die's)", "up5k": "up5k"}


def fields(line):
	f = [x.strip() for x in line.split("|")]
	r = {"name": f[0], "dev": f[1], "pkg": f[2], "pins": f[3]}
	for x in f[4:]:
		k, _, v = x.partition(" ")
		r[k] = v
	return r


R = {}
for l in open(sys.argv[1]):
	if "|" not in l or "no result" in l:
		continue
	r = fields(l)
	R[r["name"]] = r


def cell(vs):
	vs = [v for v in vs if v is not None]
	if not vs:
		return "not run"
	bad = sorted(set(v for v in vs if v != "pass"))
	return "pass" if not bad else "; ".join(x[:60] for x in bad)


rows, tot = [], {"pairs": 0, "pass": 0, "fault_ok": 0, "fault_bad": 0, "bits_ok": 0, "bits_diff": 0, "ice_no": 0}
for part, pkg, sold in g.pairs():
	vs = g.variants(part, pkg)
	rs = [R.get("part_%s_%s_%s" % (part, pkg, v)) for v in vs]
	have = [r for r in rs if r]
	pins = rs[-1]["pins"] if rs[-1] else "?"
	if "c" in vs and rs[0]:
		pins = "%s+%d" % (rs[0]["pins"], int(rs[-1]["pins"]) - int(rs[0]["pins"]) if rs[-1] else 0)
	build = cell([("pass" if r["build"] == "ok" else r["build"]) for r in have])
	chk = cell([r.get("check") for r in have])
	frm = cell([r.get("formal") for r in have])
	nf = bad = 0
	for r in have:
		m = r.get("lut", "") + " " + r.get("pin", "")
		if "check caught" in m or "MISSED" in m or "ERROR" in m:
			nf += 1
			bad += "MISSED" in m or "ERROR" in m
	tot["fault_ok"] += nf - bad
	tot["fault_bad"] += bad
	flt = "-" if not nf else ("caught" if not bad else "**missed or error**")
	bits = []
	for r in rs[:2]:
		b = (r or {}).get("bits", "-")
		if b.startswith("BITS MATCH") and "ice check pass" in b:
			bits.append("match")
			tot["bits_ok"] += 1
		elif b.startswith("BITS MATCH"):
			bits.append("match" if "ice check" not in b else "match, ice check: " + b.split("ice check")[-1].strip()[:50])
			tot["bits_ok"] += 1
		elif b.startswith("refused"):
			bits.append("refused")
			tot["ice_no"] += 1
		elif b == "-":
			bits.append("-")
		else:
			bits.append("DIFFER: " + b[:90])
			tot["bits_diff"] += 1
	tot["pairs"] += 1
	if build == chk == frm == "pass" and "missed" not in flt:
		tot["pass"] += 1
	rows.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
		part, pkg, "yes" if sold else "no", pins, build, chk, frm, flt, " / ".join(bits), TIMING[part]))
print("| Part | Package | On part list | Pins | Build | Check | Formal | Planted faults | IO bits vs iCEcube2 (a / b) | Timing file |")
print("|---|---|---|---|---|---|---|---|---|---|")
print("\n".join(rows))
print("\n", tot)
