#!/usr/bin/env python3
"""Prepare exact-part OpenXC7 placement delay tables locally, without any user design."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from build_artix7_router import BINARY, NEXT, ROOT

# Mirrors engine/artix7/parts.rs. Each local measurement uses the full
# order code, including package and printed speed suffix.
SHARED = {
    "xc7a12t": "xc7a25t", "xc7a15t": "xc7a50t", "xc7a35t": "xc7a50t", "xc7a75t": "xc7a100t",
    "xc7s6": "xc7s15", "xc7s75": "xc7s100", "xc7k420t": "xc7k480t",
    "xc7z007s": "xc7z010", "xc7z012s": "xc7z015", "xc7z014s": "xc7z020", "xc7z035": "xc7z045",
}


def table(name):
    with (ROOT / "lib" / (name + ".tsv")).open(encoding="utf8") as stream:
        yield from csv.DictReader((line for line in stream if not line.startswith("#")), delimiter="\t")


def parts():
    for row in table("artix7"):
        for package in row["packages"].split(","):
            for grade in ("1", "2", "2L", "3"):
                yield row["device"].lower(), (row["device"] + package).lower() + "-" + grade
    for row in table("series7_packages"):
        if row["grades"] != "-":
            for grade in row["grades"].split(","):
                yield row["device"].lower(), (row["device"] + row["package"]).lower() + "-" + grade


def database(toolchain, kit, model):
    die = SHARED.get(model, model)
    folder = kit / "share/nextpnr/himbaechel/xilinx"
    if die == "xc7a25t":
        folder = toolchain / "xc7-router"
    elif die in ("xc7s15", "xc7k480t"):
        folder = toolchain / "xc7-extra"
    elif die in ("xc7k355t", "xc7k410t"):
        folder = toolchain / "xc7-kintex"
    elif die in ("xc7s100", "xc7z045") and (toolchain / "xc7-pins/build.json").is_file():
        folder = toolchain / "xc7-pins"
    return folder / f"chipdb-{die}.bin"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate(data):
    values = data.split()
    if (len(values) != 2402 or values[0] != b"24"
            or any(not v.isdigit() or int(v) > 2**31 - 1 for v in values[1:])):
        raise ValueError("Invalid 49 by 49 delay matrix")


def measure(exe, graph, part, work):
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        folder = Path(tmp)
        design = {"modules": {"top": {"attributes": {"top": 1}, "ports": {}, "cells": {}, "netnames": {}}}}
        (folder / "empty.json").write_text(json.dumps(design), encoding="ascii")
        cmd = [exe, "--chipdb", graph, "--device", part, "--json", "empty.json",
               "-o", "delay-matrix=result.delay", "--seed", "1", "--no-route"]
        proc = subprocess.run(cmd, cwd=folder, capture_output=True, timeout=180)
        log = (proc.stdout + proc.stderr).decode(errors="replace")
        if proc.returncode or not re.search(r"of 2401 offsets measured from 3 sources in ", log):
            raise ValueError(f"Could not measure {part} with {graph.name}\n{log[-1000:]}")
        data = (folder / "result.delay").read_bytes()
        validate(data)
        return data


def router_sources(build):
    """Identify the exact patched sources, independent of build timestamps."""
    src = {key: build[key] for key in ("nextpnr", "patches", "mimalloc")}
    return hashlib.sha256(json.dumps(src, sort_keys=True).encode("ascii")).hexdigest()


def catalog(path):
    text = path.read_text(encoding="utf8")
    return hashlib.sha256(text.encode("utf8")).hexdigest(), {
        r["part"]: (r["chipdb"], r["matrix_sha256"]) for r in csv.DictReader(text.splitlines())
    }


def verified_tables(build, graphs, reference):
    """Reuse only previously measured order codes on a known graph and router source."""
    try:
        proof = json.loads((reference / "verified.json").read_bytes())
        checksum, rows = catalog(reference / "catalog.csv")
        if (proof["catalog"] != checksum or proof["sources"] != router_sources(build)
                or not isinstance(proof["graphs"], dict)):
            return {}
        known = {path.name for path, sha in graphs.items() if proof["graphs"].get(path.name) == sha}
        return {part: (name, sha) for part, (name, sha) in rows.items() if name in known}
    except (OSError, ValueError, TypeError, KeyError, csv.Error):
        return {}


def measure_tables(exe, todo, work, jobs, verified):
    # Measure one exact order code in each verified group locally. If the
    # bytes differ, measure the remaining members individually as well.
    first = {}
    measured = {}
    for part, graph in todo.items():
        if part in verified and verified[part][0] == graph.name:
            first.setdefault((graph, verified[part][1]), part)

    def run(part):
        return part, measure(exe, todo[part], part, work)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        measured.update(pool.map(run, first.values()))
        pending = []
        for part, graph in todo.items():
            if part in measured:
                continue
            name, expected = verified.get(part, (None, None))
            source = first.get((graph, expected))
            if (source and name == graph.name and
                    hashlib.sha256(measured[source]).hexdigest() == expected):
                measured[part] = measured[source]
            else:
                pending.append(part)
        for i, (part, data) in enumerate(pool.map(run, pending), 1):
            measured[part] = data
            if i % 20 == 0:
                print(f"Measured {i} of {len(pending)} individual tables", file=sys.stderr, flush=True)
    return measured, len(first) + len(pending)


def record_sweep(path, build, graphs, todo, measured, reference):
    """Record a full independent sweep only after matching every published table."""
    checksum, rows = catalog(reference / "catalog.csv")
    actual = {part: (graph.name, hashlib.sha256(measured[part]).hexdigest())
              for part, graph in todo.items()}
    if rows != actual or set(rows) != {part for _, part in parts()}:
        raise ValueError("Full sweep differs from the exact-part catalog")
    record = dict(sources=router_sources(build), catalog=checksum, router=build["sha256"],
                  graphs={p.name: sha for p, sha in graphs.items()})
    with path.open("x", encoding="utf8", newline="\n") as output:
        json.dump(record, output, sort_keys=True, indent=2)
        output.write("\n")


def prepare(toolchain, kit, output, jobs, selected, *, measure_each=False, record=None):
    exe = toolchain / "xc7-router" / BINARY
    build = json.loads((exe.parent / "build.json").read_bytes())
    router = digest(exe)
    if router != build["sha256"] or build["nextpnr"] != NEXT:
        raise ValueError("Rebuild the LogicRook router with scripts/build_artix7_router.py")
    if record and selected:
        raise ValueError("Recording a sweep requires the complete catalog")
    reference = ROOT / "results/series7/delays"
    todo = {part: database(toolchain, kit, model) for model, part in parts()}
    if selected:
        todo = {part: todo[part] for part in selected}
    missing = {p for p, graph in todo.items() if not graph.is_file()}
    if missing:
        raise ValueError("Missing routing databases: " + ", ".join(sorted({str(todo[p]) for p in missing})))
    if output.exists():
        raise FileExistsError(f"Move the existing {output} aside before preparing tables")
    graphs = {graph: digest(graph) for graph in set(todo.values())}
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".delays-") as tmp:
        work = Path(tmp)
        stage = work / "ready"
        stage.mkdir()

        verified = {} if measure_each or record else verified_tables(build, graphs, reference)
        measured, count = measure_tables(exe, todo, work, jobs, verified)
        for i, (part, graph) in enumerate(todo.items(), 1):
            data = measured[part]
            # Bind each table to this exact binary, chip graph and order code.
            header = f"xc7-delay-v1 {part} {router} {graphs[graph]}\n".encode("ascii")
            checksum = hashlib.sha256(header + data).hexdigest()
            (stage / (part + ".delay")).write_bytes(checksum.encode("ascii") + header + data)
            print(i, part, graph.name, hashlib.sha256(data).hexdigest(), flush=True)
        if digest(exe) != router or any(digest(path) != sha for path, sha in graphs.items()):
            raise ValueError("Router or chip database changed during measurement")
        if record:
            record_sweep(record, build, graphs, todo, measured, reference)
        stage.rename(output)
    print("Prepared", len(todo), "exact parts on", len(graphs), "graphs using", count, "measurements in", output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, default=ROOT / "gui/target/release/toolchain")
    parser.add_argument("--openxc7", type=Path)
    parser.add_argument("--output", type=Path, help="New output directory, default toolchain/xc7-delays")
    parser.add_argument("--part", action="append", help="Only this full part, may be repeated")
    parser.add_argument("--jobs", type=int, default=2, help="Concurrent measurements. Each can use three threads.")
    parser.add_argument("--measure-each", action="store_true", help="Measure every selected order code independently")
    parser.add_argument("--record", type=Path, help="Measure the entire catalog independently and write new evidence")
    args = parser.parse_args()
    if args.record and args.part:
        parser.error("--record requires the full catalog")
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    base = args.toolchain.resolve()
    kit = args.openxc7 or os.environ.get("FPGAFLOW_OPENXC7")
    if not kit and (base / "openxc7.path").is_file():
        kit = (base / "openxc7.path").read_text(encoding="utf8").strip()
    selected = set(args.part or [])
    unknown = selected - {part for _, part in parts()}
    if unknown:
        parser.error("Unknown order codes: " + ", ".join(sorted(unknown)))
    output = args.output.resolve() if args.output else base / "xc7-delays"
    prepare(base, Path(kit or base / "openxc7").resolve(), output, args.jobs, selected,
            measure_each=args.measure_each, record=args.record)


if __name__ == "__main__":
    main()
