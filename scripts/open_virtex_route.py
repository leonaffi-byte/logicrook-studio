# SPDX-License-Identifier: MPL-2.0
"""Negotiated-congestion router over a `Grid` (see open_virtex_grid.py).

It knows no device. Everything comes from the tile classes: multiplexers, fixed
wires, one-way switches and two-way switches. A net has one source node and
sinks; a sink is a set of input nodes of which one has to be reached.
"""
from heapq import heapify, heappop, heappush

COST = {"SINGLE": 1.0, "HEX": 1.6, "LH": 3.0, "LV": 3.0, "OMUX": 0.4, "GCLK": 0.1}
AHEAD = 0.45  # estimated cost for each tile that is still to go
EFFORT = 4_000_000, 100  # wires to try before a design counts as too dense, and how many more for each connection


class Class:
    """Fan-out and fan-in of one tile class. A setting is None, (bits, value) or a single bit."""
    def __init__(self, info, wires, avoid):
        self.out, self.into = {}, {}

        def add(target, source, setting):
            self.into.setdefault(target, []).append((source, setting))
            if not wires[target % len(wires)].startswith(avoid):
                self.out.setdefault(source, []).append((target, setting))
        for target, bits, sources, _ in info["mux"]:
            for source, value in zip(sources[::2], sources[1::2]):
                add(target, source, (tuple(bits), value))
        for target, source in info["wire"]:
            add(target, source, None)
        for both, target, source, bit in info["switch"]:
            add(target, source, bit)
            if both:
                add(source, target, bit)


