# Additional synthesis targets

The [catalog](../../lib/synth_other.tsv) maps device names and aliases to 15 Yosys configurations. A name selects the family's cells. Yosys does not check the selected density, speed grade, package, hard peripherals or available pins. The two Analog Devices process targets and QuickLogic K6N10f name architectures. The SoC entries cover only programmable logic.

For physical implementation, consult the [external driver table](../bitstreams/README.md). QuickLogic EOS-S3 has real image results. ACE, Radiant, Libero, Efinity, Tang Dynasty and nxpython are experimental.

## Reproduce the mapping check

Save this design as `counter.v`.

```verilog
module top(input clk, input enable, output reg [7:0] q);
    always @(posedge clk)
        if (enable) q <= q + 1;
endmodule
```

Run `fpgaflow synth counter.v --top top --device EG4S20 -o eagle-counter` in a directory where `eagle-counter` is new or empty. Inspect the cell counts in `synthesis.json` and the netlist in `synth.json`. Repeat with another sample target and output directory to compare mappings.

For the direct tests, the Windows build of Yosys 0.70+post ran `read_verilog counter.v`, the indicated pass with `-top top`, `check -assert` and `write_json net.json`. Each run passed and the top module contained eight instances of the indicated register cell. We tested each mapper setting once on this design, without placement, routing, timing, equivalence or hardware tests.

| Sample target | Yosys pass and options | Register cell |
|---|---|---|
| HD1000 | `synth_achronix` | `DFF` |
| T40LP | `synth_analogdevices -tech t40lp` | `FFRE` |
| T16FFC | `synth_analogdevices -tech t16ffc` | `FFRE` |
| EG4S20 | `synth_anlogic` | `AL_MAP_SEQ` |
| T20 | `synth_efinix` | `EFX_FF` |
| Ti60 or Tz75 | `synth_efinix -nobram` | `EFX_FF` |
| LFD2NX-9, LFD2NX-17 | `synth_lattice -family lfd2nx` | `FD1P3IX` |
| LIFCL-33, LIFCL-33U | `synth_lattice -family lifcl` | `FD1P3IX` |
| M2GL025 or M2S050 | `synth_sf2` | `SLE` |
| MPF100T | `synth_microchip -family polarfire` | `SLE` |
| NX1H35AS | `synth_nanoxplore -family medium` | `NX_DFF` |
| NX1H140ATSP | `synth_nanoxplore -family large` | `NX_DFF` |
| NX2H540TSC | `synth_nanoxplore -family ultra` | `NX_DFF` |
| EOS-S3 | `synth_quicklogic -family pp3` | `dffepc` |
| QLF_K6N10F | `synth_quicklogic -family qlf_k6n10f` | `sdffsre` |

## Device sources and limits

