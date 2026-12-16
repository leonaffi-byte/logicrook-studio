# tie.py <in.json> <out.json>: unconnected input pins of DSP macros tied as nextpnr ties them: clock enables to 1, everything else to 0.
# The pins of each macro come from its definition in the same JSON (Yosys keeps the library modules there).
import json, sys
j = json.load(open(sys.argv[1]))
MACROS = ("MULT9X9", "MULT18X18", "MULT18X36", "MULT36X36", "MULTPREADD9X9", "MULTPREADD18X18", "MULTADDSUB18X18", "MULTADDSUB36X36", "MULTADDSUB9X9WIDE")
for m in j["modules"].values():
	for c in m.get("cells", {}).values():
		t = c["type"]
		if t not in MACROS or t not in j["modules"]:
			continue
		con = c["connections"]
		for p, d in j["modules"][t]["ports"].items():
			if d["direction"] != "input" or p in con:
				continue
			v = "1" if p.startswith("CE") or (p == "LOADC" and "TIE_LOADC" in __import__("os").environ) else "0"
			con[p] = [v] * len(d["bits"])
json.dump(j, open(sys.argv[2], "w"))
