#!/usr/bin/env python3
# ecp5_wrap.py <ports.json> <top> <gate_raw.v> <clock>   (ECP5) wraps the module "gate_raw" that Trellis' ecp_vlog
# decompiled from a bitstream (ports named after the LPF: "\din[0]$O" pad to fabric, "\dout[0]$I" fabric to pad; the
# clock enters at a clock buffer output "R..._DCC..$CLKO", driven by what the "// dcc" lines from ecp_vlog_run.py name: a pad,
# or a net of the decompiled module) in a module <top> with the RTL's ports, so that the same testbench drives the RTL and
# the bitstream. With "// pad" lines (ECP5): every output and inout bit is a pad as the bitstream sets it: driven from its data (I, or
# IOLDO when the IOLOGIC feeds it) unless its enable (T, or IOLTO) is high, never driven when its type is INPUT; the read-back of an inout is the wire itself.
import json, re, sys

ports_json, top, gate_raw, clock = sys.argv[1:5]
mod = json.load(open(ports_json))["modules"][top]
text = open(gate_raw).read()
gport = {}
for m in re.finditer(r"^\s*(input|output|inout) wire (\S+)\s*,?\s*$", text.split("module gate_raw(", 1)[1].split(");", 1)[0], re.M):
    gport[m.group(2).lstrip("\\")] = m.group(1)
dcc = dict(re.findall(r"^// dcc (\S+) (\S+)$", text, re.M))
pads = {}
for m in re.finditer(r"^// pad (\{.*\})$", text, re.M):
    r = json.loads(m.group(1))
    pads[r["pad"]] = r
decl, conn, inputs, assigns = [], [], {}, []


def pad_of(bit):
    return pads.get(bit) or pads.get(bit + "[0]")


for name, port in mod["ports"].items():
    w = len(port["bits"])
    for i in range(w):
        b = name if w == 1 else f"{name}[{i}]"
        inputs[b] = b
        inputs[b + "[0]"] = b


def net(root):
    """a driver of a pad as an expression in the wrapper: the wire of another pad, or a net inside the decompiled module"""
    if root.endswith("$O") and root[:-2] in inputs:
        return inputs[root[:-2]]
    return f"gate_raw_i.\\{root} "


for name, port in mod["ports"].items():
    w = len(port["bits"])
    d = port["direction"]
    decl.append(f"{d} {'' if w == 1 else f'[{w-1}:0] '}{name}")
    for i in range(w):
        b = name if w == 1 else f"{name}[{i}]"
        cands = [b + "[0]", b] if w == 1 else [b]
        po = next((f"{c}$O" for c in cands if f"{c}$O" in gport), None)
        if (d == "input" or (pads and d == "inout")) and po:
            conn.append(f".\\{po} ({b})")
        elif d == "input" and name != clock:
            print(f"// note: input {b} is not used by the bitstream", file=sys.stderr)
        if d == "input":
            continue
        pad = pad_of(b)
        if not pads:	# no pad lines: the families that do not have them yet
            p = f"{b}$I"
            if p in gport:
                conn.append(f".\\{p} ({b})")
            elif d == "output":
                sys.exit(f"output {b}: no port {p} in the decompiled module")
            continue
        if pad is None or pad.get("open"):	# not driven in the bitstream (the complement of a differential pair): if the RTL drives it, the trace shows
            print(f"// note: {d} {b} has no pad in the bitstream", file=sys.stderr)
            continue
        if pad.get("multi"):
            sys.exit(f"{d} {b}: several drivers on {pad['multi']}")
        if pad["base"].startswith("INPUT"):
            continue	# never driven, as an input-only pad cannot be
		# who feeds the pad: nextpnr writes the IOLOGIC muxes in the PIC tile
        c = pad["cfg"]
        data = pad.get("IOLDO") if any(c.get(k) == "IOLDO" for k in ("DATAMUX_ODDR", "DATAMUX_OREG", "DATAMUX_MDDR")) else pad.get("I")
        en = pad.get("IOLTO") if c.get("TRIMUX_TSREG") == "IOLTO" or pad.get("tshx2") else pad.get("T")
        if data is None:
            sys.exit(f"{d} {b}: nothing drives its pad in the bitstream")
        assigns.append(f"\tassign {b} = {net(en) + ' === 1' + chr(39) + 'b1 ? 1' + chr(39) + 'bz : ' if en else ''}{net(data)};")
wires = []
for p, d in gport.items():	# clocks enter at clock buffers (the main clock also at its pad, if used as data)
    if d == "input" and re.search(r"DCC\w*\$CLKO$", p):
        root = dcc.get(p, "")
        if root.endswith("$O") and root[:-2] in inputs:
            conn.append(f".\\{p} ({inputs[root[:-2]]})")
        elif root and not root.endswith("$O"):	# a net of the decompiled module: a clock made by logic
            wires.append(f"\twire c{len(wires)} = gate_raw_i.\\{root} ;")
            conn.append(f".\\{p} (c{len(wires) - 1})")
        else:
            conn.append(f".\\{p} ({clock})")
print(f"module {top}({', '.join(decl)});")
print("\n".join(wires + ["\tgate_raw gate_raw_i(" + ",\n\t\t".join(conn) + ");"] + assigns))
print("endmodule")
