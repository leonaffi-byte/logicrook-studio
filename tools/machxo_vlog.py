#!/usr/bin/env python3
# machxo_vlog.py --config <design.config> --hard <hard.v> [--names names.json] [--package P --lpf F] [-n name] <design.bit>   bitstream ->
# Verilog for MachXO2 / MachXO3 / MachXO3D, the counterpart of tools/ecp_vlog_run.py. Project Trellis ships ecp_vlog
# for ECP5 only, but its routing graph, zero-bit arcs and Verilog printer work on any Trellis family (globals here are
# resolved by the routing graph itself): this script reuses them and supplies what differs on these parts.
# - Slices: tile type PLC; the clock and reset settings live in CLKn / LSRn (n = slice), not in the SLICE enums. They are
#   passed to MACHXO_SLICE (tools/machxo_slice_sim.v), which also knows what an unrouted input reads.
# - Block RAM: Trellis cannot decode EBR settings from a bitstream (their bits span the tiles of a group), so settings
#   and contents come from the text configuration (scripts/check_machxo.sh proves it packs to exactly this bitstream):
#   defparams in <hard.v>, contents in <hard.v dir>/<instance>.mem (1024 9-bit words), for tools/machxo_ebr_sim.v.
# - Modelled from the configuration too: oscillator, PLL (group settings), global reset, clock mux, IO registers, DDR and gearing (x2, x4,
#   7:1) in the modes of tools/machxo_slice_sim.v, edge clocks (ECLKSYNCA, CLKDIVC, ECLKBRIDGECS; lib/machxo/prims_sim.v). "// padmux <port> <data> <enable>" lines tell scripts/machxo_wrap.py which pin drives a pad.
# - EFB / EFBB: in use when the configuration holds its register image (".efb_init", tools/machxo_efb.py decodes it into the instance's
#   parameters) or a routed net reaches one of its inputs; the pins fed from dedicated pads (primary I2C, SPI) only with that block on.
# - Anything else that is configured (FIFO, DQS, delay cells ...) has no model: the script exits non-zero
#   rather than leave a block out, and so does a net with two drivers. The check then fails, never passes silently.
# Env: TRELLIS (prjtrellis checkout, default /root/lattice/prjtrellis), PYTRELLIS (default /opt/lattice-oss/lib/trellis).
import contextlib, io, json, os, re, sys
T = os.environ.get("TRELLIS", "/root/lattice/prjtrellis")
for p in (os.environ.get("PYTRELLIS", "/opt/lattice-oss/lib/trellis"), T + "/util/common", T + "/timing/util", T + "/tools"):
	sys.path.insert(0, p)
import pytrellis
_grg = pytrellis.Chip.get_routing_graph
pytrellis.Chip.get_routing_graph = lambda self, lutperm=False, split=False: _grg(self, lutperm, split)
import ecp_vlog
# pads the LPF does not name (a dedicated pad the design reaches only through a hard cell, the SPI master's chip select 0 on its pin)
# are named by the package pin, "40": escaped like the named ones, as an identifier cannot start with a digit
_parse_lpf = ecp_vlog.parse_lpf


class _AllPins(dict):
	def __contains__(self, k):
		return True

	def __missing__(self, k):
		return k


ecp_vlog.parse_lpf = lambda p: _AllPins(_parse_lpf(p))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import machxo_efb

EBR_IN = ([f"DI{p}{i}" for p in "AB" for i in range(9)] + [f"AD{p}{i}" for p in "AB" for i in range(13)] +
	[f"{s}{p}" for p in "AB" for s in ("CE", "OCE", "CLK", "WE", "RST")] + [f"CS{p}{i}" for p in "AB" for i in range(3)])
EBR_OUT = [f"DO{p}{i}" for p in "AB" for i in range(9)] + ["AE", "AF", "EF", "FF"]
captured = {"insts": {}}


def read_efb(path):
	"""the EFB register image of a text configuration: {first register: bytes}"""
	img, cur = {}, None
	for line in open(path):
		line = line.strip()
		if line.startswith(".efb_init "):
			cur = img.setdefault(int(line.split()[1], 16), [])
		elif line.startswith("."):
			cur = None
		elif cur is not None and line:
			cur += [int(w, 16) for w in line.split()]
	return img


EFB_IN, EFB_OUT, EFB_TAMPER_IN, EFB_TAMPER_OUT = machxo_efb.EFB_IN, machxo_efb.EFB_OUT, machxo_efb.EFB_TAMPER_IN, machxo_efb.EFB_TAMPER_OUT


def efb_pin_kept(pin):
	"""an EFB pin is part of the netlist: the EFB in use, and the pins on dedicated pads only with their block on (a pad used otherwise
	reaches them too); UFMSN (the SN pad) and the PLL data bus (shared with the PLLs) never"""
	if not captured.get("efb_used") or pin is None:
		return False
	img = captured.get("efb", {})
	if pin.startswith("I2C1"):
		return 0x40 in img
	if pin.startswith("SPI") and pin != "SPISCSN":
		return 0x54 in img
	return pin != "UFMSN" and not pin.startswith("PLL")	# the PLL port: shared with the PLLs, not modelled


class XoEfb(ecp_vlog.Module):
	input_pins = EFB_IN
	output_pins = EFB_OUT
	print_definition = classmethod(lambda cls: None)	# lib/machxo/prims_sim.v

	def print_instance(self, instname):
		cell = "EFBB" if self.module_name.endswith("EFBB") else "EFB"
		if cell == "EFBB":
			self.input_pins, self.output_pins = EFB_IN + EFB_TAMPER_IN, EFB_OUT + EFB_TAMPER_OUT
		par = machxo_efb.decode(captured.get("efb", {}))
		print(f"{cell} #(" + ", ".join(f".{k}({v})" for k, v in sorted(par.items())) + f") {instname} (")
		self._print_pins()
		print(");\n")


def read_config(path):
	"""tiles: tile or group name -> {setting: value}; bram: WID -> words"""
	tiles, bram, cur, words = {}, {}, None, None
	for line in open(path):
		line = line.strip()
		if line.startswith((".tile ", ".tile_group ")):	# a group (EBR, PLL): named by its first tile
			cur = tiles.setdefault(line.split()[1], {}); words = None
		elif line.startswith(".bram_init "):
			words = bram.setdefault(int(line.split()[1]), []); cur = None
		elif line.startswith("."):
			cur = words = None
		elif words is not None and line:
			words += [int(w, 16) for w in line.split()]
		elif cur is not None and line.startswith(("enum: ", "word: ")):
			_, name, value = line.split(None, 2)
			cur[name] = value
	return tiles, bram


