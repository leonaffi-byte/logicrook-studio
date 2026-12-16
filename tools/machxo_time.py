#!/usr/bin/env python3
# machxo_time.py [options] <design.bit>   static timer for a routed MachXO2 / XO3 / XO3D bitstream, the counterpart of tools/ecp5_time.py,
# whose graph walk and report it reuses: worst path and fmax per clock, max delay of every other launch -> capture pair. Reads the
# bitstream (and its text .config for EBR settings), nothing from the place and route. The configured connections come from
# tools/machxo_vlog.py. Delays: Trellis' database/<family>/timing/speed_<n>: cells.json (SLICE, DP8KC, PIO), interconnect.json.
#
# --model (the same database numbers either way):
#   nextpnr (default): the conventions nextpnr-machxo2 builds its chipdb with (facade_import.py), to compare number by number: pip base
#     x 1.1, base and adder truncated to integer ps, 50 ps for pips without a class, zero for "F5" / "FX" / "FCO" source and "FXA" / "FXB" /
#     "FCI" sink wires, the smaller of the rising and falling delay of a cell arc (facade_import.py: min(rising, falling)), LUT arcs of the
#     first LUT for both, carry split per half slice, a zero delay through the RAMW slice. Pip classes that the family's first speed grade does not have count as 50 ps,
#     because facade_import.py numbers classes from that grade only: nextpnr under-estimates such a pip (jq_to_span2hw_w1: 50 instead of 554 ps on speed 6).
#   db: the larger of rising and falling, no margin, no truncation, zero only for the dedicated carry and wide-mux wires.
#
# The clock network counts from the global buffer's output (DCCA, DCMA), as in nextpnr: its delay to a clock pin makes a launch later, a capture later too. A clock that is
# not behind a global buffer is ideal, with a warning. Not timed: the pad delays (PIO), and IOLOGIC, PLL, oscillator, hard cells with no data in the database: their fabric
# pins start and end paths in the async domain.
# Options: --config <design.config> (required with EBR), --speed <grade, 6>, -v, --dump <file>, --json <file>, --mhz, --stats.
import argparse, contextlib, io, json, os, re, resource, sys, time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
_ns = {"__name__": "ecp5_time_lib", "__file__": os.path.join(HERE, "ecp5_time.py")}
exec(compile(open(_ns["__file__"]).read().rsplit("main(sys.argv[1:])", 1)[0], _ns["__file__"], "exec"), _ns)
import machxo_vlog
pytrellis, database, ecp_vlog, pip_classes = _ns["pytrellis"], _ns["database"], _ns["ecp_vlog"], _ns["pip_classes"]
ASYNC, warn, warnings, report, dump, ABCD = _ns["ASYNC"], _ns["warn"], _ns["warnings"], _ns["report"], _ns["dump"], _ns["ABCD"]


def tile_enums(tiles_by_loc):
	"""(x, y) -> {enum: value} of the logic tile there"""
	res = {}
	for loc, tl in tiles_by_loc.items():
		for td in tl:
			if td.tile.info.type == "PLC":
				res[loc] = {e.name: e.value for e in td.cfg.cenums}
	return res


_ns["tile_enums"] = tile_enums


FIRST_GRADE = {"MachXO2": "1", "MachXO3": "5", "MachXO3D": "2"}	# speed_grade_names[family][0] of nextpnr's facade_import.py


