# SPDX-License-Identifier: MPL-2.0
"""Virtex-7 fabric graph for the common weighted A* and mux decoder."""
from collections import defaultdict
from heapq import heappop, heappush

from open_virtex6_route import write

from open_virtex7_codec import DB, need

MUX = DB["mux"]
PASS = {wire: (dx, dy, source) for direction, dx, dy in
        (("W", -1, 0), ("E", 1, 0), ("S", 0, -1), ("N", 0, 1))
        for wire, source in DB["links"]["PASS_" + direction].items()}
BUFFERS = DB["buffers"]


def origin(x, y, wire, bounds=None):
    """Walk back across tile connectors. No edge reflections or bidirectional longs."""
    while wire in PASS or wire in BUFFERS:
        if wire.startswith(("LH", "LV")):
            return None
        if wire in BUFFERS:
            wire = BUFFERS[wire]
        else:
            dx, dy, wire = PASS[wire]
            x, y = x + dx, y + dy
            if bounds is not None and not bounds(x, y):
                return None
    return x, y, wire


def fanout():
    edges = defaultdict(list)
    for target, (_, choices) in MUX.items():
        if target.startswith(("LH", "LV", "IMUX_CLK", "IMUX_GFAN")):
            continue
        for wire, code in choices.items():
            if not code:
                continue
            start = origin(30, 80, wire)
            if not start or (start[2] not in MUX and not start[2].startswith("OUT[")):
                continue
            if start[2].startswith(("OUT[", "SNG", "DBL", "QUAD", "HEX", "IMUX_FAN[")):
                x, y, root = start
                edges[root].append((30 - x, 80 - y, target, wire))
    return edges


EDGES = fanout()


def connect(tree, sink, occupied, edges, resolve, _xmax, _ymax, bounds, holes, bins=None, reserved=()):
    """Weighted A* to one sink, with all existing branches as sources."""
    queue, prev = [], {}
    tx, ty, tw = sink
    # Straight Manhattan distance strands the search against a long CFG
    # or PCIe cutout. Include the cost of going around the nearest end.
    horizontal = [(l, r, b, t) for l, r, b, t in holes if b <= ty < t]
    vertical = [(l, r, b, t) for l, r, b, t in holes if l <= tx < r]

    def distance(x, y):
        dx, dy = abs(x-tx), abs(y-ty)
        for l, r, b, t in horizontal:
            if (x < l and tx >= r or tx < l and x >= r) and b <= y < t:
                dy = max(dy, min(y+ty-2*b+2, 2*t-y-ty))
        for l, r, b, t in vertical:
            if (y < b and ty >= t or ty < b and y >= t) and l <= x < r:
                dx = max(dx, min(x+tx-2*l+2, 2*r-x-tx))
        return dx+dy

    # For high fanout nets, seed from nearby branches first. Occupied
    # prevents re-entering the rest of the tree. Retry with all seeds on failure.
    seeds = tree
    if bins is not None and len(tree) > 128:
        nearby = [p for x in range(tx//4-1, tx//4+2) for y in range(ty//4-1, ty//4+2)
                  for p in bins.get((x, y), ())]
        if nearby:
            seeds = nearby
    for p in seeds:
        prev[p] = None
        heappush(queue, (distance(p[0], p[1]), 0, p))
    while queue and len(prev) < 120000:
        _, dist, node = heappop(queue)
        x, y, w = node
        for dx, dy, target, wire in edges(w, tw):
            xx, yy = x + dx, y + dy
            p = xx, yy, target
            if p in prev or p in occupied or not bounds(xx, yy):
                continue
            if p != sink and p in reserved:
                continue
            if target == tw and p != sink and target.startswith("IMUX") and not target.startswith("IMUX_FAN["):
                continue
            if resolve(xx, yy, wire) != node:
                continue
            prev[p] = node, wire
            if p == sink:
                while prev[p]:
                    tree.add(p)
                    if bins is not None:
                        bins[p[0]//4, p[1]//4].append(p)
                    parent, selection = prev[p]
                    occupied[p] = selection
                    p = parent
                return True
            near = distance(xx, yy)
            heappush(queue, (near + (dist + 1) * 0.85, dist + 1, p))
    if seeds is not tree:
        return False
    raise ValueError(f"cannot route to {tw} at X{tx}Y{ty}")


def route(drivers, loads, tiles, mux, graph, reserved=()):
    occupied = {}
    for net, sinks in sorted(loads.items(), key=lambda item: -len(item[1])):
        need(net in drivers, f"undriven net {net}")
        source = drivers[net]
        tree = {source}
        bins = None
        if len(sinks) > 128:
            bins = defaultdict(list)
            bins[source[0]//4, source[1]//4].append(source)
        for sink in sorted(sinks, key=lambda p: abs(p[0]-source[0]) + abs(p[1]-source[1])):
            if not connect(tree, sink, occupied, *graph, bins=bins, reserved=reserved):
                connect(tree, sink, occupied, *graph, reserved=reserved)
                bins.clear()
                for p in tree:
                    bins[p[0]//4, p[1]//4].append(p)
    for (x, y, w), source in occupied.items():
        bits, choices = mux[w]
        write(tiles, (x, y), bits, choices[source])
    return len(occupied)
