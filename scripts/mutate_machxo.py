#!/usr/bin/env python3
# mutate_machxo.py <kind> <in.config> <out.config> [n]   (MachXO2 / XO3 / XO3D) plants one error in a text configuration, for the
# test that check_machxo.sh fails on it (run with its ecppack output as the bitstream; run_mutants_machxo.sh). <n> picks the place.
# Kinds: lut (invert the LUT), ccu2 (carry-in injection), sd (a flip-flop takes M instead of DI), regset (reset value), cemux
# (clock enable inverted), clkmux (clock inverted), lsr (reset switched off), arc (one LUT input moved to another LUT input), ebr_init
# (all non-zero words of an EBR changed), ebr_width (read width), ebr_wm (write mode), ebr_clk (EBR clock inverted), dpram (RAM
# write enable inverted), and for the cells of designs/xp_*: osc_freq (oscillator frequency), pll_op_div, pll_fb_div, pll_phase (CLKOP divider, feedback divider,
# phase), pll_path (feedback path), pll_fb_arc (the PLL's feedback input loses its route), gsr_off (a slice's flip-flops ignore the global reset), gsr_pol (global reset's
# polarity), tri_arc (a pad's output enable loses its route), tri_mux (a pad with a tristate register back to the fabric's enable), iol_clk (clock of an IO register off), arc_del (a logic input loses its route),
# iol_mode (register block's mode), iol_lsr (reset of an IO register off), iol_ce (enable off), iol_oreg (a pad takes the fabric's data instead of the output register), latch
# (a slice latch becomes a flip-flop), latch_clk (its gate inverted), dcm_arc (the clock mux's select loses its route).
import re, sys

kind, src, dst = sys.argv[1:4]
n = int(sys.argv[4]) if len(sys.argv) > 4 else 0
lines = open(src).read().split("\n")


def pick(idx):
	if not idx:
		sys.exit(f"mutate_machxo.py: nothing to mutate for {kind}")
	return idx[n % len(idx)]


def tile_ranges():
	"""(first line, line after the last) of each .tile / .tile_group block"""
	starts = [i for i, l in enumerate(lines) if l.startswith(".")] + [len(lines)]
	return [(a, b) for a, b in zip(starts, starts[1:])]


def set_line(i, text):
	lines[i] = text


def set_all(i, value):
	"""every copy of the enum of line i in its tile gets the value: nextpnr writes CLKn, LSRn and CEMUX once per flip-flop, and the
	last copy wins in ecppack, so changing one copy can leave the bitstream as it was"""
	name = lines[i].split()[1]
	first = max(j for j in range(i + 1) if lines[j].startswith("."))
	end = next((j for j in range(i + 1, len(lines)) if lines[j].startswith(".")), len(lines))
	for j in range(first, end):
		if lines[j].startswith(f"enum: {name} "):
			lines[j] = f"enum: {name} {value}"


def enum_lines(pat):
	return [i for i, l in enumerate(lines) if re.match(pat, l)]


if kind == "lut":	# a LUT used in LOGIC mode whose output is routed; INIT with both values
	idx = [i for i in enum_lines(r"word: SLICE[A-D]\.K[01]\.INIT ") if len(set(lines[i].split()[2])) == 2]
	i = pick(idx)
	_, name, v = lines[i].split()
	set_line(i, f"word: {name} " + "".join("1" if c == "0" else "0" for c in v))
elif kind == "ccu2":
	i = pick(enum_lines(r"enum: SLICE[A-D]\.CCU2\.INJECT1_[01] (YES|NO)$"))
	set_all(i, "NO" if lines[i].endswith("YES") else "YES")
elif kind == "sd":
	i = pick(enum_lines(r"enum: SLICE[A-D]\.REG[01]\.SD 1$"))
	set_all(i, "0")
elif kind == "regset":	# flip-flops with a reset in the same slice are checked: the reset value changes
	i = pick(enum_lines(r"enum: SLICE[A-D]\.REG[01]\.REGSET "))
	set_all(i, "SET" if lines[i].endswith("RESET") else "RESET")
elif kind == "cemux":
	i = pick(enum_lines(r"enum: SLICE[A-D]\.CEMUX CE$"))
	set_all(i, "INV")
elif kind == "clkmux":
	i = pick(enum_lines(r"enum: CLK[0-3]\.CLKMUX (CLK|0)$"))
	set_all(i, "INV")
elif kind == "lsr":
	i = pick(enum_lines(r"enum: LSR[0-3]\.LSRONMUX LSRMUX$"))
	set_all(i, "0")
elif kind == "arc":	# two LUT inputs of one tile exchange their sources
	done = False
	k = 0
	for a, b in tile_ranges():
		if ":PLC" not in lines[a]:
			continue
		ins = [i for i in range(a, b) if re.match(r"arc: [ABCD][0-7] ", lines[i])]
		if len(ins) >= 2 and lines[ins[0]].split()[2] != lines[ins[1]].split()[2]:
			if k == n:
				p, q = ins[0], ins[1]
				x, y = lines[p].split(), lines[q].split()
				lines[p], lines[q] = f"arc: {x[1]} {y[2]}", f"arc: {y[1]} {x[2]}"
				done = True
				break
			k += 1
	if not done:
		sys.exit("mutate_machxo.py: no tile for arc")