class Db:
	def __init__(self, family, grade, model):
		root = os.path.join(database.get_db_root(), family, "timing", f"speed_{grade}")
		if not os.path.isdir(root):
			sys.exit(f"machxo_time.py: no timing data for {family} speed {grade}")
		self.exact = model == "db"
		pick = max if self.exact else min
		num = (lambda v: v) if self.exact else int
		self.paths = defaultdict(dict)
		self.setups = defaultdict(dict)	# cell -> (pin, clock) -> ps
		for cell, entries in json.load(open(os.path.join(root, "cells.json"))).items():
			for e in entries:
				if e["type"] == "IOPath":
					frm = e["from_pin"][1] if isinstance(e["from_pin"], list) else e["from_pin"]
					xf = {"RAD0": "A0", "RAD1": "B0", "RAD2": "C0", "RAD3": "D0"}
					self.paths[cell][xf.get(frm, frm), xf.get(e["to_pin"], e["to_pin"])] = num(pick(e["rising"][2], e["falling"][2]))
				elif e["type"] == "SetupHold" and not isinstance(e["pin"], list):
					# a pin can have several setups (LSR on MachXO2 and XO3: 228, 223 and 564 ps on speed 6): nextpnr takes the first it finds, db the largest
					k, v = (e["pin"], e["clock"][1]), num(e["setup"][2])
					if self.exact:
						self.setups[cell][k] = max(v, self.setups[cell].get(k, v))
					else:
						self.setups[cell].setdefault(k, v)
		self.pips = {}
		for cls, d in json.load(open(os.path.join(root, "interconnect.json"))).items():
			self.pips[cls] = (d["delay"][2], d["fanout"][2]) if self.exact else (int(d["delay"][2] * 1.1), int(d["fanout"][2]))
		if not self.exact:	# facade_import.py numbers the classes from the first speed grade of the family: any other class stays at 50 ps in every grade
			first = FIRST_GRADE[family]
			with open(os.path.join(database.get_db_root(), family, "timing", f"speed_{first}", "interconnect.json")) as f:
				known = set(json.load(f))
			self.pips = {c: v for c, v in self.pips.items() if c in known}
		self.cls_cache = {}

	def pip_class(self, s, d):
		key = (s.name, d.name, d.x - s.x, d.y - s.y)
		c = self.cls_cache.get(key)
		if c is None:
			c = self.cls_cache[key] = self._pip_class(f"R{s.y}C{s.x}_{s.name}", f"R{d.y}C{d.x}_{d.name}", s.name)
		return c

	def _pip_class(self, frm, to, sbase):
		if "PADDI" in frm and "INDD" in to:	# the link machxo_vlog.py adds for a pad reaching the fabric through its unused IO register: not a pip
			return "zero"
		if "FCO" in frm or "FCI" in to or "FXA" in to or "FXB" in to:
			return "zero"
		if re.match(r"(F5[A-D]|FX)", sbase) if self.exact else ("F5" in frm or "FX" in frm):
			return "zero"
		frm = frm.replace("JCLK", "CLK")
		try:
			c = pip_classes.get_pip_class(frm, to)
		except (AssertionError, ValueError):
			c = None
		return c if c in self.pips else "default"

	def pip(self, cls, fanout):
		if cls == "zero":
			return 0
		if cls == "default":
			return 50
		base, adder = self.pips[cls]
		return base + fanout * adder


