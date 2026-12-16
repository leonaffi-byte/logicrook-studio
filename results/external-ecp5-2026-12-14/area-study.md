# Reducing ECP5 logic usage

14 December 2026 · [Per-seed data](area-trials.csv) · [Original comparison](README.md)

ABC9 mapping with a five-input limit saved 409 combinational cells on VexRiscv Full and 1,258 on AES. SHA-512 gained the most from disabling wide LUTs. Its seed 1 result met 50 MHz using 385 fewer cells. Keep the current mapping available for designs that gain nothing or lose too much timing margin.

## Seed 1

Each pair shows TRELLIS_COMB cells and the final nextpnr clock estimate in MHz. All three routed designs used the same number of flip-flops, block RAMs and DSP multipliers across mappings. The JPEG IDCT alternatives stopped after packing because neither reduced cell count.

| Design | Current | ABC9 maximum 5 | Disable wide LUTs |
|---|---:|---:|---:|
| VexRiscv Full | 4,153 / 93.79 | 3,744 / 94.84 | 3,605 / 86.53 |
| AES | 9,111 / 64.99 | 7,853 / 62.63 | 7,678 / 56.39 |
| SHA-512 | 7,905 / 48.06 | 7,669 / 51.70 | 7,520 / 51.93 |
| JPEG IDCT | 4,948 / 74.15 | 4,948 / pack only | 4,973 / pack only |

For AES, the smaller 7,678-cell result saves 15.7% and gives up 8.60 MHz. The five-input limit saves 13.8% and gives up 2.36 MHz. SHA-512 clears the 50 MHz target with either alternative. Only seed 1 was tested for AES and SHA-512. Neither result guarantees timing closure on other seeds.

## VexRiscv Full across seeds 1–5

| Mapping | Cells | Reduction | Median MHz | Range in MHz | Median place and route |
|---|---:|---:|---:|---:|---:|
| Current | 4,153 | — | 95.69 | 93.79–99.92 | 23.02 s |
| ABC9 maximum 5 | 3,744 | 9.8% | 95.09 | 92.99–99.81 | 21.04 s |
| Disable wide LUTs | 3,605 | 13.2% | 91.78 | 86.53–93.99 | 21.09 s |

All three use 1,703 flip-flops, 10 DP16KD RAMs and four MULT18X18D multipliers. The original [OSS comparison](README.md) used 3,908 cells on seed 1. The five-input limit uses 164 fewer cells than OSS. For seed 1, an additional ABC9 four-input experiment used 3,593 cells and reached 87.02 MHz. No other seeds were tested for that variant.

## Test procedure

The experiment used the installed release's unmodified synthesis, place-and-route and packing executables directly in isolated work directories. Input sources, devices, pins, 50 MHz target and binary hashes are in the [original manifest](manifest.json). The default synthesis output matched the original LogicRook netlist hash on all three routed designs. The default VexRiscv seed 1 bitstream also matched the original exactly. No application settings or production binaries changed.

With the original read_verilog and hierarchy commands, substitute the following synthesis sequence for the five-input test, replacing TOP with the design's module name.

```text
synth_ecp5 -top TOP -run :map_luts
abc9 -W 300 -maxlut 5
clean
synth_ecp5 -top TOP -run map_cells:
```

For the narrow setting, use `synth_ecp5 -top TOP -nowidelut`. The four-input variant substitutes `-lut 4` for `-maxlut 5` in the split sequence. The CSV also includes two VexRiscv packing tests with `-cmp2softlogic`, alone or with `-nowidelut`. The final netlist export and the release's heap placer, router1, FF/OFX packing, wide LUT selects, 0.05 refinement temperature and two critical reroute rounds stayed fixed. Each new mapping was synthesized once and reused across seeds. The measured place-and-route durations exclude synthesis and bitstream packing. Concurrent CPU load differed between runs, so treat time differences as approximate.

### Equivalence checks

ABC's combinational equivalence checker passed for all seven routed alternative mappings against their respective current synthesized designs. The check compares the logic at primary outputs and the inputs of corresponding flip-flops, RAMs and multipliers. It treats the outputs of those cells as independent inputs. Cell parameters and matching unspecified RAM input positions were checked separately. For AES and SHA-512 the automatic cell names differed, so the check used the names before automatic renaming and verified the complete circuit connectivity and primitive parameters against the actual synthesis outputs.

This checks the synthesis mapping only. It does not establish RTL-to-bitstream equivalence or hardware performance. The pack-only candidates did not receive equivalence checks.
