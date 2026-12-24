# Experimental Opt-In Xilinx ISE 10.1 Bitstream Flow (Pre-ISE-11 Legacy Devices)

> **Experimental Status:** This backend has **not** been executed against a real Xilinx ISE 10.1 installation in this repository. All automated verification so far is offline (unit tests and synthetic fake executables). Generated bitstreams are explicitly marked `experimental-unverified`.

[`scripts/build_ise10.py`](../../scripts/build_ise10.py) is a **separate, opt-in** command-line wrapper around a user-installed **Xilinx ISE Design Suite 10.1** (e.g. ISE 10.1 SP3 / `10.1.03`) toolchain (`xst`, `ngdbuild`, `map`, `par`, `trce`, `bitgen`) to produce an **experimental unverified `design.bit`** for the 57 pre-ISE-11 legacy Xilinx FPGA devices dropped after ISE 10.1.

LogicRook Studio does **not** distribute Xilinx ISE binaries, device databases, or licenses, and this script **never** programs hardware. It reuses shared parsing, UCF, XST script generation, report validation, and `.bit` header checking directly from [`scripts/build_ise.py`](../../scripts/build_ise.py).

## Supported and Refused Devices (`lib/synth_xilinx.tsv`)

[`lib/ise10_devices.tsv`](../../lib/ise10_devices.tsv) covers all **57 pre-ISE-11 base devices across 6 legacy Xilinx families** from [`lib/synth_xilinx.tsv`](../../lib/synth_xilinx.tsv). All remaining **207 base devices** in `lib/synth_xilinx.tsv` are **explicitly refused** rather than guessed:

| Category | Families (`lib/synth_xilinx.tsv`) | Base Devices | `build_ise10.py` Policy | Primary Reference |
| :--- | :--- | ---: | :--- | :--- |
| **Supported (ISE 10.1)** | Virtex-II Pro (11, incl. XC2VPX20/XC2VPX70), Virtex-II (11), Virtex-E (13, incl. Virtex-EM XCV405E/XCV812E), Spartan-IIE (7), Virtex (9), Spartan-II (6) | 57 | Supported (experimental; full part + ISE 10.1 installation required) | AR 15938, ISE 10.1 `xst.pdf` / `devref.pdf`, DS083, DS110, DS031, DS022, DS025, DS077, DS003, DS001 |
| **Refused (ISE 14.7 targets)** | Spartan-6 (13), Virtex-6 (17), Virtex-5 (26), Virtex-4 (17), Spartan-3A DSP (2), Spartan-3A (5), Spartan-3AN (5), Spartan-3E (5), Spartan-3 (8), Spartan-3L (3) | 101 | Refused — use [`scripts/build_ise.py`](../../scripts/build_ise.py) (ISE 14.7) | UG631, [`lib/ise_devices.tsv`](../../lib/ise_devices.tsv) |
| **Refused (Vivado targets)** | Virtex-7 (11), Kintex UltraScale (7), Virtex UltraScale (7), Spartan/Artix/Kintex/Virtex/Zynq UltraScale+ (81) | 106 | Refused — use Vivado flow | UG631, DS180, DS890 |

> **Full ISE 10.1 part required:** Bare base names (e.g. `XC2S50`, `XC2VP30`, `XCV300`) are refused. Provide a full part specifying device, package, and speed grade in any canonical ISE spelling (`xc2s50-5-tq144`, `xc2s50-tq144-5`, or `xc2s50tq144-5`).

## CLI Usage

The CLI matches [`scripts/build_ise.py`](../../scripts/build_ise.py):

```sh
python scripts/build_ise10.py \
  --device xc2s50-5-tq144 \
  --top top \
  --source top.v \
  --ucf pins.ucf \
  --out spartan2-run \
  --ise-bin /opt/Xilinx/10.1/ISE/bin/lin
```

### Arguments

