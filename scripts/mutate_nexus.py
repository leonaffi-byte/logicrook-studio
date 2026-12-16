#!/usr/bin/env python3
# mutate_nexus.py <kind> <in.fasm> <out.fasm> [n] [--db DIR]   (Nexus) plants one error in nextpnr's text configuration, for the test that check_nexus.sh fails on it
# (packed with prjoxide; run_mutants_nexus.sh). <n> picks the place; exit 1 with a message when the kind has nothing to change in this design.
# Slices: lut (invert a LUT), lut1 (flip one bit of a LUT), ccu2 (carry injection), sd (flip-flop takes M instead of DI, or back), regset (set or reset value), cemux, clkmux,
# lsrmux (polarity), srmode (sync or async reset), ramk (a bit of a LUT RAM's start value), ramwre (LUT RAM write enable inverted).
# Routing: arc (one LUT input moved to another source of the same mux), arcdel (one LUT input's pip taken away), arcdsp (a multiplier operand's pip taken away).
# Pads: iobase (output pad made an input), tmux (output enable no longer tied active).
# EBR: ebr_init (one word changed), ebr_widthw, ebr_widthr, ebr_reset, ebr_clk, ebr_ce, ebr_we (polarity), ebr_cs (chip select decode), ebr_outreg, ebr_mode.
# Large RAM: lram_init (one bit of the start contents), lram_ctl (clock, write enable or reset polarity, reset mode, reset release), lram_fix (a setting nextpnr never changes, or one it never writes).
# DSP: dsp_in (input register on or off), dsp_out (output register on or off), dsp_reset (sync or async), dsp_rstmux, dsp_cemux, dsp_clk (polarity), dsp_lane (a lane setting nextpnr never writes), dsp_wide (a wide multiplier's summing settings), dsp_m18on (MULT18 on under a MULT9X9), dsp_pre (pre-adder off, its carry, its C register),
#      acc_mode (an accumulator's mode or bypass), acc_reg (one of its register stages), acc_ctl (its clock, enable, reset muxes, reset mode), acc_fix (a setting nextpnr never changes).
# Clock: dcs_mode (the clock switch's mode: another static one, or a dynamic one), dcc (the clock buffer's enable feature cleared), osc_div (a bit of the oscillator divider), osc_enum (an oscillator enable), pll_word (a bit of a PLL divider word), pll_enum (a PLL enable setting), pll_fb (the PLL feedback mux).
import os, re, sys

args = [a for a in sys.argv[1:]]
db = "/root/par/machxo-nexus/prjoxide/database/LIFCL"
if "--db" in args:
	i = args.index("--db")
	db = args[i + 1]
	del args[i:i + 2]
kind, src, dst = args[:3]
n = int(args[3]) if len(args) > 3 else 0
lines = open(src).read().split("\n")


def pick(idx):
	if not idx:
		sys.exit(f"mutate_nexus.py: nothing to mutate for {kind}")
	return idx[n % len(idx)]


def where(pat):
	r = re.compile(pat)
	return [i for i, l in enumerate(lines) if r.search(l)]


def swap(pat, table, keep=None):
	"""each place: one line, its value replaced by the other in the table; every copy of the line in the configuration is changed. keep: only lines it accepts"""
	idx = [i for i in where(pat) if keep is None or keep(lines[i])]
	seen, places = set(), []
	for i in idx:
		if lines[i] not in seen:
			seen.add(lines[i])
			places.append(i)
	i = pick(places)
	old = lines[i]
	k, v = old.rsplit(".", 1)
	new = k + "." + table[v]
	for j, l in enumerate(lines):
		if l == old:
			lines[j] = new


def drop(pat):
	idx = sorted(set(lines[i] for i in where(pat)))
	if not idx:
		sys.exit(f"mutate_nexus.py: nothing to mutate for {kind}")
	old = idx[n % len(idx)]
	for j, l in enumerate(lines):
		if l == old:
			lines[j] = "# planted: " + l


def invert_word(i, mask=None):
	m = re.fullmatch(r"(.*\[\d+:0\] = \d+'b)([01]+)", lines[i])
	v = m.group(2)
	if mask is None:
		v = "".join("1" if c == "0" else "0" for c in v)
	else:
		p = mask % len(v)
		v = v[:p] + ("1" if v[p] == "0" else "0") + v[p + 1:]
	lines[i] = m.group(1) + v


