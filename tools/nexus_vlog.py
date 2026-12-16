#!/usr/bin/env python3
# nexus_vlog.py --db <database/LIFCL> --pdc <pins.pdc> --package <package> --prjoxide <bin> --work <dir> [-n name] <design.bit>
# bitstream -> Verilog for Nexus (CrossLink-NX, Certus-NX: LIFCL-17, LIFCL-40, LFD2NX-40), built on `prjoxide unpack` and the Project
# Oxide database. Writes a module with one port per pad bit named in the pdc: "<port>$O" pad to fabric, "<port>$I" fabric to pad,
# as scripts/ecp5_wrap.py expects. Cells: tools/nexus_slice_sim.v, nexus_ebr_sim.v, nexus_dsp_sim.v. Stdout: Verilog. On anything
# it cannot model it prints a reason and exits 1, and check_nexus.sh then fails: nothing is left out silently.
#
# What the decoder does beyond reading unpack's text:
# - unpack writes no line for a mux whose setting has no set bits ("zero-bit pip"), or for an enum whose setting has none. Those are
#   filled in from the database: with no other pip on a wire, its zero-bit pip is on; with no line, an enum has the option with no
#   set bits. Where two options share bits (LSRMUX 0 and INV) unpack picks one: see results/nexus-coverage.md.
# - any UNKNOWN bit, any setting not on the allowed lists below, any block without a model is refused.
# - a wire no pip or block drives reads 1 ("floats high", nextpnr-nexus' pin styles). This is an inherited assumption.
# Only logic that reaches an output pad is emitted (demand driven), so unused configured logic costs nothing.
import json, os, re, subprocess, sys, argparse, hashlib

VCC = "VCC"


class Refuse(Exception):
	pass


# ---- Oxide database: RON parser
TOK = re.compile(r'\s*(?:"((?:[^"\\]|\\.)*)"|([-\w.]+)|([\(\)\[\]\{\}:,]))')


def parse_ron(text):
	pos = [0]
	tokens = []
	i, n = 0, len(text)
	while i < n:
		m = TOK.match(text, i)
		if not m:
			if text[i:].strip() == "":
				break
			raise ValueError("RON at %d: %r" % (i, text[i:i + 40]))
		i = m.end()
		if m.group(1) is not None:
			tokens.append(("s", m.group(1)))
		elif m.group(2) is not None:
			tokens.append(("w", m.group(2)))
		else:
			tokens.append(("p", m.group(3)))

	def value():
		t, v = tokens[pos[0]]
		pos[0] += 1
		if t == "s":
			return v
		if t == "w":
			if v == "true":
				return True
			if v == "false":
				return False
			try:
				return int(v)
			except ValueError:
				return v
		if v == "[":
			out = []
			while tokens[pos[0]] != ("p", "]"):
				out.append(value())
				if tokens[pos[0]] == ("p", ","):
					pos[0] += 1
			pos[0] += 1
			return out
		if v == "{" or v == "(":
			close = "}" if v == "{" else ")"
			out = {}
			while tokens[pos[0]] != ("p", close):
				k = value()
				assert tokens[pos[0]] == ("p", ":"), tokens[pos[0]]
				pos[0] += 1
				out[k] = value()
				if tokens[pos[0]] == ("p", ","):
					pos[0] += 1
			pos[0] += 1
			return out
		raise ValueError(v)
	return value()


def load_tiletype(db, tt):
	path = os.path.join(db, "tiletypes", tt + ".ron")
	if not os.path.exists(path):	# a tile type with no bits and no routing in the database
		return dict(pips={}, conns={}, enums={}, words={})
	t = parse_ron(open(path).read())
	bit = lambda b: (b["frame"], b["bit"], b["invert"])
	pips = {k: [(p["from_wire"], [bit(b) for b in p.get("bits", [])]) for p in v] for k, v in t.get("pips", {}).items()}
	conns = {k: [c["from_wire"] for c in v] for k, v in t.get("conns", {}).items()}
	enums = {k: {o: [bit(b) for b in bits] for o, bits in v["options"].items()} for k, v in t.get("enums", {}).items()}
	words = {k: [[bit(b) for b in w] for w in v["bits"]] for k, v in t.get("words", {}).items()}
	return dict(pips=pips, conns=conns, enums=enums, words=words)


def load_db(db, device):
	cdir = os.environ.get("NEXUS_CACHE", "/tmp/nexus_cache")
	os.makedirs(cdir, exist_ok=True)
	key = hashlib.sha1((os.path.realpath(db) + device).encode()).hexdigest()[:12]
	cache = os.path.join(cdir, f"{device}_{key}.json")
	if os.path.exists(cache):
		try:
			d = json.load(open(cache))
			if "lram_word" in d:	# caches from before the PLL and LRAM were read lack them
				return d
		except ValueError:
			pass
	dev = os.path.join(db, device)
	grid = json.load(open(os.path.join(dev, "tilegrid.json")))["tiles"]
	types = {}
	for tt in sorted({t["tiletype"] for t in grid.values()}):
		types[tt] = load_tiletype(db, tt)
	ebr = parse_ron(open(os.path.join(db, "iptypes", "EBR_INIT.ron")).read())
	ebr_words = {k: [[(b["frame"], b["bit"], b["invert"]) for b in w] for w in v["bits"]] for k, v in ebr["words"].items()}
	pll = parse_ron(open(os.path.join(db, "iptypes", "PLL_CORE.ron")).read())
	lram = parse_ron(open(os.path.join(db, "iptypes", "LRAM_INIT.ron")).read())
	ipbit = lambda b: (b["frame"], b["bit"], b["invert"])
	d = dict(grid=grid, types=types, globals=json.load(open(os.path.join(dev, "globals.json"))),
		iodb=json.load(open(os.path.join(dev, "iodb.json"))), base=json.load(open(os.path.join(dev, "baseaddr.json")))["regions"],
		ebr_words=ebr_words, lram_word=[[ipbit(b) for b in w] for w in lram["words"]["INITVAL_00"]["bits"]], pll_words={k: [[ipbit(b) for b in w] for w in v["bits"]] for k, v in pll["words"].items()},
		pll_enums={k: {o: [ipbit(b) for b in bits] for o, bits in v["options"].items()} for k, v in pll["enums"].items()})
	tmp = cache + ".%d" % os.getpid()
	json.dump(d, open(tmp, "w"))
	os.replace(tmp, cache)
	return d


# ---- the device: tiles, wire names, drivers
class Device:
	def __init__(self, d):
		self.d = d
		self.grid = d["grid"]
		self.types = d["types"]
		self.g = d["globals"]
		self.at = {}
		self.by_fasm = {}
		for name, t in self.grid.items():
			self.at.setdefault((t["x"], t["y"]), []).append(t["tiletype"])
			self.by_fasm[name.replace(":", "__")] = (name, t)
		self.dqs = {}
		for pad in d["iodb"]["pads"]:
			if pad.get("dqs"):
				self.dqs[pad["offset"]] = pad["dqs"][1]
		# name -> [(tiletype, dx, dy, from)] for wires with a relative or no prefix: lazily matched against tiles
		self.conn_ix, self.zero_ix, self.to_ix = {}, {}, {}
		self.nonrel = {}	# conns and zero-bit pips onto globals, resolved now
		self.nonrel_to = set()
		for tt, data in self.types.items():
			tiles = None
			for to, srcs in data["conns"].items():
				rel = self.rel(to)
				if rel is None:
					tiles = tiles if tiles is not None else [t for t in self.grid.values() if t["tiletype"] == tt]
					for t in tiles:
						w = self.res(t["x"], t["y"], to)
						if w is not VCC and w is not None:
							self.nonrel_to.add(w)
							for s in srcs:
								self.nonrel.setdefault(w, []).append(self.res(t["x"], t["y"], s))
					continue
				dx, dy, name = rel
				for s in srcs:
					self.conn_ix.setdefault(name, []).append((tt, dx, dy, s))
				self.to_ix.setdefault(name, []).append((tt, dx, dy))
			for to, ps in data["pips"].items():
				rel = self.rel(to)
				zero = [p for p, bits in ps if not any(not b[2] for b in bits)]
				if rel is None:
					tiles = tiles if tiles is not None else [t for t in self.grid.values() if t["tiletype"] == tt]
					for t in tiles:
						w = self.res(t["x"], t["y"], to)
						if w is not VCC and w is not None:
							self.nonrel_to.add(w)
							if zero:
								self.nonrel.setdefault(("zero", w), []).extend(self.res(t["x"], t["y"], z) for z in zero)
					continue
				dx, dy, name = rel
				self.to_ix.setdefault(name, []).append((tt, dx, dy))
				for z in zero:
					self.zero_ix.setdefault(name, []).append((tt, dx, dy, z))

	@staticmethod
	def rel(w):
		if ":" not in w:
			return 0, 0, w
		p, b = w.split(":", 1)
		if p in ("G", "BRANCH", "BRANCH_L", "BRANCH_R", "SPINE", "HROW", "DQSG", "BANK"):
			return None
		dx = dy = 0
		for s, v in re.findall(r"([NESW])(\d+)", p):
			v = int(v)
			if s == "N":
				dy = -v
			elif s == "S":
				dy = v
			elif s == "E":
				dx = v
			else:
				dx = -v
		return dx, dy, b

	def branch(self, col):
		for b in self.g["branches"]:
			if b["from_col"] <= col <= b["to_col"]:
				return b["branch_col"]
		return None

	def spine(self, x, y):
		cols = [c for h in self.g["hrows"] for c in h["spine_cols"]]
		col = next((c for c in cols if abs(x - c) < 3), None)
		row = next((s["spine_row"] for s in self.g["spines"] if s["from_row"] <= y <= s["to_row"]), None)
		return None if col is None or row is None else (col, row)

	def hrow(self, x, y):
		col = None
		for h in self.g["hrows"]:
			if any(abs(x - c) < 3 for c in h["spine_cols"]) or abs(x - h["hrow_col"]) < 3:
				col = h["hrow_col"]
				break
		row = next((s["spine_row"] for s in self.g["spines"] if abs(y - s["spine_row"]) <= 3), None)
		return None if col is None or row is None else (col, row)

	def res(self, x, y, w):
		"""the canonical wire (x, y, name) of a tile-relative wire name"""
		if w == "G:VCC":
			return VCC
		if ":" not in w:
			return (x, y, w)
		p, b = w.split(":", 1)
		if p == "G":
			return (0, 0, b)
		if p == "BRANCH":
			c = self.branch(x)
			return None if c is None else (c, y, b)
		if p == "BRANCH_L" or p == "BRANCH_R":
			c = self.branch(x + (2 if p == "BRANCH_R" else -2))
			return None if c is None else (c, y, b)
		if p == "SPINE":
			s = self.spine(x, y)
			return None if s is None else (s[0], s[1], b)
		if p == "HROW":
			s = self.hrow(x, y)
			return None if s is None else (s[0], s[1], b)
		if p == "DQSG":
			c = self.dqs.get(x)
			return None if c is None else (c, y, b)
		if p == "BANK":
			return (0, 0, w)
		dx, dy, b = self.rel(w)
		return (x + dx, y + dy, b)

	def has_any_driver(self, w):
		if w in self.nonrel_to:
			return True
		x, y, name = w
		for tt, dx, dy in self.to_ix.get(name, ()):
			if tt in self.at.get((x - dx, y - dy), ()):
				return True
		return False


# Large RAM contents are written as bus writes of at most 40960 bytes, each at the address prjoxide gives it (lower 17 bits * 8 / 10, see
# write_ip_config). unpack stores each byte at that bus address and does not undo the change, so the second write of a block lands on top of
# the first and bytes 0x8000-0x9FFF of the block are lost. The writes are read here from the bitstream itself: LSC_BUS_ADDRESS (F6 000000,
# address), padding (FF), LSC_BUS_WRITE (72, config, frame count), then 5 bytes per frame.
RE_BUS = re.compile(rb"\xF6\x00\x00\x00(\x2E[\x00-\xFF]{3})\xFF{9}\x72[\x00-\xFF]([\x00-\xFF]{2})", re.S)

