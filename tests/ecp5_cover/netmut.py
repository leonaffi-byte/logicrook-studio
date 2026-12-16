#!/usr/bin/env python3
# netmut.py <in.json> <out.json> <cell type> <pin a> <pin b> [n]   a planted error in a Yosys netlist: pins a and b of the n-th cell of that type swap nets. Pins of a bus: "DI[0]".
import json, re, sys

src, dst, typ, a, b = sys.argv[1:6]
n = int(sys.argv[6]) if len(sys.argv) > 6 else 0
j = json.load(open(src))


def ref(con, p):
    m = re.fullmatch(r"(\w+)\[(\d+)\]", p)
    return (con[m.group(1)], int(m.group(2))) if m else (con[p], 0)


for name, mod in j["modules"].items():
    for cn, c in mod.get("cells", {}).items():
        if c["type"] != typ:
            continue
        try:
            ra, rb = ref(c["connections"], a), ref(c["connections"], b)
        except KeyError:	# pins this instance does not use
            continue
        if n:
            n -= 1
            continue
        if ra[0][ra[1]] == rb[0][rb[1]]:
            sys.exit(f"{cn}: {a} and {b} are on the same net")
        ra[0][ra[1]], rb[0][rb[1]] = rb[0][rb[1]], ra[0][ra[1]]
        json.dump(j, open(dst, "w"))
        print(f"{cn}: {a} <-> {b}")
        sys.exit(0)
sys.exit(f"no cell of type {typ}")
