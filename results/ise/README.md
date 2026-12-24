# Optional External Xilinx ISE 14.7 Bitstream Flow

[`scripts/build_ise.py`](../../scripts/build_ise.py) provides an optional standalone command-line wrapper around a user-installed **Xilinx ISE Design Suite 14.7** toolchain (`xst`, `ngdbuild`, `map`, `par`, `trce`, `bitgen`) to produce an **unverified `design.bit`** from Verilog-2001 or VHDL sources and a User Constraints File (`.ucf`).

LogicRook Studio does **not** distribute Xilinx ISE binaries, device databases, or licenses, and this script **never** programs hardware.

## Supported and Refused Devices (`lib/synth_xilinx.tsv`)

[`lib/ise_devices.tsv`](../../lib/ise_devices.tsv) covers **101 base devices across 10 legacy Xilinx families** from [`lib/synth_xilinx.tsv`](../../lib/synth_xilinx.tsv) that are supported by ISE Design Suite 14.7. All remaining **163 base devices** in `lib/synth_xilinx.tsv` are **explicitly refused** rather than guessed:

| Category | Families (`lib/synth_xilinx.tsv`) | Base Devices | `build_ise.py` Policy | Primary Reference |
| :--- | :--- | ---: | :--- | :--- |
| **Supported (ISE 14.7, XST UG687)** | Spartan-6 (13), Virtex-6 (17) | 30 | Supported (full part required) | UG631, UG687, DS160, DS150, DS153 |
| **Supported (ISE 14.7, XST UG627)** | Virtex-5 (26), Virtex-4 (17), Spartan-3A DSP (2), Spartan-3A (5), Spartan-3AN (5), Spartan-3E (5), Spartan-3 (8), Spartan-3L (3) | 71 | Supported (full part required; WebPACK covers smaller densities, larger densities require full ISE Logic/System Edition license) | UG631, UG627, DS100, DS112, DS610, DS529, DS557, DS312, DS099, DS313 |
| **Refused (Vivado targets)** | Virtex-7 (11), Kintex UltraScale (7), Virtex UltraScale (7), Spartan/Artix/Kintex/Virtex/Zynq UltraScale+ (81) | 106 | Refused — use Vivado flow | UG631, DS180, DS890 |
| **Refused (Pre-ISE-11 legacy)** | Virtex-II Pro (11), Virtex-II (11), Virtex-E (13), Spartan-IIE (7), Virtex (9), Spartan-II (6) | 57 | Refused — dropped after ISE 10.1, not supported in ISE 14.7 | UG631 |

> **Full ISE part required:** Bare base names (e.g. `XC6SLX9`) are refused. Provide a full part specifying device, package, and speed grade in any canonical ISE spelling (`xc6slx9-2-tqg144`, `xc6slx9-tqg144-2`, or `xc6slx9tqg144-2`). The script validates the base device, family speed grade, and package prefix statically and relies on the installed ISE device database plus post-MAP/TRACE/BitGen report checks to verify exact package/speed existence.

## CLI Usage

```sh
python scripts/build_ise.py \
  --device xc6slx9-2-tqg144 \
  --top top \
  --source top.v \
  --ucf pins.ucf \
  --out spartan6-run \
  --ise-bin /opt/Xilinx/14.7/ISE_DS/ISE/bin/lin64
```

### Arguments

- `--device <full-ISE-part>` (required): Full ISE 14.7 part number (e.g. `xc6slx9-2-tqg144`, `xc3s500e-4-fg320`, `xc4vlx25-10-ff668`, `xc5vlx50-1-ff676`, `xc6vlx75t-1-ff484`).
- `--top <name>` (required): Top-level HDL module/entity identifier.
- `--source <file>` (required, repeatable): Self-contained `.v`, `.vhd`, or `.vhdl` files in compilation order. SystemVerilog (`.sv`) is explicitly refused because ISE 14.7 XST does not support SystemVerilog.
- `--ucf <file>` (required): Xilinx ISE User Constraints File containing explicit `NET "..." LOC = ...;` assignments (and optional `IOSTANDARD`, `TNM_NET`, `TIMESPEC`).
- `--out <NEWFOLDER>` (required): New output directory. Existing directories are refused so stale `design.bit` files are never reused or overwritten.
- `--ise-bin <dir>` (optional): Directory containing `xst`, `ngdbuild`, `map`, `par`, `trce`, and `bitgen`. If omitted, searches `ISE_BIN`, then `$XILINX/bin/{nt64,nt,lin64,lin}`, then `PATH`.
- `--effort {std,high}` (optional, default `high`): Implementation effort level (`-ol`) passed to `map` and `par`.

## Pipeline Stages & Output Validation

Every run executes inside a fresh temporary directory and invokes the standard UG628 command-line sequence:

