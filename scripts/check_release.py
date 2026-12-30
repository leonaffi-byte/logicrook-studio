"""Check the source set a new contributor would receive, excluding private local files."""
import argparse
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import unquote

import check_licenses
from release_files import EXTERNAL_DRIVERS, OPEN_RESULTS

ROOT = Path(__file__).resolve().parents[1]
PAGES = ["website/README.md", "docs/comparison.md", "licenses/README.md", "README.md", "CONTRIBUTING.md", "RELEASE.md", "THIRD_PARTY_LICENSES.md",
         "docs/roadmap.md", "docs/releasing.md", "docs/install.md", "docs/performance.md",
         "results/build-performance/log.md", "results/boards/README.md",
         "results/ip/README.md", "results/scope/README.md", "results/firmware/README.md",
         "results/cyclonev/README.md", "results/gatemate/README.md", "results/lattice-parts/README.md",
         "results/synthesis/README.md", "results/synthesis/intel.md", "results/synthesis/xilinx.md",
         "results/synthesis/other.md", "results/bitstreams/README.md",
         *(f"results/{driver}/README.md" for driver in (*EXTERNAL_DRIVERS, *OPEN_RESULTS))]
PRIVATE = re.compile(r"(^|/)(\.env(\..*)?|privacy_patterns\.local|env\.local\.sh|"
                     r"REPORT\.md|PLAN[^/]*\.md|GOAL\.md|HANDOFF\.md|AGENT_GUIDE\.md|"
                     r"goal_prompt_rules\.md|wave\.vcd|.*\.(pfx|p12|key|pem|previous))$")
SECRET = re.compile(rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|"
                    rb"(?:gh[pousr]_[a-zA-Z0-9]{30,}|github_pat_[A-Za-z0-9_]{50,}|AKIA[A-Z0-9]{16})|"
                    rb"https?://[^\s/:]+:[^\s/]+@[A-Za-z0-9.-]+")
VERSION = re.compile(r'^version = "([^"]+)"', re.M)


def files(tracked=False):
    cmd = ["git", "ls-files", "-z", "--cached"]
    if not tracked:
        cmd.extend(["--others", "--exclude-standard"])
    return {os.fsdecode(name) for name in subprocess.check_output(cmd, cwd=ROOT).split(b"\0") if name}


def check(names):
    errors = []
    folded = {}
    def require(path, ref):
        if path not in names and not any(n.startswith(path.rstrip("/") + "/") for n in names):
            errors.append(f"{ref} requires {path}")
    for name in names:
        p = ROOT / name
        if p.is_symlink() or not p.is_file() or PRIVATE.search(name):
            errors.append(f"Unexpected file or missing input {name}")
            continue
        if folded.setdefault(name.casefold(), name) != name:
            errors.append(f"Ambiguous on case-insensitive systems {name}")
        if p.stat().st_size >= 100 * 1024**2:
            errors.append(f"Too large for regular Git {name}")
            continue
        data = p.read_bytes()
        if SECRET.search(data):
            errors.append(f"Possible credential in {name}")
        if name.endswith(".rs"):
            for ref in re.findall(r'include(?:_str|_bytes)?!\(\s*"([^"]+)"', data.decode()):
                require((p.parent / ref).resolve().relative_to(ROOT).as_posix(), name)
    # The native adapters embed Python drivers and device data via Rust
    # macros wrapping concat!(). The literal include check above misses them.
    native = "gui/src/engine/vendor/native.rs"
    if native in names:
        code = (ROOT / native).read_text(encoding="utf-8")
        for kind, file in re.findall(r'\b(driver|data)!\(\s*"([^"]+)"', code):
            directory = "scripts" if kind == "driver" else "lib"
            require(f"{directory}/{file}", native)
    for name in PAGES + sorted(n for n in names if n.startswith("docs/guide/") and n.endswith(".md")):
        if name not in names:
            errors.append(f"Missing {name}")
            continue
        p = ROOT / name
        for link in re.findall(r'\]\(([^()\s]+)\)', p.read_text(encoding="utf-8")):
            link = unquote(link.partition("#")[0])
            if not link or re.match(r"^(https?://|mailto:)", link):
                continue
            target = (p.parent / link).resolve()
            if not target.is_relative_to(ROOT):
                errors.append(f"External local reference in {name}")
            else:
                require(target.relative_to(ROOT).as_posix(), name)
    version = VERSION.search((ROOT / "gui/Cargo.toml").read_text()).group(1)
    lock = (ROOT / "gui/Cargo.lock").read_text(encoding="utf-8")
    if f'name = "fpgaflow-studio"\nversion = "{version}"' not in lock:
        errors.append("The application and Cargo.lock disagree")
    if errors:
        raise SystemExit("\n".join(sorted(set(errors))))
    print(f"Checked {len(names)} source files, local guide links and version {version}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tracked", action="store_true", help="Check only paths in the Git index")
    check(files(parser.parse_args().tracked))
    check_licenses.check()
