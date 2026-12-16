# Constraints

The native LogicRook CLI and Studio use the [Artix-7 XDC reader](guide/setup.md#artix-7-with-openxc7) for OpenXC7 designs. It handles literal port assignments, electrical settings and one primary clock. The rest of this page documents the Lattice command-line flow.

`fpgaflow` reads PCF, LPF, PDC and a clock subset of SDC, in any mix, and writes the file the family's nextpnr reads (iCE40: PCF; ECP5, MachXO2/3: LPF; Nexus: PDC).
Nothing is dropped silently. Every statement ends as one of:

- a **pin**, a **setting** or a **clock**, applied;
- **dropped**: it exists, and this flow cannot apply it. Printed with file and line, repeated by `report`. The build goes on unless you give `--strict-constraints`;
- an **error**: the build stops before any tool runs. An unknown statement is an error, since it may be a typo of one that matters.

## What is read

| Format | Applied | Reported as dropped |
|---|---|---|
| PCF | `set_io [-nowarn] [-pullup yes\|no] [-pullup_resistor R] port pin`, `set_frequency net MHz` | |
| LPF | `LOCATE COMP`, `IOBUF PORT`, `FREQUENCY PORT\|NET`, `PERIOD PORT\|NET`; `SYSCONFIG` passes to LPF families only | `BLOCK`, `MULTICYCLE`, `INPUT_SETUP`, `CLOCK_TO_OUT`, `MAXDELAY`, `LOCATE UGROUP`, `UGROUP`, `PROHIBIT`, others |
| PDC | `ldc_set_location`, `ldc_set_port -iobuf`, `create_clock`; `ldc_set_sysconfig` passes to Nexus only | `ldc_prohibit`, `ldc_create_region`, `ldc_create_group`, and what SDC drops |
| SDC | `create_clock -period [-name] [-waveform] [get_ports\|get_nets ...]` | `create_generated_clock`, `set_false_path`, `set_multicycle_path`, `set_input_delay`, `set_output_delay`, `set_max_delay`, `set_clock_groups`, others; a virtual clock; a duty cycle other than 50 % |

**The timing figure ignores everything dropped.** A false path you declared still counts as a path, so the figure can be lower than what the design needs.

## What is checked before the build

- A port named twice with two pins, two ports on one pin, two different frequencies on one clock.
- Each constrained port exists in the design (from Yosys), each port bit of the design has a pin. Buses are `name[i]`.
- Each pin exists in the package, against the open database (IceStorm, Trellis, Oxide) when it is on this machine. When it is not, nextpnr still refuses a bad pin, later.
- A clock named by a net that is not a port is looked for after synthesis; if it is not there, that is reported and the constraint had no effect.

`IO_TYPE` and other settings are passed to nextpnr, which refuses what it cannot do for that family, bank and direction. Not all of them reach the bitstream: on MachXO2/3 see
`results/machxo-nexus.md`. Bank voltage (VCCIO) is written from outputs and from inputs with an explicit `IO_TYPE` (`patches/nextpnr-machxo2`, 0002 and 0009).

## Translating between families

    bin/fpgaflow constraints pins.lpf --to pcf [-o pins.pcf]
    bin/fpgaflow constraints pins.lpf --device iCE40HX1K --package tq144 [--design mydir] [--strict]

What can be translated: port names, clocks, the pull settings a format has. **Pin names do not carry over between packages**: pin `A2` is a different thing, or nothing, on another
package. The file is translated as written, and with `--device` and `--package` a pin that does not exist there is an error; a pin that exists but sits elsewhere on your board cannot be told from here.

| Setting | iCE40 (PCF) | ECP5, MachXO2/3 (LPF) | Nexus (PDC) |
|---|---|---|---|
| Pin | yes | yes | yes |
| Clock | `set_frequency` | `FREQUENCY` | `create_clock` |
| Pull-up | `-pullup yes` | `PULLMODE=UP` | `PULLMODE=UP` |
| Pull-down | dropped | `PULLMODE=DOWN` | `PULLMODE=DOWN` |
| Pull-up resistor | `-pullup_resistor` (UP5K, UP3K) | dropped | dropped |
| `IO_TYPE`, `DRIVE`, `SLEWRATE` and others | dropped: set by the `SB_IO` instance and bank voltage | yes | yes |

## Several clocks

Every clock with a frequency goes to nextpnr, and the verdict compares each with nextpnr's own figure for it. The independent timer's figure is the design's lowest, or per clock on ECP5.
A clock nextpnr reports no path on is listed as having no figure.

## Without a clock

With no clock frequency, `FREQ=100` is only the placer's aim and no verdict on timing is given. With no clock port the functional check does not run, because its stimulus needs one. Give `--clock` if the name
gave it away wrongly: only `clk`, `clock`, `sys_clk`, `clk_*`, `*_clk` and the like are recognised, and only if there is exactly one.
