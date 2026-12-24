# SPDX-License-Identifier: MPL-2.0
"""Common Virtex-4/5/6/7 block memory mapper and physical readback."""
import struct
import tempfile
from copy import copy
from pathlib import Path


def need(ok, message):
    if not ok:
        raise ValueError(message)


RAM = "LR_VRAM"
LIB = """ram block $__LR_VRAM_ {
  byte 8;
  abits %d;
  widths %s per_port;
  cost 129;
  init any;
  port srsw "A" "B" {
    width tied;
    clock posedge "C";
    clken;
    rdinit zero;
    portoption "WRITE_MODE" "WRITE_FIRST" { rdwr new; }
    portoption "WRITE_MODE" "READ_FIRST" { rdwr old; wrtrans all old; }
    optional;
  }
}
ram block $__LR_VRAM_INDEPENDENT_ {
  byte 8;
  abits %d;
  widths %s per_port;
  cost 130;
  init any;
  port srsw "A" "B" {
    width tied;
    clock posedge;
    clken;
    rdinit zero;
    rdwr new;
    optional;
  }
}
"""
CELL = """(* blackbox *) module LR_VRAM (...);
  parameter CONTENTS = 0;
%s
endmodule
"""
MAP = r"""module \$__LR_VRAM_ (...);
  input CLK_C;
  parameter INIT = 0;
%s
  LR_VRAM #(.CONTENTS(INIT), %s) _TECHMAP_REPLACE_ (%s);
endmodule
"""


PRODUCT = "LR_VPRODUCT"
MUL_MAP = r"""
module \$__LR_VPRODUCT_ (input [%d:0] A, input [17:0] B, output [%d:0] Y);
  parameter A_SIGNED=0, B_SIGNED=0, A_WIDTH=0, B_WIDTH=0, Y_WIDTH=0;
  LR_VPRODUCT _TECHMAP_REPLACE_ (.A(A), .B(B), .P(Y));
endmodule
"""


def synthesis(folder, command, family, cost=1, smallest=4):
    """Replace the DSP and memory mapping stages. Use the family-specific primitive sizes."""
    if family not in ("xc4v", "xc5v", "xc6v", "xc7") or not (cost or smallest):
        return [command]
    abits = 14
    widths = "1 2 4 8 16 32" if family == "xc4v" else "2 4 8 16 32"
    cell, ports, params, signals = [], [], [], []
    for p in "AB":
        name = "PORT_"+p+"_"
        cell.append(f"""  parameter WIDTH_{p} = 8, USED_{p} = 0, MODE_{p} = "WRITE_FIRST";
  (* clkbuf_sink *) input CLK{p};
  input EN{p};
  input [3:0] WE{p};
  input [{abits-1}:0] ADDR{p};
  input [31:0] DI{p};
  output [31:0] DO{p};""")
        ports.append(f"""  parameter {name}WIDTH = 8, {name}USED = 0, {name}OPTION_WRITE_MODE = "WRITE_FIRST";
  parameter {name}WR_EN_WIDTH = 1;
  input {name}CLK, {name}CLK_EN;
  input [{name}WR_EN_WIDTH-1:0] {name}WR_EN;
  wire [3:0] we{p} = {{4{{{name}WR_EN}}}};
  input [{abits-1}:0] {name}ADDR;
  input [{name}WIDTH-1:0] {name}WR_DATA;
  output [{name}WIDTH-1:0] {name}RD_DATA;
  wire [31:0] di{p} = {name}WR_DATA, do{p};
  assign {name}RD_DATA = do{p};""")
        params += [f".WIDTH_{p}({name}WIDTH)", f".USED_{p}({name}USED)", f".MODE_{p}({name}OPTION_WRITE_MODE)"]
        signals += [f".CLK{p}({name}CLK)", f".EN{p}({name}CLK_EN)", f".WE{p}(we{p})",
                    f".ADDR{p}({name}ADDR)", f".DI{p}(di{p})", f".DO{p}(do{p})"]
    # Independent clocks advertise no cross-port transparency. Restrict
    # READ_FIRST to the common clock (including the Virtex-6 erratum).
    lib = LIB % (abits, widths, abits, widths)
    if family == "xc4v":
        lib = lib.replace("rdwr new;", "rdwr new_only;")
    (folder / "ram.txt").write_text(lib)
    (folder / "ram.v").write_text(CELL % "\n".join(cell))
    mapping = MAP % ("\n".join(ports), ", ".join(params), ", ".join(signals))
    (folder / "map.v").write_text(mapping + mapping.replace("$__LR_VRAM_", "$__LR_VRAM_INDEPENDENT_"))
    commands = ["read_verilog -lib ram.v"]
    if smallest:
        a = 18 if family == "xc4v" else 25
        (folder / "mul.v").write_text(MUL_MAP % (a-1, a+17))
        (folder / "product.v").write_text(
            f"(* blackbox *) module LR_VPRODUCT(input [{a-1}:0] A, input [17:0] B, output [{a+17}:0] P); endmodule")
        commands += ["read_verilog -lib product.v", command+" -run begin:map_dsp",
                     "techmap -map +/mul2dsp.v -map mul.v "
                     f"-D DSP_A_MAXWIDTH={a} -D DSP_B_MAXWIDTH=18 -D DSP_A_MINWIDTH=2 -D DSP_B_MINWIDTH=2 "
                     f"-D DSP_Y_MINWIDTH={smallest} -D DSP_SIGNEDONLY=1 -D DSP_NAME=$__LR_VPRODUCT_ t:$mul",
                     "setattr -unset mul2dsp a:mul2dsp", "chtype -set $mul t:$__soft_mul"]
    begin = "coarse" if smallest else "begin"
    if cost:
        commands += [command+f" -run {begin}:map_memory",
                     f"memory_libmap -lib ram.txt -logic-cost-ram {cost} -logic-cost-rom {cost/64}",
                     "techmap -map map.v", command+" -run map_ffram:"]
    else:
        commands.append(command+f" -run {begin}:")
    return commands