- **Achronix and Analog Devices.** The [Speedster22i product brief](https://www.achronix.com/sites/default/files/docs/Speedster22i_Product_Brief_PB024.pdf) lists the three HD models. The [Achronix mapper](https://yosyshq.readthedocs.io/projects/yosys/en/latest/cmd/index_techlibs_achronix.html) is experimental. The [Analog Devices mapper](https://yosyshq.readthedocs.io/projects/yosys/en/latest/cmd/index_techlibs_analogdevices.html) uses the technology selection for RAM mapping. The counter exercises no RAM.
- **Anlogic.** [Eagle 4 selection table](https://www.anlogic.com/en/product/fpga/saleagle/eg4). The bundled mapper reads `anlogic/eagle_bb.v`. Aliases include package names for lookup only. External memory in the package is outside this test.
- **Efinix.** The [Trion](https://www.efinixinc.com/products-trion.html), [Titanium](https://www.efinixinc.com/products-titanium.html) and [Topaz](https://www.efinixinc.com/products-topaz.html) tables supply the base models. Titanium devices marked as future products are omitted. The [Efinity Software User Guide, table 16](https://www.efinixinc.com/docs/efinity-ug-v16.1.pdf#page=72) identifies the common logic primitives and the Trion-specific `EFX_RAM_5K`. Titanium and Topaz therefore disable inferred block RAM. A 512 by 8 synchronous memory with a shared read/write address and write enable mapped to one `EFX_RAM_5K` on the Trion setting. With `-nobram` it used 4,104 `EFX_FF` and 3,996 `EFX_LUT4` cells. Large memories may be impractical.
- **Lattice Nexus.** The [Lattice product selector](https://www.latticesemi.com/view_document?document_id=9#page=5) lists seven additional Certus-NX models, CrossLink-NX LIFCL-33 and CrossLinkU-NX LIFCL-33U. These selections map logic to the corresponding LFD2NX or LIFCL fabric. On each setting, a [serial CRC](../../tests/nextpnr/serial_crc.v) synthesized with Yosys and simulated using its Nexus cell models matched the RTL for 1,024 cycles in Icarus. They do not cover USB, D-PHY, PCIe or other hard peripherals. The native CLI accepts LFD2NX-17 for synthesis even though it lacks a routing database. LFD2NX-40, LIFCL-17 and LIFCL-40 retain their [physical flows](../lattice-parts/README.md).
- **Microchip.** Base densities follow the [IGLOO2](https://www.microchip.com/en-us/products/fpgas-and-plds/fpgas/igloo-2-fpgas) and [SmartFusion2](https://www.microchip.com/en-us/products/fpgas-and-plds/system-on-chip-fpgas/smartfusion-2-fpgas) tables. The [PolarFire device table](https://www.microchip.com/content/dam/mchp/documents/FPGA/ProductDocuments/Errata/PolarFire-FPGA-Production-Devices-Errata-80001111.pdf#page=1), [SoC data sheet](https://www.microchip.com/content/dam/mchp/documents/FPGA/ProductDocuments/DataSheets/PolarFire-SoC-Datasheet-DS00004248.pdf#page=89) and [Libero release notes](https://www.microchip.com/content/dam/mchp/documents/FPGA/swdocs/libero/libero_soc_v2025_1_release_notes.pdf#page=6) list the regular and Core variants. [RT devices](https://onlinedocs.microchip.com/oxy/GUID-A24E5843-5F7D-4E27-982B-8490F03A92EB-en-US-8/GUID-CD54E61A-D8BB-40AA-BA39-9E22E8FB2A59.html) use the same family mapper based on the [fabric description in AN4903](https://ww1.microchip.com/downloads/aemDocuments/documents/FPGA/ApplicationNotes/ApplicationNotes/Differences_Between_RTPF500T_and_RTPF500ZT_AN4903.pdf). These profiles provide no radiation, reliability or safety qualification.
- **NanoXplore.** [NG-Large and NG-Medium](https://nanoxplore-wiki.atlassian.net/wiki/spaces/NAN/pages/11272201/NG-LARGE), [commercial NG-Medium](https://nanoxplore.com/product/ng-medium-cots/), [NG-Ultra RH](https://nanoxplore.com/product/ng-ultra/) and [commercial NG-Ultra](https://nanoxplore.com/product/ng-ultra-cots/) identify the five models. The three family flags come from `help synth_nanoxplore`.
- **QuickLogic.** [PolarPro 3 ordering information, table 32](https://www.quicklogic.com/wp-content/uploads/2024/11/QL-PolarPro-3-Device-Data-Sheet.pdf#page=43) gives the two ordering prefixes and package stems. [SymbiFlow's QuickLogic notes](https://foss-fpga-tools.googlesource.com/symbiflow-arch-defs/%2B/acf04d9d93b15c4b8fc8ec3e3096cab494161ece/quicklogic) identify the EOS-S3 fabric as PP3. Both [QuickLogic](https://yosyshq.readthedocs.io/projects/yosys/en/latest/cmd/index_techlibs_quicklogic.html) runs reported a default 12 MHz delay target. K6N10f retained three generic `$lut` cells alongside eight `adder_carry` cells. PP3 produced warnings about complex asynchronous reset and boxed cells. Review the log for your design.