class XoSlice(ecp_vlog.Module):
	input_pins = ecp_vlog.SliceModule.input_pins
	output_pins = ecp_vlog.SliceModule.output_pins
	print_definition = classmethod(lambda cls: None)	# tools/machxo_slice_sim.v

	def print_instance(self, instname):
		z = "ABCD".index(self.module_name[-1])
		rename = {"K0.INIT": "LUT0_INITVAL", "K1.INIT": "LUT1_INITVAL"}
		par = {}
		for e in self.tiledata.cfg.cenums:
			bel, name = e.name.split(".", 1)
			if bel == self.module_name:
				par[name.replace(".", "_")] = f'"{e.value}"'
			elif bel == f"CLK{z}" and name == "CLKMUX" or bel == f"LSR{z}":
				par[name] = f'"{e.value}"'
			elif bel == "CLK2" and name == "CLKMUX":	# the write clock of the DPRAM slices A, B
				par["WCKMUX"] = f'"{e.value}"'
			elif bel == "SLICEA" and name == "WREMUX" and z < 2:	# their write enable
				par["WREMUX"] = f'"{e.value}"'
		for w in self.tiledata.cfg.cwords:
			bel, name = w.name.split(".", 1)
			if bel == self.module_name:
				par[rename.get(name, name.replace(".", "_"))] = f"{len(w.value)}'b" + "".join(str(int(c)) for c in w.value)[::-1]
		print("MACHXO_SLICE #(" + ",\n".join(f"  .{k}({v})" for k, v in sorted(par.items())) + f") {instname} (")
		self._print_pins()
		print(");\n")


class XoEbr(ecp_vlog.Module):
	input_pins = EBR_IN
	output_pins = EBR_OUT
	print_definition = classmethod(lambda cls: None)	# tools/machxo_ebr_sim.v

	def print_instance(self, instname):	# no parameters on the instance: they come from --config as defparams
		buf = io.StringIO()
		with contextlib.redirect_stdout(buf):
			self._print_pins()
		captured["insts"][instname] = any(f".{p}(" in buf.getvalue() for p in EBR_OUT)	# drives something?
		print(f"MACHXO_EBR {instname} (\n{buf.getvalue()});\n")


class XoIologic(ecp_vlog.Module):
	input_pins = ["PADDI", "DI", "OPOS", "ONEG", "TS", "CLK", "LSR", "CE", "ECLK", "SLIP"] + [f"TDX{i}" for i in range(8)]
	output_pins = ["IN", "IP", "INDD", "IOLDO", "IOLTO"] + [f"RXD{i}" for i in range(4)] + [f"RXDA{i}" for i in range(8)]
	print_definition = classmethod(lambda cls: None)	# tools/machxo_slice_sim.v

	def print_instance(self, instname):
		m = re.fullmatch(r"R(\d+)C(\d+)_(?:TS?|BS?|R)?IOLOGIC([A-D])", instname)
		par = iol_settings(int(m.group(1)), int(m.group(2)), m.group(3))
		print("MACHXO_IOLOGIC #(" + ",\n".join(f'  .{k}("{v}")' for k, v in sorted(par.items())) + f") {instname} (")
		self._print_pins()
		print(");\n")


class XoOsc(ecp_vlog.Module):
	input_pins = ["STDBY"]
	output_pins = ["OSC"]
	print_definition = classmethod(lambda cls: None)	# lib/machxo/prims_sim.v

	def print_instance(self, instname):
		print(f'{self.module_name} #(.NOM_FREQ("{find_setting(self.module_name + ".NOM_FREQ", "2.08")}")) {instname} (')
		self._print_pins()
		print(");\n")


class XoGsr(ecp_vlog.Module):
	input_pins = ["GSR", "CLK"]
	output_pins = []
	print_definition = classmethod(lambda cls: None)

	def print_instance(self, instname):
		print(f'MACHXO_GSR #(.GSRMODE("{find_setting("GSR.GSRMODE", "ACTIVE_LOW")}"), .SYNCMODE("{find_setting("GSR.SYNCMODE", "ASYNC")}")) {instname} (')
		self._print_pins()
		print(");\n")


class XoEdge(ecp_vlog.Module):
	"""the edge clocks: ECLKSYNCA (bels [TB]ECLKSYNC<i>), CLKDIVC ([TB]CLKDIV<i>), ECLKBRIDGECS (ECLKBRIDGECS<i>); lib/machxo/prims_sim.v"""
	PINS = {"ECLKSYNCA": (["ECLKI", "STOP"], ["ECLKO"]), "CLKDIVC": (["CLKI", "RST", "ALIGNWD"], ["CDIV1", "CDIVX"]),
		"ECLKBRIDGECS": (["CLK0", "CLK1", "SEL"], ["ECSOUT"]), "PLLREFCS": (["CLK0", "CLK1", "SEL"], ["PLLCSOUT"])}
	print_definition = classmethod(lambda cls: None)

	def __init__(self, name, tiledata, extra):
		super().__init__(name, tiledata, extra)
		self.cell = "CLKDIVC" if "CLKDIV" in name else "ECLKSYNCA" if "ECLKSYNC" in name else "PLLREFCS" if "PLLREFCS" in name else "ECLKBRIDGECS"
		self.input_pins, self.output_pins = self.PINS[self.cell]

	def print_instance(self, instname):
		par = f' #(.DIV("{find_setting(self.module_name + ".DIV", "2.0")}"), .GSR("{find_setting(self.module_name + ".GSR", "ENABLED")}"))' if self.cell == "CLKDIVC" else ""
		print(f"{self.cell}{par} {instname} (")
		self._print_pins()
		print(");\n")


class XoDll(ecp_vlog.Module):
	"""DQSDLLC (bels [TB]DQSDLL) and DLLDELC ([TBLR]DLLDEL<i>); lib/machxo/prims_sim.v. A DLLDELC's CLKI and DQSDEL are hardwired (a dedicated
	clock pad, the DQSDLL of its side): gen_config_graph adds those connections"""
	print_definition = classmethod(lambda cls: None)

	def __init__(self, name, tiledata, extra):
		super().__init__(name, tiledata, extra)
		self.cell = "DQSDLLC" if "DQSDLL" in name else "DLLDELC"
		if self.cell == "DQSDLLC":
			self.input_pins, self.output_pins = ["CLK", "RST", "UDDCNTLN", "FREEZE"], ["LOCK", "DQSDEL"]
		else:
			self.input_pins, self.output_pins = ["CLKI", "DQSDEL"], ["CLKO"]

	def print_instance(self, instname):
		par = ""
		if self.cell == "DQSDLLC":
			n = self.module_name
			par = (f' #(.DEL_ADJ("{find_setting(n + ".DEL_ADJ", "PLUS")}"), .DEL_VAL({int(find_setting(n + ".DEL_VAL", "0"), 2)}), '
				f'.LOCK_SENSITIVITY("{find_setting(n + ".LOCK_SENSITIVITY", "LOW")}"), .FORCE_MAX_DELAY("{find_setting(n + ".FORCE_MAX_DELAY", "NO")}"), '
				f'.GSR("{find_setting(n + ".GSR", "ENABLED")}"))')
		print(f"{self.cell}{par} {instname} (")
		self._print_pins()
		print(");\n")


