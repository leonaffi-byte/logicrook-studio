#!/usr/bin/env python3
# nexus_time.py [options] <design.bit>   static timer for a routed Nexus bitstream, the counterpart of icetime and tools/ecp5_time.py: fmax per clock, the worst path split into clock to
# output, logic, carry, routing and setup. Reads only the bitstream (through prjoxide unpack and the decompiler's reading of it, tools/nexus_vlog.py), nothing from place and route.
# Delays: Project Oxide's database/LIFCL/timing (cells_<grade>.json for bels, interconnect_<grade>.json for pip classes; class names as in libprjoxide's pip_classes.rs, 50 ps for a pip
# with no class or a class not in the table, as its bba/timing.rs does; max delays). Grades: part speed 7, 8, 9 are tables 10, 11, 12, as nextpnr-nexus has them.
# --model:
#   nextpnr (default): what nextpnr-nexus builds its numbers from, so that the two can be compared: a CCU2 is two half slices, each using the A0, F0 row of the table; half of FCI -> FCO in
#     each; flip-flops always the PPP:SYNC row.
#   db: the database as it stands: a CCU2 as one block (A0 -> F1, FCI -> F1 from their own rows), PPP:ASYNC for async flip-flops.
# Clock skew as nextpnr counts it: the routing delay to the launching clock pin minus that to the capturing one. --ideal-clock leaves it out. Inputs and outputs of the chip have no
# constraint: paths from an input pad or to an output pad are listed apart, as nextpnr's "async" ones. Not timed: refused blocks (the decompiler refuses them).
# Options: --db, --pdc, --package, --prjoxide as tools/nexus_vlog.py; --speed <7, 8, 9> (default from --device), --device, --work, -v (every pip of the worst path), --mhz (print only the
# lowest fmax), --json <file>.
import argparse, json, os, re, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nexus_vlog as nv

WIRE_CLASSES = [("JA?", "abcd"), ("JB?", "abcd"), ("JC?", "abcd"), ("JD?", "abcd"), ("JM?", "m"), ("JCLK?", "clk"), ("JCE?", "ce"), ("JLSR?", "lsr"), ("JF?", "f"), ("JQ?", "q"),
	("V00?0?00", "span0v"), ("H00?0?00", "span0h"), ("V01S0?00", "span1s"), ("H01W0?00", "span1w"),
	("V02N0?01", "span2v"), ("V02S0?01", "span2s"), ("H02W0?01", "span2w"), ("H02E0?01", "span2e"),
	("V06N0?03", "span6v"), ("V06S0?03", "span6s"), ("H06W0?03", "span6w"), ("H06E0?03", "span6e"),
	("JA?_SLICE?", "a_lut"), ("JB?_SLICE?", "b_lut"), ("JCIN?_CDMUX", "c_lut"),
	("JD?_DRMUX", "d_drmux"), ("JC?_DRMUX", "c_drmux"), ("JF?_DRMUX", "f_drmux"),
	("JM?_DIMUX", "m_dimux"), ("JD?_DIMUX", "d_dimux"),
	("JF?_SLICE?", "f_lut"), ("JOFX?_SLICE?", "ofx"),
	("JDI?_SLICE?", "di_dff"), ("JQ?_SLICE?", "q_dff"), ("JCLK_SLICE?", "clk_dff"), ("JLSR_SLICE?", "lsr_dff"), ("JCE_SLICE?", "ce_dff"),
	("JCIBMUXIN??", "cibmuxi"), ("JCIBMUXOUT??", "cibmuxo"),
	("HPBX0?00", "hpbx"), ("VPSX0?00", "vpsx"), ("HPRX0?00", "hprx"), ("?HPRX?", "hprx_g"), ("?HPRX??", "hprx_g"), ("JHPRX?_CMUX_CORE_CMUX?", "hprx_cmux"), ("JHPRX??_CMUX_CORE_CMUX?", "hprx_cmux")]
CIB_PRIMS = [("_EBR_CORE", "ebr"), ("_IOLOGIC_CORE_", "iologic"), ("_SIOLOGIC_CORE_", "siologic"), ("_DIFFIO18_CORE_", "io18"), ("_SEIO18_CORE_", "io18"), ("_SEIO33_CORE_", "io33"),
	("_MULT9_CORE_", "mult9"), ("_PREADD9_CORE_", "preadd9"), ("_MULT18X36_CORE_", "mult18x36"), ("_MULT18_CORE_", "mult18"), ("_REG18_CORE_", "reg18"), ("_ACC54_CORE_", "acc54"),
	("_MULT36_CORE_", "mult36"), ("_LRAM_CORE", "lram"), ("_PLL_CORE_", "pll"), ("_CONFIG_", "cfg"), ("_DCC_", "dcc"), ("_DCS_", "dcs")]
