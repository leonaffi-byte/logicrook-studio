#!/usr/bin/env python3
"""Optional external Xilinx ISE 14.7 bitstream flow for legacy Xilinx FPGAs.

Never programs hardware and never distributes Xilinx ISE files. Requires a
separate user-installed ISE toolchain (xst, ngdbuild, map, par, trce, bitgen).
"""
import argparse
import csv
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ISE_CATALOG = ROOT / "lib" / "ise_devices.tsv"
XILINX_CATALOG = ROOT / "lib" / "synth_xilinx.tsv"

# ISE 14.7 XST supports Verilog-2001 and VHDL, NOT SystemVerilog.
SOURCE_TYPES = {
    ".v": "verilog",
    ".vhd": "vhdl",
    ".vhdl": "vhdl",
}

VIVADO_FAMILIES = frozenset({
    "Virtex-7",
    "Kintex UltraScale",
    "Virtex UltraScale",
    "Spartan UltraScale+",
    "Artix UltraScale+",
    "Kintex UltraScale+",
    "Virtex UltraScale+",
    "Zynq UltraScale+ MPSoC",
    "Zynq UltraScale+ RFSoC",
})

PRE_ISE11_FAMILIES = frozenset({
    "Virtex-II Pro",
    "Virtex-II",
    "Virtex-E",
    "Spartan-IIE",
    "Virtex",
    "Spartan-II",
})

REQUIRED_TOOLS = ("xst", "ngdbuild", "map", "par", "trce", "bitgen")
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
PACKAGE_RE = re.compile(r"^([a-z]+)([0-9]+)$")
SPEED_TOKEN_RE = re.compile(r"^[0-9]+[a-z]?$")
PIN_SITE_RE = re.compile(r"^[A-Za-z]*[0-9]+$")
BIT_HEADER_MAGIC = b"\x00\x09\x0f\xf0\x0f\xf0\x0f\xf0\x0f\xf0\x00\x00\x01"
BIT_SYNC_WORD = b"\xaa\x99\x55\x66"


@dataclass(frozen=True)
class IsePart:
    family: str
    device: str        # lowercase base device, e.g. xc6slx9
    package: str       # lowercase package, e.g. tqg144
    speed: str         # lowercase speed with leading '-', e.g. -2
    ise_arch: str      # e.g. spartan6
    xst_guide: str     # UG687 or UG627

    @property
    def canonical(self) -> str:
        """Canonical ISE -p form: <device>-<speed_without_dash>-<package>."""
        return f"{self.device}-{self.speed.lstrip('-')}-{self.package}"

    @property
    def device_package(self) -> str:
        """Concatenated <device><package> form used in bitgen headers."""
        return f"{self.device}{self.package}"


