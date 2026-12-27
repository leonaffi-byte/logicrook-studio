# SPDX-License-Identifier: MPL-2.0
"""Keep pins floating where the source says z. Shared by the open drivers.

Yosys's tribuf rewrites only a choice with a direct z. It leaves the z of a case statement or a nested
choice in place, and later steps turn that into a driven level without a message.
"""
import json
import os
from pathlib import Path
import re
import subprocess

# A z or ? digit, a base followed by a macro, or a tri-state primitive.
FLOAT = re.compile(r"'[sS]?[bodhBODH]?\s*[0-9a-fA-FxX_]*[zZ?`]|\b(?:bufif|notif)[01]\b")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def last_net(module):
    wires = [w for c in module["cells"].values() for w in c["connections"].values()]
    return max(b for bits in [[1], *wires, *(p["bits"] for p in module["ports"].values())] for b in bits if isinstance(b, int))


ONE = format(1, "032b")
SIZES = {"$pos": dict(A_SIGNED="0", A_WIDTH=ONE, Y_WIDTH=ONE), "$_AND_": {}}


def cell_of(kind, **wires):
    """A word-level cell for one bit. Its output is Y."""
    return dict(hide_name=1, type=kind, attributes={}, parameters=SIZES.get(kind, {"WIDTH": ONE}),
                port_directions={k: "output" if k == "Y" else "input" for k in wires},
                connections={k: [v] for k, v in wires.items()})


CHOICES = ("$mux", "$pmux", "$tribuf")
STORES = ("$dff", "$dffe", "$adff", "$adffe", "$sdff", "$sdffe", "$sdffce", "$aldff", "$aldffe", "$dlatch", "$adlatch")
RESETS = ("ARST_VALUE", "SRST_VALUE")
# These also hand on a z in their data. Every other cell makes an undefined value of it.
CARRIERS = ("$shift", "$shiftx", "$shl", "$shr", "$sshl", "$sshr", "$bmux", "$demux", "$bwmux", "$buf", "$dffsr", "$dffsre",
            "$ff", "$sr", "$dlatchsr", "$mem", "$mem_v2", "$memwr", "$memwr_v2", "$meminit", "$meminit_v2")


