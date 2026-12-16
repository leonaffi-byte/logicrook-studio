#!/usr/bin/env python3
# machxo_pins.py <ports.json> <top> <iodb.json> <package> [clock] [io_type]   (MachXO2 / XO3 / XO3D) pins.lpf for a design
# without pins: the clock on a primary clock pad (PCLKT*), every other port bit on a package pin in name order, LVCMOS33
# by default. Pins with a configuration function (JTAG, SPI, I2C configuration, DONE, INITN, PROGRAMN) are left free: they
# stay usable by the configuration ports on a real board. ports.json: Yosys write_json of the RTL after hierarchy. The
# same file is then used by the open flow and by the vendor flow.
import json, re, sys

ports_json, top, iodb_json, package = sys.argv[1:5]
clock = sys.argv[5] if len(sys.argv) > 5 and sys.argv[5] else None
io_type = sys.argv[6] if len(sys.argv) > 6 else "LVCMOS33"
mod = json.load(open(ports_json))["modules"][top]
db = json.load(open(iodb_json))
pins = db["packages"][package]
func = {(m["row"], m["col"], m["pio"]): m.get("function", "") for m in db["pio_metadata"]}
fn = lambda p: func.get((pins[p]["row"], pins[p]["col"], pins[p]["pio"]), "")
CONFIG = re.compile(r"(^|/)(TMS|TCK|TDI|TDO|JTAGENB|PROGRAMN|INITN|DONE|CCLK|MCLK|SN|SI|SO|SPISO|SISPI|CSSPI\w*|SCL|SDA|TSALL)($|/|_)")
key = lambda p: (re.sub(r"\d+", "", p), int(re.sub(r"\D", "", p) or 0))
free = sorted((p for p in pins if not CONFIG.search(fn(p))), key=key)
clk_pad = [p for p in free if re.match(r"PCLKT", fn(p))]
bits = []
for name, port in mod["ports"].items():
	w = len(port["bits"])
	bits += [(name if w == 1 else f"{name}[{i}]", name == clock) for i in range(w)]
if len(bits) > len(free):
	sys.exit(f"{len(bits)} port bits, {len(free)} free pins in {package}")
out = []
for b, is_clk in sorted(bits, key=lambda x: not x[1]):
	if is_clk and not clk_pad:
		sys.exit(f"no primary clock pad in {package}")
	p = clk_pad[0] if is_clk else free[0]
	free.remove(p)
	if is_clk:
		clk_pad.remove(p)
	out.append(f'LOCATE COMP "{b}" SITE "{p}";\nIOBUF PORT "{b}" IO_TYPE={io_type};')
print("\n".join(out))
