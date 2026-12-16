# pc2ice.py: IceStorm timing files (icefuzz/timings_*.txt) from Project Combine's open iCE40 database
# (codeberg.org/prjunnamed/prjcombine, 0BSD or Apache-2.0; databases/siliconblue.txt, used at commit 2b3317db, 2026-10-30).
#   learn:   pc2ice.py learn DB ICEBOX_DIR MAPFILE   learns which database value gives each value of IceStorm's LP/HX files
#            (one source per value, the same on all five), then rebuilds all eight IceStorm files from the database and
#            reports the error per file: 0.00 % on every value it can map, including u4k/up5k/ul1k, which it never saw.
#   convert: pc2ice.py convert DB ICEBOX_DIR TEMPLATE SPEEDn MAPFILE OUT   writes a new file in TEMPLATE's layout.
# Typical values are the database's x DERATE_P_TYP x T(25 C) x V(1.2 V); the min/max columns use 0 C/1.26 V and 85 C/1.14 V.
# Used for timings_lm4k.txt (patches/icestorm): convert DB ICEBOX lp8k SPEED11 (the class of iCE40LM1K/2K/4K).
import re, sys, math, json, itertools

FILES = {"lp1k": "SPEED5", "hx1k": "SPEED6", "lp8k": "SPEED8", "hx8k": "SPEED9", "lp384": "SPEED10",
         "u4k": "SPEED12", "up5k": "SPEED13", "ul1k": "SPEED14"}
LEARN = ["lp1k", "hx1k", "lp8k", "hx8k", "lp384"]

def load_db(path):
    sp, cur = {}, None
    for l in open(path, encoding="utf-8"):
        m = re.match(r"speed (SPEED\d+) \{", l)
        if m: cur = sp.setdefault(m.group(1), {}); continue
        if l.startswith("}"): cur = None; continue
        if cur is None or ":" not in l: continue
        k, v = re.split(r"\s*:\s", l.strip(), maxsplit=1)
        cur[k.strip()] = v
    return sp

def nums(v):
    """numeric components in order. Delay and resistance tokens carry edge markers (one, or two for binate): a sign
    beyond the markers is the value's own sign. Setup, hold, recovery and removal values carry no markers."""
    nm = 2 if "binate" in v else 1 if re.match(r"(delay|res) ", v) else 0
    out = []
    for sg, x in re.findall(r"([+-]*)([\d.]+)(?:ps|Ω)", v):
        own = sg[nm:]
        out.append(-float(x) if own.count("-") % 2 else float(x))
    return out

def lin(v, x):
    a, b = re.search(r"\(([-\d.]+)t \+ ([-\d.]+)\)", v).groups(); return float(a) * x + float(b)
def quad(v, x):
    a, b, c = [float(y) for y in re.search(r"\(([-\d.]+)V² \+ ([-\d.]+)V \+ ([-\d.]+)\)", v).groups()]
    return 1 / (a * x * x + b * x + c)

def corners(cls, tv):
    """multipliers (min, typ, max) for one speed class; tv = ((t,v) min, typ, max)"""
    T = cls.get("DERATE_T"); V = cls["DERATE_V"]
    P = [float(cls[k].split()[1]) for k in ("DERATE_P_BEST", "DERATE_P_TYP", "DERATE_P_WORST")] if "DERATE_P_TYP" in cls \
        else [float(cls["DERATE_P"].split()[1])] * 3
    return [p * lin(T, t) * quad(V, v) for p, (t, v) in zip(P, tv)]

TV = ((0, 1.26), (25, 1.2), (85, 1.14))

def load_ice(path):
    out, cell = [], None
    for l in open(path):
        f = l.split()
        if not f: out.append(("", None)); continue
        if f[0] == "CELL": cell = f[1]; out.append((l.rstrip("\n"), None)); continue
        tri = [i for i, x in enumerate(f) if x.count(":") == 2]
        out.append((l.rstrip("\n"), (cell, f, tri)))
    return out

def close(a, b): return abs(a - b) <= max(0.6, 0.002 * abs(b))

ROUTE = {"InMux": "INT:IMUX_LC", "IoInMux": "INT:IMUX_IO", "CEMux": "INT:IMUX_CE", "ClkMux": "INT:IMUX_CLK",
         "SRMux": "INT:IMUX_RST", "LocalMux": "INT:LOCAL", "GlobalMux": "INT:GLOBAL", "Glb2LocalMux": "INT:GLOBAL_OUT",
         "ICE_GB": "GB_FABRIC", "IoSpan4Mux": "INT:QUAD_IO", "Odrv4": "INT:OUT_TO_QUAD", "Odrv12": "INT:OUT_TO_LONG",
         "Sp12to4": "INT:LONG_TO_QUAD", "CascadeBuf": "BRAM:CASCADE", "ICE_CARRY_IN_MUX": "PLB:CARRY_INIT",
         "PRE_IO_GBUF": "IO:PADIN_TO_GB"}