def lram_bus_bytes(bit):
	data, out = open(bit, "rb").read(), {}
	for m in RE_BUS.finditer(data):
		adj, n = int.from_bytes(m.group(1), "big"), int.from_bytes(m.group(2), "big") * 5
		ls = adj & 0x1FFFF
		if ls * 10 % 8:
			raise Refuse(f"large RAM bus write at an address prjoxide does not write: 0x{adj:08x}")
		start = (adj & 0xFFFE0000) | (ls * 10 // 8)
		for i, v in enumerate(data[m.end():m.end() + n]):
			out[start + i] = v
	return out

# ---- text from unpack
class Bits:
	def __init__(self, dev, fasm):
		self.dev = dev
		self.active = {}	# wire -> [source wires] of pips that are on
		self.feat = {}	# tile name -> {feature: value}
		self.word = {}	# tile name -> {word name: bit string, index 0 first}
		self.ip = {}	# address -> byte
		self.unknown = []
		self.pip_names = {}	# (wire, source) -> the tile-relative names of the pip, for the timer
		self.raw = {}	# tile name -> set of (frame, bit) that are 1: every set bit is on some printed line, or it is an UNKNOWN line
		self.lines = 0
		for line in open(fasm):
			line = line.strip()
			if not line or line.startswith(("#", "{")):
				continue
			self.lines += 1
			if line.startswith("IP_UNKNOWN."):
				m = re.fullmatch(r"IP_UNKNOWN\.0x([0-9A-Fa-f]+)\[7:0\] = 8'h([0-9A-Fa-f]+);?", line)
				if not m:
					raise Refuse("IP line not understood: " + line)
				self.ip[int(m.group(1), 16)] = int(m.group(2), 16)
				continue
			tn, rest = line.split(".", 1)
			if tn not in dev.by_fasm:
				raise Refuse("unknown tile " + tn)
			name, t = dev.by_fasm[tn]
			if rest.startswith("PIP."):
				_, to, frm = rest.split(".")
				to, frm = to.replace("__", ":"), frm.replace("__", ":")
				w = dev.res(t["x"], t["y"], to)
				s = dev.res(t["x"], t["y"], frm)
				if w is None or s is None:
					raise Refuse(f"pip with no place on this die: {line}")
				self.active.setdefault(w, []).append(s)
				self.pip_names[(w, s)] = (frm, to)
				for f, bits in dev.types[t["tiletype"]]["pips"].get(to, ()):
					if f == frm:
						self.raw.setdefault(name, set()).update((b[0], b[1]) for b in bits if not b[2])
			elif rest.startswith("UNKNOWN."):
				self.unknown.append(line)
				m = re.fullmatch(r"UNKNOWN\.(\d+)\.(\d+)", rest)
				if m:
					self.raw.setdefault(name, set()).add((int(m.group(1)), int(m.group(2))))
			elif " = " in rest:
				m = re.fullmatch(r"(.+)\[\d+:0\] = \d+'b([01]+)", rest)
				if not m:
					raise Refuse("word not understood: " + line)
				self.word.setdefault(name, {})[m.group(1)] = m.group(2)[::-1]
				wb = dev.types[t["tiletype"]]["words"].get(m.group(1))
				if wb:
					for i, c in enumerate(m.group(2)[::-1]):
						if c == "1":
							self.raw.setdefault(name, set()).update((b[0], b[1]) for b in wb[i] if not b[2])
			else:
				k, v = rest.rsplit(".", 1)
				self.feat.setdefault(name, {})[k] = v
				o = dev.types[t["tiletype"]]["enums"].get(k, {}).get(v)
				if o:
					self.raw.setdefault(name, set()).update((b[0], b[1]) for b in o if not b[2])

	def enum(self, tile, name):
		"""value of an enum in a tile: its line, or the option with no set bits"""
		v = self.feat.get(tile, {}).get(name)
		if v is not None:
			return v
		opts = self.dev.types[self.dev.grid[tile]["tiletype"]]["enums"].get(name)
		if opts is None:
			return None
		zero = sorted(o for o, bits in opts.items() if not any(not b[2] for b in bits))
		return zero[0] if len(zero) == 1 else (tuple(zero) if zero else None)

	def match(self, tiles, name):
		"""the options of an enum held over several tiles whose bits all read as wanted, from the set bits; those with the most set bits first"""
		tabs = [(t, self.dev.types[self.dev.grid[t]["tiletype"]]["enums"][name]) for t in tiles if name in self.dev.types[self.dev.grid[t]["tiletype"]]["enums"]]
		if not tabs:
			return []
		good = []
		for o in sorted({o for _, tab in tabs for o in tab}):
			n = 0
			for t, tab in tabs:
				raw = self.raw.get(t, ())
				bits = tab.get(o, [])
				if any(((b[0], b[1]) in raw) == b[2] for b in bits):
					break
				n += sum(1 for b in bits if not b[2])
			else:
				good.append((n, o))
		top = max((n for n, _ in good), default=0)
		return [o for n, o in good if n == top]

	def wordval(self, tile, name):
		"""value of a word, index 0 first, as an int; no line means all its bits read as cleared in the configuration"""
		v = self.word.get(tile, {}).get(name)
		bits = self.dev.types[self.dev.grid[tile]["tiletype"]]["words"].get(name)
		if bits is None:
			return None
		if v is None:
			v = "".join("1" if all(b[2] for b in w) else "0" for w in bits)
		return int(v[::-1], 2)


FF_FEATS = {"USED", "REGSET", "LSRMODE", "SEL"}
RE_SLICE_OUT = re.compile(r"^J(F[01]|Q[01]|OFX0|FCO|INT_CARRY)_SLICE([ABCD])$")
RE_OFX = re.compile(r"^JOFX0_SLICE([ABCD])$")
RE_RAMW_OUT = re.compile(r"^J(WADO[0-3]|WDO[0-3]|WCKO|WREO)_SLICEC$")
RE_EBR_OUT = re.compile(r"^JDO([AB])(\d+)_EBR_CORE$")
RE_REG18_OUT = re.compile(r"^JPP(\d+)_REG18_CORE_(REG18_[LH][01]_[01])$")
RE_ACC_SUM = re.compile(r"^JSUM([01])(\d+)_ACC54_CORE_(ACC54_[01])$")
RE_LRAM_OUT = re.compile(r"^JDO([AB])(\d+)_LRAM_CORE$")
RE_PAD_OUT = re.compile(r"^JPADDI_(SEIO33_CORE|SEIO18_CORE|DIFFIO18_CORE)_IO([AB])$")


def lut_depends(init, i):
	"""does a LUT with these 16 contents depend on input i (0 = A)?"""
	return any(((init >> n) ^ (init >> (n ^ (1 << i)))) & 1 for n in range(16))


class Decompiler:
	def __init__(self, dev, bits, pdc, work, name, package):
		self.dev, self.b, self.work, self.modname, self.package = dev, bits, work, name, package
		self.memo = {}
		self.visiting = set()
		self.queue = []
		self.queued = set()
		self.out = []
		self.wires = set()
		self.ports = []
		self.pad_of_port = {}
		self.stats = dict(lut=0, ff=0, ram=0, ebr=0, mult18=0, mult9=0, floating=0, net_pads=0)
		self._plc = {(t["x"], t["y"]): n for n, t in self.dev.grid.items() if t["tiletype"] == "PLC"}
		self.dcc_on = self.dcc_sites()
		self.lram_sites = self.find_lram_sites()
		self.plls = self.pll_sites()
		self.oscs = self.osc_sites()
		self.dcs_out = self.dcs_sites()
		self.groups()
		self.check_features()
		self.parse_pdc(pdc)

	# ---- groups of features over several tiles
	def groups(self):
		self.ebr, self.dsp = {}, {}
		grid = self.dev.grid
		for name, t in grid.items():
			tt = t["tiletype"]
			m = re.search(r"EBR_(\d+)$", tt)
			if m and int(m.group(1)) in (1, 2, 4, 5, 7, 8, 9, 10):
				n = int(m.group(1))
				z = {1: 0, 2: 0, 4: 1, 5: 1, 7: 2, 8: 2, 9: 3, 10: 3}[n]
				x0 = t["x"] - 1 if n in (1, 4, 7, 9) else t["x"] - 2
				self.ebr.setdefault((x0, t["y"] - 1, z), []).append(name)
			m = re.fullmatch(r"DSP_[LR]_(\d+)", tt)
			if m:
				self.dsp.setdefault((t["x"] - int(m.group(1)), t["y"]), []).append(name)
		for tiles in self.ebr.values():
			tiles.sort(key=lambda n: grid[n]["x"])

	def group_enum(self, tiles, name):
		for tile in tiles:
			if name in self.dev.types[self.dev.grid[tile]["tiletype"]]["enums"]:
				return self.b.enum(tile, name)
		return None

	def group_enum_all(self, tiles, name):
		out = []
		for tile in tiles:
			if name in self.dev.types[self.dev.grid[tile]["tiletype"]]["enums"]:
				out.append(self.b.enum(tile, name))
		return out

	def group_word(self, tiles, name):
		"""a word whose bits may lie in several tiles (an entry with no bits in one tile has them in another), from the set bits"""
		val, seen = 0, False
		for tile in tiles:
			w = self.dev.types[self.dev.grid[tile]["tiletype"]]["words"].get(name)
			if w is None:
				continue
			seen = True
			raw = self.b.raw.get(tile, ())
			for i, bits in enumerate(w):
				if bits and all(((b[0], b[1]) in raw) != b[2] for b in bits):
					val |= 1 << i
		return val if seen else None

	# ---- every setting in the bitstream must be known
	ELECTRICAL = re.compile(r"^(PIO[AB]\.(SEIO18\.)?(BASE_TYPE|TMUX|DRIVE_\w+|SLEWRATE|PULLMODE|GLITCHFILTER|VREF\w*|HYSTERESIS\w*|CLAMP\w*|TERMINATION\w*|DIFFRESISTOR|DIFFDRIVE\w*|DIFFIO18\.\w+|OPENDRAIN)|BANK\d+\.\w+|BANK\.\w+|CIB\.J[FQ]\d+_USED)$")

	def explained(self, line):
		"""Two pads of a pair share a pad tile's bits. With both in use, unpack can leave a bit of a pad type printed as unknown (seen on LIFCL-17): accepted when an option of a
		pad's BASE_TYPE in that tile holds the bit and has all its bits set. Pad types are electrical, not modelled, so nothing else depends on it."""
		tn, rest = line.split(".", 1)
		m = re.fullmatch(r"UNKNOWN\.(\d+)\.(\d+)", rest)
		if not m:
			return False
		bit = (int(m.group(1)), int(m.group(2)))
		name, t = self.dev.by_fasm[tn]
		raw = self.b.raw.get(name, ())
		for k, opts in self.dev.types[t["tiletype"]]["enums"].items():
			if not re.fullmatch(r"PIO[AB]\.SEIO(18|33)\.BASE_TYPE", k):
				continue
			for o, bits in opts.items():
				if any((b[0], b[1]) == bit for b in bits) and all(((b[0], b[1]) in raw) != b[2] for b in bits):
					return True
		return False

	def check_features(self):
		left = [l for l in self.b.unknown if not self.explained(l)]
		if left:
			raise Refuse(f"{len(left)} bits set that the database does not know, first {left[0]}")
		for tile, feats in self.b.feat.items():
			tt = self.dev.grid[tile]["tiletype"]
			for k, v in feats.items():
				self.check_feature(tile, tt, k, v)
		for tile, words in self.b.word.items():
			tt = self.dev.grid[tile]["tiletype"]
			for k in words:
				if tt == "PLC" and re.fullmatch(r"SLICE[ABCD]\.K[01]\.INIT", k):
					continue
				if re.fullmatch(r"EBR\d\.(WID|\w+_MODE\.CSDECODE\w*)", k):
					continue
				if re.fullmatch(r"OSC_CORE\.(HF_CLK_DIV|HF_SED_SEC_DIV)", k):
					continue	# emit_osc
				raise Refuse(f"no model for word {k} in {tile}")

	def check_feature(self, tile, tt, k, v):
		if tt == "PLC":
			if re.fullmatch(r"SLICE[ABCD]\.(MODE|CCU2\.INJECT|CLKMUX|LSRMUX|CEMUX|GSR|SRMODE|REGDDR|REG[01]\.(USED|REGSET|LSRMODE|SEL))", k):
				if k.endswith("REGDDR") and v != "DISABLED":
					raise Refuse(f"{tile}: {k}.{v}: DDR flip-flops are not modelled")
				if k.endswith(".CLKMUX") and v == "DDR":
					raise Refuse(f"{tile}: {k}.{v}: DDR flip-flops are not modelled")
				if k.endswith("LSRMODE") and v != "LSR":
					raise Refuse(f"{tile}: {k}.{v}: preload is not modelled")
				if k.endswith(".GSR") and v != "DISABLED":
					raise Refuse(f"{tile}: {k}.{v}: GSR is not modelled")
				return
			raise Refuse(f"no model for {k}.{v} in {tile}")
		if self.ELECTRICAL.match(k):
			return	# electrical only, no logic: none of these is seen by the check
		if re.match(r"EBR\d\.", k):
			return	# checked when the block is read
		# MULT18X36 and MULT36: read with the lanes they sum (wide_mode). An ACC54 in use: read by emit_acc; a bypassed one passes PP to SUM and must set nothing else
		m = re.match(r"(ACC54_[01])\.", k)
		if m and (k.split(".")[-1], v) not in (("MODE", "NONE"), ("ACCUBYPS", "BYPASS")):
			g = re.fullmatch(r"DSP_[LR]_(\d+)", tt)
			t = self.dev.grid[tile]
			tiles = self.dsp.get((t["x"] - int(g.group(1)), t["y"])) if g else None
			if not tiles or self.group_enum(tiles, f"{m.group(1)}.ACCUBYPS") != "USED":
				raise Refuse(f"{tile}: {k}.{v} on a bypassed accumulator")
		if re.fullmatch(r"LRAM_\d(_15K)?", tt) and re.match(r"LRAM\d\.", k):
			return	# emit_lram, when logic reads the block
		if re.match(r"(PREADD9|MULT9|MULT18|REG18)_", k) or re.match(r"(ACC54|MULT18X36|MULT36)", k):
			return	# checked by read_dsp
		if re.fullmatch(r"DCC_[LRTBC]\d+\.DCCEN", k):
			return
		if k == "DCS0.DCSMODE":
			if v not in self.DCS_STATIC:
				raise Refuse(f"{tile}: DCS mode {v}: only the static modes ({', '.join(self.DCS_STATIC)}) are modelled")
			return	# dcs_sites, emit_dcs
		if re.fullmatch(r"PLL_\w+\.(MODE|CLKMUX_FB|LMMICLKMUX|LMMIRESETNMUX)", k):
			return	# pll_sites, emit_pll
		if re.fullmatch(r"OSC_CORE\.(" + "|".join(self.OSC_ENUMS) + r"|\w+MUX)", k):
			return	# osc_sites, emit_osc
		raise Refuse(f"no model for {k}.{v} in {tile}")

	# ---- the pads
	def parse_pdc(self, path):
		text = open(path).read()
		site = {}
		for m in re.finditer(r"ldc_set_location\s+-site\s+\{(\S+)\}\s+\[get_ports\s+\{([^}]+)\}\]", text):
			site[m.group(2)] = m.group(1)
		db = self.dev.d["iodb"]
		pads = {}
		ip = db["packages"].index(self.package)
		for pad in db["pads"]:
			if ip < len(pad["pins"]) and pad["pins"][ip] != "-":
				pads[pad["pins"][ip]] = pad
		W, H = max(t["x"] for t in self.dev.grid.values()), max(t["y"] for t in self.dev.grid.values())
		self.pad_of_port = {}
		for port, pin in site.items():
			pad = pads.get(pin)
			if pad is None:
				raise Refuse(f"pin {pin} of {port} is not in the database")
			side = pad["side"]
			x, y = {"L": (0, pad["offset"]), "R": (W, pad["offset"]), "T": (pad["offset"], 0), "B": (pad["offset"], H)}[side]
			self.pad_of_port[port] = (x, y, "AB"[pad["pio"]], pad["bank"])

	def pad_config(self, x, y, z, bank):
		tiles = [n for n, t in self.dev.grid.items() if t["x"] == x and t["y"] == y and t["tiletype"].startswith("SYSIO")]
		# 1.8 V banks keep half the settings in the tile to the side (bels.rs)
		tiles += [n for n, t in self.dev.grid.items() if t["x"] == x + 1 and t["y"] == y and t["tiletype"].startswith("SYSIO") and bank in (3, 4, 5)]
		tiles += [n for n, t in self.dev.grid.items() if t["x"] == x and t["y"] == y + 1 and t["tiletype"].endswith(("_REM", "_1_15K"))]
		if not tiles:
			raise Refuse(f"no IO tile at R{y}C{x}")
		if bank in (3, 4, 5):
			wire = ("DIFFIO18_CORE_IOA" if z == "A" else "SEIO18_CORE_IOB")
			base = self.group_enum(tiles, f"PIO{z}.SEIO18.BASE_TYPE")
		else:
			wire = f"SEIO33_CORE_IO{z}"
			base = self.group_enum(tiles, f"PIO{z}.BASE_TYPE")
		if not isinstance(base, str) or base == "NONE":
			# printed as no type when the pad's bits were split between lines of a shared tile (LIFCL-17): read it from the set bits. Only the direction is used.
			name = f"PIO{z}.SEIO18.BASE_TYPE" if bank in (3, 4, 5) else f"PIO{z}.BASE_TYPE"
			r = [o for o in self.b.match(tiles, name) if o != "NONE"]
			dirs = {o.split("_")[0] for o in r}
			if len(dirs) == 1:
				base = r[0]
		tmux = self.group_enum(tiles, f"PIO{z}.TMUX")
		return tiles, wire, base, tmux

	def build_pads(self):
		for port, (x, y, z, bank) in sorted(self.pad_of_port.items()):
			tiles, sfx, base, tmux = self.pad_config(x, y, z, bank)
			if not isinstance(base, str) or base == "NONE":
				raise Refuse(f"pad of {port} (R{y}C{x} PIO{z}): no IO setting")
			if base.startswith("INPUT_"):
				self.ports.append(("input", port + "$O"))
				self.pad_in[(x, y, f"JPADDI_{sfx}")] = port + "$O"
				continue
			bidir = base.startswith("BIDIR_")
			if not base.startswith("OUTPUT_") and not bidir:
				raise Refuse(f"pad of {port}: IO type {base} is not modelled")
			t = self.net((x, y, f"JPADDT_{sfx}"), "T")
			t_v = self.pin(t, tmux, "T")
			if bidir:	# the pad read back, as an input pad
				self.ports.append(("input", port + "$O"))
				self.pad_in[(x, y, f"JPADDI_{sfx}")] = port + "$O"
			self.ports.append(("output", port + "$I"))
			self.out.append(f"assign \\{port}$I  = {self.net((x, y, f'JPADDO_{sfx}'), 'I')};")
			self.pad_out[port] = (x, y, f"JPADDO_{sfx}")
			# a pad that is not always driven: its enable as the pad sees it (T high: not driven), for scripts/ecp5_wrap.py ("// pad" lines) and scripts/equiv_nexus.py
			rec = dict(pad=port, base=base, cfg={}, I=port + "$I")
			if bidir or t_v != "1'b0":
				self.ports.append(("output", port + "$T"))
				self.out.append(f"assign \\{port}$T  = {t_v};")
				rec["T"] = port + "$T"
				self.stats["tristate_pads"] = self.stats.get("tristate_pads", 0) + 1
			self.pads.append(rec)
			self.stats["net_pads"] += 1

	# ---- nets
	def is_output(self, w):
		x, y, n = w
		if RE_SLICE_OUT.match(n) or RE_RAMW_OUT.match(n):
			return "PLC" in self.dev.at.get((x, y), ())
		if RE_LRAM_OUT.match(n):
			return (x, y) in self.lram_sites
		m = RE_ACC_SUM.match(n)
		if m:
			# an ACC54 passes its PP (the REG18 outputs) to SUM when bypassed (fixed connections in the database); when used, SUM is its own output
			return self.acc_used(x, y, m.group(3))
		return bool(RE_EBR_OUT.match(n) or RE_REG18_OUT.match(n) or RE_PAD_OUT.match(n))

	def drivers(self, w):
		act = self.b.active.get(w)
		x, y, name = w
		out = list(act) if act else []
		for tt, dx, dy, s in self.dev.conn_ix.get(name, ()):
			# The database lists a pad's low-power input beside its normal one as fixed connections onto the same wire, with no bits to choose (1.8 V banks). nextpnr means the normal one.
			if s.startswith("JINLP_"):
				continue
			if tt in self.dev.at.get((x - dx, y - dy), ()):
				out.append(self.dev.res(x - dx, y - dy, s))
		out += self.dev.nonrel.get(w, [])
		if not act:
			for tt, dx, dy, z in self.dev.zero_ix.get(name, ()):
				if tt in self.dev.at.get((x - dx, y - dy), ()):
					out.append(self.dev.res(x - dx, y - dy, z))
			out += self.dev.nonrel.get(("zero", w), [])
		return out

	def root(self, w):
		"""the wire or constant driving a wire: a block's output, VCC, or None when nothing does"""
		if w == VCC:
			return VCC
		if w is None:
			return None
		m = self.memo.get(w, 0)
		if m != 0:
			return m
		# In a CCU2 slice the bit of the pips JOFX0 -> JF0, JDI0 is the bit of CCU2.INJECT.NO (one bit, two names in the database): unpack prints the pips
		# for every adder, and nextpnr, which means INJECT, routes JF0. So OFX0 of a CCU2 slice reads as its F0. Inferred; results/nexus-coverage.md.
		o = RE_OFX.match(w[2])
		if o and (w[0], w[1]) in self._plc and self.b.enum(self._plc[(w[0], w[1])], f"SLICE{o.group(1)}.MODE") == "CCU2":
			self.stats["ccu2_ofx"] = self.stats.get("ccu2_ofx", 0) + 1
			r = self.root((w[0], w[1], f"JF0_SLICE{o.group(1)}"))
			self.memo[w] = r
			return r
		if self.is_output(w) or w in self.pll_out or w in self.osc_out or w in self.dcs_out:
			self.memo[w] = w
			return w
		if w in self.visiting:
			return None
		if w in self.dcc_on:
			self.visiting.add(w)
			gate = self.is_dcc_gate(w)
			self.visiting.discard(w)
			if gate:
				self.memo[w] = w
				return w
		if w in self.visiting:
			return None
		self.visiting.add(w)
		roots = {self.root(s) for s in self.drivers(w)}
		roots.discard(None)
		self.visiting.discard(w)
		if len(roots) > 1:
			raise Refuse(f"R{w[1]}C{w[0]} {w[2]} has {len(roots)} drivers: " + ", ".join(sorted(str(r) for r in roots))[:300])
		r = next(iter(roots)) if roots else None
		if r is None and "_" in w[2] and not self.dev.has_any_driver(w) and not re.search(r"_(SLICE[ABCD]|DIMUX|DRMUX|CDMUX)$|CIBTEST|IOLOGIC_CORE", w[2]):
			raise Refuse(f"reads the output of a block without a model: R{w[1]}C{w[0]} {w[2]}")
		self.memo[w] = r
		return r

	def netname(self, w):
		x, y, n = w
		return f"R{y}C{x}_{n}"

	def net(self, w, what=""):
		"""Verilog for the signal on a wire; an undriven wire reads 1"""
		r = self.root(w)
		if r is None:
			self.stats["floating"] += 1
			return "1'b1"
		if r == VCC:
			return "1'b1"
		if r in self.pad_in:
			return f"\\{self.pad_in[r]} "
		if r not in self.queued:
			self.queued.add(r)
			self.queue.append(r)
		name = self.netname(r)
		self.wires.add(name)
		return f"\\{name} "

	@staticmethod
	def pin(net, mux, sig):
		"""a pin through its inversion mux; mux names the pin itself, or INV, 0, 1"""
		if isinstance(mux, tuple):
			mux = sig
		if mux == "INV":
			return {"1'b1": "1'b0", "1'b0": "1'b1"}.get(net, "~" + net)
		if mux == "0":
			return "1'b0"
		if mux == "1":
			return "1'b1"
		return net

	# ---- cells, on demand
	def emit(self, r):
		x, y, n = r
		m = RE_SLICE_OUT.match(n)
		if m:
			pin, s = m.group(1), m.group(2)
			if pin in ("Q0", "Q1"):
				return self.emit_ff(x, y, s, int(pin[1]))
			k = {"F0": 0, "F1": 1, "OFX0": 0, "FCO": 1, "INT_CARRY": 0}[pin]
			return self.emit_comb(x, y, s, k)
		m = RE_RAMW_OUT.match(n)
		if m:
			return self.emit_ramw(x, y)
		m = RE_EBR_OUT.match(n)
		if m:
			return self.emit_ebr(x, y)
		m = RE_REG18_OUT.match(n)
		if m:
			return self.emit_dsp(x, y, m.group(2))
		if RE_LRAM_OUT.match(n):
			return self.emit_lram(x, y)
		m = RE_ACC_SUM.match(n)
		if m:
			if m.group(1) == "1" and int(m.group(2)) >= 18:
				raise Refuse(f"logic reads R{y}C{x} {n}: nextpnr's accumulators use SUM1 0 to 17 only")
			return self.emit_acc(x, y, m.group(3))
		if r in self.dcc_on:
			return self.emit_dcc(x, y, n)
		if r in self.pll_out:
			return self.emit_pll(self.pll_out[r])
		if r in self.osc_out:
			return self.emit_osc(self.osc_out[r])
		if r in self.dcs_out:
			return self.emit_dcs(r)
		if RE_PAD_OUT.match(n):
			raise Refuse(f"logic reads pad R{y}C{x} {n}, which is not an input in the pin file")
		raise Refuse(f"no model for the block driving {n}")

	def emit_comb(self, x, y, s, k):
		key = (x, y, s, k)
		if key in self.done_comb:
			return
		self.done_comb.add(key)
		tile = self._plc[(x, y)]
		mode = self.b.enum(tile, f"SLICE{s}.MODE")
		if s in "AB" and self.b.enum(tile, "SLICEC.MODE") == "RAMW":
			mode = "DPRAM"
		if isinstance(mode, tuple):
			mode = "LOGIC"
		if mode not in ("LOGIC", "CCU2", "DPRAM"):
			raise Refuse(f"R{y}C{x} SLICE{s}: mode {mode}")
		init = self.b.wordval(tile, f"SLICE{s}.K{k}.INIT")
		inject = self.b.enum(tile, f"SLICE{s}.CCU2.INJECT")
		w = lambda p: (x, y, f"J{p}_SLICE{s}")
		pins = {p: self.net(w(f"{p}{k}")) for p in "ABCD"}
		# A pin that the contents do not depend on: the router may still have left another net on its wire. JD0 shares JC1 through JC1_DRMUX, so the C1 pin of a LUT that does
		# not use it sees JD0's net, which can even close a loop through logic that depends on this LUT. Not a logic path, and in simulation an x there would make the output x.
		# Tied off, except in LUT RAM, whose contents change.
		if mode != "DPRAM":
			for i, p in enumerate("ABCD"):
				if not lut_depends(init, i):
					pins[p] = "1'b0"
		f = self.netname(w(f"F{k}"))
		self.wires.add(f)
		con = [f".{p}({v})" for p, v in pins.items()] + [f".F(\\{f} )"]
		if mode == "CCU2":
			con.append(f".FCI({self.net(w('FCI' if k == 0 else 'INT_CARRY'))})")
			fco = self.netname(w("INT_CARRY" if k == 0 else "FCO"))
			self.wires.add(fco)
			con.append(f".FCO(\\{fco} )")
		if mode == "DPRAM":
			self.stats["ram"] += 1
			for i in range(4):
				con.append(f".WAD{i}({self.net(w(f'WAD{i}'))})")
			con.append(f".WDI({self.net(w(f'WDI{k}'))})")
			con.append(f".WCK({self.net(w('WCK'))})")
			con.append(f".WRE({self.net(w('WRE'))})")
		if k == 0:
			ofx = self.netname(w("OFX0"))
			self.wires.add(ofx)
			con.append(f".OFX(\\{ofx} )")
			con.append(f".SEL({self.net(w('SEL'))})")
			con.append(f".F1({self.net(w('F1'))})")
		self.stats["lut"] += 1
		self.out.append(f"NX_COMB #(.MODE(\"{mode}\"), .K({k}), .INIT(16'h{init:04x}), .INJECT(\"{inject}\")) \\R{y}C{x}_{s}_K{k}  ({', '.join(con)});")

	def emit_ff(self, x, y, s, k):
		tile = self._plc[(x, y)]
		if self.b.enum(tile, f"SLICE{s}.REG{k}.USED") != "YES":
			raise Refuse(f"logic reads flip-flop R{y}C{x} SLICE{s}.REG{k}, which is not configured as used")
		w = lambda p: (x, y, f"J{p}_SLICE{s}")
		e = lambda n: self.b.enum(tile, f"SLICE{s}.{n}")
		sel = e(f"REG{k}.SEL")
		d = self.net(w(f"DI{k}" if sel == "DL" else f"M{k}"))
		clk = self.pin(self.net(w("CLK")), e("CLKMUX"), "CLK")
		ce = self.pin(self.net(w("CE")), e("CEMUX"), "CE")
		lsr = self.pin(self.net(w("LSR")), e("LSRMUX"), "LSR")
		q = self.netname(w(f"Q{k}"))
		self.wires.add(q)
		self.stats["ff"] += 1
		self.done_ff.add((x, y, s, k))
		self.out.append(f"NX_FF #(.REGSET(\"{e(f'REG{k}.REGSET')}\"), .SRMODE(\"{e('SRMODE')}\")) \\R{y}C{x}_{s}_REG{k}  "
			f"(.CLK({clk}), .CE({ce}), .LSR({lsr}), .D({d}), .Q(\\{q} ));")

	def emit_ramw(self, x, y):
		if (x, y) in self.done_ramw:
			return
		self.done_ramw.add((x, y))
		tile = self._plc[(x, y)]
		if self.b.enum(tile, "SLICEC.MODE") != "RAMW":
			raise Refuse(f"logic reads the LUT RAM write port of R{y}C{x}, which is not configured")
		w = lambda p: (x, y, f"J{p}_SLICEC")
		for out, src in (("WADO0", "D0"), ("WADO1", "B0"), ("WADO2", "C0"), ("WADO3", "A0"), ("WDO0", "D1"), ("WDO1", "C1"), ("WDO2", "A1"), ("WDO3", "B1"), ("WREO", "LSR")):
			name = self.netname(w(out))
			self.wires.add(name)
			self.out.append(f"assign \\{name}  = {self.net(w(src))};")
		name = self.netname(w("WCKO"))
		self.wires.add(name)
		self.out.append(f"assign \\{name}  = {self.pin(self.net(w('CLK')), self.b.enum(tile, 'SLICEC.CLKMUX'), 'CLK')};")

	def emit_ebr(self, x, y):
		if (x, y) in self.done_ebr:
			return
		self.done_ebr.add((x, y))
		key = next(((x0, y0, z) for (x0, y0, z) in self.ebr if x0 == x and y0 == y), None)
		if key is None:
			raise Refuse(f"no EBR at R{y}C{x}")
		tiles = self.ebr[key]
		z = key[2]
		pre = f"EBR{z}."
		mode = self.ebr_mode(tiles, pre)
		if mode not in ("DP16K_MODE", "PDP16K_MODE", "PDPSC16K_MODE"):
			raise Refuse(f"R{y}C{x} EBR{z}: mode {mode} has no model")
		short = mode[:-5]
		par = {}
		def g(n):
			r = self.b.match(tiles, f"{pre}{mode}.{n}")
			return r[0] if len(r) == 1 else tuple(r)
		if short == "DP16K":
			par["WIDTH_A"], par["WIDTH_B"] = g("DATA_WIDTH_A"), g("DATA_WIDTH_B")
			par["RESET_A"], par["RESET_B"] = g("RESETMODE_A"), g("RESETMODE_B")
			par["RELEASE_A"], par["RELEASE_B"] = g("ASYNC_RST_RELEASE_A"), g("ASYNC_RST_RELEASE_B")
			par["OUTREG_A"], par["OUTREG_B"] = g("OUTREG_A"), g("OUTREG_B")
			cs_a, cs_b = "CSDECODE_A", "CSDECODE_B"
		else:
			# X32 and X36 are the same bits: the parity bits are there or not used
			w36 = lambda v: "X36" if v == ("X32", "X36") else v
			par["WIDTH_A"], par["WIDTH_B"] = w36(g("DATA_WIDTH_W")), w36(g("DATA_WIDTH_R"))
			par["RESET_A"] = par["RESET_B"] = g("RESETMODE")
			par["RELEASE_A"] = par["RELEASE_B"] = g("ASYNC_RST_RELEASE")
			par["OUTREG_A"] = par["OUTREG_B"] = g("OUTREG")
			cs_a, cs_b = "CSDECODE_W", "CSDECODE_R"
		for n in ("WIDTH_A", "WIDTH_B", "RESET_A", "RESET_B", "RELEASE_A", "RELEASE_B", "OUTREG_A", "OUTREG_B"):
			if not isinstance(par[n], str):
				raise Refuse(f"R{y}C{x} EBR{z}: {n} reads {par[n]}")
		for n in ("RELEASE_A", "RELEASE_B"):
			if par[n] not in ("SYNC", "ASYNC"):
				raise Refuse(f"R{y}C{x} EBR{z}: {n} reads {par[n]}")
		for n in ("OUTREG_A", "OUTREG_B"):
			if par[n] not in ("BYPASSED", "USED"):	# USED: modelled as in tools/nexus_ebr_sim.v (inferred)
				raise Refuse(f"R{y}C{x} EBR{z}: output register {par[n]} has no model")
			if par[n] == "USED":
				self.stats["ebr_outreg"] = self.stats.get("ebr_outreg", 0) + 1
		csa = self.group_word(tiles, f"{pre}{mode}.{cs_a}")
		csb = self.group_word(tiles, f"{pre}{mode}.{cs_b}")
		if "STATIC" not in self.b.match(tiles, pre + "INIT_DATA"):
			raise Refuse(f"R{y}C{x} EBR{z}: INIT_DATA {self.b.match(tiles, pre + 'INIT_DATA')}")
		wid = self.group_word(tiles, pre + "WID")
		mem = self.ebr_init(wid)
		memf = f"ebr_R{y}C{x}.mem"
		with open(os.path.join(self.work, memf), "w") as f:
			f.write("\n".join("%03x" % v for v in mem) + "\n")
		w = lambda p: (x, y, f"J{p}_EBR_CORE")
		def mux(n):
			r = self.b.match(tiles, f"{pre}DP16K_MODE.{n}MUX")
			return None if not r else (r[0] if len(r) == 1 else tuple(r))
		con = []
		for bus, n in (("DIA", 18), ("DIB", 18)):
			con.append(f".{bus}({{" + ", ".join(self.net(w(f"{bus}{i}")) for i in reversed(range(n))) + "})")
		for bus in ("ADA", "ADB"):
			bits = []
			for i in reversed(range(14)):
				v = self.net(w(f"{bus}{i}"))
				if i < 4:
					m = mux(f"{bus}{i}")
					if m is not None:
						v = self.pin(v, m, f"{bus}{i}")
				bits.append(v)
			con.append(f".{bus}({{" + ", ".join(bits) + "})")
		for p in ("CLKA", "CLKB", "CEA", "CEB", "WEA", "WEB", "RSTA", "RSTB"):
			con.append(f".{p}({self.pin(self.net(w(p)), mux(p), p)})")
		for p in ("CSA", "CSB"):
			con.append(f".{p}({{" + ", ".join(self.net(w(f"{p}{i}")) for i in (2, 1, 0)) + "})")
		for bus in ("DOA", "DOB"):
			names = [self.netname(w(f"{bus}{i}")) for i in reversed(range(18))]
			self.wires.update(names)
			con.append(f".{bus}({{" + ", ".join(f"\\{q} " for q in names) + "})")
		self.stats["ebr"] += 1
		parv = ", ".join(f'.{k}("{v}")' for k, v in sorted(par.items()))
		self.out.append(f"NX_EBR #(.MODE(\"{short}\"), {parv}, .CSDECODE_A(3'd{csa}), .CSDECODE_B(3'd{csb}), .INITFILE(\"{memf}\")) \\R{y}C{x}_EBR  ({', '.join(con)});")

	def ebr_mode(self, tiles, pre):
		"""MODE has bits in two tiles, some shared with DATA_WIDTH_*. A mode is out if it does not have its own bits, or if a set bit that belongs to some MODE option
		is not explained by its own options or settings."""
		name = pre + "MODE"
		types = lambda t: self.dev.types[self.dev.grid[t]["tiletype"]]["enums"]
		modes = sorted({o for t in tiles for o in types(t).get(name, {})})
		good = []
		for mode in modes:
			ok = True
			for t in tiles:
				tab = types(t)
				raw = self.b.raw.get(t, set())
				own = tab.get(name, {}).get(mode, [])
				if any(((b[0], b[1]) in raw) == b[2] for b in own):
					ok = False
					break
				why = {(b[0], b[1]) for b in own}
				for k, o in tab.items():
					if k.startswith(f"{pre}{mode}."):
						for bits in o.values():
							why |= {(b[0], b[1]) for b in bits}
				for wname, wbits in self.dev.types[self.dev.grid[t]["tiletype"]]["words"].items():	# CSDECODE_x: a bit of it can sit on another mode's bit
					if wname.startswith(f"{pre}{mode}."):
						for bits in wbits:
							why |= {(b[0], b[1]) for b in bits}
				for bits in tab.get(name, {}).values():
					if any((b[0], b[1]) in raw and (b[0], b[1]) not in why for b in bits):
						ok = False
			if ok:
				good.append(mode)
		if len(good) != 1:
			raise Refuse(f"EBR {tiles[0]}: its mode cannot be told ({good}): not modelled")
		return good[0]

	def ebr_init(self, wid):
		"""2048 9-bit words from the bus writes of this block"""
		d = self.dev.d
		base0, base1 = d["base"]["EBR_WID0"]["addr"], d["base"]["EBR_WID1"]["addr"]
		base = base0 + wid * (base1 - base0)
		mem = [0] * 2048
		for i in range(64):
			bits = d["ebr_words"].get("INITVAL_%02X" % i)
			if bits is None:
				raise Refuse("EBR_INIT: no word %02X in the database" % i)
			for pos, cfg in enumerate(bits):
				if not cfg or pos % 10 == 9:
					continue
				f, b, inv = cfg[0]
				val = (self.b.ip.get(base + f, 0) >> b) & 1
				if inv:
					val ^= 1
				mem[i * 32 + pos // 10] |= val << (pos % 10)
		return mem

	# DSP: the MULT9X9, MULT18X18, MULT18X36 and MULT36X36 macros, as nextpnr packs them: each lane's settings must be the ones it writes
	BEL_COL = {"0": 1, "1": 2, "2": 5, "3": 6}
	REG_OF = {"0": ("REG18_L0_0", "REG18_L0_1"), "1": ("REG18_L1_0", "REG18_L1_1"), "2": ("REG18_H0_0", "REG18_H0_1"), "3": ("REG18_H1_0", "REG18_H1_1")}
	MULT_OF = {r: (k, i) for k, rr in REG_OF.items() for i, r in enumerate(rr)}
	FIX_PREADD = dict(BYPASS_PREADD9="BYPASS", CSIGNED="DISABLED", OPC="INPUT_B_AS_PREADDER_OPERAND", PREADDCAS_EN="DISABLED", REGBYPSBR1="BYPASS",
		SHIFTBL="BYPASS", SHIFTBR="REGISTER", SIGNEDSTATIC_EN="DISABLED", SR_18BITSHIFT_EN="DISABLED", SUBSTRACT_EN="SUBTRACTION")
	FIX_MULT9 = dict(ASIGNED_OPERAND_EN="DISABLED", BYPASS_MULT9="USED", REGBYPSA2="BYPASS", REGBYPSB="BYPASS", SHIFTA="DISABLED", SIGNEDSTATIC_EN="DISABLED", SR_18BITSHIFT_EN="DISABLED")
	FIX_MULT18 = dict(MULT18X18="ENABLED", ROUNDHALFUP="DISABLED", ROUNDRTZI="ROUND_TO_ZERO", SFTEN="DISABLED")
	# the pre-adder (MULTPREADD9X9, MULTPREADD18X18): nextpnr sets these three, the rest as FIX_PREADD; PREADDCAS_EN carries from the L half into the H half
	PRE_USED = dict(BYPASS_PREADD9="USED", OPC="INPUT_C_AS_PREADDER_OPERAND")

	def dsp_key(self, x, y, reg):
		col = 3 if "_L" in reg else 7
		return (x - col, y + 1)

	def lane_check(self, tiles, bel, table, what):
		for n, want in table.items():
			got = self.group_enum(tiles, f"{bel}.{n}")
			if got is not None and got != want:
				raise Refuse(f"{what} {bel}: {n} is {got}: not modelled (only {want}, as nextpnr writes it for what Yosys maps)")

	def lane_enum(self, tiles, bel, name):
		"""an enum of a lane has its bits spread over several tiles (each prints what its own part looks like), so it is read from the set bits of them all"""
		r = self.b.match(tiles, f"{bel}.{name}")
		return r[0] if len(r) == 1 else tuple(r)

	# wide multipliers, as nextpnr's pack_dsps splits MULT18X36 and MULT36X36: MULT18X36_0 sums lanes 0 and 1 (REG18_L0_0, L0_1, L1_0 carry Z), MULT18X36_1
	# lanes 2 and 3 (REG18_H0_0, H0_1, H1_0); MULT36 sums both (REG18_L0_0 .. L1_1). Each lane is an 18 x 18 product of its own A and B halves
	WIDE = {"0": ("01", ("REG18_L0_0", "REG18_L0_1", "REG18_L1_0")), "1": ("23", ("REG18_H0_0", "REG18_H0_1", "REG18_H1_0"))}
	WIDE36 = ("0123", ("REG18_L0_0", "REG18_L0_1", "REG18_L1_0", "REG18_L1_1"))
	FIX_M1836 = dict(SFTEN="DISABLED", ROUNDHALFUP="DISABLED", ROUNDRTZI="ROUND_TO_ZERO")

	def wide_mode(self, tiles, what):
		"""which lanes of the block are summed: {lane: (group, lanes, REG18 cells)} for the lanes of a MULT18X36 or MULT36X36"""
		on = {j: self.lane_enum(tiles, f"MULT18X36_{j}", "MULT18X36") for j in "01"}
		m36 = self.lane_enum(tiles, "MULT36", "MULT36X36")
		for j, v in on.items():
			if v not in ("ENABLED", "DISABLED"):
				raise Refuse(f"{what}: MULT18X36_{j}.MULT18X36 reads {v}")
		if m36 not in ("ENABLED", "DISABLED"):
			raise Refuse(f"{what}: MULT36.MULT36X36 reads {m36}")
		out = {}
		if m36 == "ENABLED":
			want = {"0": "USED_AS_LOWER_BIT_GENERATION", "1": "USED_AS_HIGHER_BIT_GENERATION"}
			for j in "01":
				got = (on[j], self.lane_enum(tiles, f"MULT18X36_{j}", "MULT36"), self.lane_enum(tiles, f"MULT18X36_{j}", "MULT36X36H"))
				if got != ("ENABLED", "ENABLED", want[j]):
					raise Refuse(f"{what}: MULT36 is enabled but MULT18X36_{j} reads {got}: only the settings nextpnr writes for MULT36X36 are modelled")
				self.lane_check(tiles, f"MULT18X36_{j}", self.FIX_M1836, what)
			return {k: ("36", ) + self.WIDE36 for k in "0123"}
		for j, (lanes, regs) in self.WIDE.items():
			if on[j] == "ENABLED":
				got = (self.lane_enum(tiles, f"MULT18X36_{j}", "MULT36"), self.lane_enum(tiles, f"MULT18X36_{j}", "MULT36X36H"))
				if got != ("DISABLED", "USED_AS_LOWER_BIT_GENERATION"):
					raise Refuse(f"{what}: MULT18X36_{j} reads {got}: only the settings nextpnr writes for MULT18X36 are modelled")
				self.lane_check(tiles, f"MULT18X36_{j}", self.FIX_M1836, what)
				out.update({k: (j, lanes, regs) for k in lanes})
		return out

	def lane_ports(self, tiles, k, key, what, con, par, sfx, sides="LH"):
		"""the MULT18 lane k of a block (its MULT9 and PREADD9 pairs): A, B, signs and their registers, as ports and parameters named with sfx.
		sides: one half alone is a MULT9X9 (MULT18 off), its ports without the half's letter"""
		yb = key[1] - 1
		xm = key[0] + self.BEL_COL[k]
		mult18 = f"MULT18_{k}"
		if len(sides) == 2:
			self.lane_check(tiles, mult18, self.FIX_MULT18, what)
			if self.group_enum(tiles, f"{mult18}.MULT18X18") != "ENABLED":
				raise Refuse(f"{what}: lane {k} is read but {mult18} is not enabled")
		pre = set()
		for side in sides:
			hs = side if len(sides) == 2 else ""
			m9, pa = f"MULT9_{side}{k}", f"PREADD9_{side}{k}"
			for bel, want in ((m9, "MULT9_CORE"), (pa, "PREADD9_CORE")):
				modes = [v for v in self.group_enum_all(tiles, f"{bel}.MODE") if isinstance(v, str)]
				if want not in modes:
					raise Refuse(f"{what}: {bel} is not in mode {want}: {modes}")
			self.lane_check(tiles, m9, self.FIX_MULT9, what)
			wa = lambda p: (xm, yb, f"J{p}_MULT9_CORE_{m9}")
			wb = lambda p: (xm, yb, f"J{p}_PREADD9_CORE_{pa}")
			if self.lane_enum(tiles, pa, "BYPASS_PREADD9") == "USED":
				if sfx:
					raise Refuse(f"{what}: {pa}: a pre-adder in a wide multiplier is not modelled")
				fix = dict(self.FIX_PREADD, **self.PRE_USED, PREADDCAS_EN="ENABLED" if side == "H" and len(sides) == 2 else "DISABLED")
				self.lane_check(tiles, pa, fix, what)
				pre.add(side)
				con.append(f".C{hs}({{" + ", ".join(self.net(wb(f"C{i}")) for i in reversed(range(9))) + "})")
				con.append(f".SC{hs}({self.net(wb('C9'))})")
				e = lambda n: self.lane_enum(tiles, pa, n)
				con.append(f".CLKC{hs}({self.pin(self.net(wb('CLK')), e('CLKMUX'), 'CLK')})")
				con.append(f".CEC{hs}({self.pin(self.net(wb('CECL')), e('CECLMUX'), 'CECL')})")
				con.append(f".RSTC{hs}({self.pin(self.net(wb('RSTCL')), e('RSTCLMUX'), 'RSTCL')})")
				par[f"REGC{hs}"] = e("REGBYPSBL")
				par[f"RESETC{hs}"] = e("RESET")
			else:
				self.lane_check(tiles, pa, self.FIX_PREADD, what)
			con.append(f".A{hs}{sfx}({{" + ", ".join(self.net(wa(f"A{i}")) for i in reversed(range(9))) + "})")
			con.append(f".B{hs}{sfx}({{" + ", ".join(self.net(wb(f"B{i}")) for i in reversed(range(9))) + "})")
			con.append(f".SA{hs}{sfx}({self.net(wa('ASIGNED'))})")
			con.append(f".SB{hs}{sfx}({self.net(wb('BSIGNED'))})")
			for bel, pre_, wf, ce, rst in ((m9, "A" + hs, wa, "CEA", "RSTA"), (pa, "B" + hs, wb, "CEB", "RSTB")):
				e = lambda n: self.lane_enum(tiles, bel, n)
				con.append(f".CLK{pre_}{sfx}({self.pin(self.net(wf('CLK')), e('CLKMUX'), 'CLK')})")
				con.append(f".CE{pre_}{sfx}({self.pin(self.net(wf(ce)), e(ce + 'MUX'), ce)})")
				con.append(f".RST{pre_}{sfx}({self.pin(self.net(wf(rst)), e(rst + 'MUX'), rst)})")
				par[f"REG{pre_}{sfx}"] = e("REGBYPSA1" if bel == m9 else "REGBYPSBR0")
				par[f"RESET{pre_}{sfx}"] = e("RESET")
		if pre and len(pre) != len(sides):
			raise Refuse(f"{what}: lane {k}: the pre-adder is on in half {sorted(pre)} only")
		return bool(pre)

	def out_ports(self, tiles, key, what, regs, con, par, pfx="O"):
		"""REG18 cells carrying a product: output i on Z{i}, with its register. pfx P: the pipeline register of an accumulator, read by the ACC54 only"""
		yb = key[1] - 1
		for i, r in enumerate(regs):
			xr = key[0] + (3 if "_L" in r else 7)
			modes = [v for v in self.group_enum_all(tiles, f"{r}.MODE") if isinstance(v, str)]
			if "REG18_CORE" not in modes:
				raise Refuse(f"{what}: {r} is not in mode REG18_CORE: {modes}")
			wr = lambda p: (xr, yb, f"J{p}_REG18_CORE_{r}")
			e = lambda n: self.lane_enum(tiles, r, n)
			con.append(f".CLK{pfx}{i}({self.pin(self.net(wr('CLK')), e('CLKMUX'), 'CLK')})")
			con.append(f".CE{pfx}{i}({self.pin(self.net(wr('CEP')), e('CEPMUX'), 'CEP')})")
			con.append(f".RST{pfx}{i}({self.pin(self.net(wr('RSTP')), e('RSTPMUX'), 'RSTP')})")
			par[f"REG{pfx}{i}"] = e("REGBYPS")
			par[f"RESET{pfx}{i}"] = e("RESET")
			if pfx != "O":
				continue
			names = [self.netname(wr(f"PP{b}")) for b in reversed(range(18))]
			self.wires.update(names)
			con.append(f".Z{i}({{" + ", ".join(f"\\{q} " for q in names) + "})")

	def emit_dsp(self, x, y, reg):
		k, half = self.MULT_OF[reg]
		key = self.dsp_key(x, y, reg)
		tiles = self.dsp.get(key)
		if tiles is None:
			raise Refuse(f"no DSP block for {reg} at R{y}C{x}")
		what = f"DSP R{key[1]}C{key[0]}"
		wide = self.wide_mode(tiles, what)
		par, con = {}, []
		if k in wide or any(reg in w[2] for w in wide.values()):
			grp = next((w for w in wide.values() if reg in w[2]), None)
			if grp is None:
				raise Refuse(f"{what}: {reg} is read but lane {k} is part of a wide multiplier whose output it does not carry")
			g, lanes, regs = grp
			if (key, "W" + g) in self.done_dsp:
				return
			self.done_dsp.add((key, "W" + g))
			for r, kk in enumerate(lanes):
				self.lane_ports(tiles, kk, key, what, con, par, str(r))
			self.out_ports(tiles, key, what, regs, con, par)
			for n, v in par.items():
				if not isinstance(v, str):
					raise Refuse(f"{what}: {n} reads {v}")
			self.stats["mult18"] += len(lanes)
			cell = "NX_MULT36X36" if g == "36" else "NX_MULT18X36"
			parv = ", ".join(f'.{n}("{v}")' for n, v in sorted(par.items()))
			self.out.append(f"{cell} #({parv}) \\R{key[1] - 1}C{key[0] + self.BEL_COL[lanes[0]]}_{cell[3:]}  ({', '.join(con)});")
			return
		if self.group_enum(tiles, f"MULT18_{k}.MULT18X18") == "DISABLED":
			# MULT9X9: nextpnr puts its MULT9 and PREADD9 on one half of lane k and its REG18 on that half's (arch.cc, is_9x9_18x18); MULT18 is unused
			side = "LH"[half]
			if (key, k + side) in self.done_dsp:
				return
			self.done_dsp.add((key, k + side))
			pa = self.lane_ports(tiles, k, key, what, con, par, "", side)
			self.out_ports(tiles, key, what, (reg, ), con, par)
			for n, v in par.items():
				if not isinstance(v, str):
					raise Refuse(f"{what}: {n} reads {v}")
			self.stats["mult9"] += 1
			parv = ", ".join(f'.{n}("{v}")' for n, v in sorted(par.items()))
			self.out.append(f"NX_MULT{'PREADD' if pa else ''}9X9 #({parv}) \\R{key[1] - 1}C{key[0] + self.BEL_COL[k]}_MULT9{side}  ({', '.join(con)});")
			return
		if (key, k) in self.done_dsp:
			return
		self.done_dsp.add((key, k))
		pa = self.lane_ports(tiles, k, key, what, con, par, "")
		self.out_ports(tiles, key, what, self.REG_OF[k], con, par)
		for n, v in par.items():
			if not isinstance(v, str):
				raise Refuse(f"{what}: {n} reads {v}")
		self.stats["mult18"] += 1
		parv = ", ".join(f'.{n}("{v}")' for n, v in sorted(par.items()))
		self.out.append(f"NX_MULT{'PREADD' if pa else ''}18X18 #({parv}) \\R{key[1] - 1}C{key[0] + self.BEL_COL[k]}_MULT18  ({', '.join(con)});")

	# the accumulator (ACC54) as nextpnr's pack_dsps sets it: MULTADDSUB18X18 (ACCUMODE MODE7) on the MULT18 lane beside it (ACC54_0: lane 0, ACC54_1: lane 2),
	# MULTADDSUB9X9WIDE (MODE4) on the four halves of the two lanes beside it. The products reach it through those lanes' REG18 cells (PP0..71 of the ACC54
	# are their PP: fixed connections in the database), which hold the macro's pipeline register. MULTADDSUB36X36 (MODE2 and MODE6, two ACC54) is refused.
	ACC_COL = {"ACC54_0": 3, "ACC54_1": 7}
	ACC_LANES = {"ACC54_0": "01", "ACC54_1": "23"}
	FIX_ACC = dict(ACC108CASCADE="BYPASSCASCADE", ACCUBYPS="USED", ADDSUBSIGNREGBYPS3="BYPASS", ADDSUB_CTRL="ADD_ADD_CTRL_54_BIT_ADDER", CASCOUTREGBYPS="BYPASS",
		CINREGBYPS3="BYPASS", CONSTSEL="BYPASS", CREGBYPS3="BYPASS", DSPCASCADE="DISABLED", GSR="DISABLED", LOADREGBYPS3="BYPASS", M9ADDSUBREGBYPS3="BYPASS",
		M9ADDSUB_CTRL="ADDITION", ROUNDHALFUP="DISABLED", ROUNDRTZI="ROUND_TO_ZERO", SFTEN="DISABLED", SIGN="DISABLED", STATICOPCODE_EN="DISABLED")
	# the settings that vary, as the model's parameters: C, add/sub with the sign, load, carry in (MODE7), the 9 x 9 add/subs (MODE4): two stages each
	ACC_REGS = dict(REGC1="CREGBYPS1", REGC2="CREGBYPS2", REGAS1="ADDSUBSIGNREGBYPS1", REGAS2="ADDSUBSIGNREGBYPS2", REGLD1="LOADREGBYPS1",
		REGLD2="LOADREGBYPS2", REGOUT="OUTREGBYPS", RESETACC="RESET")
	# MODE7 reads no M9ADDSUB (open, they read 1). MODE4 keeps the carry in: the macro has none, but its pin shares a CIB wire that nextpnr may route a C bit to
	# (for the pre-adders' C pins, "for routeability"), so it is in the model: a bitstream that feeds it anything but 0 fails the check, where the hard block
	# might ignore it (unknown); never the other way round
	ACC_MODE = {"MODE7": ("NX_MULTADDSUB18X18", dict(REGCIN1="CINREGBYPS1", REGCIN2="CINREGBYPS2"), ("CIN", )),
		"MODE4": ("NX_MULTADDSUB9X9WIDE", dict(REGCIN1="CINREGBYPS1", REGCIN2="CINREGBYPS2", REGM9AS1="M9ADDSUBREGBYPS1", REGM9AS2="M9ADDSUBREGBYPS2"),
			("CIN", "M9ADDSUB0", "M9ADDSUB1"))}

	def acc_key(self, x, y, bel):
		return (x - self.ACC_COL[bel], y + 1)

	def acc_used(self, x, y, bel):
		tiles = self.dsp.get(self.acc_key(x, y, bel))
		return bool(tiles) and self.group_enum(tiles, f"{bel}.ACCUBYPS") == "USED"

	def emit_acc(self, x, y, bel):
		key = self.acc_key(x, y, bel)
		tiles = self.dsp[key]
		what = f"DSP R{key[1]}C{key[0]}"
		if (key, bel) in self.done_dsp:
			return
		self.done_dsp.add((key, bel))
		modes = [v for v in self.group_enum_all(tiles, f"{bel}.MODE") if isinstance(v, str)]
		if "ACC54_CORE" not in modes:
			raise Refuse(f"{what}: {bel} is not in mode ACC54_CORE: {modes}")
		self.lane_check(tiles, bel, self.FIX_ACC, what)
		e = lambda n: self.lane_enum(tiles, bel, n)
		mode = e("ACCUMODE")
		if mode not in self.ACC_MODE:
			raise Refuse(f"{what}: {bel}.ACCUMODE is {mode}: only MODE7 (MULTADDSUB18X18) and MODE4 (MULTADDSUB9X9WIDE) are modelled")
		cell, regs, pins = self.ACC_MODE[mode]
		lanes = self.ACC_LANES[bel]
		if any(k in self.wide_mode(tiles, what) for k in lanes):
			raise Refuse(f"{what}: {bel} sits beside lanes of a wide multiplier")
		w = lambda p: (x, y, f"J{p}_ACC54_CORE_{bel}")
		par, con = {}, []
		if mode == "MODE7":
			k = lanes[0]
			if self.lane_ports(tiles, k, key, what, con, par, ""):
				raise Refuse(f"{what}: lane {k}: a pre-adder before the accumulator is not modelled")
			self.out_ports(tiles, key, what, self.REG_OF[k], con, par, "P")
			if self.net(w("ADDSUB0")) != self.net(w("ADDSUB1")):
				raise Refuse(f"{what}: {bel}: ADDSUB0 and ADDSUB1 differ: nextpnr drives both from the macro's ADDSUB")
			self.stats["mult18"] += 1
		else:
			for i in range(4):
				k = lanes[i // 2]
				if self.group_enum(tiles, f"MULT18_{k}.MULT18X18") != "DISABLED":
					raise Refuse(f"{what}: {bel} in MODE4 but MULT18_{k} is enabled")
				self.lane_ports(tiles, k, key, what, con, par, str(i), "LH"[i % 2])
			self.out_ports(tiles, key, what, [self.REG_OF[lanes[i // 2]][i % 2] for i in range(4)], con, par, "P")
			self.stats["mult9"] += 4
		con.append(f".CLK({self.pin(self.net(w('CLK')), e('CLKMUX'), 'CLK')})")
		for p in ("CEC", "RSTC", "CECTRL", "RSTCTRL", "CEO", "RSTO", "CECIN", "RSTCIN"):
			con.append(f".{p}({self.pin(self.net(w(p)), e(p + 'MUX'), p)})")
		for p in ("LOAD", "ADDSUB0", "ADDSUB1", "SIGNEDI") + pins:
			con.append(f".{p}({self.net(w(p))})")
		con.append(".C({" + ", ".join(self.net(w(f"CINPUT{i}")) for i in reversed(range(54))) + "})")
		for n, f in dict(self.ACC_REGS, **regs).items():
			par[n] = e(f)
		for j, wid in ((0, 36), (1, 18)):
			names = [self.netname(w(f"SUM{j}{b}")) for b in reversed(range(wid))]
			self.wires.update(names)
			con.append(f".Z{j}({{" + ", ".join(f"\\{q} " for q in names) + "})")
		for n, v in par.items():
			if not isinstance(v, str):
				raise Refuse(f"{what}: {n} reads {v}")
		self.stats["acc"] = self.stats.get("acc", 0) + 1
		parv = ", ".join(f'.{n}("{v}")' for n, v in sorted(par.items()))
		self.out.append(f"{cell} #({parv}) \\R{y}C{x}_{bel}  ({', '.join(con)});")

	# ---- large RAM (LRAM): DPSC512K as Yosys infers it (techlibs/lattice/lrams_nexus.txt, lrams_map_nexus.v) and nextpnr packs it (pack_lram, write_lram).
	# Per port: CE gates the port; a write (WE) stores the bytes whose BEN_N is low; a read happens when the port does not write, so a write keeps DO
	# ("no_change"); RST clears DO (SYNC: in place of a read, so not during a write; ASYNC: at once); the other port's write is seen next cycle ("old"). 16k x 32 words,
	# contents in 128 words of 128 40-bit slots (32 used) at the block's base + 0x280 per word (prjoxide chip.rs). What Yosys never writes is refused.
	LRAM_BELS = {"LRAM_0": (-1, -5, "LRAM0"), "LRAM_1": (-1, -1, "LRAM1"), "LRAM_0_15K": (-1, 0, "LRAM0"), "LRAM_1_15K": (-1, 0, "LRAM1"),
		"LRAM_2_15K": (0, -1, "LRAM2"), "LRAM_3_15K": (0, -1, "LRAM3"), "LRAM_4_15K": (0, -1, "LRAM4")}	# prjoxide bels.rs
	FIX_LRAM = dict(ECC_BYTE_SEL="BYTE_EN", GSR="DISABLED", OUT_REGMODE_A="NO_REG", OUT_REGMODE_B="NO_REG", UNALIGNED_READ="DISABLE",
		DATA_PRESERVE="DISABLE", SP_EN="DISABLE", RST_AB_EN="RESET_AB_DISABLE")

	def find_lram_sites(self):
		out = {}
		for name, t in self.dev.grid.items():
			b = self.LRAM_BELS.get(t["tiletype"])
			if b:
				out[(t["x"] + b[0], t["y"] + b[1])] = (name, b[2])
		return out

	def lram_init(self, x, y):
		d = self.dev.d
		base = None
		for xx in (x, 1 if x == 0 else x):	# nextpnr names a LIFCL-17 block at column 0 as column 1 (fasm.cc write_lram)
			r = d["base"].get(f"LRAM_CORE_R{y}C{xx}")
			if r:
				base = r["addr"]
				break
		if base is None:
			raise Refuse(f"LRAM R{y}C{x}: no base address in the database")
		w = d["lram_word"]
		mem = [0] * 16384
		for i in range(128):
			for pos, cfg in enumerate(w):
				if not cfg:
					continue
				f, b, inv = cfg[0]
				val = ((self.b.ip.get(base + 0x280 * i + f, 0) >> b) & 1) ^ inv
				if not val:
					continue
				k, bit = divmod(pos, 40)
				if bit >= 32:
					raise Refuse(f"LRAM R{y}C{x}: INITVAL_{i:02X} sets bit {bit} of slot {k}, which a 32-bit word does not use")
				mem[i * 128 + k] |= 1 << bit
		return mem

	def emit_lram(self, x, y):
		if ("LRAM", x, y) in self.done_dsp:
			return
		self.done_dsp.add(("LRAM", x, y))
		tile, bel = self.lram_sites[(x, y)]
		what = f"LRAM R{y}C{x}"
		e = lambda n: self.group_enum([tile], f"{bel}.{n}")
		mode = e("MODE")
		if mode not in (None, "LRAM_CORE"):
			raise Refuse(f"{what}: MODE {mode}")
		self.lane_check([tile], bel, self.FIX_LRAM, what)
		w = lambda p: (x, y, f"J{p}_LRAM_CORE")
		con, par, we = [], {}, {}
		con.append(f".CLK({self.pin(self.net(w('CLK')), e('CLKMUX'), 'CLK')})")
		for s in "AB":
			cs = self.pin(self.net(w("CS" + s)), e(f"CS{s}MUX"), "CS" + s)
			if cs != "1'b1":
				raise Refuse(f"{what}: CS{s} is {cs.strip()}: only a chip select tied high (as Yosys maps it) is modelled")
			con.append(f".CE{s}({self.net(w('CE' + s))})")
			we[s] = self.pin(self.net(w('WE' + s)), e(f'WE{s}MUX'), 'WE' + s)
			con.append(f".WE{s}({we[s]})")
			con.append(f".RST{s}({self.pin(self.net(w('RST' + s)), e(f'RST{s}MUX'), 'RST' + s)})")
			con.append(f".AD{s}({{" + ", ".join(self.net(w(f"AD{s}{i}")) for i in reversed(range(14))) + "})")
			con.append(f".DI{s}({{" + ", ".join(self.net(w(f"DI{s}{i}")) for i in reversed(range(32))) + "})")
			con.append(f".BEN{s}_N({{" + ", ".join(self.net(w(f"BEN{s}_N{i}")) for i in reversed(range(4))) + "})")
			names = [self.netname(w(f"DO{s}{i}")) for i in reversed(range(32))]
			self.wires.update(names)
			con.append(f".DO{s}({{" + ", ".join(f"\\{q} " for q in names) + "})")
		par["RESETMODE"] = e("RESETMODE")
		if par["RESETMODE"] not in ("SYNC", "ASYNC"):
			raise Refuse(f"{what}: RESETMODE reads {par['RESETMODE']}")
		par["ASYNC_RST_RELEASE"] = e("ASYNC_RST_RELEASE")
		if par["ASYNC_RST_RELEASE"] not in ("SYNC", "ASYNC"):
			raise Refuse(f"{what}: ASYNC_RST_RELEASE reads {par['ASYNC_RST_RELEASE']}")
		# single port (nextpnr: SP512K): port A as in the other modes; port B has no model, its outputs read as unknown (tools/nexus_ebr_sim.v)
		par["EBR_SP_EN"] = e("EBR_SP_EN")
		if par["EBR_SP_EN"] not in ("DISABLE", "ENABLE"):
			raise Refuse(f"{what}: EBR_SP_EN reads {par['EBR_SP_EN']}")
		if par["EBR_SP_EN"] == "ENABLE" and we["B"] != "1'b0":	# the model ignores port B there: it must not write
			raise Refuse(f"{what}: single port, but port B's write enable is {we['B'].strip()}, not tied low: not modelled")
		mem = self.lram_init(x, y)
		memf = f"lram_R{y}C{x}.mem"
		with open(os.path.join(self.work, memf), "w") as f:
			f.write("\n".join("%08x" % v for v in mem) + "\n")
		self.stats["lram"] = self.stats.get("lram", 0) + 1
		self.out.append(f"NX_LRAM #(.RESETMODE(\"{par['RESETMODE']}\"), .ASYNC_RST_RELEASE(\"{par['ASYNC_RST_RELEASE']}\"), .EBR_SP_EN(\"{par['EBR_SP_EN']}\"), .INITFILE(\"{memf}\")) \\R{y}C{x}_LRAM  ({', '.join(con)});")

	def check_ip(self):
		"""configuration bytes of a hard block other than EBR contents (PLL, DPHY: addresses below the EBR region): no model, so a bitstream that sets them is refused"""
		for a, v in self.b.ip.items():
			if v and not 0x20000000 <= a < 0x30000000 and not any(lo <= a < hi for lo, hi in self.pll_ranges):
				raise Refuse(f"hard block configuration at 0x{a:08x} is not modelled")

	def dcc_sites(self):
		"""DCCs with the gate feature on, by their output wire: the database says "DCC bypassed (0) or used as gate (1)". nextpnr routes clocks through DCCs with it off
		("DCC route-thru"), so off means transparent, as the database's text says too."""
		on = {}
		for tile, feats in self.b.feat.items():
			for k, v in feats.items():
				m = re.fullmatch(r"DCC_([LRTBC])(\d+)\.DCCEN", k)
				if not m or v == "0":
					continue
				t = self.dev.grid[tile]
				x, y, i = t["x"] - (m.group(1) == "R"), t["y"] - (m.group(1) == "C"), m.group(2)
				ce = (x, y, f"JCE_DCC_DCC{i}")
				if not self.dev.has_any_driver(ce):
					raise Refuse(f"{tile}: {k}: no wire {ce} in the database, cannot tell its enable")
				on[(x, y, f"JCLKO_DCC_DCC{i}")] = ((x, y, f"JCLKI_DCC_DCC{i}"), ce)
		return on

	def is_dcc_gate(self, w):
		"""a DCC's output is a block output when its gate is on and its enable is live; with the enable high (or floating, read high) it passes the clock"""
		if w not in self.dcc_on:
			return False
		ce = self.root(self.dcc_on[w][1])
		return ce is not None and ce != VCC

	def emit_dcc(self, x, y, n):
		w = (x, y, n)
		if w in self.done_dcc:
			return
		self.done_dcc.add(w)
		clki, ce = self.dcc_on[w]
		self.stats["dcc_gate"] = self.stats.get("dcc_gate", 0) + 1
		self.out.append(f"NX_DCC #() \\R{y}C{x}_{n[6:]}  (.CLKI({self.net(clki)}), .CE({self.net(ce)}), .CLKO(\\{self.netname(w)} ));")

	# ---- PLL: PLL_CORE as nextpnr writes it. Settings from the IP bus bytes through Oxide's iptypes/PLL_CORE.ron, pins as the tile type names its wires; the
	# behaviour is a stand-in (lib/nexus/hard_sim.v), so the check shows connections and the formal check compares pins and every setting
	PLL_WIRE = re.compile(r"^J(\w+)_PLL_CORE_PLL_LMMI$")
	# inputs the PLL primitive has no port for (Yosys's cells_bb_nexus.v), so no design drives them: not read. ENEXT comes from the feedback mux block
	PLL_NO_PORT = {"ENEXT", "OPCGLDCK", "REFDETRESET", "SCANCLK", "SCANRST", "ZRSEL3"}

	def pll_sites(self):
		"""PLLs in PLL_CORE mode by tile: pins (wires the database drives are inputs), IP region"""
		sites, self.pll_out, self.pll_ranges, self.done_pll = {}, {}, [], set()
		for tile, feats in self.b.feat.items():
			for k, v in feats.items():
				m = re.fullmatch(r"(PLL_\w+)\.MODE", k)
				if not m:
					continue
				if v != "PLL_CORE":
					raise Refuse(f"{tile}: {k}.{v}: no model")
				bel = m.group(1)
				t = self.dev.grid[tile]
				data = self.dev.types[t["tiletype"]]
				pins = {}
				for to, srcs in list(data["conns"].items()) + list(data["pips"].items()):
					for n in [to] + [s if isinstance(s, str) else s[0] for s in srcs]:
						w = self.dev.res(t["x"], t["y"], n)
						p = self.PLL_WIRE.match(w[2]) if isinstance(w, tuple) else None
						if p:
							pins[p.group(1)] = w
				reg = self.dev.d["base"].get(bel)
				if not pins or reg is None:
					raise Refuse(f"{tile}: {bel}: no pins or no IP region in the database")
				site = dict(tile=tile, bel=bel, x=t["x"], y=t["y"], pins=pins, outs={p for p, w in pins.items() if not self.dev.has_any_driver(w)}, base=reg["addr"], size=1 << reg["abits"])
				sites[tile] = site
				self.pll_ranges.append((site["base"], site["base"] + site["size"]))
				for p in site["outs"]:
					self.pll_out[pins[p]] = site
		return sites

	def pll_params(self, site):
		"""every PLL_CORE setting from the IP bytes; a set bit no setting holds is refused"""
		d, ip, base = self.dev.d, self.b.ip, site["base"]
		val = lambda f, b: (ip.get(base + f, 0) >> b) & 1
		known, par = set(), {}
		for k, bits in d["pll_words"].items():
			x = 0
			for i, w in enumerate(bits):
				known.update((f, b) for f, b, _ in w)
				if w:
					f, b, inv = w[0]
					x |= (val(f, b) ^ int(inv)) << i
			par[k] = str(x)
		for k, opts in d["pll_enums"].items():
			good = []
			for o, bits in opts.items():
				known.update((f, b) for f, b, _ in bits)
				if all(val(f, b) == (0 if inv else 1) for f, b, inv in bits):
					good.append((len(bits), o))
			top = max((n for n, _ in good), default=-1)
			best = [o for n, o in good if n == top]
			if not best:
				raise Refuse(f"{site['tile']}: PLL setting {k}: no option of the database matches")
			par[k] = "|".join(sorted(best))	# the database gives some options the same bits (V2I_KVCO_SEL 10 to 35 and 85): any of them
		# byte 0 bit 0: prjoxide's "special PLL enable/update bit", set for every PLL it configures (chip.rs); no setting of the database
		if not val(0, 0):
			raise Refuse(f"{site['tile']}: the PLL's enable/update bit (IP byte 0, bit 0) is clear")
		known.add((0, 0))
		for a in range(base, base + site["size"]):
			for b in range(8):
				if (ip.get(a, 0) >> b) & 1 and (a - base, b) not in known:
					raise Refuse(f"{site['tile']}: PLL IP bit {a - base}.{b} is set and no setting in the database holds it")
		return par

	def emit_pll(self, site):
		if site["tile"] in self.done_pll:
			return
		self.done_pll.add(site["tile"])
		par = self.pll_params(site)
		tile, bel = site["tile"], site["bel"]
		par["CLKMUX_FB"] = self.b.enum(tile, f"{bel}.CLKMUX_FB")
		if not isinstance(par["CLKMUX_FB"], str):
			raise Refuse(f"{tile}: {bel}.CLKMUX_FB reads {par['CLKMUX_FB']}")
		con = []
		for p, w in sorted(site["pins"].items()):
			if p in self.PLL_NO_PORT:
				continue
			if p in site["outs"]:
				n = self.netname(w)
				self.wires.add(n)
				con.append(f".{p}(\\{n} )")
				continue
			net = self.net(w)
			mux = {"LMMICLK": "LMMICLKMUX", "LMMIRESETN": "LMMIRESETNMUX"}.get(p)
			if mux:
				net = self.pin(net, self.b.enum(tile, f"{bel}.{mux}"), p)
			con.append(f".{p}({net})")
		self.stats["pll"] = self.stats.get("pll", 0) + 1
		parv = ", ".join(f'.{k}("{v}")' for k, v in sorted(par.items()))
		self.out.append(f"NX_PLL #({parv}) \\R{site['y']}C{site['x']}_{bel}  ({', '.join(con)});")

	# ---- oscillator: OSC_CORE as nextpnr writes it (settings in its tile); the clocks are a stand-in (lib/nexus/hard_sim.v)
	OSC_WIRE = re.compile(r"^J(\w+)_OSC_CORE$")
	OSC_ENUMS = ("HF_OSC_EN", "HF_FABRIC_EN", "HFDIV_FABRIC_EN", "LF_FABRIC_EN", "LF_OUTPUT_EN", "DTR_EN", "DEBUG_N")
	OSC_NO_PORT = {f"{s}TRMFAB{i}" for s in ("HF", "LF") for i in range(9)}	# trim inputs the OSCA primitive has no port for

	def osc_sites(self):
		"""tiles with an OSC_CORE setting: pins (wires the database drives are inputs)"""
		sites, self.osc_out, self.done_osc = {}, {}, set()
		for tile in set(self.b.feat) | set(self.b.word):
			if not any(k.startswith("OSC_CORE.") for k in list(self.b.feat.get(tile, {})) + list(self.b.word.get(tile, {}))):
				continue
			t = self.dev.grid[tile]
			data = self.dev.types[t["tiletype"]]
			pins = {}
			for to, srcs in list(data["conns"].items()) + list(data["pips"].items()):
				for n in [to] + [s if isinstance(s, str) else s[0] for s in srcs]:
					w = self.dev.res(t["x"], t["y"], n)
					p = self.OSC_WIRE.match(w[2]) if isinstance(w, tuple) else None
					if p:
						pins[p.group(1)] = w
			site = dict(tile=tile, x=t["x"], y=t["y"], pins=pins, outs={p for p, w in pins.items() if not self.dev.has_any_driver(w)})
			sites[tile] = site
			for p in site["outs"]:
				self.osc_out[pins[p]] = site
		return sites

	# ---- the clock switch (DCS, in a CMUX_0 tile; its pins one row up, the database's "N1:" wires). Static modes only: BUF0 and BUF1 pass CLK0 or CLK1, GND
	# (no bits) and VCC hold the output. The dynamic ones (DCS, DCS_1, BUFGCECLK*) hand over on SEL glitch-free, with a timing no open source gives: refused.
	DCS_STATIC = ("BUF0", "BUF1", "GND", "VCC")

	def dcs_sites(self):
		out = {}
		for tile, t in self.dev.grid.items():
			if t["tiletype"] == "CMUX_0":
				out[(t["x"], t["y"] - 1, "JDCSOUT_DCS_DCSIP")] = tile
		return out

	def emit_dcs(self, w):
		self.done_dcs = getattr(self, "done_dcs", set())
		if w in self.done_dcs:
			return
		self.done_dcs.add(w)
		tile = self.dcs_out[w]
		mode = self.b.enum(tile, "DCS0.DCSMODE")
		if mode not in self.DCS_STATIC:
			raise Refuse(f"{tile}: DCS mode {mode}: only the static modes are modelled")
		x, y = w[0], w[1]
		con = [f".{p}({self.net((x, y, f'J{p}_DCS_DCSIP'))})" for p in ("CLK0", "CLK1", "SEL", "SELFORCE")]
		n = self.netname(w)
		self.wires.add(n)
		self.stats["dcs"] = self.stats.get("dcs", 0) + 1
		self.out.append(f"NX_DCS #(.DCSMODE(\"{mode}\")) \\R{y}C{x}_DCS  ({', '.join(con)}, .DCSOUT(\\{n} ));")

	def emit_osc(self, site):
		if site["tile"] in self.done_osc:
			return
		self.done_osc.add(site["tile"])
		tile = site["tile"]
		par = {}
		for n in self.OSC_ENUMS:
			v = self.b.enum(tile, f"OSC_CORE.{n}")
			if not isinstance(v, str):
				raise Refuse(f"{tile}: OSC_CORE.{n} reads {v}")
			# no line: no bit of it is set, which is also what a setting nextpnr never writes reads as; marked so the formal check can tell
			par[n] = v + ("*" if f"OSC_CORE.{n}" not in self.b.feat.get(tile, {}) else "")
		for n in ("HF_CLK_DIV", "HF_SED_SEC_DIV"):
			par[n] = str(self.b.wordval(tile, f"OSC_CORE.{n}"))
		con = []
		for p, w in sorted(site["pins"].items()):
			if p in self.OSC_NO_PORT:
				continue
			if p in site["outs"]:
				n = self.netname(w)
				self.wires.add(n)
				con.append(f".{p}(\\{n} )")
			else:
				mux = self.b.enum(tile, f"OSC_CORE.{p}MUX")
				con.append(f".{p}({self.pin(self.net(w), mux, p) if mux is not None else self.net(w)})")
		self.stats["osc"] = self.stats.get("osc", 0) + 1
		parv = ", ".join(f'.{k}("{v}")' for k, v in sorted(par.items()))
		self.out.append(f"NX_OSC #({parv}) \\R{site['y']}C{site['x']}_OSC_CORE  ({', '.join(con)});")

	def check_dcc(self):
		"""DCCs with the gate on: the enable is high (a buffer) or live (NX_DCC, emitted when a clock reads it)"""
		self.stats["dcc"] = len(self.dcc_on)

	def run(self):
		self.pad_in = {}
		self.done_comb, self.done_ramw, self.done_ebr, self.done_dsp, self.done_ff, self.done_dcc = set(), set(), set(), set(), set(), set()
		self.pad_out = {}
		self.pads = []
		self.build_pads()
		while self.queue:
			self.emit(self.queue.pop())
		self.check_dcc()
		v = [f"module {self.modname}("]
		v.append(",\n".join(f"\t{d} wire \\{p} " for d, p in self.ports))
		v.append(");")
		v += [f"wire \\{w} ;" for w in sorted(self.wires)]
		v += self.out
		v.append("endmodule")
		if self.stats.get("tristate_pads"):	# every output pad then, as ecp5_wrap.py drives all outputs from these lines once there are any
			v += ["// pad " + json.dumps(r) for r in self.pads]
		self.check_ip()
		return "\n".join(v)


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--db", required=True)
	ap.add_argument("--pdc", required=True)
	ap.add_argument("--prjoxide", required=True)
	ap.add_argument("--work", required=True)
	ap.add_argument("--package", required=True)
	ap.add_argument("-n", default="gate_raw")
	ap.add_argument("--stats")
	ap.add_argument("bit")
	a = ap.parse_args()
	os.makedirs(a.work, exist_ok=True)
	fasm = os.path.join(a.work, "unpack.fasm")
	r = subprocess.run([a.prjoxide, "unpack", a.bit, fasm], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
	if r.returncode != 0:
		print(f"prjoxide unpack failed: {r.stdout.decode(errors='replace')[-200:]}", file=sys.stderr)
		sys.exit(1)
	device = re.search(r'oxide\.device="([^"]+)"', open(fasm).read(2000)).group(1)
	sys.setrecursionlimit(200000)
	try:
		dev = Device(load_db(a.db, device))
		bits = Bits(dev, fasm)
		lram = lram_bus_bytes(a.bit)
		if any(x >> 24 == 0x2E for x in bits.ip) and not lram:
			raise Refuse("large RAM contents in the bitstream, but no large RAM bus write found")
		bits.ip = {k: v for k, v in bits.ip.items() if k >> 24 != 0x2E}
		bits.ip.update(lram)
		d = Decompiler(dev, bits, a.pdc, a.work, a.n, a.package)
		text = d.run()
	except Refuse as e:
		print(str(e), file=sys.stderr)
		sys.exit(1)
	print(text)
	if a.stats:
		json.dump(dict(d.stats, device=device), open(a.stats, "w"))


if __name__ == "__main__":
	main()
