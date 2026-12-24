# SPDX-License-Identifier: MPL-2.0
"""Lazy reverse routing over Project Combine switchboxes and connector passes."""
from collections import Counter, defaultdict
from heapq import heappop, heappush
from open_ice65_image import require

DELTA = dict(W=(-1, 0), E=(1, 0), N=(0, 1), S=(0, -1))


class Graph:
    def __init__(self, db, kinds):
        self.kinds = kinds
        self.xmax = max(x for x,y in kinds)
        self.ymax = max(y for x,y in kinds)
        self.tiles = db["tiles"]
        self.shift = {}
        self.alias = defaultdict(list)
        self.inputs = {}
        self.cache = {}
        # Resolve branch wires to the segment origin once per wire type.
        for wire in db["passes"]:
            name, dx, dy = wire, 0, 0
            while name in db["passes"]:
                direction, name = db["passes"][name]
                a, b = DELTA[direction]
                dx += a
                dy += b
            self.shift[wire] = dx, dy, name
            self.alias[name].append((-dx, -dy, wire))
        for kind in set(kinds.values()):
            tile = self.tiles[kind]
            edges = defaultdict(list)
            for dest, (bits, choices) in tile["mux"].items():
                for src, value in choices.items():
                    if value and src.startswith(("OUT_LC", "LOCAL_", "LONG_", "QUAD_")):
                        edges[dest].append((src, tuple(b for i, b in enumerate(bits) if value >> i & 1)))
            for dest, src, bit in tile["buf"]:
                if src.startswith("OUT_LC"):
                    edges[dest].append((src, (bit,)))
            self.inputs[kind] = edges

    def node(self, x, y, name):
        if name not in self.shift:
            return x, y, name
        dx, dy, base = self.shift[name]
        return x+dx, y+dy, base

    def incoming(self, node):
        if node in self.cache:
            return self.cache[node]
        x, y, wire = node
        edges = []
        for dx, dy, name in [(0, 0, wire), *self.alias.get(wire, ())]:
            loc = x+dx, y+dy
            kind = self.kinds.get(loc)
            if kind is None:
                continue
            # Only use straight sections of perimeter tracks between corners.
            if kind.startswith("IOI_") and name.startswith(("QUAD_", "LONG_")):
                if name[5] == ("H" if kind[4] in "NS" else "V"):
                    begin, end = (x, self.xmax) if name[5] == "H" else (y, self.ymax)
                    if not (0 < begin and begin + 4 < end):
                        continue
            for src, bits in self.inputs[kind].get(name, ()):
                prev = self.node(*loc, src)
                if prev != node:
                    edges.append((prev, loc, bits))
        self.cache[node] = edges
        return edges

    def search(self, sink, tree, penalty, history):
        # Search toward any existing member of this net, including a
        # previously routed branch. Prefer direct local and neighbor paths.
        if sink in tree:
            return []
        xs, ys, _ = zip(*tree)
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        costs, link = {sink: 0}, {}
        queue = [(0, 0, sink)]
        while queue:
            _, score, node = heappop(queue)
            if score != costs[node]:
                continue
            if node in tree:
                path = []
                while node != sink:
                    node, loc, bits = link[node]
                    path.append((node, loc, bits))
                return path
            for prev, loc, bits in self.incoming(node):
                if prev not in tree and prev[2].startswith("OUT_LC"):
                    continue
                cost = score + 5 + penalty.get(prev, 0) + history[prev]
                if cost >= costs.get(prev, 10**9):
                    continue
                costs[prev], link[prev] = cost, (node, loc, bits)
                x, y, _ = prev
                distance = max(x0-x, 0, x-x1) + max(y0-y, 0, y-y1)
                heappush(queue, (cost + (0 if prev in tree else distance), cost, prev))
        raise ValueError(f"No routing path to {sink}")

    def route(self, sources, sinks):
        nets = defaultdict(list)
        for node, net in sinks.items():
            require(net in sources, f"Undriven net {net} for {node}")
            nets[net].append(node)
        history, paths, occupancy = Counter(), {}, Counter()
        order = sorted(nets, key=lambda n: -len(nets[n]))
        for iteration in range(20):
            for net in order:
                if net in paths:
                    if all(occupancy[n] == 1 for n, _, _ in paths[net]):
                        continue
                    occupancy.subtract(n for n, _, _ in paths[net])
                penalty = {n: 10*(iteration+1) for n in occupancy if occupancy[n]}
                tree = set(sources[net])
                path = []
                for sink in nets[net]:
                    branch = self.search(sink, tree, penalty, history)
                    tree.update(n for n, _, _ in branch)
                    path.extend(branch)
                paths[net] = path
                occupancy.update(n for n, _, _ in path)
            conflicts = {n for n, count in occupancy.items() if count > 1}
            if not conflicts:
                return [edge for path in paths.values() for edge in path], iteration+1
            for node in conflicts:
                history[node] += 12
        raise ValueError(f"Unresolved routing congestion at {len(conflicts)} wires")

    def decode(self, tiles, sources, sinks, globals_by_index):
        """Decode enabled switches and trace every sink to its actual driver."""
        links, actual = {}, {}
        drivers = {}
        for net, nodes in sources.items():
            for node in nodes:
                require(node not in drivers, f"Multiple sources at {node}")
                drivers[node] = net
        for loc, bits in tiles.items():
            if not bits:
                continue
            tile = self.tiles[self.kinds[loc]]

            def connect(dst, src):
                output = self.node(*loc, dst)
                require(output not in links, f"Shorted wire {output}")
                links[output] = self.node(*loc, src)

            for dest, (field, choices) in tile["mux"].items():
                value = sum(1 << i for i, b in enumerate(field) if b in bits)
                if value:
                    src = next((s for s, v in choices.items() if v == value), None)
                    require(src is not None, f"Illegal switch at {loc} {dest}")
                    if src == "SPECIAL_CI":
                        actual[(*loc, dest)] = src
                    elif src.startswith("GLOBAL["):
                        index = src[7:-1]
                        require(index in globals_by_index, "Unbound clock")
                        actual[(*loc, dest)] = globals_by_index[index]
                    else:
                        connect(dest, src)
                    bits.difference_update(field)
            for dst, src, bit in tile["buf"]:
                if bit in bits:
                    connect(dst, src)
                    bits.remove(bit)
            require(not bits, f"Unknown configuration at {loc}")
        visited = set()
        for sink, expected in sinks.items():
            node = sink
            seen = set()
            while node in links:
                require(node not in seen, f"Routing cycle at {node}")
                seen.add(node)
                node = links[node]
            require(drivers.get(node) == expected, f"Wrong image net at {sink}")
            actual[sink] = drivers[node]
            visited.update(seen)
        require(visited == links.keys(), "Unexpected enabled routing switch")
        return len(visited), actual