DSP_PRIMS = {"mult9", "preadd9", "mult18x36", "mult18", "reg18", "acc54", "mult36"}


def wire_class(w):
	for p, c in WIRE_CLASSES:
		if len(p) == len(w) and all(a == "?" or a == b for a, b in zip(p, w)):
			return c
	return None


def cib_prim(w):
	for p, c in CIB_PRIMS:
		if p in w:
			return c
	return None


def prefix(dx, dy):
	s = ""
	if dy < 0:
		s += f"N{-dy}"
	if dy > 0:
		s += f"S{dy}"
	if dx < 0:
		s += f"W{-dx}"
	if dx > 0:
		s += f"E{dx}"
	return (s + ":") if s else ""


def parse_rel(w):
	if ":" not in w:
		return 0, 0, w
	p, b = w.split(":", 1)
	dx = dy = 0
	for s, v in re.findall(r"([NESW])(\d+)", p):
		v = int(v)
		dy = -v if s == "N" else v if s == "S" else dy
		dx = v if s == "E" else -v if s == "W" else dx
	return dx, dy, b


def classify(frm, to):
	"""libprjoxide's classify_pip, on tile-relative names"""
	sx, sy, s = parse_rel(frm)
	dx, dy, d = parse_rel(to)
	sc, dc = wire_class(s), wire_class(d)
	if sc and dc:
		if sc in ("hpbx", "vpsx", "hprx", "hprx_g", "hprx_cmux"):
			return f"{sc} -> {dc}"
		return f"{prefix(sx - dx, sy - dy).lower()}{sc} -> {dc}"
	sp, dp = cib_prim(s), cib_prim(d)
	if sp and dc:
		return f"{sp} -> {dc}"
	if sc and dp:
		return f"{sc} -> {dp}"
	if "_SLICE" in s or "_SLICE" in d or s.endswith("CDMUX") or d.endswith("CDMUX") or s.endswith("DRMUX") or d.endswith("DRMUX") or s.endswith("DIMUX") or d.endswith("DIMUX"):
		if d.startswith("JW"):
			return "lutram_internal"
		return "slice_internal"
	if s == "JFCOUT" and d == "HFIE0000":
		return "tile_carry"
	if sp and dp:
		if sp in DSP_PRIMS:
			a, b = s.split("_", 1)[1:], d.split("_", 1)[1:]
			if a == b:
				return f"{sp}_routethru"
		if sp == dp:
			return f"{sp}_internal"
		return f"{sp} -> {dp}"
	if "VCC" in s and dc:
		return f"vcc -> {dc}"
	if ("VCC" in s and "VCC" in d) or "VHI" in s:
		return "vcc_internal"
	return None


