#!/usr/bin/env python3
"""Build an unverified XC7VX485T or XQ7VX485T image with the pinned openXC7 die database."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_tristate

PART = "xc7vx485tffg1761-2"
NAME = r"[a-zA-Z_]\w*"
LIB = Path(__file__).resolve().parents[1] / "lib"
CLOCK_NOTE = "Use one or two independent right-bank MRCC or SRCC LVDS IBUFDS inputs with IBUF_LOW_PWR and DIFF_TERM both FALSE"
# Y coordinates relative to each bank and to its horizontal clock row.
# Indexed by CCIO, in the order L12P, L11P, L14P, L13P.
CLOCK_SITES = (26, 28, 22, 24)
CLOCK_TILES = (1, 3, -4, -2)


def table(filename, digest):
    # Normalize Git's optional Windows newline conversion before verifying.
    content = (LIB / filename).read_text(encoding="ascii")
    if hashlib.sha256(content.encode("ascii")).hexdigest() != digest:
        raise ValueError(f"Unexpected Virtex-7 catalog {filename}")
    return csv.DictReader(content.splitlines(), delimiter="\t")


def target(device):
    catalog = table("open_xc7.tsv", "d87b42855e437da7d32a9fa77d9367464d47ff5b78875581e6803a061838bf95")
    for row in catalog:
        if row["part"] == device.upper():
            body, speed = row["part"].split("-")
            return body.lower() + "-" + speed, body[len(row["device"]):]
    raise ValueError(f"Unknown VX485T package or grade {device}")


def package_sites(package):
    rows = table("open_xc7_pins.tsv", "0c29c56792b50e4010f7cce250ed338d5af56249c78e11693f9d760874484d26")
    return {row["pin"]: row["site"] for row in rows if row["package"] == package}


def clock_location(sites):
    """Find the region and CCIO for a right-bank MRCC or SRCC pair."""
    match = re.fullmatch(r"IOB_X1Y(\d+)", sites[0])
    if match:
        y = int(match[1])
        region, index = divmod(y, 50)
        if region < 7 and index in CLOCK_SITES and sites[1] == f"IOB_X1Y{y-1}":
            return 26 + 52 * region, CLOCK_SITES.index(index)
    raise ValueError(CLOCK_NOTE)


def clock_path(location, buffer):
    """The right-hand IOI bypass is always on (see the pinned database FIXES.md)."""
    hrow, ccio = location
    y = hrow + CLOCK_TILES[ccio]
    top = hrow >= 234
    side = "TOP" if top else "BOT"
    buf = f"CLK_BUFG_{side}_R_X192Y{209 if top else 204}"
    gclk = buffer + (16 if top else 0)
    mux = 2 * buffer
    features = {
        f"RIOB18_X312Y{y}.IOB_Y0.IBUFDS_BANK_GLUE",
        f"RIOB18_X312Y{y}.IOB_Y0.LVDS_SSTL12_SSTL135_SSTL15.IN_DIFF",
        f"RIOI_X311Y{y}.RIOI_I2GCLK_TOP0.IOI_ILOGIC0_O",
        f"HCLK_CMT_L_X305Y{hrow}.HCLK_CMT_CK_IN0.HCLK_CMT_CCIO{ccio}",
        f"{buf}.CLK_BUFG_BUFGCTRL{buffer}_I0.CLK_BUFG_{side}_R_CK_MUXED{mux}",
        f"{buf}.CLK_BUFG_CK_GCLK{gclk}.CLK_BUFG_BUFGCTRL{buffer}_O",
        *(f"{buf}.BUFGCTRL.BUFGCTRL_X0Y{buffer}.{feature}" for feature in ("IN_USE", "ZINV_CE0", "ZINV_S0")),
    }
    for row in range(hrow, 233 if top else 183, -52 if top else 52):
        source = "CLK_HROW_CK_IN_R0" if row == hrow else f"CLK_HROW_{side}_R_CK_BUFG_CASCIN{mux}"
        features.add(f"CLK_HROW_{side}_R_X192Y{row}.CLK_HROW_{side}_R_CK_BUFG_CASCO{mux}.{source}")
    return features, f"RIOI_X311Y{y}.ILOGIC_Y0.ZINV_D", f"GCLK{gclk}"


# Original VC707 E19/E18 reference path.
CLOCK_FEATURES, CLOCK_PASS, _ = clock_path((286, 0), 0)


def independent_cones(cells, registers, clock_bits):
    """Reject register transfers across domains, including enable and reset paths."""
    drivers = {}
    for cell in cells:
        kind = cell["type"]
        if not re.fullmatch(r"FD(?:RE|SE|CE|PE)(?:_1)?|IBUFDS|IBUF|OBUF|BUFG|LUT[1-6]|INV|MUXF[78]", kind):
            raise ValueError(f"Dual-clock design contains unsupported cell {kind}")
        inputs = []
        outputs = []
        for port, bits in cell["connections"].items():
            if cell["port_directions"][port] == "output":
                outputs.extend(bits)
            elif not (kind.startswith("FD") and port == "C"):
                inputs.extend(bits)
                if clock_bits.intersection(bits) and kind != "BUFG":
                    raise ValueError("Do not use a clock as data")
        for bit in outputs:
            drivers[bit] = (cell, inputs)
    for ff in registers:
        pins = ff["connections"]
        stack = [b for p, bits in pins.items() if p not in ("C", "Q") for b in bits]
        seen = set()
        while stack:
            bit = stack.pop()
            if bit in seen or bit not in drivers:
                continue
            seen.add(bit)
            src, inputs = drivers[bit]
            if src["type"].startswith("FD"):
                if src["connections"]["C"] != pins["C"]:
                    raise ValueError("Cross-domain register paths are unsupported")
            else:
                stack.extend(inputs)


def clock_pair(module):
    """Require the supported IBUFDS -> BUFG -> flip-flop clock topology."""
    cells = list(module["cells"].values())
    inputs = [c for c in cells if c["type"] == "IBUFDS"]
    buffers = [c for c in cells if c["type"] == "BUFG"]
    registers = [c for c in cells if c["type"].startswith("FD")]
    if not inputs and not buffers and not registers:
        return ()
    if not 1 <= len(inputs) <= 2 or len(buffers) != len(inputs) or not registers:
        raise ValueError(CLOCK_NOTE)
    ports = {tuple(p["bits"]): name for name, p in module["ports"].items()
             if p["direction"] == "input" and len(p["bits"]) == 1 and not p.get("offset")}
    names = []
    clocks = set()
    raw = set()
    for cell in inputs:
        if any(cell["parameters"].get(key) != value for key, value in (
                ("IOSTANDARD", "LVDS"), ("IBUF_LOW_PWR", "FALSE"), ("DIFF_TERM", "FALSE"))):
            raise ValueError(CLOCK_NOTE)
        pad = cell["connections"]
        matches = [c["connections"] for c in buffers if pad.get("O") == c["connections"].get("I")]
        if len(matches) != 1 or len(matches[0].get("O", [])) != 1:
            raise ValueError(CLOCK_NOTE)
        clocks.add(tuple(matches[0]["O"]))
        raw.update(pad["O"])
        names.extend(ports.get(tuple(pad.get(pin, []))) for pin in ("I", "IB"))
    if not all(names) or len(set(names)) != len(names):
        raise ValueError("Connect every IBUFDS pin to a distinct top-level scalar input")
    if len(clocks) != len(inputs) or {tuple(ff["connections"].get("C", [])) for ff in registers} != clocks:
        raise ValueError("Connect each BUFG to a separate set of registers")
    if len(inputs) == 2:
        independent_cones(cells, registers, raw | {c[0] for c in clocks})
    return tuple(names)


def routed_clock(features, sites):
    location = clock_location(sites)
    paths = []
    for buffer in range(16):
        required, bypass, gclk = clock_path(location, buffer)
        if required.issubset(features) and any(
                re.fullmatch(r"CLK_HROW_(?:TOP|BOT)_R_X192Y\d+\.CLK_HROW_CK_MUX_OUT_[LR]\d+\.CLK_HROW_R_CK_" + gclk, f)
                for f in features):
            paths.append((bypass, gclk))
    if len(paths) != 1:
        raise ValueError("Expected exactly one complete dedicated global clock path")
    return paths[0]


def check_clock(features, log, sites=("IOB_X1Y276", "IOB_X1Y275"), count=1):
    if "failed to find a route using dedicated resources" in log:
        raise ValueError("Router could not bind the dedicated clock path")
    bypass, gclk = routed_clock(features, sites)
    # The log also has a pre-route estimate. Use only the final report.
    routed = log.partition("Info: Routing complete.")[2]
    reports = re.findall(r"Max frequency for clock '(.+?)': ([0-9.]+) MHz \((PASS|FAIL) at", routed)
    if len({name for name, _, _ in reports}) != count or any(state != "PASS" for _, _, state in reports):
        raise ValueError("Missing or failed post-route timing check")
    estimate = min(float(mhz) for _, mhz, _ in reports)
    return estimate, bypass, gclk


def expand_xdc(text, pair, mhz=None):
    """Expand the supported Vivado dictionary syntax without evaluating Tcl."""
    periods = {}
    labels = set()
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # Only support an optional comment after a command terminator.
        line = re.sub(r"\s*;\s*(?:#.*)?$", "", line)
        if line.startswith("create_clock"):
            clock = re.fullmatch(r"create_clock\s+(.*?)\s+\[get_ports\s+(\{?\w+\}?)\]", line)
            port = clock[2].strip("{}") if clock else None
            if (port not in pair[::2] or port in periods or clock[2] not in (port, "{" + port + "}")):
                raise ValueError("Give one create_clock per positive IBUFDS input")
            fields = clock[1].split()
            opts = dict(zip(fields[::2], fields[1::2]))
            if (len(fields) != 2 * len(opts) or set(opts) - {"-name", "-period"}
                    or not re.fullmatch(NAME, opts.get("-name", port), re.ASCII)
                    or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", opts.get("-period", ""))):
                raise ValueError("Use create_clock -period NS with an optional plain -name")
            label = opts.get("-name", port)
            if label in labels:
                raise ValueError("Duplicate clock name")
            labels.add(label)
            period = periods[port] = float(opts["-period"])
            if not 1 <= period <= 1000000:
                raise ValueError("Use a clock period from 1 to 1000000 ns")
            continue
        props = re.fullmatch(r"set_property\s+-dict\s+\{([^{}]*)\}\s+(\[get_ports\s+.+\])", line)
        if props:
            fields = props[1].split()
            if not fields or len(fields) % 2:
                raise ValueError("A property dictionary must contain key/value pairs")
            for key, value in zip(fields[::2], fields[1::2]):
                if key not in ("PACKAGE_PIN", "IOSTANDARD") or not re.fullmatch(r"\w+", value, re.ASCII):
                    raise ValueError(f"Unsupported XDC property {key} {value}")
                lines.append(f"set_property {key} {value} {props[2]}")
        else:
            lines.append(line)
    # An explicit CLI target may strengthen a constraint but never weaken it.
    if periods and set(periods) != set(pair[::2]):
        raise ValueError("Constrain both clocks or give one shared --mhz target")
    # nextpnr applies one target. Every domain must meet the tightest requested period.
    frequency = max(mhz or 0, 1000 / min(periods.values())) if periods else (mhz or 20)
    return "\n".join(lines), frequency, periods if len(periods) > 1 else next(iter(periods.values()), None)


def pins(xdc, package, ports, pair=(), bonds=None, translated=None):
    balls = {}
    with package.open(newline="", encoding="ascii") as stream:
        for row in csv.DictReader(stream):
            if row["site"].startswith("IOB_") and row["pin_function"].startswith("IO_"):
                balls[row["pin"]] = row["site"]
    reference = {site: ball for ball, site in balls.items()}
    if bonds is not None:
        balls = bonds
    values = {"PACKAGE_PIN": {}, "IOSTANDARD": {}}
    for line in xdc.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"set_property\s+(PACKAGE_PIN|IOSTANDARD)\s+(\w+)\s+"
                             r"\[get_ports\s+(\{?\w+(?:\[\d+\])?\}?)\]", line)
        if not match:
            raise ValueError(f"Unsupported XDC line {line}")
        key, value, name = match.groups()
        if name.startswith("{") != name.endswith("}"):
            raise ValueError("Check XDC port braces")
        name = name.strip("{}")
        if name in values[key]:
            raise ValueError(f"Duplicate {key} for {name}")
        values[key][name] = value
    names = set()
    for port, info in ports.items():
        if info["direction"] not in {"input", "output"} or not re.fullmatch(NAME, port, re.ASCII):
            raise ValueError(f"Unsupported port {port}")
        width, offset = len(info["bits"]), info.get("offset", 0)
        if width == 1 and not offset:
            names.add(port)
        else:
            names.update(f"{port}[{offset+i}]" for i in range(width))
    if not names or any(set(mapping) != names for mapping in values.values()):
        raise ValueError("Give a PACKAGE_PIN and an IOSTANDARD for every port bit")
    used = list(values["PACKAGE_PIN"].values())
    if len(used) != len(set(used)) or not set(used) <= balls.keys():
        raise ValueError("Unknown or duplicate package ball")
    sites = {name: balls[ball] for name, ball in values["PACKAGE_PIN"].items()}
    for index in range(0, len(pair), 2):
        clock_location(tuple(sites[name] for name in pair[index:index + 2]))
    for name in names:
        required = "LVDS" if name in pair else "LVCMOS18"
        if values["IOSTANDARD"][name] != required:
            raise ValueError(f"{name} requires {required}")
    if translated is not None:
        for name, site in sites.items():
            if site not in reference:
                raise ValueError(f"Missing reference bond for {site}")
            port = "{" + name + "}" if "[" in name else name
            translated.append(f"set_property PACKAGE_PIN {reference[site]} [get_ports {port}]")
            translated.append(f"set_property IOSTANDARD {values['IOSTANDARD'][name]} [get_ports {port}]")
    return sites


def validate_header(image, requested):
    """Check the exact part TLV, declared payload, bus sync and die IDCODE write."""
    with image.open("rb") as stream:
        if stream.read(13) != bytes.fromhex("00090ff00ff00ff00ff0000001"):
            raise ValueError("Invalid Xilinx image header")
        for key in (b"a", b"b", b"c", b"d"):
            if stream.read(1) != key:
                raise ValueError("Malformed Xilinx header field")
            length = int.from_bytes(stream.read(2), "big")
            data = stream.read(length)
            if len(data) != length or not data.endswith(b"\0"):
                raise ValueError("Truncated Xilinx header field")
            if key == b"b" and data != requested.encode("ascii") + b"\0":
                raise ValueError("Wrong Virtex-7 image target")
        if stream.read(1) != b"e":
            raise ValueError("Missing Xilinx configuration payload")
        size = int.from_bytes(stream.read(4), "big")
        if size != 20273436 or stream.tell() + size != image.stat().st_size:
            raise ValueError("Wrong or truncated Virtex-7 payload")
        preamble = stream.read(256)
        if preamble[48:52] != bytes.fromhex("aa995566") or preamble[124:132] != bytes.fromhex("3001800103687093"):
            raise ValueError("Wrong Virtex-7 sync or IDCODE")


def compare(frames, readback):
    expected = {}
    with frames.open(encoding="ascii") as stream:
        for row in stream:
            address, raw = row.split(maxsplit=1)
            words = raw.strip().split(",")
            if len(words) != 101:
                raise ValueError("Invalid configuration word count")
            for index, word in enumerate(words):
                if word != "0x00000000" and int(word, 16):
                    expected[int(address, 16), index] = int(word, 16)
    count = 0
    with readback.open(encoding="ascii") as stream:
        for row in stream:
            if not row.startswith("bit_"):
                continue
            _, frame, index, bit = row.strip().split("_")
            key = int(frame, 16), int(index)
            mask = 1 << int(bit)
            if not expected.get(key, 0) & mask:
                raise ValueError(f"Unexpected configuration bit {row.strip()}")
            expected[key] ^= mask
            count += 1
    if not count or any(expected.values()):
        raise ValueError("Image is missing configuration bits")
    return count


def wsl(directory):
    return ["wsl.exe", "--distribution", os.getenv("FPGAFLOW_WSL_DISTRO", "Ubuntu-24.04"),
            "--cd", str(directory), "--exec"]


def execute(args, work, log, env=None, stdout=None):
    with log.open("ab") as file:
        result = subprocess.run(args, cwd=work, stdout=stdout or file, stderr=file,
                                stdin=subprocess.DEVNULL, env=env, timeout=900)
    if result.returncode:
        if "--freq" in args:
            failures = re.findall(r"^ERROR: (Max frequency for clock .+?\(FAIL at .+)$",
                                  log.read_text(errors="replace"), re.M)
            if failures:
                raise ValueError(f"Clock timing failed. {failures[-1]}. See {log}")
        raise ValueError(f"{args[0]} exited with {result.returncode}. See {log}")


def build(args):
    requested, package = target(args.device)
    if not re.fullmatch(NAME, args.top, re.ASCII) or (args.mhz is not None and not 0 < args.mhz <= 1000):
        raise ValueError("Expected a plain top name and a positive frequency up to 1000 MHz")
    if not args.toolchain:
        raise ValueError("Install scripts/open_xc7_setup.py and set FPGAFLOW_OPEN_V7 or --toolchain")
    root = Path(args.toolchain).resolve()
    db = root / "db/virtex7"
    part = db / PART
    yaml = part / "part.yaml"
    chip = root / "v7.bin"
    if not (root / "nextpnr-v7").is_file() or not chip.is_file():
        raise ValueError("Install the pinned Virtex-7 kit with scripts/open_xc7_setup.py")
    for path, expected in [
        (chip, "8bc1597199ed86ef3af922d1938478c9537a0a49a5853222abb65beaa2a7f908"),
        (yaml, "8e6ce76d08b3b62bdaeb876c3162f37ccaab44a761b43645d1865116bc06b95d"),
        (part / "package_pins.csv", "231cdd26627298bf7958aa7beec29c616004c8b859cd3a019c6c3c67515f74db"),
    ]:
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError(f"Unexpected Virtex-7 database file {path}")
    yosys = shutil.which(args.yosys)
    if not yosys:
        raise ValueError("Supply Yosys with --yosys")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    log = out / "build.log"
    suffix = ".exe" if os.name == "nt" else ""
    # WSL may briefly hold a handle on the working directory after exit.
    # Cleanup must not replace the router's diagnostic with WinError 32.
    with tempfile.TemporaryDirectory(prefix="lr-v7-", ignore_cleanup_errors=os.name == "nt") as tmp:
        work = Path(tmp)
        commands = []
        for i, path in enumerate(args.source):
            ext = path.suffix.lower()
            if ext not in (".v", ".sv"):
                raise ValueError("Use standalone .v or .sv sources")
            staged = f"input{i}{ext}"
            shutil.copyfile(path, work / staged)
            commands.append(("read_verilog -sv " if ext == ".sv" else "read_verilog ") + staged)
        # The carry-chain placer can leave LUT inputs unreachable on this die.
        commands = open_tristate.resolve(Path(yosys).resolve(), work, commands, args.top)
        commands += [f"synth_xilinx -family xc7 -nocarry -top {args.top} -flatten -json synth.json", "check -assert"]
        # Keep simultaneous ABC invocations in disjoint temporary directories.
        synth_env = dict(os.environ, TEMP=tmp, TMP=tmp, TMPDIR=tmp)
        execute([Path(yosys).resolve(), "-Q", "-T", "-p", "; ".join(commands)], work, log, env=synth_env)
        module = json.loads((work / "synth.json").read_bytes())["modules"][args.top]
        pair = clock_pair(module)
        xdc = args.xdc.read_text(encoding="utf-8-sig")
        router_xdc = []
        normalized, mhz, period = expand_xdc(xdc, pair, args.mhz)
        sites = pins(normalized, part / "package_pins.csv", module["ports"], pair, package_sites(package), router_xdc)
        (out / "pins.xdc").write_bytes(xdc.encode("ascii"))
        (work / "router.xdc").write_bytes(("\n".join(router_xdc) + "\n").encode("ascii"))
        # The BUFGCTRL constants are realized by the buffer configuration bits.
        # The matching X-Ray router can omit their redundant fabric routes.
        router = ["/usr/bin/timeout", "180"]
        if pair:
            router += ["/usr/bin/env", "NEXTPNR_BUFG_CONST_DISCONNECT=1"]
        if os.name == "nt":
            prefix = subprocess.check_output([*wsl(root), "/bin/pwd"], text=True).strip()
            router = [*wsl(work), *router, prefix + "/nextpnr-v7", "--chipdb", prefix + "/v7.bin"]
        else:
            router += [root / "nextpnr-v7", "--chipdb", chip]
        if pair:
            router += ["--router", "router1"]
        execute([*router, "--json", "synth.json", "--freq", str(mhz), "--seed", "1",
                 "--xdc", "router.xdc", "--fasm", "design.fasm", "--write", "placed.json"], work, log)
        text = log.read_text(errors="replace")
        for name, site in sites.items():
            if f"Constraining '{name}' to site '{site}'" not in text:
                raise ValueError(f"Router did not confirm placement of {name} at {site}")
        done = "Info: Routing complete." if pair else "0 errors"
        if done not in text or "Running post-routing legalisation" not in text or "ERROR:" in text:
            raise ValueError("Router did not complete")
        clock = {}
        if pair:
            fasm = work / "design.fasm"
            lines = fasm.read_text(encoding="ascii").splitlines()
            paths = []
            for index in range(0, len(pair), 2):
                ports = pair[index:index + 2]
                clock_sites = tuple(sites[name] for name in ports)
                estimate, bypass, gclk = check_clock(set(lines), text, clock_sites, len(pair) // 2)
                if estimate + 0.005 < mhz:
                    raise ValueError("Post-route frequency is below the required clock target")
                if lines.count(bypass) != 1:
                    raise ValueError("Expected exactly one pass-through per right-bank clock")
                paths.append(dict(clock_ports=ports, global_clock=gclk, always_pip=bypass))
            if len({p["global_clock"] for p in paths}) != len(paths):
                raise ValueError("Expected separate dedicated global clocks")
            for name, digest in [
                ("ppips_rioi.db", "4bc6f811ce43c4cf898312ae0311ac06b17efcdaf92d0d16b8b8e4186e6dd8fa"),
                ("segbits_rioi.db", "10b8008c9fa823babb1d17a0403136bee108bab0ee92ad9c3ba451341f3b3ed7"),
            ]:
                if hashlib.sha256((db / name).read_bytes()).hexdigest() != digest:
                    raise ValueError(f"Unexpected RIOI database revision in {name}")
            shutil.copyfile(fasm, out / "routed.fasm")
            for path in paths:
                lines.remove(path["always_pip"])
            fasm.write_bytes(("\n".join(lines) + "\n").encode("ascii"))
            clock = dict(clock_paths=paths, estimated_mhz=estimate, router="router1")
            if len(paths) == 1:
                clock.update(paths[0])
        env = dict(os.environ, PYTHONPATH=str(root / "lib/python3.12/site-packages"), PYTHONNOUSERSITE="1")
        execute([sys.executable, "-B", root / "libexec/fasm2frames", "--db-root", db, "--part", PART,
                 "design.fasm", "design.frames"], work, log, env=env)
        execute([root / "bin" / ("xc7frames2bit" + suffix), "--part_name", requested, "--part_file", yaml,
                 "--frm_file", "design.frames", "--output_file", "design.bit"], work, log)
        image = work / "design.bit"
        validate_header(image, requested)
        with (work / "readback.txt").open("xb") as readback:
            execute([root / "bin" / ("bitread" + suffix), "--part_file", yaml,
                     "-z", "-y", "design.bit"], work, log, stdout=readback)
        count = compare(work / "design.frames", work / "readback.txt")
        for filename in ("placed.json", "router.xdc", "design.fasm", "readback.txt"):
            shutil.copyfile(work / filename, out / filename)
        with image.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        report = dict(part=requested, router_part=PART, package=package, timing_grade_specific=False,
                      top=args.top, sites=sites, bits_compared=count, sha256=digest,
                      target_mhz=mhz, xdc_period_ns=period, verdict="Unverified", **clock)
        (out / "readback.json").write_text(json.dumps(report, indent=2) + "\n")
        shutil.copyfile(image, out / "pending")
        (out / "pending").rename(out / "design.bit")
    print(f"Unverified Virtex-7 image. Matched {count} set bits. Review timing, clock routing and I/O.")
    if pair:
        print(f"Timing uses the {PART} router database. No speed-grade-specific timing validation.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True)
    parser.add_argument("--top", required=True)
    parser.add_argument("--source", required=True, type=Path, action="append")
    parser.add_argument("--xdc", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--toolchain", default=os.getenv("FPGAFLOW_OPEN_V7"))
    parser.add_argument("--yosys", default="fpgaflow-synth" if shutil.which("fpgaflow-synth") else "yosys")
    parser.add_argument("--mhz", type=float, help="minimum clock frequency, default XDC create_clock or 20 MHz")
    try:
        build(parser.parse_args())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Virtex-7 build failed: {exc}\n")


if __name__ == "__main__":
    main()