def tristate(module):
    """Give every pin whose z comes through more than one choice, or through a register, a single tri-state buffer.

    Yosys's tribuf only knows `enable ? value : z` for a whole word. It leaves the z of a case statement, a nested
    choice, a mixed word or a register in place, and a later step makes that a 0: the pin would drive instead of float.
    A register that can hold a z becomes two, one for the value and one for the enable.
    A bus inside the design becomes ordinary logic. Its value is undefined while nothing drives it.
    Returns None when tribuf does the whole job, or the changed module.
    """
    drivers, readers, choices, stores, pins, both, shared, carried = {}, set(), {}, {}, set(), set(), set(), set()
    for port in module["ports"].values():
        if port["direction"] != "input":
            pins |= {b for b in port["bits"] if isinstance(b, int)}
        if port["direction"] == "inout":
            both |= set(port["bits"])
    # Yosys writes to a selected bit with a mask.
    masked = {net["attributes"].get("src") for name, net in module["netnames"].items() if "$bitselwrite$" in name}
    starts, unclear = {}, set()
    for net in module["netnames"].values():
        for bit, value in zip(net["bits"], reversed(net.get("attributes", {}).get("init", ""))):
            if value != "x":
                unclear |= {bit} if starts.setdefault(bit, value) != value else set()
    for cell in module["cells"].values():
        wires, kind = cell["connections"], cell["type"]
        if kind in CHOICES:
            select = wires["EN" if kind == "$tribuf" else "S"]
            for i, y in enumerate(wires["Y"]):
                rest = [wires["B"][i + k * len(wires["Y"])] for k in range(len(select))] if kind != "$tribuf" else ["z"]
                # The first value holds when no select is on. A buffer is a choice between z and its input.
                data = [wires["A"][i], *rest] if kind != "$tribuf" else ["z", wires["A"][i]]
                shared |= {y} & choices.keys()
                choices.setdefault(y, []).append((data, select))
                drivers.setdefault(y, []).append((cell, i))
            readers |= set(select)
        elif kind == "$pos":
            fill = wires["A"][-1] if int(cell["parameters"]["A_SIGNED"], 2) else "0"
            for i, y in enumerate(wires["Y"]):
                shared |= {y} & choices.keys()
                choices.setdefault(y, []).append(([[*wires["A"], *[fill] * i][i]], []))
                drivers.setdefault(y, []).append((cell, i))
        elif kind in STORES:
            for i, q in enumerate(wires["Q"]):
                resets = [cell["parameters"][name][-1 - i] for name in RESETS if name in cell["parameters"]] + [starts.get(q)]
                stores.setdefault(q, []).append((cell, i, [wires[pin][i] for pin in ("D", "AD") if pin in wires] +
                                                 [v for v in resets if v == "z"]))
            readers |= {b for pin, bits in wires.items() if pin not in ("D", "AD", "Q") for b in bits}
        else:
            directions = cell.get("port_directions", {})
            found = {b for pin, bits in wires.items() if directions.get(pin) != "output" for b in bits}
            readers |= found
            if kind in CARRIERS or kind == "$and" and cell["attributes"].get("src") in masked:
                carried |= found
    # Nets that can be z before they reach a pin, and registers that can hold one. Reading a pin gives a level.
    floating, held, size = {"z"}, set(), 0
    while size != len(floating) + len(held):
        size = len(floating) + len(held)
        held |= {q for q, found in stores.items() if any((floating | held) & set(data) for _, _, data in found)}
        floating |= {y for y, found in choices.items() if y not in pins and any((floating | held) & set(data) for data, _ in found)}
    loose = floating | held
    require(not (floating | held - pins) & carried, "a z goes through a shift, an index or a memory. Give the pin an enable, or "
            "put (* nowrshmsk *) before a register whose bits you select in an assignment")
    if not held and not any(floating & set(data) for found in choices.values() for data, _ in found):
        return None
    used = {b for found in choices.values() for data, _ in found for b in data} | {b for found in stores.values() for _, _, data in found for b in data}
    # The register and the pin are one net here, so there is no telling which of the two is read.
    require(not held & both & used, "a register that can hold a z drives an inout and is read again. Give the pin an enable instead")
    words = [c["connections"] for c in module["cells"].values() if c["type"] in CHOICES]
    widened = any(loose & set(c["connections"]["A"]) for c in module["cells"].values() if c["type"] == "$pos")
    if len(loose) == 1 and not widened and not shared & pins and all(
            "z" not in w["A"] + w.get("B", []) or "EN" in w and "z" not in w["A"]
            or len(w["S"]) == 1 and any(set(a) == {"z"} and "z" not in b for a, b in ((w["A"], w["B"]), (w["B"], w["A"])))
            for w in words):
        return None

    cells, fresh = module["cells"], last_net(module)
    # A register that shares its net with other drivers gets a net of its own first.
    for q in sorted(q for q in held if len(stores[q]) + (q in choices) > 1):
        require(q not in unclear, "registers with different start values drive one net")
        shared.add(q)
        for cell, i, data in stores.pop(q):
            fresh += 1
            cell["connections"]["Q"][i] = fresh
            stores[fresh] = [(cell, i, data)]
            starts[fresh] = starts.get(q, "x")
            held |= {fresh} if loose & set(data) else set()
            joint = cells[f"$j${fresh}"] = cell_of("$pos", A=fresh, Y=q)
            choices.setdefault(q, []).append(([fresh], []))
            drivers.setdefault(q, []).append((joint, 0))
        held.remove(q)
        floating.add(q)
    loose = floating | held
    for y in shared & (pins | floating):
        require(all(loose & set(data) for data, _ in choices[y]), "two drivers on one net")
    for net in module["netnames"].values():
        init = net.get("attributes", {}).get("init", "")
        for i, bit in enumerate(net["bits"][:len(init)]):
            if bit in held:
                init = init[:len(init) - 1 - i] + "x" + init[len(init) - i:]
        if init:
            net["attributes"]["init"] = init

    def add(kind, **wires):
        nonlocal fresh
        fresh += 1
        cells[f"$z${fresh}"] = cell_of(kind, **wires)
        return fresh

    def choose(a, b, select):
        if a == b or select in ("0", "1"):
            return b if select == "1" else a
        return add("$mux", A=a, B=b, S=select, Y=fresh + 1)

    known, active = {}, set()

    def resolve(bit):
        """(value, enable) of a net. The value is None where it never matters."""
        if bit == "z":
            return None, "0"
        if bit not in loose:
            return bit, "1"
        if bit not in known:
            require(bit not in active, "combinational tri-state loop")
            active.add(bit)
            try:
                known[bit] = twins(bit) if bit in held else merge(bit)
            finally:
                active.discard(bit)
        return known[bit]

    def combine(found, select):
        value, enable = found[0]
        for (v, e), s in zip(found[1:], select):
            value = v if value is None else value if v is None else choose(value, v, s)
            enable = choose(enable, e, s)
        return value, enable

    def merge(net):
        """All drivers of a net as one. At most one of them is on at a time."""
        found = [combine([resolve(b) for b in data], select) for data, select in choices[net]]
        value, enable = found[0]
        for v, e in found[1:]:
            value, enable = combine([(value, enable), (v, "1")], [e])
        return value, enable

    def twins(net):
        """One register for the value and one for the enable, with the clock and controls of the old one."""
        nonlocal fresh
        cell, i, _ = stores[net][0]
        pair = known[net] = fresh + 1, fresh + 2  # known first, because a register may hold itself
        fresh += 2
        start = starts.get(net, "x")
        inputs = {pin: resolve(cell["connections"][pin][i]) for pin in ("D", "AD") if pin in cell["connections"]}
        for k, q in enumerate(pair):
            # The enable of a level is 1, that of a z is 0.
            level = (lambda v: "x" if v == "z" else v) if k == 0 else (lambda v: {"z": "0", "0": "1", "1": "1"}.get(v, "x"))
            wires = {pin: list(bits) for pin, bits in cell["connections"].items()}
            wires.update({pin: ["x" if found[k] is None else found[k]] for pin, found in inputs.items()}, Q=[q])
            values = {name: level(cell["parameters"][name][-1 - i]) for name in RESETS if name in cell["parameters"]}
            name = f"$z${q}"
            cells[name] = dict(cell, connections=wires, parameters={**cell["parameters"], "WIDTH": ONE, **values})
            module["netnames"][f"$zq${q}"] = dict(hide_name=1, bits=[q], attributes={"init": level(start)} if start != "x" else {})
        return pair

    for net in sorted(((pins | loose & readers) & choices.keys()) | held):
        if net not in held and not any(loose & set(data) for data, _ in choices[net]):
            continue
        value, enable = resolve(net) if net in loose else merge(net)
        for cell, i in drivers.get(net, []) or [stores[net][0][:2]]:
            fresh += 1
            cell["connections"]["Q" if net in held else "Y"][i] = fresh  # the old driver, now without a reader
        if net in pins:
            add("$tribuf", A="0" if value is None else value, EN=enable, Y=net)
        elif net in readers:
            add("$pos", A="x" if value is None else value, Y=net)
    # An asynchronous load of a constant is a reset.
    for cell in cells.values():
        if cell["type"] in ("$aldff", "$aldffe") and set(cell["connections"]["AD"]) <= {"0", "1", "x", "z"}:
            wires, values = cell["connections"], cell["parameters"]
            cell["type"] = cell["type"].replace("ald", "ad")
            cell["parameters"] = {k.replace("ALOAD", "ARST"): v for k, v in values.items()} | {"ARST_VALUE": "".join(reversed(wires["AD"]))}
            cell["connections"] = {k.replace("ALOAD", "ARST"): v for k, v in wires.items() if k != "AD"}
            cell["port_directions"] = {k.replace("ALOAD", "ARST"): v for k, v in cell["port_directions"].items() if k != "AD"}
    # What is left of the z has no reader.
    for cell in cells.values():
        if cell["type"] in (*CHOICES, *STORES, "$pos"):
            for pin in ("A", "B", "D", "AD"):
                if pin in cell["connections"] and not (pin == "A" and cell["type"] == "$tribuf"):
                    cell["connections"][pin] = ["0" if b == "z" else b for b in cell["connections"][pin]]
            for name in RESETS:
                if name in cell["parameters"]:
                    cell["parameters"][name] = cell["parameters"][name].replace("z", "0")
    return module


