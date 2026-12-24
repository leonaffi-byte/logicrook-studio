# SPDX-License-Identifier: MPL-2.0
"""Block RAM and 18x18 multipliers of the Spartan-3 generation.

Which widths, write modes, clock edges and constant pins are used follows from
published images of the maker's tools, see results/open-spartan3/README.md. What
no image shows is not offered to Yosys: NO_CHANGE, start or reset values of the
output registers other than 0, separate byte enables, output registers.

For the packer and the router a block is a set of extra inputs and outputs of the
logic, the way pads are.
"""
from dataclasses import dataclass
import json

from open_virtex import require
import open_virtex_check
from open_virtex_check import need
import open_virtex_pack as packer

LOW = {1: 0, 2: 1, 4: 2, 9: 3, 18: 4, 36: 5}  # address pins that a port of this width does not use
ZERO = -1  # the net of a table that gives a constant 0; block data pins have no inverters
SHAPES = {  # widths and clock edges per family, as (name that ends in the number of address bits, widths)
    "S3": ([("BIT14", "1"), ("WORD12", "4 9 18 36")], "anyedge", "anyedge"),
    "S3E": ([("BIT14", "1 2"), ("WORD12", "4 9 18 36")], "anyedge", "posedge"),
    "S3A": ([("BIT14", "1"), ("WORD12", "4 9 18 36")], "posedge", "anyedge"),
    "S3ADSP": ([("WORD12", "4 9 18 36")], "posedge", "posedge"),
}
PORT = """  port srsw "{0}" {{
    width tied;
    clock {1};
    clken;
    rdsrst zero gated_clken;
    rdinit zero;
    portoption "WRITE_MODE" "WRITE_FIRST" {{ rdwr new; }}
    portoption "WRITE_MODE" "READ_FIRST" {{ rdwr old; wrtrans all old; }}
    optional;
  }}
"""
RAM_MAP = r"""
module \$__LR_RAM_ (...);
  parameter INIT = 0;
  parameter OPTION_SHAPE = "WORD12";
%s
  LR_RAMB16 #(.INIT(INIT), .SHAPE(OPTION_SHAPE), .WIDTH_A(PORT_A_WIDTH), .WIDTH_B(PORT_B_WIDTH),
    .MODE_A(PORT_A_OPTION_WRITE_MODE), .MODE_B(PORT_B_OPTION_WRITE_MODE), .USED_A(PORT_A_USED), .USED_B(PORT_B_USED),
    .RISING_A(PORT_A_CLK_POL), .RISING_B(PORT_B_CLK_POL)) _TECHMAP_REPLACE_ (
    .CLKA(PORT_A_CLK), .ENA(PORT_A_CLK_EN), .WEA(PORT_A_WR_EN), .RSTA(PORT_A_RD_SRST),
    .ADDRA(ADDR_A), .DIA(DI_A), .DOA(DO_A),
    .CLKB(PORT_B_CLK), .ENB(PORT_B_CLK_EN), .WEB(PORT_B_WR_EN), .RSTB(PORT_B_RD_SRST),
    .ADDRB(ADDR_B), .DIB(DI_B), .DOB(DO_B));
endmodule
"""
MAP_PORT = """  parameter PORT_{0}_WIDTH = 1;
  parameter PORT_{0}_USED = 0;
  parameter PORT_{0}_CLK_POL = 1;
  parameter PORT_{0}_OPTION_WRITE_MODE = "WRITE_FIRST";
  input PORT_{0}_CLK, PORT_{0}_CLK_EN, PORT_{0}_WR_EN, PORT_{0}_RD_SRST;
  input [{1}:0] PORT_{0}_ADDR;
  input [PORT_{0}_WIDTH-1:0] PORT_{0}_WR_DATA;
  output [PORT_{0}_WIDTH-1:0] PORT_{0}_RD_DATA;
  wire [13:0] ADDR_{0} = PORT_{0}_ADDR;
  wire [35:0] DI_{0} = PORT_{0}_WR_DATA, DO_{0};
  assign PORT_{0}_RD_DATA = DO_{0};"""
