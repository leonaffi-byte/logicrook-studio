# Getting started

For the desktop app and native release CLI (`fpgaflow` in platform archives), see the [Studio handbook](guide/README.md),
the [native CLI reference](guide/cli.md), or [follow the illustrated FIR tutorial](guide/first-build.md).
This page covers `bin/fpgaflow`, the Linux/WSL Python command in a source checkout.

`bin/fpgaflow` is the one command. It takes Verilog and a pin file and gives a bitstream, a timing figure and a check result. It runs on Linux; WSL works.
Install the tools first: [install.md](install.md). All paths below are relative to this tree; put `bin` on your `PATH` if you like.

## See what your device can do

    bin/fpgaflow doctor                     # verify installed tools, databases and simulators
    bin/fpgaflow devices                    # every Lattice family and device
    bin/fpgaflow devices --device LFE5U-25F # one in full: packages, what was tried, limits, evidence

The status column is the honest summary:

| Status | Meaning |
|---|---|
| `checked` | built, functional check and formal check ran here on this device |
| `check-only` | built and functional check; there is no formal check |
| `build-only` | built; there is no check at all, and every build says `NOT CHECKED` |
| `untried` | the tools know the device, and nothing has been run on it here |
| `blocked` | refused, with the reason |

Family limits: [families.md](families.md). The table itself is `lib/devices.tsv`.

## Build

    bin/fpgaflow build top.v more.v pins.pcf --device iCE40UP5K --package sg48

The device may also be a full part number (`LCMXO2-1200HC-6TG144C`, `LFE5U-25F-6BG256C`, `iCE40HX8K-CT256`). You need no knowledge of the family: the
Yosys script, nextpnr variant and bitstream packer follow from the device. Pin files are read in any format, see [constraints.md](constraints.md).

    device: iCE40HX1K (iCE40), tq144; status in the table: checked
    limits: hard IP: stand-ins in the check, not models (results/ice40-hardip.md); check stimulus is pseudo-random
    building ...
    bitstream: /path/build/design.bin
    timing: 367.24 MHz, source: icetime with IceStorm's timing data for the die
            nextpnr's own, per clock: clk$SB_IO_IN_$glb_clk 365.36
            target clk 25 MHz: met
    check: PASS: 20001 cycles, 14655 output changes, 100.0 % of output bits known in RTL
    formal: PASS: 34 proven; 25 of 57 gate nets named (the bitstream against the Yosys netlist, not against your RTL)
    result: check and formal check passed. Nothing here has run on hardware

That is a real run, of `tests/smoke/counter.v` with one seed.

Useful options:

| Option | What it does |
|---|---|
| `--effort fast\|default\|high` | seed preset: `fast` (4/2), `default` (8/4), `high` (16/8) for iCE40 / other families |
| `--seeds N` | place-and-route seeds run in parallel, the fastest kept (default: iCE40 8, others 4; overrides `--effort`) |
| `--route-top K` | two-stage PnR: place all seeds, route only the top K by placement fmax (saves time on low-core hosts) |
| `-j N`, `--jobs N` | cap concurrent nextpnr jobs (default: RAM/core-aware) |
| `-o DIR` | build directory (default `./build`, or `<design>/build`) |
| `--top T`, `--clock C`, `--freq MHZ` | when they cannot be read from the design or the constraints |
| `--auto-pins` | choose pins without a pin file across all 4 families (for a trial build: it knows nothing about your board) |
| `--allow-unconstrained` | allow ports without pin constraints (for quick timing/area trials) |
| `--sim auto\|verilator\|iverilog` | functional check simulator (`auto` uses compiled replay for eligible synchronous logic and Verilator on large supported netlists, with `iverilog` fallback) |
| `--allow-overcap` | warn instead of failing if an aliased smaller part (e.g. `LP640`, `UL640`, `UP3K`, `LFE5U-12F`) exceeds its LUT limit |
| `--rebuild` | rerun all requested stages, including synthesis |
| `--no-check`, `--no-formal` | skip them. The build says so and exits 3 |
| `--strict-constraints` | refuse if any constraint cannot be applied |

## Exit status

| Status | Meaning |
|---|---|
| 0 | everything that applies ran and passed |
| 1 | a check or formal check failed, or the clock target was missed |
| 2 | refused, nothing was built: usage, unknown or blocked device, bad constraints, bad source, tool missing |
| 3 | a check, formal check or timing did not run: the bitstream exists and is not checked |
| 4 | the build failed |

A family without a check therefore always ends in 3. That is on purpose: exit 0 means something.

## A design directory

    bin/fpgaflow new mydesign top.v pins.lpf --device LFE5U-25F --package CABGA256
    bin/fpgaflow build mydesign
    bin/fpgaflow report mydesign

`new` copies the sources and the files they include, and writes `design.cfg` and the constraints in the family's own format. With `--device`, `--package` or other constraints
`build` works on a copy in the build directory and leaves your directory alone.

## The steps on their own

    bin/fpgaflow check mydesign      # functional check of the built bitstream
    bin/fpgaflow formal mydesign     # formal check
    bin/fpgaflow timing mydesign     # figure, its source, full report in <build>/timing.txt
    bin/fpgaflow report mydesign     # everything known about the build; exit status as the build's
    bin/fpgaflow sim mydesign --tb my_tb.v         # RTL with your testbench
    bin/fpgaflow sim mydesign --tb my_tb.v --post  # the decompiled bitstream with your testbench
    bin/fpgaflow program mydesign [--flash]        # prints the command
    bin/fpgaflow constraints pins.lpf --to pcf     # translate, without a build
    bin/fpgaflow test quick                        # the tests of this tree

`sim`: a line with `FAIL`, `FAILED`, `FATAL` or `ERROR`, a non-zero exit from `vvp`, or no `$finish` within `--timeout` seconds is a failure. Post-build simulation has no delays: it
shows behaviour of the decompiled bitstream, not timing. Without `--tb`, a generated pseudo-random stimulus runs with no expected values, which only shows that the design simulates.

`program` **never runs a programmer**. It prints the command for whichever of `iceprog`, `ecpprog`, `openFPGALoader`, `ecpdap` is installed and fits the family. These commands
have not been tried here: no hardware was used in this project's tests.

## What a result means

Read [checks.md](checks.md) before trusting a pass. Nothing built with this flow has been run on hardware as part of its tests.

## Not supported

VHDL (convert first, for example with GHDL), file names with spaces, a design directory with subdirectories of sources (SystemVerilog `.sv` files supported by Yosys's `-sv` frontend work directly). Vendor IP generators are not
covered, and hard blocks are covered per family as [families.md](families.md) says.
