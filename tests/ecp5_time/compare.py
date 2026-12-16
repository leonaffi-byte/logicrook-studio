#!/usr/bin/env python3
# compare.py <timer.json> <nextpnr log> [name]   one line: the timer's fmax and critical path against nextpnr's own report (the last,
# post-routing report in the log): fmax, path delay, logic / routing split, the other launch -> capture pairs, and the sequence of
# routing delays along the critical path. Exit 1 if fmax differs by more than 2 %.
import json, re, sys


def parse_log(path):
    """nextpnr's last timing report: fmax per clock, its critical path (segments), max delays of the other pairs"""
    fmax, delays, paths, cur = {}, {}, {}, None
    for line in open(path, errors="replace"):
        m = re.match(r"(?:Info|Warning): Max frequency for clock '(.*)': ([\d.]+) MHz", line)	# Warning: below the target
        if m:
            fmax[m.group(1)] = float(m.group(2))
            continue
        m = re.match(r"Info: Max delay (.*?)\s*-> (.*?)\s*: ([\d.]+) ns", line)
        if m:
            delays[m.group(1).strip(), m.group(2).strip()] = float(m.group(3))
            continue
        m = re.match(r"Info: Critical path report for (clock|cross-domain path) (.*):", line)
        if m:
            cur = paths[m.group(2)] = {"seg": [], "logic": None, "routing": None}
            continue
        if cur is not None:
            m = re.match(r"Info:\s+(clk-to-q|logic|routing|setup|clk-skew)\s+(-?[\d.]+)\s+(-?[\d.]+) (.*)", line)
            if m:
                cur["seg"].append((m.group(1), float(m.group(2)), m.group(4).strip()))
                continue
            m = re.match(r"Info: ([\d.]+) ns logic, ([\d.]+) ns routing", line)
            if m:
                cur["logic"], cur["routing"] = float(m.group(1)), float(m.group(2))
                cur = None
    return fmax, delays, paths


def main():
    res = json.load(open(sys.argv[1]))
    fmax, delays, paths = parse_log(sys.argv[2])
    name = sys.argv[3] if len(sys.argv) > 3 else sys.argv[1]
    rc = 0
    clocks = sorted(res["fmax"].values(), key=lambda c: c["mhz"])
    if len(clocks) != len(fmax):
        print(f"{name}: {len(clocks)} clocks in the bitstream, {len(fmax)} in the log")
        rc = 1
    if not clocks or not fmax:
        print(f"{name}: no fmax to compare")
        return 1
    c, (nclk, nf) = clocks[0], min(fmax.items(), key=lambda kv: kv[1])
    d = c["mhz"] / nf - 1
    if abs(d) > 0.02:
        rc = 1
    # the clocks' names differ between the two: compare by rank
    for x, y in list(zip(clocks, sorted(fmax.values())))[1:]:
        print(f"{name}: next clock: timer {x['mhz']:.2f} MHz, nextpnr {y:.2f} MHz ({(x['mhz'] / y - 1) * 100:+.2f} %)")
        if abs(x["mhz"] / y - 1) > 0.02:
            rc = 1
    s = c["split"]
    tl, tr = (s["clk-to-q"] + s["logic"] + s["carry"] + s["setup"]) / 1000, s["routing"] / 1000
    key = next((k for k in paths if nclk in k and "->" not in k.replace("posedge -> posedge", "")), None)
    p = paths.get(key, {})
    print(f"{name}: timer {c['mhz']:.2f} MHz, nextpnr {nf:.2f} MHz ({d * 100:+.2f} %); path {c['ps'] / 1000:.3f} ns: timer "
          f"{tl:.2f} logic + {tr:.2f} routing (of which carry {s['carry'] / 1000:.2f}), nextpnr {p.get('logic')} + {p.get('routing')}")
    # routing along the critical path, one number per net
    t, cur = [], None
    for a in c["path"]:
        if a["kind"] == "routing":
            cur = (cur or 0) + a["ps"]
        else:
            if cur is not None:
                t.append(cur / 1000)
            cur = None
    if cur is not None:
        t.append(cur / 1000)
    n = [x[1] for x in p.get("seg", []) if x[0] == "routing" and x[1] > 0]	# nextpnr has more nets of 0: inside a carry chain, half slices
    t = [x for x in t if x > 0.004]
    same = len(t) == len(n) and all(abs(a - b) < 0.011 for a, b in zip(t, n))
    print(f"  routing per net on the critical path: {'the same' if same else 'DIFFERS'} ({len(n)} nets)")
    if not same:
        print(f"  routing per net differs (or another path of the same length): timer {[round(x, 2) for x in t]}, nextpnr {n}")
    # the other pairs (names differ: map by <async> and posedge / negedge only)
    for pr in res["pairs"]:
        la, ca = re.sub(r"(posedge|negedge) .*", r"\1", pr["launch"]), re.sub(r"(posedge|negedge) .*", r"\1", pr["capture"])
        m = [v for (x, y), v in delays.items() if re.sub(r"(posedge|negedge) .*", r"\1", x) == la and re.sub(r"(posedge|negedge) .*", r"\1", y) == ca]
        ref = f"{max(m):.2f}" if m else "not reported"
        if len(clocks) > 1:	# the clocks' names differ between the two: only the largest of each kind of pair is comparable
            ref += " (largest over its clocks)"
        print(f"  {pr['launch']} -> {pr['capture']}: timer {pr['ps'] / 1000:.2f} ns, nextpnr {ref}")
    return rc


sys.exit(main())