def clean(module):
    """Drop the source markers that newer versions of Yosys leave for each flattened module."""
    module["cells"] = {name: cell for name, cell in module["cells"].items() if cell["type"] != "$scopeinfo"}
    return module


def cut(text):
    """Put an undriven net in place of every constant z, in RTLIL from before proc.

    Yosys gives a constant on a net priority over the other drivers of that net, takes a z for "keep the old value"
    in a latch, and copies it to readers of a pin. Start values and patterns stay as they are.
    """
    count, lines, wires = 0, [], []

    def split(match):
        nonlocal count
        parts = []
        for run in re.findall(r"z+|[^z]+", match[2]):
            if run[0] != "z":
                parts.append(f"{len(run)}'{run}")
                continue
            count += 1
            wires.append(f"  wire width {len(run)} $float${count}\n")
            parts.append(f"$float${count}")
        return match[1] + (parts[0] if len(parts) == 1 else "{ " + " ".join(parts) + " }")

    def swap(row):
        return re.sub(r"(\s)\d+'([01xzm-]*z[01xzm-]*)(?=\s)", split, row) if re.match(r"\s+(connect|assign) ", row) else row

    # An initial block is a process of its own. Its values must stay constants.
    for row in re.findall(r"^  process (?:.*\n)*?  end\n|.*\n", text, re.M):
        if row.startswith("module "):
            wires = []
            lines += [row, wires]
        elif row.startswith("  process "):
            lines += [row] if "\n    sync init\n" in row else map(swap, row.splitlines(keepends=True))
        else:
            lines.append(swap(row))
    return "".join(row if isinstance(row, str) else "".join(row) for row in lines) if count else None


