#!/usr/bin/env python3
"""Check, install or test the extra vendor-free LogicRook toolchains."""
import argparse
import csv
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WINDOWS = os.name == "nt"
LINUX = {"atf1508", "max", "cyclone10", "openfpga", "quicklogic"}
KITS = {
    "lc4k": ("FPGAFLOW_LC4K", "lc4k"),
    "gal": ("FPGAFLOW_TOOLCHAIN", ""),
    "maxv": ("FPGAFLOW_TOOLCHAIN", ""),
    "nexus": ("FPGAFLOW_TOOLCHAIN", ""),
    "xc7": ("FPGAFLOW_OPENXC7", "openxc7"),
    "cyclone4": ("FPGAFLOW_OPEN_EP4", "open-ep4"),
    "virtex7": ("FPGAFLOW_OPEN_V7", "open-v7"),
    "spartan": ("FPGAFLOW_SILINX", "silinx"),
    "openfpga": ("FPGAFLOW_OPENFPGA", "openfpga-r3"),
    "atf1508": ("FPGAFLOW_ATF1508", "atf1508"),
    "max": ("FPGAFLOW_OPEN_INTEL", "open-intel"),
    "cyclone10": ("FPGAFLOW_OPEN_INTEL", "open-intel"),
    "quicklogic": ("FPGAFLOW_QUICKLOGIC", "quicklogic"),
}
SAMPLES = {
    "lc4k": ["LC4064V-5TN100C", "LC4032V-5TN44C"],
    "gal": ["ICE65L04F-LCB132C", "XC5202-PC84", "XC2S50-TQ144", "XC2S50E-TQ144", "XC4VLX25-FF668", "XC4VFX12-SF363", "XC5VLX110T-FF1136", "XC5VLX30-FF324", "XC6VLX240T-FF1156", "XQ6VLX130T-RF784", "XC7VX690T-FFG1761", "XC7V585T-FFG1761", "XC6SLX25-FTG256", "XC6SLX25T-CSG324", "XC6SLX150T-FGG900", "XA6SLX100-FGG484",
            "XC3S200-FT256", "XC3S50AN-TQG144", "XC3S700A-FG484", "XC3SD1800A-CS484", "XC2V1000-FG256", "XC2VP30-FF896", "XC2C32A-6-VQ44", "XA2C32A-6-VQ44", "XC2C64A-7-VQ44", "PEEL18CV8P-10", "PAL16L8-5PC", "PAL20R8-5PC", "XCR3064XL-VQ44", "XC9572-PC84", "XC95144XV-TQ100", "XC9572XL-VQ44", "ATF16V8B-15PU", "GAL20V8B-10LP", "ATF22V10C-10PU", "GAL20RA10B-10LP",
            "GAL16VP8B-15LJ", "GAL18V10B-10LJ", "GAL20VP8B-15LJ", "PALCE22V10H-10JC",
            "GAL26CLV12D-5LJ", "ATF22LV10C-10JU", "ATF1502AS-10JU44", "ATF1504AS-10JU44"],
    "maxv": ["5M240ZT100C5", "EPM240T100C5"],
    "nexus": ["LFD2NX-17-8MG121C"],
    "cyclone4": ["EP4CE22F17C6", "EP4CE22F17I7", "EP4CE22F17C7"],
    "spartan": ["XC3S250E-CP132-4", "XC6SLX4-TQG144-2", "XC6SLX9-TQG144-2", "XC6SLX9-TQG144-3"],
    "virtex7": ["XC7VX485TFFG1761-2", "XC7VX485TFFG1158-1"],
    "openfpga": ["SLG46620V", "SLG46140V"],
    "atf1508": ["ATF1508AS-10JU84"],
    "max": ["EPM3064ATC44-10", "EPM7128EQC100-20"],
    "cyclone10": ["10CL016YU256C8G", "10CL016YU256I7G"],
    "quicklogic": ["EOS3FF512-PDN64", "EOS3CF512-PDN64", "EOS3CLF512-WRN42", "EOS3FF512-WRN42", "EOS-S3-PU64"],
}


