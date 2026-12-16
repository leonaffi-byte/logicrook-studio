#!/usr/bin/env python3
# ipcmp.py <iCEcube2.asc> <open.asc> <package>   (icebox on PYTHONPATH) the configuration two bitstreams of one design should share, independent of
# placement and routing: every non-routing bit of the IO and IPConnect tiles and the DSP tiles' IpConfig (pin types, IE/REN, pull-ups, PLL,
# hard IP configuration; not ColBufCtrl), the padin and other extra bits. IP bits are named after icebox's tables. A pad global input that
# iCEcube2 uses for a plain clock pad (nextpnr: a global buffer), an IP clock on another global network and the input enable of a pad not
# bonded in the package are notes, not differences.
# Last line "BITS MATCH (n IP bits set)" or "BITS DIFFER: ...".
import sys
import icebox

# iCE5LP: the bits of icebox's table are wrong for these names. iCEcube2's bits (network from the clocks using it): 0, 1, 2,
# 4, 5 and 7 measured; 3 and 6 the 5k's pattern, 16 frames per missing tile row (tests/hardip/README.md).
icebox.extra_bits_db["u4k"] = {b: ("padin_glb_netwk", str(n)) for n, b in enumerate(((0, 690, 174), (0, 691, 174), (1, 690, 175), (1, 691, 175),
                                                                                  (1, 690, 174), (1, 691, 174), (0, 690, 175), (0, 691, 175)))}


def load(fn):
	ic = icebox.iceconfig()
	ic.read_file(fn)
	return ic


def names(ic):
	"""(x, y, bit name) -> names of the IP's bit"""
	n = {}
	for (name, loc), info in icebox.extra_cells_db.get(ic.device, {}).items():
		for key, v in info.items():
			if not isinstance(v[2], int):
				n.setdefault(v, []).append("%s_%d_%d_%d.%s" % (name, loc[0], loc[1], loc[2], key))
	for loc, info in icebox.spram_db.get(ic.device, {}).items():
		n.setdefault(info["SPRAM_EN"], []).append("SPRAM_%d_%d_%d" % loc)
	for pll in ic.pll_list():
		for key, v in icebox.pllinfo_db[pll].items():
			if isinstance(v, tuple) and len(v) == 3 and not isinstance(v[2], int):
				n.setdefault(v, []).append("%s.%s" % (pll, key))
	return n


def tile_func(ic, x, y):
	tc = icebox.tileconfig(ic.tile(x, y))
	return {e[2] if e[1] in ("IpConfig", "PLL") else ".".join(e[1:]): tc.match(e[0]) for e in ic.tile_db(x, y)
			if e[1] not in ("routing", "buffer", "Cascade", "CarryInSet") and not e[1].startswith(("ColBufCtrl", "LC_"))}


def same_but_padeb(p, q):
	return {k: v for k, v in p.items() if "padeb_test" not in k} == {k: v for k, v in q.items() if "padeb_test" not in k}


a, b = load(sys.argv[1]), load(sys.argv[2])
nm = names(a)
# input enable bits of pads the package does not bond or the die does not have (the bit has no effect outside the die)
bonded = set((e[1], e[2], e[3]) for e in a.pinloc_db(sys.argv[3]))
bonded_ie = set((e[3], e[4], "IoCtrl.IE_%d" % e[5]) for e in a.ieren_db() if tuple(e[0:3]) in bonded)
nnote = npadeb = 0
bad, ipset, ipdiff = [], 0, []
# iCE5LP: iCEcube2 gives some output pads an output enable from a flip-flop clocked by its own oscillator (pin type 101001 for 011001): a note
legal = 0
tiles = sorted(set(a.io_tiles) | set(a.ipcon_tiles) | set(t for d in a.dsp_tiles for t in d))
for (x, y) in tiles:
	fa, fb = tile_func(a, x, y), tile_func(b, x, y)
	if a.device == "u4k":
		for i in (0, 1):
			p = lambda f: "".join("1" if f.get("IOB_%d.PINTYPE_%d" % (i, n)) else "0" for n in range(5, -1, -1))
			if p(fa) == "101001" and p(fb) == "011001":
				legal += 1
				for n in range(6):
					fa["IOB_%d.PINTYPE_%d" % (i, n)] = fb["IOB_%d.PINTYPE_%d" % (i, n)]
	for k in sorted(fa):
		named = nm.get((x, y, k))
		if named and fa[k] and fb[k]:
			ipset += 1
		if fa[k] != fb[k]:
			what = ", ".join(named) if named else "(%d,%d) %s" % (x, y, k)
			line = "%s: iCEcube2 %d, open %d" % (what, fa[k], fb[k])
			if k.startswith("IoCtrl.IE_") and (x, y, k) not in bonded_ie:
				nnote += 1
				continue
			# UltraPlus, iCE5LP: iCEcube2 sets padeb_test on unused pads and on pads used only as global inputs, nextpnr only on the UltraLite's unused
			# pads; a note, counted
			if k.startswith("IoCtrl.padeb_test_") and fa[k] and not fb[k]:
				npadeb += 1
				continue
			(ipdiff if named else bad).append(line)
glb = dict(enumerate(a.padin_pio_db()))
ea, eb = set(a.extra_bits), set(b.extra_bits)
for bit in sorted(ea ^ eb):
	ent = a.lookup_extra_bit(bit)
	pad = glb.get(int(ent[1])) if ent[0] == "padin_glb_netwk" else None
	if bit in ea and pad and same_but_padeb(tile_func(a, pad[0], pad[1]), tile_func(b, pad[0], pad[1])):
		print("note: iCEcube2 uses the global input of pad %s (network %s), open flow a global buffer" % (pad, ent[1]))
	elif ent[0] == "padin_glb_netwk" and pad is None:
		print("note: IP clock on another global network: %s %s in %s" % (ent[0], ent[1], "iCEcube2" if bit in ea else "open"))
	else:
		bad.append("extra bit %s %s: %s only" % (ent, bit, "iCEcube2" if bit in ea else "open"))
if legal:
	print("note: %d output pads with iCEcube2's start-up output enable (SMCCLK flip-flop)" % legal)
if npadeb:
	print("note: %d padeb_test bits set by iCEcube2 only" % npadeb)
if nnote:
	print("note: %d input enable bits of pads not bonded in this package differ" % nnote)
for l in ipdiff:
	print("IP DIFF " + l)
for l in bad:
	print("DIFF " + l)
if ipdiff or bad:
	print("BITS DIFFER: %d IP, %d other: %s" % (len(ipdiff), len(bad), "; ".join((ipdiff + bad)[:2])))
	sys.exit(1)
print("BITS MATCH (%d IP bits set)" % ipset)