- `--device <full-ISE10-part>` (required): Full ISE 10.1 part number (e.g. `xc2s50-5-tq144`, `xc2s200e-6-pq208`, `xcv300-4-pq240`, `xcv1000e-6-bg560`, `xc2v1000-4-fg456`, `xc2vp30-6-ff896`).
- `--top <name>` (required): Top-level HDL module/entity identifier.
- `--source <file>` (required, repeatable): Self-contained `.v`, `.vhd`, or `.vhdl` files in compilation order. SystemVerilog (`.sv`) is explicitly refused because ISE 10.1 XST does not support SystemVerilog.
- `--ucf <file>` (required): Xilinx ISE User Constraints File containing explicit `NET "..." LOC = ...;` assignments (and optional `IOSTANDARD`, `TNM_NET`, `TIMESPEC`).
- `--out <NEWFOLDER>` (required): New output directory. Existing directories are refused so stale `design.bit` files are never reused or overwritten.
- `--ise-bin <dir>` (optional): Directory containing ISE 10.1 `xst`, `ngdbuild`, `map`, `par`, `trce`, and `bitgen`. If omitted, searches `ISE10_BIN`, then `ISE_BIN`, then `$XILINX/bin/{nt,nt64,lin,lin64}`, then `PATH`.
- `--effort {std,high}` (optional, default `high`): Implementation effort level (`-ol`) passed to `par`.

## Pipeline Stages & ISE 10.1-Specific Safeguards

Every run executes in a fresh temporary directory and invokes the 6-stage ISE 10.1 *Development System Reference Guide* pipeline:

1. **Synthesis (`xst`)**: `xst -ifn design.xst -ofn design.syr` using `design.prj` (`verilog work "..."` / `vhdl work "..."`) and `design.xst` (`-ifmt mixed -ofmt NGC -p <part> -top <top>`). Verifies non-empty `design.ngc`, zero errors in `design.syr`, and an `ISE 10.1` release banner.
2. **Translate (`ngdbuild`)**: `ngdbuild -dd _ngo -nt timestamp -uc design.ucf -p <part> design.ngc design.ngd`. Verifies non-empty `design.ngd`, `Number of errors: 0`, and `Release 10.1` in `design.bld`.
3. **Map (`map`)**: `map -p <part> -w -o design_map.ncd design.ngd design.pcf`.
   - **Key difference from ISE 14.7:** ISE 10.1 `map -ol` requires timing-driven mapping (`-timing`), which is unsupported on original Virtex, Virtex-E, Spartan-II, and Spartan-IIE architectures. `map` therefore omits `-ol` and `-timing`, while `par` receives `-ol <effort>`.
   - Validates `Release 10.1`, `Target Device`/`Target Package`/`Target Speed`, `Number of errors: 0`, and accepts both `Number of External IOBs` (Virtex / Virtex-E / Spartan-II / Spartan-IIE) and `Number of bonded IOBs` (Virtex-II / Virtex-II Pro) while requiring exact equality with the UCF `LOC` pin count.
4. **Place & Route (`par`)**: `par -w -ol <effort> design_map.ncd design.ncd design.pcf`. Verifies `Release 10.1`, `All signals are completely routed`, `design.unroutes`, and cross-checks `design_pad.csv` (`LOCATED` pins + `IOSTANDARD`).
5. **Static Timing Analysis (`trce`)**: `trce -v 3 -o design.twr design.ncd design.pcf`. Verifies `Release 10.1`, part header, `0 timing errors`, and `All constraints were met` whenever the UCF contains timing constraints.
6. **Bitstream Generation (`bitgen`)**: `bitgen -w design.ncd design.bit design.pcf` (DRC strictly enabled; `-d` is never passed). Verifies `Release 10.1`, `DRC detected 0 errors` in `design.bgn`, Xilinx `.bit` TLV binary header magic, field `'b'` match (e.g. `2s50tq144`, `v300pq240`, `2vp30ff896`), field `'e'` payload byte length, and the Xilinx configuration sync word `0xAA995566` (XAPP151 / UG002 / UG012).

