#!/usr/bin/env python3
# report.py <results.txt>: Markdown tables from the result lines of run.sh: part x IP status, then one line per design that is not clean.
# Letters of a cell, one for each design of that IP on that part: P clean (both flows build, both checks pass, formal pass, IP bits equal);
# o open flow clean, iCEcube2 refuses the design; n open flow clean, no iCEcube2 reference exists for this design; b bits differ but all checks pass;
# x anything else (see the list); - no such design.
import re, sys

PARTS = "hx1k lp1k lp384 hx4k lp4k hx8k lp8k up3k up5k u1k u2k u4k ul640 ul1k".split()
rows = {}
for line in open(sys.argv[1]):
	f = [x.strip() for x in line.split(" | ")]
	if len(f) < 8:
		name = f[0]
		rows[name] = {"open": "no result", "ofm": "-", "ofn": "-", "ice": "-", "co": "-", "ci": "-", "logs": "-", "formal": "-", "bits": "-", "raw": line.strip()}
		continue
	m = re.match(r"fmax open (\S+) \(nextpnr (\S+)\) ice (.*)", f[3])
	c = re.match(r"check open (.*) ice (pass|FAIL.*|-)$", f[4])
	rows[f[0]] = dict(open=f[2][6:], ofm=m.group(1), ofn=m.group(2), ice=m.group(3), co=c.group(1) if c else f[4], ci=c.group(2) if c else "?",
	                  logs=f[5][5:], formal=f[6][7:], bits=f[7][5:], raw=line.strip())


def clean(r):
	return r["open"] == "ok" and r["co"] == "pass" and r["formal"] == "pass" and r["logs"] in ("none", "same", "-")


def state(r):
	if clean(r) and r["ice"] == "-":
		return "n"
	if clean(r) and r["ice"].startswith("refused"):
		return "o"
	if clean(r) and r["ci"] == "pass":
		return "P" if r["bits"].startswith("BITS MATCH") else "b"
	return "x"


def split(name):
	m = re.match(r"hip_(.*)_([a-z0-9]+)$", name)
	return m.group(1), m.group(2)


ips = sorted({split(n)[0] for n in rows})
print("| IP design | " + " | ".join(PARTS) + " |")
print("|---|" + "---|" * len(PARTS))
for ip in ips:
	print("| %s | %s |" % (ip, " | ".join(state(rows["hip_%s_%s" % (ip, p)]) if "hip_%s_%s" % (ip, p) in rows else "-" for p in PARTS)))
tot = {}
for r in rows.values():
	tot[state(r)] = tot.get(state(r), 0) + 1
print("\nDesigns: %d; " % len(rows) + ", ".join("%s %d" % kv for kv in sorted(tot.items())))
print("\n### Designs that are not clean\n")
for n, r in sorted(rows.items()):
	if state(r) not in "Pn":
		print("- `%s` [%s]: %s" % (n, state(r), r["raw"].split(" | ", 2)[-1][:300]))
print("\n### fmax (MHz, icetime) of the open bitstreams\n")	# no reference column: the speed comparison is internal
print("| design | open |")
print("|---|---:|")
for n, r in sorted(rows.items()):
	try:
		print("| %s | %.2f |" % (n, float(r["ofm"])))
	except ValueError:
		pass