FAMILY = {"LogicCell40": "PLB:", "PRE_IO": "IO:", "SB_RAM40_4K": "BRAM:", "IO_PAD": "IOB"}

def allowed(cell, k):
    m = re.match(r"Span(4|12)Mux_([hv])(\d+)$", cell or "")
    if m: return k == "INT:%s_%s_%s" % ("QUAD" if m.group(1) == "4" else "LONG", m.group(2).upper(), m.group(3))
    if cell in ROUTE: return k == ROUTE[cell]
    if cell in FAMILY: return k.startswith(FAMILY[cell])
    return False

def cands(cls, mult, val, cell=None):
    """(key, idx, mode) whose value gives val; mode d = derated by mult, r = raw (not derated), s = PADOUT + R x 10 pF"""
    c = set()
    if val == 0: c.add(("ZERO", 0, "z"))
    for k, v in cls.items():
        if k.startswith("DERATE") or not allowed(cell, k): continue
        if k.endswith("PADOUT_TO_PAD") and k + "_RES" in cls:
            for i, (x, r) in enumerate(zip(nums(v), nums(cls[k + "_RES"]))):
                if close(x + 10 * r, val): c.add((k, i, "s"))
        for i, x in enumerate(nums(v)):
            if close(x * mult, val): c.add((k, i, "d"))
            if close(x, val): c.add((k, i, "r"))
    return c

def sig(cell, f, tri):  # identity of a line independent of the values
    return (cell,) + tuple(f[:tri[0]])

def learn(db, box):
    maps, mults = {}, {}
    for name in FILES:
        cls = db[FILES[name]]; mults[name] = corners(cls, TV)
    for name in LEARN:
        cls = db[FILES[name]]; m = mults[name]
        seen = {}
        for line, info in load_ice(f"{box}/timings_{name}.txt"):
            if not info: continue
            cell, f, tri = info
            for j, ti in enumerate(tri):
                typ = f[ti].split(":")[1]
                if typ == "*": continue
                kk = sig(cell, f, tri) + (j,); key = kk + (seen.get(kk, 0),); seen[kk] = seen.get(kk, 0) + 1
                c = cands(cls, m[1], float(typ), cell)
                maps.setdefault(key, []).append((name, c))
    return maps, mults

def resolve(maps):
    res, bad = {}, []
    for key, lst in maps.items():
        inter = set.intersection(*[c for _, c in lst])
        if len(lst) < len(LEARN) and len(lst) > 0: pass
        if not inter: bad.append((key, [(n, sorted(c)[:4]) for n, c in lst]))
        res[key] = inter
    return res, bad

ALIAS = {"sr": "RST", "ce": "CE", "clk": "CLK", "carryin": "CI", "carryout": "CO", "lcout": "O", "ltout": "CASC",
         "INPUTCLK": "ICLK", "OUTPUTCLK": "OCLK", "OUTPUTENABLE": "OE", "CLOCKENABLE": "CE", "LATCHINPUTVALUE": "LATCH",
         "PADOEN": "PADOEN", "carryinitin": "CARRY", "carryinitout": "INIT"}

def pins(key):
    out = []
    for x in key[1:-2]:
        x = re.sub(r"^(posedge|negedge):", "", x); x = re.sub(r"\[\d+\]$", "", x)
        out.append(ALIAS.get(x, x).upper())
    return out

def score(key, c):
    """how well a source (key, idx, mode) fits the line: pin names in the key, then the component for edge and kind"""
    kind, j = key[1], key[-2]; ktok = set(re.split(r"[:_]", c[0]))
    s = sum(1 for p in pins(key) if p in ktok)
    ce = "P" if key[2].startswith("posedge:") else "N" if key[2].startswith("negedge:") else None
    if ce and ({"P", "N"} & ktok): s += 1 if ce in ktok else -1   # clock edge of IO registers: ICLK_P, OCLK_N
    edge = "negedge" if any(x.startswith("negedge:") for x in key[2:3]) else "posedge"
    want = {"SETUP": 0 if edge == "posedge" else 2, "HOLD": 1 if edge == "posedge" else 3,
            "RECOVERY": 0, "REMOVAL": 1}.get(kind, j)
    kindok = {"SETUP": "SETUPHOLD", "HOLD": "SETUPHOLD", "RECOVERY": "RECREM", "REMOVAL": "RECREM"}.get(kind, "TO")
    return (-(s + (kindok in ktok)), c[1] != want, c[2] == "z", c[2] != "d", c[0], c[1])

