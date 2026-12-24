# SPDX-License-Identifier: MPL-2.0
"""Synthesized netlist -> slices of the Virtex generation, and their placement.

A slice has two halves (F below, G above). Each half is a 4-input table, a carry
stage and a flip-flop. Both halves share the clock, clock enable, set/reset and
the source of the carry stage's data input.
"""
from bisect import bisect_left
import json
from math import fsum
import random
import re

LARGE = 1500  # from this many slices on, equations give the first placement
WIDE = 40     # nets with more ends do not count for the placement
CROWD = 50    # tiles of wire per tile of slices; above this the slices need more space
FLOP = re.compile(r"FD(?P<kind>|R|S|C|P)(?P<ce>E?)(?P<neg>_1)?$")


class Table:
    """A look-up table. Input 0 is the least significant index bit of `init`."""
    def __init__(self, out, ins, init):
        self.out, self.ins, self.init = out, list(ins), init

    def reduce(self):
        """Fold constants and repeated inputs, then drop inputs without effect."""
        k = 0
        while k < len(self.ins):
            bit = self.ins[k]
            size, first = 1 << len(self.ins), self.ins.index(bit)
            if bit in ("0", "1"):
                keep = [i for i in range(size) if i >> k & 1 == int(bit)]
            elif first < k:
                keep = [i for i in range(size) if i >> k & 1 == 0]
                keep = [i | (i >> first & 1) << k for i in keep]
            else:
                low = [i for i in range(size) if not i >> k & 1]
                if any((self.init >> i ^ self.init >> (i | 1 << k)) & 1 for i in low):
                    k += 1
                    continue
                keep = low
            self.init = sum((self.init >> i & 1) << n for n, i in enumerate(keep))
            del self.ins[k]


class Flop:
    def __init__(self, name, q, d, clock, falling, enable, reset, value, sync, start):
        self.name, self.q, self.d, self.start = name, q, d, start
        self.clock, self.falling, self.enable, self.reset, self.value, self.sync = \
            clock, falling, enable, reset, value, sync

    def control(self):
        """What two flip-flops of one slice must have in common.

        One set/reset line puts the start value back (SR), the other one its opposite (REV).
        """
        plain = self.reset == "0" or self.value == self.start
        return (self.clock, self.falling, self.enable, self.reset if plain else "0",
                "0" if plain else self.reset, self.sync if self.reset != "0" else None)


class Half:
    def __init__(self, table=None, flop=None):
        self.table, self.flop = table, flop
        self.direct = False      # the flip-flop takes BX or BY instead of the table or sum
        self.sum = None          # output bit of the sum, when X or Y shows it
        self.carry = None        # output bit of the carry stage
        self.select = None       # "table" or "one"; None when the carry chain does not pass here
        self.data = None         # carry data input: "0", "1" or a net that must sit on input 1


class Slice:
    def __init__(self, f=None, g=None):
        self.halves = [f or Half(), g or Half()]
        self.start = None        # carry into F: None (from the slice below) or a bit on BX

    def control(self):
        found = [h.flop.control() for h in self.halves if h.flop]
        return found[0] if found else None


def agree(a, b):
    """Two control sets share a slice if only the set/reset style of an unused reset differs."""
    return a is None or b is None or (a[:5] == b[:5] and (a[5] == b[5] or None in (a[5], b[5])))


