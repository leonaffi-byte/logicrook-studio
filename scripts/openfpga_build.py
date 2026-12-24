#!/usr/bin/env python3
"""Route fixed-pin HDL to CoolRunner-II JEDEC or GreenPAK4 text using OpenFPGA."""
import argparse
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_cpld_timing
import open_tristate

LIB = Path(__file__).resolve().parents[1] / "lib"
PREFIX = Path.home() / ".local/share/logicrook/openfpga-r3"
PATCH = "7d65b819203d1797e7062c6333b19be89b5faa38417ee9f32d73bf53b552ddfd"
R2_PATCH = "50f780c839f6de4c8c5975f5c012fe54446f03c79a50a1340b8e29f4b99ba7da"
REV = ["f9ae535d0372c246075d1bb05a409adaed0135e7",
       "0689cda6447bd8ffd9c2e8903a155e4c78b1ce85e7c1eb7fd7bc31d34955710c"]
FUSES = dict(zip("32 32A 64 64A 128 256 384 512".split(),
                 (12274, 12278, 25808, 25812, 55341, 123249, 209357, 296403)))
GREEN = {"SLG46140V": 1024, "SLG46620V": 2048, "SLG46621V": 2048}
ID = r"[a-zA-Z_][a-zA-Z_0-9]*"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def parts():
    with (LIB / "coolrunner2.tsv").open() as f:
        for row in csv.DictReader(f, delimiter="\t"):
            for speed in row["speeds"].split(","):
                yield f"{row['model']}-{speed}-{row['package']}", dict(
                    x.split("=") for x in row["pins"].split(","))
    for part in GREEN:
        end = 14 if part == "SLG46140V" else 20
        skip = {8} if end == 14 else {11, 14} if part == "SLG46621V" else {11}
        yield part, {f"P{p}": f"P{p}" for p in range(2, end + 1) if p not in skip}


def constraints(text, package):
    loc = {}
    for i, line in enumerate(text.splitlines(), 1):
        line = line.partition("#")[0].strip()
        if not line:
            continue
        m = re.fullmatch(rf"set_io\s+({ID}(?:\[\d+\])?)\s+([A-Za-z0-9]+)", line)
        require(m, f"line {i}: expected set_io PORT PIN")
        port, pad = m[1], m[2].upper()
        require(pad in package, f"{pad} is not an available I/O")
        require(port not in loc and pad not in loc.values(), f"line {i}: duplicate pin or port")
        loc[port] = pad
    require(loc, "missing pin assignments")
    return loc


def buffer_inputs(cells):
    """Route pad to register D paths through the logic array.

    xc2par drops the clock and set/reset product terms of a register that uses the
    direct input path. It either crashes or writes an image with those terms stuck high.
    """
    pads = {bit for c in cells.values() if c["type"] in ("IBUF", "IOBUFE")
            for bit in c["connections"].get("O", [])}
    free = 1 + max(b for c in cells.values() for bits in c["connections"].values()
                   for b in bits if isinstance(b, int))
    for name, cell in list(cells.items()):
        if not re.match(r"(FD|LD|FT)", cell["type"]):
            continue
        pin = "T" if cell["type"].startswith("FT") else "D"
        if cell["connections"][pin][0] not in pads:
            continue
        chain = [("ANDTERM", dict(TRUE_INP=1, COMP_INP=0), "IN"), ("ORTERM", dict(WIDTH=1), "IN"),
                 ("MACROCELL_XOR", dict(INVERT_OUT=0), "IN_ORTERM")]
        for kind, params, port in chain:
            links = {port: cell["connections"][pin], "OUT": [free]}
            if kind == "ANDTERM":
                links["IN_B"] = []
            cells[f"{name}$input_{kind}"] = dict(
                hide_name=1, type=kind, attributes={}, connections=links,
                parameters={k: format(v, "032b") for k, v in params.items()},
                port_directions={k: "output" if k == "OUT" else "input" for k in links})
            cell["connections"][pin] = [free]
            free += 1


