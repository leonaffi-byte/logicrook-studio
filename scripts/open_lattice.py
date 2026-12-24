#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Experimental Certus-NX implementation from HDL with Yosys, nextpnr and Oxide."""
import argparse
from collections import Counter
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

LIB = Path(__file__).resolve().parents[1] / "lib"
# Database key, published JTAG ID, conservative LUT and register screening limit.
DEVICES = {
    "LFD2NX-9": ("LIFCL-17", 0x710F0043, 7000),
    "LFD2NX-17": ("LIFCL-17", 0x310F0043, 13824),
    "LFD2NX-28": ("LFD2NX-40", 0x710F1043, 22000),
}
# Verify ID followed by the uncompressed command stream. See prjoxide
# ea3fe120, libprjoxide/prjoxide/src/bitstream.rs, serialise_chip().
GEOMETRY = {"LIFCL-17": (0x010F0043, 44, 7900), "LFD2NX-40": (0x310F1043, 85, 9172)}
HEADER = (bytes.fromhex("4C534343FF0000FFFFFFBDB3") + b"\xff" * 20
          + bytes.fromhex("3B000000FFFFFFFF") * 2 + bytes.fromhex("E2000000"))
PORT = r"\[get_ports\s+\{([A-Za-z_]\w*(?:\[\d+\])?)\}\]"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def crc16(data):
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ (0x8005 if crc & 0x8000 else 0)) & 65535
    return crc.to_bytes(2, "big")


def encode(data, fabric, old, new):
    """Serialize the device-specific first frame group. Preserve all configuration bits."""
    _, size, frames = GEOMETRY[fabric]
    prefix = HEADER + old.to_bytes(4, "big") + bytes.fromhex("2200000000000000B40000000000800082910020")
    require(data.startswith(prefix), "Unexpected source device or frame commands")
    index = len(prefix) + size
    require(crc16(data[48:index]) == data[index:index+2], "Incorrect input first-frame CRC")
    main = len(prefix) + (size + 3) * 32 + 17
    main_header = bytes.fromhex("460000008291") + (frames - 56).to_bytes(2, "big")
    require(data[main:main+8] == main_header, "Bad main frame count")
    tap = main + 8 + (frames - 56) * (size + 3) + 17
    require(data[tap:tap+12] == bytes.fromhex("B40000000000802082910018"), "Bad tap frame count")
    require(data.endswith(bytes.fromhex("5E000000FFFFFFFF")), "No program done")
    head = HEADER + new.to_bytes(4, "big") + data[len(HEADER)+4:index]
    return head + crc16(head[48:]) + data[index+2:]


def rows(name):
    with (LIB / name).open(encoding="ascii") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def target(device):
    model, _, suffix = device.rpartition("-")
    require(model in DEVICES, "Expected a full Certus-NX-9, -17 or -28 order code")
    fabric, idcode, limit = DEVICES[model]
    require(any(r["device"] == model and int(r["idcode"], 0) == idcode and
                device in r["codes"].split(",") for r in rows("radiant_parts.tsv")), "Unknown order code")
    pins = {p["ball"]: p for p in rows("open_lattice.tsv")
            if p["device"] == model and p["package"] == suffix[1:-1]}
    require(pins and all(p["fabric"] == fabric for p in pins.values()), "Missing pad map")
    package, = {p["router_package"] for p in pins.values()}
    # A grades share the same package. This is an estimate at the listed speed.
    router = f"{fabric}-{suffix[0]}{package}{'C' if suffix[-1] == 'C' else 'I'}"
    return pins, router, fabric, idcode, limit


def translate(text, pins, *, allow_comb=False):
    locations, ios = {}, {}
    clocks = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        loc = re.fullmatch(r"ldc_set_location\s+-site\s+\{([A-Z]+\d+)\}\s+" + PORT, line)
        io = re.fullmatch(r"ldc_set_port\s+-iobuf\s+\{IO_TYPE=(LVCMOS(?:33|25|18H?|15H?|12H?))\}\s+" + PORT, line)
        clk = re.fullmatch(r"create_clock\s+-period\s+(\d+(?:\.\d+)?)\s+" + PORT, line)
        if loc and loc[2] not in locations and loc[1] not in locations.values():
            require(loc[1] in pins, f"Unavailable, dedicated or reserved pin {loc[1]}")
            locations[loc[2]] = loc[1]
        elif io and io[2] not in ios:
            ios[io[2]] = io[1]
        elif clk and clk[2] not in clocks:
            clocks[clk[2]] = float(clk[1])
        else:
            raise ValueError(f"Unsupported or duplicate constraint: {line}")
    require(clocks or allow_comb, "Supply a create_clock -period in ns")
    for clock, period in clocks.items():
        require(clock in locations and 1 <= period <= 1000000, "Supply a create_clock -period in ns")
        require(pins[locations[clock]]["clock"] == "1", "Use a PCLKT clock-capable ball")
    require(locations, "Assign physical pins to the design")
    require(ios.keys() == locations.keys(), "Set an explicit IO_TYPE on each assigned port")
    lines, banks, expected = [], {}, {}
    for port, ball in locations.items():
        pad, kind = pins[ball], ios[port]
        require(banks.setdefault(pad["bank"], kind) == kind, "Use a single IO_TYPE per bank")
        translated = pad["router_ball"]
        require(translated not in expected, "Repeated physical pad")
        expected[translated] = kind
        lines.extend([f"ldc_set_location -site {{{translated}}} [get_ports {{{port}}}]",
                      f"ldc_set_port -iobuf {{IO_TYPE={kind}}} [get_ports {{{port}}}]"])
    names = list(clocks)
    clock = names if len(names) > 1 else next(iter(names), None)
    freq = {name: 1000 / period for name, period in clocks.items()}
    return "\n".join(lines) + "\n", clock, freq if len(names) > 1 else freq.get(clock), locations, expected