CELLS = """
(* blackbox *) module LR_RAMB16 ((* clkbuf_sink *) input CLKA, input ENA, WEA, RSTA, input [13:0] ADDRA, input [35:0] DIA,
  output [35:0] DOA, (* clkbuf_sink *) input CLKB, input ENB, WEB, RSTB, input [13:0] ADDRB, input [35:0] DIB, output [35:0] DOB);
  parameter INIT = 0; parameter SHAPE = "WORD12"; parameter WIDTH_A = 1; parameter WIDTH_B = 1;
  parameter MODE_A = "WRITE_FIRST"; parameter MODE_B = "WRITE_FIRST"; parameter USED_A = 0; parameter USED_B = 0;
  parameter RISING_A = 1; parameter RISING_B = 1;
endmodule
"""
MUL_MAP = r"""
module \$__LR_MUL (input [17:0] A, input [17:0] B, output [35:0] Y);
  parameter A_SIGNED = 0; parameter B_SIGNED = 0; parameter A_WIDTH = 0; parameter B_WIDTH = 0; parameter Y_WIDTH = 0;
  MULT18X18 _TECHMAP_REPLACE_ (.A(A), .B(B), .P(Y));
endmodule
"""


class DoesNotFit(ValueError):
    """The mapping to blocks has to be tried again with fewer of them. `what` is RAM or MULT; `never` says
    that a smaller number of them does not help."""
    def __init__(self, what, text, never=False):
        super().__init__(text)
        self.what, self.never = what, never


def family_of(grid):
    if not grid.new:
        return "S3E" if grid.wide else "S3"
    return "S3ADSP" if any(t.kind == "DSP" for t in grid.tiles) else "S3A"


def synthesis(dev, top, folder, smallest, cost):
    """Yosys commands that map memories and products. The rest is as in open_virtex.synthesize.

    `smallest`: least number of product bits for a multiplier block, None for no blocks.
    `cost`: weight of a memory bit in registers when Yosys chooses between those and a block.
    """
    kind = family_of(dev.grid)
    shapes, *edges = SHAPES[kind]
    text = "ram block $__LR_RAM_ {\n" + "".join(
        f'  option "SHAPE" "{name}" {{ abits {name[-2:]}; widths {widths} per_port; }}\n' for name, widths in shapes)
    text += "  cost 129;\n  init any;\n" + "".join(PORT.format(x, edge) for x, edge in zip("AB", edges)) + "}\n"
    (folder / "ram.txt").write_text(text)
    bits = max(int(name[-2:]) for name, _ in shapes)
    (folder / "ram_map.v").write_text(RAM_MAP % "\n".join(MAP_PORT.format(x, bits - 1) for x in "AB"))
    (folder / "mul_map.v").write_text(MUL_MAP)
    (folder / "cells.v").write_text(CELLS)
    run = f"synth_xilinx -family {dev.synthesis} -flatten -nowidelut -nosrl -nolutram -nobram -top {top} -run "
    multiply = []
    if smallest is not None:
        chosen = "t:$mul"
        if kind == "S3ADSP":  # only products that go to a register, see `absorb`
            fits = " ".join(f"r:{x}_WIDTH<=17 r:{x}_WIDTH<=18 r:{x}_SIGNED=1 %i %u %i" for x in "AB")
            flops = "$dff", "$dffe", "$sdff", "$sdffe", "$sdffce"
            chosen = (f"t:$mul {fits} {' '.join('t:' + f for f in flops)} {' '.join(['%u'] * (len(flops) - 1))} "
                      f"%ci6:+{','.join(flops)}[D]:+$mux[A,B,Y]:+$mul[Y] %i")
        multiply = [
            f"select -set products {chosen}",
            "techmap -map +/mul2dsp.v -map mul_map.v -D DSP_A_MAXWIDTH=18 -D DSP_B_MAXWIDTH=18 -D DSP_A_MINWIDTH=2 "
            f"-D DSP_B_MINWIDTH=2 -D DSP_Y_MINWIDTH={smallest} -D DSP_SIGNEDONLY=1 -D DSP_NAME=$__LR_MUL @products",
            "setattr -unset mul2dsp a:mul2dsp", "opt_expr -fine", "wreduce", "chtype -set $mul t:$__soft_mul"]
    return ["read_verilog -lib cells.v", run + "begin:map_dsp", *multiply, run + "coarse:map_memory",
            f"memory_libmap -lib ram.txt -logic-cost-rom {cost / 64} -logic-cost-ram {cost}",
            "techmap -map ram_map.v", run + "map_ffram:"]


