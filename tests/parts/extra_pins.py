#!/usr/bin/env python3
# extra_pins.py <siliconblue.txt> [--write <out>]   Project Combine's database (https://github.com/prjunnamed/prjcombine, databases/siliconblue.txt, 0BSD) against IceStorm's pin tables.
# Prints, per device, the packages it lists; for packages both have, whether the two tables agree (ball -> x y z); with --write the tables IceStorm does not have, as
# lines "<die> <package> <ball> <x> <y> <z>" (IO pads only), for nextpnr's chipdb.py --extra-pins and tools/icebox_vlog.
# And "ieren <die> <x> <y> <z> <ie x> <ie y> <ie z>" for pads of those tables that IceStorm's .ieren table does not have: the tile from Project Combine's "iob" line, the index by the relation
# of the two databases on the pads both have (it must hold on every one of them, per edge of the die, or the script stops).
import os, re, sys

ICEBOX = os.environ.get("ICEBOX_SHARE", "/opt/ice40ul-rb/share/icebox")
DIE = {"iCE40LP1K": "1k", "iCE40HX1K": "1k", "iCE40LP640": "1k", "iCE40HX640": "1k", "iCE40LP8K": "8k", "iCE40HX8K": "8k", "iCE40LP4K": "8k", "iCE40HX4K": "8k", "iCE40LP384": "384",
       "iCE40LM4K": "lm4k", "iCE40LM2K": "lm4k", "iCE40LM1K": "lm4k", "iCE5LP4K": "u4k", "iCE5LP2K": "u4k", "iCE5LP1K": "u4k", "iCE40UP5K": "5k", "iCE40UP3K": "5k", "iCE40UL1K": "ul1k", "iCE40UL640": "ul1k"}
FOUR = ("iCE40LP4K", "iCE40HX4K")


def read_icestorm(die):
	pins, cur = {}, None
	for l in open(os.path.join(ICEBOX, "chipdb-%s.txt" % die)):
		t = l.split()
		if not t:
			cur = None
		elif t[0] == ".pins":
			cur = t[1]
			pins[cur] = {}
		elif t[0].startswith("."):
			cur = None
		elif cur:
			pins[cur][t[0]] = (int(t[1]), int(t[2]), int(t[3]))
	return pins


def read_ieren(die):
	s, on = {}, False
	for l in open(os.path.join(ICEBOX, "chipdb-%s.txt" % die)):
		if l.startswith("."):
			on = l.startswith(".ieren")
		elif on and l.strip():
			f = [int(x) for x in l.split()]
			s[tuple(f[:3])] = tuple(f[3:6])
	return s


def read_iob(fn):
	"""per die, Project Combine's "iob <pad> = <buffer>" lines"""
	iob, names, cur = {}, [], None
	for l in open(fn):
		if l.startswith("// "):
			names = l.split()[1:]
		elif l.startswith("chip "):
			cur = iob.setdefault(DIE[names[0]], {}) if names and names[0] in DIE else None
		elif l.startswith("bond "):
			cur = None
		elif cur is not None:
			m = re.match(r"\s*iob D0X(\d+)Y(\d+)\.IOI\[(\d)\] = D0X(\d+)Y(\d+)\.IOB\[(\d)\]", l)
			if m:
				v = tuple(int(x) for x in m.groups())
				cur[v[:3]] = v[3:]
	return iob


def ieren_lines(extra, iob):
	out = []
	for die in sorted(set(d for d, _ in extra)):
		ice, tab = read_ieren(die), iob[die]
		xs, ys = [p[0] for p in tab], [p[1] for p in tab]
		edge = lambda p: "L" if p[0] == min(xs) else "R" if p[0] == max(xs) else "B" if p[1] == min(ys) else "T"
		flip = {}
		for p, q in ice.items():
			if p not in tab:
				continue	# Project Combine lists only pads some package bonds
			d = tab[p]
			if d[:2] != q[:2]:
				sys.exit("%s %s: IceStorm %s, Project Combine %s: not the same tile" % (die, p, q, d))
			f = flip.setdefault(edge(p), d[2] != q[2])
			if f != (d[2] != q[2]):
				sys.exit("%s %s: index relation differs on this edge" % (die, p))
		pads = set(b[pp][0] for (d, _), b in extra.items() if d == die for pp in b)
		miss = sorted(pads - set(ice))
		print("%s: IE/REN: %d pads in both databases, same tile on all, index %s; %d pads added" % (die, len(set(ice) & set(tab)), flip, len(miss)))
		for p in miss:
			d = tab[p]
			out.append((die,) + p + (d[0], d[1], d[2] ^ int(flip[edge(p)])))
	return out