def route(run, work, router, clock, freq, seeds):
    """Try independent routes. A failed or stale route can never win."""
    targets = freq if isinstance(freq, dict) else ({clock: freq} if clock else {})
    # nextpnr can drop individual PDC periods during clock promotion.
    # Use the strictest placement goal, then score each domain separately.
    goal = max(targets.values(), default=None)
    attempts, best = [], None
    for seed in range(1, (seeds or (3 if clock else 1)) + 1):
        name = f"route{seed}"
        outputs = ("design.fasm", "timing.json", "routed.json")
        folder = work / name
        folder.mkdir()
        freq_opt = ["--freq", str(goal), "--timing-allow-fail"] if goal else []
        try:
            run(name, ("fpgaflow-pnr-nexus", "nextpnr-nexus"), "--device", router, "--pdc", "router.pdc",
                "--json", "synth.json", "--fasm", f"{name}/design.fasm", "--report", f"{name}/timing.json",
                "--write", f"{name}/routed.json", "--seed", str(seed), *freq_opt)
        except ValueError as exc:
            attempts.append(dict(seed=seed, error=str(exc)))
            continue
        timing = json.loads((folder / "timing.json").read_text())["fmax"]
        require(len(timing) == len(targets), "Clock count differs from constraints")
        domains = {}
        for signal, t in timing.items():
            net = signal.removesuffix("$glb_clk")
            names = [n for n in targets if net in (n, n + "_IB_I_O")]
            require(len(names) == 1 and names[0] not in domains, f"Unexpected clock name {signal}")
            name = names[0]
            target_mhz = targets[name] or t.get("constraint")
            require(target_mhz and target_mhz > 0 and t["achieved"] > 0, "Missing timing estimate")
            domains[name] = dict(target_mhz=target_mhz, estimated_mhz=t["achieved"])
        score = min((d["estimated_mhz"] / d["target_mhz"] for d in domains.values()), default=1)
        mhz = min((d["estimated_mhz"] for d in domains.values()), default=None)
        attempts.append(dict(seed=seed, estimated_mhz=mhz, domains=domains, margin_ratio=score))
        if best is None or score > best["margin_ratio"]:
            best = attempts[-1]
            for filename in outputs:
                (folder / filename).replace(work / filename)
        if not seeds and score >= 1:
            break
    require(best, "No complete route. Review route logs.")
    require(best["margin_ratio"] >= 1,
            f"Setup timing failed after {len(attempts)} routes. Best estimate {best['estimated_mhz']} MHz.")
    return best, attempts


# FPGA-DS-02078, Table 1.2. The placer can see the entire donor fabric.
# Count 18 kb EBR blocks and 18x18 multipliers against the requested model.
BLOCK_LIMITS = {"LFD2NX-9": (15, 12), "LFD2NX-17": (24, 24), "LFD2NX-28": (58, 40)}
DSP = {"MULT18_CORE", "MULT9_CORE", "PREADD9_CORE", "REG18_CORE"}