def sites(chip, family, kind="bram", anchor=None):
    step = 4 if family == 4 else 5
    cx, cy = anchor or (chip["cols"].index("cfg"), chip["mid"])
    return sorted(((x, y) for x, col in enumerate(chip["cols"]) if col == kind
                   for y in range(0, chip["height"], step)
                   if not any(l <= x < r and b <= y < t for l, r, b, t in chip["holes"])
                   and not any(x == col and b <= y < t for col, b, t in chip.get("ram_holes", ()))),
                  key=lambda xy: (abs(cx-xy[0])+abs(cy-xy[1]), xy))


def contents(chip, ram, xy, tiles, value=None):
    """Read or install a whole RAM, preserving the other sites in the same column."""
    if value == 0:
        return
    x, y = xy
    n = ram["family"]
    major = chip["cols"][:x].count("bram")
    if n == 4:
        col = len(chip["cols"])+1+major
        rows = [tiles.get((col, y+j), 0) for j in range(4)]
        frames = [sum((v >> (80*m) & ((1 << 80)-1)) << (80*j)
                      for j, v in enumerate(rows)) for m in range(64)]
    else:
        height = {5: 20, 6: 40, 7: 50}[n]
        rel = y//height-chip["center"]
        shift = 17 if n == 7 else 15
        far = 1 << (shift+6) | (rel < 0) << (shift+5) | (rel if rel >= 0 else ~rel) << shift | major << 7
        stride = height*8+4
        base = y % height * 8 + 4*(y % height >= height//2)
        column = tiles.get(("bram", far), bytes(stride*128))
        frames = [sum(w << (32*j) for j, w in enumerate(struct.unpack_from(">10I", column, base+m*stride)))
                  for m in range(128)]
    order = ram["data"]
    seq = order["DATA"] if n == 4 else [p for pair in zip(order["DATA_L"], order["DATA_U"]) for p in pair]
    if value is None:
        result = bytearray(32*len(frames))
        for m, frame in enumerate(frames):
            if frame:
                for j, bit in enumerate(seq):
                    result[32*m+j//8] |= (frame >> bit & 1) << (j%8)
        return int.from_bytes(result, "little")
    for m in range(len(frames)):
        chunk = value >> (256*m) & ((1 << 256)-1)
        while chunk:
            j = (chunk & -chunk).bit_length()-1
            frames[m] |= 1 << seq[j]
            chunk &= chunk-1
    if n == 4:
        for j in range(4):
            row = sum((v >> (80*j) & ((1 << 80)-1)) << (80*m) for m, v in enumerate(frames))
            if row:
                tiles[col, y+j] = row
    else:
        column = bytearray(column)
        for m, v in enumerate(frames):
            struct.pack_into(">10I", column, base+m*stride, *(v >> (32*j) & 0xffffffff for j in range(10)))
        tiles["bram", far] = bytes(column)


def attribute(ram, xy, tiles, key):
    bits, opts = ram["attrs"][key]
    value = 0
    for row, b in bits:
        tile = tiles.get((xy[0], xy[1]+row), 0)
        value = value*2 + ((tile >> (~b if b < 0 else b) ^ (b < 0)) & 1)
    if not opts:
        return value
    for name, code in opts.items():
        if value == code:
            return name
    raise ValueError(f"invalid block setting {key} at {xy}")


def pin_name(n, port, signal, half="", j=None):
    if n >= 6:
        name = {"CLK": ("CLKARDCLK", "CLKBWRCLK"), "EN": ("ENARDEN", "ENBWREN"),
                "SSR": ("RSTRAMARSTRAM", "RSTRAMB"), "ADDR": ("ADDRARDADDR", "ADDRBWRADDR"),
                "WE": ("WEA", "WEBWE"), "DI": ("DIADI", "DIBDI"), "DO": ("DOADO", "DOBDO")
                }[signal][port == "B"] + half
        return name + (str(j) if j is not None else "")
    return signal + port + half + (f"[{j}]" if j is not None else "")


def physical_width(n, width):
    bits = width if n == 4 else width//2
    return str({1: 1, 2: 2, 4: 4, 8: 9, 16: 18, 32: 36}[bits])


class Site:
    def set(self, key, value):
        bits, opts = self.table["attrs"][key]
        code = opts[value] if opts else value
        need(0 <= code < 1 << len(bits), "invalid block field")
        for j, (row, b) in enumerate(reversed(bits)):
            xy = self.xy[0], self.xy[1]+row
            self.design.settings[xy, self.label, (key, j)] = [b], code >> j & 1

    def node(self, name):
        row, wire = self.table["pins"]["RSTRAMARSTRAMLRST" if name == "RSTRAMARSTRAML" else name]
        wire = self.db.get("buffers", {}).get(wire, wire)
        return self.xy[0], self.xy[1]+row, wire

    def connect(self, name, net, clock=False):
        x, y, w = self.node(name)
        xy = x, y
        net = "1" if net == "x" else net
        if "TIE."+name in self.table["attrs"]:
            self.set("TIE."+name, "TIE_"+net)
            if "INV."+name in self.table["attrs"]:
                self.set("INV."+name, 0)
            return
        if w in self.db.get("inv", {}):
            w, bits = self.db["inv"][w]
            self.design.settings[xy, "INT", name] = bits, int(net == "0")
            if net == "0":
                net = "1"
        bits, opts = self.db["mux"][w]
        if "INV."+name in self.table["attrs"]:
            invert = net == "0" and ("TIE_1" in opts or "PULLUP" in opts)
            self.set("INV."+name, int(invert))
            if invert:
                net = "1"
        if clock or net == "1":
            sel = self.design.clocks.register(xy, net) if clock else "TIE_1" if "TIE_1" in opts else "PULLUP"
            need(sel in opts, f"no {sel} at {name}")
            self.design.settings[xy, "INT", w] = bits, opts[sel]
        else:
            self.design.loads[net].append((x, y, w))

    def source(self, name, tiles, actual):
        """Decode a tie, clock or traced net and the independent input inverter."""
        def get(key):
            return attribute(self.table, self.xy, tiles, key)

        def field(bits):
            result = 0
            for b in bits:
                result = result*2 + ((tile >> (~b if b < 0 else b) ^ (b < 0)) & 1)
            return result

        x, y, w = self.node(name)
        tile = tiles.get((x, y), 0)
        inv = 0
        if "TIE."+name in self.table["attrs"]:
            signal = {"TIE_0": "0", "TIE_1": "1"}[get("TIE."+name)]
        else:
            if w in self.db.get("inv", {}):
                w, bits = self.db["inv"][w]
                inv = field(bits)
            signal = actual.get((x, y, w))
            if signal is None:
                bits, opts = self.db["mux"][w]
                code = field(bits)
                if code in (opts.get("TIE_1"), opts.get("PULLUP")):
                    signal = "1"
                elif name.startswith("CLK"):
                    prefix = "LCLK" if self.n >= 6 else "HCLK"
                    signal = next((net for net, (_, leaf) in self.design.clocks.outputs.items()
                                   if opts.get(f"{prefix}[{leaf}]") == code), None)
                need(signal is not None, f"unconnected {self.label}.{name}")
        if "INV."+name in self.table["attrs"]:
            inv ^= get("INV."+name)
        if inv:
            need(signal in ("0", "1"), "unexpected block input inversion")
            signal = "0" if signal == "1" else "1"
        return signal


class Block(Site):
    label = "BRAM"

    def __init__(self, design, db, xy, p, params):
        self.design, self.db, self.xy = design, db, xy
        self.table = db["ram"]
        self.n = n = self.table["family"]
        self.p, self.params = p, params
        self.halves = ("",) if n == 4 else ("L", "U")
        self.init = int(params["CONTENTS"].replace("x", "0"), 2)
        need(len(params["CONTENTS"]) == (16384 if n == 4 else 32768), "wrong RAM size")
        contents(design.chip, self.table, xy, design.fixed, self.init)
        self.ports = [k for k in "AB" if int(params["USED_"+k], 2)]
        need(self.ports, "RAM has no active port")
        if len({p["CLK"+k] for k in self.ports}) > 1:
            need(all(params["MODE_"+k] == "WRITE_FIRST" for k in self.ports), "asynchronous READ_FIRST")
        if n == 7:
            # Both halves are active, including at the narrow widths.
            for half in self.halves:
                self.set("EN_PWRGATE_"+half, "NONE")
        if n != 4:
            for key in ("ALMOST_FULL_OFFSET", "ALMOST_EMPTY_OFFSET"):
                self.set(key, 0)
        for k in "AB":
            used = k in self.ports
            width = int(params["WIDTH_"+k], 2)
            mode = params["MODE_"+k]
            need(width in (1, 2, 4, 8, 16, 32) and (n == 4 or width >= 2) and
                 mode in ("WRITE_FIRST", "READ_FIRST"), "unsupported RAM port")
            for rw in ("READ", "WRITE"):
                if n != 4:
                    self.set(rw+"_MUX_UL_"+k, int(width == 8))
            for half in self.halves:
                suffix = k + ("_"+half if half else "")
                for rw in ("READ", "WRITE"):
                    self.set(rw+"_WIDTH_"+suffix, physical_width(n, width))
                self.set("WRITE_MODE_"+suffix, mode)
                self.set("INIT_"+suffix, 0)
                self.set("SRVAL_"+suffix, 0)
                if n >= 6:
                    self.set("RSTREG_PRIORITY_"+suffix, "REGCE")
                self.connect(pin_name(n, k, "SSR", half), "0")
                self.connect(pin_name(n, k, "EN", half), p["EN"+k] if used else "0")
                if not used:
                    continue
                self.connect(pin_name(n, k, "CLK", half), p["CLK"+k], clock=True)
                for j in range(4):
                    self.connect(pin_name(n, k, "WE", half, j), p["WE"+k][j])
                for j, net in enumerate(p["ADDR"+k], int(n != 4)):
                    if j >= width.bit_length()-1:
                        self.connect(pin_name(n, k, "ADDR", half, j), net)
            if used:
                for j in range(width):
                    half, index = ("LU"[j % 2], j//2) if n == 5 else ("", j)
                    self.connect(pin_name(n, k, "DI", half, index), p["DI"+k][j])
                    name = pin_name(n, k, "DO", half, index)
                    net = p["DO"+k][j]
                    node = self.node(name)
                    need(net not in design.drivers, "duplicate RAM output")
                    design.drivers[net] = node

    def model(self, i, tiles, actual, wire):
        """Trace the pins and decode both halves before emitting the simulation RAM."""
        def get(key):
            return attribute(self.table, self.xy, tiles, key)

        def bus(values):
            return "{" + ",".join(wire(v) for v in reversed(values)) + "}"

        if self.n == 7:
            for half in self.halves:
                need(get("EN_PWRGATE_"+half) == "NONE", "RAM power gated")
                need(get("RDADDR_COLLISION_HWCONFIG_"+half) == "DELAYED_WRITE", "RAM collision setting")
                for port in "AB":
                    need(get("DO"+port+"_REG_"+half) == "0", "RAM output register")
        data = contents(self.design.chip, self.table, self.xy, tiles)
        need(data == self.init, "RAM contents differ from Yosys")
        size = 16384 if self.n == 4 else 32768
        mem = f"mem{i}"
        lines = [f"reg [{size-1}:0] {mem} = {size}'h{data:x};"]

        def pin(k, signal, j=None):
            expected = self.p[signal+k]
            if j is not None:
                expected = expected[j]
            if signal == "DI":
                half, idx = ("LU"[j%2], j//2) if self.n == 5 else ("", j)
                names = [pin_name(self.n, k, signal, half, idx)]
            elif signal == "WE":
                names = [pin_name(self.n, k, signal, half, j) for half in self.halves]
            else:
                idx = j+int(self.n != 4) if j is not None else None
                names = [pin_name(self.n, k, signal, half, idx) for half in self.halves]
            observed = {self.source(name, tiles, actual) for name in names}
            need(observed == {"1" if expected == "x" else expected}, f"RAM {signal} pin mismatch")
            return observed.pop()

        for k in "AB":
            for half in self.halves:
                need(self.source(pin_name(self.n, k, "SSR", half), tiles, actual) == "0", "active RAM reset")
                if k not in self.ports:
                    need(self.source(pin_name(self.n, k, "EN", half), tiles, actual) == "0", "unused port enabled")
        for k in self.ports:
            width = int(self.params["WIDTH_"+k], 2)
            modes = set()
            for half in self.halves:
                suffix = k + ("_"+half if half else "")
                for rw in ("READ", "WRITE"):
                    need(get(rw+"_WIDTH_"+suffix) == physical_width(self.n, width), "RAM width")
                    if half:
                        need(get(rw+"_MUX_UL_"+k) == (width == 8), "RAM half selection")
                if self.n == 7:
                    for j in range(15):
                        need(get(f"MUX.ADDR{k}{half}{j}") == "INT", "RAM address cascade")
                modes.add(get("WRITE_MODE_"+suffix))
                need(get("INIT_"+suffix) == 0 and get("SRVAL_"+suffix) == 0, "RAM output initialization")
            need(modes == {self.params["MODE_"+k]}, "RAM mode")
            for j, net in enumerate(self.p["DO"+k][:width]):
                half, index = ("LU"[j%2], j//2) if self.n == 5 else ("", j)
                need(self.design.drivers.get(net) == self.node(pin_name(self.n, k, "DO", half, index)),
                     "RAM output pin")
            low = width.bit_length()-1-int(self.n != 4)
            a = bus([pin(k, "ADDR", j) for j in range(low, 14)])
            d = bus([pin(k, "DI", j) for j in range(width)])
            q = f"q{i}{k}"
            clk, en = [wire(pin(k, key)) for key in ("CLK", "EN")]
            enables = [wire(pin(k, "WE", j)) for j in range(4)]
            lanes = max(1, width//8)
            need(enables == enables[:lanes]*(4//lanes), "RAM write-enable replication")
            lines += [f"reg [{width-1}:0] {q} = 0;", f"wire [{width-1}:0] d{i}{k} = {d};",
                      f"assign {bus(self.p['DO'+k][:width])} = {q};",
                      f"always @(posedge {clk}) if ({en}) begin"]
            for lane, we in enumerate(enables[:lanes]):
                offset, count = 8*lane, min(8, width)
                target = f"{mem}[{a} * {width} + {offset} +: {count}]"
                data_in = f"d{i}{k}[{offset} +: {count}]"
                result = f"{we} ? {data_in} : {target}" if "WRITE_FIRST" in modes else target
                lines += [f"  if ({we}) {target} <= {data_in};", f"  {q}[{offset} +: {count}] <= {result};"]
            lines.append("end")
        return lines


class Product(Site):
    """Only the signed integer multiplier and the combinational P path."""
    def __init__(self, design, db, xy, p, slot):
        self.design, self.db, self.xy, self.p = design, db, xy, p
        self.label = f"DSP[{slot}]"
        self.table = table = db["dsp"][slot]
        self.n = n = table["family"]
        self.config = dict(AREG="_0", BREG="_0", B_INPUT="DIRECT")
        if n == 4:
            self.config["UNK_ENABLE"] = 1
        else:
            self.config.update(A_INPUT="DIRECT", MASK=(1 << 46)-1, USE_SIMD="ONE48",
                               USE_MULT="MULT" if n == 5 else 1)
        for name in table["attrs"]:
            if name.endswith("REG") and name not in ("AREG", "BREG"):
                self.config[name] = 0
        for name, value in self.config.items():
            self.set(name, value)
        for name in table["pins"]:
            if name.startswith(("A[", "B[", "P[")):
                continue
            # X and Y select the two multiplier partial products. Z, carry and ALUMODE are zero.
            self.connect(name, "1" if name in ("OPMODE[0]", "OPMODE[2]") else "0")
        for key in ("A", "B"):
            for j, net in enumerate(p[key]):
                self.connect(f"{key}[{j}]", net)
        for j, net in enumerate(p["P"]):
            need(net not in design.drivers, "duplicate multiplier output")
            design.drivers[net] = self.node(f"P[{j}]")

    def model(self, i, tiles, actual, wire):
        for key, value in self.config.items():
            need(attribute(self.table, self.xy, tiles, key) == value, f"wrong DSP setting {key}")
        for name in self.table["pins"]:
            if not name.startswith(("A[", "B[", "P[")):
                bit = self.source(name, tiles, actual)
                need(bit == ("1" if name in ("OPMODE[0]", "OPMODE[2]") else "0"), "DSP operation")
        operands = []
        for key in ("A", "B"):
            bits = []
            for j, net in enumerate(self.p[key]):
                signal = self.source(f"{key}[{j}]", tiles, actual)
                need(signal == net, "wrong DSP operand")
                bits.append(wire(signal))
            operands.append("$signed({" + ",".join(reversed(bits)) + "})")
        for j, net in enumerate(self.p["P"]):
            need(self.design.drivers[net] == self.node(f"P[{j}]"), "wrong DSP output")
        output = "{" + ",".join(wire(net) for net in reversed(self.p["P"])) + "}"
        return [f"assign {output} = {operands[0]} * {operands[1]};"]


def place_blocks(design, db, anchor=None):
    design.blocks = {}
    design.n_ram = design.n_product = 0
    ram_sites = dsp_sites = None
    for i, (kind, p, params) in enumerate(design.items):
        if kind == RAM:
            if ram_sites is None:
                ram_sites = iter(sites(design.chip, db["ram"]["family"], anchor=anchor))
            xy = next(ram_sites, None)
            need(xy, "block RAM capacity exceeded")
            design.blocks[i] = Block(design, db, xy, p, params)
            design.n_ram += 1
        elif kind == PRODUCT:
            if dsp_sites is None:
                dsp_sites = ((xy, slot) for xy in sites(design.chip, db["ram"]["family"], "dsp", anchor)
                             for slot in range(2))
            xy, slot = next(dsp_sites, (None, None))
            need(xy, "multiplier capacity exceeded")
            design.blocks[i] = Product(design, db, xy, p, slot)
            design.n_product += 1


def fit(args, family, db, part, synthesize, *, chip=None):
    """Reduce RAM cost or raise the multiplier threshold independently on overflow."""
    opts = copy(args)
    if chip is None:
        chip = db["chips"][part.split("-")[0]]
    n = db["ram"]["family"]
    costs = iter((1, .25, .0625, .015625, 0))
    widths = iter((4, 10, 18, 28, 36, 0))
    opts.ram_cost, opts.min_product = next(costs), next(widths)
    while True:
        with tempfile.TemporaryDirectory() as temp:
            module = synthesize(opts, Path(temp), family)
        kinds = [cell["type"] for cell in module["cells"].values()]
        retry = False
        if RAM in kinds and kinds.count(RAM) > len(sites(chip, n)):
            need(opts.ram_cost, "block RAM capacity exceeded")
            opts.ram_cost = next(costs)
            retry = True
        if PRODUCT in kinds and kinds.count(PRODUCT) > 2*len(sites(chip, n, "dsp")):
            need(opts.min_product, "multiplier capacity exceeded")
            opts.min_product = next(widths)
            retry = True
        if not retry:
            return module
