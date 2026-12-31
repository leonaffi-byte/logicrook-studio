# Install on Windows

Verify the Windows archive, check the tools and start the app.

[Watch the video](https://logicrook.dev/videos/002-install-windows/) (1:48)

## Files

This lesson needs no files.

## Steps

1. **Pick the full ZIP or the app-only ZIP**

   On Windows, LogicRook ships as a portable ZIP, with no installer needed. The full archive includes chip data for all four native families. The smaller one leaves chip data out until you need a family.

2. **Check the SHA-256 hash before extracting**

   Before unpacking anything, check the download with Get-FileHash in PowerShell against SHA256SUMS.txt. Look at the computed digest, and check that it matches the line in the hash file.

3. **Keep the extracted folder together**

   Unpack the whole archive into a clean writable folder of your own and check its layout in PowerShell. Keep the executables and Guide.html right beside the toolchain folder, where the app expects its tools.

4. **Handle SmartScreen, then run doctor**

   Windows SmartScreen may warn that the app is unsigned. Once SHA-256 matches, click More info and Run anyway. Now run fpgaflow.exe doctor in PowerShell.

5. **Confirm all families and simulators report OK**

   All four native chip families report OK, along with both bundled simulators, Icarus and GHDL. The four bundled chip databases show up right below them.

6. **Check bundled and user-installed chip data**

   Next, check which chip databases are ready by running db list in PowerShell. All four families are bundled. On the smaller archive, add families with db install, and db path shows the folder.

7. **Optional LLVM for editing C in System Builder**

   You don't need a C compiler to write HDL, simulate or build. If you later edit C firmware in System Builder, install LLVM with winget, or point Choose compiler to a RISC-V GCC folder.

8. **Confirm the green Toolchain ready light**

   Now open the app and check the Start page. The green Toolchain ready dot confirms every tool was found. On the right, the card shows all four chip families ready to use.
