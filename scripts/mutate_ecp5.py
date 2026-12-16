#!/usr/bin/env python3
# mutate_ecp5.py <in.config> <out.config> <kind[:n]>   planted errors for the ECP5 checks (check.sh, equiv_ecp5.sh): edits the text
# configuration of the n-th (default 0) cell the kind applies to; ecppack then gives the wrong bitstream. Kinds:
#   none (a control), lut (all bits of a LUT inverted), lutbit (one reachable bit), pin (two LUT inputs swapped),
#   ffclk, ffclk2 (clock polarity of a tile with flip-flops: its first / a later one), ffset (REGSET), ffsd (D from the fabric M
#   instead of the LUT, or back), fflsr (LSR polarity), ffsr (SRMODE), ffce (clock enable polarity),
#   raminit (distributed RAM contents), ramwck (write clock polarity), ramrad, ramwad, ramwd (two read address / write address / write data
#   pins swapped), ebrinit (32 words of block RAM contents), ebrwm (WRITEMODE_A), ebrw (DATA_WIDTH_A), ebrrm (RESETMODE), ebrrst (RSTB
#   polarity), ebrclk (CLKA polarity), ebrce (CEB polarity), ebroce (OCEB polarity), ebrreg (REGMODE_B), ebrcs (CSDECODE_B), ebrpin (two routed inputs
#   swapped in the CIB), dspa (REG_INPUTA_CLK), dspb (REG_INPUTB_CLK), dsppipe (REG_PIPELINE_CLK), dspout (REG_OUTPUT_CLK), dspce (REG_PIPELINE_CE),
#   dsprst (REG_PIPELINE_RST), dsprm (RESETMODE), dsppin (two routed inputs swapped in the CIB), dsptie (a constant input flipped in the CIB).
#   Pads and other blocks: the names in BLOCK_KINDS (a setting changed), drop_dcc, drop_eclk (a setting removed), iolpin, pllpin, blockpin (two routed inputs swapped).
# A swap uses arcs the device has: ecppack aborts on any other, and most candidates are such, so at most MAX_PACK_TRIES are tried (about 1 s each). Exit 1 if
# no such cell, or none found within that limit ("no mutation"). Prints what it changed.
import os, re, resource, subprocess, sys, tempfile

MAX_PACK_TRIES = 60
tries = 0
try:	# 1 byte, not 0: the WSL crash handler is a pipe, which the kernel skips only for a limit of exactly 1
	resource.setrlimit(resource.RLIMIT_CORE, (1, 1))
except (ValueError, OSError):
	pass

src, dst, kind = sys.argv[1:4]
kind, _, nth = kind.partition(":")
nth = int(nth or 0)
L = open(src).read().split("\n")


def blocks():
	"""(start line, end line, header) of each .tile / .tile_group block"""
	idx = [i for i, l in enumerate(L) if l.startswith(".")] + [len(L)]
	return [(a, b, L[a]) for a, b in zip(idx, idx[1:])]


def write():
	open(dst, "w").write("\n".join(L))


def done(msg):
	write()
	print(msg)
	sys.exit(0)


def fail(msg):
	print(msg)
	sys.exit(1)


def enums(a, b):
	return {m.group(1): (i, m.group(2)) for i in range(a, b) for m in [re.match(r"(?:enum|word): (\S+) (\S+)", L[i])] if m}


def arcs(a, b):
	return {m.group(1): (i, m.group(2)) for i in range(a, b) for m in [re.match(r"arc: (\S+) (\S+)", L[i])] if m}


def setv(i, new):
	head, name, _ = L[i].split(None, 2)
	L[i] = f"{head} {name} {new}"