### Toolchain Release Guard

Every stage report must contain a `Release 10.1...` banner. If `--ise-bin` accidentally points to ISE 11.1–14.7 (which dropped these 6 families), the build fails closed and refuses to export `design.bit`.

## Primary Official Xilinx / AMD Documentation

- **Xilinx Answer Record 15938 / ISE 10.1 Release Notes**: ISE 10.1 is the final ISE release supporting Virtex, Virtex-E, Spartan-II, Spartan-IIE, Virtex-II, and Virtex-II Pro/Pro X (dropped in ISE 11.1).
- **ISE 10.1 XST User Guide (`xst.pdf`)**: <http://www.xilinx.com/itp/xilinx10/books/docs/xst/xst.pdf>
- **ISE 10.1 Development System Reference Guide (`devref.pdf`)**: Command-line syntax for `ngdbuild`, `map`, `par`, `trce`, `bitgen` (ISE 10.1 documentation set: <http://toolbox.xilinx.com/docsan/xilinx10/books/manuals.pdf>).
- **XAPP151** — *Virtex Series Configuration Architecture User Guide* (sync word `0xAA995566` and configuration frame/packet structure).
- **Device Data Sheets**: **DS001** (Spartan-II), **DS077** (Spartan-IIE), **DS003** (Virtex), **DS022** (Virtex-E), **DS025** (Virtex-EM: `XCV405E`, `XCV812E`), **DS031** (Virtex-II), **DS083** / **DS110** (Virtex-II Pro / Virtex-II Pro X: `XC2VPX20`, `XC2VPX70`).

## Verification Status (What Actually Ran)

- **No local Xilinx ISE 10.1 installation is available on this machine.**
- **No real Xilinx ISE 10.1 build was executed here.** All automated checks in [`tests/nextpnr/test_ise10.py`](../../tests/nextpnr/test_ise10.py) are **offline unit tests and synthetic fake executable tests** covering exact 57-device catalog partitioning, explicit refusals (ISE 14.7, Vivado, bare parts, bad speeds/packages, wrong ISE release banners), UCF validation, ISE 10.1 command generation, report/bitstream validation, and 14 failure modes.
- To run the opt-in real ISE 10.1 build test on a machine/VM with ISE 10.1 installed:
  ```sh
  ISE10_BIN=/opt/Xilinx/10.1/ISE/bin/lin python tests/nextpnr/test_ise10.py
  ```

## Limitations

- **Experimental / unverified against real ISE 10.1 binaries**: Exact report whitespace or optional package combinations in a specific ISE 10.1 service pack (`10.1`, `10.1.01`, `10.1.02`, `10.1.03`) have not been tested against live vendor executables here.
- **OS & legacy host requirements**: Xilinx ISE 10.1 is a 2008-era toolchain that typically requires a Windows XP/7 VM or legacy 32-bit/64-bit Linux environment rather than modern Windows 10/11 or current Linux distributions.
- **Edition licensing limits**: Free ISE 10.1 WebPACK only included smaller densities (e.g., Spartan-II/IIE, smaller Virtex-II/II Pro); larger densities and original Virtex/Virtex-E/Virtex-EM/Virtex-II Pro X devices require a full ISE 10.1 Foundation installation/registration.
- **Discontinued silicon**: All 57 devices in these 6 families are long End-of-Life (EOL).
- **No SystemVerilog / standalone HDL only**: ISE 10.1 XST accepts Verilog-2001 (`.v`) and VHDL (`.vhd`/`.vhdl`) standalone files; `.sv`, Verilog `` `include `` trees, CoreGen/EDK IP, and `.ise` project files are out of scope.
- **BitGen defaults**: BitGen runs with default configuration options. Review `design.bgn`, `design_pad.csv`, and board schematics independently before programming any FPGA.