def check_resources(device, design, routed, clock):
    ebr_limit, dsp_limit = BLOCK_LIMITS[device.rsplit("-", 1)[0]]
    mapped = Counter(c["type"] for c in design["cells"].values())
    counts = Counter(c["type"] for c in routed["cells"].values())
    require(counts["OXIDE_EBR"] == mapped["PDPSC16K"] + mapped["PDP16K"] + mapped["DP16K"] <= ebr_limit,
            "Expected PDPSC16K, PDP16K or DP16K RAM within target EBR capacity")
    require(counts["MULT18_CORE"] == mapped["MULT18X18"] <= dsp_limit,
            "Expected MULT18X18 within target multiplier capacity")
    for key in ("MULT9_CORE", "PREADD9_CORE", "REG18_CORE"):
        require(counts[key] == 2 * counts["MULT18_CORE"], "Incomplete MULT18X18 group")
    require(clock or not (counts["OXIDE_EBR"] + counts["RAMW"] + counts["LRAM_CORE"]),
            "RAM needs a clock")
    require(counts["RAMW"] == mapped["DPR16X4"], "Distributed RAM count mismatch")
    require(counts["LRAM_CORE"] == mapped["DPSC512K"] <= 1, "Expected at most one DPSC512K")
    if mapped["DPSC512K"]:
        mem = next(c for c in design["cells"].values() if c["type"] == "DPSC512K")
        ground = {c["connections"]["Z"][0] for c in design["cells"].values() if c["type"] == "VLO"}
        require(all(mem["connections"][p][-1] in ground for p in ("ADA", "ADB")),
                "Use at most 8192 words per LRAM within the checked address range")
    require(counts["PLL_CORE"] == mapped["PLL"] <= 1, "PLL count mismatch")
    require(counts["OSC_CORE"] == mapped["OSCA"] <= 1, "Oscillator count mismatch")
    require(Counter(c["parameters"]["MODE"] for c in routed["cells"].values()
                    if c["type"] == "OXIDE_EBR") ==
            Counter({k: mapped[k] for k in ("PDPSC16K", "PDP16K", "DP16K") if mapped[k]}), "EBR modes changed")
    for name, cell in design["cells"].items():
        kind = cell["type"]
        if kind == "DPR16X4":
            # nextpnr pack.cc remaps RAD to D,B,C,A or C,B,D,A.
            initial = int(cell["parameters"]["INITVAL"], 16)
            for i in range(4):
                lane = routed["cells"][f"{name}$lutram_comb[{i}]$"]
                order = (2, 1, 3, 0) if i % 2 else (3, 1, 2, 0)
                for addr in range(16):
                    physical = sum(((addr >> j) & 1) << n for j, n in enumerate(order))
                    require((int(lane["parameters"]["INIT"], 2) >> physical) & 1 ==
                            (initial >> (4*addr+i)) & 1, "DPR16X4 initialization changed")
        if kind in ("PDPSC16K", "PDP16K", "DP16K", "DPSC512K"):
            placed = routed["cells"][name]["parameters"]
            for key, value in cell["parameters"].items():
                if key.startswith(("INITVAL_", "DATA_WIDTH_", "OUTREG")):
                    require(placed[key] == value, f"Memory {key} changed during routing")
            if kind == "DP16K":
                require(any(c["type"] == "VLO" and c["connections"]["Z"] == cell["connections"]["WEB"]
                            for c in design["cells"].values()), "DP16K requires read-only port B")
                require(placed["DATA_WIDTH_A"] == placed["DATA_WIDTH_B"] == "X18" and
                        placed["OUTREG_A"] == placed["OUTREG_B"] == "BYPASSED",
                        "Use DP16K X18 with bypassed outputs")
    modes = []
    for cell in routed["cells"].values():
        if cell["type"] == "OXIDE_EBR":
            require(cell["parameters"]["MODE"] in ("PDPSC16K", "PDP16K", "DP16K"), "Unsupported EBR mode")
        if cell["type"].startswith("SEIO") and cell["connections"].get("T"):
            require(cell["connections"].get("I"), "Tri-state pad has no data input")
            modes.append(cell["attributes"]["IO_TYPE"])
    # An enable that turned out constant: always on is an ordinary output, always off is refused.
    level = {c["type"]: set(c["connections"]["Z"]) | {"0" if c["type"] == "VLO" else "1"}
             for c in design["cells"].values() if c["type"] in ("VLO", "VHI")}
    enables = [c["connections"]["T"][0] for c in design["cells"].values() if c["type"] in ("BB", "OBZ")]
    require(not any(t in level.get("VHI", {"1"}) for t in enables), "An output is always off. Declare it as an input or remove it")
    require(len(modes) == sum(t not in level.get("VLO", {"0"}) for t in enables),
            "Tri-state or bidirectional pads did not retain their dynamic enables")
    return modes


# Project Oxide LIFCL/tiletypes/EBR_*.ron. Each RAM spans two one-bit
# tiles. Positive offsets select frames in the left tile, negative offsets
# select the right. Rows contain tile suffixes, PDPSC mode bits, FIFO bit,
# WID bits low first, width bits (X1 through X18), and output register bits.
# WID2 and read width 3 are split across the pair. Unpack labels the halves
# independently and can print DP + SP even when the combined mode is PDPSC.
EBR_FIELDS = (
    ((1, 2), (-37, -70, -84, -98), 99, tuple(range(-46, -68, -2)),
     (84, 87, 89, 92, 95), (-1, -3, -5, -7, -9), (88, -18)),
    ((4, 5), (98, -25, -39, -51), 53, tuple(range(-1, -23, -2)),
     (40, 43, 45, 48, 51), (60, 62, 64, 66, 68), (44, 77)),
    ((7, 8), (71, 94, -2, -14), 32, (-22, 80, -24, 82, 84, 86, 88, -31, -29, 90, -27),
     (19, 22, 24, 27, 30), (40, 42, 12, 44, 46), (23, 55)),
    ((9, 10), (82, 93, -1, -58), -22, (60, 62, 64, 66, 68, 70, 72, 74, 76, 42, 78),
     (-11, -14, -16, -19, 54), (-27, -29, 48, -31, -33), (-15, -42)),
)
WIDTH_BITS = {"X1": 0, "X2": 1, "X4": 2, "X9": 3, "X18": 4, "X32": 5, "X36": 5}


