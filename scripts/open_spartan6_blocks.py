# SPDX-License-Identifier: MPL-2.0
"""Block RAMs and multipliers of a Spartan-6: synthesis, sites, settings and contents.

A memory takes a whole RAMB16BWER in true dual-port mode, a multiplier one DSP48A1 without registers.
The settings are those ISE writes in published images, see results/open-spartan6/README.md.
"""
from collections import defaultdict

from open_spartan6_codec import DB, RAM, need

MEMORY, PRODUCT = "LR_S6_RAM", "LR_S6_MUL"
OUTPUTS = ("DOA", "DOB", "P")
CLOCKS = ("CLKA", "CLKB")
WIDTHS = (1, 2, 4, 9, 18, 36)
MODES = ("WRITE_FIRST", "READ_FIRST")
SIZE = 18432
# A smaller memory or product stays in slices. Each step is tried when the blocks of the device run out.
# The first number is the cost of a memory bit in slices, of which 129 are worth a block. The other is
# the narrowest product that gets a multiplier. Zero turns the blocks off.
MEMORY_STEPS = (1, .25, .0625, .015625, 0)
PRODUCT_STEPS = (9, 18, 28, 36, 0)

# READ_FIRST is not safe with independent clocks. A read during a write of the other port returns the old
# data only while that port is READ_FIRST. Yosys adds logic for every other promise the source makes.
LIBRARY = """ram block $__LR_S6_RAM_%s_ {
  byte 9;
  abits 14;
  widths 1 2 4 9 18 36 per_port;
  cost %d;
  init any;
  port srsw "A" "B" {
    width tied;
    clock posedge%s;
    clken;
    rdinit zero;
    portoption "WRITE_MODE" "WRITE_FIRST" { rdwr new; }%s
    optional;
  }
}
"""
OLD = '\n    portoption "WRITE_MODE" "READ_FIRST" { rdwr old; wrtrans all old; }'
CELL = """(* blackbox *) module LR_S6_RAM (...);
  parameter [18431:0] CONTENTS = 0;
%s
endmodule
(* blackbox *) module LR_S6_MUL (input [17:0] A, B, output [35:0] P); endmodule
"""
CELL_PORT = """  parameter WIDTH_@ = 9, USED_@ = 0, MODE_@ = "WRITE_FIRST";
  (* clkbuf_sink *) input CLK@;
  input EN@;
  input [3:0] WE@;
  input [13:0] ADDR@;
  input [35:0] DI@;
  output [35:0] DO@;"""
MAP = r"""module \$__LR_S6_RAM_%s_ (...);
  input CLK_C;
  parameter [18431:0] INIT = 0;
%s
  LR_S6_RAM #(.CONTENTS(INIT), %s) _TECHMAP_REPLACE_ (%s);
endmodule
"""
MAP_PORT = """  parameter PORT_@_WIDTH = 9, PORT_@_USED = 0, PORT_@_OPTION_WRITE_MODE = "WRITE_FIRST";
  parameter PORT_@_WR_EN_WIDTH = 1;
  input PORT_@_CLK, PORT_@_CLK_EN;
  input [PORT_@_WR_EN_WIDTH-1:0] PORT_@_WR_EN;
  input [13:0] PORT_@_ADDR;
  input [PORT_@_WIDTH-1:0] PORT_@_WR_DATA;
  output [PORT_@_WIDTH-1:0] PORT_@_RD_DATA;
  wire [3:0] we@ = {4{PORT_@_WR_EN}};
  wire [35:0] di@ = PORT_@_WR_DATA, do@;
  assign PORT_@_RD_DATA = do@;"""
MAP_PARAMETERS = ".WIDTH_@(PORT_@_WIDTH), .USED_@(PORT_@_USED), .MODE_@(PORT_@_OPTION_WRITE_MODE)"
MAP_PINS = ".CLK@(PORT_@_CLK), .EN@(PORT_@_CLK_EN), .WE@(we@), .ADDR@(PORT_@_ADDR), .DI@(di@), .DO@(do@)"
MULTIPLY = r"""module \$__LR_S6_MUL_ (input [17:0] A, B, output [35:0] Y);
  parameter A_SIGNED = 0, B_SIGNED = 0, A_WIDTH = 0, B_WIDTH = 0, Y_WIDTH = 0;
  LR_S6_MUL _TECHMAP_REPLACE_ (.A(A), .B(B), .P(Y));
endmodule
"""


def probe(what):
    """Stop the run when nothing matches. The count tells this stop from a real error."""
    return [f"tee -q -o blocks.log select -count {what}", f"select -assert-any {what}"]