def live_lsr(l):
	"""a flip-flop line in a slice whose reset is a routed signal: what REGSET and SRMODE do shows only there"""
	m = re.match(r"(.*\.SLICE[A-D])\.", l)
	return m is not None and m.group(1) + ".LSRMUX.LSR" in LSR


def used_lane(l):
	"""a line of a DSP lane that is in use: nextpnr writes the unused lanes' defaults too, and a change there does nothing"""
	m = re.match(r"(.*?)\.(MULT9_[LH]\d|PREADD9_[LH]\d|REG18_[LH]\d_\d)\.", l)
	return m is not None and f"{m.group(1)}.{m.group(2)}" in LANES


def reg_lane(l):
	"""a line of a DSP lane whose register is in use: its clock, enable and reset do nothing when the lane bypasses it"""
	m = re.match(r"(.*?)\.(MULT9_[LH]\d|PREADD9_[LH]\d|REG18_[LH]\d_\d)\.", l)
	return m is not None and f"{m.group(1)}.{m.group(2)}" in REGS


REGS = {re.sub(r"\.(REGBYPSA1|REGBYPSBR0|REGBYPS)\.REGISTER$", "", l) for l in lines if re.search(r"\.(MULT9_[LH]\d\.REGBYPSA1|PREADD9_[LH]\d\.REGBYPSBR0|REG18_[LH]\d_\d\.REGBYPS)\.REGISTER$", l)}
LSR = {l for l in lines if l.endswith(".LSRMUX.LSR")}
LANES = {re.sub(r"\.MODE\.\w+_CORE$", "", l) for l in lines if re.search(r"\.(MULT9_[LH]\d|PREADD9_[LH]\d|REG18_[LH]\d_\d)\.MODE\.\w+_CORE$", l)}


def ram_slices():
	"""the tiles with a LUT RAM write port"""
	return {lines[i].split(".")[0] for i in where(r"\.SLICEC\.MODE\.RAMW$")}


if kind == "lut":
	i = pick([i for i in where(r"\.SLICE[A-D]\.K[01]\.INIT\[15:0\] = 16'b") if len(set(lines[i].rsplit("b", 1)[1])) == 2])
	invert_word(i)
elif kind == "lut1":
	i = pick([i for i in where(r"\.SLICE[A-D]\.K[01]\.INIT\[15:0\] = 16'b") if len(set(lines[i].rsplit("b", 1)[1])) == 2])
	invert_word(i, n * 7 + 3)
elif kind == "ccu2":
	drop(r"\.SLICE[A-D]\.CCU2\.INJECT\.NO$")
elif kind == "sd":
	swap(r"\.SLICE[A-D]\.REG[01]\.SEL\.(DL|DF)$", {"DL": "DF", "DF": "DL"})
elif kind == "regset":
	swap(r"\.SLICE[A-D]\.REG[01]\.REGSET\.(SET|RESET)$", {"SET": "RESET", "RESET": "SET"}, live_lsr)
elif kind == "cemux":
	swap(r"\.SLICE[A-D]\.CEMUX\.(CE|INV)$", {"CE": "INV", "INV": "CE"})
elif kind == "clkmux":
	swap(r"\.SLICE[A-D]\.CLKMUX\.CLK$", {"CLK": "INV"})
elif kind == "lsrmux":
	swap(r"\.SLICE[A-D]\.LSRMUX\.(LSR|INV)$", {"LSR": "INV", "INV": "LSR"})
elif kind == "srmode":
	swap(r"\.SLICE[A-D]\.SRMODE\.(LSR_OVER_CE|ASYNC)$", {"LSR_OVER_CE": "ASYNC", "ASYNC": "LSR_OVER_CE"}, live_lsr)
elif kind == "ramk":
	t = ram_slices()
	i = pick([i for i in where(r"\.SLICE[AB]\.K[01]\.INIT\[15:0\] = 16'b") if lines[i].split(".")[0] in t])
	invert_word(i, n)
elif kind == "ramwre":
	t = ram_slices()
	idx = [i for i in where(r"\.SLICEC\.LSRMUX\.(LSR|INV)$") if lines[i].split(".")[0] in t]
	i = pick(idx)
	k, v = lines[i].rsplit(".", 1)
	lines[i] = k + "." + {"LSR": "INV", "INV": "LSR"}[v]