@dataclass(frozen=True)
class Pin:
    """One pin of a block as an end of a net."""
    block: str
    pin: str


class Block:
    """What a netlist cell asks from a block: {pin: bit} for inputs and outputs, falling clocks and settings."""
    def __init__(self, name, kind, setting, pins):
        self.name, self.inputs, self.outputs, self.falling, self.values = name, {}, {}, set(), {}
        self.registered = False
        bus = lambda port: pins.get(port) if isinstance(pins.get(port, []), list) else [pins[port]]
        if kind == "MULT18X18":
            self.kind = "MULT"
            for port, table, size in (("A", self.inputs, 18), ("B", self.inputs, 18), ("P", self.outputs, 36)):
                bits = bus(port) or ["0"] * (size if port != "P" else 0)
                require(len(bits) == size or port == "P", f"{name}: {port} is not {size} bits wide")
                table.update((f"{port}[{i}]", "0" if bit == "x" else bit) for i, bit in enumerate(bits))
            return
        self.kind = "RAM"
        number = lambda key: int(setting[key].replace("x", "0"), 2)
        shape = setting["SHAPE"].strip()
        self.content(shape.startswith("BIT"), number("INIT"))
        for x in "AB":
            used, width = number("USED_" + x), number("WIDTH_" + x)
            self.values.update({"DATA_WIDTH_" + x: f"_{width if used else 1}",
                                "WRITE_MODE_" + x: setting["MODE_" + x].strip() if used else "WRITE_FIRST"})
            if not used:  # as the maker's tools leave it
                self.inputs.update({"CLK" + x: "1", "EN" + x: "1", "WE" + x: "0", "RST" + x: "0"})
                continue
            for pin in ("CLK", "EN", "WE", "RST"):
                bit = bus(pin + x)[0]
                self.inputs[pin + x] = "0" if bit == "x" else bit
            if not number("RISING_" + x):
                self.falling.add("CLK" + x)
            low, address = LOW[width], bus("ADDR" + x)[:int(shape[-2:])]
            shift = 14 - len(address)
            require(shift <= low, f"{name}: the address is too short")
            self.inputs.update((f"ADDR{x}[{i}]", "0" if address[i - shift] == "x" else address[i - shift])
                               for i in range(low, 14))
            for i in range(width):
                byte, bit = divmod(i, 9)
                pin = f"{x}[{i}]" if width < 9 else f"P{x}[{byte}]" if bit == 8 else f"{x}[{8 * byte + bit}]"
                if self.inputs["WE" + x] != "0" and bus("DI" + x)[i] != "x":
                    self.inputs["DI" + pin] = bus("DI" + x)[i]
                if i < len(bus("DO" + x)) and bus("DO" + x)[i] not in ("x", "0", "1"):
                    self.outputs["DO" + pin] = bus("DO" + x)[i]

    def content(self, bits, init):
        """Yosys keeps each parity bit next to its byte, the device has them in a table of their own."""
        data = parity = 0
        if bits:
            data = init
        else:
            for byte in range(2048):
                here = init >> 9 * byte & 511
                data |= (here & 255) << 8 * byte
                parity |= (here >> 8) << byte
        self.values.update(DATA=data, DATAP=parity)

    def bel(self, grid):
        return {"RAM": "BRAM", "MULT": "DSP" if family_of(grid) == "S3ADSP" else "MULT"}[self.kind]

    def settings(self, grid):
        """Every setting of the block in a device."""
        kind = family_of(grid)
        if self.kind == "MULT":
            if kind == "S3":
                return {"PREG": int(self.registered)}
            if kind in ("S3E", "S3A"):
                return {"PREG": int(self.registered), "AREG": 0, "BREG": 0, "PREG_CLKINVERSION": 0, "B_INPUT": "DIRECT"}
            zero = ("A0REG", "A1REG", "B0REG", "B1REG", "CARRYINREG", "CREG", "DREG", "OPMODEREG", "PREG")
            return {**dict.fromkeys(zero, 0), "MREG": 1, "B_INPUT": "DIRECT", "CARRYINSEL": "OPMODE5", "RSTTYPE": "SYNC"}
        delays = grid.db["devices"][grid.device]["data"]
        result = {**self.values, "INIT_A": 0, "INIT_B": 0, "SRVAL_A": 0, "SRVAL_B": 0,
                  "WW_VALUE_A": "NONE", "WW_VALUE_B": "NONE"}
        result.update((k, int(delays["BRAM_" + k], 2)) for k in ("WDEL_A", "WDEL_B", "DDEL_A", "DDEL_B")
                      if "BRAM_" + k in delays)
        if grid.new:
            result.update(ENABLE_A=1, ENABLE_B=1)
        if kind == "S3ADSP":
            result.update(DOA_REG=0, DOB_REG=0, RSTTYPE_A="SYNC", RSTTYPE_B="SYNC")
        return result

    def controls(self, grid):
        """{pin of the block: input} for control pins; those have an inverter in front. The rest are data pins."""
        kind = family_of(grid)
        if self.kind == "RAM":
            result = {pin: pin for pin in ("CLKA", "CLKB", "ENA", "ENB", "RSTA", "RSTB")}
            for x in "AB":  # one enable for all bytes
                result.update((f"WE{x}[{i}]", "WE" + x) for i in range(4 if grid.new else 1))
            return result
        if not self.registered:
            return {}
        if kind == "S3ADSP":
            return {"CLK": "CLK", "CEM": "CE", "RSTM": "R"}
        return {"CLK": "CLK", "CEP": "CE", "RSTP": "R"}

    def constants(self, grid):
        """Pins with a fixed level that the netlist does not mention."""
        if self.kind == "RAM":
            return {}
        if family_of(grid) == "S3ADSP":  # P = M: no addition, no pre-adder, no carry
            return {**{f"OPMODE[{i}]": str(int(i == 0)) for i in range(8)},
                    **{x + y: "0" for x in ("CE", "RST") for y in ("A", "B", "C", "D", "P", "CARRYIN", "OPMODE")}}
        idle = {} if self.registered else {"CLK": "1", "CEP": "1", "RSTP": "0"}
        return {**idle, **({"CEA": "1", "CEB": "1", "RSTA": "0", "RSTB": "0"} if grid.wide else {})}

    def pins(self, grid):
        """{pin of the block: bit} for every input that matters."""
        controls = self.controls(grid)
        own = {} if self.kind == "MULT" and not self.registered else {p: self.inputs[k] for p, k in controls.items()}
        data = {p: b for p, b in self.inputs.items() if "[" in p}
        return {**data, **own, **self.constants(grid)}


