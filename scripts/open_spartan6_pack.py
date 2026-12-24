# SPDX-License-Identifier: MPL-2.0
"""Pack LUTs, registers and carry cells into Spartan-6 slices and place them near their connections."""
from collections import defaultdict, deque
from math import exp
from random import Random

import open_spartan6_blocks as blocks
from open_spartan6_codec import need

FF = {"FDRE": "R", "FDSE": "S", "FDCE": "CLR", "FDPE": "PRE"}
FF.update({k + "_1": v for k, v in FF.items()})
OUTPUTS = ("O", "Q", "CO") + blocks.OUTPUTS
CLOCKS = ("C",) + blocks.CLOCKS
WIDE = 16


def control(kind, p):
    """Everything four registers of one slice share. Constants switch the pin off."""
    base = kind.removesuffix("_1")
    ce, sr = p["CE"], p[FF[kind]]
    return (p["C"], kind != base, None if ce == "1" else ce, None if sr == "0" else sr,
            base in ("FDRE", "FDSE") if sr != "0" else None)


class Slice:
    def __init__(self, ctrl=None, carry=None):
        self.ctrl, self.carry, self.at = ctrl, carry, None
        self.luts, self.ffs = [None]*4, [None]*4

    def cells(self):
        return [i for i in self.luts if i is not None] + [f[0] for f in self.ffs if f] + \
            ([] if self.carry is None else [self.carry])


def is_lut(kind):
    return kind.startswith("LUT")


def readers(items):
    result = defaultdict(list)
    for i, (_, p, _) in enumerate(items):
        for pin, nets in p.items():
            if pin not in OUTPUTS:
                for j, net in enumerate(nets if isinstance(nets, list) else [nets]):
                    if isinstance(net, int):
                        result[net].append((i, pin, j))
    return result


def separate(items):
    """A slice position has one shared exit for sum and carry.

    Where a design reads both, take the carry from the next position. With its select at zero, the sum
    there equals the incoming carry.
    """
    items = [(k, {n: list(v) if isinstance(v, list) else v for n, v in p.items()}, init) for k, p, init in items]
    fresh = 1 + max((n for _, p, _ in items for v in p.values() for n in (v if isinstance(v, list) else [v])
                     if isinstance(n, int)), default=0)
    uses = readers(items)
    for i in range(len(items)):
        k, p, _ = items[i]
        if k != "CARRY4":
            continue
        for j in range(4):
            taps = [u for u in uses[p["CO"][j]] if u[1] != "CI"]
            if not taps or not uses[p["O"][j]]:
                continue
            if len(uses[p["O"][j]]) == 1 and uses[p["O"][j]][0][1] == "D":
                # The register next to it takes the sum.
                continue
            fresh += 1
            if j < 3:
                need(p["S"][j+1] in ("0", "x") and not uses[p["O"][j+1]], "sum and carry share one output")
                p["S"][j+1] = "0"
                p["O"][j+1] = fresh
            else:
                need(len(taps) == len(uses[p["CO"][3]]), "sum and carry share one output")
                blank = [fresh + 1 + n for n in range(7)]
                items.append(("CARRY4", dict(CI=p["CO"][3], CYINIT="0", S=["0"]*4, DI=["0"]*4,
                                             O=[fresh]+blank[:3], CO=blank[3:]), None))
                old, fresh = fresh, fresh + 7
                uses[old] = []
            target = fresh if j < 3 else old
            for i2, pin, n in taps:
                q = items[i2][1]
                if isinstance(q[pin], list):
                    q[pin][n] = target
                else:
                    q[pin] = target
            uses[target] = taps
            uses[p["CO"][j]] = [u for u in uses[p["CO"][j]] if u[1] == "CI"]
    return items


def chains(items):
    carry = {i: p for i, (k, p, _) in enumerate(items) if k == "CARRY4"}
    above = {}
    for i, p in carry.items():
        if p["CI"] != "0":
            need(p["CI"] not in above and p["CYINIT"] == "0", "carry input must come from one CARRY4 below")
            above[p["CI"]] = i
    result, seen = [], set()
    for first, p in carry.items():
        if p["CI"] != "0":
            continue
        chain = [first]
        while carry[chain[-1]]["CO"][3] in above:
            chain.append(above[carry[chain[-1]]["CO"][3]])
        result.append(chain)
        seen.update(chain)
    need(len(seen) == len(carry), "carry input must come from the preceding CARRY4")
    return result


def ranks(items, uses, driver):
    """Breadth-first order of the cells from the pads, over nets with few loads."""
    near = defaultdict(list)
    for net, taps in uses.items():
        if net in driver and len(taps) <= WIDE:
            for i, _, _ in taps:
                near[i].append(driver[net])
                near[driver[net]].append(i)
    order, queue = {}, deque(i for i, (k, _, _) in enumerate(items) if "BUF" in k)
    rest = iter(range(len(items)))
    while len(order) < len(items):
        if not queue:
            queue.append(next(i for i in rest if i not in order))
        i = queue.popleft()
        if i not in order:
            order[i] = len(order)
            queue.extend(n for n in near[i] if n not in order)
    return order


