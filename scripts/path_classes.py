#!/usr/bin/env python3
# path_classes.py <icetime -t report> [...]   critical path of each report split into delay classes (ns):
#   clk2q, lut (LUT input -> output), carry (carry chain incl. carry-in muxes and LUT -> carry entry),
#   local (LocalMux, InMux, CascadeMux, CE/SR muxes), wire (Span4/Span12/Odrv/IO spans: inter-tile routing),
#   with the number of logic levels, LUTs, carry cells and inter-tile hops (nets that use a span/odrv).
import re, sys

LOCAL = {"LocalMux", "InMux", "InMux_ce", "CascadeMux", "CEMux", "SRMux", "ClkMux", "Glb2LocalMux", "IoInMux",
         "gio2CtrlBuf", "GlobalMux"}


def classify(text):
    c = dict(clk2q=0.0, lut=0.0, carry=0.0, local=0.0, wire=0.0, other=0.0)
    n = dict(lut=0, carry=0, hops=0)
    hop = False
    for line in text.split("\n"):
        m = re.match(r"\s+\S+ \(([A-Za-z0-9_]+)\) (.*?): ([0-9.]+) ns", line)
        if not m:
            if re.match(r"\s+[0-9.]+ ns \S", line):  # a net: count an inter-tile hop once
                if hop:
                    n["hops"] += 1
                hop = False
            continue
        t, arc, d = m.group(1), m.group(2), float(m.group(3))
        if t == "LogicCell40":
            if "[clk]" in arc:
                c["clk2q"] += d
            elif "carryin -> carryout" in arc or "-> carryout" in arc:
                c["carry"] += d
                n["carry"] += 1
            elif "-> lcout" in arc or "-> ltout" in arc:
                c["lut"] += d
                n["lut"] += 1
            else:
                c["other"] += d
        elif t == "ICE_CARRY_IN_MUX":
            c["carry"] += d
        elif t in LOCAL:
            c["local"] += d
        elif t.startswith(("Span", "Odrv", "Sp12", "IoSpan")):
            c["wire"] += d
            hop = True
        else:
            c["other"] += d
    if hop:
        n["hops"] += 1
    m = re.search(r"Total path delay: ([0-9.]+) ns \(([0-9.]+) MHz\)", text)
    lv = re.search(r"Total number of logic levels: (\d+)", text)
    return c, n, (float(m.group(1)) if m else 0.0), (int(lv.group(1)) if lv else 0)


print("%-34s %6s %5s %5s %5s %5s %5s %5s | %4s %5s %4s" % ("report", "total", "clk2q", "lut", "carry", "local",
                                                          "wire", "other", "luts", "carry", "hops"))
for f in sys.argv[1:]:
    c, n, tot, lv = classify(open(f).read())
    print("%-34s %6.2f %5.2f %5.2f %5.2f %5.2f %5.2f %5.2f | %4d %5d %4d" % (
        f[-34:], tot, c["clk2q"], c["lut"], c["carry"], c["local"], c["wire"], c["other"], n["lut"], n["carry"],
        n["hops"]))
