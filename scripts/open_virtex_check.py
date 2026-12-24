# SPDX-License-Identifier: MPL-2.0
"""Compare a decoded image with the synthesized netlist, cell by cell.

`Synth` reads the Yosys JSON file again, without the packer. For each net that a
decoded cell stands for, the function of the decoded cell must equal the function
of the synthesized cell for every combination of the nets that both read. The
synthesized logic has no loops, so equal functions everywhere mean equal designs.
"""
from itertools import product
import json


def need(ok, message):
    if not ok:
        raise ValueError(message)


class Synth:
    def __init__(self, path, top):
        module = json.loads(path.read_text())["modules"][top]
        self.driver, self.flops, self.outputs, self.inputs = {}, {}, {}, {}
        self.ports = {}
        for name, port in module["ports"].items():
            for i, bit in enumerate(port["bits"]):
                self.ports[bit] = name if len(port["bits"]) == 1 else f"{name}[{i + port.get('offset', 0)}]"
        for name, cell in module["cells"].items():
            kind, p = cell["type"], {k: b[0] if len(b) == 1 else b for k, b in cell["connections"].items()}
            setting = cell.get("parameters", {})
            get = lambda k, other="0": "0" if p.get(k, other) == "x" else p.get(k, other)
            if kind.startswith("LUT"):
                n = int(kind[3:])
                self.driver[p["O"]] = "table", int(setting["INIT"].replace("x", "0"), 2), [get(f"I{i}") for i in range(n)]
            elif kind == "INV":
                self.driver[p["O"]] = "table", 1, [get("I")]
            elif kind == "MULT_AND":
                self.driver[p["LO"]] = "table", 8, [get("I0"), get("I1")]
            elif kind == "XORCY":
                self.driver[p["O"]] = "table", 6, [get("LI"), get("CI")]
            elif kind == "MUXCY":  # index bits: S, CI, DI
                self.driver[p["O"]] = "table", sum(((i >> 1 if i & 1 else i >> 2) & 1) << i for i in range(8)), \
                    [get("S"), get("CI"), get("DI")]
            elif kind == "BUFG":
                self.driver[p["O"]] = "table", 2, [get("I")]
            elif kind.startswith("FD"):
                lines = [k for k in ("R", "S", "CLR", "PRE") if k in p]
                need(len(lines) < 2, f"{kind} is not supported in this route")
                line = lines[0] if lines else None
                self.flops[p["Q"]] = {
                    "name": name, "D": get("D"), "C": get("C"), "CE": get("CE", "1"), "line": get(line) if line else "0",
                    "to": int(line in ("S", "PRE")), "sync": line in ("R", "S", None),
                    "falling": kind.endswith("_1") != bool(int(setting.get("IS_C_INVERTED", "0"), 2)),
                    "start": setting.get("INIT", "x")[-1]}
            elif kind in ("IBUF", "OBUF", "OBUFT", "IOBUF"):
                pad = p["I"] if kind == "IBUF" else p["IO"] if kind == "IOBUF" else p["O"]
                if kind != "OBUF" and kind != "OBUFT":
                    self.inputs[p["O"]] = self.ports[pad]
                if kind != "IBUF":
                    self.outputs[self.ports[pad]] = get("I"), "0" if kind == "OBUF" else get("T")
            else:
                need(kind == "$scopeinfo", f"{kind} is not supported in this route")
        self.no_loops()

    def no_loops(self):
        state = {}
        for first in self.driver:
            todo = [(first, False)]
            while todo:
                bit, done = todo.pop()
                if done:
                    state[bit] = 2
                elif bit in self.driver and state.get(bit) != 2:
                    need(state.get(bit) != 1, "the logic contains a loop")
                    state[bit] = 1
                    todo.append((bit, True))
                    todo += [(b, False) for b in self.driver[bit][2] if state.get(b) != 2]