def dlldel_used(bel):
	"""a DLLDELC in use: the vendor flow and nextpnr (patch 0015) write DEL_ADJ MINUS for every one, an unused one has the default"""
	return find_setting(bel + ".DEL_ADJ", "PLUS") == "MINUS"


def dlldel_pad_function(chip, bel):
	"""the PCLK pad function hardwired to a DLLDELC's CLKI (vendor-flow probes, 7 dies): PCLKT0_<i> top, PCLKT2_<i> bottom, PCLKT1_0
	right, the left banks' pads in bank and index order"""
	side, k = bel[0], int(bel[-1])
	pclk_pad(chip, "G_JPCLKT00")	# fills the cache (_pclk) the caller reads
	if side in "TBR":
		return f"PCLKT{dict(T=0, R=1, B=2)[side]}_{k}"
	left = sorted(f for f in _pclk if int(f[5]) >= 3)
	return left[k] if k < len(left) else None


class XoDcm(ecp_vlog.Module):
	input_pins = ["CLK0", "CLK1", "SEL"]
	output_pins = ["DCMOUT"]
	print_definition = classmethod(lambda cls: None)

	def print_instance(self, instname):
		print(f"DCMA {instname} (")
		self._print_pins()
		print(");\n")


PLL_IN = ["CLKI", "CLKFB", "PHASESEL1", "PHASESEL0", "PHASEDIR", "PHASESTEP", "LOADREG", "STDBY", "PLLWAKESYNC", "RST", "RESETM", "RESETC", "RESETD",
	"ENCLKOP", "ENCLKOS", "ENCLKOS2", "ENCLKOS3", "PLLCLK", "PLLRST", "PLLSTB", "PLLWE"] + [f"PLLDATI{i}" for i in range(8)] + [f"PLLADDR{i}" for i in range(5)]
PLL_OUT = ["CLKOP", "CLKOS", "CLKOS2", "CLKOS3", "LOCK", "INTLOCK", "PLLACK", "DPHSRC", "CLKINTFB"]	# PLLDATO: shared with the other PLL and the EFB, Wishbone is refused


class XoPll(ecp_vlog.Module):
	input_pins = PLL_IN
	output_pins = PLL_OUT
	print_definition = classmethod(lambda cls: None)

	def print_instance(self, instname):
		cfg = pll_group(self.module_name)
		par = {}
		for o in ("CLKI", "CLKFB", "CLKOP", "CLKOS", "CLKOS2", "CLKOS3"):
			par[o + "_DIV"] = int(cfg.get(o + "_DIV", "0"), 2) + 1
		for o in ("CLKOP", "CLKOS", "CLKOS2", "CLKOS3"):
			par[o + "_CPHASE"] = int(cfg.get(o + "_CPHASE", "0"), 2)
			par[o + "_FPHASE"] = int(cfg.get(o + "_FPHASE", "0"), 2)
			par[o + "_ENABLE"] = f'"{cfg.get(o + "_ENABLE", "DISABLED")}"'	# the database default, not written out by the unpacker
		for s in ("FEEDBK_PATH", "FRACN_ENABLE", "DPHASE_SOURCE", "PLL_USE_WB"):
			par[s] = f'"{cfg.get(s, "DISABLED")}"'
		print("EHXPLLJ #(" + ", ".join(f".{k}({v})" for k, v in sorted(par.items())) + f") {instname} (")
		self._print_pins()
		print(");\n")


def find_setting(name, dflt):
	for cfg in captured["tiles"].values():
		if name in cfg:
			return cfg[name]
	return dflt


def is_set(name):
	v = find_setting(name, "NONE")
	return v not in ("NONE", "_NONE_")


def pll_group(bel):
	for name, cfg in captured["tiles"].items():
		if ("GPLL_L0" if bel == "LPLL" else "GPLL_R0") in name and cfg.get("MODE") == "EHXPLLJ":
			return cfg
	return None


_efb_pads = {}
def efb_pads():
	"""(row, col, letter) of the dedicated pads of the EFB blocks in use: the primary I2C's SCL and SDA, the SPI's MCLK, SO and SI, in
	master mode CSSPIN (chip select 0). The vendor flow writes no IO type there (the EFB's buffer), nor does nextpnr (0018)"""
	if "pads" not in _efb_pads:
		_efb_pads["pads"] = set()
		img = captured.get("efb", {})
		want = set()
		if captured.get("efb_used"):
			if 0x40 in img:
				want |= {"SCL", "SDA"}
			if 0x54 in img:
				want |= {"MCLK", "SO", "SI"}
				if len(img[0x54]) > 2 and img[0x54][2] & 0x80:
					want.add("CSSPIN")
		if want:
			import database
			chip = captured["chip"]
			with open(os.path.join(database.get_db_subdir(chip.info.family, chip.info.name), "iodb.json")) as f:
				for m in json.load(f).get("pio_metadata", []):
					if want & set(m.get("function", "").split("/")):
						_efb_pads["pads"].add((m["row"], m["col"], m["pio"]))
	return _efb_pads["pads"]


_used_pios = set()
def used_pios():
	"""(row, col, letter) of every pad with an IO type in the configuration, and the EFB's dedicated pads in use"""
	if not _used_pios:
		for name, cfg in captured["tiles"].items():
			for l in "ABCD":
				if cfg.get(f"PIO{l}.BASE_TYPE", "NONE") not in ("NONE", "_NONE_"):
					rc = captured["chip"].tiles[name].info.get_row_col()
					_used_pios.add((rc.first, rc.second, l))
		_used_pios.update(efb_pads())
		_used_pios.add(None)	# computed (a design without pads)
	return _used_pios


def pio_base_type(row, col, letter):
	for name, cfg in captured["tiles"].items():
		if f"PIO{letter}.BASE_TYPE" in cfg and name in captured["chip"].tiles:
			rc = captured["chip"].tiles[name].info.get_row_col()
			if (rc.first, rc.second) == (row, col):
				return cfg[f"PIO{letter}.BASE_TYPE"]
	return ""


