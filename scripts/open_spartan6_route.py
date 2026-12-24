# SPDX-License-Identifier: MPL-2.0
"""Spartan-6 general routing: wires across cells, edges and holes, and a negotiating router.

Horizontal wires turn back at the die edge and beside the transceiver and PCI Express holes.
Vertical wires pass over the holes. Both follow Project Combine public/spartan6/src/expand.rs.
"""
from heapq import heappop, heappush

from open_spartan6_codec import DB, need

MUX = DB["mux"]
PAD_MUX = {name: entry for name, entry in {**MUX, **DB["pads"]}.items() if entry}
BUFFERS = DB["buffers"]
# Wire: side it comes from, wire in that neighbor, wire of the same cell when that side is closed.
STEP = {wire: (side, source, DB["links"]["TERM" + side].get(wire))
        for side in "WESN" for wire, source in DB["links"]["PASS" + side].items()}
FIXED = ("PULLUP", "TIE_0", "TIE_1", "HCLK[")
NAMES = sorted(MUX) + [f"OUT[{i}]" for i in range(24)]
INDEX = {name: i for i, name in enumerate(NAMES)}
SPAN = 256
GREED = 0.8
# Search steps before a design counts as too dense. This is about a minute.
EFFORT = 4_000_000


def field(value, bits):
    n = 0
    for b in bits:
        n = n * 2 + ((value >> (~b if b < 0 else b) ^ (b < 0)) & 1)
    return n


def write(tiles, key, bits, value):
    need(0 <= value < 1 << len(bits), "field overflow")
    v = tiles.get(key, 0)
    for b in reversed(bits):
        level = (value & 1) ^ (b < 0)
        b = ~b if b < 0 else b
        v = v & ~(1 << b) | level << b
        value >>= 1
    if v:
        tiles[key] = v
    else:
        tiles.pop(key, None)


class Fabric:
    def __init__(self, chip):
        self.chip, self.width, self.height = chip, chip.width, chip.height
        holes = chip.holes
        self.closed = {(x, y, "W") for x, rows in chip.west + [(0, range(chip.height))] for y in rows}
        self.closed |= {(x, y, "E") for x, rows in chip.east + [(chip.width-1, range(chip.height))] for y in rows}
        self.up, self.down = {}, {}
        for x in range(chip.width):
            rows = [y for y in range(chip.height) if (x, y) not in holes]
            # Block RAM columns have no reflection at the bottom.
            self.closed |= {(x, rows[0], "S"), (x, rows[-1], "N")}
            self.up.update({(x, a): b for a, b in zip(rows, rows[1:])})
            self.down.update({(x, b): a for a, b in zip(rows, rows[1:])})
        self.bottom = {(x, rows) for x, kind in enumerate(chip.cols) if kind == "bram" for rows in range(chip.height)
                       if (x, rows, "S") in self.closed}
        # Cells at least four away from every edge and hole need no walk.
        rough = {(x+dx, y) for x, y in holes for dx in range(-4, 5)}
        rough = {(x, y+dy) for x, y in rough for dy in range(-4, 5)}
        self.inner = [4 <= x < chip.width-4 and 4 <= y < chip.height-4 and (x, y) not in rough
                      for y in range(chip.height) for x in range(chip.width)]
        self.tables = [self.table(MUX), self.table(PAD_MUX)]
        self.coded = [(x, y) in chip.coded for y in range(chip.height) for x in range(chip.width)]
        self.near = {}

    def muxes(self, x, y):
        return PAD_MUX if (x, y) in self.chip.coded else MUX

    def origin(self, x, y, wire):
        """Output or mux that drives a wire of a cell. None if nothing does."""
        for _ in range(16):
            if wire in BUFFERS:
                wire = BUFFERS[wire]
                continue
            if wire not in STEP:
                return x, y, wire
            side, source, back = STEP[wire]
            if (x, y, side) in self.closed:
                if back is None or side == "S" and (x, y) in self.bottom:
                    return None
                wire = back
                continue
            wire = source
            if side == "W":
                x -= 1
            elif side == "E":
                x += 1
            else:
                y = (self.down if side == "S" else self.up)[x, y]
        raise ValueError(f"wire loop at X{x}Y{y}")

    def node(self, x, y, wire):
        return (y*self.width + x)*SPAN + INDEX[wire]

    def table(self, muxes):
        """Sources of every mux in the open field, as distances between node numbers.

        Each entry has the wires, the cell outputs, and the code of the constant 0.
        """
        result = [None]*SPAN
        for name, (_, group) in muxes.items():
            wires, outputs = [], {}
            for wire, code in group.items():
                if not code or wire.startswith(FIXED):
                    continue
                x = y = 0
                root = wire
                while root in STEP or root in BUFFERS:
                    if root in BUFFERS:
                        root = BUFFERS[root]
                        continue
                    side, root, _ = STEP[root]
                    x += (side == "E") - (side == "W")
                    y += (side == "N") - (side == "S")
                delta = (y*self.width + x)*SPAN + INDEX[root] - INDEX[name]
                if root in MUX:
                    wires.append((delta, code, x, y))
                else:
                    outputs[delta] = code
            result[INDEX[name]] = wires, outputs, group.get("TIE_0")
        return result

    def sources(self, node):
        """What a mux can select: wires as (node distance, code, columns, rows), cell outputs, constant 0."""
        cell, index = divmod(node, SPAN)
        entry = self.tables[self.coded[cell]][index]
        if entry is None:
            return (), {}, None
        if self.inner[cell]:
            return entry
        if node not in self.near:
            y, x = divmod(cell, self.width)
            wires, outputs = [], {}
            for wire, code in self.muxes(x, y)[NAMES[index]][1].items():
                if code and not wire.startswith(FIXED) and (root := self.origin(x, y, wire)):
                    if root[2] in MUX:
                        wires.append((self.node(*root) - node, code, root[0] - x, root[1] - y))
                    else:
                        outputs[self.node(*root) - node] = code
            self.near[node] = wires, outputs, entry[2]
        return self.near[node]