def synthesis(folder, command, memory, product):
    """The steps of synth_xilinx with own mapping of memories and products in between."""
    def both(text, joint="\n"):
        return joint.join(text.replace("@", p) for p in "AB")

    (folder / "blocks.txt").write_text(LIBRARY % ("ONE", 129, ' "C"', OLD) + LIBRARY % ("TWO", 130, "", ""),
                                       newline="\n")
    (folder / "cells.v").write_text(CELL % both(CELL_PORT), newline="\n")
    (folder / "map.v").write_text("".join(MAP % (kind, both(MAP_PORT), both(MAP_PARAMETERS, ", "),
                                                 both(MAP_PINS, ", ")) for kind in ("ONE", "TWO")), newline="\n")
    (folder / "multiply.v").write_text(MULTIPLY, newline="\n")
    lines = ["read_verilog -lib cells.v", command + " -run begin:map_dsp"]
    if product:
        lines += ["techmap -map +/mul2dsp.v -map multiply.v -D DSP_A_MAXWIDTH=18 -D DSP_B_MAXWIDTH=18 "
                  "-D DSP_A_MINWIDTH=2 -D DSP_B_MINWIDTH=2 -D DSP_SIGNEDONLY=1 "
                  f"-D DSP_Y_MINWIDTH={product} -D DSP_NAME=$__LR_S6_MUL_ t:$mul",
                  "setattr -unset mul2dsp a:mul2dsp", "chtype -set $mul t:$__soft_mul"]
    lines.append(command + " -run coarse:map_memory")
    if memory:
        lines += [f"memory_libmap -lib blocks.txt -logic-cost-ram {memory} -logic-cost-rom {memory/64}",
                  "techmap -map map.v"]
    return lines + probe(f"t:{MEMORY} t:{PRODUCT}") + [command + " -run map_ffram:"]


