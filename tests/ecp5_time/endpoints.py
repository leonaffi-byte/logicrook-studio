#!/usr/bin/env python3
# endpoints.py <ref.report.json> <ref.json> <timer.json> [name]   every endpoint of the design, not only the critical path: nextpnr's arrival time at each
# flip-flop, RAM, multiplier and I/O input (--report with --detailed-timing-report; bel of each cell from --write) against the timer's, per launch domain.
# Prints the number compared, how many differ by more than 2 ps, the worst, and the endpoints only one side has. Exit 1 on any difference.
import json, re, sys

PORT_SLICE = {"DI": "DI{i}", "M": "M{i}", "WD": "WD{i}"}


def pin_name(cell, port):
    """Trellis' node name of a nextpnr cell port: R<y>C<x>_<bel>$<pin>"""
    x, y, bel = cell["attributes"]["NEXTPNR_BEL"].split("/")
    m = re.fullmatch(r"(SLICE[A-D])\.(K|FF)([01])", bel)
    if m:
        bel, i = m.group(1), m.group(3)
        port = PORT_SLICE.get(port, port).format(i=i)
    return f"R{y[1:]}C{x[1:]}_{bel}${port}"


def main():
    rep = json.load(open(sys.argv[1]))
    cells = next(iter(json.load(open(sys.argv[2]))["modules"].values()))["cells"]
    tm = json.load(open(sys.argv[3]))
    name = sys.argv[4] if len(sys.argv) > 4 else sys.argv[3]
    ref = {}
    for net in rep["detailed_net_timings"]:
        for e in net["endpoints"]:
            ref.setdefault(pin_name(cells[e["cell"]], e["port"]), set()).add(round(e["delay"][1] * 1000))
    ours = {n: {round(a) for a in d["arrival"].values()} for n, d in tm["endpoints"].items() if d["arrival"]}
    both = ref.keys() & ours.keys()
    worst, bad = 0, []
    for n in both:
        a, b = sorted(ref[n]), sorted(ours[n])
        d = max(abs(x - y) for x, y in zip(a, b)) if len(a) == len(b) else 10 ** 6
        worst = max(worst, d)
        if d > 2:
            bad.append((d, n, a, b))
    only_ref, only_ours = sorted(ref.keys() - ours.keys()), sorted(ours.keys() - ref.keys())
    print(f"{name}: {len(both)} endpoints compared, {len(bad)} differ by more than 2 ps, worst {worst} ps; only in nextpnr {len(only_ref)}, only in the timer {len(only_ours)}")
    for d, n, a, b in sorted(bad, reverse=True)[:10]:
        print(f"  {n}: nextpnr {a}, timer {b}")
    if only_ref:
        print("  only in nextpnr:", only_ref[:10])
    if only_ours:
        print("  only in the timer:", only_ours[:10])
    return 1 if bad or only_ref or only_ours else 0


sys.exit(main())
