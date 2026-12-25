"""Find names that a Verilog file uses before it declares them.

Icarus Verilog 13, which the Windows bundle contains, stops at them. Version 12 does not report them, so
this check needs version 13 or later. It compiles each tracked file alone and each folder as a whole,
together with the matching cell library of Yosys. Icarus only looks at the connections of modules
that it knows.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parent.parent
MESSAGE = "Check for declaration after use"
LIBRARIES = ("ice40/cells_sim.v", "ecp5/cells_sim.v", "machxo2/cells_sim.v", "lattice/cells_sim_ecp5.v",
             "lattice/cells_sim_xo2.v", "lattice/cells_sim_xo3.v", "nexus/cells_sim.v")


def modules(text):
    return set(re.findall(r"(?m)^\s*module\s+\\?(\w+)", text))


def libraries(share):
    found = {}
    for name in LIBRARIES:
        path = share / name
        if path.is_file():
            found[path] = modules(path.read_text(encoding="utf-8", errors="replace"))
    if not found:
        raise SystemExit(f"No cell libraries in {share}")
    return found


def compile_group(iverilog, files, cells):
    words = set(re.findall(r"\w+", " ".join(f.read_text(encoding="utf-8", errors="replace") for f in files)))
    library = max(cells, key=lambda path: len(cells[path] & words))
    command = [iverilog, "-g2012", "-i", "-o", os.devnull, "-I", str(files[0].parent)]
    if cells[library] & words:
        command += ["-l", str(library), "-I", str(library.parent)]
    env = dict(os.environ, PATH=str(Path(iverilog).parent) + os.pathsep + os.environ["PATH"])
    result = subprocess.run(command + [str(f) for f in files], cwd=ROOT, env=env, capture_output=True,
                            text=True, errors="replace", timeout=300)
    return [line for line in (result.stdout + result.stderr).splitlines() if MESSAGE in line]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--iverilog", type=Path, required=True, help="Icarus Verilog 13 or later")
    parser.add_argument("--share", type=Path, required=True, help="Yosys share folder with the cell libraries")
    args = parser.parse_args()
    iverilog = str(args.iverilog)
    banner = subprocess.run([iverilog, "-V"], capture_output=True, text=True, errors="replace").stdout
    version = re.search(r"version (\d+)", banner)
    if not version or int(version[1]) < 13:
        raise SystemExit("This check needs Icarus Verilog 13 or later")
    cells = libraries(args.share)
    files = [ROOT / n for n in subprocess.check_output(
        ["git", "ls-files", "*.v", "*.sv"], cwd=ROOT, text=True).splitlines()]
    folders = {}
    for path in files:
        folders.setdefault(path.parent, []).append(path)
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        groups = [[f] for f in files] + [group for group in folders.values() if len(group) > 1]
        jobs = [pool.submit(compile_group, iverilog, group, cells) for group in groups]
        found = sorted({line for job in jobs for line in job.result()})
    if found:
        raise SystemExit("Declare these names before their first use:\n" + "\n".join(found))
    print(f"Checked {len(files)} Verilog files in {len(folders)} folders with Icarus Verilog {version[1]}")


if __name__ == "__main__":
    main()
