# Board survey and virtual boards

The 2026-12-15 survey identified 50 frequently mentioned board lines. **All 50 have virtual panels.** Of those, 33 also have a build preset and 17 are simulation only. Across the full catalog, Studio offers **87 named panels**, including 70 build presets for 60 board lines and the simulation-only profiles. The generic virtual FPGA is an extra simulator option, outside the popularity ranking.

## How we ranked boards

We queried [GitHub repository search](https://docs.github.com/en/rest/search/search#search-repositories) for 122 board lines drawn from hobby, educational and development kits. See [the complete snapshot](../../lib/board_survey.tsv) for queries, UTC timestamps and counts. Each query searches public non-fork repository names, descriptions and topics. Results are sorted by descending repository count, with ties broken by board key. KC705 and ZC702 tied at the cutoff. Click a number for the live query, which can change.

This estimates visibility in public projects. Sales, active users, private projects and boards outside the sample are unknown. Teaching assignments can raise counts. Aliases, variants and ambiguous names can overlap or be missed. One repository can mention multiple boards. Profile coverage means at least one listed configuration of that board line.

## Top 50

| Rank | Board line | Repositories | Build presets or simulation only |
|---:|---|---:|---|
| 1 | Digilent Basys 3 | [3114](https://github.com/search?q=%22Basys+3%22+OR+basys3+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [basys3](#basys3) |
| 2 | Terasic DE1-SoC | [1595](https://github.com/search?q=%22DE1-SoC%22+OR+DE1SoC+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [de1soc](#de1soc) |
| 3 | TUL PYNQ-Z2 | [1233](https://github.com/search?q=%22Pynq-Z2%22+OR+pynqz2+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [pynqz2](#pynqz2) |
| 4 | Avnet ZedBoard | [1151](https://github.com/search?q=zedboard+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [zedboard](#zedboard) |
| 5 | Digilent Nexys A7 | [926](https://github.com/search?q=%22Nexys+A7%22+OR+nexysa7+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [nexysa7100t](#nexysa7100t), [nexysa750t](#nexysa750t) |
| 6 | Terasic DE10-Lite | [924](https://github.com/search?q=%22DE10-Lite%22+OR+DE10Lite+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#de10lite) / Intel/Altera flow needed |
| 7 | Digilent Nexys 4 | [751](https://github.com/search?q=%22Nexys+4%22+OR+nexys4+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [nexys4b](#nexys4b), [nexys4ddr](#nexys4ddr) |
| 8 | Digilent Zybo Z7 | [636](https://github.com/search?q=%22Zybo+Z7%22+OR+zyboz7+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [zyboz710b](#zyboz710b), [zyboz720b](#zyboz720b) |
| 9 | Terasic DE2-115 | [622](https://github.com/search?q=%22DE2-115%22+OR+DE2115+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#de2115) / Intel/Altera flow needed |
| 10 | AMD Kria KV260 | [617](https://github.com/search?q=kv260+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#kria) / UltraScale+ flow needed |
| 11 | Sipeed Tang Nano 9K | [597](https://github.com/search?q=%22Tang+Nano+9K%22+OR+TangNano9K+OR+%22TangNano-9K%22+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [tang9](#tang9) |
| 12 | Sipeed Tang Nano 20K | [407](https://github.com/search?q=%22Tang+Nano+20K%22+OR+TangNano20K+OR+%22TangNano-20K%22+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [tang20](#tang20) |
| 13 | Digilent Arty A7 | [374](https://github.com/search?q=%22arty+a7%22+OR+artya7+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [artya7](#artya7) |
| 14 | Terasic DE10-Nano | [318](https://github.com/search?q=%22DE10-Nano%22+OR+DE10Nano+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [de10nano](#de10nano) |
| 15 | Avnet Ultra96 | [310](https://github.com/search?q=ultra96+OR+%22ultra-96%22+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#ultra96) / UltraScale+ flow needed |
| 16 | Terasic DE0-Nano | [275](https://github.com/search?q=%22DE0-Nano%22+NOT+SoC+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#de0nano) / Intel/Altera flow needed |
| 17 | AMD ZCU104 | [241](https://github.com/search?q=zcu104+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#zcu104) / UltraScale+ flow needed |
| 18 | Terasic DE10-Standard | [240](https://github.com/search?q=%22DE10-Standard%22+OR+DE10Standard+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [de10standard](#de10standard) |
| 19 | AMD ZCU102 | [238](https://github.com/search?q=zcu102+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#zcu102) / UltraScale+ flow needed |
| 20 | Terasic DE2 | [233](https://github.com/search?q=%22de2%22+fpga+NOT+%22de2-115%22+NOT+%22de2-70%22+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#de2) / Intel/Altera flow needed |
| 21 | Digilent PYNQ-Z1 | [225](https://github.com/search?q=%22Pynq-Z1%22+OR+pynqz1+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [pynqz1](#pynqz1) |
| 22 | Digilent Arty Z7 | [218](https://github.com/search?q=%22arty+z7%22+OR+artyz7+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [artyz710](#artyz710), [artyz720](#artyz720) |
| 23 | Radiona ULX3S | [205](https://github.com/search?q=ulx3s+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [ulx3s](#ulx3s) |
| 24 | EBAZ4205 | [198](https://github.com/search?q=ebaz4205+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [ebaz](#ebaz) |
| 25 | Analogue Pocket | [196](https://github.com/search?q=openfpga+%22analogue+pocket%22+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#pocket) / Pocket integration and device support needed |
| 26 | AMD Kria KR260 | [195](https://github.com/search?q=kr260+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#kriaKR) / UltraScale+ flow needed |
| 27 | Digilent Zybo | [182](https://github.com/search?q=%22Zybo%22+fpga+NOT+%22Zybo+Z7%22+NOT+zyboz7+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [zybo](#zybo) |
| 28 | Digilent Nexys 3 | [172](https://github.com/search?q=%22Nexys+3%22+OR+nexys3+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#nexys3) / Older Spartan flow needed |
| 29 | Lattice iCEstick | [165](https://github.com/search?q=icestick+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [icestick](#icestick) |
| 30 | Digilent Cmod A7 | [154](https://github.com/search?q=%22cmod+a7%22+OR+cmoda7+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [cmoda715t](#cmoda715t), [cmoda735t](#cmoda735t) |
| 31 | Digilent Basys 2 | [152](https://github.com/search?q=%22Basys+2%22+OR+basys2+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#basys2) / Older Spartan flow needed |
| 32 | Sipeed Tang Nano (original) | [150](https://github.com/search?q=%22tang+nano%22+NOT+9k+NOT+20k+NOT+4k+NOT+1k+NOT+tangnano9k+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [tangnano](#tangnano) |
| 33 | Digilent Arty S7 | [143](https://github.com/search?q=%22arty+s7%22+OR+artys7+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [artys725](#artys725), [artys750](#artys750) |
| 34 | Embedded Micro Mojo | [133](https://github.com/search?q=mojo+fpga+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#mojo) / Older Spartan flow needed |
| 35 | Digilent Cora Z7 | [119](https://github.com/search?q=%22Cora+Z7%22+OR+coraz7+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [coraz707s](#coraz707s), [coraz710](#coraz710) |
| 36 | Avnet MicroZed | [118](https://github.com/search?q=microzed+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [microzed10-v4](#microzed10-v4), [microzed20-v4](#microzed20-v4) |
| 37 | Terasic DE0-CV | [113](https://github.com/search?q=%22DE0-CV%22+OR+DE0CV+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [de0cv](#de0cv) |
| 38 | Digilent Nexys Video | [110](https://github.com/search?q=%22Nexys+Video%22+OR+nexysvideo+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [nexysvideo](#nexysvideo) |
| 39 | Digilent Nexys 2 | [104](https://github.com/search?q=%22Nexys+2%22+OR+nexys2+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#nexys2) / Older Spartan flow needed |
| 40 | Sipeed Tang Primer 20K | [101](https://github.com/search?q=%22Tang+Primer+20K%22+OR+TangPrimer20K+OR+%22TangPrimer-20K%22+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [tangprimer20](#tangprimer20) |
| 41 | Terasic DE1 | [98](https://github.com/search?q=%22DE1%22+fpga+NOT+%22de10%22+NOT+%22DE1-soc%22+NOT+de1soc+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#de1) / Intel/Altera flow needed |
| 42 | Terasic DE0 | [94](https://github.com/search?q=%22de0%22+fpga+NOT+%22nano%22+NOT+%22de0-cv%22+NOT+%22de0cv%22+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#de0) / Intel/Altera flow needed |
| 43 | 1BitSquared iCEBreaker | [88](https://github.com/search?q=%22icebreaker%22+fpga+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [icebreaker](#icebreaker) |
| 44 | Terasic DE0-Nano-SoC | [87](https://github.com/search?q=%22DE0-Nano-SoC%22+OR+DE0NanoSoC+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [de0nanosoc](#de0nanosoc) |
| 45 | Red Pitaya STEMlab 125-14 | [83](https://github.com/search?q=%22red+pitaya%22+fpga+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [redpitaya](#redpitaya) |
| 46 | Avnet ZUBoard 1CG | [81](https://github.com/search?q=zuboard+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [Simulate](#avnetZ7) / UltraScale+ flow needed |
| 47 | Sipeed Tang Nano 4K | [80](https://github.com/search?q=%22Tang+Nano+4K%22+OR+TangNano4K+OR+%22TangNano-4K%22+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [tang4](#tang4) |
| 48 | AMD ZC706 | [80](https://github.com/search?q=zc706+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [zc706](#zc706) |
| 49 | tinyVision.ai UPduino | [79](https://github.com/search?q=upduino+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [upduino](#upduino) |
| 50 | AMD KC705 | [72](https://github.com/search?q=kc705+in%3Aname%2Cdescription%2Ctopics+fork%3Afalse&type=repositories) | [kc705](#kc705) |

## Simulation only

Click **Simulate** in New project under Top 50 or use the Virtual FPGA picker. These [panel models](../../lib/virtual_boards.tsv) cannot create hardware projects. External clocks and processor-generated clocks are ideal inputs. Q labels denote logical probes. The links identify the sources used for the modeled signals. For Basys 2 see also the [JP4 settings](https://digilent.com/reference/_media/basys2/basys2_rm.pdf?rev=1440716164#page=3).

| Board and reference | MHz | Outputs | Modeled I/O |
|---|---:|---:|---|
| <a id="de10lite"></a>[Terasic DE10-Lite](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/terasic_de10lite.py) | 50 | 10 | Switches, active-low keys and LEDs. |
| <a id="de2115"></a>[Terasic DE2-115](https://github.com/MIPSfpga/mipsfpga-plus/blob/69c91caa7ff2ae4ad49d4fd131c77ffb7838a9a9/boards/de2_115/de2_115.qsf) | 50 | 16 | Lower 16 switches, 16 red LEDs and four keys. |
| <a id="kria"></a>[AMD Kria KV260](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/xilinx_kv260.py) | 100 | 4 | Modeled external Pmod clock and four Pmod probes. |
| <a id="ultra96"></a>[Avnet Ultra96](https://github.com/Xilinx/IIoT-SPYN/blob/6702762da74df778fe6ed0e11102e4e0fe511daa/boards/Ultra96/vivado/constraints/Ultra96.xdc) | 100 | 4 | Ideal clock and four virtual probes. MIO LEDs are PS-controlled. |
| <a id="de0nano"></a>[Terasic DE0-Nano](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/terasic_de0nano.py) | 50 | 8 | Switches, active-low keys and LEDs. |
| <a id="zcu104"></a>[AMD ZCU104](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/xilinx_zcu104.py) | 125 | 4 | PL inputs and LEDs with an ideal 125 MHz clock. |
| <a id="zcu102"></a>[AMD ZCU102](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/xilinx_zcu102.py) | 125 | 8 | PL inputs and LEDs with an ideal 125 MHz clock. |
| <a id="de2"></a>[Terasic DE2](https://github.com/yuri-panchul/basics-graphics-music/blob/6041234aa99266eb617e78012a7f686048f7a40b/boards/de2/board_specific.qsf) | 50 | 16 | Lower 16 switches, 16 red LEDs and four keys. |
| <a id="pocket"></a>[Analogue Pocket](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/analog_pocket.py) | 74.25 | 8 | Eight virtual probes on clk74a. No console or bridge model. |
| <a id="kriaKR"></a>[AMD Kria KR260](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/xilinx_kr260.py) | 25 | 2 | Two user LEDs and the first 25 MHz clock. |
| <a id="nexys3"></a>[Digilent Nexys 3](https://github.com/gdevic/A-Z80/blob/d70a4f9ab3b068788a72be25352d2ba4a2a9e0d8/host/basic_nexys3/Nexys3_master.ucf) | 100 | 8 | Rev B with four multiplexed digits. |
| <a id="basys2"></a>[Digilent Basys 2](https://github.com/zpekic/Sys_MicroBasic/blob/556dd86eb9c70986c37bab3252331669b0ec68ed/src/BaSys2/Basys2_100_250General.ucf) | 50 | 8 | Rev C with JP4 modeled at 50 MHz. |
| <a id="mojo"></a>[Embedded Micro Mojo](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/alchitry_mojo.py) | 50 | 8 | LEDs and active-low reset. |
| <a id="nexys2"></a>[Digilent Nexys 2](https://github.com/wfjm/w11/blob/4b16e76168f42c735a34a20a5b88e94db8f2a7ae/rtl/bplib/nexys2/nexys2_pins.ucf) | 50 | 8 | 50 MHz oscillator and four multiplexed digits. |
| <a id="de1"></a>[Terasic DE1](https://github.com/yuri-panchul/basics-graphics-music/blob/6041234aa99266eb617e78012a7f686048f7a40b/boards/de1/board_specific.qsf) | 50 | 10 | Ten switches, ten red LEDs and four keys. |
| <a id="de0"></a>[Terasic DE0](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/de0.py) | 50 | 10 | Ten switches and three active-low keys. |
| <a id="avnetZ7"></a>[Avnet ZUBoard 1CG](https://github.com/lesterlo/zuboard_simple_LED_flashing/blob/267b363aaa1329f3204edbab5d1222313b7878a1/SourceData/Constraints/zuboard_led.xdc) | 100 | 2 | Ideal fabric clock, two LED channels and one button. |

## All presets

Choose **Virtual FPGA** from the start screen, then choose a board. See the [simulation tutorial](../../docs/guide/simulation.md) and [CLI guide](../../docs/guide/cli.md). Each link below opens a pinned upstream mapping. The [physical presets](../../lib/boards.tsv) cover the clock, LEDs and optional UART TX. Additional controls in [the panel table](../../lib/virtual_io.tsv) apply to simulation. Counts refer to modeled lines. An RGB LED uses three lines. A dash means this panel omits that control.

| ID | Board and source | MHz | LED lines | Switches | Buttons | Digits | TX pin |
|---|---|---:|---:|---:|---:|---:|---|
| <a id="icebreaker"></a>icebreaker | [1BitSquared iCEBreaker](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/icebreaker.py) | 12 | 2 | - | 1 | - | 9 |
| <a id="bitsy"></a>bitsy | [1BitSquared iCEBreaker Bitsy](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/icebreaker_bitsy.py) | 12 | 2 | - | 1 | - | - |
| <a id="alchitryau"></a>alchitryau | [Alchitry Au](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/alchitry_au.py) | 100 | 8 | - | 1 | - | P16 |
| <a id="ax7010"></a>ax7010 | [ALINX AX7010](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/alinx_ax7010.py) | 50 | 4 | - | 4 | - | - |
| <a id="ax7020"></a>ax7020 | [ALINX AX7020](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/alinx_ax7020.py) | 50 | 4 | - | 4 | - | - |
| <a id="kc705"></a>kc705 | [AMD KC705](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/xilinx_kc705.py) | 200 | 8 | - | 5 | - | K24 |
| <a id="zc706"></a>zc706 | [AMD ZC706 (user clock)](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/xilinx_zc706.py) | 156.25 | 4 | - | 3 | - | - |
| <a id="zedboard"></a>zedboard | [Avnet ZedBoard](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/digilent_zedboard.py) | 100 | 8 | 8 | 5 | - | - |
| <a id="gatemate-evb"></a>gatemate-evb | [Cologne Chip GateMate EVB A1](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/colognechip_gatemate_evb.py) | 10 | 8 | - | 1 | - | - |
| <a id="colorlight5a"></a>colorlight5a | [Colorlight 5A-75B 7.0](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/colorlight_5a75b_r7_0.py) | 25 | 1 | - | 1 | - | - |
| <a id="artya7"></a>artya7 | [Digilent Arty A7-100T D/E](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Arty-A7-100-Master.xdc) | 100 | 4 | 4 | 4 | - | D10 |
| <a id="artys725"></a>artys725 | [Digilent Arty S7-25](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Arty-S7-25-Master.xdc) | 12 | 4 | 4 | 4 | - | R12 |
| <a id="artys750"></a>artys750 | [Digilent Arty S7-50](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Arty-S7-50-Master.xdc) | 12 | 4 | 4 | 4 | - | R12 |
| <a id="artyz710"></a>artyz710 | [Digilent Arty Z7-10](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Arty-Z7-10-Master.xdc) | 125 | 4 | 2 | 4 | - | - |
| <a id="artyz720"></a>artyz720 | [Digilent Arty Z7-20](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Arty-Z7-20-Master.xdc) | 125 | 4 | 2 | 4 | - | - |
| <a id="basys3"></a>basys3 | [Digilent Basys 3 (OpenXC7)](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Basys-3-Master.xdc) | 100 | 16 | 16 | 5 | 4 | A18 |
| <a id="cmoda715t"></a>cmoda715t | [Digilent Cmod A7-15T](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Cmod-A7-Master.xdc) | 12 | 2 | - | 2 | - | J18 |
| <a id="cmoda735t"></a>cmoda735t | [Digilent Cmod A7-35T](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Cmod-A7-Master.xdc) | 12 | 2 | - | 2 | - | J18 |
| <a id="cmods7"></a>cmods7 | [Digilent Cmod S7-25](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Cmod-S7-25-Master.xdc) | 12 | 4 | - | 2 | - | L12 |
| <a id="coraz707s"></a>coraz707s | [Digilent Cora Z7-07S](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Cora-Z7-07S-Master.xdc) | 125 | 3 | - | 2 | - | - |
| <a id="coraz710"></a>coraz710 | [Digilent Cora Z7-10](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Cora-Z7-10-Master.xdc) | 125 | 3 | - | 2 | - | - |
| <a id="eclypse"></a>eclypse | [Digilent Eclypse Z7](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Eclypse-Z7-Master.xdc) | 125 | 3 | - | 2 | - | - |
| <a id="nexys4b"></a>nexys4b | [Digilent Nexys 4 B](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/digilent_nexys4.py) | 100 | 16 | 16 | 5 | - | D4 |
| <a id="nexys4ddr"></a>nexys4ddr | [Digilent Nexys 4 DDR](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Nexys-4-DDR-Master.xdc) | 100 | 16 | 16 | 5 | 8 | D4 |
| <a id="nexysa7100t"></a>nexysa7100t | [Digilent Nexys A7-100T](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Nexys-A7-100T-Master.xdc) | 100 | 16 | 16 | 5 | 8 | D4 |
| <a id="nexysa750t"></a>nexysa750t | [Digilent Nexys A7-50T](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Nexys-A7-50T-Master.xdc) | 100 | 16 | 16 | 5 | 8 | D4 |
| <a id="nexysvideo"></a>nexysvideo | [Digilent Nexys Video](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/digilent_nexys_video.py) | 100 | 8 | 8 | 5 | - | AA19 |
| <a id="pynqz1"></a>pynqz1 | [Digilent PYNQ-Z1](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/digilent_pynq_z1.py) | 125 | 4 | 2 | 4 | - | - |
| <a id="zybo"></a>zybo | [Digilent Zybo (original)](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Zybo-Master.xdc) | 125 | 4 | 4 | 4 | - | - |
| <a id="zyboz710b"></a>zyboz710b | [Digilent Zybo Z7-10 B](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Zybo-Z7-Master.xdc) | 125 | 4 | 4 | 4 | - | - |
| <a id="zyboz720b"></a>zyboz720b | [Digilent Zybo Z7-20 B](https://github.com/Digilent/digilent-xdc/blob/c8644a9fe31cc803789643124545d56b3bef4600/Zybo-Z7-Master.xdc) | 125 | 4 | 4 | 4 | - | - |
| <a id="ebaz"></a>ebaz | [EBAZ4205 (N18 clock)](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/ebaz4205.py) | 33.333 | 2 | - | - | - | - |
| <a id="fomu"></a>fomu | [Fomu PVT](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/fomu_pvt.py) | 48 | 3 | - | - | - | - |
| <a id="icepi"></a>icepi | [IcePi Zero](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/icepi_zero.py) | 50 | 5 | - | 2 | - | K15 |
| <a id="ecpix545f"></a>ecpix545f | [LambdaConcept ECPIX-5 45F](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/ecpix5.py) | 100 | 3 | - | - | - | R24 |
| <a id="ecpix585f"></a>ecpix585f | [LambdaConcept ECPIX-5 85F](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/ecpix5.py) | 100 | 3 | - | - | - | R24 |
| <a id="lifcl"></a>lifcl | [Lattice CrossLink-NX Evaluation](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/lattice_crosslink_nx_evn.py) | 12 | 8 | 8 | 2 | - | F18 |
| <a id="ecp5evn"></a>ecp5evn | [Lattice ECP5-5G 85F EVN](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/ecp5_5g_evn.py) | 12 | 8 | 7 | 1 | - | P3 |
| <a id="versa"></a>versa | [Lattice ECP5-5G Versa](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/versa_ecp5.py) | 100 | 8 | 8 | - | - | - |
| <a id="ice40hx8k"></a>ice40hx8k | [Lattice HX8K Breakout](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/ice40_hx8k_b_evn.py) | 12 | 8 | - | - | - | B12 |
| <a id="blinkevn"></a>blinkevn | [Lattice iCE40HX1K Blink EVN](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/ice40_hx1k_blink_evn.py) | 3.3 | 4 | - | - | - | - |
| <a id="icestick"></a>icestick | [Lattice iCEstick](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/icestick.py) | 12 | 5 | - | - | - | 8 |
| <a id="iceminer"></a>iceminer | [Lattice MachXO3L Starter Kit](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/machxo3_sk.py) | 12 | 8 | 4 | 1 | - | - |
| <a id="up5k-breakout"></a>up5k-breakout | [Lattice UP5K Breakout (J51)](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/ice40_up5k_b_evn.py) | 12 | 3 | 4 | - | - | - |
| <a id="microzed10-v4"></a>microzed10-v4 | [MicroZed 7010 + Nikolov carrier Rev.4](https://github.com/viktor-nikolov/MicroZed-carrier-board/blob/0dd0b815d4a9cd19bb2844d35ede2a7a61338a63/constraints_and_pin_description/MicroZed_carrier_board_constraints_master.xdc) | 50 | 2 | - | 2 | - | U20 |
| <a id="microzed20-v4"></a>microzed20-v4 | [MicroZed 7020 + Nikolov carrier Rev.4](https://github.com/viktor-nikolov/MicroZed-carrier-board/blob/0dd0b815d4a9cd19bb2844d35ede2a7a61338a63/constraints_and_pin_description/MicroZed_carrier_board_constraints_master.xdc) | 50 | 2 | - | 2 | - | U20 |
| <a id="icesugar"></a>icesugar | [Muse Lab iCESugar](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/icesugar.py) | 12 | 3 | 4 | - | - | 6 |
| <a id="icesugarnano"></a>icesugarnano | [Muse Lab iCESugar Nano](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/icesugar_nano.py) | 12 | 1 | - | - | - | B3 |
| <a id="icesugarpro"></a>icesugarpro | [Muse Lab iCESugar-Pro](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/muselab_icesugar_pro.py) | 25 | 3 | - | - | - | B9 |
| <a id="blackice"></a>blackice | [myStorm BlackIce](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/blackice.py) | 100 | 4 | 4 | 2 | - | 85 |
| <a id="nandland"></a>nandland | [Nandland Go Board](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/nandland_go.py) | 25 | 4 | - | 4 | - | 74 |
| <a id="mimas-a7"></a>mimas-a7 | [Numato Mimas A7](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/numato_mimas_a7.py) | 100 | 6 | 8 | 4 | - | - |
| <a id="orangecrab"></a>orangecrab | [OrangeCrab 0.1 (25F)](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/orangecrab_r0_1.py) | 48 | 3 | - | - | - | - |
| <a id="orangecrab02"></a>orangecrab02 | [OrangeCrab 0.2 (25F)](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/orangecrab_r0_2.py) | 48 | 3 | - | 1 | - | - |
| <a id="ulx3s"></a>ulx3s | [Radiona ULX3S (85F)](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/ulx3s.py) | 25 | 8 | 4 | 6 | - | L4 |
| <a id="redpitaya"></a>redpitaya | [Red Pitaya STEMlab 125-14](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/redpitaya_125_14.py) | 125 | 8 | - | - | - | - |
| <a id="tangnano"></a>tangnano | [Sipeed Tang Nano (original)](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/sipeed_tang_nano.py) | 24 | 3 | - | 2 | - | - |
| <a id="tang1"></a>tang1 | [Sipeed Tang Nano 1K](https://github.com/YosysHQ/apicula/blob/5b9a62a05582f246a0d9fe8980186e9e549613da/examples/tangnano1k.cst) | 27 | 3 | - | 1 | - | - |
| <a id="tang20"></a>tang20 | [Sipeed Tang Nano 20K](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/sipeed_tang_nano_20k.py) | 27 | 6 | - | 2 | - | 69 |
| <a id="tang4"></a>tang4 | [Sipeed Tang Nano 4K](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/sipeed_tang_nano_4k.py) | 27 | 1 | - | 2 | - | - |
| <a id="tang9"></a>tang9 | [Sipeed Tang Nano 9K](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/sipeed_tang_nano_9k.py) | 27 | 6 | - | 2 | - | 17 |
| <a id="tangprimer20"></a>tangprimer20 | [Sipeed Tang Primer 20K Dock](https://github.com/YosysHQ/apicula/blob/5b9a62a05582f246a0d9fe8980186e9e549613da/examples/primer20k.cst) | 27 | 4 | - | 1 | - | M11 |
| <a id="de0cv"></a>de0cv | [Terasic DE0-CV](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/de0_cv.py) | 50 | 10 | 10 | 4 | - | - |
| <a id="de0nanosoc"></a>de0nanosoc | [Terasic DE0-Nano-SoC](https://github.com/yuri-panchul/basics-graphics-music/blob/6041234aa99266eb617e78012a7f686048f7a40b/boards/de0_nano_soc_vga666/DE0_NANO_SOC_Default.qsf.for_reference) | 50 | 8 | 4 | 2 | - | - |
| <a id="de1soc"></a>de1soc | [Terasic DE1-SoC](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/de1_soc.py) | 50 | 10 | 10 | 4 | - | - |
| <a id="de10nano"></a>de10nano | [Terasic DE10-Nano](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/de10_nano.py) | 50 | 8 | 4 | 2 | - | - |
| <a id="de10standard"></a>de10standard | [Terasic DE10-Standard](https://github.com/MIPSfpga/schoolMIPS/blob/4d0432678cc80d952801fb184c99121355a2f379/board/de10_standard/de10_standard.qsf) | 50 | 10 | 10 | 4 | - | - |
| <a id="tinybx"></a>tinybx | [TinyFPGA BX](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/tinyfpga_bx.py) | 16 | 1 | - | - | - | - |
| <a id="pynqz2"></a>pynqz2 | [TUL PYNQ-Z2](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/tul_pynq_z2.py) | 125 | 4 | 2 | 4 | - | - |
| <a id="upduino"></a>upduino | [UPduino v3 (OSC jumper)](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/upduino_v3.py) | 12 | 3 | - | - | - | - |

## Validation and limits

The [build record](builds.csv) covers 64 Blinky projects and 33 UART projects using seed 1. Each passed the generated simulation and formal checks and met the requested clock in the tool report. The table records the SHA-256 of the constraints and bitstream for this run. Estimates depend on backend and device data. **No physical board was tested.** Verify revision, jumper settings, bank voltages and pin assignments before programming. Zynq support here covers programmable logic only. For the [logic analyzer](../scope/README.md), the 33 UART presets also passed an independent receiver test in RTL simulation at 115,200 baud.

The [GateMate EVB](../gatemate/README.md) and [Cyclone V](../cyclonev/README.md) previews cover another 6 presets. Each of the 18 Blinky, counter and PWM projects passed its RTL test, ran three routing seeds and passed 2,000 cycles of routed simulation and formal equivalence on the selected route. Extended PWM tests checked output transitions on [GateMate EVB](../gatemate/pwm.json) and [DE10-Standard](../cyclonev/pwm.json).

We also built the five profiles below from [SystemVerilog](systemverilog.csv) and [VHDL](vhdl.csv), covering 16 additional implementations. The VHDL projects use a small Verilog input-buffer wrapper for differential clocks.

- KC705 uses a 200 MHz pair on AD12 and AD11. Its LED banks use different standards. See [AMD UG810](https://docs.amd.com/api/khub/documents/g0YC14NTyJ_D9ZQTSmzzWg/content#page=29).
- ZC706 uses the programmable user clock on AF14 and AG14 at its 156.25 MHz power-up setting. Check the actual oscillator configuration against [AMD UG954](https://docs.amd.com/api/khub/documents/m4fPXowvxKd5JZRfe046WQ/content#page=37). This preset does not use the 200 MHz system clock.
- Red Pitaya STEMlab 125-14 uses the 125 MHz pair on U18 and U19. Simulation supplies ideal complementary inputs. It cannot test termination, skew or input levels.
- MicroZed 7010 and 7020 require [Viktor Nikolov's Rev.4 carrier](https://github.com/viktor-nikolov/MicroZed-carrier-board/tree/0dd0b815d4a9cd19bb2844d35ede2a7a61338a63). The 50 MHz oscillator, LEDs, buttons and USB serial port are on that carrier. The module alone and other carriers have different wiring.
- OrangeCrab 0.1 and 0.2 use different RGB pins. UPduino v3 requires the oscillator connection. The UP5K breakout uses the 12 MHz clock option. EBAZ4205 assumes a clock on N18.
- Tang Primer 20K uses four LEDs starting at N16 to avoid configuration pins. The [LiteX mapping](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/sipeed_tang_primer_20k.py) supplies UART TX. Check your carrier before use.
- The panels simulate HDL and selected digital I/O. The optional 256-byte RAM model does not simulate board DDR. Electrical behavior, CPUs and onboard cables are outside the simulation. Button and switch polarity follows the panel table. Check it against the schematic for your revision.

## Reproduce the checks

Install the required device packs and toolchains, including Icarus Verilog, Gowin and OpenXC7. Run from the repository root. Choose a fresh work folder on a disk with room for all builds. Audit mode reads those same outputs again. The Markdown generator runs offline.

    python tests/nextpnr/check_board_projects.py --cli gui/target/release/fpgaflow.exe --work board-run --jobs 4
    python tests/nextpnr/check_board_projects.py --cli gui/target/release/fpgaflow.exe --work board-run --audit
    python tests/nextpnr/check_board_projects.py --cli gui/target/release/fpgaflow.exe --work vhdl-run --language vhdl --boards kc705 zc706 redpitaya microzed10-v4 microzed20-v4
    python tests/nextpnr/check_board_projects.py --cli gui/target/release/fpgaflow.exe --work sv-run --language systemverilog --boards kc705 zc706 redpitaya microzed10-v4 microzed20-v4
    cargo test --manifest-path gui/Cargo.toml --bin fpgaflow-studio virtual_fpga:: -- --include-ignored
    python scripts/report_boards.py --check

Run both language-specific commands again with --audit. Review each builds.csv and copy it to results/boards as builds.csv, vhdl.csv or systemverilog.csv. Run the generator without the check flag. Keep [license notices](../../THIRD_PARTY_LICENSES.md) and source URLs in sync.
