#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Verilog to a MAX V or MAX II POF with open tools. No Quartus.

  open_maxv.py --device 5M240ZT100C5 --top TOP --source FILE [--source FILE]
               --pins FILE --out NEW_DIR [--toolchain PATH] [--freq MHZ]

PINS has one "port pin" line for each port bit, such as "count[3] 12".
PATH is a folder with yosys, iverilog and vvp, or their LogicRook names. PATH
is searched when it is not given. NEW_DIR gets design.pof and summary.json.

Supported: 4-input LUTs, carry and register chains, D registers that start at 0
or 1, clocks on either edge, clock enables, asynchronous clear, preset or both,
latches, tri-state and bidirectional pins. Not supported: user flash, its
oscillator, and initial values of latches or of registers with clear and preset.
Unused pins are inputs with a weak pull-up.

The timing is an estimate from the handbook's worst-case delays. Every wire
segment is charged in full, and the output mux, which the handbook does not
price, costs as much as the output enable. With --freq no image is written
unless the estimate reaches the target. Hold time is not checked.

The finished POF is read back by open_maxv_image.py. Its circuit must match the
source in a register-by-register proof and in simulation, or nothing is written.
"""
import argparse
import collections
from concurrent.futures import ThreadPoolExecutor
import hashlib
import heapq
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile

import open_maxv_image as image
from open_gal import check_drivers
import open_tristate

VECTORS = 3000
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class FitError(ValueError):
    pass


def find_tool(folder, name):
    """yosys, or the name LogicRook ships it under."""
    names = {"yosys": ("yosys", "fpgaflow-synth")}.get(name, (name,))
    places = [folder, folder / "bin"] if folder else [None]
    for place in places:
        for item in names:
            found = shutil.which(item, path=str(place) if place else None)
            if found:
                return str(Path(found).resolve())
    raise FitError(f"{name} was not found. Use --toolchain")


def run(command, folder):
    # Windows needs the tool's own folder for its DLLs.
    env = dict(os.environ)
    env["PATH"] = str(Path(command[0]).parent) + os.pathsep + env.get("PATH", "")
    # Yosys picks temporary names that can clash between parallel builds.
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(folder)
    result = subprocess.run([str(item) for item in command], cwd=folder,
                            env=env, text=True, encoding="utf-8",
                            errors="replace", stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT)
    if result.returncode:
        if "found logic loop" in result.stdout:
            raise FitError("The design has a combinational loop. Describe a "
                           "latch with an if and no else")
        raise FitError(f"{Path(command[0]).stem} failed\n{result.stdout[-2500:]}")
    return result.stdout


def read_pins(path):
    pins = {}
    for number, line in enumerate(path.read_text(encoding="utf-8")
                                  .splitlines(), 1):
        fields = line.split("#")[0].split()
        if not fields:
            continue
        if len(fields) != 2:
            raise FitError(f"{path.name}:{number}: expected a port and a pin")
        if fields[0] in pins:
            raise FitError(f"{path.name}:{number}: {fields[0]} is repeated")
        pins[fields[0]] = fields[1].upper().removeprefix("PIN_")
    return pins


PADS = """module LR_IN(input P, output I); endmodule
module LR_OUT(output P, input O); endmodule
module LR_TRI(output P, input O, E); endmodule
module LR_BI(inout P, input O, E, output I); endmodule
"""


# Adders of 4 bits or more use the carry chain, at most 32 bits in one piece.
# A carry enters a chain through a cell that adds it to itself, and leaves
# through the sum of a cell with no other inputs.
CARRY = """(* techmap_celltype = "$alu" *)
module _80_lr_alu(A, B, CI, BI, X, Y, CO);
  parameter A_SIGNED = 0, B_SIGNED = 0, A_WIDTH = 1, B_WIDTH = 1, Y_WIDTH = 1;
  parameter _TECHMAP_CONSTMSK_CI_ = 0, _TECHMAP_CONSTVAL_CI_ = 0;
  parameter _TECHMAP_CONSTMSK_BI_ = 0, _TECHMAP_CONSTVAL_BI_ = 0;
  input [A_WIDTH-1:0] A; input [B_WIDTH-1:0] B; input CI, BI;
  output [Y_WIDTH-1:0] X, Y, CO;
  wire _TECHMAP_FAIL_ = Y_WIDTH < 4;
  localparam INV = _TECHMAP_CONSTMSK_BI_ && _TECHMAP_CONSTVAL_BI_ === 1'b1;
  wire [Y_WIDTH-1:0] AA, BB, BX, S;
  generate  // An operand can have no bits at all.
    if (A_WIDTH == 0) assign AA = 0;
    else \\$pos #(.A_SIGNED(A_SIGNED), .A_WIDTH(A_WIDTH), .Y_WIDTH(Y_WIDTH))
      pa(.A(A), .Y(AA));
    if (B_WIDTH == 0) assign BB = 0;
    else \\$pos #(.A_SIGNED(B_SIGNED), .A_WIDTH(B_WIDTH), .Y_WIDTH(Y_WIDTH))
      pb(.A(B), .Y(BB));
  endgenerate
  assign BX = _TECHMAP_CONSTMSK_BI_ ? BB : BB ^ {Y_WIDTH{BI}};
  assign X = AA ^ BB ^ {Y_WIDTH{BI}};
  assign Y = S;
  wire [Y_WIDTH:0] C, D;
  genvar i;
  generate
    if (_TECHMAP_CONSTMSK_CI_) assign C[0] = CI;
    else LR_SUM #(.INV(0)) enter(.A(CI), .B(CI), .CI(1'b0), .S(), .CO(C[0]));
    for (i = 0; i < Y_WIDTH; i = i + 1) begin: bits
      LR_SUM #(.INV(INV)) add(.A(AA[i]), .B(BX[i]), .CI(C[i]), .S(S[i]),
                              .CO(D[i]));
      if (i + 1 < Y_WIDTH) begin
        assign CO[i] = X[i + 1] ^ S[i + 1];
        if (i % 32 == 31) begin
          wire t;
          LR_SUM #(.INV(0)) leave(.A(1'b0), .B(1'b0), .CI(D[i]), .S(t), .CO());
          LR_SUM #(.INV(0)) again(.A(t), .B(t), .CI(1'b0), .S(), .CO(C[i + 1]));
        end else assign C[i + 1] = D[i];
      end
    end
    LR_SUM #(.INV(0)) last(.A(1'b0), .B(1'b0), .CI(D[Y_WIDTH-1]),
                           .S(CO[Y_WIDTH-1]), .CO());
  endgenerate