class Netlist:
    """What Yosys produced, with every cell that this route accepts."""
    flop = Flop

    def __init__(self, path, top):
        module = json.loads(path.read_text())["modules"][top]
        self.ports, self.cells = {}, module["cells"]
        for name, port in module["ports"].items():
            for i, bit in enumerate(port["bits"]):
                label = name if len(port["bits"]) == 1 else f"{name}[{i + port.get('offset', 0)}]"
                self.ports[label] = port["direction"], bit
        self.same = {}  # nets that turned out to be equal to another net or a constant
        self.tables, self.flops, self.muxes, self.sums, self.clocks = {}, [], [], [], {}
        self.reads, self.drives, self.names = {}, {}, {bit: name for name, (_, bit) in self.ports.items()}
        for name, cell in self.cells.items():
            self.accept(name, cell["type"], cell.get("parameters", {}),
                        {p: b[0] if len(b) == 1 else b for p, b in cell["connections"].items()})

    def accept(self, name, kind, setting, pins):
        get = lambda p, default="0": "0" if pins.get(p, default) == "x" else pins.get(p, default)
        flop = FLOP.match(kind)
        if re.match(r"LUT[1-4]$", kind):
            size = int(kind[3])
            self.tables[pins["O"]] = Table(pins["O"], [get(f"I{i}") for i in range(size)],
                                           int(setting["INIT"].replace("x", "0"), 2))
        elif kind == "INV":
            self.tables[pins["O"]] = Table(pins["O"], [get("I")], 1)
        elif kind == "MULT_AND":
            self.tables[pins["LO"]] = Table(pins["LO"], [get("I0"), get("I1")], 8)
        elif kind == "MUXCY":
            self.muxes.append((get("S"), get("DI"), get("CI"), pins["O"]))
        elif kind == "XORCY":
            self.sums.append((get("LI"), get("CI"), pins["O"]))
        elif flop:
            pin = {"R": "R", "S": "S", "C": "CLR", "P": "PRE"}.get(flop["kind"])
            inverted = [k for k, v in setting.items() if k.startswith("IS_") and int(v, 2)]
            if set(inverted) - {"IS_C_INVERTED"}:
                raise ValueError(f"{kind} with {inverted[0]} is not supported")
            value = int(flop["kind"] in ("S", "P"))
            start = setting.get("INIT", "x")[-1]
            self.flops.append(self.flop(name, pins["Q"], get("D"), get("C"), bool(flop["neg"]) != bool(inverted),
                                        get("CE") if flop["ce"] else "1", get(pin) if pin else "0", value,
                                        flop["kind"] not in ("C", "P"),
                                        int(start) if start in ("0", "1") else value))
        elif kind == "BUFG":
            self.clocks[pins["O"]] = pins["I"]
        elif kind == "IBUF":
            self.reads[pins["I"]] = pins["O"]
        elif kind in ("OBUF", "OBUFT", "IOBUF"):
            pad = pins["IO" if kind == "IOBUF" else "O"]
            self.drives[pad] = get("I"), get("T") if kind != "OBUF" else "0"
            if kind == "IOBUF":
                self.reads[pad] = pins["O"]
        elif kind == "$scopeinfo":
            pass
        else:
            raise ValueError(f"{kind} is not supported in this route")

    def bit(self, b):
        while b in self.same:
            b = self.same[b]
        return b

    def simplify(self):
        """Fold constants, forward buffers and remove what nothing reads."""
        busy = True
        while busy:
            busy = False
            for out, table in list(self.tables.items()):
                before = table.ins
                table.ins = [self.bit(b) for b in before]
                table.reduce()
                full = (1 << (1 << len(table.ins))) - 1
                table.init &= full
                if not table.ins or (len(table.ins) == 1 and table.init == 2):
                    self.same[out] = table.ins[0] if table.ins else str(table.init)
                    del self.tables[out]
                    busy = True
        b = self.bit
        self.muxes = [(b(s), b(d), b(c), o) for s, d, c, o in self.muxes]
        self.sums = [(b(l), b(c), o) for l, c, o in self.sums]
        for f in self.flops:
            f.d, f.clock, f.enable, f.reset = b(f.d), b(f.clock), b(f.enable), b(f.reset)
            if f.reset == "1" or f.clock in ("0", "1"):
                raise ValueError(f"flip-flop {f.name} has a constant clock or reset")
        self.clocks = {o: b(i) for o, i in self.clocks.items()}
        self.drives = {p: (b(i), b(t)) for p, (i, t) in self.drives.items()}

    def alive(self):
        """Bits that some output depends on."""
        source = {t.out: t.ins for t in self.tables.values()}
        source.update({m[3]: m[:3] for m in self.muxes})
        source.update({s[2]: s[:2] for s in self.sums})
        source.update({f.q: (f.d, f.clock, f.enable, f.reset) for f in self.flops})
        source.update({o: (i,) for o, i in self.clocks.items()})
        seen, todo = set(), [x for pair in self.drives.values() for x in pair]
        while todo:
            bit = todo.pop()
            if bit not in seen:
                seen.add(bit)
                todo += source.get(bit, ())
        return seen

    def prune(self):
        live = self.alive()
        self.tables = {o: t for o, t in self.tables.items() if o in live}
        self.muxes = [m for m in self.muxes if m[3] in live]
        self.sums = [s for s in self.sums if s[2] in live]
        self.flops = [f for f in self.flops if f.q in live]
        self.clocks = {o: i for o, i in self.clocks.items() if o in live}
        self.reads = {p: o for p, o in self.reads.items() if o in live}