def need(ok, why):
    if not ok:
        raise ValueError(why)


def toolchain(cli):
    if os.environ.get("FPGAFLOW_TOOLCHAIN"):
        return Path(os.environ["FPGAFLOW_TOOLCHAIN"]).resolve()
    dirs = ([cli.parent] if cli else []) + [ROOT, ROOT.parent, ROOT / "gui/target/release"]
    return next((p / "toolchain" for p in dirs if (p / "toolchain/bin").is_dir()), ROOT / "toolchain")


def prefix(name, base):
    key, folder = KITS[name]
    if os.environ.get(key):
        return Path(os.environ[key]).expanduser().absolute()
    if not folder:
        return base
    if name == "xc7":
        local, link = base / folder, base / "openxc7.path"
        if not local.exists() and link.is_file():
            path = Path(link.read_text(encoding="utf-8").strip())
            if path.is_absolute() and path.is_dir():
                return path
        return local
    root = (Path(os.environ["LOCALAPPDATA"]) / "LogicRook" if WINDOWS else
            Path.home() / ".local/share/logicrook")
    return root / folder


def command(args, **kw):
    return subprocess.run(args, check=True, **kw)


def binary(base, *names):
    for name in names:
        path = base / "bin" / (name + (".exe" if WINDOWS else ""))
        if path.is_file() and os.access(path, os.X_OK):
            return path
    raise ValueError(f"missing {names[0]} in {base / 'bin'}")


def prerequisites(*names):
    missing = [n for n in names if not shutil.which(n)]
    need(not missing, "missing from PATH: " + ", ".join(missing))


def locked_repositories(path, table):
    with (ROOT / "lib" / table).open() as f:
        for row in csv.DictReader((s for s in f if not s.startswith("#")), delimiter="\t"):
            repo = path / row["name"]
            need((repo / ".git").exists(), f"missing checkout {repo}")
            head = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True)
            need(head.strip() == row["revision"], f"wrong revision in {repo}")


