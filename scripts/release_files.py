"""Add the offline guide, examples, component inventory and notices to a staged build."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
EXTERNAL_DRIVERS = ("ace", "quartus", "vivado", "ise", "ise10", "radiant", "libero",
                    "efinity", "anlogic", "nanoxplore", "quicklogic")
OPEN_RESULTS = ("native", "build-performance", "open-ice65", "open-xc4k", "open-virtex", "open-virtex4", "open-virtex5", "open-spartan3", "open-virtex2", "open-virtex6", "open-virtex7", "open-spartan6", "open-xc2c", "open-spld", "open-lc4k", "open-pld", "open-pal", "open-xpla", "open-gal", "open-atf15", "open-maxv", "open-ep4", "open-intel", "open-lattice", "open-spartan",
                "open-xc7", "openfpga")


def copy(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)


def _write_guide_redirect(destination, target):
    destination.write_text(
        '<!doctype html><meta charset="utf-8"><title>LogicRook handbook</title>'
        f'<meta http-equiv="refresh" content="0;url={target}">'
        f'<script>location.replace({json.dumps(target)} + location.hash);</script>'
        f'<a href="{target}">Open the LogicRook handbook</a>\n',
        encoding="utf-8",
    )


def include_handbook(stage):
    guide = ROOT / "docs/guide"
    # These are relative links from the offline reader. Its images, example
    # designs, results and related sources must remain usable without Git.
    html = (guide / "index.html").read_text(encoding="utf-8")
    paths = {guide / "index.html", ROOT / "README.md", ROOT / "docs/roadmap.md"}
    # Include the catalogs and validation records linked from the family guides.
    for family in ("synthesis", "lattice-parts", "cyclonev", "bitstreams", *EXTERNAL_DRIVERS):
        directory = ROOT / "results" / family
        paths.update(p for p in directory.iterdir() if p.suffix in {".md", ".csv", ".mistral"})
    # Ship the implementation scripts, their required catalogs and small
    # reproducible examples. Never include a tool installation or build output.
    for driver in EXTERNAL_DRIVERS:
        if driver != "quicklogic":
            paths.add(ROOT / "scripts" / f"build_{driver}.py")
        paths.add(ROOT / "tests/nextpnr" / f"test_{driver}.py")
    for name in ("synth_intel_catalog", "quartus_sweep", "setup_quicklogic", "quicklogic_build"):
        paths.add(ROOT / "scripts" / (name + ".py"))
    for name in ("tests/nextpnr/check_vendor_cli.py", "tests/nextpnr/test_quartus_sweep.py",
                 "tests/nextpnr/serial_crc.v", "tests/yosys/check_synthesis.py", "tests/yosys/test_synth_intel.py",
                 "results/quartus/counter.v", "results/quartus/de10lite.qsf", "lib/virtual_boards.tsv",
                 "scripts/gowin_legacy.py", "scripts/gowin_catalog.py", "results/gowin/legacy.csv",
                 "results/quicklogic/test.txt", "results/quicklogic/summary.json",
                 "lib/quicklogic_lock.tsv", "lib/ise_devices.tsv", "lib/ise10_devices.tsv", "lib/radiant_parts.tsv"):
        paths.add(ROOT / name)
    paths.update(p for p in (ROOT / "results/quicklogic/examples").iterdir()
                 if p.is_file() and p.suffix in (".v", ".pcf", ".hex", ".vh", ".mem"))
    for pattern in ("synth_*.tsv", "lattice_parts.tsv", "cyclonev*.tsv"):
        paths.update((ROOT / "lib").glob(pattern))
    for name in OPEN_RESULTS:
        folder = ROOT / "results" / name
        paths.update(p for p in folder.rglob("*") if p.is_file() and p.suffix in {
            ".md", ".csv", ".tsv", ".pins", ".pcf", ".pdc", ".ucf", ".xdc", ".v", ".sv"})
    paths.update((ROOT / "results/open-maxv/samples").glob("*.pof"))
    for pattern in ("open_*.tsv", "gowin_legacy.tsv", "gowin_wlcsp49.tsv", "open_*.json.gz", "open_xc2c_prims.v", "coolrunner2.tsv", "openfpga/*.lock", "openfpga/slg46140.patch", "gatemate.tsv"):
        paths.update((ROOT / "lib").glob(pattern))
    for pattern in ("open*.py", "open_lc4k.zig", "setup_lc4k.py", "setup_openfpga.py", "setup_spartan.py", "run_open_intel.py"):
        paths.update((ROOT / "scripts").glob(pattern))
    for pattern in ("test_open*.py", "fuzz_open*.py"):
        paths.update((ROOT / "tests/nextpnr").glob(pattern))
    for name in ("results/openfpga/LICENSE.combine", "results/open-atf15/LICENSE.bureau", "results/open-spartan/evidence.json",
                 "results/gatemate/counter.csv", "results/gowin/native_changes.csv",
                 "tests/nextpnr/check_native_cli.py", "tests/nextpnr/check_gatemate.py",
                 "scripts/build_gowin_databases.py", "scripts/artix7_io.py", "scripts/native_tools.py", "scripts/benchmark_build.py",
                 "scripts/install_openxc7.py", "designs/counter_artix7/counter.v",
                 "designs/counter_artix7/design.cfg", "designs/counter_artix7/pins.xdc"):
        paths.add(ROOT / name)
    # The source README uses picture/srcset for its light and dark wordmarks.
    paths.update((ROOT / "gui/assets/brand").glob("logo-*.svg"))
    # Include the Markdown handbook pages so links from README.md, docs/roadmap.md
    # and docs/performance.md work offline too, along with local files referenced
    # by docs/performance.md and results/build-performance/log.md.
    paths.update(guide.glob("*.md"))
    for md in (ROOT / "docs/performance.md", ROOT / "results/build-performance/log.md"):
        if md.is_file():
            paths.add(md)
            for href in re.findall(r'\]\(([^()\s]+)\)', md.read_text(encoding="utf-8")):
                if re.match(r"^(https?:|mailto:|data:)", href):
                    continue
                rel = unquote(href.partition("#")[0])
                if not rel:
                    continue
                target = (md.parent / rel).resolve()
                if not target.is_relative_to(ROOT) or not target.exists():
                    raise ValueError(f"Invalid offline link {href} in {md.relative_to(ROOT)}")
                if target.is_file():
                    paths.add(target)
    for href in re.findall(r'(?:src|href)="([^"#]+)', html):
        if re.match(r"^(https?:|mailto:|data:)", href):
            continue
        p = (guide / unquote(href)).resolve()
        if not p.is_relative_to(ROOT) or not p.exists():
            raise ValueError(f"Invalid offline link {href}")
        if p.is_file():
            paths.add(p)
        elif p.is_dir():
            paths.update(item for item in p.iterdir() if item.is_file() and not item.name.startswith("."))
    # Only public source files may be copied, even when a directory link
    # resolves to an example with local build products.
    listed = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    public = set(listed)
    app_resources = stage / "LogicRook Studio.app" / "Contents" / "Resources"
    handbook_root = app_resources if app_resources.is_dir() else stage
    for p in paths:
        relative = p.relative_to(ROOT)
        if relative.as_posix() not in public:
            raise ValueError(f"Handbook needs a tracked input {relative}")
        copy(p, handbook_root / "handbook" / relative)
    _write_guide_redirect(handbook_root / "Guide.html", "handbook/docs/guide/index.html")
    if handbook_root != stage:
        # Keep top-level Guide.html working at the DMG/archive root while
        # keeping the real handbook inside LogicRook Studio.app/Contents/Resources/
        # so dragging the .app to /Applications keeps offline help self-contained.
        _write_guide_redirect(
            stage / "Guide.html",
            "LogicRook%20Studio.app/Contents/Resources/handbook/docs/guide/index.html",
        )
        top_handbook = stage / "handbook"
        if top_handbook.is_symlink():
            top_handbook.unlink()
        elif top_handbook.is_dir():
            shutil.rmtree(top_handbook)
        if os.name != "nt":
            top_handbook.symlink_to("LogicRook Studio.app/Contents/Resources/handbook")


def rust_notices(stage, metadata):
    directory = stage / "licenses/rust"
    directory.mkdir(parents=True, exist_ok=True)
    with (ROOT / "licenses/rust.csv").open(encoding="utf-8", newline="") as f:
        inventory = {(r["crate"], r["version"]): r for r in csv.DictReader(f)}
    index = []
    for pkg in sorted(metadata["packages"], key=lambda p: (p["name"], p["version"])):
        if pkg["source"] is None:
            continue
        name, version = pkg["name"], pkg["version"]
        folder = Path(pkg["manifest_path"]).parent
        if not folder.is_dir():
            raise ValueError(f"Missing crate source {name}")
        texts = []
        for p in sorted(folder.iterdir()):
            if p.is_file() and re.match(r"(?i)^(licen[sc]e|copying|copyright|notice|unlicense)", p.name):
                texts.append(p)
        if name == "epaint_default_fonts":
            texts.extend(sorted((folder / "fonts").glob("*.txt")))
        if pkg["license_file"]:
            explicit = folder / pkg["license_file"]
            if explicit not in texts:
                texts.append(explicit)
        row = inventory[name, version]
        if row["supplement"]:
            texts.append(ROOT / "licenses" / row["supplement"])
        if not texts:
            print(f"Review license declaration and notice for {name} {version} before distribution")
        docs = []
        for path in texts:
            data = path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            (directory / (digest + ".txt")).write_bytes(data)
            docs.append(dict(file=path.name, sha256=digest))
        index.append(dict(name=name, version=version, license=pkg["license"],
                          source=f"https://crates.io/crates/{name}/{version}", texts=docs))
    (directory / "inventory.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    # Some packages omit a standalone license file. Include the declared
    # license and canonical source URL even when no text file was packaged.
    lines = ["Rust crates for this target. Each hash names a license or notice file in this folder.", ""]
    for row in index:
        lines.append(f"{row['name']} {row['version']}   {row['license']}   {row['source']}")
        lines.extend(f"  {item['file']}   {item['sha256']}.txt" for item in row["texts"])
    (directory / "README.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Recorded {len(index)} Rust dependencies")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--src", type=Path, help="Pinned backend source checkouts")
    parser.add_argument("--metadata", type=Path, help="Previously generated Cargo metadata for this target")
    parser.add_argument("--target", help="Rust target triple. Defaults to rustc host.")
    args = parser.parse_args()
    stage = args.stage.resolve(strict=True)
    if stage == ROOT or (stage / ".git").exists():
        parser.error("Use a separate release staging directory")
    for name in ("LICENSE", "THIRD_PARTY_LICENSES.md", "RELEASE.md"):
        copy(ROOT / name, stage / name)
    copy(ROOT / "lib/ip/LICENSE", stage / "licenses/IP-ISC.txt")
    copy(ROOT / "results/cyclonev/LICENSE.mistral", stage / "licenses/Mistral-BSD-3-Clause.txt")
    copy(ROOT / "results/open-atf15/LICENSE.bureau", stage / "licenses/Project-Bureau-0BSD.txt")
    copy(ROOT / "results/openfpga/LICENSE.combine", stage / "licenses/Project-Combine-0BSD.txt")
    copy(ROOT / "licenses/OpenFPGA-LGPL-2.1.txt", stage / "licenses/OpenFPGA-LGPL-2.1.txt")
    # A GitHub release can be built from a fork. Never put a local remote URL
    # (possibly a private path) in a redistributable notice.
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    location = "Local build. Include the corresponding Studio source with any distribution."
    if os.environ.get("GITHUB_ACTIONS") == "true":
        project = os.environ["GITHUB_REPOSITORY"]
        server = os.environ["GITHUB_SERVER_URL"]
        location = (f"Get the corresponding Studio source at {server}/{project}/tree/{revision}\n"
                    "or in the fpgaflow-source archive alongside the release.")
    (stage / "SOURCE.txt").write_text(
        "LogicRook Studio is distributed under the Mozilla Public License 2.0.\n"
        f"Revision {revision}\n{location}\n"
        "Keep the included ISC notice with copies of the IP library.\n"
        "See THIRD_PARTY_LICENSES.md for the upstream components.\n", encoding="utf-8")
    for p in (ROOT / "gui/assets/fonts").glob("*-OFL.txt"):
        copy(p, stage / "licenses" / p.name)
    copy(ROOT / "designs/vox_ul1k/LICENSE", stage / "licenses/VoxLink-MIT.txt")
    for p in (ROOT / "licenses").rglob("*"):
        if p.is_file() and p.suffix in {".csv", ".txt", ".md"}:
            copy(p, stage / "licenses/source" / p.relative_to(ROOT / "licenses"))
    include_handbook(stage)
    if args.metadata:
        metadata = json.loads(args.metadata.read_bytes())
    else:
        host = subprocess.check_output(["rustc", "-vV"], text=True)
        target = args.target or re.search(r"(?m)^host: (.+)$", host)[1]
        metadata = json.loads(subprocess.check_output([
            "cargo", "metadata", "--locked", "--format-version=1", "--filter-platform", target],
            cwd=ROOT / "gui"))
    rust_notices(stage, metadata)
    if args.src:
        for name in ("yosys-nexus", "icestorm", "prjtrellis", "prjoxide", "nextpnr-ice40"):
            copy(args.src / name / "COPYING", stage / "licenses" / (name + ".txt"))
        copy(args.src / "yosys-nexus/abc/copyright.txt", stage / "licenses/abc.txt")
        for name in ("prjtrellis", "prjoxide"):
            for item in (args.src / name / "database").glob("COPYING*"):
                copy(item, stage / "licenses" / (name + "-database-" + item.name + ".txt"))


if __name__ == "__main__":
    main()
