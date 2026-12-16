#!/usr/bin/env python3
# gen_parts.py [--list] [name ...]   writes the part matrix designs designs/part_<part>_<package>_<a|b>/ (WSL: reads IceStorm's chip databases).
# One pair of designs per device and package nextpnr or IceStorm knows, all bonded pins used: variant a has the pads in table order alternately
# as input and output, variant b the other way round, so every pad is both, except the clock pad of each variant (a pad with a global input).
# iCE5LP and UltraPlus: a and b leave out the open-drain LED pads, which iCEcube2 takes only as SB_IO_OD and the default nextpnr only as SB_IO; variant c
# has all pads of the package with plain SB_IO, for the open flow alone (SB_IO_OD on these parts: patch 0009, tests/hardip). UltraLite: the LED pads are
# SB_IO_OD in a and b, and there is no c.
# Every input has its own bit in a shift register, every output its own flip-flop, so a lost or swapped pin changes the trace of scripts/check.sh.
# The pin table is read from IceStorm's chip database, the same source nextpnr's comes from.
import os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ICEBOX = os.environ.get("ICEBOX_SHARE", "/opt/ice40ul-rb/share/icebox")

# part: nextpnr device, die (chip database), iCEcube2 device file, library, part name, technology
PARTS = {
	"lp384": ("lp384", "384", "ICE40P03", "ice40LP384", "iCE40LP384", "SBTiCE40"),
	"lp640": ("lp1k", "1k", "ICE40P01", "ice40LP1K", "iCE40LP640", "SBTiCE40"),
	"lp1k": ("lp1k", "1k", "ICE40P01", "ice40LP1K", "iCE40LP1K", "SBTiCE40"),
	"hx640": ("hx1k", "1k", "ICE40P01", "ice40HX1K", "iCE40HX640", "SBTiCE40"),
	"hx1k": ("hx1k", "1k", "ICE40P01", "ice40HX1K", "iCE40HX1K", "SBTiCE40"),
	"lp4k": ("lp4k", "8k", "ICE40P08", "ice40LP8K", "iCE40LP4K", "SBTiCE40"),
	"hx4k": ("hx4k", "8k", "ICE40P08", "ice40HX4KA", "iCE40HX4K", "SBTiCE40"),
	"lp8k": ("lp8k", "8k", "ICE40P08", "ice40LP8K", "iCE40LP8K", "SBTiCE40"),
	"hx8k": ("hx8k", "8k", "ICE40P08", "ice40HX8K", "iCE40HX8K", "SBTiCE40"),
	"lm1k": ("lm4k", "lm4k", "ICE40R04", "ice40LM4K", "iCE40LM1K", "SBTiCE40LM"),
	"lm2k": ("lm4k", "lm4k", "ICE40R04", "ice40LM4K", "iCE40LM2K", "SBTiCE40LM"),
	"lm4k": ("lm4k", "lm4k", "ICE40R04", "ice40LM4K", "iCE40LM4K", "SBTiCE40LM"),
	"u1k": ("u1k", "u4k", "ICE40T04", "ice40TH4K", "iCE5LP1K", "SBTiCE5LP"),
	"u2k": ("u2k", "u4k", "ICE40T04", "ice40TH4K", "iCE5LP2K", "SBTiCE5LP"),
	"u4k": ("u4k", "u4k", "ICE40T04", "ice40TH4K", "iCE5LP4K", "SBTiCE5LP"),
	"ul640": ("ul1k", "ul1k", "ICE40T01", "ice40BT1K", "iCE40UL640", "SBTiCE40UL"),
	"ul1k": ("ul1k", "ul1k", "ICE40T01", "ice40BT1K", "iCE40UL1K", "SBTiCE40UL"),
	"up3k": ("up3k", "5k", "ICE40T05", "ice40UP5K", "iCE40UP3K", "SBTiCE40UP"),
	"up5k": ("up5k", "5k", "ICE40T05", "ice40UP5K", "iCE40UP5K", "SBTiCE40UP"),
}
# the part list: every package of a part in Project Combine's database (databases/siliconblue.txt, https://github.com/prjunnamed/prjcombine; DI, the bare die, left out).
# Whether a part was actually sold is not known from it. iCEcube2's acceptance is measured separately, report column.
SOLD = {
	"lp384": ["cm36", "cm49", "cm81", "qn32"], "lp640": ["cm36", "cm36a", "cm49", "cm81", "swg16tr"],
	"lp1k": ["cb121", "cb81", "cm121", "cm36", "cm36a", "cm49", "cm49a", "cm81", "cx36", "cy36", "qn84", "swg16tr"],
	"hx640": ["vq100"], "hx1k": ["cb132", "tq144", "vq100"],
	"lp4k": ["cm121", "cm225", "cm81"], "lp8k": ["cm121", "cm225", "cm81"],
	"hx4k": ["bg121", "cb132", "cb132r", "tq144"], "hx8k": ["bg121", "cb132", "cb132r", "cm225", "ct256", "tq144"],
	"lm1k": ["cm36", "cm49", "swg25tr"], "lm2k": ["cm36", "cm49", "swg25tr"], "lm4k": ["cm36", "cm49", "fc36", "swg25tr", "umg225"],
	"u1k": ["cm36", "sg48", "swg30", "swg36"], "u2k": ["cm36", "sg48", "swg30", "swg36"], "u4k": ["cm225", "cm36", "sg48", "swg30", "swg36", "uwg20"],
	"ul640": ["cm36a", "swg16"], "ul1k": ["cm225", "cm36", "cm36a", "swg16"], "up3k": ["fwg49", "sg48", "uwg30"], "up5k": ["cm225", "fwg49", "sg48", "uwg30"],
}
# HX640 VQ100: the 1k table without these pads (not bonded on it, Project Combine)
HX640_NC = ("1", "2", "51", "73", "74")
# parts with no nextpnr device of their own: only the sold packages (the others would repeat the host device's run)
SUBSET = ("lp640", "hx640", "ul640", "lm1k", "lm2k")
# iCEcube2's name of a package where it is not the upper-case IceStorm name
ICE_PKG = {}