class Timer(_ns["Timer"]):
	def __init__(self, graph, tiles_by_loc, config, db):
		super().__init__(graph, tiles_by_loc, None, db)
		self.config = config

	def mark_ideal(self):
		todo = [n for (x, y, bel), pins in self.bels.items() if re.fullmatch(r"DC[CM]\d", bel) for pin, n in pins.items() if pin in ("CLKO", "DCMOUT")]
		while todo:
			n = todo.pop()
			if n in self.ideal:
				continue
			self.ideal.add(n)
			todo.extend(d for d in self.fwd(n) if d.pin is None or d.pin_name not in ("CLKO", "DCMOUT"))
		# the delay of the clock network to each pin, from the global buffer: a launch is that much later, a capture too. The routing pips of the network count as any other
		# pip here, as in nextpnr; the wires stay "ideal" for the data paths that do not use them
		self.clk_delay = {}
		roots = [n for (x, y, bel), pins in self.bels.items() if re.fullmatch(r"DC[CM]\d", bel) for pin, n in pins.items() if pin in ("CLKO", "DCMOUT")]
		for root in roots:
			self.clk_delay.setdefault(root, 0)
			todo = [root]
			while todo:
				n = todo.pop()
				for d in self.fwd(n):
					if d not in self.ideal or d in roots:
						continue
					ps = self.db.pip(self.db.pip_class(n, d), self.fanout(n)) if n.pin is None and d.pin is None else 0
					t = self.clk_delay[n] + ps
					if t > self.clk_delay.get(d, -1):
						self.clk_delay[d] = t
						todo.append(d)

	def fanout(self, n):
		"""a route through a clock wire (CLKn, JCLKn): its fixed links into a slice without flip-flops or the cell of a pad tile are no load for nextpnr, which counts the pips of the net"""
		f = self.fan.get(n)
		if f is None:
			f = 0
			through = not self.db.exact and re.fullmatch(r"J?CLK\d", n.name)
			for d in self.fwd(n):
				if d in self.live and d.pin is None:
					if through and not re.match(r"[VH]\d\d", d.name):
						m = re.fullmatch(r"CLK(\d)_SLICE", d.name)
						sl = self.bels.get((n.x, n.y, "SLICE" + ABCD[int(m.group(1))]), {}) if m else {}
						if not any(q in sl and self.loaded(sl[q], self.live) for q in ("Q0", "Q1")):
							continue
					f += 1
			self.fan[n] = f
		return f

	def cd(self, pins, clk_pin):
		"""delay of the clock network to a clock pin of a bel"""
		return self.clk_delay.get(pins.get(clk_pin), 0)

	def describe_clock(self, root):
		if root.pin_name in ("CLKO", "DCMOUT"):
			src = self.bels[root.x, root.y, root.name].get("CLKI" if root.pin_name == "CLKO" else "CLK0")
			up = self.clock_root(src) if src is not None else None
			return f"{root} <- {up}" if up else str(root)
		warn(f"clock {root} is not driven by a global buffer: its routing is not counted (ideal clock)")
		return str(root)

	def add_slice(self, x, y, bel, pins):
		z = ABCD.index(bel[5])
		en = self.enums.get((x, y), {})
		mode = en.get(f"{bel}.MODE", "LOGIC")
		exact = self.db.exact
		add = lambda a, b, ps, kind="logic": a in pins and b in pins and self.cell[pins[a]].append((pins[b], ps, kind))
		sl = self.db.paths["SLICE"]
		if mode == "CCU2":
			f1, fco = sl["FCI", "F1"], sl["FCI", "FCO"]
			add("FCI", "F0", sl["FCI", "F0"], "carry")
			add("FCI", "F1", f1, "carry")
			add("FCI", "FCO", fco, "carry")
			for p in ABCD:
				add(p + "0", "F0", sl[p + "0", "F0"])
				add(p + "1", "F1", sl[p + "1", "F1"])
				add(p + "0", "FCO", sl[p + "0", "FCO"], "carry")
				add(p + "1", "FCO", sl[p + "1", "FCO"], "carry")
				add(p + "0", "F1", sl[p + "0", "FCO"] + f1 - fco, "carry")
		elif mode == "RAMW":
			for a, b in (("A0", "WADO0"), ("A1", "WDO0"), ("B0", "WADO1"), ("B1", "WDO1"), ("C0", "WADO2"), ("C1", "WDO2"), ("D0", "WADO3"), ("D1", "WDO3")):
				add(a, b, 0)
		else:	# LOGIC or DPRAM
			for p in ABCD:
				add(p + "0", "F0", sl[p + "0", "F0"])
				add(p + "1", "F1", sl[p + "1", "F1"] if exact else sl[p + "0", "F0"])
				add(p + "0", "OFX0", sl[p + "0", "OFX0"])
				add(p + "1", "OFX0", sl[p + "1", "OFX0"] if exact else sl[p + "0", "OFX0"])
			add("M0", "OFX0", sl["M0", "OFX0"])
			add("M1", "OFX1", sl.get(("M1", "OFX1"), sl["M0", "OFX0"]) if exact else sl["M0", "OFX0"])
			add("FXA", "OFX1", sl["FXA", "OFX1"])
			add("FXB", "OFX1", sl["FXB", "OFX1"])
		clkinv = en.get(f"CLK{z}.CLKMUX", "CLK") in ("INV", "1")
		used = False
		su = self.db.setups["SLICE"]
		for i in "01":
			q = pins.get("Q" + i)
			if q is None or not self.loaded(q, self.live):
				continue
			self.ffs += 1
			used = True
			dom = self.domain(x, y, bel, "CLK", clkinv)
			if dom is None:
				warn(f"flip-flop R{y}C{x}_{bel}.Q{i} has no clock: not timed")
				continue
			self.starts.append((q, dom, (sl["CLK", "Q" + i] if exact else sl["CLK", "Q0"]) + self.cd(pins, "CLK")))
			d = "DI" + i if en.get(f"{bel}.REG{i}.SD", "1") != "0" else "M" + i
			if d in pins:
				self.ends[pins[d]] = (dom, (su[d, "CLK"] if exact else su[d[:-1] + "0", "CLK"]) - self.cd(pins, "CLK"))
		if used:
			dom = self.domain(x, y, bel, "CLK", clkinv)
			if dom:
				for p in ("CE", "LSR"):
					if p in pins:
						self.ends[pins[p]] = (dom, su[p, "CLK"] - self.cd(pins, "CLK"))
		if mode == "DPRAM":
			dom = self.domain(x, y, bel, "WCK", en.get("CLK2.CLKMUX", "CLK") in ("INV", "1"))
			if dom is None:
				warn(f"distributed RAM R{y}C{x}_{bel} has no write clock: not timed")
				return
			for p in ("WD0", "WD1", "WAD0", "WAD1", "WAD2", "WAD3", "WRE"):
				if p in pins:
					self.ends[pins[p]] = (dom, (su.get((p, "WCK"), su.get(("WD0", "WCK"), 0)) if exact or p != "WD1" else su["WD0", "WCK"]) - self.cd(pins, "WCK"))

	def add_ebr(self, x, y, bel, pins):
		cfg = machxo_vlog.ebr_group(self.config, y, x) if self.config else None
		if cfg is None:
			if any(p.startswith("DO") and self.loaded_any(n) for p, n in pins.items()):
				sys.exit(f"machxo_time.py: EBR at R{y}C{x} in use: its settings cannot be read from a .bit, give --config <design.config>")
			return
		g = lambda n, dflt: cfg.get("EBR." + n, dflt)
		if g("MODE", "NONE") == "FIFO8KB":
			warn(f"FIFO8KB at R{y}C{x}: no timing data for this mode, its pins start and end paths in the async domain")
			self.add_async(pins)
			return
		table = f"DP8KC:REGMODE_A={g('REGMODE_A', 'NOREG')},REGMODE_B={g('REGMODE_B', 'NOREG')}"
		pdp = g("MODE", "") == "PDPW8KC"
		doms = {s: self.domain(x, y, bel, "CLK" + s, g(f"CLK{s}MUX", "CLK" + s) == "INV") for s in "AB"}
		for pin, n in pins.items():
			if pin in ("CLKA", "CLKB", "AE", "AF", "EF", "FF"):
				continue
			half = pin.rstrip("0123456789")[-1]
			output = pin.startswith("DO")
			s = half
			if pdp:
				s = "B" if output or pin in ("OCEB", "CEB") or re.fullmatch(r"ADB([5-9]|1[0-2])", pin) else "A"
			dom = doms[s]
			if dom is None:
				continue
			if output:
				self.starts.append((n, dom, self.db.paths[table]["CLK" + half, pin] + self.cd(pins, "CLK" + (s if self.db.exact else half))))
			elif (pin, "CLK" + half) in self.db.setups[table]:
				self.ends[n] = (dom, self.db.setups[table][pin, "CLK" + half] - self.cd(pins, "CLK" + (s if self.db.exact else half)))

	def add_async(self, pins):
		for pin, n in pins.items():
			if n in self.g.edges_rev and not self.g.edges_fwd.get(n):
				self.ends[n] = ((ASYNC, ""), 0)
			elif self.loaded_any(n):
				self.starts.append((n, (ASYNC, ""), 0))

	def build(self):
		self.compute_live()
		self.mark_ideal()
		for (x, y, bel), pins in sorted(self.bels.items(), key=lambda kv: kv[0]):
			if re.fullmatch(r"SLICE[A-D]", bel):
				if any(n in self.live for n in pins.values()):
					self.add_slice(x, y, bel, pins)
			elif bel == "EBR":
				if any(self.in_use(n) for n in pins.values()):
					self.add_ebr(x, y, bel, pins)
			elif re.fullmatch(r"PIO[A-D]", bel):
				if "O" in pins and self.loaded_any(pins["O"]):
					self.starts.append((pins["O"], (ASYNC, ""), 0))
				for p in ("I", "T"):
					if p in pins and pins[p] in self.g.edges_rev:
						self.ends[pins[p]] = ((ASYNC, ""), 0)
			elif re.fullmatch(r"DCC\d", bel):
				if "CLKI" in pins and "CLKO" in pins:
					self.cell[pins["CLKI"]].append((pins["CLKO"], 0, "logic"))
			elif re.fullmatch(r"DCM\d", bel):
				for p in ("CLK0", "CLK1"):
					if p in pins and "DCMOUT" in pins:
						self.cell[pins[p]].append((pins["DCMOUT"], 0, "logic"))
			elif re.search(r"IOLOGIC[A-D]$", bel):
				if machxo_vlog.iol_settings(y, x, bel[-1]) is not None:	# otherwise a route to a pad only passes its pins
					warn(f"{bel} at R{y}C{x}: IO register, no timing data: its fabric pins start and end paths in the async domain")
					self.add_async({p: n for p, n in pins.items() if p not in ("PADDI", "IOLDO", "IOLTO", "CLK", "ECLK", "INDD", "DI")})
			elif re.fullmatch(r"(GSR|SEDFA|JTAGF|PCNTR|START|TSALL|[TB]DQSDLL)", bel):
				self.add_async(pins)