def iol_settings(row, col, letter):
	"""the settings of an IOLOGIC in use, as parameters of MACHXO_IOLOGIC, or None; on the IOLOGIC's tile. Bits with a default are written by
	nextpnr, so this reads the text configuration rather than what decodes from the bits"""
	for name, cfg in captured["tiles"].items():
		for d in ("IDDR4", "ODDR4"):	# a decoded configuration: these two modes have no MODE bits of their own, only LVDS71
			if cfg.get(f"IOLOGIC{letter}.{d}.LVDS71", "NONE") != "NONE" and f"IOLOGIC{letter}.MODE" not in cfg:
				cfg[f"IOLOGIC{letter}.MODE"] = d
		if f"IOLOGIC{letter}.MODE" in cfg:
			rc = captured["chip"].tiles[name].info.get_row_col()
			if (rc.first, rc.second) == (row, col):
				return {k.split(".", 1)[1].replace(".", "_"): v for k, v in cfg.items() if k.startswith(f"IOLOGIC{letter}.") and "DELAY" not in k}
	return None


class XoDcc(ecp_vlog.Module):
	input_pins = ["CLKI", "CE"]
	output_pins = ["CLKO"]
	print_definition = classmethod(lambda cls: None)	# tools/machxo_slice_sim.v

	def print_instance(self, instname):
		print(f"MACHXO_DCC {instname} (")
		self._print_pins()
		print(");" + chr(10))


_pclk = {}
def pclk_pad(chip, src):
	"""(row, col, pio) of the pad with function PCLKT<b>_<i> for source G_JPCLKT<b><i>, None if the die has no such pad (iodb)"""
	if not _pclk:
		import database
		with open(os.path.join(database.get_db_subdir(chip.info.family, chip.info.name), "iodb.json")) as f:
			for m in json.load(f).get("pio_metadata", []):
				for fn in m.get("function", "").split("/"):
					if re.fullmatch(r"PCLKT\d_\d", fn):
						_pclk[fn] = (m["row"], m["col"], m["pio"])
	return _pclk.get(f"PCLKT{src[-2]}_{src[-1]}")