def entry(grid, kind, bel, pin):
    """The wire of a tile that leads to a block input. The multiplexers in front of a 3A multiplier stay at 0,
    which selects the general wires."""
    wire = grid.db["tiles"][kind]["bels"][bel]["in"][pin][0]
    if grid.db["wires"][wire % grid.count].startswith("IMUX_MULT"):
        sources = next(m[2] for m in grid.db["tiles"][kind]["mux"] if m[0] == wire)
        wire = dict(zip(sources[1::2], sources[::2]))[0]
    return wire


def is_control(pin):
    return pin.startswith(("CLK", "EN", "WE", "RST", "CE"))


def netlist_class(base):
    """A netlist class that also takes blocks and shows their pins as further ports of the logic."""
    class Netlist(base):
        def __init__(self, path, top):
            self.blocks = {}
            super().__init__(path, top)

        def accept(self, name, kind, setting, pins):
            if kind not in ("LR_RAMB16", "MULT18X18"):
                return super().accept(name, kind, setting, pins)
            block = self.blocks[name] = Block(name, kind, setting, pins)
            for pin, bit in block.outputs.items():
                self.reads[Pin(name, pin)] = bit

        def join(self, grid):
            """Move registers into multipliers, then add the inputs of all blocks to the logic. Returns the
            number of nets that need a constant 0."""
            self.simplify()
            for block in self.blocks.values():
                block.inputs = {p: self.bit(b) for p, b in block.inputs.items()}
                if block.kind == "RAM":
                    for x in "AB":
                        require(self.values_ok(block, x), f"{block.name}: port {x} has a constant clock")
            self.absorb()
            zeros = 0
            for name, block in self.blocks.items():
                if block.kind == "MULT" and not block.registered and family_of(grid) == "S3ADSP":
                    raise DoesNotFit("MULT", f"{name}: a multiplier of this family needs a register behind it", True)
                for pin, bit in block.pins(grid).items():
                    if bit == "0" and not is_control(pin):
                        bit, zeros = ZERO, zeros + 1
                    self.drives[Pin(name, pin)] = bit, "0"
            return zeros

        @staticmethod
        def values_ok(block, x):
            return block.values["DATA_WIDTH_" + x] == "_1" and not any(p.startswith("ADDR" + x) for p in block.inputs) \
                or block.inputs["CLK" + x] not in ("0", "1")

        def absorb(self):
            """Registers that hold a whole product and nothing else go into the multiplier."""
            count = packer.readers(self)
            for block in self.blocks.values():
                for bit in block.inputs.values():
                    count[bit] = count.get(bit, 0) + 1
            after = {}
            for f in self.flops:
                after.setdefault(f.d, []).append(f)
            for block in self.blocks.values():
                live = {p: b for p, b in block.outputs.items() if count.get(b)} if block.kind == "MULT" else {}
                flops = [after.get(b, [None])[0] for b in live.values()]
                if not live or None in flops or any(count[b] != 1 for b in live.values()):
                    continue
                f = flops[0]
                same = {(x.clock, x.falling, x.enable, x.reset) for x in flops}
                if len(same) > 1 or f.falling or any(x.start or x.reset != "0" and (x.value or not x.sync) for x in flops):
                    continue
                block.registered = True
                block.inputs.update(CLK=f.clock, CE=f.enable, R=f.reset)
                for pin, flop in zip(live, flops):
                    self.reads[Pin(block.name, pin)] = flop.q
                self.flops = [x for x in self.flops if x not in flops]
                for pin in set(block.outputs) - set(live):
                    del self.reads[Pin(block.name, pin)]
    return Netlist