def main(argv):
	ap = argparse.ArgumentParser(description="static timer for a routed MachXO2 / XO3 / XO3D bitstream")
	ap.add_argument("bit")
	ap.add_argument("--config", help="text configuration of the bitstream, for EBR settings")
	ap.add_argument("--speed", default="6")
	ap.add_argument("--model", choices=("nextpnr", "db"), default="nextpnr")
	ap.add_argument("-v", action="store_true")
	ap.add_argument("--dump")
	ap.add_argument("--json")
	ap.add_argument("--mhz", action="store_true")
	ap.add_argument("--stats", action="store_true")
	args = ap.parse_args(argv)
	t0 = time.time()
	pytrellis.load_database(database.get_db_root())
	so = os.dup(1)
	os.dup2(2, 1)
	chip = pytrellis.Bitstream.read_bit(args.bit).deserialise_chip()
	os.dup2(so, 1)
	os.close(so)
	rgraph = chip.get_routing_graph()
	tiles_by_loc = ecp_vlog.make_tiles_by_loc(chip)
	cfg = machxo_vlog.read_config(args.config)[0] if args.config else None
	machxo_vlog.captured["tiles"] = cfg or {}
	graph = machxo_vlog.gen_config_graph(chip, rgraph, tiles_by_loc)
	db = Db(chip.info.family, args.speed, args.model)
	for tl in tiles_by_loc.values():
		for td in tl:
			for e in td.cfg.cenums:
				if re.fullmatch(r"(OSC[HJ]\.MODE|EHXPLL\w*)", e.name):
					warn(f"{e.name} = {e.value} in {td.tile.info.name}: not timed")
	tm = Timer(graph, tiles_by_loc, cfg, db)
	tm.build()
	tm.walk()
	if args.mhz:
		with open(os.devnull, "w") as null:
			res = report(tm, args, null)
		print(res["worst_mhz"] if res["worst_mhz"] else "NA")
	else:
		text = io.StringIO()
		res = report(tm, args, text)	# the shared report's words: here the clock network is counted, its delay is in clk-to-q and setup
		print(text.getvalue().replace("ideal clock network", "clock network counted"), end="")
	if args.dump:
		dump(tm, args)
	res.update(model=args.model, speed=args.speed, flip_flops=tm.ffs, nodes=len(tm.nodes), warnings=warnings, pips=dict(tm.pip_stats),
		endpoints={str(n): {"capture": _ns["edge_name"](c), "setup": su, "arrival": {_ns["edge_name"](l): a[0] for l, a in tm.arr.get(n, {}).items()}}
			for n, (c, su) in tm.ends.items()})
	if args.json:
		with open(args.json, "w") as f:
			json.dump(res, f, indent=1)
	if args.stats:
		print(f"{time.time() - t0:.1f} s, peak {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024} MB; {len(tm.nodes)} nodes, {tm.ffs} flip-flops, {len(tm.ends)} endpoints; pips {dict(tm.pip_stats)}", file=sys.stderr)


main(sys.argv[1:])
