# Install LogicRook Studio on Windows

Download and verify a Windows release ZIP, check the bundled tools with `fpgaflow.exe doctor`, and add optional LLVM for System Builder.

Status: Planned & scripted (ready to record — video not yet published). Target length: 1:45.

## Files

This lesson needs no project files.

## Commands referenced

```powershell
# 1. Verify the downloaded ZIP against SHA256SUMS.txt from the GitHub release
Get-FileHash .\fpgaflow-studio-1.0.0-beta.5-windows-x64-full.zip -Algorithm SHA256

# 2. Check the bundled toolchain and simulators from the extracted folder
.\fpgaflow.exe version
.\fpgaflow.exe doctor
.\fpgaflow.exe db list
.\fpgaflow.exe db path

# 3. Install a missing chip database pack when using the smaller app-only ZIP
.\fpgaflow.exe db install ecp5

# 4. Optional: install LLVM (clang + ld.lld) to compile C programs in System Builder
winget install LLVM.LLVM
```

## Steps

1. **Choose the full ZIP or the smaller app-only ZIP**

   On the LogicRook Studio GitHub releases page, you'll see two Windows x64 archives for each version. The full ZIP ends in `-windows-x64-full.zip` and already includes chip databases for iCE40, ECP5, MachXO and Nexus — pick that one if you want everything ready offline. The smaller ZIP omits the chip databases so you can download only the families you actually use.

2. **Check the SHA-256 hash before extracting**

   Download `SHA256SUMS.txt` alongside the archive, open PowerShell in that folder, and run `Get-FileHash` with `-Algorithm SHA256` on the ZIP file. Compare the hash line by line with `SHA256SUMS.txt` before you unpack anything.

3. **Extract the complete archive to a writable folder**

   Extract the entire ZIP to a clean writable folder, such as `D:\logicrook-studio`. Keep `fpgaflow-studio.exe`, `fpgaflow.exe`, `Guide.html` and the sibling `toolchain` folder together — Studio looks for its native synthesis, routing and simulation tools right beside the executable.

4. **Handle the Windows SmartScreen prompt on first launch**

   Because this open-source release is not signed with a commercial certificate, Windows Defender SmartScreen may show "Windows protected your PC" the first time you open `fpgaflow-studio.exe`. Once you have checked the SHA-256 hash against the GitHub release, click More info and then Run anyway.

5. **Run fpgaflow.exe doctor to check tools and simulators**

   Open PowerShell in the extracted folder and run `.\fpgaflow.exe doctor`. Confirm that iCE40, ECP5, MachXO2/3/3D and Nexus all report OK, along with the bundled Icarus Verilog (`iverilog.exe` and `vvp.exe`) and GHDL (`ghdl.exe`) simulators. Optional lines for OpenXC7, Gowin, Cyclone V or GateMate only matter when you target those chips.

6. **Check or install chip databases**

   Run `.\fpgaflow.exe db list` to see which chip databases are bundled or installed. With the smaller ZIP, install any family you need from **Start → Manage databases** or by running `.\fpgaflow.exe db install ecp5`. User-installed packs live in `%LOCALAPPDATA%\FPGAFlow Studio\databases\<version>`, which `.\fpgaflow.exe db path` prints for you.

7. **Add optional LLVM if you plan to edit C in System Builder**

   You don't need a C compiler to write HDL, run simulations or try the precompiled RISC-V example. When you want to edit and recompile C firmware in System Builder, run `winget install LLVM.LLVM` — or unpack the xPack GNU RISC-V Embedded GCC and point **Choose compiler** on the System page to `riscv-none-elf-gcc.exe`.

8. **Open Studio and confirm the green Toolchain ready light**

   Double-click `fpgaflow-studio.exe` and check the green Toolchain ready dot in the corner. You can also open `Guide.html` anytime for the offline handbook, then move on to Lesson 101 to run your first self-test.