def readers(net):
    """How often each bit is read."""
    count = {}
    lists = [t.ins for t in net.tables.values()] + [m[:3] for m in net.muxes] + [s[:2] for s in net.sums]
    lists += [(f.d, f.clock, f.enable, f.reset) for f in net.flops] + list(net.drives.values())
    lists.append(list(net.clocks.values()))
    for bits in lists:
        for bit in bits:
            count[bit] = count.get(bit, 0) + 1
    return count


def chains(net):
    """Group carry cells into chains: [[(mux or None, sum or None)]]. Loose sums become tables."""
    after, sums = {}, {}
    for mux in net.muxes:
        after.setdefault(mux[2], []).append(mux)
    for item in net.sums:
        sums.setdefault((item[1], item[0]), []).append(item)
    outputs, used, result = {m[3] for m in net.muxes}, set(), []
    follow = {c: next((m for m in ms if (c, m[0]) in sums), ms[0]) for c, ms in after.items() if c in outputs}
    inner = {m[3] for m in follow.values()}

    def take(carry, table):
        for item in sums.get((carry, table), ()):
            if item[2] not in used:
                used.add(item[2])
                return item
    for head in net.muxes:
        if head[3] in inner:
            continue
        chain, mux = [], head
        while mux:
            chain.append((mux, take(mux[2], mux[0])))
            carry, mux = mux[3], follow.get(mux[3])
        last = next((s for (c, _), items in sums.items() if c == carry for s in items if s[2] not in used), None)
        if last:
            used.add(last[2])
            chain.append((None, last))
        result.append(chain)
    if sum(1 for c in result for m, _ in c if m) != len(net.muxes):
        raise ValueError("the carry logic contains a loop")
    for table, carry, out in net.sums:
        if out not in used:
            net.tables[out] = Table(out, [table, carry], 6)
    net.sums = [s for s in net.sums if s[2] in used]
    return result


