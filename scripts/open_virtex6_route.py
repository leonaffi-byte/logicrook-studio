# SPDX-License-Identifier: MPL-2.0
"""Virtex-6 unidirectional single, double and quad wires and active-mux readback."""
from collections import defaultdict
from functools import lru_cache
from heapq import heappop, heappush

from open_virtex6_codec import DB, need

MUX = DB["mux"]
PASS = {wire: (dx, dy, source) for direction, dx, dy in
        (("W", -1, 0), ("E", 1, 0), ("S", 0, -1), ("N", 0, 1))
        for wire, source in DB["links"]["PASS_" + direction].items()}
BUFFERS = DB["buffers"]


def field(value, bits):
    n = 0
    for b in bits:
        n = n * 2 + ((value >> (~b if b < 0 else b) ^ (b < 0)) & 1)
    return n


def write(tiles, xy, bits, value):
    need(0 <= value < 1 << len(bits), "field overflow")
    v = tiles.get(xy, 0)
    for b in reversed(bits):
        level = (value & 1) ^ (b < 0)
        b = ~b if b < 0 else b
        v = v & ~(1 << b) | level << b
        value >>= 1
    if v:
        tiles[xy] = v
    else:
        tiles.pop(xy, None)


def origin(x, y, wire, bounds=None):
    """Walk back across tile connectors. No edge reflections or bidirectional longs."""
    while wire in PASS or wire in BUFFERS:
        if wire.startswith(("LH[", "LV[")):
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
            if start and start[2].startswith(("OUT[", "SNG", "DBL", "QUAD", "IMUX_FAN[")):
                x, y, root = start
                edges[root].append((30 - x, 80 - y, target, wire))
    return edges


EDGES = fanout()


def fabric(chip, edges, resolve):
    # Exclude GT edges and the configuration and PCIe holes, including its perimeter.
    cols, height = chip["cols"], chip["height"]
    xmin = int(cols[0] == "gt")
    xmax = len(cols)-1-int(cols[-1] == "gt")
    holes = {(x, y) for l, r, b, t in chip["holes"] for x in range(l, r) for y in range(b, t)}

    def bounds(x, y):
        return xmin <= x <= xmax and 0 <= y < height and (x, y) not in holes

    def back(x, y, wire):
        return resolve(x, y, wire, bounds)

    # Most IMUXes are terminal. Avoid visiting unrelated endpoints on every expansion.
    @lru_cache(maxsize=8192)
    def outgoing(w, sink):
        return [e for e in edges[w] if e[2] == sink or not e[2].startswith("IMUX")
                or e[2].startswith("IMUX_FAN[")]

    return outgoing, back, xmax, height-1, bounds, bool(holes)


def connect(tree, sink, occupied, edges, resolve, xmax, ymax, bounds, holes, bins=None):
    """Weighted A* to one sink, with all existing branches as sources."""
    queue, prev = [], {}
    tx, ty, tw = sink
    # Block designs can put data pins across the configuration rectangle.
    # Only a hole separating this sink from the opposite side adds travel.
    walls = [(l, r, b, t) for l, r, b, t in holes if b <= ty < t and (tx < l or tx >= r)] \
        if isinstance(holes, tuple) else ()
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
        heappush(queue, (abs(p[0]-tx) + abs(p[1]-ty), 0, p))
    while queue and len(prev) < 120000:
        _, dist, node = heappop(queue)
        x, y, w = node
        for dx, dy, target, wire in edges(w, tw):
            xx, yy = x + dx, y + dy
            p = xx, yy, target
            if p in prev or p in occupied or not bounds(xx, yy):
                continue
            if target == tw and p != sink and target.startswith("IMUX") and not target.startswith("IMUX_FAN["):
                continue
            if (holes or xx < 8 or xx > xmax-8 or yy < 8 or yy > ymax-8) and resolve(xx, yy, wire) != node:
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
            near = abs(xx-tx) + abs(yy-ty)
            if walls:
                for l, r, b, t in walls:
                    if b <= yy < t and (xx < l <= r <= tx or tx < l <= r <= xx):
                        near += 2*min(min(ty, yy)-b+1, t-max(ty, yy))
            heappush(queue, (near + (dist + 1) * 0.85, dist + 1, p))
    if seeds is not tree:
        return False
    raise ValueError(f"cannot route to {tw} at X{tx}Y{ty}")


def route(drivers, loads, tiles, mux, graph):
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
            if not connect(tree, sink, occupied, *graph, bins=bins):
                connect(tree, sink, occupied, *graph)
                bins.clear()
                for p in tree:
                    bins[p[0]//4, p[1]//4].append(p)
    for (x, y, w), source in occupied.items():
        bits, choices = mux[w]
        write(tiles, (x, y), bits, choices[source])
    return len(occupied)


def trace(tiles, drivers, loads, expected, mux=MUX, resolve=origin):
    """Decode selected muxes without the router's path list. Account for every set bit."""
    sources = {v: k for k, v in drivers.items()}
    need(len(drivers) == len(sources), "overlapping sources")
    found = {}
    for net, sinks in loads.items():
        for sink in sinks:
            p, seen = sink, set()
            while p not in sources:
                need(p and p not in seen and p[2] in mux, f"broken route from {sink}")
                seen.add(p)
                x, y, w = p
                bits, choices = mux[w]
                code = field(tiles.get((x, y), 0), bits)
                wire = next((s for s, n in choices.items() if n == code), None)
                need(code and wire, f"missing or invalid mux at {p}")
                write(expected, (x, y), bits, code)
                p = resolve(x, y, wire)
            need(sources[p] == net, f"wrong source for {sink}")
            found[sink] = sources[p]
            # A shared trunk has already been decoded and checked to its source.
            for tap in seen:
                sources[tap] = net
    need(tiles == expected, "unexplained configuration bits or incorrect cell settings")
    return found