endmodule
"""
SUM = """module LR_SUM(input A, B, CI, output S, CO);
parameter INV = 0;
endmodule
"""


# The device has no latch and no register with both set and clear. A latch is a
# LUT that reads its own output. Yosys builds a register with set and clear from
# two registers, an SR latch and a mux.
LATCHES = ("-cell $_DLATCH_P_ x -cell $_DLATCH_PP0_ x -cell $_DLATCH_PN0_ x "
           "-cell $_SR_PP_ x")
# Tables over data, hold value, enable (or set) and clear.
LATCH = {"$_DLATCH_P_": (("D", "Q", "E"), 0b10101100),
         "$_DLATCH_PP0_": (("D", "Q", "E", "R"), 0b10101100),
         "$_DLATCH_PN0_": (("D", "Q", "E", "R"), 0b10101100 << 8),
         "$_SR_PP_": (("S", "Q", "R"), 0b1110)}


def synthesize(yosys, top, reads, folder, carry=True, enable=True):
    """Netlist of LUTs, registers, carry cells and pads. `reads` are the commands that read the design."""
    folder.mkdir(exist_ok=True)
    (folder / "pads.v").write_text(
        PADS.replace(" endmodule", "\nendmodule") + SUM, encoding="utf-8")
    (folder / "carry.v").write_text(CARRY, encoding="utf-8")
    arithmetic = ["alumacc", "opt",
                  "techmap -map +/techmap.v -map carry.v"] if carry else ["techmap"]
    # An enable takes a control line of a whole LAB, so small groups use LUTs.
    clocked = (" -mince 4 -cell $_DFFE_??_ 0 -cell $_DFFE_?N0?_ 0 "
               "-cell $_DFFE_?P0?_ 0") if enable else ""
    script = [*reads,
        "read_verilog -lib pads.v", f"hierarchy -check -top {top}", "proc",
        "flatten", "tribuf -logic", "opt", "memory", "opt -full",
        *arithmetic, "opt -full", "check -assert",
        "iopadmap -bits -inpad LR_IN I:P -outpad LR_OUT O:P "
        "-toutpad LR_TRI E:O:P -tinoutpad LR_BI E:I:O:P",
        # Register clears must be 0 in this device. dfflegalize inverts the rest.
        "dfflegalize -cell $_DFF_?_ 0 -cell $_DFF_?N0_ 0 "
        "-cell $_DFF_?P0_ 0 " + LATCHES + clocked,
        "abc -lut 4", "opt_clean -purge", "check -assert",
        "write_json mapped.json"]
    (folder / "map.ys").write_text("\n".join(script) + "\n", encoding="utf-8")
    try:
        run([yosys, "-q", "-s", "map.ys"], folder)
    except FitError as error:
        for sign, text in (
                ("initialized", "A latch has no defined value at power-up, so "
                                "it cannot have an initial value"),
                ("async set and reset are not supported",
                 "A register with both set and clear has no defined value at "
                 "power-up, so it cannot have an initial value")):
            if sign in str(error):
                raise FitError(text) from error
        raise
    data = json.loads((folder / "mapped.json").read_text(encoding="utf-8"))
    return data["modules"][top]


class Cell:
    """One logic cell: a LUT, a register, or both."""
    def __init__(self, name, nets, table):
        self.name, self.nets, self.table = name, nets, table
        self.out = self.clock = self.clear = self.enable = None
        # A carry cell also has a carry table over the same nets.
        self.carry_in = self.carry_out = self.carry = self.before = None
        self.chain = self.quiet = False
        self.latch = ()  # nets that open, set or clear a latch
        self.pair = None  # set and clear of an SR latch
        self.register = self.shift = False
        self.place = self.ports = None


class Netlist:
    def __init__(self, module, pins, table, pack=True):
        self.ports, self.inputs, self.pads = {}, {}, []
        self.cells, luts, flops, sums, latches = [], {}, [], [], []
        for name, port in module["ports"].items():
            bits, low = port["bits"], port.get("offset", 0)
            for at, bit in enumerate(bits):
                index = low + (len(bits) - 1 - at if port.get("upto") else at)
                plain = len(bits) == 1 and name in pins
                self.ports[bit] = (name, at, port["direction"],
                                   name if plain else f"{name}[{index}]")
        wanted = {item[3] for item in self.ports.values()}
        if wanted != pins.keys():
            missing, extra = wanted - pins.keys(), pins.keys() - wanted
            raise FitError("Pin file does not match the top module. Missing: "
                           f"{sorted(missing)}. Unknown: {sorted(extra)}")
        self.pin = {}
        for bit, (_, _, _, name) in self.ports.items():
            if pins[name] not in table["pins"]:
                raise FitError(f"{name}: {pins[name]} is not an I/O pin")
            self.pin[bit] = pins[name]
        if len(set(self.pin.values())) != len(self.pin):
            raise FitError("Two ports use the same pin")
        users = collections.Counter()
        for name, cell in module["cells"].items():
            kind, net = cell["type"], {key: bits[0] for key, bits
                                       in cell["connections"].items() if bits}
            if kind == "$lut":
                nets = cell["connections"]["A"]
                luts[net["Y"]] = (nets, int(cell["parameters"]["LUT"], 2))
                users.update(nets)
            elif kind == "LR_SUM":
                invert = int(cell["parameters"]["INV"], 2) & 1
                sums.append((net, invert))
                users.update([net["A"], net["B"], net["CI"]])
            elif kind.startswith(("$_DFF_", "$_DFFE_")):
                flops.append((kind.rstrip("_").split("_", 2)[2], net))
                users.update(net[key] for key in net if key != "Q")
            elif kind in LATCH:
                latches.append((kind, net))
                users.update(net[key] for key in net if key != "Q")
            elif kind.startswith("LR_"):
                if "I" in net:
                    self.inputs[net["I"]] = net["P"]
                if kind != "LR_IN":
                    self.pads.append((net["P"], net["O"], net.get("E", "1")))
                    users.update([net["O"], net.get("E")])
            else:
                raise FitError(f"Unsupported cell {kind}")
        packed = set()
        taken, ready = {net["CI"] for net, _ in sums}, {}
        self.trim(sums)
        for number, (net, invert) in enumerate(sums):
            cell = self.adder(f"s{number}", net, invert, net.get("CO") in taken)
            cell.out = net.get("S", f"s{number}")
            cell.quiet = not users[cell.out]
            ready[cell.out] = cell
        self.link()
        for number, (kind, net) in enumerate(flops):
            data = net["D"]
            if data in luts and users[data] == 1:
                packed.add(data)
                cell = self.cell(f"r{number}", *luts[data])
            elif data in ready and users[data] == 1:
                cell = ready[data]
            else:
                cell = self.cell(f"r{number}", [data], 2)
            cell.register, cell.out = True, net["Q"]
            cell.clock = (net["C"], kind[0] == "N")
            if "R" in net:
                cell.clear = (net["R"], kind[1] == "N")
            if "E" in net:
                cell.enable = (net["E"], kind[-1] == "N")
        for number, (out, (nets, truth)) in enumerate(luts.items()):
            if out not in packed:
                self.cell(f"c{number}", nets, truth).out = out
        for number, (kind, net) in enumerate(latches):
            names, truth = LATCH[kind]
            cell = self.cell(f"l{number}", [net[key] for key in names], truth)
            cell.out = net["Q"]
            if cell.out in cell.nets:
                cell.latch = tuple(net[key] for key in names if key in "ESR")
                if kind == "$_SR_PP_":
                    cell.pair = net["S"], net["R"]
        known = set(self.inputs) | {cell.out for cell in self.cells}
        known |= {cell.carry_out for cell in self.cells
                  if cell.carry is not None}
        used = {net for cell in self.cells for net in cell.nets}
        used |= {item[0] for cell in self.cells
                 for item in (cell.clock, cell.clear, cell.enable) if item}
        used |= {net for pad in self.pads for net in pad[1:]
                 if net not in ("0", "1", "x")}
        if used - known:
            raise FitError("A constant or undriven net feeds a register "
                           "control, or the design reads an undriven net")
        self.shifts, self.paired = [], {}
        if pack:
            self.pack_shifts(users)
        self.size = len(self.cells) - len(self.paired)

    def pack_shifts(self, users):
        """Connect Q directly to the next D within each ten-cell LAB.

        A middle stage with no external tap leaves its LUT and all three
        output selectors available for another function. This is the topology
        in max-v-fuse-map's lc_register_chain_experiment.erl. Keep the original
        register data net for the proof, independent of the physical order.
        """
        regs = {c.out: c for c in self.cells if c.register and not c.chain}
        after = {}
        for cell in regs.values():
            if len(cell.nets) != 1 or cell.table != 2:
                continue
            prev = regs.get(cell.nets[0])
            if prev and (prev.clock, prev.clear, prev.enable) == (
                    cell.clock, cell.clear, cell.enable):
                after.setdefault(prev, cell)
        # Start at heads only. Rings and short runs use ordinary routes.
        followers = set(after.values())
        luts = iter(sorted((c for c in self.cells if not c.register and not c.chain
                            and not c.latch),
                           key=lambda c: len(c.nets)))
        for first in regs.values():
            if first in followers:
                continue
            run = [first]
            while run[-1] in after:
                run.append(after[run[-1]])
            for start in range(0, len(run), 10):
                group = run[start:start + 10]
                if len(group) < 5:
                    continue
                self.shifts.append(group)
                for cell in group[1:]:
                    cell.shift = True
                    if cell is not group[-1] and users[cell.out] == 1:
                        lut = next(luts, None)
                        if lut is not None:
                            self.paired[cell] = lut

    @staticmethod
    def trim(sums):
        """Start each chain at its first carry that is not constant."""
        after = {net["CI"]: net for net, _ in sums}
        for first, invert in sums:
            net = first
            while net and net["CI"] in ("0", "1", "x") and "CO" in net:
                bits = [net["A"], net["B"], net["CI"]]
                bits = ["0" if bit == "x" else bit for bit in bits]
                if invert and bits[1] in ("0", "1"):
                    bits[1] = "10"[int(bits[1])]
                value = next((v for v in "01" if bits.count(v) > 1), None)
                follow = after.get(net["CO"])
                if value is None or follow is None:
                    break
                del net["CO"]
                follow["CI"], net = value, follow

    def adder(self, name, net, invert, carries):
        """One bit of a carry chain. Without a carry output it is a LUT."""
        first = "0" if net["CI"] == "x" else net["CI"]
        nets = [net["A"], net["B"], first]
        value = [(i & 1, (i >> 1 & 1) ^ invert, i >> 2) for i in range(8)]
        total = sum((a ^ b ^ c) << i for i, (a, b, c) in enumerate(value))
        if carries:
            live = [n for n in dict.fromkeys(nets) if n not in ("0", "1", "x")]

            def spread(table):
                return sum((table >> sum(
                    (index >> live.index(n) & 1 if n in live else int(n == "1"))
                    << at for at, n in enumerate(nets)) & 1) << index
                    for index in range(1 << len(live)))
            cell = Cell(name, live, spread(total))
            cell.carry = spread(sum((a + b + c > 1) << i
                                    for i, (a, b, c) in enumerate(value)))
            cell.carry_out = net["CO"]
            self.cells.append(cell)
        else:
            cell = self.cell(name, nets, total)
        cell.carry_in = first if first not in ("0", "1") else None
        cell.chain = carries or cell.carry_in is not None
        return cell

    def link(self):
        """Order the carry cells into chains."""
        source = {cell.carry_out: cell for cell in self.cells
                  if cell.carry is not None}
        after = {}
        for cell in self.cells:
            if cell.carry_in is None:
                continue
            cell.before = source.get(cell.carry_in)
            if cell.before is None or cell.before in after:
                raise FitError("A carry chain is broken")
            after[cell.before] = cell
        self.chains = []
        for cell in self.cells:
            if cell.chain and not cell.before:
                chain = [cell]
                while chain[-1] in after:
                    chain.append(after[chain[-1]])
                self.chains.append(chain)

    def cell(self, name, nets, table):
        """Drop constant, repeated and unused inputs."""
        truth = {i: table >> i & 1 for i in range(1 << len(nets))}
        live = []
        for net in nets:
            if net not in ("0", "1", "x") and net not in live:
                live.append(net)

        def value(index, live):
            state = {net: index >> at & 1 for at, net in enumerate(live)}
            return truth[sum((state.get(net, 0) if net not in ("0", "1", "x")
                              else int(net == "1")) << at
                             for at, net in enumerate(nets))]
        for net in list(live):
            at = live.index(net)
            if all(value(i, live) == value(i | 1 << at, live)
                   for i in range(1 << len(live)) if not i >> at & 1):
                live.remove(net)
        cell = Cell(name, live, sum(value(i, live) << i
                                    for i in range(1 << len(live))))
        self.cells.append(cell)
        return cell


# Worst-case delays in ps for the 3.3 V LVTTL, 16 mA, fast slew, 10 pF case.
# MAX II handbook chapter 5 (MII51005, August 2009) tables 5-15, 5-16, 5-22 to
# 5-26 and 5-31. MAX V handbook (May 2011) tables 3-18, 3-19, 3-25 to 3-31 and
# 3-36. The two small columns are 5M40Z to 5M570Z, the rest share one column
# per grade. "delay" is the programmable input delay when it is on and off.
SPEED = {
    # tLUT tCOMB tCLR  tSU  tCO   tC tFAST  tIN tGLOB tIOE  tDL   tOD   tXZ
    # tZX   tC4   tR4 tLOCAL delay            tCNT of a 16-bit counter
    "II-3": (571, 147, 238, 208, 235, 857, 159, 708, 1519, 354, 224, 1064, 756,
             1003, 429, 326, 330, (1225, 89), 3300),
    "II-4": (742, 192, 309, 271, 305, 1114, 207, 920, 1974, 374, 291, 1383,
             982, 1303, 556, 423, 429, (1592, 115), 4000),
    "II-5": (914, 236, 381, 333, 376, 1372, 254, 1132, 2430, 460, 358, 1702,
             1209, 1604, 687, 521, 529, (1960, 142), 5000),
    "V-4": (1215, 243, 401, 260, 380, 1356, 170, 907, 2261, 530, 318, 1319,
            1045, 1160, 860, 655, 1143, (1858, 569), 5400),
    "V-5": (2247, 309, 545, 321, 494, 1741, 428, 986, 3322, 1410, 509, 1543,
            1276, 1353, 1973, 1479, 2947, (2214, 616), 8400),
    "V+4": (742, 192, 309, 271, 305, 1114, 207, 920, 1974, 374, 291, 1383, 982,
            1303, 561, 445, 731, (1592, 115), 4000),
    "V+5": (914, 236, 381, 333, 376, 1372, 254, 1132, 2430, 460, 358, 1702,
            1209, 1604, 690, 548, 899, (1960, 142), 5000),
}
# Handbook pin limits in ps: tPD1, tPD2, tSU, tCO. tPD2 is the best case.
LIMITS = {
    "EPM240": {3: (4700, 3700, 1700, 4300), 4: (6100, 4800, 2200, 5600),
               5: (7500, 5900, 2700, 6900)},
    "EPM570": {3: (5400, 3700, 1200, 4500), 4: (7000, 4800, 1500, 5800),
               5: (8700, 5900, 1900, 7100)},
    "EPM1270": {3: (6200, 3700, 1200, 4600), 4: (8100, 4800, 1500, 5900),
                5: (10000, 5900, 1900, 7300)},
    "EPM2210": {3: (7000, 3700, 1200, 4600), 4: (9100, 4800, 1500, 6000),
                5: (11200, 5900, 1900, 7400)},
    "240z": {4: (7900, 5800, 2400, 6600), 5: (14000, 8500, 4600, 8600)},
    "570z": {4: (9500, 5700, 2200, 6700), 5: (17700, 8500, 4400, 8700)},
    "1270z": {4: (8100, 4800, 1500, 5900), 5: (10000, 5900, 1900, 7300)},
    "2210z": {4: (9100, 4800, 1500, 6000), 5: (11200, 5900, 1900, 7400)},
}
PIN_CLOCK = 304.0  # MHz, handbook limit for a 3.3 V LVTTL clock input


class Speed:
    """Handbook delays for one part code."""
    def __init__(self, part, die):
        two, grade = part[0] == "E", int(part[-1])
        small = die in ("240z", "570z")
        self.column = f"II-{grade}" if two else f"V{'-' if small else '+'}{grade}"
        (self.lut, self.comb, self.clr, self.su, self.co, self.ctl, self.fast,
         self.pin, self.glob, self.oe, self.dl, self.od, self.xz, self.zx,
         c4, r4, self.local, self.hold, counter) = SPEED[self.column]
        device = re.match(r"EPM\d+", part)[0] if two else die
        self.limits = LIMITS[device][grade]
        # tGLOB is printed for the smallest device. Larger ones add the
        # difference between the published clock-to-output delays.
        first = LIMITS["EPM240" if two or not small else "240z"][grade][3]
        self.glob += max(0, self.limits[3] - first)
        # The handbooks give no carry delay. The published 16-bit counter
        # period contains 15 carry steps, so what the priced parts leave of it
        # is an upper bound for them.
        self.counter = counter
        self.carry = -(-(counter - self.co - self.local - self.lut - self.su)
                       // 15)
        self.node = {"c": c4, "r": r4, "i": self.local, "l": self.local,
                     "j": self.local}
        self.source = ("MAX II handbook MII51005 August 2009, tables 5-15, 5-16"
                       ", 5-22 to 5-26, 5-31" if two else "MAX V handbook May "
                       "2011, tables 3-18, 3-19, 3-25 to 3-31, 3-36")

    def guess(self, a, b):
        """Delay between two places before routing."""
        dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
        wires = 0 if dy == 0 and dx < 2 else (
            (dx + 3) // 4 * self.node["r"] + (dy + 3) // 4 * self.node["c"])
        return wires + self.local


class Timing:
    """Longest paths through the cells for a given wire delay function.

    wire(net, kind, cell or pad) is the delay from the start of a net to one
    of its readers. kind is d for a LUT input, k for a control, o and e for a
    pad. Every wire segment is charged in full, however far it is used.
    """
    def __init__(self, netlist, speed, globals_, held):
        self.net, self.t, self.globals = netlist, speed, globals_
        self.held = held  # input nets with the programmable input delay on
        self.driver = {}
        for cell in netlist.cells:
            self.driver[cell.out] = cell
            if cell.carry is not None:
                self.driver[cell.carry_out] = cell
        # Combinational order. A latch reads itself, which is not a path.
        waits, after = {}, collections.defaultdict(list)
        for cell in netlist.cells:
            before = {self.driver[n] for n in self.reads(cell)
                      if n in self.driver}
            before = {b for b in before if b is not cell
                      and (not b.register or self.through(b, cell))}
            waits[cell] = len(before)
            for item in before:
                after[item].append(cell)
        ready = [cell for cell in netlist.cells if not waits[cell]]
        for cell in ready:
            for item in after[cell]:
                waits[item] -= 1
                if not waits[item]:
                    ready.append(item)
        self.order, self.loops = ready, len(ready) < len(netlist.cells)

    @staticmethod
    def reads(cell):
        return cell.nets

    @staticmethod
    def through(before, cell):
        """A registered adder still passes its carry on in the same cycle."""
        return before.carry is not None and before.carry_out in cell.nets

    def start(self, net):
        """Delay from the pin to the routing, for an input net."""
        t = self.t
        return t.pin + t.dl + t.hold[0 if net in self.held else 1]

    def latency(self, cell, wire):
        """Clock pin or clock net to the register."""
        net = cell.clock[0]
        if net in self.globals:
            return self.t.glob + self.t.ctl
        base = 0 if net in self.driver else self.start(net)
        return base + wire(net, "k", cell) + self.t.ctl

    def run(self, wire):
        t, sums, carries = self.t, {}, {}
        late = {c: self.latency(c, wire) for c in self.net.cells if c.register}
        # Each value maps a start (clock net and edge, or None for a pin) to
        # its latest arrival, counted from the register's own clock input or
        # from the pin, and the path to it.
        ends, found = [], {}

        def join(into, values, extra, step):
            for key, (delay, path) in values.items():
                delay += extra
                if key not in into or delay > into[key][0]:
                    into[key] = delay, (step, path)

        def arrival(net, kind, reader):
            into = {}
            step = getattr(reader, "name", reader)
            source = self.driver.get(net)
            if source is None:
                extra = wire(net, kind, reader)
                into[None] = (self.start(net) + extra, (step, (net, None)))
            elif source.register and net == source.out:
                into[source.clock] = (t.co + wire(net, kind, reader),
                                      (step, (source.name, None)))
            else:
                join(into, found[source], wire(net, kind, reader), step)
            return into
        for cell in self.order:
            total, carry = {}, {}
            for net in cell.nets:
                if net == cell.carry_in:
                    join(total, carries[cell.before], t.carry, cell.name)
                    join(carry, carries[cell.before], t.carry, cell.name)
                elif net != cell.out or cell.register:
                    values = arrival(net, "d", cell)
                    join(total, values, t.lut, cell.name)
                    join(carry, values, t.lut, cell.name)
            if cell.carry is not None:
                carries[cell] = carry
            if cell.register:
                sums[cell] = total
            else:
                found[cell] = {key: (delay + t.comb, path)
                               for key, (delay, path) in total.items()}
        for cell in self.net.cells:
            if not cell.register:
                continue
            ends += [("data", cell, key, delay + t.su, path)
                     for key, (delay, path) in sums.get(cell, {}).items()]
            for item, extra in ((cell.enable, t.ctl + t.su),
                                (cell.clear, t.ctl + t.clr)):
                if item and item[0] not in self.globals:
                    ends += [("control", cell, key, delay + extra, path) for
                             key, (delay, path) in
                             arrival(item[0], "k", cell).items()]
        outs = []
        for pad, data, enable in self.net.pads:
            for net, kind, extra in ((data, "o", t.od),
                                     (enable, "e", max(t.xz, t.zx))):
                if net not in ("0", "1", "x"):
                    # No table prices the output mux. Its twin on the enable
                    # input is tIOE.
                    outs += [(pad, key, delay + t.oe + extra, path)
                             for key, (delay, path) in
                             arrival(net, kind, pad).items()]
        return late, ends, outs

    def report(self, wire, name):
        """Summary of the worst path of each kind, in ns."""
        t = self.t
        if self.loops:
            return {"timing": {"status": "not analyzed: combinational loop"},
                    "estimated_mhz": None}
        late, ends, outs = self.run(wire)
        def ns(value):
            return None if value is None else round(value / 1000, 3)
        # Registers on one clock can see it at different times when it uses
        # ordinary routing. The handbooks have no minimum delays, so the full
        # spread counts against every path.
        times = collections.defaultdict(list)
        for cell, delay in late.items():
            times[cell.clock[0]].append(delay)
        skew = {net: max(all_) - min(all_) for net, all_ in times.items()}
        period, crossing, setup = {}, None, None
        for kind, cell, key, delay, path in ends:
            if key is None:
                setup = max(setup or -1e9, delay - late[cell])
                continue
            net, falling = key
            if net != cell.clock[0]:
                crossing = max(crossing or 0, delay)
                continue
            value = (delay + skew[net]) * (1 if falling == cell.clock[1] else 2)
            if value > period.get(net, (0,))[0]:
                period[net] = value, path, cell.name
        pins = max((d for _, key, d, _ in outs if key is None), default=None)
        clocked = max((d + max(times[key[0]]) for _, key, d, _ in outs if key),
                      default=None)
        floor = 1e6 / PIN_CLOCK
        domains = {name(net): round(1e6 / max(floor, period.get(net, (0,))[0]),
                                    2) for net in {c.clock[0] for c in late}}
        worst = max(period.values(), default=None, key=lambda item: item[0])
        steps = []
        if worst:
            path = worst[1]
            while path:
                if not steps or steps[-1] != path[0]:
                    steps.append(path[0])
                path = path[1]
        limits = t.limits
        return {
            "estimated_mhz": min(domains.values(), default=None),
            "timing": {
                "status": "estimated" + "; setup and hold of latches are not "
                "checked" * any(cell.latch for cell in self.net.cells),
                "source": t.source,
                "conditions": "worst case, 3.3 V LVTTL 16 mA fast slew, 10 pF",
                "clocks_mhz": domains,
                "register_to_register_ns": ns(worst and worst[0]),
                "critical_path": [name(s) for s in reversed(steps)],
                "setup_ns": ns(None if setup is None else
                               max(setup, limits[2])),
                "clock_to_output_ns": ns(None if clocked is None else
                                         max(clocked, limits[3])),
                "pin_to_pin_ns": ns(None if pins is None else
                                    max(pins, limits[1])),
                "unrelated_clocks_ns": ns(crossing),
                "carry_step_ns": ns(t.carry)}}

    def weights(self, places):
        """How critical each net is, 0 to 1, from the present placement."""
        t = self.t

        def wire(net, kind, reader):
            source = self.driver.get(net)
            start = source.place if source else places[net]
            end = reader.place if hasattr(reader, "place") else places[reader]
            return t.guess(start, end)
        late, ends, outs = self.run(wire)
        # Walk back from each register and pad and keep the worst total.
        best, worst = {}, {}
        ends = [(k, d, p) for _, _, k, d, p in ends]
        outs = [(k, d, p) for _, k, d, p in outs]
        # Register to register counts most. Each kind has its own scale.
        for scale, items in ((1.0, [item for item in ends if item[0]]),
                             (0.7, [item for item in ends if not item[0]]),
                             (0.7, [item for item in outs if item[0]]),
                             (0.7, [item for item in outs if not item[0]])):
            top = max((delay for _, delay, _ in items), default=1)
            for _, delay, path in items:
                share = scale * delay / top
                while path:
                    if best.get(path[0], 0) >= share:
                        path = path[1]
                        continue
                    best[path[0]] = share
                    path = path[1]
        for cell in self.net.cells:
            for net in cell.nets:
                source = self.driver.get(net)
                start = source.name if source else net
                share = min(best.get(start, 0), best.get(cell.name, 0))
                worst[net] = max(worst.get(net, 0), share)
        for pad, data, _ in self.net.pads:
            source = self.driver.get(data)
            share = min(best.get(source.name if source else data, 0),
                        best.get(pad, 0))
            worst[data] = max(worst.get(data, 0), share)
        return worst


class Graph:
    """The public routing map of one die with numbered nodes."""
    def __init__(self, die):
        self.names, self.number = [], {}
        self.ahead, self.back, self.hops, self.lines = [], [], {}, {}
        short = {"c4": "c", "r4": "r", "lab": "i", "iob": "j"}
        for (block, index), inputs in die.muxes.items():
            kind, place = block.split()
            node = self.add(f"{short[kind]}{place}.{index}")
            for name, start in inputs.items():
                if start[0] != "g":
                    start = self.add(start)
                    self.ahead[start].append((node, name))
                    self.back[node].append(start)
        # Lines without a published source still need a number.
        for block in die.fuse:
            kind, place = block.split()[0], block.split()[-1]
            if kind == "lab":
                for port in "abcd":
                    self.port(*map(int, place.split(".")), port)
            elif kind == "ioc":
                for line in range(18):
                    self.add(f"j{place.rsplit('.', 1)[0]}.{line}")

    def add(self, name):
        if name not in self.number:
            self.number[name] = len(self.names)
            self.names.append(name)
            self.ahead.append([])
            self.back.append([])
        return self.number[name]

    def port(self, x, y, port):
        """Lines of a LAB that reach one LUT port, with the mux position."""
        key = x, y, port
        if key not in self.lines:
            self.lines[key] = [
                (self.add(f"l{x}.{y}.{line[1:]}" if line[0] == "L"
                          else f"i{x}.{y}.{line}"), at)
                for at, line in enumerate(image.PORTS[port])]
        return self.lines[key]

    def distance(self, block, ends):
        """Fewest further nodes from each node to the lines of one block."""
        if block not in self.hops:
            far = {end: 0 for end in ends}
            queue = list(far)
            for node in queue:
                step = far[node] + 1
                for before in self.back[node]:
                    if before not in far:
                        far[before] = step
                        queue.append(before)
            self.hops[block] = far
        return self.hops[block]


class Fit:
    LINES = 22, 19  # nets a LAB may take from outside, by placement
    TURNS, PATIENCE = 80, 25
    ENTRY, STEPS = 2.0, 400000
    PULL, SHARP, EDGE = 5.0, 3.0, 3.0
    # Turns after a placement change, moves at once, shared wires per LAB.
    AGAIN, MOVES, HOPELESS = 40, 3, 1.0
    PRESS, GROW, PAST, KEEN = 0.6, 1.15, 0.7, 0.9

    def __init__(self, die, table, netlist, seed, speed=None, repairs=0):
        self.die, self.table, self.net = die, table, netlist
        self.dice, self.repairs = random.Random(seed), repairs
        # A lower limit routes more easily and a higher one packs tighter.
        self.lines = self.LINES[seed % 2]
        self.speed = speed
        self.labs = sorted((tuple(map(int, block[4:].split(".")))
                            for block in die.fuse if block.startswith("lab ")))
        # Timing weights cost some routability, so a crowded design also gets
        # placements that only look at the wire length.
        crowded = len(netlist.cells) > 5.5 * len(self.labs)
        self.pull = 0 if crowded and seed % 4 in (2, 3) else self.PULL
        self.source = {bit: table["pins"][netlist.pin[pad]]
                       for bit, pad in netlist.inputs.items()}
        if not hasattr(die, "graph"):
            die.graph = Graph(die)
        self.graph = die.graph
        for bit, place in self.source.items():
            if "p" + place not in self.graph.number:
                raise FitError(f"Pin {netlist.pin[netlist.inputs[bit]]} can "
                               "only be an output. The public routing map has "
                               "no path from it")
        clock_pins = {table["pins"][pin]: index for index, pin
                      in enumerate(table["clocks"]) if pin in table["pins"]}
        # A clock or clear on a dedicated pin uses the global network.
        self.globals = {bit: clock_pins[place]
                        for bit, place in self.source.items()
                        if place in clock_pins}
        # The input delay keeps the hold time of a register at 0 ns. A pin
        # that no register data or enable depends on does not need it.
        reach, held = {}, set()
        for cell in netlist.cells:
            reach[cell.out] = reach[cell.carry_out] = cell
        queue = [net for c in netlist.cells if c.register
                 for net in (*c.nets, *(c.enable or ())[:1])]
        for net in queue:
            if net not in held:
                held.add(net)
                if net in reach and not reach[net].register:
                    queue += reach[net].nets
                elif net in reach and reach[net].carry_out == net:
                    queue += reach[net].nets
        self.held = held & self.source.keys()
        self.timing = speed and Timing(netlist, speed, self.globals, self.held)
        self.place()
        self.route()
        self.spots = {cell: cell.place for cell in netlist.cells}

    # --- placement ----------------------------------------------------------

    def legal(self, cells):
        """Can these cells share a LAB?"""
        clock, clear, outside, own, chain = 0, None, [], [], False
        for cell in cells:
            if cell.register:
                if clock == 0:
                    clock, enable = cell.clock, cell.enable
                # One enable acts on every register of the LAB, so None counts.
                elif clock != cell.clock or enable != cell.enable:
                    return False
                if cell.clear:
                    if clear and clear != cell.clear:
                        return False
                    clear = cell.clear
            outside.append(cell.nets)
            own.append(cell.out)
            if cell.chain:
                chain = True
                own.append(cell.carry_in)
            other = self.net.paired.get(cell)
            if other:
                outside.append(other.nets)
                own.append(other.out)
        nets = set().union(*outside)
        nets.difference_update(own)
        if clock:
            nets.update(item[0] for item in (clock, clear) if item
                        and item[0] not in self.globals)
            if enable:
                nets.add(enable[0])
        # Ten adder bits can need 20 inputs and their control lines.
        return len(nets) <= (22 if chain else self.lines)

    def place_chains(self, slots, middle):
        """Put each chain on neighbouring cells of one row, near its pins."""
        where = collections.defaultdict(list)
        for bit, place in self.source.items():
            where[bit].append(tuple(map(int, place.split(".")[:2])))
        for pad, data, enable in self.net.pads:
            spot = self.table["pins"][self.net.pin[pad]].split(".")
            for net in (data, enable):
                where[net].append((int(spot[0]), int(spot[1])))
        for chain in sorted(self.net.chains, key=len, reverse=True):
            best = None
            pulls = [spot for cell in chain for net in (*cell.nets, cell.out)
                     for spot in where[net]] or [middle]
            for x, y in self.labs:
                for n in range(10):
                    spots = [(x + (n + i) // 10, y, (n + i) % 10)
                             for i in range(len(chain))]
                    if spots[-1][:2] not in slots or any(
                            (a, b) not in slots or slots[a, b][c]
                            for a, b, c in spots):
                        continue
                    groups = collections.defaultdict(list)
                    for cell, spot in zip(chain, spots):
                        groups[spot[:2]].append(cell)
                    if not all(self.legal([c for c in slots[lab] if c] + new)
                               for lab, new in groups.items()):
                        continue
                    at = (spots[0][0] + spots[-1][0]) / 2
                    cost = sum(abs(at - a) + abs(y - b) for a, b in pulls)
                    cost = cost / len(pulls) + 0.1 * len(groups)
                    cost += 1.5 * self.dice.random()
                    if best is None or cost < best[0]:
                        best = cost, spots
            if best is None:
                raise FitError(f"No room for a carry chain of {len(chain)} bits")
            for cell, (x, y, n) in zip(chain, best[1]):
                slots[x, y][n], cell.place = cell, (x, y)
                where[cell.out].append((x, y))

    def cluster(self, slots, order, free, readers):
        """Fill LABs with cells that share nets."""
        left = dict.fromkeys(free)
        room = sum(slots[lab].count(None) for lab in order)
        size = 10 if len(free) > 0.8 * room else 9 if len(free) > 0.6 * room else 8
        for lab in order:
            here, gain = [c for c in slots[lab] if c], collections.Counter()

            def add(cell):
                for net in {*cell.nets, cell.out}:
                    users = readers[net]
                    if len(users) < 24:
                        for other in users:
                            if other in left:
                                gain[other] += 1 / len(users)
            for cell in here:
                add(cell)
            while left and len(here) < size:
                if not gain:
                    # Start at the cell with the most nets that have one user
                    # placed already, or else at the next one in the list.
                    cell = max(left, key=lambda c: (sum(
                        any(u.place for u in readers[n]) for n in c.nets),
                        len(c.nets), self.dice.random()))
                    choices = [cell]
                else:
                    choices = sorted(gain, key=lambda c: -gain[c])
                for cell in choices:
                    if self.legal(here + [cell]):
                        break
                    gain.pop(cell, None)
                else:
                    if gain or not choices:
                        continue
                    if any(slots[lab]) or here:
                        break
                    continue
                if cell not in left:
                    break
                del left[cell]
                gain.pop(cell, None)
                here.append(cell)
                slots[lab][slots[lab].index(None)] = cell
                cell.place = lab
                add(cell)
        for cell in left:
            for lab in order:
                here = [item for item in slots[lab] if item]
                if len(here) < 10 and self.legal(here + [cell]):
                    slots[lab][slots[lab].index(None)] = cell
                    cell.place = lab
                    break
            else:
                raise FitError("The cells do not fit in the LABs. A LAB has "
                               "ten cells, one clock, one clear, one enable "
                               f"and {self.lines} input lines")

    def place(self):
        cells, labs, dice = self.net.cells, self.labs, self.dice
        for cell in cells:
            cell.place = None
        # Fill LABs near the middle first.
        middle = [sum(lab[i] for lab in labs) / len(labs) for i in (0, 1)]
        order = sorted(labs, key=lambda lab: abs(lab[0] - middle[0])
                       + abs(lab[1] - middle[1]))
        slots = {lab: [None] * 10 for lab in labs}
        self.place_chains(slots, middle)
        fixed_labs = {lab for lab in labs if any(slots[lab])}
        held = {c for group in self.net.shifts for c in group}
        held.update(self.net.paired.values())
        for group in sorted(self.net.shifts, key=len, reverse=True):
            choices = [lab for lab in order if not any(slots[lab])]
            if not choices or not self.legal(group):
                raise FitError("No free LAB for a register chain")
            lab = dice.choice(choices[:4])
            slots[lab][:len(group)] = group
            for cell in group:
                cell.place = lab
        readers = collections.defaultdict(list)
        for cell in cells:
            for net in {*cell.nets, cell.out} | {
                    item[0] for item in (cell.enable, cell.clear, cell.clock)
                    if item and item[0] not in self.globals}:
                readers[net].append(cell)
        free = [cell for cell in cells if not cell.chain and cell not in held]
        self.cluster(slots, order, free, readers)

        # Nets as lists of point numbers. Points are cells, then pads.
        number = {cell: at for at, cell in enumerate(cells)}
        spots = [cell.place or (0, 0) for cell in cells]
        for cell, lut in self.net.paired.items():
            spots[number[lut]] = lut.place = cell.place
        fixed, pads = collections.defaultdict(list), {}
        for bit, place in self.source.items():
            fixed[bit].append(tuple(map(int, place.split(".")[:2])))
            pads[bit] = fixed[bit][0]
        for pad, data, enable in self.net.pads:
            spot = self.table["pins"][self.net.pin[pad]].split(".")
            pads[pad] = int(spot[0]), int(spot[1])
            for net in (data, enable):
                fixed[net].append(pads[pad])
        points, touch = {}, [[] for _ in cells]
        for net, users in readers.items():
            ends = [number[cell] for cell in users]
            for spot in fixed.get(net, ()):
                ends.append(len(spots))
                spots.append(spot)
            if len(ends) > 1:
                points[net] = ends
                for cell in users:
                    touch[number[cell]].append(net)
        X, Y = [s[0] for s in spots], [s[1] for s in spots]
        weight = dict.fromkeys(points, 1.0)
        entry = self.ENTRY  # price of each LAB a net has to enter

        def length(net):
            ends = points[net]
            if len(ends) == 2:
                a, b = ends
                far = abs(X[a] - X[b]) + abs(Y[a] - Y[b])
                return far * weight[net] + (entry if far else 0)
            xs, ys = [X[p] for p in ends], [Y[p] for p in ends]
            return (max(xs) - min(xs) + max(ys) - min(ys)) * weight[net] \
                + entry * (len(set(zip(xs, ys))) - 1)
        cost = {net: length(net) for net in points}

        def critical():
            if not self.timing or self.timing.loops:
                return
            for at, cell in enumerate(cells):
                cell.place = X[at], Y[at]
            share = self.timing.weights(pads)
            for net in points:
                weight[net] = 1 + self.pull * share.get(net, 0) ** self.SHARP
                cost[net] = length(net)

        rand = dice.random

        def pick(items):
            return items[int(rand() * len(items))]

        def anneal(steps, start, move):
            for step in range(steps):
                if step % (steps // 8 + 1) == 0:
                    critical()
                heat = start * (1 - step / steps) ** 2 + 0.01
                change = move(step / steps)
                if change is None:
                    continue
                nets, undo = change
                new = {net: length(net) for net in nets}
                delta = sum(new.values()) - sum([cost[net] for net in nets])
                if delta <= 0 or rand() < 2.718 ** (-delta / heat):
                    cost.update(new)
                else:
                    undo()

        def shift_lab(lab, to):
            for cell in slots[lab]:
                if cell:
                    X[number[cell]], Y[number[cell]] = to
                    other = self.net.paired.get(cell)
                    if other:
                        X[number[other]], Y[number[other]] = to

        def swap_labs(_):
            a, b = pick(loose), pick(loose)
            if a == b:
                return None

            def swap():
                slots[a], slots[b] = slots[b], slots[a]
                shift_lab(a, a)
                shift_lab(b, b)
            swap()
            nets = {net for lab in (a, b) for cell in slots[lab] if cell
                    for net in touch[number[cell]]}
            nets.update(net for lab in (a, b) for cell in slots[lab] if cell
                        and cell in self.net.paired
                        for net in touch[number[self.net.paired[cell]]])
            return nets, swap

        def swap_cells(done):
            cell = pick(free)
            at = number[cell]
            old = X[at], Y[at]
            if touch[at] and rand() < 0.6:
                # Go to a LAB that shares a net with this cell.
                there = pick(points[pick(touch[at])])
                new = X[there], Y[there]
                if new not in slots:
                    new = min(dice.sample(labs, 4) if len(labs) > 4 else labs,
                              key=lambda lab: abs(lab[0] - new[0])
                              + abs(lab[1] - new[1]))
            else:
                reach = max(1, round(span * (1 - done)))
                new = (old[0] + int(rand() * (2 * reach + 1)) - reach,
                       old[1] + int(rand() * (2 * reach + 1)) - reach)
            if new == old or new not in slots:
                return None
            row, line = slots[old], slots[new]
            a = row.index(cell)
            b = line.index(None) if None in line and rand() < 0.7 \
                else int(rand() * 10)
            other = line[b]
            if other and (other.chain or other in held):
                return None
            row[a], line[b] = other, cell
            if not self.legal([c for c in line if c]) or (
                    other and not self.legal([c for c in row if c])):
                row[a], line[b] = cell, other
                return None
            X[at], Y[at] = new
            nets = touch[at]
            if other:
                to = number[other]
                X[to], Y[to] = old
                nets = {*nets, *touch[to]}

            def undo():
                row[a], line[b] = cell, other
                X[at], Y[at] = old
                if other:
                    X[to], Y[to] = new
            return nets, undo
        loose = [lab for lab in labs if lab not in fixed_labs]
        span = max(max(lab[0] for lab in labs) // 2, 2)
        if len(loose) > 1:
            anneal(int(min(30000, 40 * len(loose) ** 1.5)), 12.0, swap_labs)
        if free:
            anneal(min(self.STEPS, 700 * len(free)), 2.0, swap_cells)
        for lab, items in slots.items():
            for n, cell in enumerate(items):
                if cell:
                    cell.place = (*lab, n)
                    if cell in self.net.paired:
                        self.net.paired[cell].place = cell.place
        self.pads, self.wirelength = pads, sum(map(length, points))

        def nudge(cell, stay):
            """Move one cell to the best of a few near places."""
            if cell.chain or cell in held or cell in self.net.paired:
                return False
            at, best = number[cell], None
            old = X[at], Y[at]
            row, a = slots[old], cell.place[2]
            for _ in range(16):
                new = old if stay else (old[0] + dice.randint(-2, 2),
                                        old[1] + dice.randint(-2, 2))
                if new not in slots or (new == old) != stay:
                    continue
                line, b = slots[new], dice.randrange(10)
                other = line[b]
                if other is cell or other and (
                        other.chain or other in held or other in self.net.paired):
                    continue
                row[a], line[b] = other, cell
                fits = stay or self.legal([c for c in line if c]) and (
                    not other or self.legal([c for c in row if c]))
                if fits:
                    X[at], Y[at] = new
                    seen = set(touch[at])
                    if other:
                        X[number[other]], Y[number[other]] = old
                        seen.update(touch[number[other]])
                    price = sum(length(n) - cost[n] for n in seen) \
                        + 3 * dice.random()
                    if best is None or price < best[0]:
                        best = price, new, b, seen
                    X[at], Y[at] = old
                    if other:
                        X[number[other]], Y[number[other]] = new
                row[a], line[b] = cell, other
            if best is None:
                return False
            _, new, b, seen = best
            other = slots[new][b]
            row[a], slots[new][b] = other, cell
            (X[at], Y[at]), cell.place = new, (*new, b)
            if other:
                (X[number[other]], Y[number[other]]) = old
                other.place = (*old, a)
            cost.update((n, length(n)) for n in seen)
            return True

        def restore(state):
            for lab, items in state.items():
                slots[lab] = list(items)
                for n, cell in enumerate(items):
                    if cell:
                        X[number[cell]], Y[number[cell]] = lab
                        cell.place = (*lab, n)
            cost.update((net, length(net)) for net in points)
        self.nudge, self.restore = nudge, restore
        self.save = lambda: {lab: tuple(items) for lab, items in slots.items()}

    # --- routing ------------------------------------------------------------

    def targets(self, goal):
        """Start nodes and readers of each routed net at this placement."""
        graph = self.graph

        def block(x, y):
            """Distance to a LAB. Any of its lines counts as arrival."""
            return graph.distance(("lab", x, y), {
                line for port in "abcd" for line, _ in graph.port(x, y, port)})
        # Each target is a map from a line to the inputs it can enter.
        nets = collections.defaultdict(list)

        def target(net, far, entries, reader):
            table = collections.defaultdict(list)
            for node, lines in entries:
                for line, at in lines:
                    table[line].append((node, at))
            nets[net].append((far, dict(table), reader))
        for cell in self.net.cells:
            if cell.shift:
                continue  # The preceding register feeds D directly.
            x, y, n = cell.place
            # Port c takes the carry, and a carry output needs port d.
            free = ("ab" if cell.carry is not None else
                    "abd" if cell.carry_in else "abcd")
            ports = [(goal(f"{port}{x}.{y}.{n}".replace("b", "B", 1).replace(
                "c", "C", 1)), graph.port(x, y, port)) for port in free]
            for net in cell.nets:
                if net != cell.carry_in:
                    target(net, block(x, y), ports, ("d", cell))
        self.controls = {}

        def control(cell, lines, net):
            x, y = cell.place[:2]
            if ((x, y), lines) not in self.controls:
                self.controls[(x, y), lines] = net
                target(net, block(x, y), [
                    (goal(f"k{x}.{y}.{line}"), graph.port(x, y, "cd"[line % 2]))
                    for line in lines], ("k", (x, y)))
        for cell in self.net.cells:
            for item, lines in ((cell.clock, (0, 1)), (cell.clear, (4, 5))):
                if item and item[0] not in self.globals:
                    control(cell, lines, item[0])
            # The global network does not reach the enables.
            if cell.enable:
                control(cell, (2, 3), cell.enable[0])
        for pad, data, enable in self.net.pads:
            place = self.table["pins"][self.net.pin[pad]]
            x, y, _ = place.split(".")
            side = "output6.0" in self.die.fuse["ioc " + place]
            lines = [(graph.add(f"j{x}.{y}.{line}"), at) for at, line in
                     enumerate(range(18) if side else image.COLUMN)
                     if line is not None]
            for kind, net in (("o", data), ("e", enable)):
                if net not in ("0", "1", "x"):
                    target(net, graph.distance(
                        ("iob", x, y, side), {line for line, _ in lines}),
                        [(goal(kind + place), lines)], (kind, pad))
        starts = {bit: ["p" + place] for bit, place in self.source.items()}
        for cell in self.net.cells:
            if cell in self.net.paired:
                continue  # Only the separate LUT drives the routing network.
            x, y, n = cell.place
            starts[cell.out] = [f"b{x}.{y}.{2 * n}", f"b{x}.{y}.{2 * n + 1}",
                                f"l{x}.{y}.{n}"]
        return {net: [graph.number[name] for name in items
                      if name in graph.number]
                for net, items in starts.items() if net in nets}, nets

    def route(self):
        """Negotiated routing. Each routing node may carry one net.

        When wires stay shared, the cells at both ends of them move."""
        names, ahead = list(self.graph.names), self.graph.ahead
        base, number = len(names), {}
        node = self.speed.node if self.speed else dict.fromkeys("crilj", 1.0)
        # Delay of each node relative to a column wire.
        slow = [node.get(name[0], 0) / node["c"] for name in names]
        quick = min((s for s in slow if s), default=1.0)
        history, load = [1.0] * base, [0] * base

        def goal(name):
            if name not in number:
                number[name] = len(names)
                names.append(name)
                slow.append(0.0)
                history.append(1.0)
                load.append(0)
            return number[name]
        timed = self.timing and not self.timing.loops
        driver = {cell.out: cell for cell in self.net.cells}
        self.trace, self.moves, least, kept = [], 0, None, None
        for attempt in range(self.repairs + 1):
            starts, nets = self.targets(goal)
            share = self.timing.weights(self.pads) if timed else {}
            order = sorted(nets, key=lambda net: (-round(share.get(net, 0), 1),
                                                  len(nets[net])))
            # Old detours would stay in the way, so all nets start again.
            routes, load[:] = {}, [0] * len(load)
            history[:] = [1.0] * len(history)
            best, stuck = None, 0
            for turn in range(self.TURNS if not attempt else self.AGAIN):
                press = self.PRESS * self.GROW ** min(turn, 40)
                # Timing gives way when wires stay shared.
                keen = self.KEEN * 0.9 ** max(0, turn - 10 + 20 * attempt)
                for net in order:
                    old = routes.get(net)
                    if old is not None and not any(load[at] > 1 for at in old):
                        continue
                    for at in old or ():
                        load[at] -= 1
                    routes[net] = self.tree(
                        net, starts[net], nets[net], ahead, base, history, load,
                        press, slow, quick, keen * share.get(net, 0) ** self.EDGE, names)
                    for at in routes[net]:
                        load[at] += 1
                over = [at for at, count in enumerate(load) if count > 1]
                self.trace.append(len(over))
                if not over:
                    self.routes = {net: {names[at]: (names[step[0]], step[1])
                                         for at, step in tree.items()}
                                   for net, tree in routes.items()}
                    self.turns = len(self.trace)
                    return
                for at in over:
                    history[at] += self.PAST * (load[at] - 1)
                if turn == 24 and len(over) > len(self.labs):
                    best = min(best, len(over))
                    break  # Far too crowded. Another placement is cheaper.
                if best is None or len(over) < best:
                    best, stuck = len(over), 0
                else:
                    stuck += 1
                    if stuck > (self.PATIENCE if not attempt else 12):
                        break
            if attempt == self.repairs or best > self.HOPELESS * len(self.labs):
                break
            # Keep the best placement and move cells that share a wire there.
            if least is None or best <= least:
                least, kept = best, (self.save(), routes, over, nets)
            else:
                self.restore(kept[0])
            _, routes, over, nets = kept
            crowd, over = collections.defaultdict(list), set(over)
            for net, tree in routes.items():
                hit = over.intersection(tree)
                if not hit:
                    continue
                for _, table, (kind, cell) in nets[net]:
                    if kind != "d":
                        continue
                    for end in {at for ends in table.values() for at, _ in ends}:
                        while end in tree:
                            if end in hit:
                                crowd[end].append((cell, False))
                            end = tree[end][0]
                if net in driver:
                    for at in hit:
                        crowd[at].append((driver[net], self.dice.random() < 0.7))
            for at in self.dice.sample(sorted(crowd), min(self.MOVES, len(crowd))):
                cell, stay = self.dice.choice(crowd[at])
                self.moves += self.nudge(cell, stay)
        error = FitError(f"Routing did not finish: {min(best, least or best)} "
                         "shared wires")
        error.shared = min(best, least or best)
        raise error

    @staticmethod
    def tree(net, starts, targets, ahead, base, history, load, press, slow,
             quick, keen, names):
        """Steps from the sources of a net to all its readers."""
        delay, steps = dict.fromkeys(starts, 0.0), {}
        calm = 1 - keen
        unit = calm + keen * quick
        push, pop = heapq.heappush, heapq.heappop
        for far, table, _ in sorted(targets, key=lambda item: -min(
                (item[0].get(node, 99) for node in starts), default=99)):
            queue = [(keen * delay[node] + unit * far[node], keen * delay[node],
                      node) for node in delay if node in far]
            heapq.heapify(queue)
            best, back = {node: cost for _, cost, node in queue}, {}
            end = None
            while queue:
                _, cost, node = pop(queue)
                if node >= base:
                    end = node
                    break
                if cost > best[node]:
                    continue
                for new, name in table.get(node, ()):
                    # An input takes a place of its own but adds no delay.
                    if new in steps:
                        continue
                    price = cost + calm * history[new] * (1 + load[new] * press)
                    if price < best.get(new, 1e18):
                        best[new], back[new] = price, (node, name)
                        push(queue, (price, price, new))
                for new, name in ahead[node]:
                    if new not in far or new in delay:
                        continue
                    price = cost + keen * slow[new] + calm * history[new] * (
                        1 + load[new] * press)
                    if price < best.get(new, 1e18):
                        best[new], back[new] = price, (node, name)
                        push(queue, (price + unit * far[new], price, new))
            if end is None:
                where = names[min(node for item in table.values()
                                  for node, _ in item)]
                raise FitError(f"The public routing map has no path to {where}")
            path = []
            while end in back and end not in delay and end not in steps:
                path.append(end)
                end = back[end][0]
            for node in reversed(path):
                steps[node] = back[node]
                if node < base:
                    delay[node] = delay[back[node][0]] + slow[node]
        return steps

    def wires(self):
        """Delay from the start of each net to its readers, as routed."""
        node, found = self.speed.node, {}
        for net, tree in self.routes.items():
            delay = {}

            def reach(name):
                if name not in tree:
                    return 0 if name[0] != "l" else node["l"]
                if name not in delay:
                    delay[name] = reach(tree[name][0]) + node.get(name[0], 0)
                return delay[name]
            for name in tree:
                if name[0] in "aBCdkoe":
                    key = net, name[0] if name[0] in "koe" else "d", (
                        name[1:].rsplit(".", 1)[0] if name[0] == "k"
                        else name[1:])
                    found[key] = max(found.get(key, 0), reach(name))

        def wire(net, kind, reader):
            if kind in "oe":
                place = self.table["pins"][self.net.pin[reader]]
            else:
                if kind == "d" and reader.shift:
                    return self.speed.local  # The link inside the LAB.
                place = ".".join(map(str, reader.place[:2 if kind == "k"
                                                       else 3]))
            return found[net, kind, place]
        return wire

    def report(self):
        """Estimated timing of the routed design."""
        labels = {bit: item[3] for bit, item in self.net.ports.items()}
        for bit, pad in self.net.inputs.items():
            labels[bit] = labels[pad]
        for cell in self.net.cells:
            if cell.place:
                labels[cell.name] = labels[cell.out] = "{}_{}".format(
                    "r" if cell.register else "c", "_".join(map(str, cell.place)))
        return self.timing.report(self.wires(), lambda k: labels.get(k, str(k)))

    # --- fuses --------------------------------------------------------------

    def zeros(self):
        die, zeros = self.die, set(self.die.base)

        def burn(block, *keys):
            zeros.update(die.fuse[block][key] for key in keys)

        def keep(block, *keys):
            zeros.difference_update(die.fuse[block][key] for key in keys)
        reads = {}
        for net, tree in self.routes.items():
            for node, (start, name) in tree.items():
                kind, place = node[0], node[1:]
                if kind in "crij":
                    x, y, index = place.split(".")
                    block = {"c": "c4", "r": "r4", "i": "lab",
                             "j": "iob"}[kind] + f" {x}.{y}"
                    burn(block, *([f"i{index}.4.{name[0]}",
                                   f"i{index}.3.{name[1]}"]
                                  if name[0] in "0123" else
                                  [f"i{index}.{name}"]))
                    continue
                high, low = divmod(name, 3)
                if kind == "k":
                    x, y, index = place.split(".")
                    burn(f"lab {x}.{y}", f"k{index}.6.{high}", f"k{index}.3.{low}")
                elif kind in "oe":
                    what = {"o": "output", "e": "enable"}[kind]
                    size = 6 if "output6.0" in die.fuse["ioc " + place] else 4
                    keep("ioc " + place, *(
                        key for key in die.fuse["ioc " + place]
                        if re.match(what + r"\d\.", key)))
                    burn("ioc " + place, f"{what}{size}.{high}", f"{what}3.{low}")
                else:
                    port = kind.lower()
                    burn("lc " + place, f"{port}6.{high}", f"{port}3.{low}")
                    reads.setdefault(place, {})["abcd".index(port)] = net
        for cell in self.net.cells:
            x, y, n = cell.place
            block, lab = f"lc {x}.{y}.{n}", f"lab {x}.{y}"
            ports = reads.get(f"{x}.{y}.{n}", {})
            if cell.shift:
                keep(block, "register_chain.off")
            if cell.carry_in:
                burn(block, "carry_in")
                ports[2] = cell.carry_in
            for i in range(0 if cell.shift else 16):
                table, flip, index = cell.table, 0, i
                if cell.carry is not None and i < 8:
                    # Carry half: its carry input is inverted. The next sum
                    # sees an inverted carry, except after cells 4 and 9.
                    table, flip = cell.carry, n not in (4, 9)
                    index ^= 4 if cell.carry_in else 0
                state = sum((index >> port & 1) << cell.nets.index(net)
                            for port, net in ports.items())
                if (table >> state & 1) == flip:
                    burn(block, f"lut.{i}")
            if not cell.register:
                burn(block, "output_left.lut", "output_right.lut",
                     "output_local.lut")
                continue
            keep(block, "clk2")
            net, falling = cell.clock
            if net in self.globals:
                burn(lab, f"clk1.global{self.globals[net]}")
                self.enable(self.globals[net], x, zeros)
            else:
                burn(lab, "clk1.control")
                if f"k{x}.{y}.0" in self.routes[net]:
                    burn(lab, "clk1.control_0_not_1")
            if falling:
                burn(lab, "clk1.invert")
            if cell.clear:
                net, low = cell.clear
                burn(block, "a_clr1")
                keep(lab, "a_clr1.off")
                if net in self.globals:
                    burn(lab, f"a_clr.global{self.globals[net]}")
                    self.enable(self.globals[net], x, zeros)
                else:
                    keep(lab, "a_clr1.global")
                    if f"k{x}.{y}.5" in self.routes[net]:
                        burn(lab, "a_clr1.control_5_not_4")
                # The line clears on 0. Quartus images of published sources
                # show this for both paths, see results/open-maxv/README.md.
                if not low:
                    burn(lab, "a_clr1.invert")
            if cell.enable:
                net, low = cell.enable
                keep(lab, "ena1.off")
                if f"k{x}.{y}.3" in self.routes[net]:
                    burn(lab, "ena1.control_3_not_2")
                if low:
                    burn(lab, "ena1.invert")
        read = {self.net.pin[pad] for pad in self.net.inputs.values()}
        held = {self.net.pin[self.net.inputs[bit]] for bit in self.held}
        drive = {self.net.pin[pad]: (data, enable)
                 for pad, data, enable in self.net.pads}
        for pin, place in self.table["pins"].items():
            block = "ioc " + place
            if pin not in read and pin not in drive:
                burn(block, "enable_invert", "weak_pull_up")
                continue
            burn(block, "fast_slew_rate")
            if pin in read:
                keep(block, "input_off", "schmitt_trigger")
                if pin in held:
                    burn(block, "input_delay")
            data, enable = drive.get(pin, ("0", "0"))
            if data != "0" and data != "x":
                keep(block, "output_invert")
            if enable == "0":
                burn(block, "enable_invert")
        return zeros

    def enable(self, index, column, zeros):
        fuses = self.die.fuse[f"global {index}"]
        zeros -= {fuses["row.off"], fuses[f"column{column}.off"]}


# --- checks ------------------------------------------------------------------

def check_state(netlist, state):
    """Only the pins in the pin file may drive, and all of them must."""
    want = {}
    for bit, pin in netlist.pin.items():
        want[pin] = "read" if bit in netlist.inputs.values() else "input"
    for pad, data, enable in netlist.pads:
        want[netlist.pin[pad]] = {"0": "input", "1": "output"}.get(
            enable, "tristate")
    for pin, value in state.items():
        expected = want.get(pin, "input")
        if value == "ground" and expected == "output":
            continue
        if value != expected and not (expected == "read" and value == "input"):
            raise FitError(f"Readback: pin {pin} is {value}, not {expected}")


def prove(yosys, netlist, data, folder, table):
    """Prove that every LUT, register and pad in the POF matches the netlist.

    LUTs and registers are cut open under their place names. The proof then
    covers each LUT, next value, clock edge, clear and pad for all states.
    """
    names = {"0": "1'b0", "1": "1'b1", "x": "1'b0"}
    names.update((cell.out, ("r_" if cell.register else "c_")
                  + "_".join(map(str, cell.place))) for cell in netlist.cells)

    for cell in netlist.cells:
        if cell.carry is not None:  # The next sum must see the true carry.
            x, y, n = cell.place
            names[cell.carry_out] = ("" if n in (4, 9) else "~") + f"k_{x}_{y}_{n}"

    def name(net):
        return names.get(net, f"n{net}")
    ports = [f"input pin{pin}" for pin in table["pins"]]
    lines = [f"wire n{bit} = pin{netlist.pin[pad]};"
             for bit, pad in netlist.inputs.items()]
    late = []
    for cell in netlist.cells:
        value = (f"16'h{cell.table:x} >> {{"
                 + ", ".join(["1'b0", *map(name, reversed(cell.nets))]) + "}")
        place = name(cell.out)
        lut = "c" + "_".join(["", *map(str, cell.place)])
        if cell.carry is not None:
            ports += [f"input k{lut[1:]}", f"output dk{lut[1:]}"]
            late.append(f"assign dk{lut[1:]} = "
                        + ("" if cell.place[2] in (4, 9) else "~")
                        + f"(1'b1 & (16'h{cell.carry:x} >> {{"
                        + ", ".join(["1'b0", *map(name, reversed(cell.nets))])
                        + "}));")
        if cell.quiet:
            continue  # Only its carry is used.
        if not cell.shift:
            ports += [f"input {lut}", f"output d{lut}"]
            late.append(f"assign d{lut} = {value};")
        if not cell.register:
            continue
        ports += [f"input {place}", f"output d{place}", f"output clk{place}",
                  f"output clr{place}"]
        net, falling = cell.clock
        clock, clear = ("~" if falling else "") + name(net), "1'b0"
        if cell.clear:
            net, low = cell.clear
            clear = ("~" if low else "") + name(net)
        after = name(cell.nets[0]) if cell.shift else lut
        if cell.enable:
            net, low = cell.enable
            after = f"{'~' if low else ''}{name(net)} ? {after} : {place}"
        late.append(f"assign d{place} = {after}, clk{place} = {clock}, "
                    f"clr{place} = {clear};")
    for pad, value, enable in netlist.pads:
        pin = netlist.pin[pad]
        if value in ("0", "x") and enable == "1":
            continue  # The decoder reports a constant 0 as ground.
        if enable == "0":
            continue
        ports += [f"output out{pin}", f"output en{pin}"]
        late += [f"assign out{pin} = {name(value)};",
                 f"assign en{pin} = {name(enable)};"]
    (folder / "fit.v").write_text("\n".join(
        [f"module lr_fit({', '.join(ports)});", *lines, *late, "endmodule", ""]),
        encoding="utf-8")
    (folder / "split.v").write_text(
        image.decode(data, "lr_split", True)[1], encoding="utf-8")
    (folder / "prove.ys").write_text("""read_verilog fit.v split.v