def ebr_sites(routed, image, fabric, grid):
    """Compare each physical EBR configuration with its placed parameters."""
    _, size, frames = GEOMETRY[fabric]
    # Uncompressed main frames are transmitted in descending database
    # order, with 14 ECC bits at the low end and a CRC and pad after each.
    start = len(HEADER) + 24 + 32 * (size + 3) + 17 + 8
    tiles = {(t["x"], t["y"]): t for t in grid.values()
             if re.fullmatch(r"(?:TRUNK_L_)?EBR_\d+", t["tiletype"])}
    expected = {}
    for cell in routed["cells"].values():
        if cell["type"] == "OXIDE_EBR":
            bel = cell["attributes"]["NEXTPNR_BEL"]
            require(bel not in expected, "Duplicate EBR site")
            expected[bel] = cell["parameters"]
    active = {}
    for lane, (pair, mode, fifo, wid, write, read, reg) in enumerate(EBR_FIELDS):
        for (x, y), left in tiles.items():
            if left["tiletype"] != f"EBR_{pair[0]}":
                continue
            right = tiles[x+1, y]
            require(right["tiletype"].removeprefix("TRUNK_L_") == f"EBR_{pair[1]}", "Invalid EBR pair")
            bel = f"X{x}/Y{y}/EBR{lane}"

            def bit(offset):
                t = left if offset > 0 else right
                index = frames - 1 - t["start_frame"] - abs(offset)
                byte, shift = divmod(t["start_bit"] + 14, 8)
                require(0 <= index < frames - 56 and byte < size and abs(offset) < t["frames"]
                        and t["bits"] == 1, "Invalid EBR geometry")
                return (image[start + index * (size + 3) + size - 1 - byte] >> shift) & 1

            if bel not in expected:
                require(not any(map(bit, mode)) and not bit(fifo), f"Unrouted EBR active at {bel}")
                continue
            params = expected[bel]
            # The two modes differ only by the common-clock selector.
            common = (-84, -39, -2, 93)[lane]
            kind = params.get("MODE", "PDPSC16K")
            # X18 DP with WEB tied low asserts WEBMUX.INV on the same bit
            # as the pseudo-dual-port selector. The resulting mode bits
            # match asynchronous PDP, including its two X18 width bits.
            selectors = set(mode) if kind == "PDPSC16K" else set(mode) - {common}
            require(all(bit(off) == (off in selectors) for off in mode)
                    and not bit(fifo), f"EBR mode mismatch at {bel}")
            value = sum(bit(off) << i for i, off in enumerate(wid))
            require(value == int(params["WID"], 2) and value not in active.values(), f"EBR WID mismatch at {bel}")
            ports = "AB" if kind == "DP16K" else "WR"
            for direction, offsets in zip(ports, (write, read)):
                width = WIDTH_BITS[params["DATA_WIDTH_" + direction]]
                require(all(bit(off) == (i >= width) for i, off in enumerate(offsets)),
                        f"EBR width mismatch at {bel}")
            registers = [params["OUTREG_"+p] if kind == "DP16K" else params["OUTREG"] for p in ports]
            require(all(value in ("BYPASSED", "USED") and bit(off) == (value == "USED")
                        for value, off in zip(registers, reg)),
                    f"EBR output register mismatch at {bel}")
            active[bel] = value
    require(active.keys() == expected.keys(), "Missing physical EBR sites")
    return active


# LiteX NXPLL integer mode, 50 MHz reference, 1000 MHz VCO, 100 MHz CLKOP.
# See results/open-lattice/README.md for the pinned analog parameter source.
PLL_PROFILE = {
    "V2I_PP_ICTRL": "0b11111", "IPI_CMPN": "0b0011", "V2I_1V_EN": "ENABLED",
    "V2I_KVCO_SEL": "60", "KP_VCO": "0b00011", "PLLPD_N": "USED", "PLLRESET_ENA": "ENABLED",
    "REF_INTEGER_MODE": "ENABLED", "REF_MMD_DIG": "1", "REF_MMD_PULS_CTL": "0b0000",
    "SEL_FBK": "FBKCLK5", "ENCLK_CLKOS5": "ENABLED", "DIVF": "19", "DELF": "19",
    "CLKMUX_FB": "CMUX_CLKOS5", "FBK_INTEGER_MODE": "ENABLED", "FBK_MASK": "0b00000000",
    "FBK_MMD_DIG": "1", "CRIPPLE": "3P", "CSET": "8P", "V2I_PP_RES": "9K",
    "IPP_CTRL": "0b0110", "IPI_CMP": "0b1001", "BW_CTL_BIAS": "0b1111", "IPP_SEL": "0b0111",
    "ENCLK_CLKOP": "ENABLED", "DIVA": "9", "PHIA": "0", "DELA": "9",
}