EXTRA = set()	# (die, package) of the tables that are not IceStorm's


def read_db(die):
	"""package -> [(pin, x, y, z)], global input pads {(x, y, z)}"""
	pins, gb, cur, mode = {}, set(), None, None
	for l in open(os.path.join(ICEBOX, "chipdb-%s.txt" % die)):
		t = l.split()
		if not t or t[0] == "#":
			continue
		if t[0].startswith("."):
			mode = t[0]
			if mode == ".pins":
				cur = t[1]
				pins[cur] = []
			continue
		if mode == ".pins":
			pins[cur].append((t[0], int(t[1]), int(t[2]), int(t[3])))
		elif mode == ".gbufpin":
			gb.add((int(t[0]), int(t[1]), int(t[2])))
	for l in open(os.path.join(ROOT, "lib", "ice40", "extra_packages.txt")):
		t = l.split()
		if t and not t[0].startswith("#") and t[0] == die:
			pins.setdefault(t[1], []).append((t[2], int(t[3]), int(t[4]), int(t[5])))
			EXTRA.add((die, t[1]))
	return pins, gb


def od_pad(die, x, y, z):
	"""open-drain LED pads: SB_IO is refused on them (UltraLite, nextpnr arch_place.cc)"""
	return die == "ul1k" and y == 15 and (x == 2 or x == 10 or (x == 3 and z == 0))


def led_pad(die, x, y, z):
	"""iCE5LP, UltraPlus: RGB0-2, open drain in iCEcube2 (its IO count, tests/hardip hip_iood_*)"""
	# iCE5LP: also the IR driver's pad (21,21,0): the fourth of iCEcube2's open-drain count on SWG36 and CM36 (E2803 names it)
	return z == 0 and ((x in (4, 5, 6) and ((die == "5k" and y == 31) or (die == "u4k" and y == 21))) or (die, x, y) == ("u4k", 21, 21))


def no_clock_pad(die, x, y, z):
	"""pads that iCEcube2 refuses as global input (tests/hardip/README.md; LM4K: "Global Buffer IO is expected to be placed in specific location") or open-drain pads"""
	if od_pad(die, x, y, z) or led_pad(die, x, y, z):
		return True
	return (die, x, y, z) in (("u4k", 19, 21, 0), ("lm4k", 6, 21, 0), ("lm4k", 19, 21, 0), ("5k", 19, 31, 0))


_db = {}


def db(die):
	if die not in _db:
		_db[die] = read_db(die)
	return _db[die]


def pairs():
	"""(part, package, sold) for all pairs: sold parts, and every package of the die for the devices nextpnr has"""
	for part, p in PARTS.items():
		four = part in ("lp4k", "hx4k")
		pk = sorted(k.replace(":4k", "") for k in db(p[1])[0] if k.endswith(":4k") == four)
		for q in pk:
			if part in SUBSET and q not in SOLD[part]:
				continue
			if (p[1], q + (":4k" if four else "")) in EXTRA and q not in SOLD[part]:	# an added table on a part it does not belong to: nothing to learn
				continue
			yield part, q, q in SOLD[part]