def check(name, path, base):
    need(path.is_dir(), f"missing {path}")
    if name in ("gal", "lc4k", "nexus", "cyclone4", "virtex7"):
        command([binary(base, "fpgaflow-synth", "yosys"), "-V"], stdout=subprocess.DEVNULL, timeout=15)
    if name == "maxv":
        binary(path, "fpgaflow-synth", "yosys")
        binary(path, "iverilog")
        binary(path, "vvp")
        return
    if name == "lc4k":
        import setup_lc4k
        setup_lc4k.check(path)
        return
    if name == "gal":
        return
    if name == "nexus":
        binary(path, "fpgaflow-pnr-nexus", "nextpnr-nexus")
        binary(path, "fpgaflow-pack-nexus", "prjoxide")
        return
    if name == "xc7":
        import install_openxc7
        install_openxc7.verify(path)
        return
    if name == "spartan":
        import open_experimental_spartan
        prerequisites("node")
        open_experimental_spartan.check_toolchain(path)
        return
    if name == "cyclone4":
        import open_ep4
        need(hashlib.sha256((path / "kit.tgz").read_bytes()).hexdigest() == open_ep4.KIT,
             "EP4 archive SHA-256 mismatch")
        return
    if name == "virtex7":
        binary(path, "xc7frames2bit")
        binary(path, "bitread")
        if WINDOWS:
            command(wsl() + ["--exec", "/usr/bin/test", "-x", "/usr/bin/python3"], timeout=30)
        files = ["nextpnr-v7", "v7.bin", "libexec/fasm2frames", "db/virtex7/xc7vx485tffg1761-2/part.yaml"]
    elif name == "quicklogic":
        import quicklogic_build
        quicklogic_build.check_toolchain(path)
        for folder, programs in [("env", ["yosys", "qlfasm", "python"]), ("vtr", ["vpr", "genfasm"])]:
            for program in programs:
                binary(path / folder, program)
        arch = Path("inst/eos-s3/share/f4pga/arch/ql-eos-s3_wlcsp")
        files = [arch / item for item in ("arch_ql-eos-s3_wlcsp.xml", "db_phy.pickle",
                 "rr_graph_ql-eos-s3_wlcsp.rr_graph.real.bin", "rr_graph_ql-eos-s3_wlcsp.lookahead.bin",
                 "rr_graph_ql-eos-s3_wlcsp.place_delay.bin")]
        files.extend(arch / f"{kind}_{pkg}.csv" for kind in ("pinmap", "clkmap")
                     for pkg in ("PD64", "PU64", "WR42"))
    elif name == "openfpga":
        import openfpga_build
        revision = (path / "revision").read_text().splitlines()
        need(revision == openfpga_build.REV + [openfpga_build.PATCH], "wrong OpenFPGA revision")
        need((path / "openfpga_verify.py").read_bytes() == (HERE / "openfpga_verify.py").read_bytes().replace(
            b"\r\n", b"\n"), "outdated OpenFPGA decoder")
        need(hashlib.sha256((path / "coolrunner2.txt").read_bytes()).hexdigest() == revision[1],
             "wrong Project Combine database")
        files = ["xc2par", "gp4par", "xc2jeddump", "xc2jedroundtrip", "yosys", "openfpga_verify.py"]
        for program in files:
            need(os.access(path / program, os.X_OK), f"missing or non-executable {path / program}")
        command([path / "yosys", "-Q", "-T", "-p", "help -check synth_greenpak4; help -check synth_coolrunner2"],
                stdout=subprocess.DEVNULL, timeout=20)
    else:
        prerequisites("git", "yosys", "iverilog", "vvp")
        if name in ("max", "atf1508"):
            locked_repositories(path, "open_intel_max_lock.tsv")
            files = ["max-cpld-fusemap/tools/packages.json", "max-cpld-fusemap/tools/devices.py"]
            if name == "atf1508":
                locked_repositories(path, "open_atf1508_lock.tsv")
                need(os.access(path / "max7000/src/max7000dump", os.X_OK), "missing max7000dump")
        else:
            import open_intel
            open_intel.check_yosys()
            locked_repositories(path, "open_intel_lock.tsv")
            files = ["nextpnr/build/nextpnr-himbaechel", "c10lp/out/assoc.json", "c10lp/flow/design.py"]
    for rel in files:
        file = path / rel
        need(file.is_file() and file.stat().st_size, f"missing or empty {file}")


def install(name, path, base):
    def setup(script, *args):
        command([sys.executable, "-B", HERE / script, *args])

    if name in ("gal", "maxv", "nexus"):
        return  # bundled tools
    if name == "atf1508":
        prerequisites("git", "make", "cc", "yosys", "iverilog", "vvp")
        setup("open_intel_max.py", "setup", "--work", path)
        with (ROOT / "lib/open_atf1508_lock.tsv").open() as f:
            row = next(csv.DictReader(f, delimiter="\t"))
        dest = path / row["name"]
        if not dest.exists():
            command(["git", "clone", "--no-checkout", row["url"], dest])
            command(["git", "-C", dest, "checkout", "--detach", row["revision"]])
        locked_repositories(path, "open_atf1508_lock.tsv")
        command(["make", "-C", dest / "src", "-j2", "max7000dump"])
        return
    elif name in ("max", "cyclone10"):
        if name == "cyclone10":
            import open_intel
            open_intel.check_yosys()
        setup("open_intel_max.py" if name == "max" else "open_intel.py", "setup", "--work", path)
        return
    need(not path.exists(), f"preserving existing folder {path}. Select a fresh path with {KITS[name][0]}")
    if name == "xc7":
        import install_openxc7
        system = install_openxc7.host()
        need(system, "no pinned OpenXC7 distribution for this platform")
        install_openxc7.install(path, None, system)
    elif name == "cyclone4":
        import open_ep4
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            url = "https://codeload.github.com/AssassinK786/ep4ce22-bitstream/tar.gz/" + open_ep4.REV
            file = Path(tmp) / "kit.tgz"
            with urllib.request.urlopen(url, timeout=180) as response, file.open("xb") as f:
                shutil.copyfileobj(response, f)
            need(hashlib.sha256(file.read_bytes()).hexdigest() == open_ep4.KIT, "EP4 archive SHA-256 mismatch")
            path.mkdir()
            file.rename(path / file.name)
    else:
        script = {"lc4k": "setup_lc4k", "virtex7": "open_xc7_setup", "spartan": "setup_spartan",
                  "quicklogic": "setup_quicklogic", "openfpga": "setup_openfpga"}[name]
        setup(script + ".py", "--prefix", path)