elif kind in ("arc", "arcdel", "arcdsp"):
	if kind == "arcdsp":
		drop(r"\.PIP\.J[AB]\d+_(MULT9|PREADD9)_CORE_\w+\.")
	elif kind == "arcdel":
		drop(r"__PLC\.PIP\.J[ABCD][0-7]\.")
	else:
		sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
		import nexus_vlog
		tt = nexus_vlog.load_tiletype(db, "PLC")
		i = pick(where(r"__PLC\.PIP\.J[ABCD][0-7]\."))
		tile, _, to, frm = lines[i].split(".")
		opts = [f.replace(":", "__") for f, bits in tt["pips"].get(to.replace("__", ":"), []) if bits and f.replace(":", "__") != frm]
		if not opts:
			sys.exit(f"mutate_nexus.py: no other source for {to}")
		lines[i] = f"{tile}.PIP.{to}.{opts[n % len(opts)]}"
elif kind == "iobase":
	idx = where(r"\.PIO[AB]\.(SEIO18\.)?BASE_TYPE\.OUTPUT_\w+$")
	i = pick(idx)
	lines[i] = lines[i].replace("OUTPUT_", "INPUT_")
elif kind == "tmux":
	swap(r"\.PIO[AB]\.TMUX\.(INV)$", {"INV": "T"})
elif kind == "ebr_init":
	# the lowest set bit of a nonzero INITVAL flipped; hex as Yosys writes it, binary (a Verilog number given by hand, nextpnr patch 0006)
	i = pick([i for i in where(r"^IP_EBR_WID\d+\.INITVAL_\w+\[\d+:0\] = \d+'[hb]") if re.search(r"'[hb]0*[1-9a-fA-F]", lines[i])])
	m = re.fullmatch(r"(.*'([hb]))([0-9a-fA-F]+)", lines[i])
	v = m.group(3)
	p = len(v) - 1 - next(k for k, c in enumerate(reversed(v)) if c != "0")
	lines[i] = m.group(1) + v[:p] + ("%x" % (int(v[p], 16) ^ 1)) + v[p + 1:]
elif kind == "ebr_widthw":
	swap(r"\.EBR\d\.\w+\.DATA_WIDTH_(W|A)\.X\d+$", {"X1": "X2", "X2": "X4", "X4": "X9", "X9": "X18", "X18": "X9", "X36": "X18"})
elif kind == "ebr_widthr":
	swap(r"\.EBR\d\.\w+\.DATA_WIDTH_(R|B)\.X\d+$", {"X1": "X2", "X2": "X4", "X4": "X9", "X9": "X18", "X18": "X9", "X36": "X18"})
elif kind == "ebr_reset":
	swap(r"\.EBR\d\.\w+\.RESETMODE(_[AB])?\.(SYNC|ASYNC)$", {"SYNC": "ASYNC", "ASYNC": "SYNC"})
elif kind == "ebr_clk":
	swap(r"\.EBR\d\.DP16K_MODE\.CLK[AB]MUX\.CLK[AB]$", {"CLKA": "INV", "CLKB": "INV"})
elif kind == "ebr_ce":
	swap(r"\.EBR\d\.DP16K_MODE\.CE[AB]MUX\.(CE[AB]|INV)$", {"CEA": "INV", "CEB": "INV", "INV": "CEA"})
elif kind == "ebr_we":
	i = pick(where(r"\.EBR\d\.DP16K_MODE\.WE[AB]MUX\.(WE[AB]|INV)$"))
	k, v = lines[i].rsplit(".", 1)
	lines[i] = k + "." + ("INV" if v != "INV" else k.rsplit(".", 1)[1].replace("MUX", ""))
elif kind == "ebr_cs":
	i = pick(where(r"\.EBR\d\.\w+\.CSDECODE_\w+\[2:0\] = 3'b"))
	invert_word(i, 2)
elif kind == "ebr_outreg":
	swap(r"\.EBR\d\.\w+\.OUTREG(_[AB])?\.(BYPASSED|USED)$", {"BYPASSED": "USED", "USED": "BYPASSED"})
