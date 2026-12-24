#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Compile a trusted, self-contained Efinity project. Never programs hardware."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import sys
from xml.etree import ElementTree as ET

CATALOG = Path(__file__).resolve().parents[1] / "lib/synth_other.tsv"
PROJECT = "{http://www.efinixinc.com/enf_proj}"
PERI = "{http://www.efinixinc.com/peri_design_db}"
HDL = {".v", ".sv", ".vhd", ".vhdl"}
REPORTS = ("map.rpt", "pinout.rpt", "pnr.rpt", "timing.rpt")


def target(device):
    match = re.fullmatch(r"(T[iz]?[0-9]+)[A-Za-z]+[0-9]+[A-Za-z0-9]*", device)
    if match:
        with CATALOG.open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream, delimiter="\t"):
                if row["family"].startswith("Efinix ") and row["device"] == match[1]:
                    return row["family"].split()[1], match[1]
    raise ValueError("Specify an Efinix catalog model with its Efinity package, e.g. Ti60F225")


def project_file(base, name, suffixes):
    path = PureWindowsPath(name)
    if (path.anchor or ".." in path.parts or path.suffix.lower() not in suffixes
            or any(not re.fullmatch(r"[\w .+-]+", p) or p.endswith((" ", ".")) for p in path.parts)
            or path.parts[0].lower() in {"outflow", "work_syn", "work_pnr", "work_dbg"}):
        raise ValueError(f"Unsupported project input path: {name!r}")
    rel = Path(*path.parts)
    src = base / rel
    if base not in src.resolve().parents or not src.is_file() or not src.stat().st_size:
        raise ValueError(f"Missing, empty or external project input: {name}")
    return rel


def read_project(project, device):
    family, model = target(device)
    name = project.stem
    base = project.parent
    if project.suffix != ".xml" or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", name):
        raise ValueError("Expected a named Efinity project XML file")
    peri = project_file(base, name + ".peri.xml", {".xml"})
    root = ET.parse(project).getroot()
    interface = ET.parse(base / peri).getroot()
    if (root.tag != PROJECT + "project" or root.get("name") != name
            or interface.tag != PERI + "design_db" or interface.get("name") != name
            or interface.get("device_def") != device):
        raise ValueError("Project and .peri.xml must match the name and exact packaged device")

    def field(group, tag):
        items = root.findall(f"{PROJECT}{group}/{PROJECT}{tag}")
        if len(items) != 1 or not items[0].get("name", "").strip():
            raise ValueError(f"Expected exactly one {tag}")
        return items[0].get("name")

    if field("device_info", "family") != family or field("device_info", "device") != device:
        raise ValueError("Project family or packaged device mismatch")
    speed = field("device_info", "timing_model")
    top = field("design_info", "top_module")
    if root.find(PROJECT + "design_info").get("unified_flow", "false") != "false":
        raise ValueError("Use a separate Interface Designer .peri.xml project")
    ios = [g for g in interface.iter() if g.tag in {PERI + "gpio", PERI + "comp_gpio"}]
    sites = {g.get("gpio_def", "").strip() for g in ios}
    if (not ios or "" in sites or len(sites) != len(ios)
            or any(not g.get("name") or not g.get("io_standard") for g in ios)):
        raise ValueError("Expected distinct assigned GPIO sites and I/O standards in .peri.xml")
    files = {project_file(base, f.get("name", ""), HDL | {".vh", ".svh"})
             for f in root.iter(PROJECT + "design_file")}
    if not any(p.suffix.lower() in HDL for p in files):
        raise ValueError("Missing HDL source")
    sdc = project_file(base, field("constraint_info", "sdc_file"), {".sdc"})
    if not re.search(r"(?m)^[ \t]*create_clock\s+", (base / sdc).read_text(encoding="utf-8-sig")):
        raise ValueError("SDC must contain a create_clock constraint")
    for node in root.iter():
        if node.tag == PROJECT + "inter_file" and node.get("name"):
            raise ValueError("External interface files are unsupported")
        if node.tag == PROJECT + "param" and node.get("name") == "work_dir":
            if node.get("value") not in {"work_syn", "work_pnr", "work_dbg"}:
                raise ValueError("Use default Efinity work directories")
    info = dict(device=device, family=family, model=model, timing_model=speed, top=top)
    return info, files | {sdc, peri, Path(project.name)}