def wsl():
    return ["wsl.exe", "--distribution", os.getenv("FPGAFLOW_WSL_DISTRO") or "Ubuntu-24.04"]


def inspect(name, base, action):
    if WINDOWS and name in LINUX:
        cmd = wsl() + ["--cd", str(HERE), "--exec", "/usr/bin/python3", "-B", "native_tools.py",
                       action, name]
        value = os.getenv(KITS[name][0])
        if value:
            need(value.startswith("/"), "expected an absolute Linux path")
            cmd.extend(["--linux-prefix", value])
        command(cmd)
        return
    path = prefix(name, base)
    if name in LINUX:
        need(sys.platform.startswith("linux"), "Linux or WSL required")
    if name in ("max", "cyclone10"):
        os.environ["PATH"] = str(path / "bin") + os.pathsep + os.environ["PATH"]
    if name == "openfpga" and not shutil.which("cargo"):
        os.environ["PATH"] = str(Path.home() / ".cargo/bin") + os.pathsep + os.environ["PATH"]
    if action == "install":
        try:
            check(name, path, base)
        except (Exception, SystemExit):
            install(name, path, base)
    check(name, path, base)
    print(f"{name:12} OK  {path}", flush=True)


def test(name, cli):
    need(cli and cli.is_file(), "provide --cli PATH to the native fpgaflow executable")
    if name == "xc7":
        project = ROOT / "designs/counter_artix7"
        need(project.is_dir(), f"missing {project}")
        with tempfile.TemporaryDirectory() as work:
            command([cli, "build", project, "--seeds", "1", "-o", Path(work) / "out"])
        return
    samples = [flag for code in SAMPLES[name] for flag in ("--only", code)]
    command([sys.executable, "-B", ROOT / "tests/nextpnr/check_native_cli.py", "--cli", cli, *samples])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "install", "test"])
    parser.add_argument("kits", nargs="*", help="default all: " + ", ".join(KITS))
    parser.add_argument("--cli", type=Path, help="use this Studio CLI and its adjacent toolchain")
    parser.add_argument("--linux-prefix", help=argparse.SUPPRESS)
    args = parser.parse_args()
    names = list(dict.fromkeys(args.kits or KITS))
    if any(key not in KITS for key in names):
        parser.error("choose from: " + ", ".join(KITS))
    if args.linux_prefix:
        if WINDOWS or len(names) != 1 or names[0] not in LINUX or not Path(args.linux_prefix).is_absolute():
            parser.error("invalid Linux prefix")
        os.environ[KITS[names[0]][0]] = args.linux_prefix
    cli = args.cli.resolve() if args.cli else None
    base = toolchain(cli)
    failures = []
    for name in names:
        saved = os.environ.get("PATH", "")
        try:
            inspect(name, base, "check" if args.action == "test" else args.action)
            if args.action == "test":
                test(name, cli)
        except (Exception, SystemExit) as error:
            print(f"{name:12} FAILED  {error}", file=sys.stderr, flush=True)
            failures.append(name)
        finally:
            os.environ["PATH"] = saved
    if failures:
        sys.exit("Unavailable: " + ", ".join(failures))


if __name__ == "__main__":
    main()