def bind(data, top, green, loc, package):
    mod = data["modules"][top]
    kinds = ({"input": ("GP_IBUF", "IN"), "output": ("GP_OBUF", "OUT"), "inout": ("GP_IOBUF", "IO")} if green
             else {"input": ("IBUF", "I"), "output": ("IOBUFE", "IO"), "inout": ("IOBUFE", "IO")})
    used, outputs = {}, set()
    cells = mod["cells"]
    for name, p in mod["ports"].items():
        direction = p["direction"]
        require(direction in kinds, "unsupported I/O direction")
        kind, pin = kinds[direction]
        bits = p["bits"]
        for n, bit in enumerate(bits):
            idx = (len(bits) - 1 - n if p.get("upto") else n) + p.get("offset", 0)
            port = name if len(bits) == 1 and "offset" not in p else f"{name}[{idx}]"
            require(port in loc, f"unconstrained port {port}")
            pad = loc[port]
            if direction != "input":
                require(not green or pad != "P2", "P2 is input only")
                require(package[pad] != "IPAD0", f"{pad} is input only")
                outputs.add(package[pad])
            matches = [k for k, c in cells.items() if c["type"] == kind
                       and c["connections"].get(pin) == [bit]]
            if green and direction == "output":
                matches.extend(k for k, c in cells.items() if c["type"] == "GP_IOBUF"
                               and c["connections"].get("IO") == [bit])
            require(len(matches) == 1 and matches[0] not in used and isinstance(bit, int),
                    f"no unique mapped I/O for {port}")
            key = matches[0]
            if direction == "inout":
                require(cells[key]["connections"].get("OE" if green else "E"), f"missing output enable on {port}")
            used[key] = pad
            attrs = cells[key].setdefault("attributes", {})
            require(not any(a.lower() == "loc" for a in attrs), "use only PCF pin constraints")
            # gp4par indexes the location list of a vector from the right.
            # xc2par represents IPAD0 as a virtual input-only site after the two real FBs.
            site = "FB3_1" if package[pad] == "IPAD0" else package[pad]
            attrs["LOC"] = " ".join([site] * (n + 1)) if green else site
    require(len(used) == len(loc) and outputs, "extra pin constraints or no outputs")
    for k, c in cells.items():
        # xc2par requires INIT on every storage element. Yosys omits it on
        # uninitialized registers and defines the default on the cell module.
        if not green:
            defaults = data["modules"].get(c["type"], {}).get("parameter_default_values", {})
            if "INIT" in defaults:
                c.setdefault("parameters", {}).setdefault("INIT", defaults["INIT"])
        if c["type"] in ("IBUF", "IOBUFE", "GP_IBUF", "GP_OBUF", "GP_IOBUF"):
            require(k in used, "unassigned internal pad cell")
    if not green:
        buffer_inputs(cells)
    if green:
        for m in data["modules"].values():
            # Metadata that the old JSON reader does not support.
            m.pop("parameter_default_values", None)
            # Binding above has already translated declared HDL indices into
            # individual pad cells. gp4par expects zero-based LSB-first arrays.
            for group in ("ports", "netnames"):
                for item in m.get(group, {}).values():
                    item.pop("upto", None)
                    item.pop("offset", None)
                    if group == "netnames":
                        item["attributes"] = {}
    return used, outputs


def check_jed(part, raw, decoded, outputs, inputs, tristate=frozenset()):
    model, grade, pkg = part.split("-")
    n = FUSES[model[4:]]
    require(f"\x02QF{n}*\nN DEVICE {part}*\n".encode() in raw and raw.endswith(b"\x030000\n"),
            "JEDEC target, size or trailer mismatch")
    if model.startswith("XA"):
        require(f"target model: {model}" in decoded.splitlines(), "JEDEC target model mismatch")
    for k, val in [("type", "XC" + model[2:]), ("speed grade", grade), ("package", pkg)]:
        require(f"device {k}: {val}" in decoded.splitlines(), f"JEDEC {k} mismatch")
    active, receivers = set(), set()
    for site, section in re.findall(r"I/O configuration for (FB\d+_\d+)\n(.*?)(?:\n\n|\Z)",
                                    decoded, re.S):
        mode = section.splitlines()[0]
        if site in tristate:
            require(mode in ("output mode: PTB-controlled tri-state", "output mode: CTE-controlled tri-state"),
                    f"unsupported or missing output enable at {site}")
        else:
            require(mode in ("output mode: disabled", "output mode: push-pull"),
                    f"unsupported output mode at {site}")
        if mode.endswith("push-pull") or site in tristate:
            active.add(site)
        if "ZIA driven from: input pad" in section:
            receivers.add(site)
    if re.search(r"(?m)^\s*\d+: dedicated input$", decoded):
        receivers.add("IPAD0")
    require(active == outputs and inputs <= receivers, "JEDEC I/O readback mismatch")


