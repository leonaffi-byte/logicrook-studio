# Install on Linux and macOS

Verify the archive or disk image, install and test the tools.

[Watch the video](https://logicrook.dev/videos/003-install-linux-macos/) (2:01)

## Files

This lesson needs no files.

## Steps

1. **Download the archive and SHA256SUMS.txt**

   On Linux, download the full archive with all four chip databases, or the smaller build. Save SHA256SUMS.txt beside it. Keeping both together lets you verify the file before unpacking.

2. **Verify the Linux archive with sha256sum**

   Check the hash against the published list first. Run sha256sum on the line for your archive. OK means the download matches byte for byte.

3. **Check Ubuntu 24.04 libraries and simulators**

   The Linux build expects Ubuntu 24.04 libraries, including Boost 1.83, Tcl 8.6, readline and libffi. These runtime packages are installed here, along with Icarus for Verilog and GHDL for VHDL, plus optional clang and lld.

4. **Run install.sh into ~/.local/fpgaflow**

   Run install.sh with the archive and prefix. It checks the hash and adds a safety marker so other folders stay untouched. Both checks passed and the prefix is ready, and CLI and app symlinks land in local bin.

5. **Confirm tools and databases with fpgaflow doctor**

   Make sure your local bin folder is on PATH, then run fpgaflow doctor to inspect every tool. All four chip families and both simulators say OK. Next, run fpgaflow db list to confirm all four bundled chip databases are ready.

6. **macOS: verify the DMG and copy the app**

   On macOS 13 or newer, pick the arm64 or x86_64 DMG and verify its hash with shasum. Check that digest against SHA256SUMS.txt. Open the image, copy the app into Applications and keep its bundle intact.

7. **macOS: install Homebrew simulator and LLVM**

   To simulate designs on a Mac, install the Verilog simulator with Homebrew. Add optional LLVM and lld for C firmware, since Apple clang lacks RISC-V.

8. **Open Toolchain settings and run a self-test**

   Launch LogicRook on either system and open Toolchain details. Every family and simulator shows green. Under Self-test, click Run to build and verify a tiny design. Passed means you are ready to build.
