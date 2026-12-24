# SPDX-License-Identifier: MPL-2.0
"""Compare a decoded cell and routing graph with Yosys primitives.

Placement identifies named outputs. Recover inputs, truth tables, flip-flop
modes and the carry recurrence from image bits, independently of packing.
"""
from open_ice65_image import require


def compare(impl, tiles, actual, memory):
    cells = list(impl.design["cells"].values())

    def attr(loc, name):
        field, inv = impl.db["tiles"][impl.kinds[loc]]["attr"][name]
        return sum(1 << i for i, b in enumerate(field) if b in tiles.get(loc, ())) ^ int(inv)

    def wire(loc, name):
        return actual.get((*loc, name), "1" if name == "IMUX_CE" else "0")

    def conn(c, name, default=None):
        return (c["connections"].get(name) or [default])[0]

    def check_signal(loc, name, target):
        require(wire(loc, name) == target, f"Decoded net differs on {loc} {name}")

    def origin(net):
        x, y, name = impl.sources[net][0]
        require(name.startswith("OUT_LC["), f"No logic driver for {net}")
        return (x, y), int(name[7:-1])

    def lut(loc, z):
        prefix = f"LC[{z}]."
        return (attr(loc, prefix+"LUT_INIT"), attr(loc, prefix+"FF_ENABLE"),
                [wire(loc, f"IMUX_LC_I{k}[{z}]") for k in range(4)])

    def carry_in(loc, z):
        if z == 0:
            sel = attr(loc, "LC[0].MUX_CI")
            require(sel in (0, 1), "Unexpected cascaded carry input")
            return str(sel)
        prev = z-1
        require(attr(loc, f"LC[{prev}].CARRY_ENABLE"), "Broken carry chain")
        _, _, (_, a, b, _) = lut(loc, prev)
        if a == b:
            return a
        # The previous carry is exposed on this cell's output via I3.
        value, reg, ins = lut(loc, z)
        require(value == 0xff00 and not reg and ins[3] == "SPECIAL_CI", "Missing carry tap")
        node = (*loc, f"OUT_LC[{z}]")
        return next((n for n, drivers in impl.sources.items() if node in drivers), None)

    ios, tristates = {}, {}
    memories = iter(impl.ram_sites)
    for c in cells:
        kind = c["type"]
        if kind == "SB_LUT4":
            net = conn(c, "O")
            loc, z = origin(impl.fused.get(net, net))
            value, reg, ins = lut(loc, z)
            require(reg == (net in impl.fused) and value == int(c["parameters"]["LUT_INIT"], 2) and
                    ins == [conn(c, f"I{i}", "0") for i in range(4)], "Decoded LUT differs")
        elif kind.startswith("SB_DFF"):
            loc, z = origin(conn(c, "Q"))
            value, reg, ins = lut(loc, z)
            data = conn(c, "D")
            if data in impl.fused:
                require(reg and impl.fused[data] == conn(c, "Q"), "Decoded LUT-to-register link differs")
            else:
                require(reg and value == 0xaaaa and ins[0] == data, "Decoded DFF data differs")
            check_signal(loc, "IMUX_CLK", conn(c, "C"))
            check_signal(loc, "IMUX_CE", conn(c, "E", "1"))
            check_signal(loc, "IMUX_RST", conn(c, "S", conn(c, "R", "0")))
            require(attr(loc, f"LC[{z}].FF_SR_VALUE") == ("S" in c["connections"]) and
                    attr(loc, f"LC[{z}].FF_SR_ASYNC") ==
                    (kind in {"SB_DFFR", "SB_DFFS", "SB_DFFER", "SB_DFFES"}), "Decoded DFF mode differs")
        elif kind == "SB_CARRY":
            loc, tap = origin(conn(c, "CO"))
            value, reg, ins = lut(loc, tap)
            require(tap and not reg and value == 0xff00 and ins[3] == "SPECIAL_CI"
                    and attr(loc, f"LC[{tap-1}].CARRY_ENABLE"), "Decoded carry output differs")
            _, _, args = lut(loc, tap-1)
            require(args[1:3] == [conn(c, "I0"), conn(c, "I1")] and
                    carry_in(loc, tap-1) == conn(c, "CI"), "Decoded carry equation differs")
        elif kind == "SB_IO":
            ios[conn(c, "PACKAGE_PIN")] = c
        elif kind == "$_TBUF_":
            tristates[conn(c, "Y")] = c
        elif kind == "SB_GB":
            index = impl.globals[conn(c, "GLOBAL_BUFFER_OUTPUT")]
            signal = conn(c, "USER_SIGNAL_TO_GLOBAL_BUFFER")
            if tuple(impl.db["roots"][impl.family][index]) in impl.clocks:
                require(impl.chip["gb"][index] == impl.inputs[signal], "Global buffer input differs")
            else:
                check_signal(tuple(impl.chip["ingress"][int(index)]), "IMUX_IO_EXTRA", signal)
        elif kind == "SB_RAM40_4K":
            x, y = next(memories)
            spec = impl.db["ram"]["P01" if impl.die == "P01" else "L04"]
            # Project Combine prints INIT[4095] first. Recover each 16-bit
            # memory word in address order directly from the physical bank.
            mid = impl.geom.y // 2
            bank = (2 if x >= impl.geom.x//2 else 0) + int(y >= mid)
            base = (y - (mid if y >= mid else 1)) * 8
            for chunk in range(16):
                value = 0
                for addr in range(16):
                    row = 16*chunk + addr
                    for bit in range(16):
                        if (bank, row, base+15-bit) in memory:
                            value |= 1 << (16*addr+bit)
                expected = int(c["parameters"].get(f"INIT_{chunk:X}", "0"), 2)
                require(value == expected, f"RAM initialization differs at {x},{y} chunk {chunk}")
            for key, (dy, name) in spec["ports"].items():
                group, _, sub = key.partition("[")
                idx = int(sub[:-1]) if sub else 0
                bits = c["connections"].get(group, [])
                if idx >= len(bits) or bits[idx] == "x":
                    continue
                if group == "RDATA":
                    if isinstance(bits[idx], int):
                        require((x, y+dy, name) in impl.sources[bits[idx]], "RAM output pin differs")
                else:
                    check_signal((x, y+dy), name, bits[idx])
        else:
            raise ValueError(f"No comparison for {kind}")

    for name, (net, direction) in impl.ports.items():
        x, y, z = impl.pads[impl.pins[name]][:3]
        loc = x, y
        mode = attr(loc, f"IOI[{z}].PIN_TYPE")
        if net in ios:
            c = ios[net]
            require(mode == int(c["parameters"].get("PIN_TYPE", "0"), 2), "SB_IO mode differs")
            din, dout, enable = conn(c, "D_IN_0"), conn(c, "D_OUT_0"), conn(c, "OUTPUT_ENABLE")
            for key, wire_name in (("INPUT_CLK", "IMUX_IO_ICLK"), ("OUTPUT_CLK", "IMUX_IO_OCLK")):
                if conn(c, key) is not None:
                    check_signal(loc, wire_name, conn(c, key))
        elif net in tristates:
            require(mode == 41, "Tri-state mode differs")
            din = net if direction == "inout" else None
            dout, enable = conn(tristates[net], "A"), conn(tristates[net], "E")
        else:
            require(mode == (1 if direction == "input" else 25), "Pad direction differs")
            din, dout = (net, None) if direction == "input" else (None, net)
            enable = None
        if din is not None:
            require((x, y, f"OUT_LC[{2*z}]") in impl.sources[din], "Input pad differs")
        if mode >> 4:
            check_signal(loc, f"IMUX_IO_DOUT0[{z}]", dout)
        if mode >> 4 >= 2:
            check_signal(loc, f"IMUX_IO_OE[{z}]", enable)
    for net in ("0", "1"):
        if net in impl.sources:
            value, reg, _ = lut(*origin(net))
            require(not reg and value == int(net)*65535, "Incorrect constant driver")

