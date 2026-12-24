# Experimental SiliconBlue iCE65 builds

The [driver](../../scripts/open_ice65.py) produces a raw SRAM configuration image from Verilog, an exact order code and a complete PCF. **Unverified on hardware.** All example pins are artificial. Never program these examples. The driver has no board model, voltage checks or timing analysis.

~~~sh
python scripts/open_ice65.py --device ICE65L04F-LCB132C --source results/open-ice65/counter.v --top top --pcf results/open-ice65/counter.pcf --yosys toolchain/bin/fpgaflow-synth --out ice65-trial
~~~

Use an absent output directory. On Windows append `.exe` to the synthesis tool. Repeat `--source` in compilation order. Each non-comment PCF line must have the form `set_io port ball`. Name individual bus bits, for example `led[0]`. The driver writes `summary.json` and publishes `design.bin` only after verification.

## Coverage

The [catalog](../../lib/open_ice65.tsv) lists all 50 exact codes. The [sweep](sweep.csv) records the image size, hash, trial balls, logic usage and switch count for each build. The five-bit enabled counter was synthesized and routed separately for every code. Each model/package pair also passed the five additional designs below, giving 120 builds. Temperature and speed suffixes select the same untimed fabric.

| Device | Checked packages | Order construction | Codes |
|---|---|---|---:|
| iCE65L01 | CB81, CB121, CB132, VQ100 | ICE65L01F- plus L or T, package and C or I | 16 |
| iCE65L04 | CB132, CB196, CB284, VQ100 | ICE65L04F- plus L or T, package and C or I | 16 |
| iCE65L08 | CB132, CB196, CB284 | ICE65L08F- plus L or T, package and C or I | 12 |
| iCE65P04 | CB121, CB196, CB284 | ICE65P04F-T plus package and C or I | 6 |

The order fields come from Figure 2 and the package choices from Table 2 of each data sheet. Availability today is unknown. The QFN84 bond in Project Combine uses ball-style labels, so QN84 is excluded. The catalog omits bare die, special-order wafer packages and undocumented combinations. Configuration pads are excluded. The west bank with differential drive settings on L04, L08 and P04 is refused. Check exact pin compatibility independently.

Existing iCE40LM1K, LM2K and LM4K orders already use the project's patched IceStorm and nextpnr-ice40 path. See [18 checked orders](../open-lattice/orders.csv) for CM36, CM49 and SWG25TR, two shipping variants per pair. The [engineering sweep](../open-lattice/ice40-engineering.csv) also includes LM4K FC36 and UMG225. These remain on their existing flow and contribute zero new orders.

## Implementation and checks

* Yosys maps the design to the common iCE primitives with `synth_ice40 -noabc`. A single-use LUT and its register can occupy one LC. The placer groups positive-edge registers by clock, enable and reset, and breaks long carry chains into PLBs using a majority gate for carry injection and I3 for extraction.
* The router resolves Project Combine connector passes to physical wires and searches backwards from each load to the routed tree. Conflicting wires receive increasing penalties on successive passes. The graph excludes corner wraps. This is a compact placer for small designs. Congestion, a missing path or a shared-control conflict can reject an otherwise feasible design.
* [Flip-flops](ff.v) exercise enable and synchronous and asynchronous set/reset. [Pads](pads.v) exercise an SB_GB on a global-capable input, a registered bidirectional SB_IO and a registered output. [Tri-state RTL](tri.v) exercises inferred output enable. [Block RAM](ram.v) uses a 256 by 16 SB_RAM40_4K with distinct initialization words. Ordinary clocks can use local routing. Dedicated pad clocks use the global root and applicable column buffer. The [fabric clock fixture](fabric.v) feeds SB_GB from a LUT via IMUX_IO_EXTRA. SB_GB is limited to clock loads. No DDR, negative edges, pull-ups, differential standards, PLL, wider/narrower RAM, flash programming or NVCM programming is supported.
* The [codec](../../scripts/open_ice65_image.py) writes four mirrored CRAM banks and four BRAM banks in two sections each, with command checks, CRC-16 and wakeup. The [decoder](../../scripts/open_ice65_route.py) parses activated muxes and buffers, checks for shorts, cycles and stray switches and traces loads to physical drivers. The [comparison](../../scripts/open_ice65_verify.py) checks the recovered LUTs, register controls, carry equations, IO modes and RAM terminals against synthesis, using placement to identify outputs. RAM data, global selections and control bits are checked before export. Encoder and decoder share Project Combine tables. These checks cannot detect every error in the database or assumptions about common primitives.
* For an independent check the same driver internals placed all six fixtures on iCE40LP1K CM49 with [two pin layouts](lp1k.csv), including one spanning all four edges. IceStorm `iceunpack` and `icepack` reproduced the complete streams apart from the optional empty comment header. `icebox_vlog -R` recovered Verilog from the images. Each recovered design matched RTL in Icarus for 2,400 cycles. This checks the shared architecture and stream format on the control die. No independent iCE65 hardware result is available.
* The [tests](../../tests/nextpnr/test_open_ice65.py) corrupt headers, CRC, wakeup and payload. Additional LUT, pad, route, global and RAM mutations are reserialized with valid CRCs. A changed synthesized truth table is rejected as well.