def pack(net, rows, room, separate=False):
    """[[Slice]]: groups that stack upwards, a carry chain or a single slice each.

    `rows` is the height of a slice column and `room` the number of slices of the device.
    `separate` means that each half chooses the data input of its own carry stage.
    """
    net.simplify()
    net.prune()
    linked = chains(net)
    count, groups = readers(net), []
    flop_of = {}
    for f in net.flops:
        flop_of.setdefault(f.d, []).append(f)
    packed = set()

    def attach(piece, half, bit):
        """Put a flip-flop that stores `bit` into this half if the slice allows it."""
        for f in flop_of.get(bit, ()):
            if f.name not in packed and agree(piece.control(), f.control()):
                if f.control()[4] != "0" and piece.halves[1].direct:
                    continue
                half.flop = f
                packed.add(f.name)
                return

    def stage(mux, total):
        """Table, data source and outputs of one carry stage."""
        select = mux[0] if mux else total[0]
        data = mux[1] if mux else None
        if select == "1":  # the data input is never used
            data = None
        own, half = net.tables.get(select), Half()
        if own and (data in (None, "0", "1") or data in own.ins or len(own.ins) < 4):
            half.table = Table(None, own.ins, own.init)
            count[select] -= bool(mux) + bool(total)
        elif select in ("0", "1"):
            half.table = Table(None, [], int(select))
        else:
            half.table = Table(None, [select], 2)
        if data not in (None, "0", "1"):
            if data in half.table.ins:  # move it to input 1
                at = half.table.ins.index(data)
                order = [at] + [i for i in range(len(half.table.ins)) if i != at]
            else:
                order = [None] + list(range(len(half.table.ins)))
            size, init = len(order), 0
            for index in range(1 << size):
                old = sum((index >> new & 1) << i for new, i in enumerate(order) if i is not None)
                init |= (half.table.init >> old & 1) << index
            half.table = Table(None, [data] + [half.table.ins[i] for i in order[1:]], init)
        half.select, half.data = "table", data
        half.carry, half.sum = mux[3] if mux else None, total[2] if total else None
        return half

    stages = 0
    for chain in linked:
        start, group = (chain[0][0] or chain[0][1])[2 if chain[0][0] else 1], []
        for mux, total in chain:
            half = stage(mux, total)
            stages += 1
            open_g = group and group[-1].halves[1].select is None
            if open_g:
                kind = lambda x: None if x is None else x if x in ("0", "1") else "net"
                a, b = kind(group[-1].halves[0].data), kind(half.data)
                if not separate and a is not None and b is not None and a != b:
                    group[-1].halves[1].select = "one"  # pass the carry on and use the next slice
                    open_g = False
            if open_g:
                group[-1].halves[1] = half
            else:
                if len(group) == rows:  # continue in another column through ordinary wires
                    groups.append(group)
                    group, start = [], mux[2] if mux else total[1]
                group.append(Slice(half))
                if len(group) == 1:
                    group[0].start = start
            if half.sum is not None:
                attach(group[-1], half, half.sum)
        groups.append(group)
    singles = []
    for out, table in net.tables.items():
        if not count.get(out):  # every reader is a carry stage that has its own copy
            continue
        half = Half(table)
        singles.append(half)
        found = [f for f in flop_of.get(out, ()) if f.name not in packed]
        if found:
            half.flop = found[0]
            packed.add(found[0].name)
    for f in net.flops:
        if f.name not in packed:
            half = Half(flop=f)
            half.direct = True
            singles.append(half)
    used = sum(map(len, groups))
    if 2 * used + len(singles) > 1.6 * room:
        singles = squeeze(singles, int(2 * used + len(singles) - 1.6 * room) + 1)
    groups += [[s] for s in pair(singles)]
    return groups, stages


def squeeze(halves, wanted):
    """Let up to `wanted` lone flip-flops share a half with an unrelated table."""
    flops = [h for h in halves if h.direct]
    tables = [h for h in halves if h.table and not h.flop]
    for flop, half in list(zip(flops, tables))[:wanted]:
        half.flop, half.direct = flop.flop, True
        halves.remove(flop)
    return halves


def bits_of(half):
    found = set(half.table.ins) if half.table else set()
    if half.table and half.table.out is not None:
        found.add(half.table.out)
    if half.flop:
        found.add(half.flop.q)
        if half.direct:
            found.add(half.flop.d)
    return found - {"0", "1"}


