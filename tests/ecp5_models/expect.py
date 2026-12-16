#!/usr/bin/env python3
# expect.py <synth.json> <cell.parameter=value,...>   (run.sh) what Yosys must have made of a test case, so that it tests what it
# claims to: at least one cell of that type has that parameter value. Numbers compare by value.
import json, re, sys

j = json.load(open(sys.argv[1]))
mod = next(m for m in j["modules"].values() if "blackbox" not in m.get("attributes", {}))


def norm(v):
    v = str(v).strip()
    return str(int(v, 2)) if re.fullmatch(r"[01]{8,}", v) else v


bad = []
for want in sys.argv[2].split(","):
    cell, rest = want.split(".", 1)
    par, val = rest.split("=")
    cells = [c for c in mod["cells"].values() if c["type"] == cell]
    got = sorted({norm(c["parameters"].get(par, "(default)")) for c in cells})
    if val not in got:
        bad.append(f"{want}: {len(cells)} {cell}, {par} in {got}")
if bad:
    print("; ".join(bad))
    sys.exit(1)