def gen_config_graph(chip, rgraph, tiles_by_loc):
	"""ecp_vlog's graph, with what differs on these parts: (a) one bit connects the spine wires of 4 globals to their branch
	wires in a tile and Trellis decodes it to 4 arcs, but only the globals of this column exist in the routing graph; the
	others are dropped, any other unknown arc stops the decompilation. (b) a mux and the wire it drives can be in different
	tiles (W1_JDIA), so zero-bit arcs are looked up by routing id, not by name. KEEP and BOUNCE sources are the state of
	an unused wire, not a connection."""
	captured["chip"] = chip
	captured["rgraph"] = rgraph
	Node, Ident = ecp_vlog.Node, ecp_vlog.Ident
	def wnode(r):
		return Node(x=r.loc.x, y=r.loc.y, id=Ident.from_id(rgraph, r.id))
	def bnode(pos):
		return Node(x=pos[0].loc.x, y=pos[0].loc.y, id=Ident.from_id(rgraph, pos[0].id), pin=Ident.from_id(rgraph, pos[1]))
	zero_of_type = {}
	zero = {}	# wire node -> source nodes of its zero-bit arcs
	config = ecp_vlog.ConnectionGraph()
	# (c) a global's mux can have its bits in two tiles (G_VPRXCLKI0 in CENTER7 and CENTER8): decoded tile by tile, each half names
	# another source, as several share one half. The source is the one whose bits match in every tile, as the vendor flow sets them
	# for each clock pad (internal cross-check)
	parts = {}	# global sink -> [(loc, tile data, mux data)]
	global_muxes = {}	# mux definitions are shared, the tile's CRAM is not
	for loc, datas in tiles_by_loc.items():
		for td in datas:
			ty = td.tile.info.type
			if ty not in global_muxes:
				db = pytrellis.get_tile_bitdata(pytrellis.TileLocator(chip.info.family, chip.info.name, ty))
				global_muxes[ty] = [(sink, db.get_mux_data_for_sink(sink)) for sink in db.get_sinks() if sink.startswith("G_")]
			for sink, mux in global_muxes[ty]:
				parts.setdefault(sink, []).append((loc, td, mux))
	joint = {}	# sink -> (source, [locs])
	for sink, ps in parts.items():
		if len(ps) < 2 or len({td.tile.info.type for _, td, _ in ps}) != len(ps):	# copies of one tile type are separate muxes
			continue
		def match(td, md, src):
			if src not in md.arcs:	# a source missing from one half sets no bits there (G_JLPLLCLK0 into G_VPRXCLKI0: CENTER8 only)
				return not any(td.tile.cram.bit(b.frame, b.bit) for a in md.arcs.values() for b in a.bits.bits)
			need = {(b.frame, b.bit): not b.inv for b in md.arcs[src].bits.bits}
			return all(td.tile.cram.bit(f, b) == need.get((f, b), False) for f, b in {(b.frame, b.bit) for a in md.arcs.values() for b in a.bits.bits})
		if not any(td.tile.cram.bit(b.frame, b.bit) for _, td, md in ps for a in md.arcs.values() for b in a.bits.bits):
			continue
		srcs = [s for s in sorted({s for _, _, md in ps for s in md.arcs}) if all(match(td, md, s) for _, td, md in ps)]
		if len(srcs) > 1:	# a dedicated clock pad's source on a bank this die does not have shares the bits
			srcs = [s for s in srcs if not re.fullmatch(r"G_JPCLKT\d\d", s) or pclk_pad(chip, s)]
		if len(srcs) != 1:
			sys.exit(f"machxo_vlog.py: the mux of {sink} across {len(ps)} tiles matches {len(srcs)} sources: {srcs[:4]}")
		joint[sink] = (srcs[0], [l for l, _, _ in ps])
	for sink, (src, locs) in joint.items():
		k = rgraph.ident(f"{src}->{sink}")
		ra = next((rgraph.tiles[pytrellis.Location(l[0], l[1])].arcs[k] for l in locs if k in rgraph.tiles[pytrellis.Location(l[0], l[1])].arcs), None)
		if ra is not None:
			config.add_edge(wnode(ra.source), wnode(ra.sink))
			continue
		# a dedicated clock pad (PCLKT<b>_<i>, source G_JPCLKT<b><i>) into a primary clock, the path the vendor flow takes for a clock pin:
		# not in Trellis' routing graph (so nextpnr does not have it either); the source is the pad's input
		pad = pclk_pad(chip, src) if re.fullmatch(r"G_JPCLKT\d\d", src) else None
		dst = next((wnode(a.sink) for l in locs for a in rgraph.tiles[pytrellis.Location(l[0], l[1])].arcs.values() if rgraph.to_str(a.sink.id) == sink), None)
		if pad is None or dst is None:
			sys.exit(f"machxo_vlog.py: arc {src} -> {sink} not in the routing graph")
		config.add_edge(Node(x=pad[1], y=pad[0], id=Ident.from_label(rgraph, f"JPADDI{pad[2]}_PIO")), dst)
	def used_cell_path(ra):
		"""the fixed arc from an edge clock cell's input to its output: the path while the cell is unset, no connection when it is in use"""
		try:
			w = rgraph.tiles[ra.sink.loc].wires[ra.sink.id]
		except KeyError:
			return False
		for b in w.belsUphill:
			n = rgraph.to_str(b[0].id)
			if re.fullmatch(r"[TB]ECLKSYNC\d|ECLKBRIDGECS\d", n) and is_set(n + ".MODE"):
				return True
			if re.fullmatch(r"[LR]PLLREFCS", n) and (ra.sink.loc.x, ra.sink.loc.y) in captured["refcs"]:
				return True
		return False
	for loc, datas in tiles_by_loc.items():
		rtile = rgraph.tiles[pytrellis.Location(loc[0], loc[1])]
		for td in datas:
			ty = td.tile.info.type
			if ty not in zero_of_type:
				db = pytrellis.get_tile_bitdata(pytrellis.TileLocator(chip.info.family, chip.info.name, ty))
				zero_of_type[ty] = [(n, sink) for sink in db.get_sinks() for n, a in db.get_mux_data_for_sink(sink).arcs.items()
					if len(a.bits.bits) == 0 and not re.search(r"KEEP|BOUNCE", n)]
			for src, sink in zero_of_type[ty]:
				k = rgraph.ident(f"{src}->{sink}")
				if k in rtile.arcs:
					ra = rtile.arcs[k]
					zero.setdefault(wnode(ra.sink), []).append(wnode(ra.source))
			for a in td.cfg.carcs:
				if a.sink in joint:
					continue
				k = rgraph.ident(f"{a.source}->{a.sink}")
				if k in rtile.arcs:
					ra = rtile.arcs[k]
					config.add_edge(wnode(ra.source), wnode(ra.sink))
				elif re.fullmatch(r"[GUD]_VPTX0\d00", a.source) and re.fullmatch(r"BRANCH_HPBX0\d00", a.sink):
					pass
				elif re.match(r"\d+D?_", a.sink) and any(b.source == a.source and b.sink != a.sink and rgraph.ident(f"{b.source}->{b.sink}") in rtile.arcs
														 for b in td.cfg.carcs):
					pass	# the same bits under another die's name (tile types shared by dies, e.g. the bridge output 4000_N10_ / 7000_N12_JECLKBRG0)
				elif os.environ.get("MACHXO_LENIENT"):	# vendor-flow probes only: its edge wire U-turns are not in the graph; the net is cut
					print(f"// skipped arc: {td.tile.info.name}: {a.source} -> {a.sink}", file=sys.stderr)
				else:
					sys.exit(f"machxo_vlog.py: {td.tile.info.name}: arc {a.source} -> {a.sink} not in the routing graph")
	# a PLLREFCS is in use when its CLK1 has a source (it has no setting of its own; unused, CLK0 passes straight to the PLL's CLKI)
	captured["refcs"] = {(n.x, n.y) for n in config.edges_rev if n.name == "REFCLK1"}
	# a DLLDELC in use: CLKI from its dedicated clock pad, DQSDEL from the DQSDLL of its side (top for top and right, bottom for bottom
	# and left); neither is an arc. The bel sits at its settings tile, or 7 rows away (libtrellis Chip.cpp, the larger dies' left side)
	def find_bel(name, locs):
		for x, y in locs:
			try:
				rt = rgraph.tiles[pytrellis.Location(x, y)]
			except (KeyError, IndexError):
				continue
			for b in rt.bels.values():
				if rgraph.to_str(b.name) == name:
					return b
		return None
	def pin_node(b, pin):
		r = b.pins[rgraph.ident(pin)][0]
		return Node(x=r.loc.x, y=r.loc.y, id=Ident.from_id(rgraph, r.id))
	all_locs = [(l.x, l.y) for l, _ in rgraph.tiles.items()]
	for tname, cfg in captured["tiles"].items():
		for k in cfg:
			m = re.fullmatch(r"([TBLR]DLLDEL\d)\.DEL_ADJ", k)
			if not m or cfg[k] != "MINUS" or tname not in chip.tiles:
				continue
			bel = m.group(1)
			rc = chip.tiles[tname].info.get_row_col()
			b = find_bel(bel, [(rc.second, rc.first + d) for d in (0, -7, 7)])
			fn = dlldel_pad_function(chip, bel)
			pad = _pclk.get(fn) if fn else None
			dll = find_bel(("T" if bel[0] in "TR" else "B") + "DQSDLL", all_locs)
			if b is None or pad is None or dll is None:
				sys.exit(f"machxo_vlog.py: DLLDELC {bel} ({tname}): bel {b is not None}, pad {fn} {pad}, DQSDLL {dll is not None}")
			config.add_edge(Node(x=pad[1], y=pad[0], id=Ident.from_label(rgraph, f"JPADDI{pad[2]}_PIO")), pin_node(b, "CLKI"))
			dq = pin_node(b, "DQSDEL")
			if dq not in config.edges_rev and not len(rgraph.tiles[pytrellis.Location(dq.x, dq.y)].wires[dq.id.id].uphill):
				config.add_edge(pin_node(dll, "DQSDEL"), dq)
	# the EFB is in use when it has a register image, or a routed net reaches one of its inputs through the CIB wire that feeds it
	captured["efb_used"] = bool(captured.get("efb"))
	for loc, rt in rgraph.tiles.items():
		for b in rt.bels.values():
			if rgraph.to_str(b.name) not in ("EFB", "EFBB"):
				continue
			for pk, pv in b.pins.items():
				w = rgraph.tiles[pv[0].loc].wires[pv[0].id]
				for a in w.uphill:
					src = rgraph.tiles[a.loc].arcs[a.id].source
					if Node(x=src.loc.x, y=src.loc.y, id=Ident.from_id(rgraph, src.id)) in config.edges_rev:
						captured["efb_used"] = True
	graph = ecp_vlog.ConnectionGraph()
	seen = set()
	seen_fixed = set()
	fixed_routes = getattr(rgraph, "fixed_routes", None)
	bels = set()
	def visit(start):
		todo = [start]
		while todo:
			node = todo.pop()
			if node in seen:
				continue
			seen.add(node)
			try:
				rwire = rgraph.tiles[node.loc].wires[node.id.id]
			except KeyError:
				continue
			if node not in config.edges_rev:
				for s in zero.get(node, []):
					graph.add_edge(s, node)
					todo.append(s)
			for b in rwire.belsUphill:
				graph.add_edge(bnode(b), node)
				bels.add(wnode(b[0]))
			for b in rwire.belsDownhill:
				graph.add_edge(node, bnode(b))
				bels.add(wnode(b[0]))
			for routes in ((fixed_routes(rwire),) if fixed_routes else (rwire.uphill, rwire.downhill)):
				for rid in routes:
					name = rgraph.to_str(rid.id)
					if "=>" in name and not re.search(r"KEEP|BOUNCE", name):
						# Each fixed route occurs on both endpoint wires. Its
						# configuration and direction are independent of the visit.
						key = rid.loc.x, rid.loc.y, rid.id
						if key in seen_fixed:
							continue
						seen_fixed.add(key)
						ra = rgraph.tiles[rid.loc].arcs[rid.id]
						if used_cell_path(ra):
							continue
						# the SPI chip-select pad: the routing data wires its enable (JPADDT) to SPIMCSN0 as well as its data; set up
						# as an output only, or with no IO type (the vendor flow's setting for chip select 0 on its pad), the pad
						# drives (an assumption: not measured on a device)
						if re.search(r"_EFBB?$", rgraph.to_str(ra.source.id)) and re.fullmatch(r"JPADDT([A-D])", rgraph.to_str(ra.sink.id) or ""):
							pio = pio_base_type(ra.sink.loc.y, ra.sink.loc.x, rgraph.to_str(ra.sink.id)[-1])
							if pio.startswith("OUTPUT") or (not pio and "MCSN" in rgraph.to_str(ra.source.id)):
								continue
						# a wire has one driver: a "fixed" arc into a wire whose mux is set is the mux's choice without bits, recorded as fixed
						# by the database (the bridge inputs: G_JLPLLCLK0 => G_EBRG<n>CLK0 next to the mux G_EBRG<n>CLK0), not connected now
						dst = wnode(ra.sink)
						if dst in config.edges_rev:
							continue
						src = wnode(ra.source)
						graph.add_edge(src, dst)
						todo += [src, dst]
	for src, sinks in config.edges_fwd.items():
		for sink in sinks:
			graph.add_edge(src, sink)
			visit(src)
			visit(sink)
			# a pad reaches the fabric through its unused IO register: the bit that connects JDI to the fabric also reads as
			# INDD -> JDI, and INDD is the pad's input with the unused delay bypassed
			m = re.fullmatch(r"INDD([A-D])_\w*IOLOGIC", src.name)
			if m and iol_settings(src.y, src.x, m.group(1)) is None:
				pad = Node(x=src.x, y=src.y, id=Ident.from_label(rgraph, f"JPADDI{m.group(1)}_PIO"))
				graph.add_edge(pad, src)
				visit(pad)
	# the fixed connections of used bels (every wire of every used bel, as ecp_vlog)
	for b in list(bels):
		rtile = rgraph.tiles[b.loc]
		wire_ids = rtile.bel_wires(b.id.id) if hasattr(rtile, "bel_wires") else rtile.wires
		for wid in wire_ids:
			rwire = rtile.wires[wid]
			w = Node(x=b.x, y=b.y, id=Ident.from_id(rgraph, rwire.id))
			hit = False
			for p in rwire.belsUphill:
				if p[0].id == b.id.id:
					graph.add_edge(bnode(p), w); hit = True
			for p in rwire.belsDownhill:
				if p[0].id == b.id.id:
					graph.add_edge(w, bnode(p)); hit = True
			if hit:
				visit(w)
	captured["graph"] = graph
	if os.environ.get("MACHXO_DEBUG_EFB"):
		for s, ks in graph.edges_fwd.items():
			for k in ks:
				if "EFB" in str(s) or "EFB" in str(k):
					print(f"// efb edge {s} -> {k}", file=sys.stderr)
	return graph