1. **Synthesis (`xst`)**: `xst -ifn design.xst -ofn design.syr` using a generated `design.prj` (`verilog work "..."` / `vhdl work "..."`) and `design.xst` (`-ifmt mixed -ofmt NGC -p <part> -top <top>`). Checks exit code, non-empty `design.ngc`, and zero errors in `design.syr`.
2. **Translate (`ngdbuild`)**: `ngdbuild -dd _ngo -nt timestamp -uc design.ucf -p <part> design.ngc design.ngd`. Checks exit code, non-empty `design.ngd`, and `Number of errors: 0` in `design.bld`.
3. **Map (`map`)**: `map -p <part> -w -ol <effort> -o design_map.ncd design.ngd design.pcf`. Checks exit code and validates `Target Device`, `Target Package`, `Target Speed`, `Number of errors: 0`, and that `Number of bonded IOBs` equals the UCF `LOC` pin count (catching auto-placed unconstrained pins).
4. **Place & Route (`par`)**: `par -w -ol <effort> design_map.ncd design.ncd design.pcf`. Checks `All signals are completely routed`, inspects `design.unroutes`, and cross-checks `design_pad.csv` so every used signal is `LOCATED` on its exact UCF pin (normalizing `<N>`/`[N]` bus notation) and matches any UCF `IOSTANDARD`.
5. **Static Timing Analysis (`trce`)**: `trce -v 3 -o design.twr design.ncd design.pcf`. Checks target part header, `0 timing errors`, and `All constraints were met` whenever the UCF contains timing constraints.
6. **Bitstream Generation (`bitgen`)**: `bitgen -w design.ncd design.bit design.pcf` (DRC strictly enabled; `-d` is never passed). Checks `DRC detected 0 errors` in `design.bgn`, validates the Xilinx `.bit` TLV binary header magic, confirms field `'b'` matches the target `<device><package>`, confirms field `'e'` payload byte count matches file size, and confirms the Xilinx configuration sync word `0xAA995566` is present.

`design.bit` is exported to `<out>/design.bit` **only** if all 6 stages and every post-build check pass. Diagnostic reports (`build.log`, `.syr`, `.bld`, `_map.mrp`, `.par`, `_pad.csv`, `.twr`, `.bgn`, `summary.json`) are copied to `<out>`.

## Primary Official Xilinx / AMD Documentation

- **UG628** — *Command Line Tools User Guide (ISE Design Suite 14.7)*: <https://www.xilinx.com/support/documentation/sw_manuals/xilinx14_7/devref.pdf> (also indexed on <https://docs.amd.com>)
- **UG687** — *XST User Guide for Virtex-6, Spartan-6, and 7 Series Devices (ISE 14.7)*: <https://www.xilinx.com/support/documentation/sw_manuals/xilinx14_7/xst_v6s6.pdf>
- **UG627** — *XST User Guide for Virtex-4, Virtex-5, Spartan-3, and Newer CPLD Devices (ISE 14.7)*: <https://www.xilinx.com/support/documentation/sw_manuals/xilinx14_7/xst.pdf>
- **UG625** — *Constraints Guide (UCF syntax, ISE 14.7)*: <https://www.xilinx.com/support/documentation/sw_manuals/xilinx14_7/cgd.pdf>
- **UG631** — *ISE Design Suite 14: Release Notes, Installation, and Licensing*: <https://www.xilinx.com/support/documentation/sw_manuals/xilinx14_7/irn.pdf>
- **UG380** — *Spartan-6 FPGA Configuration User Guide* (sync word `0xAA995566`, bitstream packet format): <https://www.xilinx.com/support/documentation/user_guides/ug380.pdf>

## Verification Status (What Actually Ran)

- **No local Xilinx ISE installation was found** on this Windows host (`PATH`, the default Xilinx folders, `Program Files`) or in WSL `Ubuntu-24.04`.
- **No real Xilinx ISE build was executed here.** All tests executed in [`tests/nextpnr/test_ise.py`](../../tests/nextpnr/test_ise.py) used **offline unit tests and synthetic fake executables** to verify catalog consistency, explicit refusals, UCF validation, exact UG628 command generation, report/bitstream validation, and 13 failure modes.
- To run the opt-in real ISE build test on a machine with ISE 14.7 installed:
  ```sh
  ISE_BIN=/opt/Xilinx/14.7/ISE_DS/ISE/bin/lin64 python tests/nextpnr/test_ise.py
  ```
- Any generated `design.bit` is explicitly labeled **Unverified**. It does not prove hardware electrical safety, bank voltage compatibility, unused-pin pull behavior, startup clock selection, or board operation.

## Limitations

- **No SystemVerilog**: ISE 14.7 XST only accepts Verilog-2001 (`.v`) and VHDL (`.vhd`/`.vhdl`).
- **Standalone HDL files only**: Sources are copied to private filenames in a temporary directory; Verilog `` `include `` trees, CoreGen/EDK IP projects, and `.xise` project files are out of scope.
- **Edition & OS requirements**: Larger devices in Spartan-6, Virtex-4/5/6, and Spartan-3 require a licensed ISE Logic/System Edition rather than free WebPACK. On Windows 10/11, AMD/Xilinx officially delivers ISE 14.7 via an Oracle Linux VM rather than native Windows binaries.
- **Spartan-3L**: Included because ISE 14.7 targets Spartan-3L under `spartan3`, though the silicon is long-discontinued; installations missing `XC3S*L` device files will fail during `xst`/`ngdbuild`.
- **BitGen defaults**: BitGen runs with default configuration options (startup clock, unused pin pull-down, uncompressed). Review `design.bgn` and board schematics independently before programming any FPGA.