class Blocks:
    """The blocks of a design and their places."""
    def __init__(self, dev, net):
        self.dev, self.net, self.site, self.taken = dev, net, {}, {}
        self.sites = {"RAM": [], "MULT": []}
        for tile in dev.grid.tiles:
            if tile.kind.startswith("BRAM"):
                self.sites["RAM"].append(tile)
                if family_of(dev.grid) != "S3ADSP":
                    self.sites["MULT"].append(tile)
            elif tile.kind == "DSP":
                self.sites["MULT"].append(tile)
        for kind, text in (("RAM", "block RAMs"), ("MULT", "multipliers")):
            wanted = sum(b.kind == kind for b in net.blocks.values())
            if wanted > len(self.sites[kind]):
                raise DoesNotFit(kind, f"the design needs {wanted} {text}, the device has {len(self.sites[kind])}")
        # On Spartan-3 and 3A a wide RAM port and a multiplier share input wires.
        self.wires = {n: {self.node(self.sites[b.kind][0], b, p) for p in b.pins(dev.grid)} for n, b in net.blocks.items()}
        self.order = sorted(net.blocks, key=lambda n: (net.blocks[n].kind != "RAM", -len(self.wires[n]), n))

    def node(self, tile, block, pin):
        """The wire to route to."""
        grid, bel = self.dev.grid, block.bel(self.dev.grid)
        own = grid.db["tiles"][tile.kind]["bels"][bel]["in"].get(pin)
        wire = own and entry(grid, tile.kind, bel, pin)
        return self.dev.node(tile, bel, pin) if not own or wire == own[0] else grid.wire_node(tile, wire)

    def fits(self, name, tile):
        """Can the block share the tile with the other one that is there?"""
        kind = self.net.blocks[name].kind
        if self.taken.get((id(tile), kind), name) != name:
            return False
        other = self.taken.get((id(tile), "MULT" if kind == "RAM" else "RAM"))
        return other is None or self.wires[name].isdisjoint(self.wires[other])

    def put(self, name, tile):
        kind = self.net.blocks[name].kind
        old = self.site.pop(name, None)
        if old:
            del self.taken[id(old), kind]
        if tile:
            self.site[name] = tile
            self.taken[id(tile), kind] = name

    def spread(self, nets, spot):
        """Move blocks to the places that make their nets short.

        `nets`: {bit: [end]}; `spot(end)` gives (col, row) or None for an end that has no place yet.
        """
        ends, first = {}, not self.site
        for bit, found in nets.items():
            blocks = {e[1].block for e in found if e[0] is None and isinstance(e[1], Pin)}
            if blocks and len(found) <= 60:
                fixed = [p for p in (spot(e) for e in found if not (e[0] is None and isinstance(e[1], Pin))) if p]
                for name in blocks:
                    ends.setdefault(name, []).append((fixed, blocks - {name}))
        place = lambda tile: (tile.col, tile.row + 1.5)

        def boxes(name):
            for fixed, others in ends.get(name, ()):
                points = fixed + [place(self.site[o]) for o in others if o in self.site]
                if points:
                    cols, rows = zip(*points)
                    yield min(cols), max(cols), min(rows), max(rows)

        def cost(tile, found):
            x, y = place(tile)
            return sum(max(a - x, x - b, 0) + max(c - y, y - d, 0) for a, b, c, d in found)
        for _ in range(1 if first else 3):
            moved = False
            for name in self.order:
                found = list(boxes(name))
                middle = self.dev.grid.columns / 2, self.dev.grid.rows / 2
                rank = sorted((cost(t, found), abs(t.col - middle[0]) + abs(t.row - middle[1]), t.col, t.row, i)
                              for i, t in enumerate(self.sites[self.net.blocks[name].kind]))
                old = self.site.get(name)
                for *_, i in rank:
                    tile = self.sites[self.net.blocks[name].kind][i]
                    if tile is old:
                        break
                    if self.fits(name, tile):
                        self.put(name, tile)
                        moved = True
                        break
                    if old and self.swap(name, tile, old, cost, boxes):
                        moved = True
                        break
                else:
                    raise DoesNotFit("MULT", "wide block RAMs and multipliers share input wires; there are too many of both")
            if not moved:
                break

    def swap(self, name, tile, old, cost, boxes):
        """Exchange two blocks of one kind if both together get shorter nets."""
        other = self.taken.get((id(tile), self.net.blocks[name].kind))
        if other is None:
            return False
        before = cost(old, list(boxes(name))) + cost(tile, list(boxes(other)))
        self.put(name, None)
        self.put(other, None)
        if self.fits(name, tile):
            self.put(name, tile)
            if self.fits(other, old):
                self.put(other, old)
                if cost(tile, list(boxes(name))) + cost(old, list(boxes(other))) < before - 1e-9:
                    return True
                self.put(other, None)
            self.put(name, None)
        self.put(name, old)
        self.put(other, tile)
        return False

    def write(self, out):
        grid = self.dev.grid
        for name, tile in self.site.items():
            block = self.net.blocks[name]
            bel = block.bel(grid)
            out.settings(tile, bel, block.settings(grid))
            for pin, bit in block.pins(grid).items():
                if is_control(pin):
                    falling = block.controls(grid).get(pin) in block.falling
                    out.pin(tile, bel, pin, bit == "0" or falling and bit != "1", bit in ("0", "1"))

    def label(self, name):
        tile = self.site[name]
        return f"X{tile.col}Y{tile.row}.{self.net.blocks[name].bel(self.dev.grid)}"


