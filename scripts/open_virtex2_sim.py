# SPDX-License-Identifier: MPL-2.0
"""Simulation model for decoded RAMB16 and MULT18X18 designs."""
from copy import copy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_virtex_decode as logic
from open_virtex_decode import need


def verilog(image, ports, name="chip"):
    """Wrap the shared decoded logic model with a behavioral model of each hard block."""
    blocks = {key: cell for key, cell in image.cells.items() if cell[0] in ("BRAM", "MULT")}
    if not blocks:
        return logic.verilog(image, ports, name)
    view = copy(image)
    view.pads, view.inputs, view.cells = dict(image.pads), set(image.inputs), {}
    wires, model, internal, mapped = [], [], [], dict(ports)
    extern = []
    for label, pad in ports.items():
        kind = image.pads[pad][0]
        way = "inout" if kind and pad in image.inputs else "output" if kind else "input"
        extern.append(f"{way} \\{label} ")

    def link(key, driven):
        pin = f"block_link_{len(internal)}"
        need(pin not in ports, "reserved simulation name")
        internal.append(pin)
        mapped[pin] = pin
        if driven:
            view.inputs.add(pin)
            view.pads[pin] = ("", None, None, {})
            wires.append(f"wire {pin} = {key};")
        else:
            view.pads[pin] = ("out", key, "0", {})
            wires.append(f"wire {pin};")
        return pin

    outputs = {}
    for i, (site, (kind, p)) in enumerate(blocks.items()):
        prefix = f"b{i}_"
        pins = image.db["tiles"]["BRAM"]["bels"][kind]["out"]
        for pin in pins:
            outputs[site + "." + pin] = prefix + pin

    def translate(signal):
        if not isinstance(signal, str) or signal.lstrip("~") not in outputs:
            return signal
        source = outputs[signal.lstrip("~")]
        if source not in alias:
            alias[source] = "PAD." + link(source, True)
        return ("~" if signal.startswith("~") else "") + alias[source]

    alias = {}
    for key, (kind, p) in image.cells.items():
        if key not in blocks:
            view.cells[key] = kind, {k: translate(v) for k, v in p.items()}
    for pad, (kind, data, off, config) in image.pads.items():
        view.pads[pad] = kind, translate(data), translate(off), config

    for i, (_, (kind, p)) in enumerate(blocks.items()):
        prefix = f"b{i}_"

        def signal(pin):
            value = p[pin]
            if value in ("0", "1"):
                return "1'b" + value
            if value in outputs:
                return outputs[value]
            need(value is not None, f"undriven {pin}")
            return link(translate(value), False)

        def bus(pin, width, low=0):
            return "{" + ",".join(signal(f"{pin}[{j}]") for j in reversed(range(low, width))) + "}"

        if kind == "MULT":
            need(not p["=PREG"], "registered multiplier")
            model += [f"wire signed [17:0] {prefix}{pin} = {bus(pin, 18)};" for pin in "AB"]
            model.append(f"wire signed [35:0] {prefix}P = {prefix}A * {prefix}B;")
            continue
        data, parity = prefix + "data", prefix + "parity"
        model += [f"reg [16383:0] {data} = 16384'h{p['=DATA']:x};",
                  f"reg [2047:0] {parity} = 2048'h{p['=DATAP']:x};"]
        for side in "AB":
            width = int(p["=DATA_WIDTH_" + side][1:])
            extra, size = width // 9, width - width // 9
            shift = size.bit_length() - 1
            a, dout, dp = prefix + "addr" + side, prefix + "DO" + side, prefix + "DOP" + side
            init, reset = p["=INIT_" + side], p["=SRVAL_" + side]
            model += [f"wire [{13-shift}:0] {a} = {bus('ADDR' + side, 14, shift)};",
                      f"reg [31:0] {dout} = 32'h{init & 0xffffffff:x};", f"reg [3:0] {dp} = 4'h{init >> 32:x};"]
            clk, en, rst, we = (signal(pin) for pin in ("CLK" + side, "EN" + side, "RST" + side, "WE" + side + "[0]"))
            model.append(f"always @(posedge {clk}) if ({en}) begin")
            for n, mem, pin, q, sr in ((size, data, "DI", dout, reset & 0xffffffff),
                                       (extra, parity, "DIP", dp, reset >> 32)):
                if not n:
                    continue
                value, address = bus(pin + side, n), f"{mem}[{a} * {n} +: {n}]"
                mode = p["=WRITE_MODE_" + side]
                read = f"{we} ? {value} : {address}" if mode == "WRITE_FIRST" else address
                gate = f"if (!{we}) " if mode == "NO_CHANGE" else ""
                model += [f"  if ({we}) {address} <= {value};",
                          f"  if ({rst}) {q} <= {sr}; else {gate}{q}[{n-1}:0] <= {read};"]
            model.append("end")
    args = [f"\\{p} " for p in ports] + internal
    return (logic.verilog(view, mapped, "fabric") + f"\nmodule {name}(" + ", ".join(extern) + ");\n" +
            "\n".join(wires + model) + "\nfabric u(" + ", ".join(args) + ");\nendmodule\n")