def design(part, pkg, v):
	dev, die, icd, icl, icp, ict = PARTS[part]
	pins, gb = db(die)
	all_tab = pins[pkg + (":4k" if part in ("lp4k", "hx4k") else "")]
	if part == "hx640":
		all_tab = [t for t in all_tab if t[0] not in HX640_NC]
	tab = all_tab if v == "c" else [t for t in all_tab if not led_pad(die, *t[1:])]
	# the clock: first global input pad of the table (variant a), the last one (variant b); otherwise first and last pad
	cand = [t for t in tab if t[1:] in gb and not no_clock_pad(die, *t[1:])]
	if not cand:
		cand = [t for t in tab if not no_clock_pad(die, *t[1:])]
	clk = cand[-1] if v == "b" else cand[0]
	ins, outs = [], []
	for k, t in enumerate(tab):
		if t != clk:
			(ins if (k % 2 == 0) == (v != "b") else outs).append(t)
	pn = {}
	for n, t in enumerate(ins):
		pn[t] = "i%d" % n
	for n, t in enumerate(outs):
		pn[t] = "o%d" % n
	ni, no = len(ins), len(outs)
	ports = ["input clk"] + ["input i%d" % n for n in range(ni)] + ["output o%d" % n for n in range(no)]
	body = ["\treg [%d:0] s = 0;" % (ni - 1), "\treg [%d:0] q = 0;" % (no - 1)]
	ind = []
	for n, t in enumerate(ins):
		if od_pad(die, *t[1:]):
			body.append("\twire in%d;" % n)
			body.append("\tSB_IO_OD #(.PIN_TYPE(6'b000001)) od_i%d (.PACKAGEPIN(i%d), .DIN0(in%d));" % (n, n, n))
			ind.append("in%d" % n)
		else:
			ind.append("i%d" % n)
	body.append("\twire [%d:0] d = {%s};" % (ni - 1, ", ".join(reversed(ind))))
	# s: rotating register with one input per bit; q[k]: its neighbour xor the s bits that map to k
	xs = {k: [] for k in range(no)}
	for n in range(ni):
		xs[n % no].append("s[%d]" % n)
	for k in range(no):
		if not xs[k]:
			xs[k].append("s[%d]" % (k % ni))
	# SB_IO_OD's simulation model gives x on its input until the pad first changes, which would stay in the rotating registers: start after 8 cycles
	odi = any(od_pad(die, *t[1:]) for t in ins)
	if odi:
		body.append("\treg [2:0] c = 0;")
		body.append("\twire go = &c;")
	body.append("\talways @(posedge clk) begin")
	if odi:
		body.append("\t\tc <= c + !go;")
		body.append("\t\tif (!go) begin s <= 0; q <= 0; end else begin")
	body.append("\t\ts <= {s[%d:0], s[%d]} ^ d;" % (ni - 2, ni - 1))
	for k in range(no):
		body.append("\t\tq[%d] <= q[%d] ^ %s;" % (k, (k - 1) % no, " ^ ".join(xs[k])))
	if odi:
		body.append("\t\tend")
	body.append("\tend")
	for n, t in enumerate(outs):
		if od_pad(die, *t[1:]):
			body.append("\tSB_IO_OD #(.PIN_TYPE(6'b011001)) od_o%d (.PACKAGEPIN(o%d), .DOUT0(q[%d]));" % (n, n, n))
		else:
			body.append("\tassign o%d = q[%d];" % (n, n))
	v_txt = "// Part matrix design: %s %s, variant %s, %d pins (tests/parts/README.md)\n// ISC licence, see LICENSE.\nmodule part_top (%s);\n%s\nendmodule\n" % (
		part, pkg, v, len(tab), ", ".join(ports), "\n".join(body))
	pcf = "".join("set_io %s %s\n" % (pn[t] if t != clk else "clk", t[0]) for t in tab)
	cfg = 'TOP=part_top\nSRCS="part.v"\nCLK=clk\nDEVICE=%s\nPACKAGE=%s\nFREQ=48\nICE_DEV=%s.dev\nICE_LIB=%s.lib\nICE_PART=%s\nICE_PKG=%s\nICE_TECH=%s\n' % (
		dev, pkg, icd, icl, icp, ICE_PKG.get(pkg, pkg.upper()), ict)
	return v_txt, pcf, cfg, len(tab)


def variants(part, pkg):
	die = PARTS[part][1]
	led = any(led_pad(die, *t[1:]) for t in db(die)[0].get(pkg, []))
	if pkg not in SOLD[part]:	# not on the part list: nextpnr takes it, one variant is enough
		return "a"
	return "abc" if led else "ab"


def main():
	if "--ice" in sys.argv:
		with open(os.path.join(ROOT, "tests", "parts", "list_ice.txt"), "w", newline="\n") as f:
			for p, q, sold in pairs():
				for v in ("ab" if sold else "a"):
					f.write("part_%s_%s_%s\n" % (p, q, v))
		return
	if "--list" in sys.argv:
		for p, q, s in pairs():
			print(p, q, "sold" if s else "unsold", PARTS[p][0], PARTS[p][1], len(db(PARTS[p][1])[0][q + (":4k" if p in ("lp4k", "hx4k") else "")]))
		return
	only = sys.argv[1:]
	n = 0
	for part, pkg, sold in pairs():
		for v in variants(part, pkg):
			name = "part_%s_%s_%s" % (part, pkg, v)
			if only and name not in only:
				continue
			d = os.path.join(ROOT, "designs", name)
			os.makedirs(d, exist_ok=True)
			t, p, c, _ = design(part, pkg, v)
			for fn, txt in (("part.v", t), ("pins.pcf", p), ("design.cfg", c)):
				fp = os.path.join(d, fn)
				if os.path.exists(fp) and open(fp, newline="").read() == txt:
					continue	# unchanged: keeps the date tests/parts/run.sh looks at
				with open(fp, "w", newline="\n") as f:
					f.write(txt)
			n += 1
	print("wrote", n)


if __name__ == "__main__":
	main()