def idle(module):
    """Nets whose only source was a constant z that cut() took away."""
    free = {b for name, net in module["netnames"].items() if "$float$" in name for b in net["bits"] if isinstance(b, int)}
    for cell in module["cells"].values():
        directions = cell.get("port_directions", {})
        # The pins of a primitive that is not known yet may drive.
        free -= {b for pin, bits in cell["connections"].items() if directions.get(pin) != "input" for b in bits}
    return free - {b for port in module["ports"].values() if port["direction"] == "input" for b in port["bits"]}


def restore(module):
    """Cells that read such a net read a z, unless it is a pin that something outside can drive."""
    free = idle(module) - {b for port in module["ports"].values() if port["direction"] == "inout" for b in port["bits"]}
    for cell in module["cells"].values():
        for pin, bits in cell["connections"].items():
            cell["connections"][pin] = ["z" if b in free else b for b in bits]


def release(module):
    """Ports whose only source is a constant z: an inout becomes an input, an output gets a buffer that stays off."""
    free, fresh = idle(module), last_net(module)
    # Inouts first. An output may repeat one.
    for port in sorted(module["ports"].values(), key=lambda port: port["direction"] != "inout"):
        if port["direction"] == "inout" and set(port["bits"]) <= free:
            port["direction"] = "input"
            free -= set(port["bits"])
        elif port["direction"] != "input":
            for bit in sorted(free & set(port["bits"])):
                fresh += 1
                free.remove(bit)
                module["cells"][f"$off${fresh}"] = cell_of("$tribuf", A="0", EN="0", Y=bit)


