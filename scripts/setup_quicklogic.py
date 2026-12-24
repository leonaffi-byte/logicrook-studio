#!/usr/bin/env python3
"""Install the open EOS S3 bitstream tools into one private directory.

Runs on x86-64 Linux or WSL. It needs no root access and writes only to
--prefix. Every download is listed with its SHA-256 in lib/quicklogic_lock.tsv.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import platform
import shutil
import subprocess
import tarfile
import time
import urllib.request
import zipfile

LOCK = Path(__file__).resolve().parents[1] / "lib/quicklogic_lock.tsv"


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as source:
        while block := source.read(1 << 20):
            value.update(block)
    return value.hexdigest()


def fetch(row, folder):
    kind, sha, url = row
    path = folder / kind / url.rsplit("/", 1)[1]
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and digest(path) == sha:
        return kind, path
    part = path.with_name(path.name + ".part")
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "python"})
            with urllib.request.urlopen(request, timeout=30) as source, part.open("wb") as out:
                shutil.copyfileobj(source, out, 1 << 20)
            break
        except OSError as error:
            if attempt == 2:
                raise SystemExit(f"Download failed: {url}: {error}")
            time.sleep(2)
    if digest(part) != sha:
        raise SystemExit(f"SHA-256 mismatch, not installed: {url}")
    part.replace(path)
    return kind, path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, required=True,
                        help="new directory, on a Linux filesystem, with no spaces")
    parser.add_argument("--downloads", type=Path,
                        help="keep and reuse downloads here (default: removed at the end)")
    args = parser.parse_args()
    prefix = args.prefix.expanduser().resolve()
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise SystemExit("These tools are published for x86-64 Linux only. On Windows use WSL.")
    if any(c.isspace() for c in str(prefix)):
        raise SystemExit("The upstream scripts cannot handle spaces in --prefix.")
    if prefix.exists():
        raise SystemExit(f"{prefix} already exists. Choose a new directory.")
    for tool in ("bash", "make"):
        if not shutil.which(tool):
            raise SystemExit(f"{tool} is required.")

    prefix.mkdir(parents=True)
    keep = args.downloads is not None
    store = args.downloads.expanduser().resolve() if keep else prefix / "downloads"
    rows = [line.split("\t") for line in LOCK.read_text().splitlines()
            if line and not line.startswith("#")]
    print(f"Fetching {len(rows)} pinned files", flush=True)
    files = {}
    with ThreadPoolExecutor(6) as pool:
        for kind, path in pool.map(lambda row: fetch(row, store), rows):
            files.setdefault(kind, []).append(path)

    print("Installing", flush=True)
    for kind in ("vtr", "tbb", "arch"):
        target = prefix / {"vtr": "vtr", "tbb": "tbb", "arch": "inst/eos-s3"}[kind]
        target.mkdir(parents=True)
        for path in files[kind]:
            with tarfile.open(path) as archive:
                archive.extractall(target, filter="data") if hasattr(
                    tarfile, "data_filter") else archive.extractall(target)
    mamba = files["micromamba"][0]
    mamba.chmod(0o755)
    explicit = prefix / "explicit.txt"
    explicit.write_text("@EXPLICIT\n" + "".join(f"file://{p}\n" for p in files["conda"]))
    env = {"PATH": f"{prefix}/env/bin:/usr/bin:/bin", "HOME": str(prefix),
           "MAMBA_ROOT_PREFIX": str(prefix / "mamba"), "PYTHONNOUSERSITE": "1", "LANG": "C.UTF-8"}
    subprocess.run([mamba, "create", "-y", "-q", "--offline", "--no-rc", "-p", prefix / "env",
                    "-f", explicit], check=True, env=env, cwd=prefix, stdout=subprocess.DEVNULL)
    packages = []
    for path in files["pip"]:
        if path.suffix == ".zip":  # The f4pga package is a subdirectory.
            with zipfile.ZipFile(path) as archive:
                archive.extractall(prefix / "src")
            for script in (prefix / "src").rglob("*.sh"):  # zipfile drops file modes.
                script.chmod(0o755)
            packages.append(next((prefix / "src").glob("f4pga-*/f4pga")))
        else:
            packages.append(path)
    subprocess.run([prefix / "env/bin/python", "-m", "pip", "install", "-q", "--no-index",
                    "--no-deps", "--no-build-isolation", "--no-cache-dir",
                    "--root-user-action", "ignore", *packages], check=True, env=env, cwd=prefix)

    env["LD_LIBRARY_PATH"] = str(prefix / "tbb/tbb/lib/intel64/gcc4.8")
    for command in (["env/bin/yosys", "-V"], ["vtr/bin/vpr", "--version"],
                    ["vtr/bin/genfasm", "--help"], ["env/bin/qlfasm", "-h"],
                    ["env/bin/python", "-c",
                     "import f4pga.utils.quicklogic.pp3.fasm2bels, quicklogic_fasm.qlfasm"]):
        run = subprocess.run([prefix / command[0], *command[1:]], env=env, cwd=prefix,
                             capture_output=True, text=True)
        if run.returncode:
            raise SystemExit(f"{command[0]} does not run:\n{run.stderr}")
    # Pre-parse the 47 MB ql732b text database into a compact bit-indexed pickle
    # so assemble/disassemble/readback runs in ~0.2 s instead of ~15 s per build.
    cache_script = (
        "import pickle; "
        "from quicklogic_fasm.qlfasm import load_quicklogic_database, get_db_dir, QL732BAssembler; "
        "db = load_quicklogic_database(get_db_dir('ql-eos-s3')); "
        "asm = QL732BAssembler(db); "
        "c2b = {}; "
        "for wlidx in range(asm.MAXWL // 2 - 1, -1, -1): "
        "  for bitnum in range(asm.BANKNUMBITS): "
        "    w = (asm.MAXWL // 2 - 1 - wlidx) * asm.BANKNUMBITS + bitnum; "
        "    for bank in range(asm.NUMOFBANKS): "
        "      bidx = asm.calc_bitidx(bank, bitnum); "
        "      if bidx != -1: c2b[(wlidx + (asm.MAXWL // 2 if bank >= asm.NUMOFBANKS // 2 else 0), bidx)] = (w, 1 << bank); "
        "by_sig, pos_trig, neg_only = {}, {}, []; "
        "for f in db: "
        "  cs, trig, ok = [], None, True; "
        "  for c in f.coords: "
        "    wm = c2b.get((c.x, c.y)); "
        "    if wm is None: ok = False; break; "
        "    cs.append((wm[0], wm[1], 1 if c.isset else 0)); "
        "    if c.isset and trig is None: trig = wm; "
        "  if not ok: continue; "
        "  ct = tuple(cs); by_sig[f.signature] = ct; "
        "  (pos_trig.setdefault(trig, []) if trig is not None else neg_only).append((f.signature, ct)); "
        "pickle.dump((by_sig, pos_trig, neg_only), open('ql732b.fast.pickle', 'wb'), protocol=pickle.HIGHEST_PROTOCOL)"
    )
    run = subprocess.run([prefix / "env/bin/python", "-c", cache_script], env=env, cwd=prefix,
                         capture_output=True, text=True)
    if run.returncode:
        raise SystemExit(f"Failed to cache ql732b database:\n{run.stderr}")
    shutil.rmtree(prefix / "mamba", ignore_errors=True)
    if not keep:
        shutil.rmtree(store)
    # Written last, so a partial install is never accepted by the build script.
    (prefix / "quicklogic.lock").write_text(
        hashlib.sha256(LOCK.read_text().encode()).hexdigest() + "\n")
    print(f"Ready. Pass --toolchain {prefix} to scripts/quicklogic_build.py")


if __name__ == "__main__":
    main()