def validate_hex(path, info):
    # Efinity flash images contain one hexadecimal byte per line. Some versions
    # include a text header in the decoded bytes, including a Device field.
    data = path.read_bytes()
    if len(data) < 3 * 4096 or re.search(rb"(?m)^(?![A-Fa-f0-9]{2}\r?$)[\s\S]", data):
        raise ValueError("Missing or malformed Efinity HEX data")
    raw = bytes.fromhex(data.decode("ascii"))
    if len(raw) < 4096 or raw[1024:].count(raw[1024]) == len(raw) - 1024:
        raise ValueError("Truncated or blank Efinity HEX")
    for part in re.findall(rb"\bDevice:[ \t]*([A-Za-z0-9_-]+)", raw[:1024]):
        if part.decode("ascii") not in {info["device"], info["model"]}:
            raise ValueError("Efinity HEX header device mismatch")
    return hashlib.sha256(data).hexdigest()


def build(args):
    project = args.project.resolve(strict=True)
    info, files = read_project(project, args.device)
    runner = args.efx_run or os.environ.get("FPGAFLOW_EFX_RUN") or shutil.which("efx_run.py")
    if not runner and os.environ.get("EFINITY_HOME"):
        runner = Path(os.environ["EFINITY_HOME"]) / "scripts" / "efx_run.py"
    if not runner or not Path(runner).is_file() or Path(runner).suffix.lower() != ".py":
        raise ValueError("Activate Efinity and specify --efx-run PATH/efx_run.py")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    work = out / "project"
    work.mkdir()
    for rel in files:
        dest = work / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(project.parent / rel, dest)
        if rel.suffix == ".xml":
            # Older releases store the absolute source directory. Relocate
            # only the staged copies so all outputs belong to this build.
            tree = ET.parse(dest)
            if "location" in tree.getroot().attrib:
                ET.register_namespace("efx", PROJECT[1:-1])
                ET.register_namespace("efxpt", PERI[1:-1])
                tree.getroot().set("location", work.as_posix())
                tree.write(dest, encoding="UTF-8", xml_declaration=True)
    cmd = [sys.executable, str(Path(runner).resolve()), project.name, "--flow", "compile"]
    with (out / "efinity.log").open("wb") as log:
        subprocess.run(cmd, cwd=work, stdout=log, stderr=subprocess.STDOUT, check=True)
    if read_project(work / project.name, args.device)[0] != info:
        raise ValueError("Efinity project target changed during compilation")
    for suffix in (*REPORTS, "hex"):
        result = work / "outflow" / f"{project.stem}.{suffix}"
        if result.resolve() != result or not result.is_file() or not result.stat().st_size:
            raise ValueError(f"Missing or invalid fresh Efinity output: {result}")
    image = work / "outflow" / f"{project.stem}.hex"
    info.update(sha256=validate_hex(image, info), command=cmd, image="design.hex")
    (out / "build.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    staged = out / "design.hex.tmp"
    shutil.copyfile(image, staged)
    staged.replace(out / "design.hex")
    return out / "design.hex"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--device", required=True, help="Exact Efinity XML device including package")
    parser.add_argument("--out", type=Path, required=True, help="New output directory")
    parser.add_argument("--efx-run", help="Path to Efinity scripts/efx_run.py")
    try:
        print(build(parser.parse_args()))
    except (ValueError, OSError, ET.ParseError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Efinity build failed: {exc}\n")


if __name__ == "__main__":
    main()