## Reproduction

~~~sh
python scripts/open_ice65_db.py siliconblue.txt --check
python tests/nextpnr/test_open_ice65.py
python tests/nextpnr/test_open_ice65.py --yosys toolchain/bin/fpgaflow-synth --sweep --lp1k trial-lp1k
python3 tests/nextpnr/test_open_ice65.py --replay trial-lp1k --cells /usr/share/yosys/ice40/cells_sim.v
~~~

The final command needs IceStorm and Icarus in PATH. The output of the preceding command can be passed from Windows into WSL. Use a fresh directory for `--lp1k`. With `--sweep`, add `--write-evidence` only to regenerate the CSV.

On Windows, six alternating runs of the L04 CB132 counter measured median wall times of 1.095 s with ABC9 and separate LUTs/registers and 0.838 s with built-in LUT mapping and packing. The control kept the same verification. Usage fell from 16 to 11 LCs and 63 to 52 switches. The route and readback portion alone measured 26.6 and 27.5 ms respectively. Most time was spent in synthesis. Timings vary with host load.

## Sources

The [generator](../../scripts/open_ice65_db.py) checks the SHA-256 of [Project Combine siliconblue.txt](https://raw.githubusercontent.com/prjunnamed/prjcombine/234343d23e737e57f2727630e19008b509d7d522/databases/siliconblue.txt) at revision `234343d23e737e57f2727630e19008b509d7d522`, under the 0BSD option. The [geometry and stream reader](https://github.com/prjunnamed/prjcombine/tree/234343d23e737e57f2727630e19008b509d7d522/public/siliconblue/src) are from the same revision.

| Document | SHA-256 |
|---|---|
| [L-Series 2.42](https://0x04.net/~mwk/doc/siliconblue/ice65/iCE65L-SeriesDataSheet.PDF) | d839335fe7c8b41ab1f1068227d4c08c0f7930ee4d49b57e476155d502591465 |
| [P-Series 1.31](https://0x04.net/~mwk/doc/siliconblue/ice65/iCE65P-SeriesDataSheet.PDF) | 6df7b84a8f5eefc4a22851f159a01219ad6545410f8c327638d789a6771d8e13 |
| siliconblue.txt | 903b2b029032684ba4b1204965d62938a014d708e128ddd68e185cfdeca77d18 |
| chip.rs | ec1b005490622b81198c8975520fa7b52cfd27fc99e5469f624420304a2594b1 |
| expand.rs | 4d27e60b1b6c3de9a3d7ca2458d86fafecd1960d2104a117a8d3ac19d80be5d4 |
| expanded.rs | 5c8cd1db5a9b206938f86b18f0c0eecfdbd74015fe621bcbe64fe2808f414d7f |
| bitstream.rs | 944906990725136f354bb809e2a8962e82dfee417ab9b8bcb3fbb250ee9a9e0a |
