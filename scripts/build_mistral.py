"""Build the tested nextpnr-mistral pair locally. Run in a configured build shell."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess

NEXTPNR = "2747fb63ac7bdb0e7ff096fe61adf58c92a3baa2"
MISTRAL = "6a97d3e7e89d9830018904f184d4780b7bdae204"


def checkout(path, repo, revision):
    subprocess.run(["git", "init", path], check=True)
    # Some removable Windows volumes cannot report file ownership. Trust
    # only this fresh checkout and only during these Git commands.
    git = ["git", "-c", f"safe.directory={path.as_posix()}", "-C", path]
    subprocess.run([*git, "fetch", "--depth", "1",
                    f"https://github.com/{repo}.git", revision], check=True)
    subprocess.run([*git, "checkout", "--detach", "FETCH_HEAD"], check=True)
    current = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True)
    if current.strip() != revision:
        raise SystemExit("Unexpected source revision")


def change(path, before, after):
    source = path.read_text(encoding="utf-8")
    if source.count(before) != 1:
        raise SystemExit(f"Unexpected source in {path}")
    path.write_bytes(source.replace(before, after).encode())


def export_pin_states(pnr):
    # The upstream JSON writer omits mux settings held in ArchCellInfo.
    # Emit metadata on the routed cells, after routing decisions are final.
    # Reading it must not require the input netlist or change the RBF.
    marker = '    getCtx()->attrs[id_step] = std::string("route");'
    change(pnr / "mistral/arch.cc", marker, marker + """
    for (auto &entry : getCtx()->cells) {
        CellInfo *ci = entry.second.get();
        for (auto &port : ci->ports) {
            if (port.second.type != PORT_IN)
                continue;
            auto state = ci->get_pin_state(port.first);
            const char *value = state == PIN_SIG ? "signal" :
                                state == PIN_0   ? "zero" :
                                state == PIN_1   ? "one" :
                                state == PIN_INV ? "inverted" : "unknown";
            ci->setAttr(getCtx()->id("FPGAFLOW_PIN_" + port.first.str(getCtx())),
                        Property(std::string(value)));
        }
    }""")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--prefix", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    work = args.work.resolve()
    prefix = args.prefix.resolve()
    work.mkdir(parents=True)
    if prefix.exists():
        parser.error("Use a new installation directory")
    pnr = work / "nextpnr"
    mistral = work / "mistral"
    build = work / "build"
    checkout(pnr, "YosysHQ/nextpnr", NEXTPNR)
    checkout(mistral, "Ravenslofty/mistral", MISTRAL)
    export_pin_states(pnr)
    if os.name == "nt":
        # C++ long is only 32 bits on Windows. windows.h also defines OUT,
        # which collides with the port enumerator in Mistral.
        change(pnr / "mistral/pack.cc",
               "std::max(12 - std::max(abits, dbits == 40 ? 8L : 9L), 0L)",
               "std::max<int64_t>(12 - std::max<int64_t>(abits, dbits == 40 ? 8 : 9), 0)")
        change(pnr / "mistral/pack.cc", "std::min(dbits, 20L)", "std::min<int64_t>(dbits, 20)")
        change(pnr / "common/kernel/embed.cc", '#include "embed.h"', '#undef OUT\n#include "embed.h"')
    subprocess.run(["cmake", "-G", "Ninja", "-S", pnr, "-B", build,
                    "-DARCH=mistral", f"-DMISTRAL_ROOT={mistral.as_posix()}",
                    "-DBUILD_PYTHON=OFF", "-DBUILD_GUI=OFF", "-DCMAKE_BUILD_TYPE=Release",
                    "-DCMAKE_CXX_FLAGS_RELEASE=-O1 -DNDEBUG", "-DUSE_IPO=OFF", "-DWERROR=OFF"],
                   check=True)
    subprocess.run(["cmake", "--build", build, "--target", "nextpnr-mistral",
                    "-j", str(args.jobs)], check=True)
    dest = prefix / "bin"
    dest.mkdir(parents=True)
    exe = "nextpnr-mistral.exe" if os.name == "nt" else "nextpnr-mistral"
    shutil.copy2(build / exe, dest / exe)
    if os.name == "nt":
        mingw = Path(shutil.which("g++")).parent
        for dll in ("libgcc_s_seh-1.dll", "libwinpthread-1.dll", "libstdc++-6.dll", "liblzma-5.dll"):
            shutil.copy2(mingw / dll, dest / dll)
    shutil.copy2(pnr / "COPYING", prefix / "LICENSE.nextpnr")
    shutil.copy2(mistral / "LICENSE", prefix / "LICENSE.mistral")
    subprocess.run([dest / exe, "--version"], check=True)
    print(f"Set FPGAFLOW_MISTRAL to {prefix}")


if __name__ == "__main__":
    main()