def pll_clock(design, clock, freq):
    cells = list(design["cells"].values())
    plls = [c for c in cells if c["type"] == "PLL"]
    if not plls:
        return None
    require(len(plls) == 1 and freq == 50 and isinstance(clock, str), "PLL requires one 50 MHz input")
    cell, = plls
    ports = cell["connections"]
    require({k: v.strip() for k, v in cell["parameters"].items()} == PLL_PROFILE,
            "Only the 50 to 100 MHz PLL profile is supported")
    require(set(ports) == {"REFCK", "PLLRESET", "FBKCK", "CLKOS5", "CLKOP"} and
            ports["FBKCK"] == ports["CLKOS5"] and
            any(c["type"] == "VLO" and c["connections"]["Z"] == ports["PLLRESET"] for c in cells),
            "Expected CLKOS5 feedback and inactive PLL reset")
    require(any(c["type"] == "IB" and c["connections"]["I"] == design["ports"][clock]["bits"] and
                c["connections"]["O"] == ports["REFCK"] for c in cells), "PLL reference differs from PDC")
    names = [n for n, v in design["netnames"].items() if v["bits"] == ports["CLKOP"]]
    require(len(names) == 1, "Give CLKOP one unambiguous name")
    return names[0]


def check_pll(cell, decoded, data, addresses, ron):
    x, y, site = cell["attributes"]["NEXTPNR_BEL"].split("/")
    prefix = f"CIB_R{y[1:]}C{x[1:]}__"
    lines = [line for line in decoded.splitlines() if line.startswith(prefix)]
    for feature in ("MODE.PLL_CORE", "CLKMUX_FB.CMUX_CLKOS5"):
        require(any(line.endswith(f".{site}.{feature}") for line in lines), f"PLL {feature} mismatch")
    require(cell["connections"]["FBKCK"] == cell["connections"]["CLKOS5"], "PLL feedback changed")
    base = addresses[site]["addr"]
    # Oxide's PLL_CORE.ron has ordinary bit vectors and one-hot/encoded
    # enum options. Decode the bus words independently from routed FASM.
    values = {i: data.pop(base+i) for i in range(53) if i != 10}
    checked = set()
    for name, expected in PLL_PROFILE.items():
        if name in ("CLKMUX_FB", "SEL_FBK"):
            continue
        require(cell["parameters"][name].strip() == expected, f"PLL parameter {name} changed")
        section = ron.partition(f'"{name}": (')[2].partition("\n    ),")[0]
        is_enum = "options:" in section
        if is_enum:
            section = section.partition(f'"{expected}": ')[2].partition("\n")[0]
        bits = re.findall(r"frame:(\d+),bit:(\d+),invert:(true|false)", section)
        require(bits, f"Missing PLL database field {name}")
        for i, (addr, bit, inv) in enumerate(bits):
            addr, bit = int(addr), int(bit)
            actual = ((values[addr] >> bit) & 1) ^ (inv == "true")
            require(actual == (1 if is_enum else (int(expected, 0) >> i) & 1), f"PLL {name} mismatch")
            checked.add((addr, bit))
    require(len(checked) == 110, "Incomplete PLL readback")


def oscillator(design):
    cells = [c for c in design["cells"].values() if c["type"] == "OSCA"]
    if not cells:
        return None
    require(len(cells) == 1, "Only one OSCA is available")
    cell = cells[0]
    ports = cell["connections"]
    params = cell["parameters"]
    require(set(ports) == {"HFOUTEN", "HFSDSCEN", "HFCLKOUT"} and
            set(params) <= {"HF_CLK_DIV"} and 1 <= int(params.get("HF_CLK_DIV", "1")) <= 255,
            "Use only OSCA HFCLKOUT and a decimal HF_CLK_DIV")
    for port, kind in (("HFOUTEN", "VHI"), ("HFSDSCEN", "VLO")):
        require(any(c["type"] == kind and c["connections"]["Z"] == ports[port]
                    for c in design["cells"].values()), f"OSCA {port} must be tied to {kind}")
    names = [n for n, v in design["netnames"].items() if v["bits"] == ports["HFCLKOUT"]]
    require(len(names) == 1, "Give the OSCA clock one unambiguous name")
    return names[0]