elif kind == "ebr_mode":
	i = pick(where(r"\.EBR\d\.MODE\.(PDPSC16K|PDP16K|DP16K)_MODE$"))
	lines[i] = re.sub(r"(PDPSC16K|PDP16K|DP16K)_MODE$", lambda m: "DP16K_MODE" if m.group(1) != "DP16K" else "PDP16K_MODE", lines[i])
elif kind == "dsp_in":
	swap(r"\.(MULT9_[LH]\d\.REGBYPSA1|PREADD9_[LH]\d\.REGBYPSBR0)\.(REGISTER|BYPASS)$", {"REGISTER": "BYPASS", "BYPASS": "REGISTER"})
elif kind == "dsp_out":
	swap(r"\.REG18_[LH]\d_\d\.REGBYPS\.(REGISTER|BYPASS)$", {"REGISTER": "BYPASS", "BYPASS": "REGISTER"})
elif kind == "dsp_reset":
	swap(r"\.(MULT9|PREADD9|REG18)_[LH]\d(_\d)?\.RESET\.(SYNC|ASYNC)$", {"SYNC": "ASYNC", "ASYNC": "SYNC"})
elif kind == "dsp_rstmux":
	idx = [i for i in where(r"\.(MULT9_[LH]\d\.RSTAMUX\.(RSTA|INV)|PREADD9_[LH]\d\.RSTBMUX\.(RSTB|INV)|REG18_[LH]\d_\d\.RSTPMUX\.(RSTP|INV))$") if reg_lane(lines[i])]
	i = pick(idx)
	k, v = lines[i].rsplit(".", 1)
	lines[i] = k + "." + ("INV" if v != "INV" else k.rsplit(".", 1)[1].replace("MUX", ""))
elif kind == "dsp_cemux":
	idx = [i for i in where(r"\.(MULT9_[LH]\d\.CEAMUX\.(CEA|INV)|REG18_[LH]\d_\d\.CEPMUX\.(CEP|INV))$") if reg_lane(lines[i])]
	i = pick(idx)
	k, v = lines[i].rsplit(".", 1)
	lines[i] = k + "." + ("INV" if v != "INV" else k.rsplit(".", 1)[1].replace("MUX", ""))
elif kind == "dsp_clk":
	swap(r"\.(MULT9_[LH]\d|PREADD9_[LH]\d|REG18_[LH]\d_\d)\.CLKMUX\.CLK$", {"CLK": "INV"}, reg_lane)
elif kind == "dsp_lane":
	swap(r"\.MULT9_[LH]\d\.BYPASS_MULT9\.USED$", {"USED": "BYPASS"}, used_lane)
elif kind == "dsp_wide":
	# a wide multiplier's summing: MULT36 off, a MULT18X36 off, its MULT36 link off, or its half (lower) taken away
	drop(r"\.(MULT36\.MULT36X36\.ENABLED|MULT18X36_\d\.(MULT18X36\.ENABLED|MULT36\.ENABLED|MULT36X36H\.USED_AS_LOWER_BIT_GENERATION))$")
elif kind == "dsp_m18on":
	# a MULT9X9's lane: its MULT18 switched on, as if it were half of an 18 x 18
	idx = [i for i in where(r"^R\d+C\d+_MULT9_[LH]\d\.MULT9_[LH]\d\.MODE\.MULT9_CORE$")]
	cand = []
	for i in idx:
		m = re.match(r"^(R\d+C\d+)_MULT9_[LH](\d)\.", lines[i])
		on = f"{m.group(1)}_MULT18_{m.group(2)}.MULT18_{m.group(2)}.MULT18X18.ENABLED"
		if on not in lines and on not in cand:
			cand.append(on)
	lines.append(cand[n % len(cand)] if cand else sys.exit(f"mutate_nexus.py: nothing to mutate for {kind}"))
elif kind == "dsp_pre":
	# the pre-adder: switched off, its carry from the L half cut or added, or its C register on or off (lanes with the pre-adder on)
	swap(r"\.PREADD9_[LH]\d\.(BYPASS_PREADD9\.USED|PREADDCAS_EN\.(ENABLED|DISABLED)|REGBYPSBL\.(REGISTER|BYPASS))$",
		{"USED": "BYPASS", "ENABLED": "DISABLED", "DISABLED": "ENABLED", "REGISTER": "BYPASS", "BYPASS": "REGISTER"},
		lambda l: re.match(r"(.*?)\.(PREADD9_[LH]\d)\.", l) and f"{re.match(r'(.*?)[.](PREADD9_[LH][0-9])[.]', l).group(1)}.{re.match(r'(.*?)[.](PREADD9_[LH][0-9])[.]', l).group(2)}.BYPASS_PREADD9.USED" in lines)