class Router:
    turns = work = effort = shared = 0

    def __init__(self, grid, avoid=("IMUX", "PCI", "PULLUP"), cost=COST, margin=None, cap=50.0):
        """`margin`: how many tiles a net may leave its bounding box in the first round; the room grows a little later.
        A net without a way inside may use the whole device. `cap`: highest price factor of a wire that is taken.
        """
        self.grid, self.margin, self.window, self.cap = grid, margin, None, cap
        self.classes = {k: Class(grid.db["tiles"][k], grid.db["wires"], avoid) for k in {t.kind for t in grid.tiles}}
        self.base = []
        for name in grid.db["wires"]:
            head = name.partition("[")[0]
            kind = head.partition("_")[0]
            self.base.append(cost.get(kind, 0.5) if not head.endswith(("_BUF", "_MUX")) else 0.05)
        self.near, self.boxes, self.users, self.history = {}, {}, {}, {}

    def box(self, node):
        """Bounding box of every place where the node can be tapped."""
        if node not in self.boxes:
            uses = self.grid.uses(node)
            cells = [divmod(t.cells[w // self.grid.count], self.grid.columns) for t, w in uses]
            rows, cols = zip(*cells) if cells else ((0,), (0,))
            self.boxes[node] = min(cols), max(cols), min(rows), max(rows)
        return self.boxes[node]

    def edges(self, node):
        """[(next node, its base cost, box, (tile, target wire, setting))]"""
        if node not in self.near:
            grid, found = self.grid, []
            for tile, wire in grid.uses(node):
                for target, setting in self.classes[tile.kind].out.get(wire, ()):
                    after = grid.wire_node(tile, target)
                    if after is not None and after != node:
                        found.append((after, self.base[target % grid.count], self.box(after), (tile, target, setting)))
            self.near[node] = found
        return self.near[node]

    def goals(self, sink):
        """{node: [(input node, hop)]} for the nodes one step before an input."""
        result, grid = {}, self.grid
        for node in sink:
            for tile, wire in grid.uses(node):
                for source, setting in self.classes[tile.kind].into.get(wire, ()):
                    before = grid.wire_node(tile, source)
                    if before is not None:
                        result.setdefault(before, []).append((node, (tile, wire, setting)))
        return result

    def reach(self, net, tree, sink, goals, press):
        """Cheapest path from the routed part of the net to one of the input nodes."""
        col, row = self.place_of(sink)
        users, history, seen, back, heap = self.users, self.history, {}, {}, []
        west, east, south, north = self.window or (0, self.grid.columns, 0, self.grid.rows)
        for node in tree if self.margin is None else self.close(col, row):
            a, b, c, d = self.box(node)
            ahead = AHEAD * (max(a - col, col - b, 0) + max(c - row, row - d, 0))
            heap.append((ahead, 0.0, node, None, None))
        if len(heap) > 60:
            heap = sorted(heap, key=lambda x: x[:3])[:60]
        heapify(heap)
        while heap:
            _, cost, node, before, hop = heappop(heap)
            if node in seen:
                continue
            seen[node] = cost
            if hop:
                back[node] = before, hop
            if node == -1:
                self.work += len(seen)
                return back
            for last, step in goals.get(node, ()):
                taken = len(users.get(last, ())) - (net in users.get(last, ()))
                extra = 0.1 + history.get(last, 0.0) + press * taken
                heappush(heap, (cost + extra, cost + extra, -1, node, (last, step)))
            for after, base, (a, b, c, d), hop in self.edges(node):
                if after in seen or b < west or a > east or d < south or c > north:
                    continue
                here = users.get(after)
                price = base + history.get(after, 0.0)
                if here and net not in here:
                    price *= 1 + press * len(here)
                total = cost + price
                ahead = AHEAD * ((a - col if a > col else col - b if b < col else 0) +
                                 (c - row if c > row else row - d if d < row else 0))
                heappush(heap, (total + ahead, total, after, node, hop))
        return None

    def check(self):
        """Stop a search that would take very long."""
        if self.work > self.effort:
            left = f" with {self.shared} wires still shared" if self.shared else ""
            raise ValueError(f"the design does not route: too many wires in one place, stopped in round {self.turns}{left}; "
                             "a larger device or a smaller design may help")

    def hopeless(self):
        """Stopped far from a result, so that another placement would not help either."""
        return self.work > self.effort and self.shared > 100

    def start(self, nets):
        self.effort = EFFORT[0] + EFFORT[1] * sum(len(sinks) for _, sinks in nets.values())
        for source, _ in nets.values():
            self.history[source] = 1e6  # outputs belong to their own net

    def place_of(self, sink):
        cell = self.box(next(iter(sink)))
        return cell[0], cell[2]

    def note(self, node):
        """Remember where a routed wire of the present net can be tapped."""
        a, b, c, d = self.box(node)
        if b - a + d - c > 8:
            self.long.append(node)
        else:
            self.spots.setdefault((a + b >> 3, c + d >> 3), []).append(node)

    def close(self, col, row):
        """The long wires of the present net and at least 60 of its other wires near a tile, if it has so many."""
        found, col, row, left = list(self.long), col >> 2, row >> 2, sum(map(len, self.spots.values()))
        for ring in range(1 + (max(self.grid.columns, self.grid.rows) >> 2)):
            for x in range(col - ring, col + ring + 1):
                for y in range(row - ring, row + ring + 1) if abs(x - col) == ring else {row - ring, row + ring}:
                    if (x, y) in self.spots:
                        found += self.spots[x, y]
                        left -= len(self.spots[x, y])
            if ring and len(found) - len(self.long) >= 60 or not left:
                break
        return found

    def keep(self, net, old, reached, paths, ends, shared):
        """Put the branches of an earlier route that touch no shared wire into `paths` and `ends`."""
        for i, end in enumerate(reached):
            branch, node = [], end
            while node not in paths and node not in shared:
                branch.append(node)
                node = old[node][0]
            if node in paths:
                ends[i] = end
                for node in branch:
                    paths[node] = old[node]
                    self.users[node].add(net)

    def route(self, nets, limit=60):
        """nets: {name: (source node, [sink])}, a sink being a tuple of input nodes.

        Returns {name: ({node: (node before, hop)}, [input node of each sink])}. A hop is
        (tile, target wire, setting). Raises ValueError if a sink is unreachable or wires stay shared.
        """
        result, todo, press, goals, shared = {}, list(nets), 0.6, {}, set()
        self.start(nets)
        for turn in range(limit):
            self.turns = turn + 1
            for name in todo:
                source, sinks = nets[name]
                old, reached = result.pop(name, ((), ()))
                for node in old:
                    self.users[node].discard(name)
                paths, ends = {source: None}, [None] * len(sinks)
                if self.margin is not None:
                    self.keep(name, old, reached, paths, ends, shared)
                    self.long, self.spots, inputs = [], {}, set(ends)
                    for node in paths:
                        if node not in inputs:
                            self.note(node)
                self.users.setdefault(source, set()).add(name)
                x, _, y, _ = self.box(source)
                if self.margin is not None:
                    cols, rows = zip(*(self.place_of(s) for s in sinks), (x, y))
                    room = self.margin + min(turn // 2, 6)
                    self.window = min(cols) - room, max(cols) + room, min(rows) - room, max(rows) + room
                order = sorted(range(len(sinks)), key=lambda i: abs(self.place_of(sinks[i])[0] - x) +
                               abs(self.place_of(sinks[i])[1] - y))
                for i in order:
                    if ends[i] is not None:
                        continue
                    self.check()
                    if sinks[i] not in goals:
                        goals[sinks[i]] = self.goals(sinks[i])
                    back = self.reach(name, paths, sinks[i], goals[sinks[i]], press)
                    if back is None and self.window:
                        self.window = None
                        back = self.reach(name, paths, sinks[i], goals[sinks[i]], press)
                    if back is None:
                        raise ValueError(f"no route from {self.grid.name(source)} to {self.grid.name(sinks[i][0])}")
                    node, (last, step) = back[-1]
                    paths[last], ends[i] = (node, step), last
                    self.users.setdefault(last, set()).add(name)
                    while node not in paths:
                        paths[node] = back[node]
                        self.users.setdefault(node, set()).add(name)
                        if self.margin is not None:
                            self.note(node)
                        node = back[node][0]
                result[name] = paths, ends
            shared = {n for n, u in self.users.items() if len(u) > 1}
            self.shared = len(shared)
            if not shared:
                return result
            # With a low `cap` the last conflicts are settled by the history of a wire.
            gain = 0.4 if self.margin is None else 0.4 * max(1, turn - 5)
            for node in shared:
                self.history[node] = self.history.get(node, 0.0) + gain * (len(self.users[node]) - 1)
            again = set().union(*(self.users[n] for n in shared))
            todo, press = [n for n in nets if n in again], min(press * 1.5, self.cap)
        raise ValueError(f"the design does not route: {len(shared)} wires are still shared after {limit} rounds")


def settings(grid, classes, routed):
    """[(tile, bits, value)] for routed nets, with every other driver of a used wire switched off."""
    result = []
    for paths, _ in routed:
        for node, step in paths.items():
            chosen = step[1] if step else None
            for tile, wire in grid.uses(node):
                info = classes[tile.kind]
                mine = chosen is not None and chosen[0] is tile and chosen[1] == wire
                for source, setting in info.into.get(wire, ()):
                    if isinstance(setting, int) and not (mine and setting == chosen[2]):
                        other = grid.wire_node(tile, source)
                        # A two-way switch may carry this same net onwards.
                        onward = other in paths and paths[other] and paths[other][1][0] is tile and \
                            paths[other][1][2] == setting
                        if not onward:
                            result.append((tile, (setting,), 0))
            if chosen:
                tile, _, setting = chosen
                if isinstance(setting, int):
                    result.append((tile, (setting,), 1))
                elif setting:
                    result.append((tile, *setting))
    return result
