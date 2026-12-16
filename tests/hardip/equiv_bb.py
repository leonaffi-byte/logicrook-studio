#!/usr/bin/env python3
# equiv_bb.py <synth.json> <gate_named.v> > <gate_bb.v>   (formal check of the hard IP tests, tests/hardip/equiv.sh: scripts/equiv_bb.py
# with every hard IP cell instead of RAM, DSP and PLL) the hard cells stay black boxes in the equivalence check: each decompiled instance gets the name of the Yosys instance that
# drives the same (named) nets, so that `expose -evert` gives both sides the same cut ports, and their parameters
# (RAM contents, modes, DSP and PLL configuration) are compared here. Prints "BB ok <n>" or "BB FAIL ..." to stderr.
import json, re, sys

synth, gate = sys.argv[1], sys.argv[2]
CELLS = r"SMCCLK|RAM40_4K\w*|MAC16|PLL40_\w+|SPRAM256KA|WARMBOOT|HFOSC|LFOSC|RGBA_DRV|RGB_DRV|LED_DRV_CUR|I2C|SPI|LEDDA_IP|FILTER_50NS|IR400_DRV|IR500_DRV|BARCODE_DRV|IR_DRV|I2C_FIFO|IR_IP"
HARD = re.compile(r"SB_(%s)$" % CELLS)
j = json.load(open(synth))
top = [m for m, v in j["modules"].items() if v.get("attributes", {}).get("top")]
mod = j["modules"][top[0] if top else list(j["modules"])[0]]
bitnames = {}
for name, ni in mod["netnames"].items():
    bits = ni["bits"]
    for i, b in enumerate(bits):
        bitnames.setdefault(b, set()).add(name if len(bits) == 1 else "%s[%d]" % (name, i))
gold, gold_ports = {}, {}
for cname, c in mod["cells"].items():
    if HARD.match(c["type"]):
        nets = set()
        for p, bits in c["connections"].items():
            if c.get("port_directions", {}).get(p) == "output":
                for b in bits:
                    nets |= bitnames.get(b, set())
        gold[cname] = (c["type"], c["parameters"], nets)
        gold_ports[cname] = set(c["connections"])
# inputs Yosys leaves unconnected take their default value in the hardware (the bitstream ties them to a constant):
# such a gate connection is dropped if the constant is the default, so both sides leave the port open
DEFAULT1 = {"CE", "RCLKE", "WCLKE", "RE", "WE", "RESETB", "CHIPSELECT", "POWEROFF", "WREN"}
# outputs of the hard cells: one Yosys leaves open is dropped on the gate side too (a gate net it drove becomes
# undriven, so the proof fails if the bitstream used it)
OUTPUTS = {"RDATA", "O", "CO", "ACCUMCO", "SIGNEXTOUT", "DATAOUT", "LOCK", "SDO", "PLLOUTCORE", "PLLOUTGLOBAL",
           "PLLOUTCOREA", "PLLOUTCOREB", "PLLOUTGLOBALA", "PLLOUTGLOBALB", "CLKHF", "CLKLF", "RGB0", "RGB1", "RGB2", "IRLED", "IRLED1", "IRLED2", "BARCODE",
           "FILTEROUT", "PWMOUT0", "PWMOUT1", "PWMOUT2", "LEDDON", "SBACKO", "I2CIRQ", "I2CWKUP", "SPIIRQ", "SPIWKUP", "SCLO", "SCLOE", "SDAO", "SDAOE",
           "SO", "SOE", "MO", "MOE", "SCKO", "SCKOE", "ACKO", "SRWO", "TXFIFOAEMPTY", "TXFIFOEMPTY", "TXFIFOFULL", "RXFIFOAFULL", "RXFIFOFULL", "RXFIFOEMPTY",
           "MRDCMPL", "IROUT", "BUSY", "DRDY", "ERR"} | {"%s%d" % (p, i) for p, n in (("SBDATO", 8), ("DATO", 10), ("RDATA", 8), ("MCSNO", 4), ("MCSNOE", 4)) for i in range(n)}


def open_default(port, val):
    v = val.strip()
    bits = re.findall(r"1'b([01])", v)
    if not bits or re.sub(r"[{}\s,]|1'b[01]", "", v):
        return False  # not a constant
    want = "1" if port in DEFAULT1 else "0"
    return all(b == want for b in bits)