def create_from_node(cls, node, tiles_by_loc):
	if node.name.startswith("SLICE"):
		c, ty = XoSlice, "PLC"
	elif node.name == "EBR":
		return XoEbr(node.name, tiles_by_loc[node.x, node.y][0], {})
	elif re.fullmatch(r"DCC\d", node.name):
		return XoDcc(node.name, tiles_by_loc[node.x, node.y][0], {})
	elif re.search(r"IOLOGIC[A-D]$", node.name):
		return XoIologic(node.name, tiles_by_loc[node.x, node.y][0], {})
	elif node.name in ("OSCH", "OSCJ") and is_set(node.name + ".MODE"):
		return XoOsc(node.name, tiles_by_loc[node.x, node.y][0], {})
	elif node.name == "GSR" and is_set("GSR.GSRMODE"):
		return XoGsr(node.name, tiles_by_loc[node.x, node.y][0], {})
	elif re.fullmatch(r"[TB]ECLKSYNC\d|ECLKBRIDGECS\d", node.name) and is_set(node.name + ".MODE") or re.fullmatch(r"[TB]CLKDIV\d", node.name) and is_set(node.name + ".DIV"):
		return XoEdge(node.name, tiles_by_loc[node.x, node.y][0], {})
	elif re.fullmatch(r"[TB]DQSDLL", node.name) and is_set(node.name + ".MODE") or re.fullmatch(r"[TBLR]DLLDEL\d", node.name) and dlldel_used(node.name):
		return XoDll(node.name, tiles_by_loc[node.x, node.y][0], {})
	elif node.name in ("LPLLREFCS", "RPLLREFCS") and (node.x, node.y) in captured["refcs"]:
		return XoEdge(node.name, tiles_by_loc[node.x, node.y][0], {})
	elif re.fullmatch(r"DCM\d", node.name) and is_set(node.name + ".MODE"):
		return XoDcm(node.name, tiles_by_loc[node.x, node.y][0], {})
	elif node.name in ("LPLL", "RPLL") and pll_group(node.name) is not None:
		return XoPll(node.name, tiles_by_loc[node.x, node.y][0], {})
	elif node.name in ("EFB", "EFBB") and captured.get("efb_used"):
		return XoEfb(node.name, tiles_by_loc[node.x, node.y][0], {})
	else:
		return None
	for tiledata in tiles_by_loc[node.x, node.y]:
		if tiledata.tile.info.type.startswith(ty):
			return c(node.name, tiledata, {})
	raise Exception(f"tile type {ty} not found for node {node}")


def ebr_group(tiles, row, col):
	"""the settings of the EBR bel at (row, col): tile names count columns from 1 here, the routing graph from 0"""
	for name, cfg in tiles.items():
		if name.startswith("EBR_") and "EBR.MODE" in cfg:
			info = captured["chip"].tiles[name].info
			rc = info.get_row_col()
			if (rc.first + (1 if "_640" in info.type else 0), rc.second) == (row, col):	# LCMXO2-640: one row above its bel
				return cfg
	return None