def pack(items, limit):
    """Slices in connection order, plus the carry chains as lists of slice numbers."""
    driver = {net: i for i, (_, p, _) in enumerate(items) for pin in OUTPUTS if pin in p
              for net in (p[pin] if isinstance(p[pin], list) else [p[pin]])}
    uses = readers(items)
    order = ranks(items, uses, driver)
    taken, slices, stacks = set(), [], []

    for chain in chains(items):
        stack = []
        for i in chain:
            p, s = items[i][1], Slice(carry=i)
            for j in range(4):
                lut = driver.get(p["S"][j])
                if lut is None or not is_lut(items[lut][0]) or lut in taken:
                    continue
                pins = {n for pin, n in items[lut][1].items() if pin != "O" and isinstance(n, int)}
                if len(pins | ({p["DI"][j]} if isinstance(p["DI"][j], int) else set())) <= 5:
                    s.luts[j] = lut
                    taken.add(lut)
            for j in range(4):
                for net, source in ((p["O"][j], "XOR"), (p["CO"][j], "CY")):
                    for f, pin, _ in uses[net]:
                        kind, q, _ = items[f]
                        if pin == "D" and f not in taken and s.ffs[j] is None and \
                                control(kind, q) == (s.ctrl or control(kind, q)):
                            s.ffs[j], s.ctrl = (f, source), control(kind, q)
                            taken.add(f)
            stack.append(len(slices))
            slices.append(s)
        stacks.append(stack)

    groups = defaultdict(list)
    for i in sorted((i for i, (k, _, _) in enumerate(items) if k in FF and i not in taken), key=order.get):
        kind, p, _ = items[i]
        lut = driver.get(p["D"])
        if lut is not None and is_lut(items[lut][0]) and lut not in taken:
            taken.add(lut)
        else:
            lut = None
        taken.add(i)
        groups[control(kind, p)].append((lut, i))
    for ctrl, units in groups.items():
        for n in range(0, len(units), 4):
            s = Slice(ctrl)
            for j, (lut, ff) in enumerate(units[n:n+4]):
                s.luts[j], s.ffs[j] = lut, (ff, "O6" if lut is not None else "X")
            slices.append(s)

    loose = sorted((i for i, (k, _, _) in enumerate(items) if is_lut(k) and i not in taken), key=order.get)
    room = [s for s in slices if s.carry is None and None in s.luts]
    dense = len(slices) + (len(loose)+3)//4 > limit*3//4
    touch = defaultdict(list)

    def nets(i):
        return {n for pin, v in items[i][1].items() for n in (v if isinstance(v, list) else [v])
                if isinstance(n, int) and pin != "C" and len(uses[n]) <= WIDE}

    for s in room:
        for i in s.cells():
            for net in nets(i):
                touch[net].append(s)
    last = None
    for i in loose:
        score = defaultdict(int)
        found = {}
        for net in nets(i):
            for s in touch[net]:
                if None in s.luts:
                    score[id(s)] += 1
                    found[id(s)] = s
        if found:
            s = found[max(score, key=score.get)]
        elif dense and (spare := next((s for s in room if None in s.luts), None)):
            s = spare
        elif last is not None and None in last.luts:
            s = last
        else:
            s = last = Slice()
            slices.append(s)
        s.luts[s.luts.index(None)] = i
        for net in nets(i):
            if s not in touch[net]:
                touch[net].append(s)
    need(len(slices) <= limit, f"design needs {len(slices)} slices, the device has {limit}")
    return slices, stacks, order


