#!/usr/bin/env python3
# lifcl_pins.py <ports.json> <top> <iodb.json> <package> [clock] [banks] [io_type]   (Nexus: CrossLink-NX, Certus-NX) pins.pdc
# for a design without pins: the clock on a primary clock pad (PCLKT*), every other port bit on a package pin in name order.
# Default LVCMOS33 on banks 0,1,2,6,7 (the wide-range banks; 3, 4, 5 stop at 1.8 V). Pads with a configuration, JTAG or D-PHY
# function are left free. ports.json: Yosys write_json of the RTL after hierarchy; iodb.json: Project Oxide database.
import json, re, sys

ports_json, top, iodb_json, package = sys.argv[1:5]
clock = sys.argv[5] if len(sys.argv) > 5 and sys.argv[5] else None
banks = [int(b) for b in (sys.argv[6] if len(sys.argv) > 6 else "0,1,2,6,7").split(",")]
io_type = sys.argv[7] if len(sys.argv) > 7 else "LVCMOS33"
mod = json.load(open(ports_json))["modules"][top]
db = json.load(open(iodb_json))
ip = db["packages"].index(package)
CONFIG = re.compile(r"^(DONE|INITN|JTAG_EN|PROGRAMN|TCK|TDI|TDO|TMS|MCLK|MCSN\w*|MISO|MOSI|MD\d|SCL|SDA|SCLK|SSI|SSO|SCSN|DPHY\w*)$")
free, clk_pad = [], []
for pad in db["pads"]:
	pin = pad["pins"][ip] if ip < len(pad["pins"]) else "-"
	if pin == "-" or pad.get("pio", -1) < 0 or pad.get("bank", -1) not in banks:
		continue
	if any(CONFIG.match(f) for f in pad["func"]):
		continue
	free.append(pin)
	if any(f.startswith("PCLKT") for f in pad["func"]):
		clk_pad.append(pin)
key = lambda p: (re.sub(r"\d+", "", p), int(re.sub(r"\D", "", p) or 0))
free.sort(key=key)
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
	out.append(f"ldc_set_location -site {{{p}}} [get_ports {{{b}}}]\nldc_set_port -iobuf {{IO_TYPE={io_type}}} [get_ports {{{b}}}]")
print("\n".join(out))