class Synth(open_virtex_check.Synth):
    """The synthesized netlist with its blocks set apart: {cell name: Block}."""
    def __init__(self, path, top):
        module = json.loads(path.read_text())["modules"][top]
        self.blocks = {}
        for name, cell in list(module["cells"].items()):
            if cell["type"] in ("LR_RAMB16", "MULT18X18"):
                pins = {p: b[0] if len(b) == 1 else b for p, b in cell["connections"].items()}
                self.blocks[name] = Block(name, cell["type"], cell.get("parameters", {}), pins)
                del module["cells"][name]
        logic = path.with_name("logic.json")
        logic.write_text(json.dumps({"modules": {top: module}}))
        super().__init__(logic, top)
        self.driver[ZERO] = "table", 0, []

    def no_loops(self):
        """A product may not depend on itself either."""
        products = {bit: ("product", 0, list(b.inputs.values()))
                    for b in self.blocks.values() if b.kind == "MULT" for bit in b.outputs.values()}
        own, self.driver = self.driver, {**self.driver, **products}
        super().no_loops()
        self.driver = own


class Compare(open_virtex_check.Compare):
    """`sites` maps the decoded name of a block to its netlist cell."""
    def __init__(self, synth, image, nets, pads, sites, grid):
        super().__init__(synth, image, nets, pads)
        self.sites, self.grid = sites, grid
        self.kinds = {(f"X{t.col}Y{t.row}", bel): t.kind for t in grid.tiles if t.kind.startswith(("BRAM", "DSP"))
                      for bel in grid.db["tiles"][t.kind]["bels"]}

    def run(self, outputs):
        image, everything = self.image, self.image.cells
        blocks = {n: c for n, c in everything.items() if c[0] in ("BRAM", "MULT", "DSP")}
        need(set(blocks) == set(self.sites), "the image has other blocks than the netlist")
        need(len(set(self.sites.values())) == len(self.sites), "two blocks stand for one netlist cell")
        ports = {}
        for cell, bit in self.nets.items():
            site, _, pin = cell.rpartition(".")
            if site in self.sites:
                ports.setdefault(site, {})[pin] = bit
        for site, (_, pins) in blocks.items():
            self.block(site, pins, self.synth.blocks[self.sites[site]], ports.get(site, {}))
        try:
            image.cells = {n: c for n, c in everything.items() if n not in blocks}
            return super().run(outputs)
        finally:
            image.cells = everything

    def level(self, bit):
        """A constant that a netlist bit always has, or the bit."""
        if bit in self.synth.driver:
            found = set()
            self.synth_leaves(bit, (), found, True)
            if not found:
                return str(self.synth_value(bit, {}))
        return bit

    def block(self, site, pins, block, ports):
        """Settings, contents and every wire of one block."""
        grid = self.grid
        if block.kind == "MULT":
            stores = {p: self.synth.flops.get(b) for p, b in ports.items() if b != block.outputs[p]}
            block.registered = bool(stores)
            if stores:
                need(len(stores) == len(ports) and all(stores.values()), f"{site}: only part of the product is stored")
                for pin, f in stores.items():
                    need(self.same(f["D"], block.outputs[pin]), f"{site}.{pin}: {f['name']} stores something else")
                    need(not f["falling"] and f["start"] in ("0", "x") and not f["to"], f"{site}: {f['name']} differs")
                    need(f["line"] == "0" or f["sync"], f"{site}: {f['name']} has an asynchronous reset")
                    for name, bit in (("CLK", f["C"]), ("CE", f["CE"]), ("R", f["line"])):
                        inner = next(p for p, k in block.controls(grid).items() if k == name)
                        self.equal(bit, pins[inner], f"{site}.{inner}")
                    block.inputs.update(CLK=f["C"], CE=f["CE"], R=f["line"])
        else:
            for pin, bit in ports.items():
                need(block.outputs.get(pin) == bit, f"{site}.{pin} is another output")
        for name, value in block.settings(grid).items():
            need(pins["=" + name] == value, f"{site}: wrong {name}")
        need({k for k in pins if k[0] == "="} == {"=" + k for k in block.settings(grid)}, f"{site}: unknown settings")
        for pin, bit in block.pins(grid).items():
            signal = pins[pin]
            if block.controls(grid).get(pin) in block.falling:
                need(signal not in (None, "0", "1") and signal[0] == "~", f"{site}.{pin}: wrong clock edge")
                signal = signal[1:]
            elif pin.startswith("CLK") and bit not in ("0", "1"):
                need(signal not in (None, "0", "1") and signal[0] != "~", f"{site}.{pin}: wrong clock edge")
            self.equal(bit, signal, f"{site}.{pin}")
        # A RAM and a multiplier beside it share wires. One may see what the other one needs.
        place, _, bel = site.partition(".")
        kind, near = self.kinds[place, bel], place + (".MULT" if bel == "BRAM" else ".BRAM")
        other = self.synth.blocks[self.sites[near]] if near in self.sites and (place, near.split(".")[1]) in self.kinds else None
        shared = {entry(grid, kind, other.bel(grid), p) for p in other.pins(grid) if "[" in p} if other else ()
        stray = [p for p, x in pins.items() if p[0] != "=" and p not in block.pins(grid) and x not in (None, "0", "1")
                 and entry(grid, kind, bel, p) not in shared]
        need(not stray, f"{site}: input {stray[0] if stray else ''} is connected for nothing")

    def same(self, a, b):
        """Is netlist bit `a` just a copy of `b`?"""
        while a != b:
            found = self.synth.driver.get(a)
            if not found or found[1:] != (2, found[2]) or len(found[2]) != 1:
                return False
            a = found[2][0]
        return True


