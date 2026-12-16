#!/usr/bin/env python3
# ecp5_pins.py <ports.json> <top> <iodb.json> <package> [clock]   (ECP5) pins.lpf for a design without pins: every port
# bit gets a package pin in name order (the clock first), LVCMOS33. ports.json: Yosys
# write_json of the RTL after hierarchy. The same file is then used by the open flow and by the vendor flow.
import json, re, sys

ports_json, top, iodb_json, package = sys.argv[1:5]
clock = sys.argv[5] if len(sys.argv) > 5 else None
mod = json.load(open(ports_json))["modules"][top]
pins = json.load(open(iodb_json))["packages"][package]
key = lambda p: (re.sub(r"\d+", "", p), int(re.sub(r"\D", "", p) or 0))
free = sorted(pins, key=key)
bits = []
for name, port in mod["ports"].items():
    w = len(port["bits"])
    bits += [(name if w == 1 else f"{name}[{i}]", name == clock) for i in range(w)]
if len(bits) > len(free):
    sys.exit(f"{len(bits)} port bits, {len(free)} pins in {package}")
out = []
for b, is_clk in sorted(bits, key=lambda x: not x[1]):
    p = free[0]
    free.remove(p)
    out.append(f'LOCATE COMP "{b}" SITE "{p}";\nIOBUF PORT "{b}" IO_TYPE=LVCMOS33;')
print("\n".join(out))