def check_green(part, raw, log, used):
    require(re.search(r"Target device:\s+" + part + r"\b", log) and
            "Writing final bitstream" in log, "missing GreenPAK completion report")
    placed = re.findall(r"\|\s*(\S+)\s*\|\s*(P\d+)\s*\|", log)
    require(len(placed) == len(used) and dict(placed) == used, "GreenPAK pin placement mismatch")
    rows = raw.decode("ascii").splitlines()
    require(len(rows) == GREEN[part] + 1 and rows[0].split() == ["index", "value", "comment"],
            "wrong GreenPAK image length or header")
    for i, row in enumerate(rows[1:]):
        require(re.fullmatch(rf"{i}\s+[01]\s+//.*", row), f"invalid GreenPAK bit {i}")


def timing(part, raw, loc, driven, toolchain, target=None):
    """Static timing of a CoolRunner-II image, from the decoder that also proves its logic."""
    spec = importlib.util.spec_from_file_location("openfpga_decoder", toolchain / "openfpga_verify.py")
    decoder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(decoder)
    model, speed, _ = part.split("-")
    delays, info, note = open_cpld_timing.grade(model, speed)
    chip = decoder.CoolRunner((toolchain / "coolrunner2.txt").read_text(), part, raw)
    ports = {chip.pads[pin]: port for port, pin in loc.items()}
    cells = open_cpld_timing.coolrunner2(chip, ports, {chip.pads[pin] for pin in driven}, delays)
    return open_cpld_timing.analyse(cells, info, note, ["the slower of 2.5 V and 3.3 V pads"], target)