# Simulation models of decoded blocks, for open_virtex_decode.verilog

def bus(net, p, pins):
    return "{" + ",".join(net(p[x]) for x in reversed(pins)) + "}"


def edge(clock):
    return f"{'neg' if clock[0] == '~' else 'pos'}edge {clock.lstrip('~')}"


def ram_model(cell, p, net):
    m = "m_" + net(cell + ".DOA[0]")
    lines = [f"reg [16383:0] {m} = 16384'h{p['=DATA']:x}; reg [2047:0] {m}p = 2048'h{p['=DATAP']:x};"]
    for x in "AB":
        width, mode = int(p["=DATA_WIDTH_" + x][1:]), p["=WRITE_MODE_" + x]
        low, parity = LOW[width], width // 9
        data, q, a = width - parity, f"{m}_{x}", f"{m}_{x}_a"
        need(mode in ("WRITE_FIRST", "READ_FIRST"), f"{cell}: write mode {mode} has no model")
        writes = {net(p[k]) for k in p if k.startswith(f"WE{x}[")}
        need(len(writes) == 1, f"{cell}: separate byte enables have no model")
        write, clock = writes.pop(), net(p["CLK" + x])
        old = f"{{{f'{m}p[{a} * {parity} +: {parity}], ' if parity else ''}{m}[{a} * {data} +: {data}]}}"
        lines.append(f"wire [{13 - low}:0] {a} = {bus(net, p, [f'ADDR{x}[{i}]' for i in range(low, 14)])};")
        lines.append(f"reg [{width - 1}:0] {q} = 0; wire [{width - 1}:0] {q}_d = " +
                     bus(net, p, [f"DI{x}[{i}]" for i in range(data)] + [f"DIP{x}[{i}]" for i in range(parity)]) + ";")
        store = f"{m}[{a} * {data} +: {data}] <= {q}_d[{data - 1}:0];" + (
            f" {m}p[{a} * {parity} +: {parity}] <= {q}_d[{width - 1}:{data}];" if parity else "")
        shown = f"{write} ? {q}_d : {old}" if mode == "WRITE_FIRST" else old
        lines.append(f"always @({edge(clock)}) if ({net(p['EN' + x])}) begin if ({write}) begin {store} end "
                     f"{q} <= {net(p['RST' + x])} ? {width}'b0 : {shown}; end" if clock[0] != "1" else "")
        lines += [f"assign {net(f'{cell}.DO{x}[{i}]')} = {q}[{i}];" for i in range(data)]
        lines += [f"assign {net(f'{cell}.DOP{x}[{i}]')} = {q}[{data + i}];" for i in range(parity)]
    return lines