elif kind in ("acc_mode", "acc_reg", "acc_ctl", "acc_fix"):
	# the accumulator (ACC54s in use only): its mode or bypass, a register stage on or off, a clock / enable / reset mux or the reset mode, a setting nextpnr never changes
	used = lambda l: re.match(r"(R\d+C\d+_ACC54_\d\.ACC54_\d)\.", l) is not None and re.match(r"(R\d+C\d+_ACC54_\d\.ACC54_\d)\.", l).group(1) + ".ACCUBYPS.USED" in lines
	if kind == "acc_mode":
		swap(r"\.ACC54_\d\.(ACCUMODE\.MODE[47]|ACCUBYPS\.USED)$", {"MODE4": "MODE7", "MODE7": "MODE4", "USED": "BYPASS"})
	elif kind == "acc_reg":
		swap(r"\.ACC54_\d\.(CREGBYPS[12]|ADDSUBSIGNREGBYPS[12]|LOADREGBYPS[12]|CINREGBYPS[12]|M9ADDSUBREGBYPS[12]|OUTREGBYPS)\.(REGISTER|BYPASS)$",
			{"REGISTER": "BYPASS", "BYPASS": "REGISTER"}, used)
	elif kind == "acc_ctl":
		# a mux: its pin inverted, or an inverted one back to the pin; the clock inverted; the reset mode
		i = pick([i for i in where(r"\.ACC54_\d\.(CLKMUX\.CLK|(CE|RST)\w*MUX\.(CE\w*|RST\w*|INV)|RESET\.(SYNC|ASYNC))$") if used(lines[i])])
		k, v = lines[i].rsplit(".", 1)
		new = {"CLK": "INV", "SYNC": "ASYNC", "ASYNC": "SYNC"}.get(v, "INV" if v != "INV" else k.rsplit(".", 1)[1].replace("MUX", ""))
		old = lines[i]
		lines[:] = [k + "." + new if l == old else l for l in lines]
	else:
		swap(r"\.ACC54_\d\.(ADDSUB_CTRL\.ADD_ADD_CTRL_54_BIT_ADDER|M9ADDSUB_CTRL\.ADDITION|SIGN\.DISABLED|CREGBYPS3\.BYPASS|OUTREGBYPS\.BYPASS|CONSTSEL\.BYPASS)$",
			dict(ADD_ADD_CTRL_54_BIT_ADDER="ADD_SUB_CTRL_54_BIT_ADDER", ADDITION="SUBTRACTION", DISABLED="ENABLED", BYPASS="REGISTER"),
			lambda l: used(l) and not l.endswith("OUTREGBYPS.BYPASS") and not l.endswith("CONSTSEL.BYPASS"))
elif kind == "lram_init":
	# bit 0 of one 40-bit slot (ten hex digits) of one INITVAL: a word of the start contents
	i = pick(where(r"^IP_LRAM_CORE_\w+\.INITVAL_\w+\[5119:0\] = 5120'[hb][0-9a-fA-F]+$"))
	m = re.fullmatch(r"(.*'([hb]))([0-9a-fA-F]+)", lines[i])
	v = m.group(3)
	p = len(v) - 1 - (10 if m.group(2) == "h" else 40) * ((n * 37) % 128)	# binary: 40 digits a slot
	lines[i] = m.group(1) + v[:p] + ("%x" % (int(v[p], 16) ^ 1)) + v[p + 1:]
elif kind == "lram_ctl":
	i = pick(where(r"\.LRAM\d\.(CLKMUX\.CLK|(WE|RST)[AB]MUX\.(WE[AB]|RST[AB]|INV)|RESETMODE\.(SYNC|ASYNC)|ASYNC_RST_RELEASE\.(SYNC|ASYNC))$"))
	k, v = lines[i].rsplit(".", 1)
	lines[i] = k + "." + {"CLK": "INV", "SYNC": "ASYNC", "ASYNC": "SYNC"}.get(v, "INV" if v != "INV" else k.rsplit(".", 1)[1].replace("MUX", ""))
