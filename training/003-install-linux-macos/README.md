# Install LogicRook Studio on Linux and macOS

Install a verified Linux tarball with `scripts/install.sh --from-archive` or open the macOS disk image, then add simulators and optional LLVM.

Status: Planned & scripted (ready to record — video not yet published). Target length: 1:55.

## Files

This lesson needs no project files.

## Commands referenced

```sh
# Linux (Ubuntu 24.04): install runtime libraries and simulators
sudo apt install libboost-filesystem1.83.0 libboost-iostreams1.83.0 \
  libboost-program-options1.83.0 libboost-thread1.83.0 \
  libreadline8t64 libtcl8.6 libffi8 iverilog ghdl

# Linux: verify against SHA256SUMS.txt and install into ~/.local/fpgaflow
scripts/install.sh --from-archive fpgaflow-studio-1.0.0-beta.5-linux-x86_64-full.tar.gz

# Linux: check tools and databases
fpgaflow doctor
fpgaflow db list

# Linux (optional): RISC-V C compiler for System Builder
sudo apt install clang lld
```

```sh
# macOS: check the disk image hash against SHA256SUMS.txt
shasum -a 256 fpgaflow-studio-1.0.0-beta.5-macos-arm64-full.dmg

# macOS: install Icarus Verilog (and optional LLVM for System Builder)
brew install icarus-verilog
brew install llvm lld
```

## Steps

1. **Linux: download the tarball and SHA256SUMS.txt together**

   On Linux x86_64, download either the `-full.tar.gz` bundle with all four native chip databases or the smaller archive, and save `SHA256SUMS.txt` in the same folder. Keeping both files side by side lets the installer check the archive hash automatically.

2. **Linux: install Ubuntu 24.04 runtime libraries and simulators**

   The Linux release is built on Ubuntu 24.04 and expects Boost 1.83, Tcl 8.6, readline, libffi and glibc 2.39 or newer. Install those shared libraries together with Icarus Verilog and GHDL in one `apt install` command so both synthesis tools and simulators run cleanly.

3. **Linux: run scripts/install.sh --from-archive**

   From the repository checkout, run `scripts/install.sh --from-archive` with the path to your downloaded archive. It checks `SHA256SUMS.txt`, unpacks into `~/.local/fpgaflow` using a `.fpgaflow-install` marker so it never overwrites an unrelated folder, symlinks `fpgaflow` and `fpgaflow-studio` into `~/.local/bin`, and creates a desktop entry.

4. **Linux: confirm tools, databases and optional RISC-V compiler**

   Make sure `~/.local/bin` is on your `PATH`, then run `fpgaflow doctor` and `fpgaflow db list`. If you chose the smaller bundle, install any family pack with `fpgaflow db install ecp5` or from **Settings → Chip databases** — packs go under `~/.local/share/fpgaflow-studio/<version>`. For System Builder C editing, add `sudo apt install clang lld`.

5. **macOS: verify and open the matching .dmg**

   On macOS 13 or newer, download the `.dmg` matching your Mac — `arm64` for Apple Silicon or `x86_64` for Intel — and check it against `SHA256SUMS.txt` with `shasum -a 256`. Open the disk image and copy LogicRook Studio into `/Applications`, keeping the application bundle intact so Studio can find its bundled toolchain inside.

6. **macOS: install Icarus Verilog and optional LLVM via Homebrew**

   To simulate Verilog and run virtual boards from macOS, install Icarus Verilog with `brew install icarus-verilog` so `iverilog` and `vvp` are on `PATH`. If you want to compile C firmware in System Builder, also run `brew install llvm lld` — Apple's built-in `clang` cannot target RISC-V.

7. **Check Settings → Toolchain and run a self-test**

   Launch LogicRook Studio on either system, open **Settings → Toolchain**, confirm the green status for your target families and simulators, and click **Run** under **Self-test**. Once it passes, you're ready for your first project.