def place(items, slices, stacks, order, chip, pads):
    """Put each slice on the free site closest to what it connects to. Pads are fixed."""
    free = {(x, y): [0, 1] for x in range(chip.width) for y in range(chip.height) if chip.logic(x, y)}
    home, uses = {}, readers(items)
    spots = defaultdict(list)
    for i, xy in pads.items():
        home[i] = xy

    def cell_nets(i):
        return [n for v in items[i][1].values() for n in (v if isinstance(v, list) else [v]) if isinstance(n, int)]

    count = {n: len(uses[n]) for i in range(len(items)) for n in cell_nets(i)}
    for i, xy in home.items():
        for n in cell_nets(i):
            spots[n].append(xy)

    def target(cells):
        sx = sy = total = 0
        for i in cells:
            for n in cell_nets(i):
                if spots[n] and count[n] <= 2*WIDE:
                    weight = 1/(count[n] + 1)
                    for x, y in spots[n]:
                        sx, sy, total = sx + weight*x, sy + weight*y, total + weight
        return (round(sx/total), round(sy/total)) if total else (chip.clk, chip.mid)

    def ring(cx, cy):
        for r in range(chip.width + chip.height):
            for dx in range(-r, r+1):
                x, d = cx + dx, r - abs(dx)
                if 0 <= x < chip.width:
                    for y in (cy-d, cy+d) if d else (cy,):
                        if (x, y) in free:
                            yield x, y

    def settle(s, x, y, n):
        s.at = x, y, n
        free[x, y].remove(n)
        if not free[x, y]:
            del free[x, y]
        for i in s.cells():
            for net in cell_nets(i):
                spots[net].append((x, y))

    for stack in sorted(stacks, key=len, reverse=True):
        cx, cy = target([i for n in stack for i in slices[n].cells()])
        half = len(stack)//2
        spot = next(((x, y-half) for x, y in ring(cx, cy)
                     if all(0 in free.get((x, y-half+d), ()) for d in range(len(stack)))), None)
        need(spot, "no space for a carry chain")
        for d, n in enumerate(stack):
            settle(slices[n], spot[0], spot[1]+d, 0)
    rest = [s for s in slices if s.at is None]
    rest.sort(key=lambda s: min(order[i] for i in s.cells()))
    # While cells are plentiful each gets one slice, which leaves twice the wires for it.
    second, single = {}, len(free)*9//10
    for i, s in enumerate(rest):
        if i == single:
            free.update(second)
        x, y = next(ring(*target(s.cells())))
        settle(s, x, y, free[x, y][-1])
        if i < single and (x, y) in free:
            second[x, y] = free.pop((x, y))
    refine(items, slices, rest, pads, chip)


def refine(items, slices, rest, pads, chip):
    """Swap or move slices without a carry cell towards their connections while the nets get shorter."""
    if len(rest) < 2:
        return
    nets, touch = {}, []
    for owner, cells, at in [*((None, [i], xy) for i, xy in pads.items()), *((s, s.cells(), s.at) for s in slices)]:
        for net in {n for i in cells for pin, v in items[i][1].items() if pin not in CLOCKS
                    for n in (v if isinstance(v, list) else [v]) if isinstance(n, int)}:
            nets.setdefault(net, []).append((owner, at))
    movable = {id(s): i for i, s in enumerate(rest)}
    spots = [s.at for s in rest]
    touch = [[] for _ in rest]
    members = []
    for net, ends in sorted(nets.items()):
        if 2 <= len(ends) <= 2*WIDE:
            own = [movable[id(s)] for s, _ in ends if id(s) in movable]
            for i in own:
                touch[i].append(len(members))
            members.append((own, [at for s, at in ends if id(s) not in movable]))

    def length(net):
        own, fixed = members[net]
        xs, ys = [spots[i][0] for i in own], [spots[i][1] for i in own]
        xs += [at[0] for at in fixed]
        ys += [at[1] for at in fixed]
        return max(xs) - min(xs) + max(ys) - min(ys)

    size = [length(net) for net in range(len(members))]
    where = {at: i for i, at in enumerate(spots)}
    taken = {s.at[:2] for s in slices}
    sites = {(x, y) for x in range(chip.width) for y in range(chip.height) if chip.logic(x, y)}
    rnd = Random(1)
    moves = min(40000, 60*len(rest))
    heat = 3.0
    for step in range(moves):
        i = rnd.randrange(len(rest))
        if not touch[i]:
            continue
        own, fixed = members[rnd.choice(touch[i])]
        ends = len(own) + len(fixed)
        k = rnd.randrange(ends)
        x, y = (spots[own[k]] if k < len(own) else fixed[k-len(own)])[:2]
        at = x + rnd.randint(-2, 2), y + rnd.randint(-2, 2)
        old = spots[i]
        j = where.get((*at, 0), where.get((*at, 1)))
        if j == i:
            continue
        if j is None and (at in taken or at not in sites):
            continue
        new = spots[j] if j is not None else (*at, 1)
        changed = set(touch[i]) | set(touch[j] if j is not None else ())
        spots[i] = new
        if j is not None:
            spots[j] = old
        after = {net: length(net) for net in changed}
        gain = sum(size[net] - value for net, value in after.items())
        if gain >= 0 or rnd.random() < exp(gain/(heat*(1 - step/moves) + 0.01)):
            for net, value in after.items():
                size[net] = value
            where[new] = i
            if j is not None:
                where[old] = j
            else:
                del where[old]
                taken.add(at)
                if (*old[:2], 1 - old[2]) not in where:
                    taken.discard(old[:2])
        else:
            spots[i] = old
            if j is not None:
                spots[j] = new
    for s, at in zip(rest, spots):
        s.at = at
