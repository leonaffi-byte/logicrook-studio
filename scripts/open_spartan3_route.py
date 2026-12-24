# SPDX-License-Identifier: MPL-2.0
"""A faster search for the negotiated-congestion router of open_virtex_route.py.

Same interface and same rules for what a legal route is. The differences:

- The search knows the wires one and two switches before each input, so near the
  target it goes straight to them instead of trying every wire around it. If the
  ways into an input are taken, it also searches from the input at present prices.
- The price of a wire that is taken is kept up to date in one table, not worked
  out again each time a net looks at the wire.
- A wire is queued again only if the new way to it is cheaper.
"""
from heapq import heapify, heappop, heappush, nsmallest
from operator import itemgetter

from open_virtex_route import Router

AHEAD = 0.42    # estimated cost for each tile that is still to go
BLIND = 1.1     # estimated cost of the switches after a wire that is not next to the target
PATIENCE = 300  # wires to try before the search looks at the input from the other side
BACK = 100, 30  # wires to try from that side, and how many more in each later round

# Tiles whose switches no published image uses: we have only seen them unused (corners of XC3S4000 and XC3S5000).
UNSEEN = {"INT_DCM_S3_DUMMY"}


class FastRouter(Router):
    def __init__(self, grid, **options):
        super().__init__(grid, **options)
        if grid.private:
            raise ValueError("this router is for grids without private wires")
        for kind in UNSEEN & self.classes.keys():
            self.classes[kind].out, self.classes[kind].into = {}, {}
        self.names, self.outs, self.ins, self.prior, self.shapes = {}, {}, {}, {}, {}
        self.price, self.load, self.press = {}, {}, 0.6

    # The wiring, read from the tile classes when a wire is first looked at
    def aliases(self, node):
        found = self.names.get(node)
        if found is None:
            found = self.names[node] = self.grid.aliases(node)
        return found

    def box(self, node):
        found = self.boxes.get(node)
        if found is None:
            cells = [divmod(cell, self.grid.columns) for cell, _ in self.aliases(node)] or [(0, 0)]
            rows, cols = zip(*cells)
            found = self.boxes[node] = min(cols), max(cols), min(rows), max(rows)
        return found

    def switches(self, cell, table, way):
        """[(tile, number of its first wire, {wire: [(other wire, setting)]})] for the tiles of a cell with switches."""
        found = table.get(cell)
        if found is None:
            count = self.grid.count
            found = table[cell] = []
            for tile, slot in self.grid.at.get(cell, ()):
                wires = getattr(self.classes[tile.kind], way)
                if any(w // count == slot for w in wires):
                    found.append((tile, slot * count, wires))
        return found

    def edges(self, node):
        """[(next node, its base cost, box, (tile, target wire, setting))]"""
        found = self.near.get(node)
        if found is None:
            grid, count, base = self.grid, self.grid.count, self.base
            found = self.near[node] = []
            for cell, wire in self.aliases(node):
                for tile, first, wires in self.switches(cell, self.outs, "out"):
                    for target, setting in wires.get(first + wire, ()):
                        slot, name = divmod(target, count)
                        after = grid.resolve(tile.cells[slot], name)
                        if after is not None and after != node:
                            found.append((after, base[name], self.box(after), (tile, target, setting)))
        return found

    def sources(self, node):
        """The nodes with a switch to this one."""
        found = self.prior.get(node)
        if found is None:
            grid, count = self.grid, self.grid.count
            found = self.prior[node] = set()
            for cell, wire in self.aliases(node):
                for tile, first, wires in self.switches(cell, self.ins, "into"):
                    for source, _ in wires.get(first + wire, ()):
                        slot, name = divmod(source, count)
                        before = grid.resolve(tile.cells[slot], name)
                        if before is not None:
                            found.add(before)
        return found

    def goals(self, sink):
        """({node: [(input node, hop)]} one step before an input, {node - origin: estimated cost}, origin).

        The estimates cover the nodes one and two steps before the input while they are free. Equal inputs of
        equal tiles share them, so close to the edge of the device they can be off. That costs time, nothing else.
        """
        first, grid = super().goals(sink), self.grid
        cell = sink[0] // grid.count
        origin = cell * grid.count
        key = tuple(node - origin for node in sink), tuple(t.kind for t, _ in grid.at.get(cell, ()))
        second = self.shapes.get(key)
        if second is None:
            second = self.shapes[key] = {}
            for node in first:
                cost = self.base[node % grid.count] + 0.1
                for before in self.sources(node):
                    if cost < second.get(before - origin, 9.0):
                        second[before - origin] = cost
            for node in first:
                second[node - origin] = 0.1
        return first, second, origin

    def look_back(self, first, press):
        """({node: cost of the way from it to the input}, least cost from any other node), at the present prices.

        Without this the search tries every cheap wire of the area when all ways into an input are taken.
        """
        price, base, count, sources, prior = self.price, self.base, self.grid.count, self.sources, self.prior
        found = {node: 0.1 + min(self.history.get(last, 0.0) + press * self.load.get(last, 0) for last, _ in ends)
                 for node, ends in first.items()}
        heap = [(cost, node) for node, cost in found.items()]
        heapify(heap)
        cost, left = 0.0, BACK[0] + BACK[1] * self.turns
        self.work += left
        while heap and left:
            cost, node = heappop(heap)
            if cost > found[node]:
                continue
            left -= 1
            cost += price.get(node) or base[node % count]
            for before in prior.get(node) or sources(node):
                if cost < found.get(before, 1e9):
                    found[before] = cost
                    heappush(heap, (cost, before))
        return found, max(BLIND, heap[0][0] if heap else 0.0)

    def tally(self, node, change):
        """Count one net more or less on a wire and set its price for the others."""
        here = self.load.get(node, 0) + change
        self.load[node] = here
        past = self.history.get(node, 0.0)
        if here or past:
            self.price[node] = (self.base[node % self.grid.count] + past) * (1 + self.press * here)
        else:
            self.price.pop(node, None)

    def ahead(self, node, col, row, cost, blind):
        """Estimated cost from a node to the input, if `cost` is not known."""
        if cost is None:
            a, b, c, d = self.box(node)
            cost = blind + AHEAD * (max(a - col, col - b, 0) + max(c - row, row - d, 0))
        return cost

    def reach(self, net, tree, sink, goals, press):
        """Cheapest path from the routed part of the net to one of the input nodes."""
        first, second, origin = goals
        blind, patience = BLIND, PATIENCE
        col, row = self.place_of(sink)
        price, near, edges, best, back = self.price, self.near, self.edges, {}, {}
        west, east, south, north = self.window or (0, self.grid.columns, 0, self.grid.rows)
        heap = []
        for node in self.close(col, row):
            heap.append((self.ahead(node, col, row, second.get(node - origin), blind), 0.0, node, None, None))
            best[node] = 0.0
        if len(heap) > 60:
            heap = nsmallest(60, heap, key=itemgetter(0))
        heapify(heap)
        while heap:
            _, cost, node, before, hop = heappop(heap)
            if node == -1:
                back[node] = before, hop
                self.work += len(back)
                return back
            if cost > best[node] or node in back:
                continue
            back[node] = before, hop
            patience -= 1
            if not patience:  # the ways into the input are taken: look at them from the other side
                second, blind = self.look_back(first, press)
                origin = 0
                heap = [(cost + self.ahead(node, col, row, second.get(node - origin), blind) if node >= 0 else cost, cost, node, before, hop)
                        for _, cost, node, before, hop in heap if node < 0 or cost <= best[node]]
                heapify(heap)
            if node in first:
                for last, step in first[node]:
                    total = cost + 0.1 + self.history.get(last, 0.0) + press * self.load.get(last, 0)
                    heappush(heap, (total, total, -1, node, (last, step)))
            for after, base, box, hop in near.get(node) or edges(node):
                total = cost + price.get(after, base)
                if total >= best.get(after, 1e9):
                    continue
                ahead = second.get(after - origin)
                if ahead is None:
                    a, b, c, d = box
                    if b < west or a > east or d < south or c > north:
                        continue
                    ahead = blind + AHEAD * ((a - col if a > col else col - b if b < col else 0) +
                                             (c - row if c > row else row - d if d < row else 0))
                best[after] = total
                heappush(heap, (total + ahead, total, after, node, hop))
        return None

    def keep(self, old, reached, paths, ends, shared):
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

    def route(self, nets, limit=60):
        """As Router.route."""
        result, todo, press, goals, shared = {}, list(nets), 0.6, {}, set()
        self.start(nets)
        for source, _ in nets.values():
            self.price[source] = 1e6
        orders, self.rank = {}, {n: i for i, n in enumerate(nets)}
        for turn in range(limit):
            self.turns, self.press = turn + 1, press
            if turn:  # the price of every wire in use changes with the pressure
                for node, here in self.load.items():
                    if here:
                        self.tally(node, 0)
            for name in todo:
                source, sinks = nets[name]
                old, reached = result.get(name, ((), ()))
                paths, ends = {source: None}, [None] * len(sinks)
                self.keep(old, reached, paths, ends, shared)
                for node in old:
                    if node not in paths:
                        self.tally(node, -1)
                self.long, self.spots, inputs = [], {}, set(ends)
                for node in paths:
                    if node not in inputs:
                        self.note(node)
                if source not in old:
                    self.tally(source, 1)
                if name not in orders:
                    x, _, y, _ = self.box(source)
                    spots = [self.place_of(s) for s in sinks]
                    cols, rows = zip(*spots, (x, y))
                    orders[name] = (min(cols), max(cols), min(rows), max(rows),
                                    sorted(range(len(sinks)), key=lambda i: abs(spots[i][0] - x) + abs(spots[i][1] - y)))
                west, east, south, north, order = orders[name]
                room = self.margin + min(turn // 2, 6)
                self.window = west - room, east + room, south - room, north + room
                for i in order:
                    if ends[i] is not None:
                        continue
                    self.check()
                    if sinks[i] not in goals:
                        goals[sinks[i]] = self.goals(sinks[i])
                    back = self.reach(name, paths, sinks[i], goals[sinks[i]], press)
                    if back is None:
                        self.window = None
                        back = self.reach(name, paths, sinks[i], goals[sinks[i]], press)
                    if back is None:
                        raise ValueError(f"no route from {self.grid.name(source)} to {self.grid.name(sinks[i][0])}")
                    node, (last, step) = back[-1]
                    paths[last], ends[i] = (node, step), last
                    self.tally(last, 1)
                    while node not in paths:
                        paths[node] = back[node]
                        self.tally(node, 1)
                        self.note(node)
                        node = back[node][0]
                result[name] = paths, ends
            shared = {n for n, here in self.load.items() if here > 1}
            self.shared = len(shared)
            if not shared:
                return result
            gain = 0.4 * max(1, turn - 5)
            for node in shared:
                self.history[node] = self.history.get(node, 0.0) + gain * (self.load[node] - 1)
            todo = [n for n, (paths, _) in result.items() if not shared.isdisjoint(paths)]
            todo.sort(key=lambda n: self.rank[n])
            press = min(press * 1.5, self.cap)
        raise ValueError(f"the design does not route: {len(shared)} wires are still shared after {limit} rounds")