def packs():
	global tries
	tries += 1
	if tries > MAX_PACK_TRIES:
		fail(f"{kind}: no mutation found in {MAX_PACK_TRIES} ecppack tries")
	with tempfile.TemporaryDirectory() as d:
		p = os.path.join(d, "x.config")
		open(p, "w").write("\n".join(L))
		return subprocess.run([os.environ.get("ECPPACK", "/opt/lattice-oss/bin/ecppack"), p, os.path.join(d, "x.bit")],
							  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def swap_arcs(tile_re, sinks_list, what):
	"""swap the sources of two sinks in the n-th block that allows it"""
	n = nth
	for a, b, h in blocks():
		if not re.search(tile_re, h):
			continue
		ar = arcs(a, b)
		for s1, s2 in sinks_list(ar):
			if s1 not in ar or s2 not in ar or ar[s1][1] == ar[s2][1]:
				continue
			i, j = ar[s1][0], ar[s2][0]
			li, lj = L[i], L[j]
			L[i], L[j] = f"arc: {s1} {ar[s2][1]}", f"arc: {s2} {ar[s1][1]}"
			if packs():
				if n == 0:
					done(f"{what}: {h} {s1} <-> {s2}")
				n -= 1
			L[i], L[j] = li, lj
	fail(f"{what}: no such swap")


def plc_ff(pred=lambda a, b, e, ar: True):
	"""PLC2 blocks with flip-flops"""
	res = []
	for a, b, h in blocks():
		if ":PLC2" not in h:
			continue
		e, ar = enums(a, b), arcs(a, b)
		if any(re.fullmatch(r"SLICE.\.REG\d\.REGSET", k) for k in e) and pred(a, b, e, ar):
			res.append((a, b, h, e, ar))
	return res


def toggle(e, name, x, y):
	i, v = e[name]
	setv(i, y if v == x else x)
	return f"{name} {v}"


def dprams():
	res = []
	for a, b, h in blocks():
		e = enums(a, b)
		if ":PLC2" in h and any(k.endswith(".MODE") and v[1] == "DPRAM" for k, v in e.items()):
			res.append((a, b, h, e))
	return res


def group(prefix, pick=lambda bel, e: True):
	"""the n-th tile group with bels of that kind in use, the bel name and its enums"""
	n = nth
	for a, b, h in blocks():
		if not h.startswith(".tile_group"):
			continue
		e = enums(a, b)
		for k, v in e.items():
			if re.fullmatch(prefix + r"\d?(_\d)?\.MODE", k) and v[1] != "NONE" and pick(k.split(".")[0], e):
				if n == 0:
					return a, b, h, k.split(".")[0], e
				n -= 1
	fail(f"no {prefix} in use")


def flip_low(v):
	return v[:-1] + ("1" if v[-1] == "0" else "0")


def swap_two(x, y):
	return lambda v: y if v == x else x if v == y else None


BLOCK_KINDS = {	# setting (regular expression) -> function of its value
	"padtype": (r"PIO[A-D]\.BASE_TYPE", lambda v: v.replace("LVCMOS33", "LVCMOS25") if v.startswith(("OUTPUT", "BIDIR")) else None),
	"padtype_in": (r"PIO[A-D]\.BASE_TYPE", lambda v: v.replace("LVCMOS33", "LVCMOS25") if v.startswith("INPUT") else None),
	"paddir": (r"PIO[A-D]\.BASE_TYPE", lambda v: v.replace("OUTPUT", "INPUT") if v.startswith("OUTPUT") else None),
	"padbidir": (r"PIO[A-D]\.BASE_TYPE", lambda v: v.replace("BIDIR", "OUTPUT") if v.startswith("BIDIR") else None),
	"padpull": (r"PIO[A-D]\.PULLMODE", lambda v: {"UP": "DOWN", "DOWN": "UP", "NONE": "UP", "KEEPER": "NONE"}.get(v)),
	"padslew": (r"PIO[A-D]\.SLEWRATE", swap_two("SLOW", "FAST")),
	"paddrive": (r"PIO[A-D]\.DRIVE", lambda v: {"8": "4", "12": "8", "16": "12", "4": "8", "2": "4"}.get(v)),
	"vccio": (r"BANK\.VCCIO", lambda v: "2V5" if v != "2V5" else "3V3"),
	"ioldata": (r"PIO[A-D]\.DATAMUX_\w+", swap_two("IOLDO", "PADDO")),
	"ioltri": (r"PIO[A-D]\.TRIMUX_TSREG", swap_two("IOLTO", "PADDT")),
	"iolmode": (r"IOLOGIC[A-D]\.MODE", lambda v: {"IDDRX1_ODDRX1": "IREG_OREG", "IREG_OREG": "IDDRX1_ODDRX1", "IDDRXN": "IREG_OREG", "ODDRXN": "IREG_OREG", "MIDDRX_MODDRX": "IREG_OREG"}.get(v)),
	"ioltshx": (r"IOLOGIC[A-D]\.MTDDRX\.MODE", lambda v: {"MTSHX2": "NONE"}.get(v)),	# the tristate gearbox off: the pad's enable from its T wire
	"iolgear": (r"IOLOGIC[A-D]\.(IDDRXN|ODDRXN)\.MODE", lambda v: {"IDDRX2": "IDDR71", "IDDR71": "IDDRX2", "ODDRX2": "ODDR71", "ODDR71": "ODDRX2"}.get(v)),
	"iolclki": (r"IOLOGIC[A-D]\.CLKIMUX", swap_two("CLK", "INV")),
	"iolclko": (r"IOLOGIC[A-D]\.CLKOMUX", swap_two("CLK", "INV")),
	"iolce": (r"IOLOGIC[A-D]\.CE[IO]MUX", lambda v: {"1": "CEMUX", "CEMUX": "1"}.get(v)),
	"iollsr": (r"IOLOGIC[A-D]\.LSR[IO]MUX", lambda v: {"0": "LSRMUX", "LSRMUX": "0"}.get(v)),
	"iolreg": (r"IOLOGIC[A-D]\.(FF|OUTREG|TSREG)\.REGSET", swap_two("SET", "RESET")),
	"iolsr": (r"IOLOGIC[A-D]\.SRMODE", swap_two("ASYNC", "LSR_OVER_CE")),
	"iolgsr": (r"IOLOGIC[A-D]\.GSR", swap_two("ENABLED", "DISABLED")),
	"ioldel": (r"IOLOGIC[A-D]\.DELAY\.DEL_VALUE", flip_low),
	"ioloutdel": (r"IOLOGIC[A-D]\.DELAY\.OUTDEL", swap_two("ENABLED", "DISABLED")),
	"plldiv": (r"CLK(I|FB|OP|OS|OS2|OS3)_DIV", flip_low),
	"pllphase": (r"CLKO[PS]\d?_[CF]PHASE", flip_low),
	"pllfb": (r"FEEDBK_PATH", swap_two("CLKOP", "CLKOS")),
	"pllen": (r"CLKO(P|S|S2|S3)_ENABLE", swap_two("ENABLED", "DISABLED")),
	"pllmux": (r"OUTDIVIDER_MUX[ABCD]", lambda v: "REFCLK" if v.startswith("DIV") else None),
	"pllrst": (r"PLLRST_ENA", swap_two("ENABLED", "DISABLED")),
	"oscdiv": (r"OSC\.DIV", lambda v: str(int(v) // 2 or 1)),
	"dcuword": (r"DCU\.D_TX_VCO_CK_DIV", flip_low),
	"aluword": (r"ALU54_\d\.MASK01", flip_low),
	"clkdiv": (r"CLKDIV_[LR]\d\.DIV", lambda v: "3.5" if v != "3.5" else "2.0"),
	"dcsmode": (r"DCS\d\.DCSMODE", lambda v: "NEG" if v != "NEG" else "POS"),
	"gsrmode": (r"GSR\.GSRMODE", swap_two("ACTIVE_LOW", "ACTIVE_HIGH")),
	"gsrsync": (r"GSR\.SYNCMODE", swap_two("ASYNC", "SYNC")),
	"jtager": (r"JTAG\.ER[12]", swap_two("ENABLED", "DISABLED")),
	"ffgsr": (r"SLICE[A-D]\.GSR", swap_two("ENABLED", "DISABLED")),
	"ramwre": (r"SLICEA\.WREMUX", swap_two("WRE", "INV")),
	"ddrdllgsr": (r"DDRDLL\.GSR", swap_two("ENABLED", "DISABLED")),
	"ddrdllmax": (r"DDRDLL\.FORCE_MAX_DELAY", swap_two("NO", "YES")),
	"dqsadj": (r"DQS\.DQS_LI_DEL_ADJ", swap_two("PLUS", "MINUS")),
	"dqsval": (r"DQS\.DQS_LI_DEL_VAL", flip_low),
	"dllval": (r"DLLDEL_\d+\.DEL_VAL", flip_low),
	"dlladj": (r"DLLDEL_\d+\.DEL_ADJ", swap_two("PLUS", "MINUS")),
	"sedfreq": (r"SED\.CLK_FREQ", lambda v: "2.4" if v != "2.4" else "4.8"),
	"sedalways": (r"SED\.CHECKALWAYS", swap_two("DISABLED", "ENABLED")),
	"pcsgsr": (r"PCSCLKDIV\d\.GSR", swap_two("ENABLED", "DISABLED")),
}


if kind == "none":	# a control: the unchanged configuration must pass both checks
	done("no change")
elif kind in ("lut", "lutbit"):
	n = nth
	for a, b, h in blocks():
		if ":PLC2" not in h:
			continue
		e = enums(a, b)
		for k, (i, v) in e.items():
			m = re.fullmatch(r"(SLICE.)\.K(\d)\.INIT", k)
			if not m or e.get(m.group(1) + ".MODE", (0, "LOGIC"))[1] != "LOGIC" or v in ("0" * 16, "1" * 16):
				continue
			if n:
				n -= 1
				continue
			if kind == "lut":
				setv(i, "".join("1" if c == "0" else "0" for c in v))
				done(f"inverted {h} {k}")
			tied = [e.get(f"{m.group(1)}.{p}{m.group(2)}MUX", (0, ""))[1] == "1" for p in "ABCD"]
			for x in range(16):
				if all((x >> q) & 1 for q in range(4) if tied[q]):
					c = v[15 - x]
					setv(i, v[:15 - x] + ("1" if c == "0" else "0") + v[16 - x:])
					done(f"flipped bit {x} of {h} {k}")
	fail("no LUT")
elif kind == "pin":
	swap_arcs(r":PLC2", lambda ar: [(p + d, q + d) for d in "01234567" for p, q in (("A", "B"), ("A", "C"), ("B", "C"), ("A", "D"), ("B", "D"), ("C", "D"))], "LUT inputs")
elif kind in ("ffclk", "ffclk2"):
	c = plc_ff()
	if not c:
		fail("no flip-flops")
	a, b, h, e, ar = c[(nth + (len(c) // 2 if kind == "ffclk2" else 0)) % len(c)]
	done(f"{h}: " + ", ".join(toggle(e, k, "CLK", "INV") for k in ("CLK0.CLKMUX", "CLK1.CLKMUX") if k in e))
elif kind == "ffset":
	c = plc_ff()
	a, b, h, e, ar = c[nth % len(c)]
	k = next(k for k in e if k.endswith(".REGSET"))
	done(f"{h}: " + toggle(e, k, "RESET", "SET"))
elif kind == "ffsd":
	c = plc_ff()
	a, b, h, e, ar = c[nth % len(c)]
	k = next(k for k in e if re.fullmatch(r"SLICE.\.REG\d\.SD", k))
	done(f"{h}: " + toggle(e, k, "0", "1"))
elif kind in ("fflsr", "ffsr"):
	c = plc_ff(lambda a, b, e, ar: "LSR0" in ar or "LSR1" in ar)
	if not c:
		fail("no flip-flop with a routed LSR")
	a, b, h, e, ar = c[nth % len(c)]
	s = "LSR0" if "LSR0" in ar else "LSR1"
	done(f"{h}: " + (toggle(e, s + ".LSRMUX", "LSR", "INV") if kind == "fflsr" else toggle(e, s + ".SRMODE", "LSR_OVER_CE", "ASYNC")))
elif kind == "ffce":
	c = plc_ff(lambda a, b, e, ar: any(k.endswith(".CEMUX") and v[1] == "CE" for k, v in e.items()))
	if not c:
		fail("no flip-flop with a clock enable")
	a, b, h, e, ar = c[nth % len(c)]
	k = next(k for k, v in e.items() if k.endswith(".CEMUX") and v[1] == "CE")
	done(f"{h}: " + toggle(e, k, "CE", "INV"))
elif kind == "raminit":
	c = dprams()
	if not c:
		fail("no distributed RAM")
	a, b, h, e = c[nth % len(c)]
	k = next(k for k in e if re.fullmatch(r"SLICE[AB]\.K\d\.INIT", k))
	i, v = e[k]
	setv(i, v[:7] + ("1" if v[7] == "0" else "0") + v[8:])
	done(f"{h}: a bit of {k}")
elif kind == "ramwck":
	c = dprams()
	if not c:
		fail("no distributed RAM")
	a, b, h, e = c[nth % len(c)]
	done(f"{h}: " + toggle(e, "CLK1.CLKMUX", "CLK", "INV"))
elif kind in ("ramrad", "ramwad", "ramwd"):
	tile = ":PLC2"
	sets = {"ramrad": ["0", "1", "2", "3"], "ramwad": ["4"], "ramwd": ["5"]}[kind]
	want = {h for _, _, h, _ in dprams()}
	if not want:
		fail("no distributed RAM")
	n = nth
	for a, b, h in blocks():
		if h not in want:
			continue
		ar = arcs(a, b)
		for d in sets:
			for p, q in (("A", "B"), ("A", "C"), ("A", "D"), ("B", "C"), ("B", "D"), ("C", "D")):
				if p + d in ar and q + d in ar and ar[p + d][1] != ar[q + d][1]:
					i, j = ar[p + d][0], ar[q + d][0]
					li, lj = L[i], L[j]
					L[i], L[j] = f"arc: {p + d} {ar[q + d][1]}", f"arc: {q + d} {ar[p + d][1]}"
					if packs():
						if n == 0:
							done(f"{kind}: {h} {p + d} <-> {q + d}")
						n -= 1
					L[i], L[j] = li, lj
	fail(f"{kind}: no such swap")
elif kind == "ebrinit":
	starts = [i for i, l in enumerate(L) if l.startswith(".bram_init")]
	if not starts:
		fail("no block RAM contents")
	s = starts[nth % len(starts)] + 1
	words = []
	i = s
	while i < len(L) and L[i] and not L[i].startswith("."):
		words.append(i)
		i += 1
	flat = [(i, w) for i in words for w in range(len(L[i].split()))]
	for q in range(32):
		i, w = flat[q * len(flat) // 32 + 3]
		t = L[i].split()
		t[w] = "%03x" % (int(t[w], 16) ^ 0x021)
		L[i] = " ".join(t)
	done(f"32 words of {L[s - 1]}")
elif kind in ("ebrwm", "ebrw", "ebrrm", "ebrrst", "ebrclk", "ebrce", "ebroce", "ebrreg", "ebrcs"):
	a, b, h, bel, e = group("EBR")
	if kind == "ebrwm":
		k = bel + ".DP16KD.WRITEMODE_A"
		if k not in e:
			fail("no DP16KD")
		i, v = e[k]
		setv(i, {"NORMAL": "WRITETHROUGH", "WRITETHROUGH": "READBEFOREWRITE", "READBEFOREWRITE": "NORMAL"}[v])
		done(f"{h}: {k} {v}")
	elif kind == "ebrw":
		k = bel + ".DP16KD.DATA_WIDTH_A"
		if k not in e:
			fail("no DP16KD")
		i, v = e[k]
		setv(i, {"1": "2", "2": "4", "4": "9", "9": "18", "18": "9"}[v])
		done(f"{h}: {k} {v}")
	elif kind == "ebrrm":
		done(f"{h}: " + toggle(e, bel + ".RESETMODE", "SYNC", "ASYNC"))
	elif kind == "ebrcs":
		i, v = e[bel + ".CSDECODE_B"]
		setv(i, v[:-1] + ("1" if v[-1] == "0" else "0"))
		done(f"{h}: {bel}.CSDECODE_B {v}")
	elif kind == "ebrreg":
		done(f"{h}: " + toggle(e, bel + ".REGMODE_B", "NOREG", "OUTREG"))
	else:
		sig = {"ebrrst": "RSTB", "ebrclk": "CLKA", "ebrce": "CEB", "ebroce": "OCEB"}[kind]
		done(f"{h}: " + toggle(e, f"{bel}.{sig}MUX", sig, "INV"))
elif kind == "ebrpin":
	swap_arcs(r"CIB_EBR", lambda ar: [(p + d, q + d) for d in "01234567" for p, q in (("JA", "JB"), ("JA", "JC"), ("JB", "JC"), ("JA", "JD"), ("JB", "JD"), ("JC", "JD"))] +
			  [("J" + p + c, "J" + p + d) for p in "ABCD" for c in "0123" for d in "4567"], "EBR inputs")
elif kind == "dsppin":
	swap_arcs(r"CIB_DSP", lambda ar: [(p + d, q + d) for d in "01234567" for p, q in (("JA", "JB"), ("JA", "JC"), ("JB", "JC"), ("JA", "JD"), ("JB", "JD"), ("JC", "JD"))] +
			  [("J" + p + c, "J" + p + d) for p in "ABCD" for c in "0123" for d in "4567"], "DSP inputs")
elif kind == "dsptie":
	n = nth
	for a, b, h in blocks():
		if "CIB_DSP" not in h:
			continue
		for k, (i, v) in enums(a, b).items():
			if re.fullmatch(r"CIB\.J[A-D]\dMUX", k) and v in "01":
				if n == 0:
					setv(i, "1" if v == "0" else "0")
					done(f"{h}: {k} {v}")
				n -= 1
	fail("no constant in a DSP's CIB")
elif kind in ("dspa", "dspb", "dsppipe", "dspout", "dspce", "dsprst", "dsprm"):
	a, b, h, bel, e = group("MULT18", lambda bel, e: e.get(bel + ".MODE", (0, ""))[1] == "MULT18X18D")
	if kind == "dsprm":
		done(f"{h}: " + toggle(e, bel + ".RESETMODE", "SYNC", "ASYNC"))
	k = bel + {"dspa": ".REG_INPUTA_CLK", "dspb": ".REG_INPUTB_CLK", "dsppipe": ".REG_PIPELINE_CLK", "dspout": ".REG_OUTPUT_CLK",
			   "dspce": ".REG_PIPELINE_CE", "dsprst": ".REG_PIPELINE_RST"}[kind]
	if k not in e:
		fail(f"no {k}")
	i, v = e[k]
	new = {"NONE": "CLK0", "CLK0": "NONE", "CLK1": "NONE", "CE0": "CE1", "CE1": "CE0", "CE2": "CE3", "CE3": "CE2", "RST0": "RST1", "RST1": "RST0", "RST2": "RST3", "RST3": "RST2"}.get(v, "NONE")
	setv(i, new)
	done(f"{h}: {k} {v} -> {new}")
elif kind in BLOCK_KINDS:	# a setting of a pad or a block: the n-th line it applies to
	rx, new = BLOCK_KINDS[kind]
	n = nth
	for a, b, h in blocks():
		for i in range(a, b):
			m = re.match(r"(enum|word): (\S+) (\S+)", L[i])
			if not m or not re.fullmatch(rx, m.group(2)):
				continue
			v = new(m.group(3))
			if v is None or v == m.group(3):
				continue
			if n:
				n -= 1
				continue
			setv(i, v)
			done(f"{h}: {m.group(2)} {m.group(3)} -> {v}")
	fail(f"{kind}: no such setting")
elif kind in ("drop_dcc", "drop_eclk"):	# the block's own setting removed: an unstoppable clock
	rx = {"drop_dcc": r"DCC_\w+\.MODE", "drop_eclk": r"\w*ECLKSYNC\d\w*\.MODE"}[kind]
	for a, b, h in blocks():
		for i in range(a, b):
			m = re.match(r"enum: (\S+) (\S+)", L[i])
			if m and re.fullmatch(rx, m.group(1)):
				del L[i]
				done(f"{h}: {m.group(1)} removed")
	fail(f"{kind}: no such setting")
elif kind in ("iolpin", "pllpin", "blockpin"):
	rx = {"iolpin": r":(PIC[TBLR]\d|EFB\d_PICB\d|SPICB\d|PICL\d|PICR\d)", "pllpin": r":CIB_PLL", "blockpin": r":(CIB_EFB|CIB_LR|CIB_PLL|VCIB_DCU|CIB_DCU|ECLK_|DDRDLL|BMID|TMID|LMID|RMID)"}[kind]
	swap_arcs(rx, lambda ar: [(x, y) for x in sorted(ar) for y in sorted(ar) if x < y and x.startswith("J") and y.startswith("J")], kind)
else:
	fail(f"unknown kind {kind}")