elif kind == "ebr_init":	# every non-zero word of an EBR
	starts = [i for i, l in enumerate(lines) if l.startswith(".bram_init ")]
	ok = []
	for s in starts:
		e = s + 1
		while e < len(lines) and lines[e] and not lines[e].startswith("."):
			e += 1
		if any(w.strip("0") for l in lines[s + 1:e] for w in l.split()):
			ok.append((s, e))
	s, e = pick(ok)
	for i in range(s + 1, e):
		lines[i] = " ".join(w if not w.strip("0") else f"{int(w, 16) ^ 0x155:03x}" for w in lines[i].split())
elif kind == "ebr_width":
	i = pick(enum_lines(r"enum: EBR\.DP8KC\.DATA_WIDTH_B 9$"))
	set_all(i, "4")
elif kind == "ebr_wm":
	i = pick(enum_lines(r"enum: EBR\.DP8KC\.WRITEMODE_A READBEFOREWRITE$"))
	set_all(i, "WRITETHROUGH")
elif kind == "ebr_clk":
	i = pick(enum_lines(r"enum: EBR\.CLKBMUX CLKB$"))
	set_all(i, "INV")
elif kind == "dpram":
	i = pick(enum_lines(r"enum: SLICEA\.WREMUX WRE$"))
	set_all(i, "INV")
elif kind == "osc_freq":
	i = pick(enum_lines(r"enum: OSC[HJ]\.NOM_FREQ "))
	set_all(i, "2.08" if not lines[i].endswith(" 2.08") else "26.60")
elif kind in ("pll_op_div", "pll_fb_div", "pll_phase"):
	name = {"pll_op_div": "CLKOP_DIV", "pll_fb_div": "CLKFB_DIV", "pll_phase": "CLKOP_CPHASE"}[kind]
	i = pick([j for j, l in enumerate(lines) if re.match(rf"word: (\S+\.)?{name} ", l)])
	_, nm, v = lines[i].split()
	set_line(i, f"word: {nm} {v[:-1]}{'1' if v[-1] == '0' else '0'}")
elif kind == "pll_path":
	i = pick(enum_lines(r"enum: (\S+\.)?FEEDBK_PATH CLKOP$"))
	set_line(i, lines[i].replace("CLKOP", "CLKOS"))
elif kind == "pll_fb_arc":
	del lines[pick([j for j, l in enumerate(lines) if re.match(r"arc: \S*CLKFB", l)])]
elif kind == "tri_arc":	# a route into a pad tile's C wires, which carry the output enable (JC<n> => JPADDT)
	idx = []
	for a, b in tile_ranges():
		if "PIC" in lines[a] or "CIB" in lines[a]:
			idx += [j for j in range(a, b) if re.match(r"arc: \S*JC[0-7] ", lines[j])]
	del lines[pick(idx)]
elif kind == "dcm_arc":	# the clock mux is switched off, its routes have no bits of their own
	del lines[pick(enum_lines(r"enum: DCM\d\.MODE DCMA$"))]
elif kind == "iol_regset":
	i = pick(enum_lines(r"enum: IOLOGIC[A-D]\.(FF|OUTREG|TSREG)\.REGSET RESET$"))
	set_all(i, "SET")
elif kind == "arc_del":	# a logic input loses its route
	del lines[pick(enum_lines(r"arc: J?[ABCD][0-7] "))]
elif kind == "gsr_off":
	i = pick(enum_lines(r"enum: SLICE[A-D]\.GSR ENABLED$"))
	set_all(i, "DISABLED")
elif kind == "gsr_pol":
	i = pick(enum_lines(r"enum: GSR\.GSRMODE ACTIVE_LOW$"))
	set_all(i, "ACTIVE_HIGH")
elif kind == "tri_mux":
	i = pick(enum_lines(r"enum: PIO[A-D]\.TRIMUX_TSREG IOLTO$"))
	set_all(i, "PADDT")
elif kind == "iol_clk":
	i = pick(enum_lines(r"enum: IOLOGIC[A-D]\.CLK[IO]MUX CLK$"))
	set_all(i, "0")	# CLK and INV have the same bits
elif kind == "iol_mode":
	i = pick(enum_lines(r"enum: IOLOGIC[A-D]\.MODE (IREG_OREG|IDDR_ODDR)$"))
	set_all(i, "IDDR_ODDR" if lines[i].endswith("IREG_OREG") else "IREG_OREG")
elif kind == "iol_lsr":
	i = pick(enum_lines(r"enum: IOLOGIC[A-D]\.LSR[IO]MUX LSRMUX$"))
	set_all(i, "0")
elif kind == "iol_ce":
	i = pick(enum_lines(r"enum: IOLOGIC[A-D]\.CE[IO]MUX CEMUX$"))
	set_all(i, "1")
elif kind == "iol_oreg":
	i = pick(enum_lines(r"enum: PIO[A-D]\.DATAMUX_(OREG|ODDR) IOLDO$"))
	set_all(i, "PADDO")
elif kind == "latch":
	i = pick(enum_lines(r"enum: SLICE[A-D]\.REGMODE LATCH$"))
	set_all(i, "FF")
elif kind == "latch_clk":
	i = pick(enum_lines(r"enum: CLK[0-3]\.CLKMUX INV$"))
	set_all(i, "CLK")
else:
	sys.exit(f"unknown kind {kind}")
open(dst, "w").write("\n".join(lines))