class Router:
    """Route all nets, then reroute the branches that share a wire until none does.

    A tree maps each switch to its code and the node it reads. The root reads nothing.
    """
    def __init__(self, fabric, owned):
        self.fabric, self.width = fabric, fabric.width
        # Pins that a net or a constant needs are not available as shortcuts to others.
        self.owned = owned
        self.used, self.history = {}, {}
        # Cost of every wire that differs from 1.
        self.price, self.penalty, self.work = {}, 0, 0

    def count(self, node, change):
        used = self.used[node] = self.used.get(node, 0) + change
        self.price[node] = (1 + self.history.get(node, 0)) * (1 + self.penalty*used)

    def aim(self, x, y, spots):
        """A cell of the tree that is close to the sink."""
        if len(spots) > 40:
            for r in range(6):
                for dx in range(-r, r+1):
                    d = r - abs(dx)
                    if (x+dx, y+d) in spots:
                        return x+dx, y+d
                    if (x+dx, y-d) in spots:
                        return x+dx, y-d
        return min((abs(a-x) + abs(b-y), a, b) for a, b in spots)[1:] if spots else (x, y)

    def connect(self, net, root, sink, tree, spots):
        width, price, owned, sources = self.width, self.price, self.owned, self.fabric.sources
        far = float("inf")
        sy, sx = divmod(sink//SPAN, width)
        tx, ty = self.aim(sx, sy, spots)
        queue, cost, link, done = [(0, 0, sink)], {sink: 0}, {}, set()
        end = None
        while queue:
            _, dist, node = heappop(queue)
            if node in done:
                continue
            done.add(node)
            wires, outputs, tie = sources(node)
            if root is None:
                if tie:
                    link[-1], end = (node, tie), -1
                    break
            elif root - node in outputs:
                link[root], end = (node, outputs[root - node]), root
                break
            y, x = divmod(node//SPAN, width)
            x, y = x - tx, y - ty
            for delta, code, dx, dy in wires:
                source = node + delta
                if source in tree:
                    link[source], end = (node, code), source
                    break
                step = dist + price.get(source, 1)
                if step >= cost.get(source, far) or source in done or source in owned and owned[source] != net:
                    continue
                cost[source] = step
                link[source] = node, code
                heappush(queue, (step*GREED + abs(x+dx) + abs(y+dy), step, source))
            if end is not None:
                break
        else:
            raise ValueError(f"cannot route to {NAMES[sink % SPAN]} at X{sx}Y{sy}")
        self.work += len(done)
        need(self.work < EFFORT, "routing failed: the design needs too many wires in one place")
        path = []
        while end != sink:
            node, code = link[end]
            path.append((node, code, end))
            end = node
        return path

    def net(self, net, source, sinks, tree):
        """Add the missing branches of a net."""
        spots = {self.spot(node) for node in tree}
        if source is not None:
            spots.add(self.spot(source))
        for sink in sinks:
            if sink not in tree:
                for node, code, parent in self.connect(net, source, sink, tree, spots):
                    tree[node] = code, parent
                    spots.add(self.spot(node))
                    self.count(node, 1)
        return tree

    def prune(self, source, sinks, tree, shared):
        """Keep the branches that reach a sink without a shared wire."""
        state, kept = {source: True, -1: True}, {}
        for sink in sinks:
            path, node = [], sink
            while node not in state:
                path.append(node)
                node = tree[node][1] if node not in shared else None
                if node is None:
                    break
            good = node is not None and state[node]
            for step in path:
                state[step] = good
        for sink in sinks:
            node = sink
            while state[sink] and node in tree and node not in kept:
                kept[node] = tree[node]
                node = tree[node][1]
        for node in tree.keys() - kept.keys():
            self.count(node, -1)
        return kept

    def spot(self, node):
        y, x = divmod(node//SPAN, self.width)
        return x, y

    def run(self, nets):
        def far(source, sink):
            if source is None:
                return 0
            (a, b), (c, d) = self.spot(source), self.spot(sink)
            return abs(a-c) + abs(b-d)

        order = {net: sorted(sinks, key=lambda s: (far(source, s), s)) for net, (source, sinks) in nets.items()}
        # Nets with few choices first: short ones, then the wide and long ones.
        ranked = sorted(nets, key=lambda n: (len(order[n]), far(nets[n][0], order[n][-1]), str(n)))
        trees, shared, moves, todo = {net: {} for net in nets}, set(), dict.fromkeys(nets, 0), ranked
        for self.turns in range(1, 61):
            # Bounded, so that the history of a wire still decides between crowded ones.
            self.penalty = 2**min(self.turns, 5)
            for node in list(self.price):
                self.count(node, 0)
            for net in todo:
                source, sinks = nets[net][0], order[net]
                if shared:
                    # Another net may have moved away already.
                    busy = {node for node in trees[net] if self.used[node] > 1}
                    if not busy:
                        continue
                    moves[net] += 1
                    trees[net] = self.prune(source, sinks, trees[net], busy)
                trees[net] = self.net(net, source, sinks, trees[net])
            shared = {node for node, count in self.used.items() if count > 1}
            if not shared:
                return trees
            for node in shared:
                self.history[node] = self.history.get(node, 0) + 1
            # The net that moved least yields first. Otherwise one net can chase the same few others forever.
            todo = sorted((net for net in ranked if not shared.isdisjoint(trees[net])), key=moves.get)
        raise ValueError(f"routing failed: {len(shared)} wires are still shared")


def route(fabric, drivers, loads, pulled, tiles):
    """Write the switches of all nets. Loads of the constant 1 stay unrouted and read high."""
    owned, nets = {}, {}
    for spot in pulled:
        owned[fabric.node(*spot)] = "1"
    for net, sinks in loads.items():
        source = None
        if net != "0":
            need(net in drivers, f"undriven net {net}")
            source = fabric.node(*drivers[net])
        nodes = list(dict.fromkeys(fabric.node(*spot) for spot in sinks))
        for node in nodes:
            need(owned.setdefault(node, net) == net, "two nets on one input")
        nets[net] = source, nodes
    count = 0
    for tree in Router(fabric, owned).run(nets).values():
        for node, (code, _) in tree.items():
            y, x = divmod(node//SPAN, fabric.width)
            write(tiles, (x, y), fabric.muxes(x, y)[NAMES[node % SPAN]][0], code)
            count += 1
    return count