def check_blocks(routed, decoded, data, addresses):
    """Match placed hard sites and distributed memory lanes after Oxide unpack."""
    lines = set(decoded.splitlines())
    lanes, writers = Counter(), set()
    for cell in routed["cells"].values():
        kind = cell["type"]
        params = cell.get("parameters", {})
        if kind == "OXIDE_COMB" and params.get("MODE") != "DPRAM":
            continue
        if kind not in ("OSC_CORE", "DCC", "LRAM_CORE", "RAMW", "OXIDE_COMB"):
            continue
        x, y, site = cell["attributes"]["NEXTPNR_BEL"].split("/")
        rc = f"R{y[1:]}C{x[1:]}"
        if kind == "DCC":
            require(re.search(rf"^CIB_{rc}__\w+\.{site}\.DCCEN\.1$", decoded, re.M),
                    f"Clock buffer mismatch at {site}")
        elif kind == "OSC_CORE":
            div = int(params.get("HF_CLK_DIV", "1"))
            require(params.get("HFOUTENMUX", "").strip() == "1", "Dynamic oscillator enable")
            for feature in ("HF_OSC_EN.ENABLED", "HFDIV_FABRIC_EN.ENABLED",
                            f"HF_CLK_DIV[7:0] = 8'b{div:08b}"):
                require(any(line.startswith(f"CIB_{rc}__") and line.endswith(".OSC_CORE." + feature)
                            for line in lines), f"Oscillator readback mismatch at {rc}")
        elif kind == "RAMW":
            require(site == "SLICEC_RAMW" and f"{rc}__PLC.SLICEC.MODE.RAMW" in lines,
                    f"Missing RAM write control at {rc}")
            writers.add(rc)
        elif kind == "OXIDE_COMB":
            sl, lut = site.split("_LUT")
            value = params["INIT"]
            feature = f"{rc}__PLC.{sl}.K{lut}.INIT[15:0] = 16'b{value}"
            require(feature in lines or (int(value, 2) == 0 and
                    not any(line.startswith(feature.split("[")[0] + "[") for line in lines)),
                    f"Distributed RAM initialization mismatch at {site}")
            lanes[rc] += 1
        else:
            require(params["OUT_REGMODE_A"] == params["OUT_REGMODE_B"] == "NO_REG"
                    and params["ECC_BYTE_SEL"] == "BYTE_EN", "Unsupported LRAM mode")
            # The 40K tile lacks the explicit MODE enum of the 15K tile.
            features = ["ECC_BYTE_SEL.BYTE_EN", "RESETMODE." + params["RESETMODE"],
                        "GSR." + params["GSR"], "ASYNC_RST_RELEASE." + params["ASYNC_RESET_RELEASE"]]
            if len([k for k in addresses if k.startswith("LRAM_CORE_")]) == 5:
                features.append("MODE.LRAM_CORE")
            for feature in features:
                require(any(line.startswith(f"CIB_{rc}__LRAM_") and line.endswith(f".{site}.{feature}")
                            for line in lines), f"LRAM mode mismatch at {site}")
            # Oxide numbers the LRAM sites in ascending bus address order.
            base = sorted(v["addr"] for k, v in addresses.items() if k.startswith("LRAM_CORE_"))[
                int(site.removeprefix("LRAM"))]
            # Each 32-bit word occupies four ten-bit slots, MS slot first.
            # The installed unpacker returns only 0x12000 bytes. Never allow
            # nonzero initialization to disappear beyond that boundary.
            for index in range(128):
                value = int(params[f"INITVAL_{index:02X}"], 16)
                for offset in range(128):
                    word = (value >> (40 * offset)) & 0xffffffffff
                    require(word < 1 << 32, "Unsupported LRAM parity")
                    pos = 5 * (128 * index + offset)
                    if pos >= 0x12000:
                        require(not word, "LRAM initializer exceeds Oxide address window")
                        continue
                    packed = sum(((word >> (10*i)) & 1023) << (30-10*i) for i in range(4))
                    for lane, byte in enumerate(packed.to_bytes(5, "big")):
                        if pos + lane < 0x12000:
                            require(data.pop(base+pos+lane, None) == byte, "LRAM readback mismatch")
                        else:
                            require(not byte, "LRAM initializer crosses Oxide address window")
    require(lanes == Counter({rc: 4 for rc in writers}), "Incomplete distributed RAM group")


