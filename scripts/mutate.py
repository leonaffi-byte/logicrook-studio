#!/usr/bin/env python3
# mutate.py <in.asc> <out.asc> <gate.v> [n]   mutation test of the functional check: inverts the function of the n-th
# (default 0) non-constant LUT that icebox_vlog decompiled (gate.v from check.sh), i.e. all 16 LUT_INIT bits of that
# logic cell in the bitstream. check.sh on the result must fail.
import re, sys

src, dst, gate = sys.argv[1:4]
n = int(sys.argv[4]) if len(sys.argv) > 4 else 0
luts = []
for l in open(gate):
    m = re.search(r"/\* LUT +(\d+) +(\d+) +(\d+) \*/ (.*);", l)
    if m and m.group(4).strip() not in ("1'b0", "1'b1"):
        luts.append(tuple(int(m.group(i)) for i in (1, 2, 3)))
x, y, z = luts[n]
lines = open(src).read().split("\n")
hdr = ".logic_tile %d %d" % (x, y)
t = lines.index(hdr) + 1
# LUT_INIT bit k of lutff_z is lutff bit b (icebox get_lutff_lut_bits): row 2z + b // 10, column 36 + b % 10
for b in [4, 14, 15, 5, 6, 16, 17, 7, 3, 13, 12, 2, 1, 11, 10, 0]:
    r, c = t + 2 * z + b // 10, 36 + b % 10
    row = lines[r]
    lines[r] = row[:c] + ("1" if row[c] == "0" else "0") + row[c + 1:]
open(dst, "w").write("\n".join(lines))
print("inverted LUT %d %d %d" % (x, y, z))
