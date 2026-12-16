#!/usr/bin/env python3
# machxo_wrap.py <ports.json> <top> <gate_raw.v>   (MachXO2 / XO3 / XO3D) wraps the module "gate_raw" decompiled by tools/machxo_vlog.py in a
# module <top> with the RTL's ports, so that one testbench drives the RTL and the bitstream. A pad is modelled, unlike scripts/ecp5_wrap.py,
# which connects only its data: data from I, or from IOLDO when the pad's data mux is set to it (a "// padmux" line of machxo_vlog.py);
# enable from T, or IOLTO; T high leaves the pad at z. An inout reads its own pad, an input drives O. An unconnected pin: an output
# with no data pin is z; a pad with no T always drives.
import json, re, sys

ports_json, top, gate_raw = sys.argv[1:4]
mod = json.load(open(ports_json))["modules"][top]
text = open(gate_raw).read()
gport = {}
for m in re.finditer(r"^\s*(input|output|inout) wire (\S+)\s*,?\s*$", text.split("module gate_raw(", 1)[1].split(");", 1)[0], re.M):
	gport[m.group(2).lstrip("\\")] = m.group(1)
mux = {m.group(1): (m.group(2), m.group(3)) for m in re.finditer(r"^// padmux (\S+) (\S+) (\S+)$", text, re.M)}
decl, conn, wires, assigns = [], [], [], []
# an inout reads its pad over a buffer: the slice models' tri0 inputs would otherwise pull the pad's net themselves
for name, port in mod["ports"].items():
	w = len(port["bits"])
	d = port["direction"]
	decl.append(f"{d} {'' if w == 1 else f'[{w-1}:0] '}{name}")
	for i in range(w):
		b = name if w == 1 else f"{name}[{i}]"
		if d == "input":
			if b + "$O" in gport:
				conn.append(f".\\{b}$O ({b})")
			continue
		data_mux, tri_mux = mux.get(b, ("PADDO", "PADDT"))
		data_pin = b + ("$IOLDO" if data_mux == "IOLDO" else "$I")
		tri_pin = b + ("$IOLTO" if tri_mux == "IOLTO" else "$T")
		safe = re.sub(r"\W", "_", b)
		if data_pin not in gport and d == "output":
			sys.exit(f"output {b}: no port {data_pin} in the decompiled module")
		dv = f"pad_{safe}_i"
		tv = f"pad_{safe}_t"
		wires.append(f"\twire {dv}, {tv};")
		conn.append(f".\\{data_pin} ({dv})")
		if tri_pin in gport:
			conn.append(f".\\{tri_pin} ({tv})")
			assigns.append(f"\tassign {b} = {tv} === 1'b0 ? {dv} : {tv} === 1'b1 ? 1'bz : 1'bx;")
		else:
			assigns.append(f"\tassign {b} = {dv};")
		if d == "inout" and b + "$O" in gport:
			wires.append(f"\twire pad_{safe}_o;")
			assigns.append(f"\tassign pad_{safe}_o = {b};")
			conn.append(f".\\{b}$O (pad_{safe}_o)")
print(f"module {top}({', '.join(decl)});")
print("\n".join(wires))
print("\tgate_raw g(" + ",\n\t\t".join(conn) + ");")
print("\n".join(assigns))
print("endmodule")