def check_readback(routed, modes, decoded, addresses=None, pll_db=None):
    """Validate decoded resource settings and every EBR byte before export."""
    counts = Counter(c["type"] for c in routed["cells"].values())
    require(Counter(re.findall(r"\.BASE_TYPE\.BIDIR_(LVCMOS\w+)", decoded)) == Counter(modes),
            "Decoded bidirectional pad settings differ from route")
    require(len(re.findall(r"\.MULT18_\d+\.MULT18X18\.ENABLED\b", decoded)) == counts["MULT18_CORE"],
            "Decoded MULT18X18 count differs from route")
    # Oxide's unpacker reports EBR IP words as individual address/value pairs.
    # Oxide EBR_INIT.ron stores each INITVAL as 32 nine-bit lanes with
    # one unused bit per lane. Each bus write packs four lanes in order,
    # starting at the most significant ten-bit slot in a five-byte word.
    raw = re.findall(r"^IP_UNKNOWN\.0x([0-9a-fA-F]+)\[7:0\] = 8'h([0-9a-fA-F]+);$", decoded, re.M)
    data = {int(addr, 16): int(val, 16) for addr, val in raw}
    require(len(data) == len(raw) == 2560 * counts["OXIDE_EBR"] + 0x12000 * counts["LRAM_CORE"]
            + 52 * counts["PLL_CORE"],
            "Incomplete EBR or LRAM data")
    check_blocks(routed, decoded, data, addresses or {})
    for cell in routed["cells"].values():
        if cell["type"] == "PLL_CORE":
            check_pll(cell, decoded, data, addresses, pll_db)
        if cell["type"] != "OXIDE_EBR":
            continue
        params = cell["parameters"]
        base = 0x20000000 + (int(params["WID"], 2) << 17)
        for index in range(64):
            value = int(params[f"INITVAL_{index:02X}"], 16)
            require(0 <= value < 1 << 320, "Invalid EBR initialization word")
            for offset in range(8):
                word = sum(((value >> (40 * offset + 10 * i)) & 0x1ff) << (30 - 10 * i)
                           for i in range(4))
                pos = base + 40 * index + 5 * offset
                for lane, byte in enumerate(word.to_bytes(5, "big")):
                    require(data.pop(pos + lane, None) == byte, "EBR readback mismatch")


