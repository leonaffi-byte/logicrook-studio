#!/usr/bin/env python3
# equiv_names.py <gate.v> <routed.json> > <gate_named.v>   (formal check, scripts/equiv.sh) names the nets of the
# decompiled bitstream (icebox_vlog without -c: every net lists its wire segments in comments) after the nets of
# nextpnr's routed netlist (--write: every net lists its wires in the ROUTING attribute), by the wires they share. The
# netlists can then be compared net by net with Yosys's equiv passes. Unmatched nets keep their names.
import json, re, sys

gate, routed = sys.argv[1], sys.argv[2]
j = json.load(open(routed))
mod = j["modules"][list(j["modules"])[0]]
wire2net = {}
for name, ni in mod["netnames"].items():
    r = ni.get("attributes", {}).get("ROUTING")
    if not r:  # hidden ($...) names too: equiv.sh pairs them (equiv_make -inames)
        continue
    for i, tok in enumerate(r.split(";")):
        if i % 3 == 0 and tok:  # wire;pip;strength triples
            m = re.match(r"X(\d+)/Y(\d+)/(.*)", tok)
            if m:
                wire2net[(int(m.group(1)), int(m.group(2)), m.group(3).replace(":", "/"))] = name
text = open(gate).read()
cands = {}
cur = None
for line in text.split("\n"):
    m = re.match(r"(?:wire|reg) (n\d+)(?: = [01])?;", line)
    if m:
        cur = m.group(1)
        continue
    m = re.match(r"// \((\d+), (\d+), '([^']+)'\)", line)
    if m and cur:
        n = wire2net.get((int(m.group(1)), int(m.group(2)), m.group(3)))
        if n is not None and n not in cands.setdefault(cur, []):
            cands[cur].append(n)
    elif not line.startswith("//"):
        cur = None
# a net promoted to a global network is one net in the bitstream (driver -> global buffer -> loads) but two in
# nextpnr: the driver's net (the Yosys name) and "<name>$glb_<kind>"; the Yosys name wins
by_name = {}
for k, ns in cands.items():
    plain = [n for n in ns if "$glb_" not in n]
    by_name.setdefault((plain or ns)[0], []).append(k)
# icebox_vlog can split one routed net into a driver net and copies of it (`assign nA = nB;`, also through a
# pass-through LUT): the name goes to the root of the copies. Gate nets of one name with different roots keep theirs.
src = {}
for m in re.finditer(r"^(?:/\*[^*]*\*/\s*)?assign (n\d+)\s*=\s*(?:/\*[^*]*\*/\s*)?(n\d+)\s*;$", text, re.M):
    src[m.group(1)] = m.group(2)


def root(k):
    seen = set()
    while k in src and k not in seen:
        seen.add(k)
        k = src[k]
    return k


rename = {}
for name, ks in by_name.items():
    roots = {root(k) for k in ks}
    if len(roots) == 1:
        rename[roots.pop()] = name
out = re.sub(r"\bn\d+\b", lambda m: ("\\%s " % rename[m.group(0)]) if m.group(0) in rename else m.group(0), text)
sys.stdout.write(out)
sys.stderr.write("equiv_names.py: %d of %d gate nets named\n" % (len(rename), len(re.findall(r"^(?:wire|reg) n\d+", text, re.M))))