def norm(v):
    if isinstance(v, int):
        return v
    v = str(v).strip()
    m = re.match(r"(\d+)'([bhd])([0-9a-fA-FxXzZ_]+)$", v)
    if m:
        return int(m.group(3).replace("_", ""), {"b": 2, "h": 16, "d": 10}[m.group(2)])
    if re.match(r"^[01]+$", v) and len(v) > 1:
        return int(v, 2)
    if re.match(r"^\d+$", v):
        return int(v)
    m = re.match(r'^"?0b([01]+)"?$', v)
    if m:
        return int(m.group(1), 2)
    return v.strip('"')


def same(g, v):
    # Yosys writes x for undefined bits (e.g. uninitialised RAM): they match anything
    if isinstance(g, str) and re.match(r"^[01xX]+$", g) and "x" in g.lower():
        b = norm(v)
        if not isinstance(b, int):
            return False
        return all(c in "xX" or int(c) == (b >> i) & 1 for i, c in enumerate(reversed(g)))
    return norm(g) == norm(v)


text = open(gate).read()
pat = re.compile(r"\b(SB_(?:%s))(?: #\((.*?)\))? (\S+) \((.*?)\);" % CELLS, re.S)
errors, renamed = [], 0
used = set()


def fix(m):
    global renamed
    typ, params, inst, conns = m.group(1), m.group(2) or "", m.group(3), m.group(4)
    nets = set(re.findall(r"\\(\S+) ", conns))
    cand = [g for g, (t, _, gn) in gold.items() if t == typ and gn & nets and g not in used]
    if not cand and len([g for g, v in gold.items() if v[0] == typ]) == 1 and len(re.findall(r"\b%s(?: #\(| \S+ \()" % typ, text)) == 1:
        cand = [g for g, v in gold.items() if v[0] == typ]  # the only one of its type on both sides (e.g. a PLL)
    if len(cand) != 1:
        errors.append("%s %s: %d Yosys instances with its nets" % (typ, inst, len(cand)))
        return m.group(0)
    g = cand[0]
    used.add(g)
    gp = gold[g][1]
    for pm in re.finditer(r"\.(\w+)\(([^()]*)\)", params):
        k, v = pm.group(1), pm.group(2)
        if k in gp and not same(gp[k], v):
            errors.append("%s %s: parameter %s %s (bitstream) != %s (Yosys)" % (typ, g, k, v, gp[k]))
    kept = []
    for cm in re.finditer(r"\.(\w+)\(([^()]*)\)", conns):
        k, v = cm.group(1), cm.group(2)
        if k not in gold_ports[g]:
            if open_default(k, v) or k in OUTPUTS:
                continue
            # the PLL latches its input only with ENABLE_ICEGATE (UL1K: the pin's wire is shared with an IO)
            if k == "LATCHINPUTVALUE" and same(gold[g][1].get("ENABLE_ICEGATE", "0"), "0"):
                continue
            errors.append("%s %s: port %s is %s, Yosys leaves it open (default)" % (typ, g, k, v))
        kept.append(cm.group(0))
    renamed += 1
    # the current reference between these is a dedicated wire, not in the bitstream's routing
    if typ in ("SB_RGB_DRV", "SB_IR_DRV", "SB_LED_DRV_CUR"):
        kept.append({"SB_RGB_DRV": ".RGBPU(ledpu_wire)", "SB_IR_DRV": ".IRPU(ledpu_wire)", "SB_LED_DRV_CUR": ".LEDPU(ledpu_wire)"}[typ])
    return "%s %s\\%s  (\n  %s\n);" % (typ, "#(%s) " % params if params else "", g, ",\n  ".join(kept))


out = pat.sub(fix, text)
# a 1-bit vector port (input [0:0] din) stays "din" in Yosys, the bitstream's pin is "din[0]" (pcf)
for name, p in mod["ports"].items():
    if len(p["bits"]) == 1:
        off = mod["netnames"].get(name, {}).get("offset", 0)
        out = re.sub(r"\\%s\[%d\](?= )" % (re.escape(name), off), lambda m: "\\" + name, out)
for g in gold:
    if g not in used:
        errors.append("%s %s: not found in the bitstream" % (gold[g][0], g))
sys.stdout.write(out)
sys.stderr.write(("BB ok %d" % renamed) if not errors else ("BB FAIL " + "; ".join(errors[:5])))
sys.stderr.write("\n")