def write_hard(config, out):
	"""defparams of the EBR instances in the netlist, contents as <instance>.mem next to <out>"""
	tiles, bram = config
	d = os.path.dirname(os.path.abspath(out))
	v = []
	for inst in sorted(captured["insts"]):
		row, col = map(int, re.fullmatch(r"R(\d+)C(\d+)_EBR", inst).groups())
		cfg = ebr_group(tiles, row, col)
		if cfg is None:
			# a net of the fabric passes the input of an unused block: no effect as long as nothing is taken from its outputs
			if captured["insts"][inst]:
				sys.exit(f"machxo_vlog.py: {inst} drives nets, but has no settings in the configuration")
			continue
		g = lambda n, dflt: cfg.get("EBR." + n, dflt)
		mem = os.path.join(d, inst + ".mem")
		with open(mem, "w") as f:
			f.write("\n".join(f"{x:03x}" for x in (bram.get(int(g("WID", "0" * 9), 2)) or [0] * 1024)) + "\n")
		mode = g("MODE", "NONE")
		if mode == "FIFO8KB":	# tools/machxo_ebr_sim.v
			f = lambda n, dflt: cfg.get("EBR.FIFO8KB." + n, dflt)
			p = {"MODE": mode, "DATA_WIDTH_W": f("DATA_WIDTH_W", "18"), "DATA_WIDTH_R": f("DATA_WIDTH_R", "18"), "FULLIMUX": f("FULLIMUX", "FULLI"),
				"EMPTYIMUX": f("EMPTYIMUX", "EMPTYI"), "REGMODE_B": g("REGMODE_B", "NOREG"), "RESETMODE": g("RESETMODE", "SYNC"), "INITFILE": mem}
			for s in ("CSDECODE_W", "CSDECODE_R"):	# bit-reversed in the bitstream: CS0's bit is the word's high bit
				p[s] = "0b" + f(s, "11")[::-1]
			for s, w in (("AEPOINTER", 14), ("AFPOINTER", 14), ("FULLPOINTER", 14)):
				p[s] = "0b" + f(s, "0" * w)
			for s in ("CLKA", "CLKB", "RSTA", "RSTB", "CEA", "CEB", "OCEB"):
				p[s + "MUX"] = g(s + "MUX", s)
			v += [f'defparam {inst}.{n} = "{x}";' for n, x in p.items()]
			continue
		if mode not in ("DP8KC", "PDPW8KC"):
			if os.environ.get("MACHXO_PINS_ONLY"):
				continue
			sys.exit(f"machxo_vlog.py: {inst}: EBR mode {mode} not modelled")
		p = {"MODE": mode, "DATA_WIDTH_A": g("DP8KC.DATA_WIDTH_A", "9"), "DATA_WIDTH_B": g("DP8KC.DATA_WIDTH_B", "9"),
			"DATA_WIDTH_R": g("PDPW8KC.DATA_WIDTH_R", "18"), "WRITEMODE_A": g("DP8KC.WRITEMODE_A", "NORMAL"),
			"WRITEMODE_B": g("DP8KC.WRITEMODE_B", "NORMAL"), "REGMODE_A": g("REGMODE_A", "NOREG"),
			"REGMODE_B": g("REGMODE_B", "NOREG"), "RESETMODE": g("RESETMODE", "SYNC"), "INITFILE": mem}
		for s in ("A", "B"):	# bit-reversed in the bitstream (CS0's bit is the word's high bit), as in the vendor flow; a word the
			p["CSDECODE_" + s] = "0b" + g("CSDECODE_" + s, "111")[::-1]	# text configuration leaves out has the database's default
		for s in ("CLKA", "CLKB", "RSTA", "RSTB", "WEA", "WEB", "CEA", "CEB", "OCEA", "OCEB"):
			p[s + "MUX"] = g(s + "MUX", s)
		v += [f'defparam {inst}.{n} = "{x}";' for n, x in p.items()]
	open(out, "w").write("\n".join(v) + "\n")


def with_pad_pins(text, padmux):
	"""An output or tristate register reaches its pad inside the tile, set by the pad's mux, not over a routed wire: ecp_vlog leaves the pin out. Added here, as a module
	port for scripts/machxo_wrap.py"""
	for row, col, pio, port, d, e in padmux:
		for pin, used in (("IOLDO", d == "IOLDO"), ("IOLTO", e == "IOLTO")):
			if not used:
				continue
			wire = f"\\{port}${pin} "
			text, n = re.subn(rf"(^R{row}C{col}_\w*IOLOGIC{pio} \(\n)", lambda m: f"{m.group(1)}  .{pin}( {wire}),\n", text, flags=re.M)
			if n != 1:	# with settings the name follows the parameters on one line
				text, n = re.subn(rf"(R{row}C{col}_\w*IOLOGIC{pio} \(\n)", lambda m: f"{m.group(1)}  .{pin}( {wire}),\n", text)
			if n != 1 and os.environ.get("MACHXO_LENIENT"):	# vendor-flow probes: the IOLOGIC's input net may be one cut at a skipped arc
				print(f"// no IOLOGIC for pad {port}: left out", file=sys.stderr)
				continue
			if n != 1:
				sys.exit(f"machxo_vlog.py: no IOLOGIC for pad {port}")
			text = text.replace("module gate_raw(\n", f"module gate_raw(\n  output wire {wire},\n", 1)
	# ecp_vlog drops an output fed straight from an input, and the input if it has no other use
	for src, dst in re.findall(r"filtered out passed-through output: (\S+)\s+-> (\S+)", text):
		if not re.search(rf"input wire {re.escape(src)}\s", text):	# (the list's last port ends with a newline, no space)
			text = text.replace("module gate_raw(\n", f"module gate_raw(\n  input wire {src} ,\n", 1)
		text = text.replace("module gate_raw(\n", f"module gate_raw(\n  output wire {dst} ,\n", 1)
		text = re.sub(r"(module gate_raw\(.*?\n\);\n)", lambda m: m.group(1) + f"assign {dst} = {src} ;\n", text, count=1, flags=re.S)
	# ports added above to a module that had none (a design that only passes pads through) end the list with a comma
	text = re.sub(r"(module gate_raw\((?:\n  [^\n]*)*?) ,\n\n?\);", r"\1\n);", text, count=1)
	return text