def product_model(cell, p, net):
    """MULT18X18(S), or a DSP48A that only multiplies."""
    m, dsp = "p_" + net(cell + ".P[0]"), "=MREG" in p
    if dsp:
        need(p["=MREG"] == 1 and p["=PREG"] == 0, f"{cell}: these registers have no model")
        level = "".join(net(p[f"OPMODE[{i}]"]) + "," for i in reversed(range(8)))[:-1]
    lines = [f"wire signed [17:0] {m}_{x} = {bus(net, p, [f'{x}[{i}]' for i in range(18)])};" for x in "AB"]
    lines.append(f"wire signed [35:0] {m}_y = {m}_A * {m}_B;")
    if dsp or p["=PREG"]:
        enable, reset = (net(p[k]) for k in (("CEM", "RSTM") if dsp else ("CEP", "RSTP")))
        lines.append(f"reg [35:0] {m} = 0; always @({edge(net(p['CLK']))}) if ({reset}) {m} <= 0; else if ({enable}) {m} <= {m}_y;")
    else:
        lines.append(f"wire [35:0] {m} = {m}_y;")
    if dsp:  # any other operation than P = M shows as x
        lines.append(f"wire {m}_ok = {{{level}}} === 8'b1;")
        return lines + [f"assign {net(f'{cell}.P[{i}]')} = {m}_ok ? {m}[{i}] : 1'bx;" for i in range(36)]
    return lines + [f"assign {net(f'{cell}.P[{i}]')} = {m}[{i}];" for i in range(36)]


MODELS = {"BRAM": ram_model, "MULT": product_model, "DSP": product_model}
