#!/usr/bin/env python3
# ffonly.py <gate.v>   (plan 2.1) counts the flip-flops of a decompiled bitstream (tools/icebox_vlog) and those whose
# logic cell's LUT only passes one input through (a flip-flop placed apart from the logic that drives it: one more
# LUT and route on the path). Prints "<flip-flops> <pass-through>".
import re, sys

text = open(sys.argv[1]).read()
lut = {}  # (x, y, z) -> LUT output net, and whether the LUT is a plain copy of one net
for m in re.finditer(r"^assign (n\d+|\\\S+ )\s*=\s*/\* LUT\s+(\d+)\s+(\d+)\s+(\d+) \*/\s*(.*?);$", text, re.M):
    lut[(m.group(2), m.group(3), m.group(4))] = (m.group(1).strip(), bool(re.fullmatch(r"(n\d+|\\\S+ ?)", m.group(5).strip())))
ffs = passthru = 0
for m in re.finditer(r"^/\* FF\s+(\d+)\s+(\d+)\s+(\d+) \*/ always .*?<= (.*);$", text, re.M):
    ffs += 1
    key = (m.group(1), m.group(2), m.group(3))
    if key in lut and lut[key][1] and lut[key][0] in m.group(4):
        passthru += 1
print(ffs, passthru)