def load_ise_catalog(path: Path = ISE_CATALOG) -> dict[str, dict[str, str]]:
    catalog: dict[str, dict[str, str]] = {}
    with path.open(encoding="ascii", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            catalog[row["device"].lower()] = row
    return catalog


def load_xilinx_families(path: Path = XILINX_CATALOG) -> dict[str, str]:
    families: dict[str, str] = {}
    with path.open(encoding="ascii", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            families[row["device"].lower()] = row["family"]
    return families


def _split_part_tokens(raw: str, known_devices: list[str]) -> tuple[str, str, str]:
    """Parse <device>-<speed>-<package>, <device>-<package>-<speed>, or <device><package>-<speed>."""
    text = raw.strip().lower()
    if not text or not re.fullmatch(r"[a-z0-9-]+", text):
        raise ValueError(
            f"Invalid ISE part {raw!r}: expected full part such as "
            "xc6slx9-2-tqg144, xc6slx9-tqg144-2, or xc6slx9tqg144-2"
        )
    parts = text.split("-")
    if len(parts) == 3:
        dev, second, third = parts
        if not dev or not second or not third:
            raise ValueError(f"Malformed ISE part {raw!r}")
        if SPEED_TOKEN_RE.fullmatch(second) and PACKAGE_RE.fullmatch(third):
            return dev, third, f"-{second}"
        if PACKAGE_RE.fullmatch(second) and SPEED_TOKEN_RE.fullmatch(third):
            return dev, second, f"-{third}"
        raise ValueError(
            f"Invalid package/speed tokens in ISE part {raw!r}: "
            "expected <device>-<speed>-<package> or <device>-<package>-<speed>"
        )
    if len(parts) == 2:
        dev_pkg, speed = parts
        if not speed or not SPEED_TOKEN_RE.fullmatch(speed):
            raise ValueError(f"Invalid speed grade in ISE part {raw!r}")
        # Match longest known base device prefix first (e.g. xc6slx25t before xc6slx25).
        for dev in known_devices:
            if dev_pkg.startswith(dev) and len(dev_pkg) > len(dev):
                pkg = dev_pkg[len(dev):]
                if PACKAGE_RE.fullmatch(pkg):
                    return dev, pkg, f"-{speed}"
        if dev_pkg in known_devices:
            raise ValueError(
                f"ISE part {raw!r} is missing a package (e.g. {dev_pkg}-2-tqg144)"
            )
        raise ValueError(
            f"Unknown or incomplete ISE part {raw!r}: specify full <device>-<speed>-<package>"
        )
    if len(parts) == 1:
        if text in known_devices:
            raise ValueError(
                f"Bare device {raw!r} is not a full ISE part; specify device, package, and speed "
                f"(for example {text}-2-tqg144 or {text}-4-fg320)"
            )
    raise ValueError(
        f"Invalid ISE part {raw!r}: expected full part with device, package, and speed"
    )


def parse_ise_part(raw: str) -> IsePart:
    """Validate and normalize a full Xilinx ISE 14.7 part string."""
    ise_catalog = load_ise_catalog()
    all_xilinx = load_xilinx_families()
    known_devices = sorted(all_xilinx.keys(), key=len, reverse=True)

    # Check bare known unsupported base device early so error message is specific.
    lower = raw.strip().lower()
    if lower in all_xilinx and lower not in ise_catalog:
        fam = all_xilinx[lower]
        if fam in VIVADO_FAMILIES:
            raise ValueError(
                f"Device {raw!r} ({fam}) is a 7-series/UltraScale family; "
                "use the Vivado flow instead of legacy ISE 14.7"
            )
        if fam in PRE_ISE11_FAMILIES:
            raise ValueError(
                f"Device {raw!r} ({fam}) was dropped after ISE 10.1 and is not supported by ISE 14.7"
            )

    dev, pkg, speed = _split_part_tokens(raw, known_devices)

    if dev not in ise_catalog:
        if dev in all_xilinx:
            fam = all_xilinx[dev]
            if fam in VIVADO_FAMILIES:
                raise ValueError(
                    f"Device {dev.upper()} ({fam}) is not supported by this legacy ISE flow; "
                    "use the Vivado flow"
                )
            if fam in PRE_ISE11_FAMILIES:
                raise ValueError(
                    f"Device {dev.upper()} ({fam}) was dropped after ISE 10.1 and is refused "
                    "by this ISE 14.7 flow"
                )
        raise ValueError(
            f"Unsupported or unknown Xilinx device {dev.upper()!r}: "
            "must be an ISE 14.7 device listed in lib/ise_devices.tsv"
        )

    row = ise_catalog[dev]
    valid_speeds = {s.strip().lower() for s in row["speeds"].split(",") if s.strip()}
    if speed not in valid_speeds:
        raise ValueError(
            f"Speed grade {speed!r} is invalid for {row['family']} {dev.upper()} "
            f"(expected one of: {', '.join(sorted(valid_speeds))})"
        )

    pkg_match = PACKAGE_RE.fullmatch(pkg)
    if not pkg_match:
        raise ValueError(f"Invalid package code {pkg!r} in {raw!r}")
    pkg_prefix = pkg_match.group(1)
    valid_prefixes = {p.strip().lower() for p in row["package_prefixes"].split(",") if p.strip()}
    if pkg_prefix not in valid_prefixes:
        raise ValueError(
            f"Package prefix {pkg_prefix!r} ({pkg}) is not recognized for {row['family']} "
            f"(expected prefix in: {', '.join(sorted(valid_prefixes))})"
        )

    return IsePart(
        family=row["family"],
        device=dev,
        package=pkg,
        speed=speed,
        ise_arch=row["ise_arch"],
        xst_guide=row["xst_guide"],
    )


def normalize_signal_name(name: str) -> str:
    """Normalize HDL/UCF/PAD bus index notation (led[0] <-> led<0>) to lowercase."""
    cleaned = name.strip().strip('"').strip("'")
    cleaned = re.sub(r"\[(\d+)\]", r"<\1>", cleaned)
    return cleaned.lower()


@dataclass(frozen=True)
class UcfSummary:
    pins: dict[str, str]         # normalized signal -> uppercase pin site
    raw_names: dict[str, str]    # normalized signal -> original UCF signal name
    iostandards: dict[str, str]  # normalized signal -> uppercase IOSTANDARD (optional)
    has_timespec: bool


NET_STMT_RE = re.compile(
    r'^NET\s+(?:"([^"]+)"|\'([^\']+)\'|([^\s=;,]+))\s+(.+)$',
    re.IGNORECASE,
)
LOC_ATTR_RE = re.compile(
    r'\bLOC\s*=\s*(?:"([^"]+)"|\'([^\']+)\'|([^\s|,;]+))',
    re.IGNORECASE,
)
IOSTD_ATTR_RE = re.compile(
    r'\bIOSTANDARD\s*=\s*(?:"([^"]+)"|\'([^\']+)\'|([^\s|,;]+))',
    re.IGNORECASE,
)
TIMESPEC_RE = re.compile(r"^TIMESPEC\b", re.IGNORECASE)
PERIOD_RE = re.compile(r"\bPERIOD\b", re.IGNORECASE)


def parse_ucf(text: str) -> UcfSummary:
    """Parse and validate a Xilinx ISE User Constraints File (.ucf)."""
    if "\x00" in text:
        raise ValueError("UCF file contains NUL bytes")

    # Strip '#' comments line-by-line (preserving statement boundaries).
    stripped_lines: list[str] = []
    for line in text.splitlines():
        code = line.split("#", 1)[0].strip()
        if code:
            stripped_lines.append(code)

    joined = " ".join(stripped_lines).strip()
    if not joined:
        raise ValueError("UCF file is empty; provide explicit NET ... LOC = ... pin constraints")
    if not joined.endswith(";"):
        raise ValueError("UCF file has an unterminated statement (missing trailing ';')")

    statements = [s.strip() for s in joined.split(";") if s.strip()]
    pins: dict[str, str] = {}
    raw_names: dict[str, str] = {}
    iostandards: dict[str, str] = {}
    pin_owners: dict[str, str] = {}
    has_timespec = False

    for idx, stmt in enumerate(statements, 1):
        if TIMESPEC_RE.match(stmt):
            has_timespec = True
            continue
        net_match = NET_STMT_RE.match(stmt)
        if not net_match:
            # Allow other standard UCF directives (e.g. INST, PIN, CONFIG, TIMEGRP)
            head = stmt.split(None, 1)[0].upper()
            if head in {"INST", "PIN", "CONFIG", "TIMEGRP", "OFFSET", "SYSTEM_JITTER", "TEMPERATURE", "VOLTAGE"}:
                if head == "OFFSET":
                    has_timespec = True
                continue
            raise ValueError(f"UCF statement {idx}: unrecognized directive {head!r}")

        sig_raw = net_match.group(1) or net_match.group(2) or net_match.group(3)
        attrs = net_match.group(4)
        if PERIOD_RE.search(attrs):
            has_timespec = True

        norm = normalize_signal_name(sig_raw)
        loc_match = LOC_ATTR_RE.search(attrs)
        if loc_match:
            site = (loc_match.group(1) or loc_match.group(2) or loc_match.group(3)).strip().upper()
            if not PIN_SITE_RE.fullmatch(site):
                raise ValueError(f"UCF statement {idx}: invalid pin site {site!r} for net {sig_raw!r}")
            if norm in pins:
                raise ValueError(f"UCF statement {idx}: duplicate LOC assignment for net {sig_raw!r}")
            if site in pin_owners:
                raise ValueError(
                    f"UCF statement {idx}: duplicate pin {site!r} assigned to both "
                    f"{pin_owners[site]!r} and {sig_raw!r}"
                )
            pins[norm] = site
            raw_names[norm] = sig_raw
            pin_owners[site] = sig_raw

        iostd_match = IOSTD_ATTR_RE.search(attrs)
        if iostd_match:
            std = (iostd_match.group(1) or iostd_match.group(2) or iostd_match.group(3)).strip().upper()
            iostandards[norm] = std

    if not pins:
        raise ValueError("UCF file contains no NET ... LOC = ... pin assignments")

    return UcfSummary(pins=pins, raw_names=raw_names, iostandards=iostandards, has_timespec=has_timespec)


def _find_tool_in_dir(bin_dir: Path, name: str) -> Path | None:
    candidates = [name]
    if os.name == "nt":
        candidates = [f"{name}.exe", f"{name}.cmd", f"{name}.bat", name]
    for cand in candidates:
        path = bin_dir / cand
        if path.is_file():
            return path.resolve()
    return None


def resolve_ise_tools(ise_bin: Path | None) -> dict[str, Path]:
    """Locate all 6 required Xilinx ISE executables."""
    search_dir: Path | None = None
    if ise_bin is not None:
        search_dir = ise_bin
        if not search_dir.is_dir():
            raise ValueError(f"--ise-bin directory does not exist: {search_dir}")
    elif os.environ.get("ISE_BIN"):
        search_dir = Path(os.environ["ISE_BIN"])
        if not search_dir.is_dir():
            raise ValueError(f"ISE_BIN directory does not exist: {search_dir}")
    elif os.environ.get("XILINX"):
        xilinx_root = Path(os.environ["XILINX"])
        subdirs = ["bin/nt64", "bin/nt", "bin/lin64", "bin/lin"] if os.name == "nt" else ["bin/lin64", "bin/lin"]
        for sub in subdirs:
            cand = xilinx_root / sub
            if cand.is_dir():
                search_dir = cand
                break

    tools: dict[str, Path] = {}
    missing: list[str] = []
    for tool in REQUIRED_TOOLS:
        found: Path | None = None
        if search_dir is not None:
            found = _find_tool_in_dir(search_dir, tool)
        else:
            located = shutil.which(tool)
            if located:
                found = Path(located).resolve()
        if found is None:
            missing.append(tool)
        else:
            tools[tool] = found

    if missing:
        where = str(search_dir) if search_dir is not None else "PATH (or ISE_BIN / XILINX)"
        raise ValueError(
            f"Missing required Xilinx ISE executable(s) ({', '.join(missing)}) in {where}. "
            "Install Xilinx ISE 14.7 and pass --ise-bin <ISE/bin/nt64|lin64>."
        )
    return tools


def generate_xst_files(work: Path, part: IsePart, top: str, staged_sources: list[tuple[str, str]]) -> tuple[Path, Path]:
    """Generate XST .prj project file and .xst synthesis script (UG627 / UG687)."""
    prj_lines = [f'{lang} work "{filename}"' for lang, filename in staged_sources]
    prj_path = work / "design.prj"
    prj_path.write_text("\n".join(prj_lines) + "\n", encoding="ascii")

    (work / "xst" / "projnav.tmp").mkdir(parents=True, exist_ok=True)
    xst_lines = [
        'set -tmpdir "xst/projnav.tmp"',
        'set -xsthdpdir "xst"',
        "run",
        "-ifn design.prj",
        "-ifmt mixed",
        "-ofn design",
        "-ofmt NGC",
        f"-p {part.canonical}",
        f"-top {top}",
        "-opt_mode Speed",
        "-opt_level 1",
    ]
    xst_path = work / "design.xst"
    xst_path.write_text("\n".join(xst_lines) + "\n", encoding="ascii")
    return prj_path, xst_path


def build_pipeline_commands(
    tools: dict[str, Path],
    part: IsePart,
    effort: str,
) -> list[tuple[str, list[str]]]:
    """Construct the 6-stage UG628 ISE command-line pipeline."""
    return [
        ("xst", [str(tools["xst"]), "-ifn", "design.xst", "-ofn", "design.syr"]),
        (
            "ngdbuild",
            [
                str(tools["ngdbuild"]),
                "-dd",
                "_ngo",
                "-nt",
                "timestamp",
                "-uc",
                "design.ucf",
                "-p",
                part.canonical,
                "design.ngc",
                "design.ngd",
            ],
        ),
        (
            "map",
            [
                str(tools["map"]),
                "-p",
                part.canonical,
                "-w",
                "-ol",
                effort,
                "-o",
                "design_map.ncd",
                "design.ngd",
                "design.pcf",
            ],
        ),
        (
            "par",
            [
                str(tools["par"]),
                "-w",
                "-ol",
                effort,
                "design_map.ncd",
                "design.ncd",
                "design.pcf",
            ],
        ),
        (
            "trce",
            [
                str(tools["trce"]),
                "-v",
                "3",
                "-o",
                "design.twr",
                "design.ncd",
                "design.pcf",
            ],
        ),
        (
            "bitgen",
            [
                str(tools["bitgen"]),
                "-w",
                "design.ncd",
                "design.bit",
                "design.pcf",
            ],
        ),
    ]


def validate_syr(text: str) -> None:
    match = re.search(r"Number of errors\s*:\s*(\d+)", text, re.IGNORECASE)
    if match and int(match.group(1)) != 0:
        raise ValueError(f"XST synthesis report contains {match.group(1)} error(s)")
    if re.search(r"^ERROR:", text, re.MULTILINE):
        raise ValueError("XST synthesis report contains ERROR lines")


def validate_bld(text: str) -> None:
    match = re.search(r"Number of errors\s*:\s*(\d+)", text, re.IGNORECASE)
    if not match:
        raise ValueError("NGDBuild report (.bld) is missing 'Number of errors' summary")
    if int(match.group(1)) != 0:
        raise ValueError(f"NGDBuild reported {match.group(1)} error(s)")


def validate_mrp(text: str, part: IsePart, expected_pin_count: int) -> dict[str, str]:
    """Validate MAP report (.mrp) target device/package/speed and bonded IOB count."""
    dev_m = re.search(r"Target Device\s*:\s*(\S+)", text, re.IGNORECASE)
    pkg_m = re.search(r"Target Package\s*:\s*(\S+)", text, re.IGNORECASE)
    spd_m = re.search(r"Target Speed\s*:\s*(\S+)", text, re.IGNORECASE)
    if not (dev_m and pkg_m and spd_m):
        raise ValueError("MAP report (.mrp) is missing Target Device/Package/Speed header")

    rep_dev = dev_m.group(1).strip().lower()
    rep_pkg = pkg_m.group(1).strip().lower()
    rep_spd = spd_m.group(1).strip().lower()
    if not rep_spd.startswith("-"):
        rep_spd = f"-{rep_spd}"

    if rep_dev != part.device or rep_pkg != part.package or rep_spd != part.speed:
        raise ValueError(
            f"MAP target mismatch: expected {part.device}/{part.package}/{part.speed}, "
            f"got {rep_dev}/{rep_pkg}/{rep_spd}"
        )

    err_m = re.search(r"Number of errors\s*:\s*(\d+)", text, re.IGNORECASE)
    if err_m and int(err_m.group(1)) != 0:
        raise ValueError(f"MAP report contains {err_m.group(1)} error(s)")

    iob_m = re.search(r"Number of bonded IOBs\s*:\s*([\d,]+)\s+out of\s+([\d,]+)", text, re.IGNORECASE)
    if not iob_m:
        raise ValueError("MAP report (.mrp) is missing 'Number of bonded IOBs' summary")
    used_iobs = int(iob_m.group(1).replace(",", ""))
    if used_iobs != expected_pin_count:
        raise ValueError(
            f"Bonded IOB count ({used_iobs}) does not match UCF LOC pin count ({expected_pin_count}); "
            "every top-level port bit must have an explicit LOC pin assignment"
        )
    return {
        "target_device": rep_dev,
        "target_package": rep_pkg,
        "target_speed": rep_spd,
        "bonded_iobs": str(used_iobs),
    }


def validate_par(text: str, unroutes_path: Path | None = None) -> None:
    if unroutes_path is not None and unroutes_path.is_file():
        unroutes_text = unroutes_path.read_text(errors="replace").strip()
        if unroutes_text and not re.search(r"All signals are completely routed", unroutes_text, re.IGNORECASE):
            raise ValueError("PAR .unroutes file reports unrouted or partially routed signals")
    if re.search(r"WARNING:Par:100|Design is not completely routed", text, re.IGNORECASE):
        raise ValueError("PAR reported unrouted signals (Design is not completely routed)")
    unrouted_m = re.search(r"Number of Unrouted\s*:\s*(\d+)", text, re.IGNORECASE)
    if unrouted_m and int(unrouted_m.group(1)) != 0:
        raise ValueError(f"PAR reported {unrouted_m.group(1)} unrouted net(s)")
    if not re.search(r"All signals are completely routed", text, re.IGNORECASE):
        raise ValueError("PAR report (.par) did not confirm 'All signals are completely routed'")


def validate_pad_csv(text: str, ucf: UcfSummary) -> dict[str, str]:
    """Validate PAR _pad.csv report: every used signal is LOCATED on its exact UCF pin."""
    header: list[str] | None = None
    fitted: dict[str, str] = {}
    fitted_iostd: dict[str, str] = {}

    for row in csv.reader(text.splitlines()):
        if not row or all(not c.strip() for c in row):
            continue
        cells = [c.strip() for c in row]
        if header is None:
            if len(cells) >= 3 and cells[0].lower() == "pin number" and cells[1].lower() == "signal name":
                header = [c.lower() for c in cells]
            continue
        if len(cells) < 3:
            continue
        pin_num = cells[0].upper()
        sig_name = cells[1]
        pin_usage = cells[2].upper() if len(cells) > 2 else ""
        if not sig_name or pin_usage in {"UNUSED", "GND", "VCC", "VCCAUX", "VCCINT", "VCCO", "NC"}:
            continue

        norm = normalize_signal_name(sig_name)
        constraint_idx = next((i for i, h in enumerate(header) if "constraint" in h), None)
        iostd_idx = next((i for i, h in enumerate(header) if "io standard" in h or "iostandard" in h), None)

        if constraint_idx is not None and constraint_idx < len(cells):
            constraint_val = cells[constraint_idx].upper()
            if constraint_val != "LOCATED":
                raise ValueError(
                    f"Pad report shows signal {sig_name!r} on pin {pin_num} with constraint "
                    f"{constraint_val!r} instead of 'LOCATED'"
                )
        if norm in fitted:
            raise ValueError(f"Pad report lists duplicate signal {sig_name!r}")
        fitted[norm] = pin_num
        if iostd_idx is not None and iostd_idx < len(cells) and cells[iostd_idx]:
            fitted_iostd[norm] = cells[iostd_idx].upper()

    if header is None:
        raise ValueError("Pad report (_pad.csv) is missing expected 'Pin Number,Signal Name,...' header")
    if fitted != ucf.pins:
        raise ValueError(
            f"Fitted pin assignments in _pad.csv ({fitted}) do not match UCF LOC constraints ({ucf.pins})"
        )
    for sig, req_std in ucf.iostandards.items():
        if sig in fitted_iostd and fitted_iostd[sig] != req_std:
            raise ValueError(
                f"IOSTANDARD mismatch on {ucf.raw_names.get(sig, sig)!r}: "
                f"UCF requested {req_std}, PAR reported {fitted_iostd[sig]}"
            )
    return fitted


def validate_twr(text: str, part: IsePart, ucf: UcfSummary) -> dict[str, object]:
    """Validate TRACE timing report (.twr) part header and 0 timing errors."""
    dps_m = re.search(r"Device,package,speed:\s*([a-z0-9]+),([a-z0-9]+),(-?[a-z0-9]+)", text, re.IGNORECASE)
    if dps_m:
        r_dev = dps_m.group(1).lower()
        r_pkg = dps_m.group(2).lower()
        r_spd = dps_m.group(3).lower()
        if not r_spd.startswith("-"):
            r_spd = f"-{r_spd}"
        if r_dev != part.device or r_pkg != part.package or r_spd != part.speed:
            raise ValueError(
                f"TRACE timing report part mismatch: expected {part.device},{part.package},{part.speed}, "
                f"got {r_dev},{r_pkg},{r_spd}"
            )

    err_m = re.search(r"(\d+)\s+timing errors?\s+detected", text, re.IGNORECASE)
    if not err_m:
        err_m = re.search(r"Timing errors:\s*(\d+)", text, re.IGNORECASE)
    if not err_m:
        raise ValueError("TRACE report (.twr) is missing timing error count summary")
    timing_errors = int(err_m.group(1))
    if timing_errors != 0:
        raise ValueError(f"TRACE timing analysis failed with {timing_errors} timing error(s)")

    all_met = bool(re.search(r"All constraints were met", text, re.IGNORECASE))
    if ucf.has_timespec and not all_met:
        raise ValueError("UCF includes timing constraints, but TRACE did not report 'All constraints were met'")
    return {"timing_errors": timing_errors, "all_constraints_met": all_met}


def validate_bgn(text: str) -> None:
    drc_m = re.search(r"DRC detected\s+(\d+)\s+error", text, re.IGNORECASE)
    if not drc_m:
        raise ValueError("BitGen report (.bgn) is missing 'DRC detected <N> error(s)' confirmation")
    if int(drc_m.group(1)) != 0:
        raise ValueError(f"BitGen DRC failed with {drc_m.group(1)} error(s)")
    if re.search(r"^ERROR:", text, re.MULTILINE):
        raise ValueError("BitGen report (.bgn) contains ERROR lines")


def parse_and_validate_bitstream(data: bytes, part: IsePart) -> dict[str, object]:
    """Parse Xilinx .bit TLV header (fields a-e) and validate part match and sync word."""
    if len(data) < len(BIT_HEADER_MAGIC) + 16:
        raise ValueError("Bitstream design.bit is empty or too short for a Xilinx .bit header")
    if not data.startswith(BIT_HEADER_MAGIC):
        raise ValueError("Bitstream design.bit does not start with Xilinx .bit header magic bytes")

    pos = len(BIT_HEADER_MAGIC)
    fields: dict[str, str] = {}
    payload: bytes | None = None

    while pos < len(data):
        key = chr(data[pos])
        pos += 1
        if key in {"a", "b", "c", "d"}:
            if pos + 2 > len(data):
                raise ValueError(f"Truncated .bit header length for field {key!r}")
            length = struct.unpack(">H", data[pos:pos + 2])[0]
            pos += 2
            if pos + length > len(data):
                raise ValueError(f"Truncated .bit header value for field {key!r}")
            raw_val = data[pos:pos + length]
            pos += length
            fields[key] = raw_val.rstrip(b"\x00").decode("ascii", errors="replace")
        elif key == "e":
            if pos + 4 > len(data):
                raise ValueError("Truncated .bit payload length in field 'e'")
            payload_len = struct.unpack(">I", data[pos:pos + 4])[0]
            pos += 4
            payload = data[pos:]
            if payload_len == 0 or len(payload) != payload_len:
                raise ValueError(
                    f"Bitstream payload length mismatch: field 'e' declares {payload_len} bytes, "
                    f"file contains {len(payload)} bytes"
                )
            break
        else:
            raise ValueError(f"Unexpected Xilinx .bit header field key {key!r}")

    for req_key in ("a", "b", "c", "d"):
        if not fields.get(req_key):
            raise ValueError(f"Bitstream design.bit header is missing required field {req_key!r}")
    if payload is None:
        raise ValueError("Bitstream design.bit is missing field 'e' payload section")

    # BitGen writes part field 'b' without leading 'xc' (e.g. '6slx9tqg144'),
    # though some tools include 'xc' or a hyphenated speed suffix. Normalize safely.
    raw_part = fields["b"].strip().lower()
    base_part = raw_part.split("-", 1)[0]
    expected_full = part.device_package               # e.g. xc6slx9tqg144
    expected_short = expected_full[2:] if expected_full.startswith("xc") else expected_full
    if base_part not in {expected_full, expected_short}:
        raise ValueError(
            f"Bitstream header part mismatch: field 'b' is {fields['b']!r}, "
            f"expected {expected_short!r} (or {expected_full!r})"
        )

    if BIT_SYNC_WORD not in payload:
        raise ValueError("Bitstream payload does not contain Xilinx configuration sync word 0xAA995566")

    return {
        "design_name": fields["a"],
        "bit_part": fields["b"],
        "build_date": fields["c"],
        "build_time": fields["d"],
        "payload_bytes": len(payload),
        "total_bytes": len(data),
    }


def _copy_if_exists(src: Path, dst: Path) -> None:
    if src.is_file():
        shutil.copyfile(src, dst)


def build(args: argparse.Namespace) -> dict[str, object]:
    part = parse_ise_part(args.device)
    if not IDENT_RE.fullmatch(args.top):
        raise ValueError(f"Use a simple HDL identifier for --top (got {args.top!r})")
    if not args.ucf.is_file():
        raise ValueError(f"UCF file does not exist: {args.ucf}")
    ucf = parse_ucf(args.ucf.read_text(encoding="utf-8-sig"))

    # Validate sources before resolving tools or creating --out.
    for src in args.source:
        if not src.is_file():
            raise ValueError(f"HDL source file does not exist: {src}")
        ext = src.suffix.lower()
        if ext == ".sv":
            raise ValueError(
                f"SystemVerilog source {src} is not supported by Xilinx ISE 14.7 XST; "
                "use Verilog-2001 (.v) or VHDL (.vhd/.vhdl)"
            )
        if ext not in SOURCE_TYPES:
            raise ValueError(
                f"Unsupported HDL source extension {src.suffix!r} for {src} "
                "(supported: .v, .vhd, .vhdl)"
            )

    out: Path = args.out
    if out.exists():
        raise ValueError(f"Output directory already exists (refusing to overwrite or reuse): {out}")

    tools = resolve_ise_tools(args.ise_bin)

    with tempfile.TemporaryDirectory(prefix="logicrook-ise-") as tmp:
        work = Path(tmp)
        staged_sources: list[tuple[str, str]] = []
        for idx, src in enumerate(args.source):
            ext = src.suffix.lower()
            staged_name = f"input{idx}{ext}"
            shutil.copyfile(src, work / staged_name)
            staged_sources.append((SOURCE_TYPES[ext], staged_name))

        shutil.copyfile(args.ucf, work / "design.ucf")
        generate_xst_files(work, part, args.top, staged_sources)
        commands = build_pipeline_commands(tools, part, args.effort)

        out.mkdir(parents=True, exist_ok=False)
        log_path = out / "build.log"
        stage_records: list[dict[str, object]] = []

        try:
            with log_path.open("wb") as log:
                for stage, cmd in commands:
                    banner = f"\n=== STAGE: {stage} ===\nCMD: {' '.join(cmd)}\n".encode("utf-8")
                    log.write(banner)
                    log.flush()
                    proc = subprocess.run(cmd, cwd=work, stdout=log, stderr=subprocess.STDOUT)
                    stage_records.append({"stage": stage, "command": cmd, "returncode": proc.returncode})
                    if proc.returncode != 0:
                        raise ValueError(
                            f"ISE stage '{stage}' failed with exit code {proc.returncode}. See {log_path}"
                        )

            # Validate every stage's generated files and reports strictly.
            if not (work / "design.ngc").is_file() or (work / "design.ngc").stat().st_size == 0:
                raise ValueError("XST did not produce a non-empty design.ngc netlist")
            if not (work / "design.syr").is_file():
                raise ValueError("XST did not produce design.syr report")
            validate_syr((work / "design.syr").read_text(errors="replace"))

            if not (work / "design.ngd").is_file() or (work / "design.ngd").stat().st_size == 0:
                raise ValueError("NGDBuild did not produce a non-empty design.ngd database")
            if not (work / "design.bld").is_file():
                raise ValueError("NGDBuild did not produce design.bld report")
            validate_bld((work / "design.bld").read_text(errors="replace"))

            mrp_path = work / "design_map.mrp"
            if not mrp_path.is_file():
                mrp_path = work / "design.mrp"
            if not mrp_path.is_file():
                raise ValueError("MAP did not produce design_map.mrp report")
            mrp_info = validate_mrp(mrp_path.read_text(errors="replace"), part, len(ucf.pins))

            if not (work / "design.ncd").is_file() or (work / "design.ncd").stat().st_size == 0:
                raise ValueError("PAR did not produce a non-empty routed design.ncd")
            if not (work / "design.par").is_file():
                raise ValueError("PAR did not produce design.par report")
            validate_par((work / "design.par").read_text(errors="replace"), work / "design.unroutes")

            pad_csv = work / "design_pad.csv"
            if not pad_csv.is_file():
                raise ValueError("PAR did not produce design_pad.csv pinout report")
            fitted_pins = validate_pad_csv(pad_csv.read_text(errors="replace"), ucf)

            if not (work / "design.twr").is_file():
                raise ValueError("TRACE did not produce design.twr timing report")
            twr_info = validate_twr((work / "design.twr").read_text(errors="replace"), part, ucf)

            if not (work / "design.bgn").is_file():
                raise ValueError("BitGen did not produce design.bgn report")
            validate_bgn((work / "design.bgn").read_text(errors="replace"))

            bit_src = work / "design.bit"
            if not bit_src.is_file():
                raise ValueError("BitGen did not produce design.bit")
            bit_info = parse_and_validate_bitstream(bit_src.read_bytes(), part)

        finally:
            # Copy reports/scripts for diagnostics even on failure, NEVER design.bit here.
            for fname in (
                "design.prj",
                "design.xst",
                "design.ucf",
                "design.syr",
                "design.bld",
                "design_map.mrp",
                "design.mrp",
                "design.par",
                "design_pad.csv",
                "design.pad",
                "design.unroutes",
                "design.twr",
                "design.bgn",
            ):
                _copy_if_exists(work / fname, out / fname)

        # Export design.bit ONLY after every stage and check succeeded.
        bit_dst = out / "design.bit"
        with bit_src.open("rb") as src_fp, bit_dst.open("xb") as dst_fp:
            try:
                shutil.copyfileobj(src_fp, dst_fp)
                dst_fp.flush()
            except BaseException:
                dst_fp.close()
                bit_dst.unlink(missing_ok=True)
                raise

        summary: dict[str, object] = {
            "status": "unverified",
            "verified_on_hardware": False,
            "family": part.family,
            "ise_arch": part.ise_arch,
            "xst_guide": part.xst_guide,
            "canonical_part": part.canonical,
            "top": args.top,
            "effort": args.effort,
            "ucf_pin_count": len(ucf.pins),
            "ucf_has_timespec": ucf.has_timespec,
            "fitted_pins": fitted_pins,
            "map_summary": mrp_info,
            "timing_summary": twr_info,
            "bitstream": bit_info,
            "stages": stage_records,
        }
        (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    timing_note = (
        "All UCF timing constraints met."
        if ucf.has_timespec
        else "WARNING: UCF had no TIMESPEC/PERIOD timing constraints; timing closure is unverified."
    )
    print(
        f"Unverified Xilinx ISE bitstream: {out / 'design.bit'} "
        f"(part {part.canonical}, {part.family}). {timing_note} "
        "Review build.log, .syr, .mrp, .par, _pad.csv, .twr, .bgn, and board wiring before programming hardware."
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--device",
        required=True,
        help="Full ISE 14.7 part number (e.g. xc6slx9-2-tqg144, xc3s500e-4-fg320, xc5vlx50-1-ff676)",
    )
    parser.add_argument("--top", required=True, help="Top-level HDL module/entity name")
    parser.add_argument(
        "--source",
        type=Path,
        action="append",
        required=True,
        help="Standalone .v, .vhd, or .vhdl source file (repeatable in compilation order)",
    )
    parser.add_argument("--ucf", type=Path, required=True, help="Xilinx ISE User Constraints File (.ucf)")
    parser.add_argument("--out", type=Path, required=True, help="New output directory (must not exist)")
    parser.add_argument(
        "--ise-bin",
        type=Path,
        default=None,
        help="Directory containing Xilinx ISE binaries (or set ISE_BIN / XILINX env var, or put on PATH)",
    )
    parser.add_argument(
        "--effort",
        choices=("std", "high"),
        default="high",
        help="Implementation effort level passed to map/par (-ol, default: high)",
    )
    try:
        build(parser.parse_args(argv))
    except (OSError, ValueError) as error:
        sys.exit(f"ISE build failed: {error}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