proc
miter -equiv -flatten -make_assert lr_fit lr_split lr_miter
hierarchy -top lr_miter
sat -verify -prove-asserts -show-ports lr_miter
""", encoding="utf-8")
    run([yosys, "-q", "-s", "prove.ys"], folder)


def simulate(tools, netlist, module, top, sources, folder, table):
    """Random inputs through the source and the decoded image."""
    ports = module["ports"]
    # Clocks move alone. Clears are asserted at the start and then rarely.
    clocks = {cell.clock[0] for cell in netlist.cells if cell.register}
    clears = {cell.clear[0]: cell.clear[1] for cell in netlist.cells
              if cell.clear}
    # The step from x to 0 at time 0 is a falling edge in Verilog, so clocks
    # that are only used on that edge start at 1.
    edges = {bit: {cell.clock[1] for cell in netlist.cells
                   if cell.register and cell.clock[0] == bit} for bit in clocks}
    falling = {netlist.inputs[bit] for bit in clocks
               if bit in netlist.inputs and edges[bit] == {True}}
    clocks = {netlist.inputs[bit] for bit in clocks if bit in netlist.inputs}
    clears = {netlist.inputs[bit]: low for bit, low in clears.items()
              if bit in netlist.inputs}
    drives = [bit for bit in netlist.ports if netlist.ports[bit][2] != "output"]
    outs = [bit for bit in netlist.ports if netlist.ports[bit][2] != "input"]
    if not outs:
        raise FitError("The top module has no outputs")
    dice = random.Random(1)
    state = {bit: int(bit in falling) for bit in drives}
    lines = []
    # Pins that open, set or clear a latch move one at a time and never with
    # the data. A register with set and clear holds such a latch.
    gates, queue = set(), [net for cell in netlist.cells for net in cell.latch]
    logic = {cell.out: cell for cell in netlist.cells
             if not cell.register and not cell.latch}
    seen = set()
    for net in queue:
        if net in netlist.inputs:
            gates.add(netlist.inputs[net])
        elif net in logic and net not in seen:
            seen.add(net)
            queue += logic[net].nets
    gates = sorted(gates - clocks)
    if gates:
        state.update({bit: int(clears[bit]) for bit in clears})
    first, skip = dict(state), 0

    def passes(bit):
        """Would this pin release clear while set is still active?

        Hardware then sets the register, but Verilog sees no event."""
        def active(state):
            known = {}

            def value(net):
                if net in netlist.inputs:
                    return state.get(netlist.inputs[net], 0)
                if net not in known:
                    cell = logic.get(net)
                    known[net] = 0 if cell is None else cell.table >> sum(
                        value(n) << at for at, n in enumerate(cell.nets)) & 1
                return known[net]
            return [tuple(map(value, cell.pair)) for cell in netlist.cells
                    if cell.pair]
        return any(old[1] and new == (1, 0) for old, new in zip(
            active(state), active({**state, bit: 1 - state[bit]})))
    begin = 2 * len(gates) + 8  # Pulse every latch control before comparing.
    for step in range(VECTORS if gates else 0):
        if step == begin:
            skip = len(lines)
        for bit in drives:
            if bit not in clocks and bit not in gates and dice.random() < 0.4:
                state[bit] ^= 1
        lines.append(dict(state))
        bit = gates[step // 2 % len(gates)] if step < begin else dice.choice(gates)
        # A clear is on for a tenth of the time, so registers can work.
        rest = bit in clears and state[bit] == clears[bit]
        if (step < begin or not rest or dice.random() < 0.1) and not passes(bit):
            state[bit] ^= 1
            lines.append(dict(state))
        for _ in range(2 if clocks else 0):
            for bit in clocks if step < begin else [dice.choice(sorted(clocks))]:
                state[bit] ^= 1
                lines.append(dict(state))
    for step in range(0 if gates else VECTORS):
        for bit in drives:
            if bit in clears:
                on = step < 8 or dice.random() < 0.02
                state[bit] = int(on != clears[bit])
            elif bit not in clocks and dice.random() < 0.4:
                state[bit] ^= 1
        lines.append(dict(state))
        for _ in range(2 if clocks else 0):
            for bit in clocks if step < 8 else [dice.choice(sorted(clocks))]:
                state[bit] ^= 1
                lines.append(dict(state))
    width = max(len(drives), 1)
    (folder / "vectors.txt").write_text("\n".join(
        "".join(str(line[bit]) for bit in reversed(drives)) or "0"
        for line in lines) + "\n", encoding="utf-8")

    start = "".join(str(first[bit]) for bit in reversed(drives)) or "0"

    def link(bank, bit):
        return (f"{bank}[{outs.index(bit)}]" if bit in outs
                else f"drive[{drives.index(bit)}]")
    source = ", ".join(
        f".{name}({{{', '.join(link('want', bit) for bit in reversed(port['bits']))}}})"
        for name, port in ports.items())
    pins = ", ".join(f".pin{netlist.pin[bit]}({link('got', bit)})"
                     for bit in netlist.ports)
    # A weak outside driver gives released pins a known value.
    weak = "\n".join(
        f"  assign (weak1, weak0) {bank}[{at}] = "
        + (f"in[{drives.index(bit)}];" if bit in drives else "i[0];")
        for at, bit in enumerate(outs) for bank in ("want", "got"))
    (folder / "bench.v").write_text(f"""`timescale 1ns/1ps
module lr_bench;
  reg [{width - 1}:0] data [0:{len(lines) - 1}];
  reg [{width - 1}:0] in = {width}'b{start}; integer i = 0;
  wire [{width - 1}:0] drive = in;
  wire [{len(outs) - 1}:0] want, got;
{weak}
  {top} source({source});
  lr_image image({pins});
  initial begin
    $readmemb("vectors.txt", data);
    for (i = 0; i < {len(lines)}; i = i + 1) begin
      in = data[i]; #10; $display("R %b %b", want, got);
    end
    $finish;
  end
endmodule
""", encoding="utf-8")
    run([tools["iverilog"], "-g2012", "-s", "lr_bench", "-o", "bench.vvp",
         "bench.v", "image.v", *sources], folder)
    results = [line.split()[1:] for line in
               run([tools["vvp"], "-n", "bench.vvp"], folder).splitlines()
               if line.startswith("R ")]
    if len(results) != len(lines):
        raise FitError("Simulation stopped early")
    seen = [set() for _ in outs]
    for number, (want, got) in list(enumerate(results))[skip:]:
        for at, bit in enumerate(outs):
            value = want[-1 - at]
            if value in "01":
                seen[at].add(value)
                if got[-1 - at] != value:
                    raise FitError("Readback differs from the source at vector "
                                   f"{number}, {netlist.ports[bit][3]}")
    blind = [netlist.ports[bit][3] for at, bit in enumerate(outs)
             if not seen[at]]
    if blind:
        raise FitError(f"The source never drives {', '.join(blind)} to a known "
                       "value. Add a reset or an initial value")
    return {"vectors": len(lines) - skip, "outputs": len(outs),
            "outputs_toggled": sum(len(values) == 2 for values in seen)}


def choose(yosys, top, sources, folder, pins, table, die, limit, part, target):
    """Fit the smallest netlist. Fall back to plain LUTs if it does not fit.

    With a target frequency more placements are tried until one meets it."""
    # Run once before the four mapping strategies. Writing an intermediate
    # netlist during mapping changes Yosys's cell ordering and the chosen fit.
    (folder / "pads.v").write_text(PADS.replace(" endmodule", "\nendmodule") + SUM)
    try:
        reads = open_tristate.resolve(yosys, folder, [f'read_verilog -sv "{name}"' for name in sources], top)
    except ValueError as e:
        raise FitError(str(e)) from e
    checks = [*reads,
        "read_verilog -lib pads.v", f"hierarchy -check -top {top}", "proc", "flatten",
        "write_json early.json", "tribuf", "opt_clean", "check -assert", "write_json pads.json"]
    run([yosys, "-q", "-p", "; ".join(checks)], folder)
    try:
        check_drivers(folder, top)
    except ValueError as e:
        raise FitError(str(e)) from e
    raw = json.loads((folder / "pads.json").read_bytes())["modules"][top]
    pads = {b for p in raw["ports"].values() if p["direction"] != "input" for b in p["bits"]}
    for cell in raw["cells"].values():
        if cell["type"] in ("$tribuf", "$_TBUF_") and not set(cell["connections"]["Y"]) <= pads:
            raise FitError("internal tri-state buffer")
    # The strategies run in folders of their own.
    reads = [re.sub(r'(?<= )"?([^" ]+)"?$', r'"../\1"', line) for line in reads]

    def variant(options):
        module = synthesize(yosys, top, reads, folder / "map{}{}".format(
            *map(int, options)), *options)
        return module, Netlist(module, pins, table)
    with ThreadPoolExecutor(4) as pool:
        found = list(pool.map(variant, ((True, True), (True, False),
                                        (False, True), (False, False))))
    # sorted is stable: at equal size the chain and the enables win.
    found += [(module, Netlist(module, pins, table, pack=False))
              for module, netlist in found if netlist.shifts]
    found = [item for at, item in enumerate(found) if not any(
        item[0] == other[0] and len(item[1].shifts) == len(other[1].shifts)
        for other in found[:at])]
    found = sorted(found, key=lambda item: item[1].size)
    if found[0][1].size > limit:
        raise FitError(f"The design needs {found[0][1].size} logic "
                       f"cells. {part} has {limit}")
    found = [item for item in found if item[1].size <= limit]
    speed, tried, problem, best = Speed(part, table["die"]), 0, None, None
    # A small design is quick to place, so keep the fastest of several.
    tries = max(1, min(12, 400 // max(1, found[0][1].size)))
    # Try the smallest netlist first, then the others. Then take the placements
    # that came closest and move the cells that share wires.
    queue = [(0, seed, 0, 0) for seed in range(1, max(4, tries) + 1)]
    if found[0][1].size > 600:
        queue = queue[:2]  # These take half a minute each.
    queue += [(0, seed, at, 0) for seed in range(1, len(queue) + 1 if
              found[0][1].size > 600 else 5)
              for at in range(1, len(found))]
    close, good = [], []
    while queue:
        _, seed, at, repairs = queue.pop(0)
        module, netlist = found[at]
        try:
            fit = Fit(die, table, netlist, seed, speed, repairs)
        except FitError as error:
            problem = problem or error
            if hasattr(error, "shared"):
                problem = error if not hasattr(problem, "shared") else min(
                    problem, error, key=lambda e: e.shared)
                close += [] if repairs else [(error.shared, seed, at, 25)]
        else:
            tried += 1
            report = fit.report()
            mhz = report["estimated_mhz"] or 0
            if target is None or mhz >= target:
                times = report["timing"]
                good.append((netlist.size, times.get(
                    "register_to_register_ns") or 0, sum(times.get(kind) or 0 for
                    kind in ("setup_ns", "clock_to_output_ns", "pin_to_pin_ns")),
                    tried, module, netlist, fit, report))
            best = max(best or 0, mhz)
        if good and (tried >= tries or not queue or queue[0][2] != at):
            *_, module, netlist, fit, report = min(good, key=lambda g: g[:4])
            for cell, spot in fit.spots.items():
                cell.place = spot  # A later attempt moved the cells.
            return module, netlist, fit, {**report, "placements": tried}
        if not queue and close:
            queue, close = sorted(close)[:8 if netlist.size < 250 else 4], []
    if best is None:
        raise problem
    raise FitError(f"Timing target missed. The best of {tried} placements is "
                   f"estimated at {best} MHz, the target is {target:g} MHz")


def build(args):
    out = args.out.resolve()
    if out.exists():
        raise FitError(f"{out} already exists")
    part = args.device.upper()
    if part not in {row[2] for row in image.rows("open_maxv.tsv")[1:]}:
        raise FitError(f"Unsupported device: {args.device}")
    if not NAME.fullmatch(args.top) or args.top.startswith(("lr_", "LR_")):
        raise FitError(f"Top module name {args.top} is not supported")
    table = image.package(part)
    pins = read_pins(args.pins)
    tools = {name: find_tool(args.toolchain, name)
             for name in ("yosys", "iverilog", "vvp")}
    with tempfile.TemporaryDirectory(prefix="open_maxv_") as name:
        folder, sources = Path(name), []
        for index, given in enumerate(args.source):
            # Fixed names keep unusual source paths out of tool scripts.
            sources.append(f"source{index}.sv")
            shutil.copyfile(given, folder / sources[-1])
        # Small parts are larger dies. Keep to the size on the label.
        limit = int(re.match(r"(?:5M|EPM)(\d+)", part)[1])
        die = image.Die(table["die"])
        module, netlist, fit, timing = choose(
            tools["yosys"], args.top, sources, folder, pins, table, die, limit,
            part, args.freq)
        if args.freq and timing["estimated_mhz"] is None:
            raise FitError("--freq needs a design with registers whose timing "
                           "can be estimated")
        data = image.write_pof(die, part, fit.zeros())
        found, text, state = image.decode(data)
        if found != part:
            raise FitError("Readback: wrong part code")
        check_state(netlist, state)
        (folder / "image.v").write_text(text, encoding="utf-8")
        prove(tools["yosys"], netlist, data, folder, table)
        checks = simulate(tools, netlist, module, args.top, sources, folder,
                          table)
    summary = {
        "device": part, "top": args.top, "image": "design.pof",
        "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
        "logic_cells": netlist.size,
        "logic_cells_total": limit,
        "registers": sum(cell.register for cell in netlist.cells),
        "carry_cells": sum(cell.chain for cell in netlist.cells),
        "register_chain_links": sum(cell.shift for cell in netlist.cells),
        "paired_luts": len(netlist.paired),
        "enabled_registers": sum(bool(cell.enable) for cell in netlist.cells),
        "latches": sum(bool(cell.latch) for cell in netlist.cells),
        "pins": len(netlist.pin), "readback": {"proof": "passed", **checks},
        "target_mhz": args.freq, **timing, "hardware": "not tested",
    }
    out.mkdir(parents=True)
    (out / "design.pof").write_bytes(data)
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n",
                                      encoding="utf-8", newline="\n")
    print(json.dumps(summary, indent=2))


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--device", required=True)
    parser.add_argument("--top", required=True)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--pins", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--toolchain", type=Path)
    parser.add_argument("--freq", type=float, metavar="MHZ",
                        help="refuse an image whose estimate is slower")
    try:
        build(parser.parse_args())
    except (FitError, image.ImageError, OSError) as error:
        raise SystemExit(f"open_maxv: {error}")


if __name__ == "__main__":
    main()
