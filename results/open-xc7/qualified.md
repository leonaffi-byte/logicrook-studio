# Automotive, qualified and industrial 7-series targets

The regular OpenXC7 flow accepts 287 additional target names. These include 191 XA and XQ part numbers and 96 industrial XC low-voltage variants. Together they cover 46 model names and 155 device/package combinations. They use the same 7-series installation and build commands as the corresponding commercial models. See the separate [Virtex-7 driver](README.md) for eight additional XQ7VX485T targets.

| Family | XA codes | XQ codes | XC industrial codes |
| --- | ---: | ---: | ---: |
| Artix-7 | 51 | 28 | 35 |
| Spartan-7 | 48 | 0 | 0 |
| Kintex-7 | 0 | 21 | 32 |
| Zynq-7000 | 12 | 31 | 29 |

## Industrial low-voltage targets

Use the exact Project Combine model name, including its final I. The industrial table contains 35 Artix-7 targets at grade 1L, 32 Kintex-7 targets at grade 2L and 29 Zynq targets at grade 1L or 2L. The 32 Kintex names specify the industrial variant of a grade already available on the XC reference. No new physical die or independent timing model is implied.

The following build uses the same CPG236 constraints as the XA example. **Use these pins for software testing only.** Check the voltage, package, speed and temperature range against the actual board.

~~~powershell
fpgaflow build designs/counter_artix7/counter.v --device XC7A35TICPG236-1L --top counter --constraints results/open-xc7/xa7a35tcpg236.xdc --freq 100 --seeds 1 --rebuild -o xc7i-demo
~~~

## Building a constrained example

From the repository root, use the bundled CLI with the [physical constraints](xa7a35tcpg236.xdc) and [32-bit counter](../../designs/counter_artix7/counter.v). The pin assignments are for software testing only. Never program them onto a board.

```powershell
fpgaflow build designs/counter_artix7/counter.v --device XA7A35TCPG236-1I --top counter --constraints results/open-xc7/xa7a35tcpg236.xdc --freq 100 --seeds 1 --rebuild -o xa7-demo
```

Both constrained builds mapped the clock, reset and eight LEDs to ten package pins. Each routed 43 logical LUTs into 22 physical sites and used 34 flip-flops. The two image writers agreed outside their timestamps. All 1,913 set configuration bits matched on readback. The routed simulation matched for 2,000 cycles and the SAT check proved the register transitions and outputs against the source.

The [287 recorded builds](qualified.csv) used the same source and automatically assigned package pins. Every order code passed simulation, formal equivalence, independent frame and image comparison, and readback. The reader matched all 1,638 to 2,332 set bits per image. The table reports the commercial reference in the `router` column. The catalog's timer flag remains `same` because the estimates use that reference.

## How the part identity is checked

The [join](../../scripts/open_xc7_qualified.py) uses the pinned [Project Combine database](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/databases/virtex7.txt) under 0BSD and the previously audited commercial pin maps based on [Project X-Ray](https://github.com/f4pga/prjxray-db/tree/76db1a7bd2503f9e25abcb0c06a6d73a472fe5a9) under CC0. It requires matching chip, interposer, IDCODE and bond identifiers. It separately checks every I/O ball's bank and position. Each package gets exactly the grade combinations listed by Project Combine. For example, XQ7K325T RF676 includes grade `1ML`, while RF900 excludes it.

The [table](../../lib/open_xc7_qualified.tsv) gives the exact router model and package. Each catalog grade corresponds to the reference grade in the same position in the final column. The driver uses the reference graph for placement and routing and the existing commercial database for frame conversion. It preserves the XA, XQ or XC industrial target in the device selector, report and image header. It checks the configuration IDCODE as well as the part name during export.

## Reproduction and scope

Use the [regular OpenXC7 tools](../series7/README.md) with the LogicRook router and extensions for additional devices, extended pins and Kintex layouts. The test harness uses one independent build per code, generates ten trial pin constraints, compares native and reference image generation, and requires routed simulation, formal equivalence and frame readback. It takes a new CSV path.

```powershell
python scripts/series7_catalog.py --openxc7 toolchain/openxc7 --check
python tests/nextpnr/test_open_xc7_qualified.py --cli gui/target/release/fpgaflow.exe --jobs 2 --csv qualified-rerun.csv
python tests/nextpnr/test_open_xc7_qualified.py --cli gui/target/release/fpgaflow.exe --industrial --jobs 2 --csv industrial-rerun.csv
python tests/nextpnr/test_open_xc7_qualified.py --cli gui/target/release/fpgaflow.exe --part XA7A35TCPG236-1I --pin-dir results/open-xc7 --csv constrained.csv
```

No hardware was programmed. All timing figures are estimates from the selected XC reference. These tests cannot establish temperature, voltage, speed-grade, automotive or defense qualification. Review the exact device and board before use. The original limitations still apply, including one primary clock, the existing XDC and primitive subset, and programmable logic only on Zynq. The XQ, XA and industrial entries reuse existing silicon and routing data and introduce no new physical dies.