class Compare:
    """`nets` maps decoded cells to netlist bits; `pads` maps port names to pads."""
    def __init__(self, synth, image, nets, pads):
        self.synth, self.image, self.pads = synth, image, pads
        self.nets = dict(nets)
        for bit, port in synth.inputs.items():
            self.nets["PAD." + pads[port]] = bit
        self.checked = 0

    # Leaves of a function and its value for given leaves
    def synth_leaves(self, bit, stop, found, top=False):
        """Walk back to the nets that the image reads, or to registers and pads."""
        if bit in ("0", "1"):
            return
        if not top and (bit in stop or bit not in self.synth.driver):
            found.add(bit)
            return
        for b in self.synth.driver[bit][2]:
            self.synth_leaves(b, stop, found)

    def synth_value(self, bit, env, top=False):
        if bit in ("0", "1"):
            return int(bit)
        if bit in env and not top:
            return env[bit]
        _, init, pins = self.synth.driver[bit]
        return init >> sum(self.synth_value(b, env) << i for i, b in enumerate(pins)) & 1

    def pins(self, cell):
        kind, p = self.image.cells[cell]
        if kind == "LUT":
            init = p["=INIT"]
            matters = [any((init >> k ^ init >> (k ^ 1 << i)) & 1 for k in range(16)) for i in range(4)]
            return [p[f"A{i + 1}"] if m else "0" for i, m in enumerate(matters)]
        if kind == "MUXCY":
            return [p["S"], p["CI"]] + ([p["DI0"], p["DI1"]] if p["DI"] == "and" else [p["DI"]])
        if kind == "XORCY":
            return [p["LI"], p["CI"]]
        if kind == "BUFGCE":
            need(p["CE"] == "1", f"{cell}: the clock buffer can stop")
            return [p["I"]]
        raise ValueError(f"unexpected {kind} {cell}")

    def image_leaves(self, signal, found, top=False):
        need(signal is not None, "an input reads a wire that is switched off")
        if signal in ("0", "1"):
            return
        cell = signal.lstrip("~")
        if cell in self.nets and not top:
            found.add(self.nets[cell])
            return
        need(cell in self.image.cells, f"{cell} is not part of the design")
        for s in self.pins(cell):
            self.image_leaves(s, found)

    def image_value(self, signal, env, top=False):
        if signal in ("0", "1"):
            return int(signal)
        if signal[0] == "~":
            return 1 - self.image_value(signal[1:], env, top)
        if signal in self.nets and not top:
            return env[self.nets[signal]]
        kind, p = self.image.cells[signal]
        v = [self.image_value(s, env) for s in self.pins(signal)]
        if kind == "LUT":
            return p["=INIT"] >> (v[0] | v[1] << 1 | v[2] << 2 | v[3] << 3) & 1
        if kind == "MUXCY":
            return v[1] if v[0] else v[2] & v[-1]
        return v[0] ^ v[1] if kind == "XORCY" else v[0]

    def no_stray_inputs(self, cell, p):
        """An input that the table ignores is off or constant, unless the carry stage reads it."""
        carry = self.image.cells.get(cell + "CY", (None, {}))[1].get("DI")
        for i, used in enumerate(self.pins(cell), 1):
            need(used != "0" or p[f"A{i}"] in (None, "0", "1") or (i == 1 and p["A1"] == carry),
                 f"{cell}: input {i} is connected for nothing")

    def equal(self, bit, signal, what, top=False):
        found, reads = set(), set()
        self.image_leaves(signal, reads, top)
        self.synth_leaves(bit, reads, found, top)
        leaves = sorted(found | reads, key=str)
        need(len(leaves) <= 14, f"{what}: too many inputs to compare")
        # Nets that are a function of the other nets; combinations that break it cannot occur.
        tied = [b for b in leaves if b in self.synth.driver and
                all(p in found | reads or p in ("0", "1") for p in self.synth.driver[b][2])]
        for values in product((0, 1), repeat=len(leaves)):
            env = dict(zip(leaves, values))
            need(self.synth_value(bit, env, top) == self.image_value(signal, env, top) or
                 any(self.synth_value(b, env, True) != env[b] for b in tied if b != bit or not top),
                 f"{what}: the image computes something else")
        self.checked += 1

    def run(self, outputs):
        """`outputs` is {port: expected pad settings}."""
        synth, image = self.synth, self.image
        driven = {pad for pad, (kind, *_) in image.pads.items() if kind}
        need(driven == {self.pads[p] for p in synth.outputs}, "the wrong pads are driven")
        for port, (data, off) in synth.outputs.items():
            _, o, t, _ = image.pads[self.pads[port]]
            self.equal(off, t, f"output enable of {port}")
            if t != "1":
                self.equal(data, o, f"output {port}")
        for pad, config in outputs.items():
            found = {k: v for k, v in image.pads[pad][3].items() if not k.startswith("MUX_")}
            need(found == config, f"{pad}: wrong pad settings {found}")
        for pad, found in image.settings.items():
            need(not found.get("DELAY") and not found.get("I_DELAY_ENABLE") and found.get("IBUF_MODE", "CMOS") == "CMOS",
                 f"{pad}: wrong input settings {found}")
        need(image.inputs <= {self.pads[p] for p in synth.inputs.values()}, "an unexpected pad is read")
        registers = 0
        for cell, (kind, p) in image.cells.items():
            if kind != "FF":
                need(not p.get("=INIT_OUT"), f"{cell}: wrong stop level")
                if cell in self.nets:
                    self.equal(self.nets[cell], cell, cell, True)
                if kind == "LUT":
                    self.no_stray_inputs(cell, p)
                continue
            need(cell in self.nets and self.nets[cell] in synth.flops, f"{cell} is not part of the design")
            f, registers = synth.flops[self.nets[cell]], registers + 1
            name = f["name"]
            need(not p["=LATCH"], f"{name} became a latch")
            self.equal(f["D"], p["D"], f"D of {name}")
            self.equal(f["CE"], p["CE"], f"CE of {name}")
            need(p["C"] not in ("0", "1", None), f"{name} has no clock")
            self.equal(f["C"], p["C"][1:] if f["falling"] and p["C"][0] == "~" else p["C"], f"clock of {name}")
            need(f["falling"] == (p["C"][0] == "~"), f"{name} uses the wrong clock edge")
            # A register without a start value starts as its reset leaves it, or at 0.
            need(p["=INIT"] == (f["to"] if f["start"] == "x" else int(f["start"])), f"{name} starts with the wrong value")
            level = p.get("=SRVAL", p["=INIT"])
            lines = {level: p["SR"], 1 - level: p["REV"]}
            self.equal(f["line"], lines[f["to"]], f"set/reset of {name}")
            self.equal("0", lines[1 - f["to"]], f"unused set/reset of {name}")
            need(bool(p["=SYNC"]) == (f["line"] != "0" and f["sync"]), f"{name}: set/reset has the wrong style")
        return registers
