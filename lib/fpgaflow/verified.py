# SPDX-License-Identifier: MPL-2.0
"""Reuse a complete Linux CLI build in the same output directory.

The receipt is only a digest. Paths are selected by the engine, never supplied
by a cached report. A missing dependency, partial build or I/O error is a miss.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile


RECEIPT = ".fpgaflow-verified"
SETTINGS = set("""TOP DEVICE PACKAGE FREQ SRCS CLK FAMILY YFAM SPEED FLOW_PART FLOW_CLOCKS
                  FLOW_TARGET ICE_DEV ICE_LIB ICE_PART ICE_PKG ICE_TECH DIA_PART
                  CHECK_IGNORE CHECK_RST CHECK_RST_EVERY CHECK_PULSE_PERIOD CHECK_CYCLES""".split())
SIMPLE_SETTING = re.compile(r'''[A-Za-z_]\w*=(?:[\w.+:/-]*|"[\w.+=:/ -]*"|'[\w.+=:/ -]*')''')
EXTERNAL = re.compile(r"\$(?:readmem|sreadmem|fopen|system|value\$plusargs)|\x60include|__FILE__", re.I)


def digest_file(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a regular file")
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(262144), b""):
            digest.update(chunk)
    return digest.hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def installed(path, records, info=None):
    """Track the installed executables, libraries, scripts and device data."""
    if str(path) in records:
        return
    info = info or path.lstat()
    if stat.S_ISLNK(info.st_mode):
        resolved = path.resolve(strict=True)
        records[str(path)] = str(resolved)
        installed(resolved, records)
    elif stat.S_ISDIR(info.st_mode):
        records[str(path)] = "directory"
        with os.scandir(path) as entries:
            for child in entries:
                if child.name not in ("__pycache__", ".git") and not child.name.endswith(".pyc"):
                    installed(Path(child.path), records, child.stat(follow_symlinks=False))
    elif stat.S_ISREG(info.st_mode):
        records[str(path)] = (info.st_size, info.st_mtime_ns, info.st_mode)
    else:
        raise ValueError("missing installed dependency")


def key(root, table, directory, output, cfg, settings, tools, names):
    """Only self-contained projects with declarative configuration qualify."""
    if ("FPGAFLOW_NO_CACHE" in os.environ or os.environ.get("SYN_CACHE") == ""
            or any(os.environ.get(k) or cfg.get(k) for k in (
                "FPGAFLOW_GATE", "FORMAL_RERUN", "EQUIV_SH", "YOSYS_PRE", "SYNTH_EXTRA",
                "TB", "PORTFOLIO", "LARGE_SRC", "SERIES", "PNR_OPTS", "ROUTED", "SYNTH_JSON"))):
        return None
    root, project = Path(root), Path(directory)
    try:
        config = project / "design.cfg"
        for line in config.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                if line.partition("=")[0] not in SETTINGS or not SIMPLE_SETTING.fullmatch(line):
                    return None
        sources = {str(config): digest_file(config), str(table): digest_file(Path(table))}
        for name in cfg["SRCS"].split():
            if not re.fullmatch(r"[\w.+/-]+", name) or ".." in Path(name).parts or Path(name).is_absolute():
                return None
            path = project / name
            data = path.read_bytes()
            if path.is_symlink() or EXTERNAL.search(data.decode()):
                return None
            sources[str(path)] = hashlib.sha256(data).hexdigest()
        for name in ("pins.pcf", "pins.lpf", "pins.pdc", ".fpgaflow/constraints.json"):
            path = project / name
            if path.exists():
                sources[str(path)] = digest_file(path)
        records = {}
        for name in ("bin/fpgaflow", "lib/fpgaflow", "scripts", "tools", "lib/fw", "lib/yosys",
                     "lib/ecp5", "lib/machxo", "lib/nexus", "lib/ice40", "tests/hardip"):
            installed(root / name, records)
        for name in set(names) | {"iverilog", "vvp", "cc", "verilator", "yosys", "YOSYS_LATTICE",
                                  "YOSYS_NEXUS", "ICEBOX_VLOG"}:
            exe = shutil.which(tools.get(name, name), path=tools["PATH"])
            if not exe:
                if name in names:
                    return None
                continue
            exe = Path(exe).resolve()
            installed(exe, records)
            prefix = exe.parent.parent
            for subdir in ("share/yosys", "share/icebox", "share/trellis", "share/nextpnr", "lib/ivl"):
                path = prefix / subdir
                if path.is_dir():
                    installed(path, records)
        if settings["flow"] in ("ecp5", "machxo2"):
            for directory in ("database", "util/common", "timing/util", "tools"):
                installed(Path(tools["TRELLIS"]) / directory, records)
            if tools.get("PYTRELLIS"):
                installed(Path(tools["PYTRELLIS"]), records)
        if settings["flow"] == "nexus":
            installed(Path(tools["OXIDE_DB"]), records)
        # Include user options and environment changes without persisting values.
        environment = {k: v for k, v in os.environ.items() if k not in ("_", "SHLVL", "WSL_INTEROP")}
        return digest([1, sys.version, directory, output, sources, settings, records, tools, environment])
    except (ValueError, OSError, RuntimeError, KeyError):
        return None


def evidence(output, fingerprint, report):
    if (not isinstance(report, dict) or report.get("build") != "ok" or report["timing"]["state"] != "met"
            or report["check"]["state"] != "pass" or report["formal"]["state"] != "pass"):
        return None
    required = ["flow.json", "best.txt", "best.log", "seeds.txt", "summary.txt", "build.log",
                "times.txt", "check.log", "formal.log", "check/gate/trace.txt", "check/rtl/trace.txt",
                "syn0/design.json", "v0/synth.txt"]
    bit = "design.bin" if report["flow"] == "ice40" else "design.bit"
    required.extend([bit, {"ice40": "design.asc", "nexus": "design.fasm"}.get(report["flow"], "design.config")])
    if report["flow"] != "ice40":
        required.extend(["timing.json", "v0/seeds/pnr.defaults"])
    if report["flow"] == "machxo2":
        required.extend(["check/rtl2/trace.txt", "check/gate2/trace.txt"])
    seeds = (output / "seeds.txt").read_text().splitlines()
    if len(seeds) != report["seeds"] or any(" rc=0 " not in row for row in seeds):
        return None
    files = {name: digest_file(output / name) for name in required}
    if files[bit] != report["sha256"]:
        return None
    for name in ("design.jed", "routed.json", "timing.txt", "timer.txt", "timer.err",
                 "check/gate/replay.log", "check/rtl/inputs.txt", "check/rtl2/inputs.txt"):
        if (output / name).exists():
            files[name] = digest_file(output / name)
    for path in (output / "check" / "gate").iterdir():
        if path.suffix in (".v", ".vh", ".json", ".sha256", ".hex", ".mem"):
            files[str(path.relative_to(output))] = digest_file(path)
    return digest([fingerprint, files])


def matches(directory, fingerprint, report):
    output = Path(directory)
    try:
        stored = (output / RECEIPT).read_text().strip()
        return bool(fingerprint and stored and stored == evidence(output, fingerprint, report))
    except (OSError, KeyError, ValueError, TypeError):
        return False


def remember(directory, fingerprint, report):
    output = Path(directory)
    try:
        receipt = evidence(output, fingerprint, report)
        if receipt:
            with tempfile.NamedTemporaryFile(mode="w", dir=output, delete=False) as f:
                print(receipt, file=f)
            os.replace(f.name, output / RECEIPT)
    except (OSError, KeyError, ValueError, TypeError):
        pass