def separate(module):
    """An output that repeats an inout pin gets its own net. A Verilog copy would miss a level from outside."""
    shared = {b for p in module["ports"].values() if p["direction"] == "inout" for b in p["bits"] if isinstance(b, int)}
    fresh = last_net(module)
    for port in module["ports"].values():
        for i, bit in enumerate(port["bits"]):
            if port["direction"] == "output" and bit in shared:
                fresh += 1
                module["cells"][f"$echo${fresh}"] = cell_of("$pos", A=bit, Y=fresh)
                port["bits"][i] = fresh
    # The names of nets decide which one Yosys keeps. Those of the ports are enough here.
    for name, port in module["ports"].items():
        if name in module["netnames"]:
            module["netnames"][name]["bits"] = port["bits"]


def echo(module, gate=lambda bit, net: cell_of("$_AND_", A=bit, B=bit, Y=net)):
    """After mapping: an output that repeats an inout pin reads that pin, so it needs a gate and a net of its own."""
    ports = module["ports"].values()
    both = {b for p in ports if p["direction"] == "inout" for b in p["bits"]}
    fresh = last_net(module)
    for port in ports:
        for i, bit in enumerate(port["bits"] if port["direction"] == "output" else ()):
            if bit in both:
                fresh += 1
                module["cells"][f"$echo${fresh}"] = gate(bit, fresh)
                port["bits"][i] = fresh
    return module


def floats(folder, reads):
    """Whether a source can hold a z at all. Most cannot, and then nothing else here has to run."""
    lines = [line for line in reads if not re.search(r"\s-lib\s", line)]
    names = [re.search(r'(?:"([^"]+)"|(\S+))$', line) for line in lines]
    require(all(m is not None for m in names), "malformed read_verilog command")
    waiting = [Path(folder) / (m[1] or m[2]) for m in names]
    places = [Path(folder), *(Path(folder) / p.strip('"') for line in lines for p in re.findall(r'\s-I\s*("[^"]+"|\S+)', line))]
    seen, found = set(), False
    while waiting:
        path = waiting.pop()
        if path in seen:
            continue
        seen.add(path)
        text = path.read_text(encoding="utf-8", errors="replace")
        code = re.sub(
            r'"(?:\\.|[^"\\\n])*"|//[^\n]*|/\*.*?\*/',
            lambda m: m[0] if m[0].startswith('"') else " ",
            text,
            flags=re.S,
        )
        for name in re.findall(r'`include\s*"([^"]+)"', code):
            files = [place / name for place in (path.parent, *places) if (place / name).is_file()]
            waiting += files[:1]
            found |= not files  # Yosys may still find it, so take no chances
        code = re.sub(r'"(?:\\.|[^"\\\n])*"|\\\S+', " ", code)
        require(not re.search(r"\bnotif0\b", code), "Yosys turns the enable of notif0 around. Write bufif0 with an inverted input instead")
        found |= bool(FLOAT.search(code))
    return found


def holds(module):
    """Whether a netlist from before any optimization has a net that can float."""
    wires = [w for c in module["cells"].values() for w in c["connections"].values()] + [p["bits"] for p in module["ports"].values()]
    resets = [c["parameters"][name] for c in module["cells"].values() for name in RESETS if name in c.get("parameters", {})]
    return any("z" in w for w in wires + resets) or any(c["type"] in ("$tribuf", "$_TBUF_") for c in module["cells"].values())