def pair(halves):
    """Two halves per slice, preferring halves that share nets."""
    nets, left, result = {}, dict(enumerate(halves)), []
    bits = [bits_of(h) for h in halves]
    for i, found in enumerate(bits):
        for b in found:
            nets.setdefault(b, []).append(i)

    def fits(a, b):
        """(F, G) or None."""
        x, y = halves[a], halves[b]
        if not agree(x.flop and x.flop.control(), y.flop and y.flop.control()):
            return None
        reverse = any(h.flop and h.flop.control()[4] != "0" for h in (x, y))
        for f, g in ((x, y), (y, x)):
            if not (reverse and g.direct):
                return f, g
        return None
    for i in range(len(halves)):
        if i not in left:
            continue
        del left[i]
        score = {}
        for b in bits[i]:
            if len(nets[b]) <= 32:
                for j in nets[b]:
                    if j in left:
                        score[j] = score.get(j, 0) + 1 / len(nets[b])
        order = sorted(score, key=lambda j: (-score[j], j))
        best = next((j for j in order if fits(i, j)), None)
        if best is None:
            result.append(i)
        else:
            del left[best]
            result.append((i, best))
    done, rest = [Slice(*fits(*r)) for r in result if isinstance(r, tuple)], [r for r in result if isinstance(r, int)]
    pools = {}
    for i in rest:  # second pass: anything that is allowed together
        own = halves[i].flop.control() if halves[i].flop else None
        for key in [own, None] if own else list(pools):
            pool = pools.get(key, [])
            mate = next((j for j in pool if fits(i, j)), None)
            if mate is not None:
                pool.remove(mate)
                done.append(Slice(*fits(i, mate)))
                break
        else:
            pools.setdefault(own, []).append(i)
    for pool in pools.values():
        done += [Slice(halves[i]) for i in pool]
    return done


def balance(pins, spot, goal, pull, steps):
    """New coordinates on one axis that make the nets short: a net pulls each end towards its outermost two.

    `pins` is [[(group or -1, distance from its foot, or the place if fixed)]]. `pull` is the force towards `goal`.
    The force of a net does not grow with its length. Solved by conjugate gradients. `fsum` gives the same sums in
    every version of Python, so that equal designs give equal files.
    """
    count = len(spot)
    diagonal, right, links = [1e-6] * count, [1e-6 * v for v in spot], []
    for net in pins:
        at = [spot[g] + o if g >= 0 else o for g, o in net]
        a, b = at.index(min(at)), len(at) - 1 - at[::-1].index(max(at))
        force = 1.0 / (len(at) - 1)
        for end in (a, b):
            other, shift = net[end]
            here = at[end]
            for k, (g, o) in enumerate(net):
                if g == other or (k == a and end == b):
                    continue
                w = force / max(abs(at[k] - here), 0.5)
                if g < 0:
                    diagonal[other] += w
                    right[other] += w * (o - shift)
                elif other < 0:
                    diagonal[g] += w
                    right[g] += w * (shift - o)
                else:
                    diagonal[g] += w
                    diagonal[other] += w
                    right[g] += w * (shift - o)
                    right[other] -= w * (shift - o)
                    links.append((g, other, w))
    if pull:
        for g in range(count):
            w = pull / max(abs(goal[g] - spot[g]), 0.5)
            diagonal[g] += w
            right[g] += w * goal[g]

    def times(x):
        y = [d * v for d, v in zip(diagonal, x)]
        for i, j, w in links:
            y[i] -= w * x[j]
            y[j] -= w * x[i]
        return y
    rest = [b - v for b, v in zip(right, times(spot))]
    way = step = [v / d for v, d in zip(rest, diagonal)]
    size = fsum(a * b for a, b in zip(rest, step))
    enough = max(size * 1e-5, 1e-9)
    for _ in range(steps):
        if size <= enough:
            break
        turned = times(way)
        far = size / fsum(a * b for a, b in zip(way, turned))
        spot = [a + far * b for a, b in zip(spot, way)]
        rest = [a - far * b for a, b in zip(rest, turned)]
        step = [v / d for v, d in zip(rest, diagonal)]
        size, before = fsum(a * b for a, b in zip(rest, step)), size
        way = [a + size / before * b for a, b in zip(step, way)]
    return spot


