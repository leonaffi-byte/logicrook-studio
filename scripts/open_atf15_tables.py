#!/usr/bin/env python3
"""Regenerate ATF1502/4 fuse maps from a pinned Project Bureau checkout."""
import argparse
import gzip
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
REVISION = "8b8a97122ec238b6a09868a4bc7def20acef798c"


def render(repo):
    def source(path):
        return subprocess.check_output(["git", "-C", repo, "show", f"{REVISION}:{path}"])

    devices = json.loads(source("database.json"))
    data = {}
    for name in ("ATF1502AS", "ATF1504AS"):
        device = devices[name]
        template = source(f"templates/{name}.jed").decode("ascii")
        count = device["ranges"]["reserved"][1]
        bits = ""
        for pos, value in re.findall(r"L(\d+) ([01]+)", template):
            if len(bits) != int(pos):
                raise ValueError(f"{name} noncontiguous template")
            bits += value
        if len(bits) != count or f"QF{count}*" not in template:
            raise ValueError(f"{name} fuse count")
        device["blank"] = bits
        data[name] = device
    return json.dumps(data, separators=(",", ":")).encode(), source("LICENSE.txt")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repo", type=Path)
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    database, notice = render(args.repo)
    file = ROOT / "lib/open_atf15.json.gz"
    license_file = ROOT / "results/open-atf15/LICENSE.bureau"
    if args.check:
        if gzip.decompress(file.read_bytes()) != database or license_file.read_text() != notice.decode():
            raise SystemExit("Project Bureau tables or notice differ")
    else:
        file.write_bytes(gzip.compress(database, mtime=0))
        license_file.write_bytes(notice)
    print("Checked ATF1502AS and ATF1504AS data")