def resolve(yosys, folder, reads, top, verilog=False, outputs=True, bidirectional=False, env=None):
    """Commands that read the design with one tri-state buffer per floating pin.

    `reads` are the read_verilog commands of the sources already in `folder`. They come back unchanged
    when nothing needs to change. With `verilog` the result is a Verilog file instead of JSON.
    Without `outputs` the device or its driver has no tri-state output, and a design that needs one is refused.
    With `bidirectional` its only tri-state pad is an inout, so an output that can float becomes one.
    """
    folder = Path(folder)
    require(bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", top)), f"invalid top module name: {top!r}")
    if not floats(folder, reads):
        return reads

    def run(*commands):
        # Yosys on Windows picks predictable temporary names. Builds that share TEMP can mix their logic.
        done = subprocess.run([yosys, "-Q", "-T", "-q", "-p", "; ".join(commands)], cwd=folder, capture_output=True,
                              text=True, errors="replace", timeout=300, stdin=subprocess.DEVNULL,
                              env=dict(env or os.environ, TEMP=str(folder), TMP=str(folder)))
        if done.returncode:
            text = done.stdout + done.stderr
            raise ValueError("synthesis failed: " + "\n".join(re.findall(r"^.*ERROR.*$", text, re.M) or [text[-500:]]))

    # Without -check: the driver reads the primitives of its family later and checks then.
    finish = ["proc -noopt", "flatten", "opt_expr -keepdc", "write_json floating.json"]
    run(*reads, f"hierarchy -top {top}", "write_rtlil source.il", *finish)
    source = (folder / "source.il").read_text(encoding="utf-8", errors="surrogateescape")
    version = re.match(r"# Generated by Yosys (\d+)\.(\d+)", source)
    # An old Yosys writes a word of only z as x, so there is nothing to cut.
    old = not version or tuple(map(int, version.groups())) < (0, 33)
    text = None if old else cut(source)
    if text:
        (folder / "cut.il").write_text(text, encoding="utf-8", errors="surrogateescape", newline="\n")
        run("read_rtlil cut.il", *finish)
    design = json.loads((folder / "floating.json").read_bytes())
    module = design["modules"][top]
    if old:
        unknown = r"\s\d+'[01-]*[xz][01xz-]*\s"
        require(not re.search(r"^  connect .*" + unknown, source, re.M),
                "this version of Yosys cannot tell x from z on a net. Use the z in a choice with an enable")
        require(not any("latch" in c["type"] for c in module["cells"].values()) or not re.search(r"^ .*(connect|assign) .*" + unknown, source, re.M),
                "this version of Yosys cannot keep a z next to a latch")
    # A z on a net that is a pin or has another driver. Yosys alone would let the z win.
    nets = {b for name, net in module["netnames"].items() if "$float$" in name for b in net["bits"]}
    turned = bool(nets - idle(module) or nets & {b for port in module["ports"].values() for b in port["bits"]})
    restore(module)
    for cell in module["cells"].values():
        for pin, bits in cell["connections"].items():
            require(cell.get("port_directions", {}).get(pin) != "output" or all(isinstance(b, int) for b in bits),
                    "a net has both a constant and another driver")
    changed = tristate(module)
    release(module)
    require(outputs or not holds(module), "tri-state outputs are not supported on this device")
    if bidirectional:
        pads = {b for c in module["cells"].values() for bits in c["connections"].values() for b in c["connections"].get("Y", [])
                if c["type"] == "$tribuf" or c["type"] in ("$mux", "$pmux") and "z" in bits}
        for port in module["ports"].values():
            if port["direction"] == "output" and pads & set(port["bits"]):
                port["direction"], changed = "inout", module
    if not changed and not turned:
        return reads
    separate(module)
    # Library modules in the source list are already elaborated here. Keep the black boxes that remain.
    design["modules"] = {name: m for name, m in design["modules"].items()
                         if name == top or int(str(m.get("attributes", {}).get("blackbox", "0")), 2)}
    (folder / "resolved.json").write_text(json.dumps(design))
    if not verilog:
        return ["read_json resolved.json"]
    # opt_clean keeps the start value of a register that has several names.
    run("read_json resolved.json", f"hierarchy -top {top}", "opt_clean", "write_verilog -noattr resolved.v")
    return ["read_verilog resolved.v"]