elif kind == "lram_fix":
	cand = []
	for i in where(r"\.LRAM\d\.(EBR_SP_EN\.DISABLE|ECC_BYTE_SEL\.BYTE_EN|GSR\.DISABLED|OUT_REGMODE_[AB]\.NO_REG|UNALIGNED_READ\.DISABLE)$"):
		k, v = lines[i].rsplit(".", 1)
		cand.append((i, k + "." + dict(DISABLE="ENABLE", BYTE_EN="ECC_EN", DISABLED="ENABLED", NO_REG="OUT_REG")[v]))
	for i in where(r"\.LRAM\d\.RESETMODE\.\w+$"):
		b = lines[i].rsplit(".", 2)[0]
		cand += [(None, b + ".DATA_PRESERVE.ENABLE"), (None, b + ".SP_EN.ENABLE"), (None, b + ".RST_AB_EN.RESET_AB_ENABLE")]
	i, new = pick(cand)
	if i is None:
		lines.append(new)
	else:
		lines[i] = new
elif kind == "dcs_mode":
	# nextpnr prints the mode's line even for GND, which has no bits
	i = pick(where(r"\.DCS0\.DCSMODE\.\w+$") or [None])
	if i is None:
		sys.exit(f"mutate_nexus.py: nothing to mutate for {kind}")
	k, v = lines[i].rsplit(".", 1)
	lines[i] = k + "." + {"BUF0": ("BUF1", "DCS", "VCC"), "BUF1": ("BUF0", "DCS_1", "GND"), "VCC": ("GND", "BUF0", "DCS"), "GND": ("VCC", "BUF1", "DCS")}.get(v, ("GND",))[n % 3 if v in ("BUF0", "BUF1", "VCC", "GND") else 0]
elif kind == "dcc":
	drop(r"\.DCC_[LRTBC]\d+\.DCCEN\.1$")
elif kind == "pll_word":
	# one bit of a PLL word, at the place's bit (DIVA, FBK_MMD_DIG, ... in the order nextpnr writes them)
	i = pick(where(r"^IP_PLL_\w+\.(DIVA|FBK_MMD_DIG|REF_MMD_DIG|KP_VCO|DIV_DEL)\[\d+:0\] = \d+'b[01]+$"))
	k, val = lines[i].split(" = ")
	w, bits = val.split("'b")
	b = list(bits)
	b[-1] = "1" if b[-1] == "0" else "0"
	lines[i] = f"{k} = {w}'b{''.join(b)}"
elif kind == "pll_enum":
	swap(r"^IP_PLL_\w+\.(ENCLK_CLKOP|FAST_LOCK_EN|FLOCK_EN|PLLRESET_ENA|ENABLE_SYNC)\.(ENABLED|DISABLED)$", {"ENABLED": "DISABLED", "DISABLED": "ENABLED"})
elif kind == "osc_div":
	i = pick(where(r"\.OSC_CORE\.HF_CLK_DIV\[7:0\] = 8'b[01]+$"))
	k, bits = lines[i].split(" = 8'b")
	lines[i] = f"{k} = 8'b{bits[:-1]}{'1' if bits[-1] == '0' else '0'}"
elif kind == "osc_enum":
	swap(r"\.OSC_CORE\.(HF_OSC_EN|LF_OUTPUT_EN|HFDIV_FABRIC_EN|DTR_EN)\.(ENABLED|DISABLED)$", {"ENABLED": "DISABLED", "DISABLED": "ENABLED"})
elif kind == "pll_fb":
	# the feedback mux on another output: CMUX_CLKOP has no bits, so nextpnr prints no line for it; one is added beside the PLL's mode
	i = pick(where(r"\.PLL_\w+\.MODE\.PLL_CORE$"))
	alt = ("CMUX_CLKOS", "CMUX_CLKOS2", "CMUX_CLKOS4")[n % 3]
	lines.insert(i + 1, lines[i].replace("MODE.PLL_CORE", "CLKMUX_FB." + alt))
else:
	sys.exit(f"mutate_nexus.py: unknown kind {kind}")
open(dst, "w").write("\n".join(lines))
