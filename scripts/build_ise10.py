#!/usr/bin/env python3
"""Experimental opt-in Xilinx ISE 10.1 bitstream flow for pre-ISE-11 FPGAs.

Targets ONLY the 57 legacy Xilinx devices across the 6 families dropped after
ISE 10.1 (Virtex-II Pro, Virtex-II, Virtex-E, Spartan-IIE, Virtex, Spartan-II).
Never programs hardware, never distributes Xilinx ISE files, and refuses to
silently pass legacy parts to ISE 11-14 toolchains. Requires a separate
user-installed Xilinx ISE 10.1 (e.g. 10.1.03) toolchain (xst, ngdbuild, map,
par, trce, bitgen).
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import build_ise

ROOT = build_ise.ROOT
ISE10_CATALOG = ROOT / "lib" / "ise10_devices.tsv"
ISE14_CATALOG = build_ise.ISE_CATALOG
XILINX_CATALOG = build_ise.XILINX_CATALOG

# Re-export shared constants and helpers from build_ise to avoid duplication.
IsePart = build_ise.IsePart
UcfSummary = build_ise.UcfSummary
SOURCE_TYPES = build_ise.SOURCE_TYPES
VIVADO_FAMILIES = build_ise.VIVADO_FAMILIES
PRE_ISE11_FAMILIES = build_ise.PRE_ISE11_FAMILIES
REQUIRED_TOOLS = build_ise.REQUIRED_TOOLS
IDENT_RE = build_ise.IDENT_RE
PACKAGE_RE = build_ise.PACKAGE_RE
BIT_HEADER_MAGIC = build_ise.BIT_HEADER_MAGIC
BIT_SYNC_WORD = build_ise.BIT_SYNC_WORD

RELEASE_BANNER_RE = re.compile(r"\bRelease\s+([0-9]+(?:\.[0-9]+)*[a-z]?)\b", re.IGNORECASE)
MRP_IOB_RE = re.compile(
    r"Number of (?:bonded|External) IOBs\s*:\s*([\d,]+)\s+out of\s+([\d,]+)",
    re.IGNORECASE,
)


def load_ise10_catalog(path: Path = ISE10_CATALOG) -> dict[str, dict[str, str]]:
    """Load the 57-device pre-ISE-11 catalog (reusing build_ise TSV loader)."""
    return build_ise.load_ise_catalog(path)


def parse_ise10_part(raw: str) -> IsePart:
    """Validate and normalize a full Xilinx ISE 10.1 part string (fail closed)."""
    ise10_catalog = load_ise10_catalog()
    ise14_catalog = build_ise.load_ise_catalog(ISE14_CATALOG)
    all_xilinx = build_ise.load_xilinx_families(XILINX_CATALOG)
    known_devices = sorted(all_xilinx.keys(), key=len, reverse=True)

    lower = raw.strip().lower()
    if lower in all_xilinx and lower not in ise10_catalog:
        fam = all_xilinx[lower]
        if fam in VIVADO_FAMILIES:
            raise ValueError(
                f"Device {raw!r} ({fam}) is a 7-series/UltraScale family; "
                "use the Vivado flow instead of legacy ISE 10.1"
            )
        if lower in ise14_catalog:
            raise ValueError(
                f"Device {raw!r} ({fam}) is supported by ISE 14.7; "
                "use scripts/build_ise.py instead of legacy ISE 10.1"
            )

    if lower in ise10_catalog:
        raise ValueError(
            f"Bare device {raw!r} is not a full ISE 10.1 part; specify device, package, and speed "
            f"(for example {lower}-5-tq144 or {lower}-6-ff896)"
        )

    dev, pkg, speed = build_ise._split_part_tokens(raw, known_devices)

    if dev not in ise10_catalog:
        if dev in all_xilinx:
            fam = all_xilinx[dev]
            if fam in VIVADO_FAMILIES:
                raise ValueError(
                    f"Device {dev.upper()} ({fam}) is not supported by legacy ISE 10.1; "
                    "use the Vivado flow"
                )
            if dev in ise14_catalog:
                raise ValueError(
                    f"Device {dev.upper()} ({fam}) is supported by ISE 14.7; "
                    "use scripts/build_ise.py instead of this ISE 10.1 backend"
                )
        raise ValueError(
            f"Unsupported or unknown Xilinx device {dev.upper()!r}: "
            "must be a pre-ISE-11 device listed in lib/ise10_devices.tsv"
        )

    row = ise10_catalog[dev]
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
            f"Package prefix {pkg_prefix!r} ({pkg}) is not recognized for {row['family']} {dev.upper()} "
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


def resolve_ise10_tools(ise_bin: Path | None) -> dict[str, Path]:
    """Locate all 6 required Xilinx ISE 10.1 executables."""
    search_dir: Path | None = None
    if ise_bin is not None:
        search_dir = ise_bin
        if not search_dir.is_dir():
            raise ValueError(f"--ise-bin directory does not exist: {search_dir}")
    elif os.environ.get("ISE10_BIN"):
        search_dir = Path(os.environ["ISE10_BIN"])
        if not search_dir.is_dir():
            raise ValueError(f"ISE10_BIN directory does not exist: {search_dir}")
    elif os.environ.get("ISE_BIN"):
        search_dir = Path(os.environ["ISE_BIN"])
        if not search_dir.is_dir():
            raise ValueError(f"ISE_BIN directory does not exist: {search_dir}")
    elif os.environ.get("XILINX"):
        xilinx_root = Path(os.environ["XILINX"])
        # ISE 10.1 shipped primarily as 32-bit (nt/lin) with optional 64-bit (nt64/lin64).
        subdirs = ["bin/nt", "bin/nt64", "bin/lin", "bin/lin64"] if os.name == "nt" else ["bin/lin", "bin/lin64"]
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
            found = build_ise._find_tool_in_dir(search_dir, tool)
        else:
            located = shutil.which(tool)
            if located:
                found = Path(located).resolve()
        if found is None:
            missing.append(tool)
        else:
            tools[tool] = found

    if missing:
        where = str(search_dir) if search_dir is not None else "PATH (or ISE10_BIN / ISE_BIN / XILINX)"
        raise ValueError(
            f"Missing required Xilinx ISE 10.1 executable(s) ({', '.join(missing)}) in {where}. "
            "Install Xilinx ISE 10.1 (e.g. 10.1.03) and pass --ise-bin <ISE10.1/bin/nt|nt64|lin|lin64>."
        )
    return tools


def build_ise10_pipeline_commands(
    tools: dict[str, Path],
    part: IsePart,
    effort: str,
) -> list[tuple[str, list[str]]]:
    """Construct the 6-stage ISE 10.1 Development System Reference Guide pipeline.

    Unlike ISE 14.7, ISE 10.1 `map -ol` requires timing-driven packing (`-timing`),
    which is unsupported on original Virtex, Virtex-E, Spartan-II, and Spartan-IIE
    families. Therefore `map` omits `-ol` and `-timing`, while `par` receives `-ol`.
    """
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


def validate_ise10_release(text: str, stage: str) -> str:
    """Ensure every ISE report comes from Xilinx ISE 10.1 (refuse ISE 11-14)."""
    match = RELEASE_BANNER_RE.search(text)
    if not match:
        raise ValueError(
            f"ISE 10.1 release banner ('Release 10.1...') is missing from {stage} report; "
            "refusing unverified toolchain output"
        )
    release = match.group(1)
    if not release.startswith("10.1"):
        raise ValueError(
            f"Detected Xilinx ISE Release {release} in {stage} report; "
            "Xilinx ISE 10.1 is required for pre-ISE-11 devices (ISE 11+ dropped support)"
        )
    return release


def validate_ise10_mrp(text: str, part: IsePart, expected_pin_count: int) -> dict[str, str]:
    """Validate ISE 10.1 MAP report (.mrp), accepting both External and bonded IOB wording."""
    validate_ise10_release(text, "map")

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

    iob_m = MRP_IOB_RE.search(text)
    if not iob_m:
        raise ValueError(
            "MAP report (.mrp) is missing 'Number of bonded IOBs' / 'Number of External IOBs' summary"
        )
    used_iobs = int(iob_m.group(1).replace(",", ""))
    if used_iobs != expected_pin_count:
        raise ValueError(
            f"IOB count ({used_iobs}) does not match UCF LOC pin count ({expected_pin_count}); "
            "every top-level port bit must have an explicit LOC pin assignment"
        )
    return {
        "target_device": rep_dev,
        "target_package": rep_pkg,
        "target_speed": rep_spd,
        "bonded_iobs": str(used_iobs),
    }


def build(args: argparse.Namespace) -> dict[str, object]:
    part = parse_ise10_part(args.device)
    if not IDENT_RE.fullmatch(args.top):
        raise ValueError(f"Use a simple HDL identifier for --top (got {args.top!r})")
    if not args.ucf.is_file():
        raise ValueError(f"UCF file does not exist: {args.ucf}")
    ucf = build_ise.parse_ucf(args.ucf.read_text(encoding="utf-8-sig"))

    # Validate sources before resolving tools or creating --out.
    for src in args.source:
        if not src.is_file():
            raise ValueError(f"HDL source file does not exist: {src}")
        ext = src.suffix.lower()
        if ext == ".sv":
            raise ValueError(
                f"SystemVerilog source {src} is not supported by Xilinx ISE 10.1 XST; "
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

    tools = resolve_ise10_tools(args.ise_bin)

    with tempfile.TemporaryDirectory(prefix="logicrook-ise10-") as tmp:
        work = Path(tmp)
        staged_sources: list[tuple[str, str]] = []
        for idx, src in enumerate(args.source):
            ext = src.suffix.lower()
            staged_name = f"input{idx}{ext}"
            shutil.copyfile(src, work / staged_name)
            staged_sources.append((SOURCE_TYPES[ext], staged_name))

        shutil.copyfile(args.ucf, work / "design.ucf")
        build_ise.generate_xst_files(work, part, args.top, staged_sources)
        commands = build_ise10_pipeline_commands(tools, part, args.effort)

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
                            f"ISE 10.1 stage '{stage}' failed with exit code {proc.returncode}. See {log_path}"
                        )

            # Validate every stage's outputs, reports, and ISE 10.1 release banners strictly.
            if not (work / "design.ngc").is_file() or (work / "design.ngc").stat().st_size == 0:
                raise ValueError("XST did not produce a non-empty design.ngc netlist")
            if not (work / "design.syr").is_file():
                raise ValueError("XST did not produce design.syr report")
            syr_text = (work / "design.syr").read_text(errors="replace")
            ise_release = validate_ise10_release(syr_text, "xst")
            build_ise.validate_syr(syr_text)

            if not (work / "design.ngd").is_file() or (work / "design.ngd").stat().st_size == 0:
                raise ValueError("NGDBuild did not produce a non-empty design.ngd database")
            if not (work / "design.bld").is_file():
                raise ValueError("NGDBuild did not produce design.bld report")
            bld_text = (work / "design.bld").read_text(errors="replace")
            validate_ise10_release(bld_text, "ngdbuild")
            build_ise.validate_bld(bld_text)

            mrp_path = work / "design_map.mrp"
            if not mrp_path.is_file():
                mrp_path = work / "design.mrp"
            if not mrp_path.is_file():
                raise ValueError("MAP did not produce design_map.mrp report")
            mrp_info = validate_ise10_mrp(mrp_path.read_text(errors="replace"), part, len(ucf.pins))

            if not (work / "design.ncd").is_file() or (work / "design.ncd").stat().st_size == 0:
                raise ValueError("PAR did not produce a non-empty routed design.ncd")
            if not (work / "design.par").is_file():
                raise ValueError("PAR did not produce design.par report")
            par_text = (work / "design.par").read_text(errors="replace")
            validate_ise10_release(par_text, "par")
            build_ise.validate_par(par_text, work / "design.unroutes")

            pad_csv = work / "design_pad.csv"
            if not pad_csv.is_file():
                raise ValueError("PAR did not produce design_pad.csv pinout report")
            fitted_pins = build_ise.validate_pad_csv(pad_csv.read_text(errors="replace"), ucf)

            if not (work / "design.twr").is_file():
                raise ValueError("TRACE did not produce design.twr timing report")
            twr_text = (work / "design.twr").read_text(errors="replace")
            validate_ise10_release(twr_text, "trce")
            twr_info = build_ise.validate_twr(twr_text, part, ucf)

            if not (work / "design.bgn").is_file():
                raise ValueError("BitGen did not produce design.bgn report")
            bgn_text = (work / "design.bgn").read_text(errors="replace")
            validate_ise10_release(bgn_text, "bitgen")
            build_ise.validate_bgn(bgn_text)

            bit_src = work / "design.bit"
            if not bit_src.is_file():
                raise ValueError("BitGen did not produce design.bit")
            bit_info = build_ise.parse_and_validate_bitstream(bit_src.read_bytes(), part)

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
                build_ise._copy_if_exists(work / fname, out / fname)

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
            "status": "experimental-unverified",
            "experimental": True,
            "verified_on_hardware": False,
            "toolchain": "xilinx-ise-10.1",
            "ise_release": ise_release,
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
        f"Experimental unverified Xilinx ISE 10.1 bitstream: {out / 'design.bit'} "
        f"(part {part.canonical}, {part.family}, ISE {ise_release}). {timing_note} "
        "Review build.log, .syr, .mrp, .par, _pad.csv, .twr, .bgn, and board wiring before programming hardware."
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--device",
        required=True,
        help="Full ISE 10.1 part number (e.g. xc2s50-5-tq144, xc2s200e-6-pq208, xcv300-4-pq240, xc2v1000-4-fg456, xc2vp30-6-ff896)",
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
        help="Directory containing Xilinx ISE 10.1 binaries (or set ISE10_BIN / ISE_BIN / XILINX env var, or put on PATH)",
    )
    parser.add_argument(
        "--effort",
        choices=("std", "high"),
        default="high",
        help="Implementation effort level passed to par (-ol, default: high)",
    )
    try:
        build(parser.parse_args(argv))
    except (OSError, ValueError) as error:
        sys.exit(f"ISE 10.1 build failed: {error}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