def spread(xs, ys, columns, rows, room, density):
    """Move slices as little as needed so that no part of the device is filled above `density`.

    The device is cut in halves again and again; what is too much for one half goes to the other one.
    `room[c][r]` is the number of places in the first c columns and r rows.
    """
    xs, ys, tile = list(xs), list(ys), round(1 / (rows[1] - rows[0]))
    stack = [(list(range(len(xs))), 0, len(columns), 0, len(rows))]
    while stack:
        items, west, east, south, north = stack.pop()
        if len(items) < 2 or east - west == 1 and north - south <= tile:
            for i in items:
                xs[i] = min(max(xs[i], columns[west]), columns[east - 1])
                ys[i] = min(max(ys[i], rows[south]), rows[north - 1])
            continue
        if east - west > 1 and (north - south <= tile or columns[east - 1] - columns[west] >= rows[north - 1] - rows[south]):
            m, key = (west + east) // 2, xs
            cut, halves = (columns[m - 1] + columns[m]) / 2, ((west, m, south, north), (m, east, south, north))
        else:
            m, key = south + max(1, (north - south) // 2 // tile) * tile, ys
            cut, halves = (rows[m - 1] + rows[m]) / 2, ((west, east, south, m), (west, east, m, north))
        one, two = (room[b][d] - room[a][d] - room[b][c] + room[a][c] for a, b, c, d in halves)
        items.sort(key=key.__getitem__)
        full = max(density, len(items) / max(one + two, 1))
        k = min(bisect_left(items, cut, key=key.__getitem__), int(one * full + 0.999))
        k = min(max(k, len(items) - int(two * full + 0.999)), len(items))
        stack += [(items[:k], *halves[0]), (items[k:], *halves[1])]
    return xs, ys


def gather(groups, columns, rows, nets, holes, density, rounds):
    """A first placement for many slices: [(column, row) of the foot of each group], not yet on whole places, and the
    density in the end. It starts at `density` and falls while the nets are long for the area that the slices take.

    By turns the nets pull the groups together and `spread` makes room. The pull towards the roomy placement
    grows until both agree. This finds the shape of the whole design, for which single moves would take very long.
    """
    room = [[0] * (len(rows) + 1)]
    for c in columns:
        line, run = [0], 0
        for r, below in zip(rows, room[-1][1:]):
            run += 0 if (c, r) in holes else 2
            line.append(run + below)
        room.append(line)
    base, foot, step = [], [], rows[1] - rows[0]
    for i, group in enumerate(groups):
        base += [i] * len(group)
        foot += [k * step for k in range(len(group))]
    across, along = [], []
    for pins, points in nets:
        ends = {}
        for p in pins:
            ends.setdefault(base[p], []).append(foot[p])
        if ends and 1 < len(ends) + len(points) and len(pins) + len(points) <= WIDE:
            across.append([(g, 0.0) for g in ends] + [(-1, c) for c, _ in points])
            along.append([(g, o) for g, at in ends.items() for o in sorted({min(at), max(at)})] + [(-1, r) for _, r in points])
    fixed = [p for _, points in nets for p in points] or [(columns[len(columns) // 2], rows[len(rows) // 2])]
    xs, ys = ([sum(p[k] for p in fixed) / len(fixed)] * len(groups) for k in (0, 1))
    for _ in range(5):
        xs, ys = balance(across, xs, None, 0, 30), balance(along, ys, None, 0, 30)
    best, least = None, min(1.0, max(density / 4, 1.2 * len(base) / room[-1][-1]))
    for turn in range(1, rounds + 1):
        a, b = spread([xs[g] for g in base], [ys[g] + o for g, o in zip(base, foot)], columns, rows, room, density)
        across_goal, along_goal = [0.0] * len(groups), [0.0] * len(groups)
        for g, x, y, o in zip(base, a, b, foot):
            across_goal[g] += x / len(groups[g])
            along_goal[g] += (y - o) / len(groups[g])
        length = 0
        for pins, goal in ((across, across_goal), (along, along_goal)):
            for net in pins:
                at = [goal[g] + o if g >= 0 else o for g, o in net]
                length += max(at) - min(at)
        crowd = length * density * 2 / step / len(base)  # a tile has 2 / step places
        if crowd > CROWD and density > least and rounds / 3 < turn < rounds - 4:
            density, best = max(least, density * max(0.8, CROWD / crowd)), None
        elif not best or length < best[0]:
            best = length, across_goal, along_goal
        xs = balance(across, xs, across_goal, 0.05 * turn, 12)
        ys = balance(along, ys, along_goal, 0.05 * turn, 12)
    return list(zip(*best[1:])), density


def settle(groups, columns, rows, spots, holds):
    """Give each group the nearest free places, long groups first: [first place of each group] or None."""
    height, step, result = len(rows), rows[1] - rows[0], [None] * len(groups)
    for i in sorted(range(len(groups)), key=lambda i: (-len(groups[i]), i)):
        size, (x, y), best, found = len(groups[i]), spots[i], 1e9, None
        middle = min(max(round((y - rows[0]) / step), 0), height - size)
        for c in sorted(range(len(columns)), key=lambda c: abs(columns[c] - x)):
            aside = abs(columns[c] - x)
            if aside >= best:
                break
            for d in range(height):
                if aside + (d - 1) * step >= best:
                    break
                for row in (middle - d, middle + d):
                    away = aside + abs(rows[row] - y) if 0 <= row <= height - size else best
                    for s in (2 * (c * height + row), 2 * (c * height + row) + 1):
                        if away < best and all(holds[s + 2 * k] is None for k in range(size)):
                            best, found = away, s
        if found is None:
            return None
        for k in range(size):
            holds[found + 2 * k] = -1
        result[i] = found
    return result


def place(groups, columns, rows, nets, seed, effort=1.0, holes=()):
    """Simulated annealing. `nets` is [([slice number], [(col, row)])]; returns [(col, row, half)].

    A large design starts from `gather`, a small one or one that does not fit that way from the middle of its pads.
    `holes` holds the (col, row) places without slices.
    """
    rng = random.Random(seed)
    height = len(rows)
    total = len(columns) * height * 2
    where_col = [columns[s // (2 * height)] for s in range(total)]
    where_row = [rows[s // 2 % height] for s in range(total)]
    number, member, base = 0, [], []
    for i, group in enumerate(groups):
        member.append(list(range(number, number + len(group))))
        base += [i] * len(group)
        number += len(group)
    site, holds = [None] * number, [None] * total
    missing = [s for s in range(total) if (where_col[s], where_row[s]) in holes] if holes else []
    if number > total - len(missing):
        raise ValueError(f"the design needs {number} slices, the device has {total - len(missing)}")
    for s in missing:  # held by a group that never moves
        holds[s] = number
    base.append(len(groups))
    fixed = [p for _, points in nets for p in points]
    foot = None
    if number >= LARGE:
        full = number / (total - len(missing))
        spots, density = gather(groups, columns, rows, nets, holes, max(0.7 - 0.1 * effort, (1 + full) / 2 if full > 0.5 else 0),
                                round(24 * min(effort, 1)))
        foot = settle(groups, columns, rows, spots, list(holds))
    middle = (sum(p[0] for p in fixed) / len(fixed), sum(p[1] for p in fixed) / len(fixed)) if fixed else \
        (columns[len(columns) // 2], rows[height // 2])
    spots = sorted(range(total), key=lambda s: (abs(where_col[s] - middle[0]) + abs(where_row[s] - middle[1]), s))
    for i in sorted(range(len(groups)), key=lambda i: (-len(groups[i]), i)):
        size = len(groups[i])
        for s in (foot[i],) if foot else spots:
            if s // 2 % height + size <= height and all(holds[s + 2 * k] is None for k in range(size)):
                for k in range(size):
                    holds[s + 2 * k], site[member[i][k]] = member[i][k], s + 2 * k
                break
        else:
            raise ValueError("the carry chains do not fit into the device")
    on = [[] for _ in range(number)]
    kept = [(pins, points) for pins, points in nets if pins and 1 < len(pins) + len(points) <= WIDE]
    for n, (pins, _) in enumerate(kept):
        for p in set(pins):
            on[p].append(n)
    outer = [(min(c for c, _ in q), max(c for c, _ in q), min(r for _, r in q), max(r for _, r in q)) if q else None
             for _, q in kept]
    pins_of = [sorted(set(p)) for p, _ in kept]

    def length(n):
        box = outer[n]
        s = site[pins_of[n][0]]
        a, b, c, d = box or (where_col[s], where_col[s], where_row[s], where_row[s])
        for p in pins_of[n]:
            s = site[p]
            x, y = where_col[s], where_row[s]
            if x < a:
                a = x
            if x > b:
                b = x
            if y < c:
                c = y
            if y > d:
                d = y
        return b - a + d - c
    cost = [length(n) for n in range(len(kept))]
    first = sum(cost)
    if not kept or number == 0:
        return [(where_col[s], where_row[s], s % 2) for s in site], first, first
    singles = [len(m) == 1 for m in member] + [False]
    if foot:  # only the last corrections, close by, and no area of two by two tiles fuller than the others
        moves, heat, span = int(30 * number * effort), 0.5, 4
        tall = 2 * round(1 / (rows[1] - rows[0]))
        area = [(s // (4 * height), s // 2 % height // tall) for s in range(total)]
        busy, limit = {}, int(4 * tall * density + 0.999)
        for s in site:
            busy[area[s]] = busy.get(area[s], 0) + 1
    else:
        moves, heat, span = int(min(220 * number + 2000, 160000) * effort), 4.0, max(len(columns), height)
    tried = taken = 0
    block = max(200, moves // 60)
    for step in range(moves):
        if step and step % block == 0:
            rate = taken / max(tried, 1)
            heat *= 0.8 if rate > 0.5 else 0.92 if rate > 0.15 else 0.85
            span = max(2, min(max(len(columns), height), int(span * (0.56 + rate) + 0.5)))
            tried = taken = 0
        s = rng.randrange(number)
        g = base[s]
        group = member[g]
        old = site[group[0]]
        col, row = divmod(old // 2, height)
        col = min(max(col + rng.randint(-span, span), 0), len(columns) - 1)
        row = min(max(row + rng.randint(-span, span), 0), height - len(group))
        new = (col * height + row) * 2 + rng.randrange(2)
        if new == old:
            continue
        a = [old + 2 * k for k in range(len(group))]
        b = [new + 2 * k for k in range(len(group))]
        others = [holds[x] for x in b]
        if any(o is not None and not singles[base[o]] for o in others) or (len(a) > 1 and set(a) & set(b)):
            continue
        if foot and others == [None] and busy.get(area[new], 0) >= limit and area[old] != area[new]:
            continue
        tried += 1
        for x, y, mine, other in zip(a, b, group, others):
            site[mine], holds[y], holds[x] = y, mine, other
            if other is not None:
                site[other] = x
        touched = set()
        for mine, other in zip(group, others):
            touched.update(on[mine])
            if other is not None:
                touched.update(on[other])
        fresh = [(n, length(n)) for n in touched]
        change = sum(v - cost[n] for n, v in fresh)
        if change <= 0 or (heat > 0.02 and rng.random() < 2.718281828 ** (-change / heat)):
            taken += 1
            for n, v in fresh:
                cost[n] = v
            if foot:
                for x, y, other in zip(a, b, others):
                    if other is None:
                        busy[area[x]] -= 1
                        busy[area[y]] = busy.get(area[y], 0) + 1
        else:
            for x, y, mine, other in zip(a, b, group, others):
                site[mine], holds[x], holds[y] = x, mine, other
                if other is not None:
                    site[other] = y
    return [(where_col[s], where_row[s], s % 2) for s in site], first, sum(cost)