def build(args):
    pins, router, fabric, idcode, limit = target(args.device)
    pdc, clock, freq, locations, expected = translate(args.pdc.read_text(encoding="utf-8-sig"), pins, allow_comb=True)
    require(re.fullmatch(r"[A-Za-z_]\w*", args.top, re.ASCII), "Invalid top name")
    tools = args.toolchain.resolve() / "bin"
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="certus-") as tmp:
        work = Path(tmp)

        def run(name, candidates, *opts):
            exe = next((p for n in candidates if (p := shutil.which(str(tools / n)))), None)
            require(exe, f"Cannot find {candidates[0]} under {tools}")
            with (out / f"{name}.log").open("xb") as log:
                # Yosys on Windows picks predictable temporary names.
                # Builds that share TEMP can mix their logic.
                proc = subprocess.run([exe, *opts], cwd=work, stdout=log, stderr=subprocess.STDOUT,
                                      stdin=subprocess.DEVNULL, env=dict(os.environ, TEMP=tmp, TMP=tmp))
            require(not proc.returncode, f"{name} failed, see {out / (name + '.log')}")

        commands = []
        for index, src in enumerate(args.source):
            suffix = src.suffix.lower()
            require(suffix in (".v", ".sv"), "Use standalone Verilog or SystemVerilog files")
            name = f"input{index}{suffix}"
            shutil.copyfile(src, work / name)
            commands.append(("read_verilog -sv " if suffix == ".sv" else "read_verilog ") + name)
        yosys = next((p for n in ("fpgaflow-synth", "yosys") if (p := shutil.which(str(tools / n)))), None)
        require(yosys, f"Cannot find fpgaflow-synth under {tools}")
        commands = open_tristate.resolve(yosys, work, commands, args.top)
        commands.extend([f"synth_lattice -family lfd2nx -top {args.top} -json synth.json", "check -assert"])
        run("synth", ("fpgaflow-synth", "yosys"), "-q", "-p", "; ".join(commands))
        design = json.loads((work / "synth.json").read_text())["modules"][args.top]
        ports = {}
        for name, port in design["ports"].items():
            width, start = len(port["bits"]), port.get("offset", 0)
            for i in range(start, start + width):
                ports[name if width == 1 and start == 0 else f"{name}[{i}]"] = port["direction"]
        require(locations.keys() == ports.keys() and all(ports.get(n) == "input"
                for n in (clock if isinstance(clock, list) else [clock] if clock else [])),
                "Assign all and only top-level port bits and use an input for the clock")
        reference = clock
        pll = pll_clock(design, clock, freq)
        if pll:
            clock, freq = pll, 100.0
        osc = oscillator(design)
        if osc:
            require(not clock, "Use OSCA alone or primary clocks alone")
            clock = osc
        (work / "router.pdc").write_text(pdc, encoding="ascii")
        best, attempts = route(run, work, router, clock, freq, args.seeds)
        if osc:
            freq = best["domains"][osc]["target_mhz"]
        shutil.copyfile(out / f"route{best['seed']}.log", out / "route.log")
        routed, = json.loads((work / "routed.json").read_text())["modules"].values()
        modes = check_resources(args.device, design, routed, clock)
        found, counts = {}, {}
        for cell in routed["cells"].values():
            typ = cell["type"]
            require(typ in DSP or typ in {"OXIDE_COMB", "OXIDE_FF", "OXIDE_EBR", "DCC", "OSC_CORE", "RAMW", "LRAM_CORE", "PLL_CORE",
                                          "VCC_DRV", "GND_DRV", "SEIO18_CORE", "SEIO33_CORE"},
                    f"Unsupported resource {typ}")
            counts[typ] = counts.get(typ, 0) + 1
            require(counts[typ] <= limit, f"Exceeds logic screening limit for {args.device}")
            if typ.startswith("SEIO"):
                a = cell["attributes"]
                require(a.get("NEXTPNR_BEL") and a.get("LOC") not in found, "Invalid routed pin")
                found[a["LOC"]] = a["IO_TYPE"]
        require(found == expected, "Routed pin or IO_TYPE mismatch")
        require(clock or not ({"OXIDE_FF", "DCC"} & counts.keys()), "Sequential logic needs create_clock")
        pack = ("fpgaflow-pack-nexus", "prjoxide")
        run("pack", pack, "pack", "design.fasm", "oxide.bit")
        raw = (work / "oxide.bit").read_bytes()
        source_id = GEOMETRY[fabric][0]
        image = encode(raw, fabric, source_id, idcode)
        restored = encode(image, fabric, idcode, source_id)
        require(raw == restored, "Frame identity failed")
        (work / "check.bit").write_bytes(restored)
        run("unpack", pack, "unpack", "check.bit", "decoded.fasm")
        sites = {}
        if counts.get("OXIDE_EBR"):
            path = tools.parent / "share/oxide/database/LIFCL" / fabric / "tilegrid.json"
            sites = ebr_sites(routed, image, fabric, json.loads(path.read_text())["tiles"])
        addresses = {}
        if counts.get("LRAM_CORE") or pll:
            path = tools.parent / "share/oxide/database/LIFCL" / fabric / "baseaddr.json"
            addresses = json.loads(path.read_text())["regions"]
        pll_db = None
        if pll:
            pll_db = (tools.parent / "share/oxide/database/LIFCL/iptypes/PLL_CORE.ron").read_text()
        check_readback(routed, modes, (work / "decoded.fasm").read_text(encoding="ascii"), addresses, pll_db)
        replay = "decoded.fasm"
        if counts.get("LRAM_CORE"):
            # Unpack truncates the last 8192 bytes of the LRAM IP window.
            # Only zero extension is legal. Exact repack proves the tail.
            replay = "extended.fasm"
            raw_fasm = (work / "decoded.fasm").read_text(encoding="ascii")
            bases = [v["addr"] for k, v in addresses.items() if k.startswith("LRAM_CORE_")
                     and f"IP_UNKNOWN.0x{v['addr']:X}[" in raw_fasm]
            require(len(bases) == 1, "Missing LRAM region")
            tail = "".join(f"IP_UNKNOWN.0x{bases[0]+i:X}[7:0] = 8'h00;\n"
                           for i in range(0x12000, 0x14000))
            (work / replay).write_text(raw_fasm + tail, encoding="ascii")
        run("repack", pack, "pack", replay, "repacked.bit")
        require(raw == (work / "repacked.bit").read_bytes(), "Decoded frame round trip failed")
        info = dict(device=args.device, router=router, idcode=f"0x{idcode:08X}", clock=clock,
                    target_mhz=freq, estimated_mhz=best["estimated_mhz"], pins=locations, cells=counts,
                    selected_seed=best["seed"], routes=attempts, tristate_pads=len(modes),
                    pll_reference=reference if pll else None, checked_pll_bytes=52 if pll else 0,
                    checked_lram_bytes=counts.get("LRAM_CORE", 0) * 0x12000,
                    ebr_sites=sites, checked_ebr_bytes=counts.get("OXIDE_EBR", 0) * 2560,
                    status="experimental-unverified", sha256=hashlib.sha256(image).hexdigest())
        for name in ("design.fasm", "decoded.fasm", "timing.json", "router.pdc"):
            shutil.copyfile(work / name, out / name)
        (out / "certus.json").write_text(json.dumps(info, indent=2) + "\n")
        (work / "design.bit").write_bytes(image)
        shutil.copyfile(work / "design.bit", out / "pending")
        (out / "pending").rename(out / "design.bit")
        print(f"Experimental unverified {args.device}. Review the pad map and estimated timing before use.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", type=str.upper, required=True)
    parser.add_argument("--top", required=True)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--seeds", type=int, choices=range(1, 9), help="Try N seeds and keep best timing. Default retries timing misses up to three routes.")
    for field in ("toolchain", "out", "pdc"):
        parser.add_argument("--" + field, type=Path, required=True)
    try:
        build(parser.parse_args())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Certus-NX implementation failed: {exc}\n")