def sites(chip, kind):
    """Lowest cells of the usable sites. Both kinds are four cells high."""
    off = {tuple(entry) for entry in DB["models"][chip.model]["off_blocks"]}
    return [(x, y) for x, name in enumerate(chip.cols) if name.startswith(kind) for y in range(0, chip.height, 4)
            if (x, y) not in chip.taken and (x, y//16) not in off]


def spill(cells, room, limit):
    """Refuse at once when the memories beyond the last block cannot become registers or tables."""
    sizes = []
    for cell in cells:
        nets, bits, written = cell["connections"], 0, False
        for p in "AB":
            if int(cell["parameters"]["USED_" + p], 2):
                width = int(cell["parameters"]["WIDTH_" + p], 2)
                bits = max(bits, width << sum(isinstance(n, int) for n in nets["ADDR" + p]))
                written |= any(n != "0" for n in nets["WE" + p])
        sizes.append(min(bits, SIZE) if written else min(bits, SIZE)//64)
    need(sum(sorted(sizes)[:len(cells)-room]) <= limit,
         f"design needs {len(cells)} block RAMs, the device has {room} and the rest is too large for slices")


def fit(synthesize, chip, limit):
    """Netlist whose blocks fit the device. Small memories and narrow products move to slices as needed."""
    room = {MEMORY: len(sites(chip, "bram")), PRODUCT: len(sites(chip, "dsp"))}
    steps = {MEMORY: list(MEMORY_STEPS), PRODUCT: list(PRODUCT_STEPS)}
    while True:
        module = synthesize(steps[MEMORY][0], steps[PRODUCT][0])
        full = False
        for kind, free in room.items():
            found = [cell for cell in module["cells"].values() if cell["type"] == kind]
            if len(found) > free:
                if kind == MEMORY:
                    spill(found, free, limit)
                steps[kind].pop(0)
                full = True
        if not full:
            return module


def cell(kind, p, params):
    """Check a block of the netlist. The contents become one number of 9-bit bytes, parity on top."""
    if kind == PRODUCT:
        need(not params, "unexpected multiplier parameters")
        return None
    ports = {}
    for port in "AB":
        width, mode = int(params["WIDTH_" + port], 2), params["MODE_" + port]
        if int(params["USED_" + port], 2):
            need(width in WIDTHS and mode in MODES, "unsupported RAM port")
            ports[port] = width, mode
    clocks = {p["CLK" + port] for port in ports}
    need(clocks, "RAM without a port")
    need(len(clocks) == 1 or not any(mode == "READ_FIRST" for _, mode in ports.values()),
         "READ_FIRST needs one clock for both ports")
    need(len(params["CONTENTS"]) == SIZE, "RAM size")
    return dict(ports=ports, contents=int(params["CONTENTS"].replace("x", "0"), 2))


def place(items, chip, pads):
    """Sites for all blocks, each close to the pads and blocks it connects to."""
    ends, home = defaultdict(list), {}

    def nets(i):
        return [n for pin, v in items[i][1].items() if pin not in CLOCKS
                for n in (v if isinstance(v, list) else [v]) if isinstance(n, int)]

    for i, (k, _, _) in enumerate(items):
        for net in nets(i):
            ends[net].append(i)
    for i, xy in pads.items():
        home[i] = xy
    free = {MEMORY: sites(chip, "bram"), PRODUCT: sites(chip, "dsp")}
    result = {}
    for i, (k, _, _) in enumerate(items):
        if k not in free:
            continue
        near = [home[j] for net in nets(i) if len(ends[net]) <= 16 for j in ends[net] if j in home]
        near = near or [(chip.clk, chip.mid)]
        cx, cy = (sum(c)/len(near) for c in zip(*near))
        need(free[k], "too many blocks for the device")
        result[i] = min(free[k], key=lambda xy: (abs(xy[0]-cx) + abs(xy[1]+1.5-cy), xy))
        free[k].remove(result[i])
        home[i] = result[i][0], result[i][1] + 1
    return result


def lane(port, signal, j):
    """Pin of data bit j. Every ninth bit is parity."""
    return f"{signal}{port}[{j - j//9}]" if j % 9 < 8 else f"{signal}P{port}[{j//9}]"


def half(name):
    """Half and local name of a RAMB16BWER pin. The top address bit comes in at the upper half."""
    base, _, index = name.partition("[")
    if not index:
        return 0, name
    index = int(index[:-1])
    size = 13 if base.startswith("ADDR") else 16 if base in ("DIA", "DIB", "DOA", "DOB") else 2
    return index//size, f"{base}[{index % size}]"


def pin(kind, name):
    """Row and wire of a site pin."""
    side, name = half(name) if kind == "BRAM" else (0, name)
    return DB["blocks"][kind][side][0][name]


def data_pins(kind, signals):
    """Data pins as {(row, wire): (signal, bit)}."""
    names = {lane(s, "DO", j): (s, j) for s in signals for j in range(36)} if kind == "BRAM" else \
        {f"{s}[{j}]": (s, j) for s in signals for j in range(36)}
    return {tuple(pin(kind, name)): where for name, where in names.items()}


def address(width):
    """First address bit in use."""
    return {1: 0, 2: 1, 4: 2, 9: 3, 18: 4, 36: 5}[width]


def settings(ports, low_power):
    """Every setting of both halves. ports maps A and B to (width, write mode)."""
    result = dict(COMBINE=1, RAM_MODE="TDP")
    for p in "AB":
        width, mode = ports.get(p, (0, "WRITE_FIRST"))
        result.update({f"BW_EN_{p}": 1, f"EN_RSTRAM_{p}": 1, f"EN_WEAK_WRITE_{p}": 0, f"WEAK_WRITE_VAL_{p}": 0,
                       f"RSTTYPE_{p}": "SYNC", f"RST_PRIORITY_{p}": "CE", f"DO{p}_REG": 0, f"INIT_{p}": 0,
                       f"SRVAL_{p}": 0, f"WDEL_{p}": 4, f"DDEL_{p}": 7 if low_power else 3,
                       f"DATA_WIDTH_{p}": str(width), f"WRITE_MODE_{p}": mode, f"CLK{p}_INV": int(p not in ports),
                       f"EN{p}_INV": 0, f"RST{p}_INV": 0, f"REGCE{p}_INV": 0,
                       f"INV.WE{p}[0]": 0, f"INV.WE{p}[1]": 0})
    return result


# P = A * B. X takes the product, Z and the carry are zero, the pre-adder is bypassed.
PRODUCT_SETTINGS = dict({name: 0 for name in DB["blocks"]["DSP"][0][1]}, B_INPUT="DIRECT", CARRYINSEL="OPMODE5",
                        RSTTYPE="SYNC")
PRODUCT_TIES = {name: "1" if name == "OPMODE[0]" else "0" for name in DB["blocks"]["DSP"][0][0]
                if name.startswith(("OPMODE[", "RST"))}


def pack_contents(value, wide):
    """Frame data of a block. With a 36-bit port the two halves share every word."""
    block = 0
    for byte in range(2048):
        found = value >> 9*byte & 511
        if found:
            # Bytes 0 and 1 of a 36-bit word are in the lower half, bytes 2 and 3 in the upper half.
            side, word = (byte >> 1 & 1, byte >> 2) if wide else (byte >> 10, byte >> 1 & 511)
            low = (144 if side else 9360) + 18*(511 - word)
            block |= (found & 255) << low + 8*(byte & 1) | (found >> 8) << low + 16 + (byte & 1)
    return block.to_bytes(RAM, "big")


def unpack_contents(block, wide):
    """Read the frame data back by its words. Bits outside the words have to be zero."""
    value, found = int.from_bytes(block, "big"), [0]*2048
    for side, base in enumerate((9360, 144)):
        for word in range(512):
            bits = value >> base + 18*(511 - word)
            for b in (0, 1):
                index = 4*word + 2*side + b if wide else 1024*side + 2*word + b
                found[index] = bits >> 8*b & 255 | (bits >> 16 + b & 1) << 8
    need(value >> 144 + SIZE == 0 and value & (1 << 144) - 1 == 0, "bits beside the block RAM contents")
    return int("".join(f"{v:09b}" for v in reversed(found)), 2)