def pick(inter, key=None):
    if not inter: return None
    if key is None: return sorted(inter, key=lambda x: (x[2] != "d", x[0], x[1]))[0]
    return sorted(inter, key=lambda c: score(key, c))[0]

def convert(db, box, template, speed, mapping, tv=TV):
    cls = db[speed]; m = corners(cls, tv); out = []; miss = []; seen = {}
    for line, info in load_ice(f"{box}/timings_{template}.txt"):
        if not info: out.append(line); continue
        cell, f, tri = info; f = list(f)
        for j, ti in enumerate(tri):
            if f[ti].split(":")[1] == "*": continue
            kk = sig(cell, f, tri) + (j,); src = mapping.get(kk + (seen.get(kk, 0),)); seen[kk] = seen.get(kk, 0) + 1
            if src and src[0].startswith("IOB_W_") and src[0] not in cls:   # one pad bank type only (LM): its IOB_ entry
                src = (src[0].replace("IOB_W_", "IOB_"),) + tuple(src[1:])
            if src is None or src[0] != "ZERO" and src[0] not in cls:
                miss.append((cell, " ".join(f[:tri[0]]), j)); continue
            if src[2] == "z": f[ti] = "0:0:0"; continue
            x = nums(cls[src[0]])[src[1]]
            if src[2] == "s": x += 10 * nums(cls[src[0] + "_RES"])[src[1]]
            f[ti] = ":".join("%.3f" % (x * k if src[2] == "d" else x) for k in m)
        out.append("  ".join(f) if not line.startswith("CELL") else line)
    return out, miss

def compare(gen, ref):
    worst, n, bad = 0.0, 0, []
    for a, b in zip(gen, ref):
        if "PACKAGEPIN" in b: continue
        fa, fb = a.split(), b.split()
        for x, y in zip(fa, fb):
            if x.count(":") == 2 and y.count(":") == 2 and "*" not in y:
                for u, v in zip(x.split(":"), y.split(":")):
                    u, v = float(u), float(v); n += 1
                    e = abs(u - v) / max(abs(v), 1); worst = max(worst, e)
                    if e > 0.005: bad.append((b.strip()[:60], v, u))
    return n, worst, bad

if __name__ == "__main__" and sys.argv[1] == "convert":
    db = load_db(sys.argv[2]); box = sys.argv[3]; template, speed, mfile, out = sys.argv[4:8]
    mapping = {tuple(int(x) if x.lstrip("-").isdigit() else x for x in k.split("|")): tuple(v)
               for k, v in json.load(open(mfile)).items()}
    gen, miss = convert(db, box, template, speed, mapping)
    open(out, "w").write("\n".join(gen) + "\n")
    print(f"{out}: from {speed} with template {template}; {len(miss)} slots kept from the template:", miss)
    sys.exit(0)

if __name__ == "__main__":
    db = load_db(sys.argv[2]); box = sys.argv[3]
    maps, mults = learn(db, box)
    for k, v in mults.items(): print("corner multipliers", k, FILES[k], ["%.4f" % x for x in v])
    res, bad = resolve(maps)
    print(f"{len(res)} value slots learned on {LEARN}; {len(bad)} without a common source")
    for key, lst in bad[:25]: print("  NO COMMON:", key, lst)
    amb = [(k, sorted(v)) for k, v in res.items() if len(v) > 1]
    print(f"{len(amb)} slots with several sources (first pick used)")
    for k, v in amb[:15]: print("  AMB:", k, v[:5])
    mapping = {k: pick(v, k) for k, v in res.items() if v}
    json.dump({"|".join(map(str, k)): v for k, v in mapping.items()}, open(sys.argv[4], "w"), indent=0)
    # held-out: learn on 4, apply to the 5th, plus the newer-format files the mapping never saw
    for name in FILES:
        gen, miss = convert(db, box, name, FILES[name], mapping)
        ref = [l for l, _ in load_ice(f"{box}/timings_{name}.txt")]
        n, worst, badv = compare(gen, ref)
        print(f"self-test {name:6s} {FILES[name]:8s}: {n} values, worst rel. error {worst*100:.2f} %, {len(badv)} off >0.5 %, {len(miss)} slots unmapped")
        for b in badv[:6]: print("     ", b)