def read_combine(fn):
	bonds, devices, cur, dev = {}, {}, None, None
	for l in open(fn):
		m = re.match(r"bond (BOND\d+) \{", l)
		if m:
			cur = m.group(1)
			bonds[cur] = {}
			continue
		m = re.match(r"device (\S+) \{", l)
		if m:
			dev = m.group(1)
			devices[dev] = {}
			continue
		if l.startswith("}"):
			cur = dev = None
			continue
		if cur:
			m = re.match(r"\s*pin (\S+) = (.*);", l)
			if m:
				# a ball can have several pads bonded to it: all kept, the first one is the one used (IceStorm's choice wherever it has the table)
				pads = [tuple(int(x) for x in p) for p in re.findall(r"D0X(\d+)Y(\d+)\.IOI\[(\d)\]\.PAD", m.group(2))]
				if pads:
					bonds[cur][m.group(1)] = pads
		if dev:
			m = re.match(r"\s*bond (\S+) = (BOND\d+);", l)
			if m:
				devices[dev][m.group(1)] = m.group(2)
	return bonds, devices


def main():
	bonds, devices = read_combine(sys.argv[1])
	stats = {"same": 0, "diff": 0, "missing": 0}
	extra = {}
	cache = {}
	for dev, bs in devices.items():
		if dev not in DIE:
			continue	# iCE65: no open flow for the family
		die = DIE[dev]
		if die not in cache:
			cache[die] = read_icestorm(die)
		tab = cache[die]
		for pkg, b in sorted(bs.items()):
			if pkg == "DI" or pkg == "":
				print("%s %s: bare die or no package name, left out" % (dev, pkg))
				continue
			name = pkg.lower()
			# IceStorm's names of some tables
			names = [name]
			if name == "swg16tr":
				names = ["swg16tr", "swg16"]
			if name == "swg16":
				names = ["swg16", "swg16tr"]
			key = next((n + ":4k" for n in names if dev in FOUR and n + ":4k" in tab), None) or next((n for n in names if dev not in FOUR and n in tab), None)
			if key:
				diff = [p for p in set(tab[key]) | set(bonds[b]) if tab[key].get(p) not in bonds[b].get(p, [])]
				first = [p for p in tab[key] if p in bonds[b] and tab[key][p] != bonds[b][p][0]]
				multi = sum(len(v) > 1 for v in bonds[b].values())
				if diff:
					stats["diff"] += 1
					print("%s %s: DIFFERS from IceStorm's %s on %d pins: %s" % (dev, pkg, key, len(diff), [(p, tab[key].get(p), bonds[b].get(p)) for p in sorted(diff)[:5]]))
				else:
					stats["same"] += 1
					print("%s %s: same as IceStorm's %s, %d pins, %d balls with several pads%s" % (dev, pkg, key, len(tab[key]), multi, ", IceStorm's not the first: %s" % first if first else ""))
			else:
				stats["missing"] += 1
				k = name + (":4k" if dev in FOUR else "")
				prev = extra.get((die, k))
				if prev is not None and prev != bonds[b]:
					print("%s %s: another table under the same name!" % (dev, pkg))
				extra[(die, k)] = bonds[b]
				print("%s %s: NOT in IceStorm, %d IO pins, %d balls with several pads" % (dev, pkg, len(bonds[b]), sum(len(v) > 1 for v in bonds[b].values())))
	print(stats)
	if "--write" in sys.argv:
		out = sys.argv[sys.argv.index("--write") + 1]
		with open(out, "w", newline="\n") as f:
			f.write("# iCE40 package pin tables IceStorm does not have. Source: Project Combine, databases/siliconblue.txt (0BSD), https://github.com/prjunnamed/prjcombine,\n")
			f.write("# commit 234343d. Generated by tests/parts/extra_pins.py. Each checked against an iCEcube2 build where iCEcube2 takes the part: results/ice40-parts.md.\n")
			f.write("# die package ball x y z\n")
			f.write("# ieren die x y z ie_x ie_y ie_z: pads above IceStorm's .ieren table does not have (see extra_pins.py)\n")
			for (die, k), b in sorted(extra.items()):
				for p, pads in sorted(b.items()):
					f.write("%s %s %s %d %d %d\n" % ((die, k, p) + pads[0]))
			for e in ieren_lines(extra, read_iob(sys.argv[1])):
				f.write("ieren %s %d %d %d %d %d %d\n" % e)


main()