def build(part, top, sources, pcf, out, toolchain=PREFIX, mhz=None):
    part = part.upper()
    package = dict(parts()).get(part)
    require(package, "unsupported part (include grade and package for CoolRunner-II)")
    require(re.fullmatch(ID, top) and sources, "invalid top or empty source list")
    loc = constraints(pcf.read_text(encoding="utf-8-sig"), package)
    revision = (toolchain / "revision").read_text().splitlines()
    require(revision in (REV, REV + [R2_PATCH], REV + [PATCH]), "run scripts/setup_openfpga.py for the pinned tools")
    if (part.startswith("XA") or "-CV" in part or "-DI" in part
            or any(package[p] == "IPAD0" for p in loc.values())):
        require(revision == REV + [PATCH], "run setup_openfpga.py for the expanded target list")
    if revision != REV:
        require((toolchain / "openfpga_verify.py").is_file(), "missing OpenFPGA decoder")
        require(hashlib.sha256((toolchain / "coolrunner2.txt").read_bytes()).hexdigest() == REV[1],
                "wrong Project Combine database")
    green = part in GREEN
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="openfpga-") as tmp:
        work = Path(tmp)

        def run(tool, *args, capture=False):
            with (out / (tool + ".log")).open("wb") as log:
                r = subprocess.run([(toolchain / tool).resolve(strict=True), *args], cwd=work,
                                   stdout=subprocess.PIPE if capture else log, stderr=log, timeout=300)
            if r.returncode:
                tail = (out / (tool + ".log")).read_bytes()[-700:].decode(errors="replace")
                raise ValueError(f"{tool} failed ({r.returncode})\n{tail}")
            return r.stdout

        commands = []
        for i, src in enumerate(sources):
            ext = src.suffix.lower()
            require(ext in (".v", ".sv"), "expected standalone Verilog/SystemVerilog")
            name = f"src{i}{ext}"
            (work / name).write_bytes(src.read_bytes())
            commands.append("read_verilog " + ("-sv " if ext == ".sv" else "") + name)
        staged = [c.split()[-1] for c in commands]
        # In Verilog, because the proof reads the same file.
        resolved = open_tristate.resolve((toolchain / "yosys").resolve(strict=True), work, commands, top, verilog=True)
        if resolved != commands:
            commands, staged = resolved, ["resolved.v"]
        if green:
            synth = f"synth_greenpak4 -part {part} -top {top} -run "
            if part == "SLG46140V":
                # The router models no counters or shift registers on this part, and
                # synth_greenpak4 assumes more LUTs than it has. Map to what exists.
                commands += [synth + "begin:fine", "opt -fast -mux_undef -undriven -fine", "memory_map",
                             "opt -undriven -fine", "techmap -map +/techmap.v -map +/greenpak4/cells_latch.v",
                             "dfflibmap -prepare -liberty +/greenpak4/gp_dff.lib", "opt -fast -noclkinv -noff",
                             "nlutmap -assert -luts 0,4,4,1", "clean"]
            else:
                commands += [synth + "begin:map_cells", "shregmap -tech greenpak4"]
            # Leave out greenpak4_dffinv. It moves an inverter from D into the flip-flop
            # without inverting the set/reset value.
            commands += ["dfflibmap -liberty +/greenpak4/gp_dff.lib",
                         *(f"dffinit -ff GP_DFF{x} Q INIT" for x in ("", "R", "S", "SR")),
                         "iopadmap -bits -inpad GP_IBUF OUT:IN -outpad GP_OBUF IN:OUT "
                         "-toutpad GP_OBUFT OE:IN:OUT -tinoutpad GP_IOBUF OE:OUT:IN:IO",
                         "techmap -map +/greenpak4/cells_map.v", "clean",
                         synth + "check: -json map.json"]
        else:
            commands.append(f"synth_coolrunner2 -top {top} -json map.json")
        run("yosys", "-Q", "-T", "-p", "; ".join(commands))
        data = json.loads((work / "map.json").read_bytes())
        used, outputs = bind(data, top, green, loc, package)
        cells = data["modules"][top]["cells"]
        tristate = {pad for key, pad in used.items() if cells[key]["type"] == "GP_IOBUF"
                    or (cells[key]["type"] == "IOBUFE" and cells[key]["connections"].get("E"))}
        require(not tristate or revision == REV + [PATCH], "tri-state I/O requires OpenFPGA r3")
        if green and tristate:
            # GreenPAK type-B IOBs have a static direction bit, no enable net.
            fixed = {"P6", "P10", "P11"} if part == "SLG46140V" else {"P4", "P6", "P8", "P12", "P15", "P17", "P20"}
            require(not tristate & fixed, f"no programmable output enable on {sorted(tristate & fixed)}")
        (work / "fixed.json").write_text(json.dumps(data))
        if green:
            run("gp4par", "--debug", "--stdout-only", "-p", part, "-o", "logic.txt", "fixed.json")
            raw = (work / "logic.txt").read_bytes()
            check_green(part, raw, (out / "gp4par.log").read_text(errors="replace"), used)
            filename = "design.txt"
        else:
            run("xc2par", "-vv", "-p", part.lower(), "fixed.json", "logic.jed")
            raw = (work / "logic.jed").read_bytes()
            require(run("xc2jedroundtrip", "logic.jed", capture=True) == raw,
                    "JEDEC round-trip mismatch")
            dump = run("xc2jeddump", "logic.jed", capture=True)
            (out / "readback.txt").write_bytes(dump)
            check_jed(part, raw, dump.decode(), outputs, {package[v] for v in loc.values()} - outputs,
                      {package[p] for p in tristate})
            filename = "design.jed"
        # Prefixes made by older setup scripts have no verifier.
        equivalence = "unproved: rebuild the tool prefix"
        if (toolchain / "openfpga_verify.py").exists():
            driven = [pad for key, pad in used.items() if cells[key]["type"] in ("GP_OBUF", "GP_IOBUF", "IOBUFE")]
            (work / "pins.json").write_text(json.dumps(dict(loc=loc, outputs=driven, tristate=sorted(tristate))))
            (work / filename).write_bytes(raw)
            args = ["--part", part, "--image", filename, "--pins", "pins.json", "--top", top,
                    "--yosys", str((toolchain / "yosys").resolve())]
            for name in staged:
                args += ["--source", name]
            if not green:
                args += ["--database", str((toolchain / "coolrunner2.txt").resolve())]
            equivalence = run("openfpga_verify.py", *args, capture=True).decode().strip()
        require(not tristate or equivalence == "proved", f"tri-state logic requires a full proof: {equivalence}")
        speed = analysis = None
        if not green and (toolchain / "coolrunner2.txt").exists():
            driven = [pad for key, pad in used.items() if cells[key]["type"] == "IOBUFE"]
            speed, analysis = timing(part, raw, loc, driven, toolchain, mhz)
        require(mhz is None or analysis, "a frequency target needs a CoolRunner-II part and the current tool prefix")
        report = dict(part=part, pins=loc, image=filename, bytes=len(raw), tristate_pins=sorted(tristate),
                      sha256=hashlib.sha256(raw).hexdigest(), status="unverified", equivalence=equivalence)
        if analysis:
            report["timing"] = analysis
        if speed is not None:
            report["estimated_mhz"] = speed
        (out / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
        with (out / filename).open("xb") as f:
            f.write(raw)
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, default=PREFIX)
    parser.add_argument("--device", required=True)
    parser.add_argument("--top", required=True)
    parser.add_argument("--source", action="append", type=Path, required=True)
    parser.add_argument("--pcf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mhz", type=open_cpld_timing.target_mhz,
                        help="refuse to write a CoolRunner-II image that is estimated to be slower")
    args = parser.parse_args()
    try:
        print(json.dumps(build(args.device, args.top, args.source, args.pcf, args.out, args.toolchain, args.mhz)))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as ex:
        sys.exit(f"OpenFPGA: {ex}")


if __name__ == "__main__":
    main()
