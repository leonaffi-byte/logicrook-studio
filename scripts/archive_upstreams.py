"""Archive the pinned core Git sources with their submodules, without build outputs."""
import argparse
import gzip
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]


def git(folder, *args):
    return subprocess.check_output(["git", "-C", folder, *args])


def components():
    recipe = (ROOT / "scripts/fetch_sources.sh").read_text(encoding="utf-8")
    pins = dict(re.findall(r"(?m)^([A-Z0-9_]+)=([a-f0-9]{40})\b", recipe))
    for label, folder, pin in (
        ("yosys", "yosys-nexus", "YOSYS070"), ("icestorm", "icestorm", "ICESTORM"),
        ("prjtrellis", "prjtrellis", "TRELLIS_REV"), ("prjoxide", "prjoxide", "OXIDE_REV"),
        ("nextpnr", "nextpnr-ice40", "NEXTPNR"), ("mimalloc", "mimalloc", "MIMALLOC_REV"),
    ):
        url = re.search(r'clone (https://github.com/\S+\.git) \S+ "\$' + pin + '"', recipe)
        yield label, folder, pins[pin], url[1]


def include(archive, folder, commit, label, records):
    # Never traverse the checkout by filename. Only export committed Git objects.
    if git(folder, "rev-parse", "--show-toplevel").decode().strip() != folder.resolve().as_posix():
        raise ValueError(f"Missing independent checkout at {folder}")
    if git(folder, "rev-parse", f"{commit}^{{commit}}").decode().strip() != commit:
        raise ValueError(f"Unexpected revision for {label}")
    records.append(dict(path=label, commit=commit))
    cmd = ["git", "-C", folder, "archive", "--format=tar", "--prefix=" + label + "/", commit]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tree:
            for member in tree:
                if member.isdev() or member.isfifo():
                    raise ValueError(member.name)
                archive.addfile(member, tree.extractfile(member) if member.isfile() else None)
        if proc.wait():
            raise SystemExit(f"git archive failed for {label}")
    for entry in git(folder, "ls-tree", "-rz", commit).split(b"\0"):
        if entry.startswith(b"160000 commit "):
            detail, path = entry.decode().split("\t", 1)
            include(archive, folder / path, detail.split()[2], label + "/" + path, records)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", type=Path, help="Directory populated by fetch_sources.sh")
    ap.add_argument("--output", type=Path, help="New .tar.gz file outside the source tree")
    ap.add_argument("--windows", action="store_true", help="Include the mimalloc checkout")
    ap.add_argument("--list", action="store_true", help="Show pins and URLs without reading checkouts")
    args = ap.parse_args()
    selected = [row for row in components() if args.windows or row[0] != "mimalloc"]
    if args.list:
        for label, _, commit, url in selected:
            print(label, commit, url)
        return
    if not args.src or not args.output:
        ap.error("--src and --output are required")
    out = args.output.resolve()
    if out.is_relative_to(ROOT) or out.is_relative_to(args.src.resolve()):
        ap.error("Choose a destination outside LogicRook and the upstream checkouts")
    records = []
    with out.open("xb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w|") as tar:
            for label, folder, commit, url in selected:
                index = len(records)
                include(tar, args.src.resolve() / folder, commit, label, records)
                records[index]["url"] = url
                print(label, commit, flush=True)
            data = (json.dumps(records, indent=2) + "\n").encode()
            info = tarfile.TarInfo("UPSTREAM.json")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    print(f"Archived {len(records)} pinned repositories including submodules")


if __name__ == "__main__":
    main()
