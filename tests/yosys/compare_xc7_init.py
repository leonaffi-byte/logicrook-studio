#!/usr/bin/env python3
"""Check Yosys Xilinx RAM data and parity at full and partial INIT boundaries."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import random
import re
import subprocess
import tempfile
import time


def cases():
    rng = random.Random(710)
    # A data block starts every 32 lanes, a parity block every 256.
    for width in (1, 8, 9, 32, 287, 288, 289, 296, 297, 2304, 2305, 2312, 2313,
                  18432, 36864, 73728):
        bits = "".join(rng.choice("0011x") for _ in range(width))
        for parity in (False, True):
            stride, offset = (2304, 8) if parity else (288, 0)
            last = max(0, (width - 1 - offset) // stride)
            for index in sorted({0, 1, last, last + 1}):
                yield width, bits, parity, index


def bit_slice(bits, parity, index):
    """Input is least significant bit first, one parity bit per byte."""
    def position(bit):
        if parity:
            return (256 * index + bit) * 9 + 8
        return (32 * index + bit // 8) * 9 + bit % 8
    return [bits[p] if p < len(bits) else "x" for p in map(position, range(256))]


def verify(yosys, header, work):
    text = header.read_text(encoding="utf-8")
    functions = re.findall(r"function \[255:0\] slice_initp?;.*?endfunction", text, re.S)
    if len(functions) != 2:
        raise ValueError(f"Missing INIT functions in {header}")
    expected = {}
    with (work / "probes.v").open("w", encoding="ascii") as stream:
        for width, bits, parity, index in cases():
            name = f"probe_{width}_{int(parity)}_{index}"
            expected[name] = bit_slice(bits, parity, index)
            print(f"module {name}(output [255:0] result);", file=stream)
            # Split long constants to fit the Verilog lexer's token buffer.
            chunks = [bits[i:i + 1024] for i in range(0, width, 1024)]
            words = [f"{len(chunk)}'b{chunk[::-1]}" for chunk in reversed(chunks)]
            print("parameter INIT = {" + ", ".join(words) + "};", file=stream)
            print(functions[int(parity)], file=stream)
            print(f"assign result = slice_init{'p' if parity else ''}({index});", file=stream)
            print("endmodule", file=stream)
    subprocess.run([yosys, "-q", "-p", "read_verilog probes.v; write_json result.json"],
                   cwd=work, check=True, timeout=90)
    modules = json.loads((work / "result.json").read_bytes())["modules"]
    if modules.keys() != expected.keys():
        raise ValueError("Probe module set changed")
    for name, bits in expected.items():
        actual = modules[name]["ports"]["result"]["bits"]
        if bits != actual:
            raise ValueError(f"{name}: expected {bits}, got {actual}")
    print(f"{header}: {len(expected)} slices, {len(expected) * 256} matching bits")


def benchmark(yosys, headers, work, output):
    """Measure template loading on a design with no inferable block RAM."""
    (work / "empty.v").write_text(
        "module empty(input a, output b); assign b = a; endmodule\n", encoding="ascii")
    # Hold the map and command fixed. The relative include picks up the
    # selected brams_defs.vh regardless of the installed data directory.
    mapper = "brams_xc6v_map.v"
    (work / mapper).write_bytes(headers[0].with_name(mapper).read_bytes())
    script = f"read_verilog empty.v; techmap -map {mapper}; write_json result.json"
    original = None
    with output.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["round", "header_sha256", "wall_ms", "read_verilog_ms", "netlist_sha256"])
        for trial in range(7):
            for header in (headers if trial % 2 == 0 else reversed(headers)):
                data = header.read_bytes()
                (work / "brams_defs.vh").write_bytes(data)
                start = time.perf_counter_ns()
                subprocess.run([yosys, "-q", "--perffile", "times.json", "-p", script],
                               cwd=work, check=True, timeout=90)
                elapsed = time.perf_counter_ns() - start
                passes = json.loads((work / "times.json").read_bytes())["passes"]
                digest = hashlib.sha256((work / "result.json").read_bytes()).hexdigest()
                if original is not None and original != digest:
                    raise ValueError(f"Netlist changed with {header}")
                original = digest
                if trial:  # warm both paths before alternating six measured pairs
                    writer.writerow([trial, hashlib.sha256(data).hexdigest(),
                                     round(elapsed / 1e6, 3),
                                     round(passes["read_verilog"]["runtime_ns"] / 1e6, 3), digest])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yosys", required=True, type=Path)
    parser.add_argument("headers", nargs="+", type=Path, help="one or more xilinx/brams_defs.vh files")
    parser.add_argument("--timing-csv", type=Path,
                        help="also time six template loads per header with the first header's sibling mapper")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="xc7-init-") as folder:
        for header in args.headers:
            verify(args.yosys.resolve(), header, Path(folder))
        if args.timing_csv:
            benchmark(args.yosys.resolve(), args.headers, Path(folder), args.timing_csv)


if __name__ == "__main__":
    main()