def write_names(path):
	"""(formal check, scripts/equiv_machxo.py) every net with the routing wires it covers, {root: [[x, y, wire], ...]}; under "multi-root" the
	nets with several roots, under "dcc" the input of each clock buffer"""
	res, multi, dcc = {}, [], {}
	for comp in captured["graph"].get_components():
		roots = sorted(n for n in comp.get_roots() if ecp_vlog.filter_node(n))
		if len(roots) == 1:
			res[str(roots[0])] = [[n.x, n.y, n.name] for n in comp.nodes if n.pin is None]
			dcc.update((n.mod_name + "$CLKO", str(roots[0])) for n in comp.nodes if n.pin_name == "CLKI" and "DCC" in n.mod_name)
		elif len(roots) > 1 and any(ecp_vlog.filter_node(n) for n in comp.get_leaves()):
			multi.append([str(n) for n in roots])
	res["multi-root"], res["dcc"] = multi, dcc
	with open(path, "w") as f:
		json.dump(res, f)


def configured_blocks(tiles):
	"""settings the models do not cover: such a design is refused"""
	bad = set()
	for tile, cfg in tiles.items():
		for n, x in cfg.items():
			if x in ("NONE", "_NONE_"):
				continue
			if re.match(r"(EFB|PCNTR|SEDFA?\b|SED\.MODE|JTAG\.|TSALL\.)", n):
				bad.add(f"{tile} {n} {x}")
			if n == "EBR.MODE" and x not in ("DP8KC", "PDPW8KC", "FIFO8KB"):
				bad.add(f"{tile} {n} {x}")
			if re.fullmatch(r"IOLOGIC[A-D]\.MODE", n) and x not in ("IREG_OREG", "IDDR_ODDR", "IDDR2", "ODDR2", "IDDR4", "ODDR4"):
				bad.add(f"{tile} {n} {x}")
	return sorted(bad)


def main(argv):
	cfg = out = names = None
	if "--names" in argv:
		i = argv.index("--names"); names = argv[i + 1]; del argv[i:i + 2]
	efb_img = {}
	if "--config" in argv:
		i = argv.index("--config"); cfg = read_config(argv[i + 1]); efb_img = read_efb(argv[i + 1]); del argv[i:i + 2]
	if "--hard" in argv:
		i = argv.index("--hard"); out = argv[i + 1]; del argv[i:i + 2]
	if not cfg or not out:
		sys.exit("machxo_vlog.py: --config and --hard are required")
	captured["tiles"] = cfg[0]
	captured["efb"] = efb_img
	bad = configured_blocks(cfg[0])
	if bad and os.environ.get("MACHXO_PINS_ONLY"):	# pin-map comparisons (vendor-flow probes): blocks are printed with their pins, unmodelled
		print("// unmodelled: " + "; ".join(bad[:8]), file=sys.stderr)
	elif bad:
		sys.exit("machxo_vlog.py: blocks without a model: " + "; ".join(bad[:8]))
	ecp_vlog.Module.create_from_node = classmethod(create_from_node)
	ecp_vlog.gen_config_graph = gen_config_graph
	_filter = ecp_vlog.filter_node	# no IO registers in use (configured_blocks): pads connect straight to the fabric
	def keep(node):
		if not _filter(node):
			return False
		# wires these blocks share with another block, which is either not in use or has no model and is refused: not drivers of a net
		# JTAGF: shares CIB wires with the fabric; a configured JTAG block is refused (configured_blocks), so its pins are never nets
		if re.search(r"_JTAGF$", node.mod_name):
			return False
		if re.search(r"_EFBB?$", node.mod_name) and not (efb_pin_kept(node.pin_name) if node.pin_name else captured.get("efb_used")) or re.search(r"PLLREFCS$", node.mod_name) and (node.x, node.y) not in captured["refcs"] or node.pin_name in ("REFCLK", "SEDSTDBY") or re.fullmatch(r"PLLDATO\d", node.pin_name or ""):
			return False
		# a pad the configuration does not set up is no port, even when a wire it shares is in use (x4 / 7:1 output gearing drives TDX1..
		# on the wires of the neighbour pads' data inputs)
		if re.fullmatch(r"PIO[A-D]", node.name or "") and (node.y, node.x, node.name[-1]) not in used_pios():
			return False
		# an unset edge clock cell: its clock passes straight through (the fixed arc), the cell drives nothing
		e = re.fullmatch(r"R\d+C\d+_([TB]ECLKSYNC\d|ECLKBRIDGECS\d|[TB]CLKDIV\d)", node.mod_name)
		if e and not is_set(e.group(1) + (".DIV" if "CLKDIV" in e.group(1) else ".MODE")):
			return False
		m = re.fullmatch(r"R(\d+)C(\d+)_(?:TS?|BS?|R)?IOLOGIC([A-D])", node.mod_name)
		if m is None:
			return True
		par = iol_settings(int(m.group(1)), int(m.group(2)), m.group(3))
		if par is None:
			return False
		# IN, RXD1 and RXDA5 (and so on) are one wire, driven by what the IOLOGIC's mode uses: only those pins drive a net
		mode, pin = par.get("MODE", "IREG_OREG"), node.pin_name or ""
		if pin in ("IN", "IP"):
			return mode in ("IREG_OREG", "IDDR_ODDR")
		if pin.startswith("RXDA"):
			return mode == "IDDR4"
		if pin.startswith("RXD"):
			return mode == "IDDR2"
		return True
	ecp_vlog.filter_node = keep
	buf = io.StringIO()
	with contextlib.redirect_stdout(buf):
		ecp_vlog.main(argv)
	text = buf.getvalue()
	multi = re.findall(r"Unhandled multi-root component:\n(.*)", text)
	if multi:
		if os.environ.get("MACHXO_DEBUG"):	# the whole component of each such net
			print("\n".join(m.group(0) for m in re.finditer(r"Unhandled multi-root component:\n(?:.*\n){1,40}", text)), file=sys.stderr)
		sys.exit(f"machxo_vlog.py: {len(multi)} nets with several drivers, first: {multi[0][:200]}")
	padmux = []
	for name, c in cfg[0].items():
		for pio in "ABCD":
			d = c.get(f"PIO{pio}.DATAMUX_OREG", "PADDO") if c.get(f"PIO{pio}.DATAMUX_OREG", "PADDO") != "PADDO" else c.get(f"PIO{pio}.DATAMUX_ODDR", "PADDO")
			e = c.get(f"PIO{pio}.TRIMUX_TSREG", "PADDT")
			if (d, e) != ("PADDO", "PADDT"):
				rc = captured["chip"].tiles[name].info.get_row_col()
				port = ecp_vlog.Node.mod_name_map.get(f"R{rc.first}C{rc.second}_PIO{pio}", "unknown").lstrip("\\")
				print(f"// padmux {port} {d} {e}")
				padmux.append((rc.first, rc.second, pio, port, d, e))
	print(with_pad_pins(text, padmux))
	write_hard(cfg, out)
	if names:
		write_names(names)


if __name__ == "__main__":
	main(sys.argv[1:])
