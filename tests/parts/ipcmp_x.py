#!/usr/bin/env python3
# ipcmp_x.py <iCEcube2.asc> <open.asc> <package>   tests/hardip/ipcmp.py with the package tables and IE/REN entries of lib/ice40/extra_packages.txt known to icebox.
# iCE5LP: ipcmp names the global input bit from icebox's table, which has the wrong network numbers (patches/nextpnr/0011), and compares the pad's whole tile, where the other pad's start-up output
# enable counts. So here one more rule: the only difference an iCEcube2-only padin_glb_netwk bit, on the network of a pad whose tile differs by no more than those two notes, is the same note.
import contextlib, io, os, re, runpy, sys
import icebox

H = os.path.dirname(os.path.abspath(__file__))
for l in open(os.path.join(H, "..", "..", "lib", "ice40", "extra_packages.txt")):
	t = l.split()
	if t and t[0] == "ieren":
		icebox.ieren_db[t[1]].append(tuple(int(v) for v in t[2:8]))
	elif t and not t[0].startswith("#"):
		icebox.pinloc_db.setdefault(t[0] + "-" + t[1], []).append((t[2], int(t[3]), int(t[4]), int(t[5])))
sys.path.insert(0, os.path.join(H, "..", "hardip"))
ice, opn = sys.argv[1], sys.argv[2]
sys.argv[0] = os.path.join(H, "..", "hardip", "ipcmp.py")
out = io.StringIO()
code = 0
with contextlib.redirect_stdout(out):
	try:
		runpy.run_path(sys.argv[0], run_name="__main__")
	except SystemExit as e:	# ipcmp ends with sys.exit
		code = e.code
lines = out.getvalue().splitlines()
U4K_NET = {(0, 690, 174): 0, (0, 691, 174): 1, (1, 690, 175): 2, (1, 691, 175): 3, (1, 690, 174): 4, (1, 691, 174): 5, (0, 690, 175): 6, (0, 691, 175): 7}
m = re.match(r"BITS DIFFER: 0 IP, 1 other: extra bit \('padin_glb_netwk', '\d'\) \((\d+), (\d+), (\d+)\): iCEcube2 only$", lines[-1]) if lines else None
if m:
	a, b = icebox.iceconfig(), icebox.iceconfig()
	a.read_file(ice)
	b.read_file(opn)
	net = U4K_NET.get(tuple(int(v) for v in m.groups())) if a.device == "u4k" else None
	if net is not None:
		x, y, _ = a.padin_pio_db()[net]
		f = lambda c: {".".join(e[1:]): icebox.tileconfig(c.tile(x, y)).match(e[0]) for e in c.tile_db(x, y) if e[1] not in ("routing", "buffer", "Cascade", "CarryInSet") and not e[1].startswith(("ColBufCtrl", "LC_"))}
		fa, fb = f(a), f(b)
		diff = set(k for k in fa if fa[k] != fb[k])
		for i in (0, 1):
			pa = "".join("1" if fa.get("IOB_%d.PINTYPE_%d" % (i, n)) else "0" for n in range(5, -1, -1))
			pb = "".join("1" if fb.get("IOB_%d.PINTYPE_%d" % (i, n)) else "0" for n in range(5, -1, -1))
			if pa == "101001" and pb == "011001":
				diff -= set("IOB_%d.PINTYPE_%d" % (i, n) for n in range(6))
		diff -= set(k for k in diff if k.startswith("IoCtrl.padeb_test_") and fa[k])
		if not diff:
			lines[-1:] = ["note: iCEcube2 uses the global input of the pad in tile (%d,%d) (network %d), open flow a global buffer" % (x, y, net), "BITS MATCH (0 IP bits set)"]
			code = 0
print("\n".join(lines))
sys.exit(code)