class Timer:
	def __init__(self, dec, grade, db, model, ideal=False):
		self.d, self.dev, self.b = dec, dec.dev, dec.b
		self.ideal = ideal
		self.model = model
		t = os.path.join(db, "timing")
		self.cells = json.load(open(os.path.join(t, f"cells_{grade}.json")))["celltypes"]
		self.pips = json.load(open(os.path.join(t, f"interconnect_{grade}.json")))["pip_classes"]
		self.arr = {}
		self.route_memo = {}
		self.route_busy = set()
		self.visiting = set()
		self.unclassified = {}
		self.setup_paths = []
		self.async_paths = []
		self.endpoints = 0

	def table(self, cell):
		c = self.cells[cell]
		io = {(p["from_pin"], p["to_pin"]): p["maxv"] for p in c["iopaths"]}
		su = {(p["pin"], p["clock"]): p["max_setup"] for p in c["setupholds"]}
		return io, su

	def pip_delay(self, frm, to):
		c = classify(frm, to)
		if c is None:
			self.unclassified[(frm, to)] = self.unclassified.get((frm, to), 0) + 1
			return 50, "default"
		v = self.pips.get(c)
		if v is None:
			return 50, c
		return max(0, v["base"][1]), c

	def steps(self, w):
		"""the wires driving w, with the name pair of the pip (None for a fixed connection)"""
		d = self.d
		x, y, name = w
		act = self.b.active.get(w)
		out = []
		if act:
			for s in act:
				out.append((s, self.b.pip_names.get((w, s))))
		for tt, dx, dy, s in self.dev.conn_ix.get(name, ()):
			if tt in self.dev.at.get((x - dx, y - dy), ()):
				out.append((self.dev.res(x - dx, y - dy, s), (s, prefix(dx, dy) + name)))	# a fixed connection in the database is a pip with a class in nextpnr's graph
		for s in self.dev.nonrel.get(w, []):
			out.append((s, None))
		if not act:
			for tt, dx, dy, z in self.dev.zero_ix.get(name, ()):
				if tt in self.dev.at.get((x - dx, y - dy), ()):
					out.append((self.dev.res(x - dx, y - dy, z), (z, prefix(dx, dy) + name)))
			for s in self.dev.nonrel.get(("zero", w), []):
				out.append((s, ("", "")))
		return out

	def route(self, w):
		"""(delay, [(class, delay, wire)]) from the root of wire w to w. Wires with bits name one source; where zero-bit pips or fixed connections offer several ways to the same
		root (a pad's output past an idle IOLOGIC, say) the bitstream cannot tell which one the router meant: the fastest is taken."""
		m = self.route_memo.get(w)
		if m is not None:
			return m
		r = self.d.root(w)
		if w == r or r is None or w in self.route_busy:
			return (0, []) if w == r else (None, [])
		self.route_busy.add(w)
		best = None
		for s, names in self.steps(w):
			# JINLP: the low-power input of a 1.8 V pad, listed beside the normal one; the decompiler does not read it either
			if s is None or s == nv.VCC or s[2].startswith("JINLP_") or self.d.root(s) != r:
				continue
			dl, cls = (0, None)
			stop = False
			if names is not None:
				frm = names[0]
				# a CCU2 slice: the pip's bit is the bit of CCU2.INJECT, see the decompiler: the wire is F0
				if nv.RE_OFX.match(s[2]) and self.d.root(s) != s:
					frm = frm.replace("JOFX0_", "JF0_")
					stop = True
				dl, cls = self.pip_delay(frm, names[1])
			if stop:
				sub = (0, [])
			else:
				sub = self.route(s)
			if sub[0] is None:
				continue
			t = dl + sub[0]
			if best is None or t < best[0]:
				best = (t, ([(cls, dl, w)] if names is not None else []) + sub[1])
		self.route_busy.discard(w)
		if best is None:
			best = (None, [])
		else:
			self.route_memo[w] = best
		return best

	def clk_route(self, w):
		"""routing delay to a clock pin, 0 in an ideal clock"""
		if self.ideal:
			return 0
		v = self.route(w)[0]
		return v if v is not None else 0

	def clock_of(self, w, mux):
		r = self.d.root(w)
		return (r, "neg" if mux == "INV" else "pos")

	# arrival of a root wire: {launch clock: (delay, path)}, path a list of (kind, delay, what)
	def arrive(self, r):
		if r in self.arr:
			return self.arr[r]
		if r is None or r == nv.VCC:
			return {}
		if r in self.visiting:
			raise nv.Refuse(f"combinational loop through {r}")
		self.visiting.add(r)
		a = self.compute(r)
		self.visiting.discard(r)
		self.arr[r] = a
		return a

	def through(self, wire, out, extra, kind="logic"):
		"""merge the arrival at a pin into the arrival table of an output: extra is the delay of the block's arc"""
		r = self.d.root(wire)
		if r is None or r == nv.VCC:
			return
		dl, pips = self.route(wire)
		for ck, (t, p) in self.arrive(r).items():
			v = t + dl + extra
			if ck not in out or v > out[ck][0]:
				out[ck] = (v, p + [("route", dl, wire, pips)] + ([(kind, extra, wire)] if extra else []))

	def compute(self, r):
		x, y, n = r
		out = {}
		if r in self.d.pad_in:
			out[("input", self.d.pad_in[r])] = (0, [("pad", 0, r)])
			return out
		m = nv.RE_SLICE_OUT.match(n)
		if m:
			return self.compute_slice(x, y, m.group(1), m.group(2), r)
		m = nv.RE_RAMW_OUT.match(n)
		if m:
			return self.compute_ramw(x, y, n)
		m = nv.RE_EBR_OUT.match(n)
		if m:
			return self.compute_ebr(x, y, m.group(1))
		m = nv.RE_REG18_OUT.match(n)
		if m:
			return self.compute_dsp(x, y, m.group(2))
		raise nv.Refuse(f"no timing for the block driving {n}")

	def compute_slice(self, x, y, pin, s, r):
		tile = self.d._plc[(x, y)]
		w = lambda p: (x, y, f"J{p}_SLICE{s}")
		e = lambda n: self.b.enum(tile, f"SLICE{s}.{n}")
		out = {}
		if pin in ("Q0", "Q1"):
			k = int(pin[1])
			row = "OXIDE_FF:PPP:ASYNC" if (self.model == "db" and e("SRMODE") == "ASYNC") else "OXIDE_FF:PPP:SYNC"
			io, _ = self.table(row)
			ck = self.clock_of(w("CLK"), e("CLKMUX"))
			l = self.clk_route(w("CLK"))
			out[ck] = (l + io[("CLK", "Q")], [("clk_skew", l, w("CLK")), ("clk_to_q", io[("CLK", "Q")], r)])
			return out
		mode = e("MODE")
		if s in "AB" and self.b.enum(tile, "SLICEC.MODE") == "RAMW":
			mode = "DPRAM"
		# a pin the contents do not depend on is no path (nextpnr has no arc there either, the pin is not in its netlist), though another net may be on its wire: see nexus_vlog.py
		used = lambda k, p: nv.lut_depends(self.b.wordval(tile, f"SLICE{s}.K{k}.INIT"), "ABCD".index(p))
		if isinstance(mode, tuple):
			mode = "LOGIC"
		if mode == "CCU2":
			io, _ = self.table("OXIDE_COMB:CCU2")
			half = self.model == "nextpnr"
			def inputs(k, to, val):
				for p in "ABCD":
					if used(k, p):
						self.through(w(f"{p}{k}"), out, val)
			if pin == "F0" or pin == "OFX0":
				inputs(0, "F0", io[("A0", "F0")])
				self.through(w("FCI"), out, io[("FCI", "F0")], "carry")
			elif pin == "F1":
				inputs(1, "F", io[("A1", "F1")])
				if half:
					self.through(w("INT_CARRY"), out, io[("FCI", "F0")], "carry")
				else:
					inputs(0, "F", io[("A0", "F1")])
					self.through(w("FCI"), out, io[("FCI", "F1")], "carry")
			elif pin == "INT_CARRY":
				inputs(0, "FCO", io[("A0", "FCO")])
				self.through(w("FCI"), out, io[("FCI", "FCO")] // 2, "carry")
			elif pin == "FCO":
				if half:
					inputs(1, "FCO", io[("A0", "FCO")])
					self.through(w("INT_CARRY"), out, io[("FCI", "FCO")] // 2, "carry")
				else:
					inputs(1, "FCO", io[("A1", "FCO")])
					inputs(0, "FCO", io[("A0", "FCO")])
					self.through(w("FCI"), out, io[("FCI", "FCO")], "carry")
			return out
		if mode == "DPRAM":
			io, _ = self.table("OXIDE_COMB:DPRAM")
			k = int(pin[1])
			for p in "ABCD":
				self.through(w(f"{p}{k}"), out, io[(p, "F")])
			self.through(w(f"WDI{k}"), out, io[("WDI", "F")])
			return out
		if pin in ("FCO", "INT_CARRY"):
			return out	# carry out of a slice that is no adder: a constant in the model
		if pin == "OFX0":
			io, _ = self.table("OXIDE_COMB:WIDEFN9")
			for p in "ABCD":
				if used(0, p):
					self.through(w(f"{p}0"), out, io[(p, "OFX")])
			self.through(w("F1"), out, io[("F1", "OFX")])
			self.through(w("SEL"), out, io[("SEL", "OFX")])
			return out
		k = int(pin[1])
		io, _ = self.table("OXIDE_COMB:LUT4")
		for p in "ABCD":
			if used(k, p):
				self.through(w(f"{p}{k}"), out, io[(p, "F")])
		return out

	def compute_ramw(self, x, y, n):
		io, _ = self.table("RAMW")
		tile = self.d._plc[(x, y)]
		w = lambda p: (x, y, f"J{p}_SLICEC")
		out = {}
		m = re.match(r"JWDO(\d)", n)
		if m:
			ck = self.clock_of(w("CLK"), self.b.enum(tile, "SLICEC.CLKMUX"))
			v = io[("CLK", f"WDO{m.group(1)}")]
			l = self.clk_route(w("CLK"))
			out[ck] = (l + v, [("clk_skew", l, w("CLK")), ("clk_to_q", v, (x, y, n))])
			return out
		# write address and enable: no arc to a read in nextpnr's table
		return out

	def ebr_cell(self, x, y):
		key = next(((x0, y0, z) for (x0, y0, z) in self.d.ebr if x0 == x and y0 == y), None)
		if key is None:
			raise nv.Refuse(f"no EBR at R{y}C{x}")
		tiles = self.d.ebr[key]
		mode = self.d.ebr_mode(tiles, f"EBR{key[2]}.")
		return tiles, key[2], mode

	def compute_ebr(self, x, y, port):
		tiles, z, mode = self.ebr_cell(x, y)
		io, _ = self.table(mode)
		w = lambda p: (x, y, f"J{p}_EBR_CORE")
		ck_pin = next(f for (f, t) in io if t == f"DO{port}")
		pre = f"EBR{z}."
		r = self.b.match(tiles, f"{pre}DP16K_MODE.{ck_pin}MUX")
		ck = self.clock_of(w(ck_pin), r[0] if len(r) == 1 else "")
		v = io[(ck_pin, f"DO{port}")]
		l = self.clk_route(w(ck_pin))
		return {ck: (l + v, [("clk_skew", l, w(ck_pin)), ("clk_to_q", v, (x, y, f"DO{port}"))])}

	def compute_dsp(self, x, y, reg):
		k, half = self.d.MULT_OF[reg]
		key = self.d.dsp_key(x, y, reg)
		tiles = self.d.dsp[key]
		yb = key[1] - 1
		xm = key[0] + self.d.BEL_COL[k]
		xr = key[0] + (3 if k in "01" else 7)
		r18 = lambda r: (xr, yb, r)
		out = {}
		e = lambda bel, n: self.d.lane_enum(tiles, bel, n)
		byps = e(reg, "REGBYPS")
		wr = lambda p: (xr, yb, f"J{p}_REG18_CORE_{reg}")
		if byps == "REGISTER":
			io, _ = self.table("REG18_CORE:REG")
			ck = self.clock_of(wr("CLK"), e(reg, "CLKMUX"))
			v = io[("CLK", "PP")]
			l = self.clk_route(wr("CLK"))
			out[ck] = (l + v, [("clk_skew", l, wr("CLK")), ("clk_to_q", v, (x, y, reg))])
			return out
		io, _ = self.table("REG18_CORE")
		for ck, (t, p) in self.dsp_product(key, k, xm, yb, tiles, xr, reg).items():
			out[ck] = (t + io[("PM", "PP")], p + [("logic", io[("PM", "PP")], (x, y, reg))])
		return out

	def pm_route(self, xr, yb, reg):
		"""the dedicated wires from P36 of MULT18 to PM of a REG18: nextpnr routes them and counts them. The worst of the 18 bits, as its arcs inside the block go from every
		operand bit to every product bit. Parallel routes have no bits, so the bitstream does not say which: the slowest is taken, which is what nextpnr's report showed on these designs."""
		memo = {}
		def back(w, busy):
			if "_MULT18_CORE_" in w[2] and w[2].startswith("JP36"):
				return 0
			if w in memo:
				return memo[w]
			best = None
			for s, names in self.steps(w):
				if s is None or s == nv.VCC or s in busy:
					continue
				v = back(s, busy | {s})
				if v is None:
					continue
				t = v + (self.pip_delay(names[0], names[1])[0] if names and names[0] else 0)
				if best is None or t > best:
					best = t
			memo[w] = best
			return best
		found = [back((xr, yb, f"JPM{i}_REG18_CORE_{reg}"), frozenset()) for i in range(18)]
		found = [v for v in found if v is not None]
		if not found:
			raise nv.Refuse(f"no wires from MULT18 to {reg} at R{yb}C{xr}")
		return max(found)

	def dsp_product(self, key, k, xm, yb, tiles, xr, reg):
		"""arrival at the REG18's PM input, in the MULT18X18 macro, the only one modelled. The cells and their connections are nextpnr's (its report shows the same stages):
		PREADD9 BR -> MULT9 BR, BR -> BO -> MULT18 BRx, or BR -> P18 -> MULT18 PL18 or PH18; MULT9 A -> P18, or AR -> MULT18 ARx; the signed pins likewise; from MULT18 P36 by
		dedicated wires to PM. The dedicated wires between the first three have no delay in nextpnr, either."""
		memo = getattr(self, "_prod", {})
		self._prod = memo
		if (key, k, reg) in memo:
			return memo[(key, k, reg)]
		out = {}
		p18 = self.table("MULT18_CORE")[0]
		tail = self.pm_route(xr, yb, reg)
		def launch(ck, v, path):
			if ck not in out or v > out[ck][0]:
				out[ck] = (v, path)
		for side in "LH":
			m9, pa = f"MULT9_{side}{k}", f"PREADD9_{side}{k}"
			ra = self.d.lane_enum(tiles, m9, "REGBYPSA1")
			rb = self.d.lane_enum(tiles, pa, "REGBYPSBR0")
			wa = lambda p: (xm, yb, f"J{p}_MULT9_CORE_{m9}")
			wb = lambda p: (xm, yb, f"J{p}_PREADD9_CORE_{pa}")
			n18 = p18[(f"P{side}18", "P36")]
			arx = p18[(f"AR{side}", "P36")]
			brx = p18[(f"BR{side}", "P36")]
			arsign = p18.get((f"AR{side}SIGN", "P36"), 0)
			brsign = p18.get((f"BR{side}SIGN", "P36"), 0)
			m = self.table("MULT9_CORE")[0]
			# behind the BR pin of MULT9, and behind its BRSIGNED pin
			after_br = max(m[("BR", "P18")] + n18, m[("BR", "BO")] + brx) + tail
			after_brs = max(m[("BRSIGNED", "P18")] + n18, (m[("BRSIGNED", "BOSIGNED")] + brsign) if brsign else 0) + tail
			if ra == "REGISTER":
				io, _ = self.table("MULT9_CORE:REGA1")
				ck = self.clock_of(wa("CLK"), self.d.lane_enum(tiles, m9, "CLKMUX"))
				l = self.clk_route(wa("CLK"))
				for frm, v in ((("CLK", "P18"), n18), (("CLK", "AR"), arx), (("CLK", "ARSIGNED"), arsign)):
					if v:
						launch(ck, l + io[frm] + v + tail, [("clk_skew", l, wa("CLK")), ("clk_to_q", io[frm], m9), ("logic", v + tail, "MULT18")])
			else:
				io = m
				for i in range(9):
					self.through(wa(f"A{i}"), out, max(io[("A", "P18")] + n18, io[("A", "AR")] + arx) + tail)
				self.through(wa("ASIGNED"), out, max(io[("ASIGNED", "P18")] + n18, (io[("ASIGNED", "ARSIGNED")] + arsign) if arsign else 0) + tail)
			cfg = "PREADD9_CORE:" + ",".join(["BYPASS"] + (["REGBR0"] if rb == "REGISTER" else []))
			if cfg not in self.cells:
				cfg = "PREADD9_CORE:BYPASS,REGBL,REGBR0" if rb == "REGISTER" else "PREADD9_CORE:BYPASS,REGBL"
			io, _ = self.table(cfg)
			if rb == "REGISTER":
				ck = self.clock_of(wb("CLK"), self.d.lane_enum(tiles, pa, "CLKMUX"))
				l = self.clk_route(wb("CLK"))
				launch(ck, l + io[("CLK", "BR")] + after_br, [("clk_skew", l, wb("CLK")), ("clk_to_q", io[("CLK", "BR")], pa), ("logic", after_br, "MULT18")])
				launch(ck, l + io[("CLK", "BRSIGNED")] + after_brs, [("clk_skew", l, wb("CLK")), ("clk_to_q", io[("CLK", "BRSIGNED")], pa), ("logic", after_brs, "MULT18")])
			else:
				for i in range(9):
					self.through(wb(f"B{i}"), out, io[("B", "BR")] + after_br)
				self.through(wb("BSIGNED"), out, io[("BSIGNED", "BRSIGNED")] + after_brs)
		memo[(key, k, reg)] = out
		return out

	# ---- endpoints
	def endpoint(self, wire, setup, ck, what, cw):
		r = self.d.root(wire)
		if r is None or r == nv.VCC:
			return
		self.endpoints += 1
		dl, pips = self.route(wire)
		c = self.clk_route(cw)
		for lck, (t, p) in self.arrive(r).items():
			self.setup_paths.append((t + dl + setup - c, lck, ck, p + [("route", dl, wire, pips), ("setup", setup, what), ("clk_skew", -c, cw)]))

	def run(self):
		d = self.d
		for ((x, y, s, k)) in sorted(d.done_ff):
			tile = d._plc[(x, y)]
			w = lambda p: (x, y, f"J{p}_SLICE{s}")
			e = lambda n: self.b.enum(tile, f"SLICE{s}.{n}")
			row = "OXIDE_FF:PPP:ASYNC" if (self.model == "db" and e("SRMODE") == "ASYNC") else "OXIDE_FF:PPP:SYNC"
			_, su = self.table(row)
			ck = self.clock_of(w("CLK"), e("CLKMUX"))
			sel = e(f"REG{k}.SEL")
			if sel == "DL":
				self.endpoint(w(f"DI{k}"), su[("DI", "CLK")], ck, f"R{y}C{x}{s}.DI{k}", w("CLK"))
			else:
				self.endpoint(w(f"M{k}"), su[("M", "CLK")], ck, f"R{y}C{x}{s}.M{k}", w("CLK"))
			self.endpoint(w("CE"), su[("CE", "CLK")], ck, f"R{y}C{x}{s}.CE", w("CLK"))
			self.endpoint(w("LSR"), su[("LSR", "CLK")], ck, f"R{y}C{x}{s}.LSR", w("CLK"))
		for (x, y) in sorted(d.done_ramw):
			tile = d._plc[(x, y)]
			_, su = self.table("RAMW")
			w = lambda p: (x, y, f"J{p}_SLICEC")
			ck = self.clock_of(w("CLK"), self.b.enum(tile, "SLICEC.CLKMUX"))
			for p in ("A0", "A1", "B0", "B1", "C0", "C1", "D0", "D1"):
				self.endpoint(w(p), su[(p, "CLK")], ck, f"R{y}C{x}.{p}", w("CLK"))
		for (x, y) in sorted(d.done_ebr):
			tiles, z, mode = self.ebr_cell(x, y)
			_, su = self.table(mode)
			w = lambda p: (x, y, f"J{p}_EBR_CORE")
			pre = f"EBR{z}."
			clk = {}
			for ckp in ("CLKA", "CLKB"):
				r = self.b.match(tiles, f"{pre}DP16K_MODE.{ckp}MUX")
				clk[ckp] = self.clock_of(w(ckp), r[0] if len(r) == 1 else "")
			for (pin, ckp), v in su.items():
				if ckp not in clk:
					continue
				if pin in ("DIA", "DIB"):
					pins = [f"{pin}{i}" for i in range(18)]
				elif pin in ("CSA", "CSB"):
					pins = [f"{pin}{i}" for i in range(3)]
				elif pin.endswith("_13_5"):
					pins = [f"{pin[:3]}{i}" for i in range(5, 14)]
				elif pin.endswith("_4_0"):
					pins = [f"{pin[:3]}{i}" for i in range(5)]
				else:
					pins = [pin]
				for p in pins:
					self.endpoint(w(p), v, clk[ckp], f"R{y}C{x}.{p}", w(ckp))
		for (key, k) in sorted(d.done_dsp):
			self.dsp_endpoints(key, k)
		for port, wire in d.pad_out.items():
			r = d.root(wire)
			if r is None or r == nv.VCC:
				continue
			dl, pips = self.route(wire)
			for lck, (t, p) in self.arrive(r).items():
				self.async_paths.append((t + dl, lck, port))
		return self

	def dsp_endpoints(self, key, k):
		d = self.d
		tiles = d.dsp[key]
		yb = key[1] - 1
		xm = key[0] + d.BEL_COL[k]
		xr = key[0] + (3 if k in "01" else 7)
		for side in "LH":
			m9, pa = f"MULT9_{side}{k}", f"PREADD9_{side}{k}"
			wa = lambda p: (xm, yb, f"J{p}_MULT9_CORE_{m9}")
			wb = lambda p: (xm, yb, f"J{p}_PREADD9_CORE_{pa}")
			if d.lane_enum(tiles, m9, "REGBYPSA1") == "REGISTER":
				_, su = self.table("MULT9_CORE:REGA1")
				ck = self.clock_of(wa("CLK"), d.lane_enum(tiles, m9, "CLKMUX"))
				for i in range(9):
					self.endpoint(wa(f"A{i}"), su[("A", "CLK")], ck, f"{m9}.A{i}", wa("CLK"))
				self.endpoint(wa("CEA"), su[("CEA", "CLK")], ck, f"{m9}.CEA", wa("CLK"))
				self.endpoint(wa("RSTA"), su[("RSTA", "CLK")], ck, f"{m9}.RSTA", wa("CLK"))
			if d.lane_enum(tiles, pa, "REGBYPSBR0") == "REGISTER":
				_, su = self.table("PREADD9_CORE:REGBL,REGBR0")
				ck = self.clock_of(wb("CLK"), d.lane_enum(tiles, pa, "CLKMUX"))
				for i in range(9):
					self.endpoint(wb(f"B{i}"), su[("B", "CLK")], ck, f"{pa}.B{i}", wb("CLK"))
				self.endpoint(wb("CEB"), su[("CEB", "CLK")], ck, f"{pa}.CEB", wb("CLK"))
				self.endpoint(wb("RSTB"), su[("RSTB", "CLK")], ck, f"{pa}.RSTB", wb("CLK"))
		for i, r in enumerate(d.REG_OF[k]):
			wr = lambda p: (xr, yb, f"J{p}_REG18_CORE_{r}")
			if d.lane_enum(tiles, r, "REGBYPS") != "REGISTER":
				continue
			_, su = self.table("REG18_CORE:REG")
			ck = self.clock_of(wr("CLK"), d.lane_enum(tiles, r, "CLKMUX"))
			self.endpoint(wr("CEP"), su[("CEP", "CLK")], ck, f"{r}.CEP", wr("CLK"))
			self.endpoint(wr("RSTP"), su.get(("RSTP", "CLK"), su[("CEP", "CLK")]), ck, f"{r}.RSTP", wr("CLK"))
			c = self.clk_route(wr("CLK"))
			for lck, (t, p) in self.dsp_product(key, k, xm, yb, tiles, xr, r).items():
				self.setup_paths.append((t + su[("PM", "CLK")] - c, lck, ck, p + [("setup", su[("PM", "CLK")], f"{r}.PM"), ("clk_skew", -c, wr("CLK"))]))
				self.endpoints += 1


def clock_name(d, ck):
	r, edge = ck
	if isinstance(r, str):
		return r
	if r is None:
		return "(no clock)"
	if r in d.pad_in:
		return d.pad_in[r].replace("$O", "") + ("" if edge == "pos" else " (falling)")
	return d.netname(r) + ("" if edge == "pos" else " (falling)")


def summarise(path):
	s = dict(clk_to_q=0, logic=0, carry=0, route=0, setup=0, clk_skew=0)
	for step in path:
		s[step[0]] = s.get(step[0], 0) + step[1]
	return s


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--db", default=os.environ.get("OXIDE_DB", "/root/par/machxo-nexus/prjoxide/database/LIFCL"))
	ap.add_argument("--pdc", required=True)
	ap.add_argument("--package", required=True)
	ap.add_argument("--prjoxide", default=os.environ.get("PRJOXIDE", "/opt/par/machxo-nexus/bin/prjoxide"))
	ap.add_argument("--work", default=None)
	ap.add_argument("--device", default="")
	ap.add_argument("--speed", default="")
	ap.add_argument("--model", default="nextpnr", choices=["nextpnr", "db"])
	ap.add_argument("-v", action="store_true")
	ap.add_argument("--mhz", action="store_true")
	ap.add_argument("--ideal-clock", action="store_true")
	ap.add_argument("--json")
	ap.add_argument("bit")
	a = ap.parse_args()
	work = a.work or (a.bit + ".timing")
	os.makedirs(work, exist_ok=True)
	fasm = os.path.join(work, "unpack.fasm")
	r = subprocess.run([a.prjoxide, "unpack", a.bit, fasm], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
	if r.returncode != 0:
		sys.exit("prjoxide unpack failed")
	device = re.search(r'oxide\.device="([^"]+)"', open(fasm).read(2000)).group(1)
	sp = a.speed
	if not sp and a.device:
		m = re.search(r"-(\d)[A-Z]", a.device)
		sp = m.group(1) if m else ""
	grade = {"7": "10", "8": "11", "9": "12"}.get(sp, sp or "12")
	sys.setrecursionlimit(200000)
	try:
		dev = nv.Device(nv.load_db(a.db, device))
		bits = nv.Bits(dev, fasm)
		d = nv.Decompiler(dev, bits, a.pdc, work, "gate_raw", a.package)
		d.run()
		tm = Timer(d, grade, a.db, a.model, a.ideal_clock).run()
	except nv.Refuse as e:
		print(f"TIMER REFUSED: {e}", file=sys.stderr)
		sys.exit(1)
	byclock = {}
	for t, lck, ck, p in tm.setup_paths:
		if lck[0] == "input":
			continue
		k = (lck, ck)
		if k not in byclock or t > byclock[k][0]:
			byclock[k] = (t, p)
	res = []
	for (lck, ck), (t, p) in sorted(byclock.items(), key=lambda kv: -kv[1][0]):
		same = lck[0] == ck[0]
		period = t * (2 if same and lck[1] != ck[1] else 1)
		res.append(dict(launch=clock_name(d, lck), capture=clock_name(d, ck), ps=t, mhz=(1e6 / period) if period else 0, same=same, split=summarise(p)))
	worst = min((x["mhz"] for x in res if x["same"]), default=0)
	if a.mhz:
		print(f"{worst:.2f}")
	else:
		print(f"device {device}, speed table {grade}, model {a.model}, {tm.endpoints} endpoints")
		for x in res:
			s = x["split"]
			print(f"{x['launch']} -> {x['capture']}: {x['ps'] / 1000:.3f} ns ({x['mhz']:.2f} MHz): clk-to-q {s['clk_to_q']} logic {s['logic']} carry {s['carry']} routing {s['route']} setup {s['setup']} clock skew {s['clk_skew']} ps")
		io_in = max((t for t, lck, ck, p in tm.setup_paths if lck[0] == "input"), default=0)
		io_out = max((t for t, lck, port in tm.async_paths), default=0)
		print(f"input to register, worst: {io_in / 1000:.3f} ns; to output pad, worst: {io_out / 1000:.3f} ns")
		if tm.unclassified:
			print(f"{len(tm.unclassified)} pip kinds with no class, counted at 50 ps")
		if a.v and byclock:
			(lck, ck), (t, p) = max(byclock.items(), key=lambda kv: kv[1][0])
			for step in p:
				print(f"  {step[0]:9} {step[1]:6} {step[2]}")
				if step[0] == "route" and len(step) > 3:
					for cls, dl, wire in step[3]:
						print(f"            {dl:6} {cls} @ R{wire[1]}C{wire[0]} {wire[2]}")
	if a.json:
		json.dump(dict(device=device, grade=grade, model=a.model, mhz=worst, paths=res, endpoints=tm.endpoints), open(a.json, "w"), indent=1)


if __name__ == "__main__":
	main()
