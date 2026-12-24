# Maintenance map

Generated from [topic definitions](tools/catalog.py) and section tags. Follow the primary links first, then review every related procedure and image. The source links include symbol names to search for. See [updating the guide](maintain.md) for regeneration and checks.

## Processors

**Verify** — Rebuild the ROM, confirm all ten UART bytes, rerun the HX8K build and replay the emulated Cortex-A9 trace against the PL registers.

**Code and related references** — [`gui/src/workspace.rs`](../../gui/src/workspace.rs) · `processor_project`, [`designs/rv32i_ecp5/picorv32.v`](../../designs/rv32i_ecp5/picorv32.v), [`lib/firmware/rv32/system.v`](../../lib/firmware/rv32/system.v), [`lib/firmware/rv32/boot_image.v`](../../lib/firmware/rv32/boot_image.v), [`lib/firmware/rv32/hello.c`](../../lib/firmware/rv32/hello.c), [`lib/firmware/rv32/board.h`](../../lib/firmware/rv32/board.h), [`lib/firmware/rv32/build_rom.py`](../../lib/firmware/rv32/build_rom.py), [`lib/firmware/rv32/link.ld`](../../lib/firmware/rv32/link.ld), [`lib/firmware/rv32/testbench.v`](../../lib/firmware/rv32/testbench.v), [`lib/firmware/zynq/pl.h`](../../lib/firmware/zynq/pl.h), [`lib/firmware/zynq/probe.c`](../../lib/firmware/zynq/probe.c), [`lib/firmware/zynq/ff_pl_regs.v`](../../lib/firmware/zynq/ff_pl_regs.v), [`tests/firmware/pl_tb.sv`](../../tests/firmware/pl_tb.sv), [`tests/firmware/check_processor.py`](../../tests/firmware/check_processor.py), [`tests/firmware/check_zynq.py`](../../tests/firmware/check_zynq.py), [`results/firmware/README.md`](../../results/firmware/README.md)

- Primary · [Projects and files](projects.md)
- Primary · [Projects and files / Run firmware without a board](projects.md#run-firmware-without-a-board)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Related procedure · [System builder / Change the C program](system.md#change-the-c-program)
- Related procedure · [System builder / Registers and C helpers](system.md#registers-and-c-helpers)
- Automation · [Command line / List boards and create a project](cli.md#list-boards-and-create-a-project)

## Boards

**Verify** — Check the popular list, create each board project, rerun builds and regenerate the board report.

**Code and related references** — [`lib/boards.tsv`](../../lib/boards.tsv), [`lib/board_survey.tsv`](../../lib/board_survey.tsv), [`lib/gatemate.tsv`](../../lib/gatemate.tsv), [`lib/cyclonev.tsv`](../../lib/cyclonev.tsv), [`gui/src/engine/cyclonev.rs`](../../gui/src/engine/cyclonev.rs) · `check_pads`, [`gui/src/engine/cyclonev/netlist.rs`](../../gui/src/engine/cyclonev/netlist.rs) · `decode`, [`scripts/build_mistral.py`](../../scripts/build_mistral.py), [`gui/src/engine/gatemate.rs`](../../gui/src/engine/gatemate.rs) · `Tools`, [`gui/src/engine/gatemate/netlist.rs`](../../gui/src/engine/gatemate/netlist.rs) · `prepare`, [`tests/nextpnr/check_preview_boards.py`](../../tests/nextpnr/check_preview_boards.py), [`gui/src/engine/artix7/ibufds.v`](../../gui/src/engine/artix7/ibufds.v), [`gui/src/workspace.rs`](../../gui/src/workspace.rs) · `BOARD_PRESETS`, [`gui/src/bin/fpgaflow.rs`](../../gui/src/bin/fpgaflow.rs) · `cmd_boards`, [`tests/nextpnr/check_board_projects.py`](../../tests/nextpnr/check_board_projects.py), [`scripts/report_boards.py`](../../scripts/report_boards.py)

- Primary · [Projects and files](projects.md)
- Primary · [Projects and files / Find a development board](projects.md#find-a-development-board)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Related procedure · [Setup and devices / Choose a supported part](setup.md#choose-a-supported-part)
- Related procedure · [System builder / Build your first system](system.md#build-your-first-system)
- Related procedure · [System builder / Use a real board](system.md#use-a-real-board)
- Related procedure · [Simulation and waveforms / Try a virtual board](simulation.md#try-a-virtual-board)
- Related procedure · [Simulation and waveforms / Capture signals with the logic analyzer](simulation.md#capture-signals-with-the-logic-analyzer)
- Automation · [Command line / List boards and create a project](cli.md#list-boards-and-create-a-project)

**Review images** — [device](images/device.png), [popular-boards](images/popular-boards.png), [virtual-board](images/virtual-board.png)

## Panel

**Verify** — Exercise each interactive demo and project adapter with Icarus. Check both LED polarities, multiplexing, VHDL and valid and malformed bus transfers.

**Code and related references** — [`lib/virtual_boards.tsv`](../../lib/virtual_boards.tsv), [`lib/virtual_io.tsv`](../../lib/virtual_io.tsv), [`gui/src/workspace.rs`](../../gui/src/workspace.rs) · `virtual_boards`, [`gui/src/virtual_fpga.rs`](../../gui/src/virtual_fpga.rs) · `VirtualFpga`, [`gui/src/virtual_fpga/panel.rs`](../../gui/src/virtual_fpga/panel.rs) · `Panel`, [`gui/src/virtual_fpga/adapter.rs`](../../gui/src/virtual_fpga/adapter.rs) · `Adapter`, [`lib/sim/panel.sv`](../../lib/sim/panel.sv), [`tests/virtual/panel_client.sv`](../../tests/virtual/panel_client.sv), [`gui/src/main.rs`](../../gui/src/main.rs) · `dialogs`, [`gui/src/start.rs`](../../gui/src/start.rs)

- Primary · [Simulation and waveforms](simulation.md)
- Primary · [Simulation and waveforms / Try a virtual board](simulation.md#try-a-virtual-board)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Related procedure · [Projects and files / Find a development board](projects.md#find-a-development-board)
- Related procedure · [Projects and files / Run firmware without a board](projects.md#run-firmware-without-a-board)
- Related procedure · [System builder / Build your first system](system.md#build-your-first-system)

**Review images** — [popular-boards](images/popular-boards.png), [virtual-board](images/virtual-board.png)

## Setup

**Verify** — Run doctor from a clean release. Check the comparison against the named device tables and benchmark revision.

**Code and related references** — [`gui/src/main.rs`](../../gui/src/main.rs) · `settings_dialog`, [`gui/src/engine.rs`](../../gui/src/engine.rs) · `NativeToolchain`, [`scripts/package_release.sh`](../../scripts/package_release.sh), [`docs/install.md`](../../docs/install.md), [`docs/comparison.md`](../../docs/comparison.md), [`results/external-ecp5-2026-12-14/README.md`](../../results/external-ecp5-2026-12-14/README.md)

- Primary · [Setup and devices](setup.md)
- Primary · [Setup and devices / Install a release](setup.md#install-a-release)
- Primary · [Setup and devices / Install chip data](setup.md#install-chip-data)
- Overview · [LogicRook Studio handbook](README.md)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Related procedure · [System builder / Fix a problem](system.md#fix-a-problem)
- Automation · [Command line / Choose the executable](cli.md#choose-the-executable)
- Recovery or definition · [Troubleshooting / Installation and project problems](help.md#installation-and-project-problems)
- Maintenance · [Updating the guide / Capture real screens](maintain.md#capture-real-screens)

**Review images** — [databases](images/databases.png), [projects](images/projects.png)

## Databases

**Verify** — Compare missing and bundled data. Verify offline installation.

**Code and related references** — [`gui/src/chipdb.rs`](../../gui/src/chipdb.rs) · `Family`, [`gui/src/db_panel.rs`](../../gui/src/db_panel.rs) · `DbManager`, [`gui/src/bin/fpgaflow.rs`](../../gui/src/bin/fpgaflow.rs) · `cmd_db`, [`docs/install.md`](../../docs/install.md)

- Primary · [Setup and devices](setup.md)
- Primary · [Setup and devices / Install chip data](setup.md#install-chip-data)
- Walkthrough · [First build · FIR filter / 1. Copy the ECP5 example](first-build.md#1-copy-the-ecp5-example)
- Automation · [Command line / Choose the executable](cli.md#choose-the-executable)
- Recovery or definition · [Troubleshooting / Installation and project problems](help.md#installation-and-project-problems)

**Review images** — [databases](images/databases.png), [examples](images/examples.png)

## Devices

**Verify** — Check part alias, package, unsupported rows and device status.

**Code and related references** — [`lib/devices.tsv`](../../lib/devices.tsv), [`gui/src/engine.rs`](../../gui/src/engine.rs) · `resolve_part`, [`gui/src/main.rs`](../../gui/src/main.rs) · `device_dialog`, [`gui/src/main.rs`](../../gui/src/main.rs) · `picker_target`, [`gui/src/engine.rs`](../../gui/src/engine.rs) · `catalog_part`, [`gui/src/engine.rs`](../../gui/src/engine.rs) · `catalog_pins`, [`gui/src/bin/fpgaflow.rs`](../../gui/src/bin/fpgaflow.rs) · `device_args`, [`gui/src/bin/fpgaflow.rs`](../../gui/src/bin/fpgaflow.rs) · `pin_package`, [`gui/src/studio_tests.rs`](../../gui/src/studio_tests.rs), [`tests/nextpnr/check_catalog_pins.py`](../../tests/nextpnr/check_catalog_pins.py), [`docs/families.md`](../../docs/families.md), [`README.md`](../../README.md)

- Primary · [Setup and devices](setup.md)
- Primary · [Setup and devices / Choose a supported part](setup.md#choose-a-supported-part)
- Primary · [Setup and devices / Artix-7 with OpenXC7](setup.md#artix-7-with-openxc7)
- Primary · [Setup and devices / Spartan-7, Kintex-7 and Zynq-7000](setup.md#spartan-7-kintex-7-and-zynq-7000)
- Primary · [Setup and devices / Gowin with OSS CAD Suite](setup.md#gowin-with-oss-cad-suite)
- Walkthrough · [First build · FIR filter / 1. Copy the ECP5 example](first-build.md#1-copy-the-ecp5-example)
- Related procedure · [Projects and files / Create a project](projects.md#create-a-project)
- Related procedure · [Projects and files / Open an existing design](projects.md#open-an-existing-design)
- Related procedure · [Constraints and IP / Assign ports to pins](design.md#assign-ports-to-pins)
- Related procedure · [Export and programming / Hardware workflow and limits](delivery.md#hardware-workflow-and-limits)
- Automation · [Command line / Synthesize for a device](cli.md#synthesize-for-a-device)
- Automation · [Command line / Build with open tools](cli.md#build-with-open-tools)
- Automation · [Command line / Build a bitstream with external tools](cli.md#build-a-bitstream-with-external-tools)
- Recovery or definition · [Troubleshooting / Installation and project problems](help.md#installation-and-project-problems)

**Review images** — [device](images/device.png), [examples](images/examples.png), [new-project](images/new-project.png), [pins](images/pins.png)

## Xilinx

**Verify** — Regenerate the pin and grade indexes, check derived layouts, test restored pads, run every enabled part with both writers and audit the saved frame checks.

**Code and related references** — [`lib/series7.tsv`](../../lib/series7.tsv), [`lib/series7_packages.tsv`](../../lib/series7_packages.tsv), [`lib/series7_io.tsv`](../../lib/series7_io.tsv), [`scripts/series7_catalog.py`](../../scripts/series7_catalog.py), [`scripts/build_series7_databases.py`](../../scripts/build_series7_databases.py), [`scripts/kintex_layout.py`](../../scripts/kintex_layout.py), [`scripts/series7_pins.py`](../../scripts/series7_pins.py), [`tests/nextpnr/check_kintex_layouts.py`](../../tests/nextpnr/check_kintex_layouts.py), [`tests/nextpnr/check_series7_pins.py`](../../tests/nextpnr/check_series7_pins.py), [`tests/nextpnr/test_extended_devices.py`](../../tests/nextpnr/test_extended_devices.py), [`results/series7/kintex_designs.csv`](../../results/series7/kintex_designs.csv), [`results/series7/pins.csv`](../../results/series7/pins.csv), [`patches/nextpnr-artix7/0009-series7-capacity.patch`](../../patches/nextpnr-artix7/0009-series7-capacity.patch), [`patches/nextpnr-artix7/0010-zynq-single-core.patch`](../../patches/nextpnr-artix7/0010-zynq-single-core.patch), [`patches/nextpnr-artix7/0011-kintex-bonds.patch`](../../patches/nextpnr-artix7/0011-kintex-bonds.patch), [`patches/nextpnr-artix7/generator-sparse-nodes.patch`](../../patches/nextpnr-artix7/generator-sparse-nodes.patch), [`gui/src/engine/artix7/parts.rs`](../../gui/src/engine/artix7/parts.rs) · `fabric_database`, [`gui/src/engine/artix7/router.rs`](../../gui/src/engine/artix7/router.rs) · `extra_database`, [`gui/src/engine/artix7/frames.rs`](../../gui/src/engine/artix7/frames.rs) · `append_part_features`, [`gui/src/engine/artix7/frames.rs`](../../gui/src/engine/artix7/frames.rs) · `check_gfan_mirror`, [`gui/src/engine/artix7/frames.rs`](../../gui/src/engine/artix7/frames.rs) · `zynq_ground_ties_match_reference_frames_and_image`, [`results/series7/enables/fast/README.md`](../../results/series7/enables/fast/README.md), [`gui/src/main.rs`](../../gui/src/main.rs) · `picker_parts`, [`tests/nextpnr/check_series7.py`](../../tests/nextpnr/check_series7.py), [`results/series7/README.md`](../../results/series7/README.md), [`results/series7/counter.csv`](../../results/series7/counter.csv), [`scripts/benchmark_series7.py`](../../scripts/benchmark_series7.py), [`scripts/check_fpga_benchmarks.py`](../../scripts/check_fpga_benchmarks.py), [`tests/nextpnr/test_family_benchmarks.py`](../../tests/nextpnr/test_family_benchmarks.py), [`results/series7/summary.csv`](../../results/series7/summary.csv), [`results/series7/trials.csv`](../../results/series7/trials.csv), [`tests/nextpnr/check_series7_profiles.py`](../../tests/nextpnr/check_series7_profiles.py), [`results/series7/profiles/README.md`](../../results/series7/profiles/README.md), [`results/series7/profiles/verification.csv`](../../results/series7/profiles/verification.csv), [`results/series7/profiles/summary.csv`](../../results/series7/profiles/summary.csv), [`results/series7/profiles/trials.csv`](../../results/series7/profiles/trials.csv), [`results/series7/profiles/fast_summary.csv`](../../results/series7/profiles/fast_summary.csv), [`results/series7/profiles/fast_trials.csv`](../../results/series7/profiles/fast_trials.csv), [`results/series7/profiles/previous_summary.csv`](../../results/series7/profiles/previous_summary.csv), [`results/series7/profiles/previous_trials.csv`](../../results/series7/profiles/previous_trials.csv), [`results/series7/profiles/widths.csv`](../../results/series7/profiles/widths.csv), [`results/series7/profiles/counter.csv`](../../results/series7/profiles/counter.csv), [`results/series7/profiles/artix7.csv`](../../results/series7/profiles/artix7.csv), [`results/series7/profiles/previous_artix7.csv`](../../results/series7/profiles/previous_artix7.csv), [`results/series7/profiles/picorv32.csv`](../../results/series7/profiles/picorv32.csv), [`THIRD_PARTY_LICENSES.md`](../../THIRD_PARTY_LICENSES.md)

- Primary · [Setup and devices](setup.md)
- Primary · [Setup and devices / Spartan-7, Kintex-7 and Zynq-7000](setup.md#spartan-7-kintex-7-and-zynq-7000)
- Overview · [Start here / Find a task](README.md#find-a-task)

## Gowin

**Verify** — Check ambiguous revisions, reserved pads and CST editing. Rebuild timed and untimed order codes, compare both packers, decode the untimed images and review proof results. Compare LUT counts, Router2 and the same-seed retry. Compare CRC clocks, XOR mapping and checked builds across all three dies. Check GW1N, GW2A and GW5A-25A multiplier paths, register mapping, missing delay data and the paired trials. For GW5A, check C1/I0 and C2/I1 paths and the opt-in output register walkthrough. Confirm the default timing estimate, untimed CLI exit code, stock repack and bypass control.

**Code and related references** — [`lib/gowin.tsv`](../../lib/gowin.tsv), [`lib/gowin_parts.tsv`](../../lib/gowin_parts.tsv), [`lib/gowin_io.tsv`](../../lib/gowin_io.tsv), [`scripts/gowin_catalog.py`](../../scripts/gowin_catalog.py), [`scripts/build_gowin_packer.py`](../../scripts/build_gowin_packer.py), [`scripts/build_gowin_router.py`](../../scripts/build_gowin_router.py), [`scripts/build_gowin_databases.py`](../../scripts/build_gowin_databases.py), [`gui/src/engine/gowin/gw1n2_pack.py`](../../gui/src/engine/gowin/gw1n2_pack.py), [`gui/src/engine/gowin/preload.py`](../../gui/src/engine/gowin/preload.py), [`gui/src/engine/gowin/logic.rs`](../../gui/src/engine/gowin/logic.rs), [`gui/src/engine/gowin/lut.rs`](../../gui/src/engine/gowin/lut.rs), [`gui/src/engine/parity.rs`](../../gui/src/engine/parity.rs) · `rewrite`, [`gui/src/engine/parity/basis.rs`](../../gui/src/engine/parity/basis.rs) · `factor`, [`tests/nextpnr/test_gowin_preload.py`](../../tests/nextpnr/test_gowin_preload.py), [`tests/nextpnr/test_gowin_constants.py`](../../tests/nextpnr/test_gowin_constants.py), [`patches/nextpnr-gowin/0003-gw1n2-no-pll.patch`](../../patches/nextpnr-gowin/0003-gw1n2-no-pll.patch), [`patches/nextpnr-gowin/0004-product-delays.patch`](../../patches/nextpnr-gowin/0004-product-delays.patch), [`patches/nextpnr-gowin/0005-untimed-parts.patch`](../../patches/nextpnr-gowin/0005-untimed-parts.patch), [`gui/src/engine/gowin/bitstream.rs`](../../gui/src/engine/gowin/bitstream.rs), [`patches/nextpnr-gowin/0006-index-global-routes.patch`](../../patches/nextpnr-gowin/0006-index-global-routes.patch), [`scripts/compare_gowin_router.py`](../../scripts/compare_gowin_router.py), [`results/gowin/router_trials.csv`](../../results/gowin/router_trials.csv), [`results/gowin/router_summary.csv`](../../results/gowin/router_summary.csv), [`results/gowin/placement_trials.csv`](../../results/gowin/placement_trials.csv), [`results/gowin/placement_summary.csv`](../../results/gowin/placement_summary.csv), [`results/gowin/untimed.csv`](../../results/gowin/untimed.csv), [`results/gowin/untimed_area.csv`](../../results/gowin/untimed_area.csv), [`tests/nextpnr/serial_crc.v`](../../tests/nextpnr/serial_crc.v), [`tests/nextpnr/check_gowin_serial.py`](../../tests/nextpnr/check_gowin_serial.py), [`results/gowin/untimed_serial.csv`](../../results/gowin/untimed_serial.csv), [`scripts/study_gowin_timing.py`](../../scripts/study_gowin_timing.py), [`tests/nextpnr/test_gowin_study.py`](../../tests/nextpnr/test_gowin_study.py), [`patches/nextpnr-gowin/study-post-route-timing.patch`](../../patches/nextpnr-gowin/study-post-route-timing.patch), [`results/gowin/timing_study.csv`](../../results/gowin/timing_study.csv), [`scripts/compare_gowin_report.py`](../../scripts/compare_gowin_report.py), [`tests/nextpnr/test_gowin_report.py`](../../tests/nextpnr/test_gowin_report.py), [`results/gowin/timing_controls.csv`](../../results/gowin/timing_controls.csv), [`tests/nextpnr/timing_probe.v`](../../tests/nextpnr/timing_probe.v), [`tests/nextpnr/check_gowin_timing_probe.py`](../../tests/nextpnr/check_gowin_timing_probe.py), [`results/gowin/timing_probe.csv`](../../results/gowin/timing_probe.csv), [`results/gowin/timing_probe_models.csv`](../../results/gowin/timing_probe_models.csv), [`results/gowin/timing_probe_paths.csv`](../../results/gowin/timing_probe_paths.csv), [`patches/nextpnr-gowin/0007-compare-models.patch`](../../patches/nextpnr-gowin/0007-compare-models.patch), [`gui/src/engine/gowin/comparison.rs`](../../gui/src/engine/gowin/comparison.rs), [`gui/src/engine.rs`](../../gui/src/engine.rs) · `unverified_gowin_models`, [`gui/src/core.rs`](../../gui/src/core.rs) · `GowinModel`, [`gui/src/bin/fpgaflow.rs`](../../gui/src/bin/fpgaflow.rs) · `unverified_gowin_models`, [`gui/src/report.rs`](../../gui/src/report.rs) · `unverified_gowin_models`, [`gui/src/main.rs`](../../gui/src/main.rs) · `picker_untimed`, [`gui/src/engine/gowin.rs`](../../gui/src/engine/gowin.rs) · `untimed`, [`tests/nextpnr/check_gw5a_products.py`](../../tests/nextpnr/check_gw5a_products.py), [`tests/nextpnr/check_gw5a_registers.py`](../../tests/nextpnr/check_gw5a_registers.py), [`tests/nextpnr/test_extended_devices.py`](../../tests/nextpnr/test_extended_devices.py), [`results/gowin/products.csv`](../../results/gowin/products.csv), [`results/gowin/products_c1.csv`](../../results/gowin/products_c1.csv), [`results/gowin/products_before_alu.csv`](../../results/gowin/products_before_alu.csv), [`results/gowin/gw5a_registers.csv`](../../results/gowin/gw5a_registers.csv), [`results/gowin/product_summary.csv`](../../results/gowin/product_summary.csv), [`results/gowin/product_trials.csv`](../../results/gowin/product_trials.csv), [`results/gowin/serial_product_summary.csv`](../../results/gowin/serial_product_summary.csv), [`results/gowin/serial_product_trials.csv`](../../results/gowin/serial_product_trials.csv), [`results/gowin/serial_fir_summary.csv`](../../results/gowin/serial_fir_summary.csv), [`results/gowin/serial_fir_trials.csv`](../../results/gowin/serial_fir_trials.csv), [`results/gowin/gw1n2.csv`](../../results/gowin/gw1n2.csv), [`results/gowin/gw1n2_area.csv`](../../results/gowin/gw1n2_area.csv), [`patches/nextpnr-gowin/0001-exact-speed-grades.patch`](../../patches/nextpnr-gowin/0001-exact-speed-grades.patch), [`patches/nextpnr-gowin/0002-alu-registers.patch`](../../patches/nextpnr-gowin/0002-alu-registers.patch), [`gui/src/core.rs`](../../gui/src/core.rs) · `supported_on`, [`scripts/compare_gowin_area.py`](../../scripts/compare_gowin_area.py), [`gui/src/engine/gowin.rs`](../../gui/src/engine/gowin.rs) · `parts`, [`gui/src/engine/gowin.rs`](../../gui/src/engine/gowin.rs) · `stock_script`, [`gui/src/engine/gowin/cst.rs`](../../gui/src/engine/gowin/cst.rs) · `prepare`, [`gui/src/engine/gowin/netlist.rs`](../../gui/src/engine/gowin/netlist.rs) · `prepare_netlist`, [`gui/src/engine/gowin/dsp.rs`](../../gui/src/engine/gowin/dsp.rs) · `products`, [`gui/src/engine/gowin/dsp/registers.rs`](../../gui/src/engine/gowin/dsp/registers.rs) · `map_outputs`, [`gui/src/engine/gowin/dsp/registers.rs`](../../gui/src/engine/gowin/dsp/registers.rs) · `expand`, [`gui/src/engine.rs`](../../gui/src/engine.rs) · `FPGAFLOW_GW5A_OUTPUT_REGISTERS`, [`patches/nextpnr-gowin/0008-multiplier-delays.patch`](../../patches/nextpnr-gowin/0008-multiplier-delays.patch), [`patches/nextpnr-gowin/0009-output-register.patch`](../../patches/nextpnr-gowin/0009-output-register.patch), [`patches/nextpnr-gowin/0010-placement-and-routing-costs.patch`](../../patches/nextpnr-gowin/0010-placement-and-routing-costs.patch), [`patches/nextpnr-gowin/0011-model-paths.patch`](../../patches/nextpnr-gowin/0011-model-paths.patch), [`patches/nextpnr-gowin/0012-model-margins.patch`](../../patches/nextpnr-gowin/0012-model-margins.patch), [`patches/nextpnr-gowin/0013-share-source-search.patch`](../../patches/nextpnr-gowin/0013-share-source-search.patch), [`patches/nextpnr-gowin/0014-untimed-gw5a-oreg.patch`](../../patches/nextpnr-gowin/0014-untimed-gw5a-oreg.patch), [`patches/nextpnr-gowin/0015-small-output-registers.patch`](../../patches/nextpnr-gowin/0015-small-output-registers.patch), [`results/gowin/fanout_pico.csv`](../../results/gowin/fanout_pico.csv), [`results/gowin/fanout_trials.csv`](../../results/gowin/fanout_trials.csv), [`results/gowin/fanout_summary.csv`](../../results/gowin/fanout_summary.csv), [`results/gowin/timing_probe_margins.csv`](../../results/gowin/timing_probe_margins.csv), [`gui/src/core.rs`](../../gui/src/core.rs) · `GowinChecks`, [`gui/src/report.rs`](../../gui/src/report.rs) · `gowin_models`, [`tests/nextpnr/check_gowin_products.py`](../../tests/nextpnr/check_gowin_products.py), [`tests/nextpnr/check_gowin_outputs.py`](../../tests/nextpnr/check_gowin_outputs.py), [`results/gowin/output_registers.csv`](../../results/gowin/output_registers.csv), [`results/gowin/registered_area.csv`](../../results/gowin/registered_area.csv), [`results/gowin/registered_fir_summary.csv`](../../results/gowin/registered_fir_summary.csv), [`results/gowin/registered_fir_trials.csv`](../../results/gowin/registered_fir_trials.csv), [`gui/src/engine/gowin/mult27.v`](../../gui/src/engine/gowin/mult27.v), [`tests/nextpnr/test_gw5a.py`](../../tests/nextpnr/test_gw5a.py), [`gui/src/core.rs`](../../gui/src/core.rs) · `gowin_utilization`, [`gui/src/main.rs`](../../gui/src/main.rs) · `picker_parts`, [`gui/src/chip_planner.rs`](../../gui/src/chip_planner.rs) · `parse_pin_constraints`, [`tests/nextpnr/check_gowin.py`](../../tests/nextpnr/check_gowin.py), [`tests/nextpnr/gowin_small.v`](../../tests/nextpnr/gowin_small.v), [`results/gowin/README.md`](../../results/gowin/README.md), [`results/gowin/counter.csv`](../../results/gowin/counter.csv), [`results/gowin/area_counter.csv`](../../results/gowin/area_counter.csv), [`results/gowin/reference.csv`](../../results/gowin/reference.csv), [`results/gowin/designs.csv`](../../results/gowin/designs.csv), [`results/gowin/area.csv`](../../results/gowin/area.csv), [`results/gowin/fir_summary.csv`](../../results/gowin/fir_summary.csv), [`results/gowin/fir_trials.csv`](../../results/gowin/fir_trials.csv), [`results/gowin/area_summary.csv`](../../results/gowin/area_summary.csv), [`results/gowin/area_trials.csv`](../../results/gowin/area_trials.csv), [`results/gowin/acc_summary.csv`](../../results/gowin/acc_summary.csv), [`results/gowin/acc_trials.csv`](../../results/gowin/acc_trials.csv), [`results/gowin/gw12_fir_summary.csv`](../../results/gowin/gw12_fir_summary.csv), [`results/gowin/gw12_fir_trials.csv`](../../results/gowin/gw12_fir_trials.csv), [`results/gowin/before_lut4/area.csv`](../../results/gowin/before_lut4/area.csv), [`results/gowin/before_lut4/area_summary.csv`](../../results/gowin/before_lut4/area_summary.csv), [`results/gowin/before_lut4/area_trials.csv`](../../results/gowin/before_lut4/area_trials.csv), [`results/gowin/before_lut4/fir_summary.csv`](../../results/gowin/before_lut4/fir_summary.csv), [`results/gowin/before_lut4/fir_trials.csv`](../../results/gowin/before_lut4/fir_trials.csv), [`results/gowin/before_lut4/product_summary.csv`](../../results/gowin/before_lut4/product_summary.csv), [`results/gowin/before_lut4/product_trials.csv`](../../results/gowin/before_lut4/product_trials.csv), [`results/gowin/before_lut4/products.csv`](../../results/gowin/before_lut4/products.csv), [`results/gowin/before_lut4/summary.csv`](../../results/gowin/before_lut4/summary.csv), [`results/gowin/before_lut4/trials.csv`](../../results/gowin/before_lut4/trials.csv), [`results/gowin/summary.csv`](../../results/gowin/summary.csv), [`results/gowin/trials.csv`](../../results/gowin/trials.csv), [`scripts/benchmark_gowin.py`](../../scripts/benchmark_gowin.py), [`scripts/compare_gowin_fast.py`](../../scripts/compare_gowin_fast.py), [`results/gowin/fast_routes.csv`](../../results/gowin/fast_routes.csv), [`results/gowin/fast_trials.csv`](../../results/gowin/fast_trials.csv), [`results/gowin/fast_summary.csv`](../../results/gowin/fast_summary.csv), [`results/gowin/packing_trials.csv`](../../results/gowin/packing_trials.csv), [`results/gowin/packing_summary.csv`](../../results/gowin/packing_summary.csv), [`results/gowin/parity_routes.csv`](../../results/gowin/parity_routes.csv), [`results/gowin/parity_trials.csv`](../../results/gowin/parity_trials.csv), [`results/gowin/parity_summary.csv`](../../results/gowin/parity_summary.csv), [`results/gowin/parity_checked_trials.csv`](../../results/gowin/parity_checked_trials.csv), [`results/gowin/parity_checked_summary.csv`](../../results/gowin/parity_checked_summary.csv), [`scripts/check_fpga_benchmarks.py`](../../scripts/check_fpga_benchmarks.py), [`tests/nextpnr/test_family_benchmarks.py`](../../tests/nextpnr/test_family_benchmarks.py), [`THIRD_PARTY_LICENSES.md`](../../THIRD_PARTY_LICENSES.md)

- Primary · [Setup and devices](setup.md)
- Primary · [Setup and devices / Gowin with OSS CAD Suite](setup.md#gowin-with-oss-cad-suite)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Related procedure · [Build and optimization / Choose a Gowin objective](build.md#choose-a-gowin-objective)
- Related procedure · [Build and optimization / Try GW5A output registers without timing](build.md#try-gw5a-output-registers-without-timing)

## Artix

**Verify** — Check kit discovery, part resolution, XDC editing, clock targets, dual LUT pin order, proof coverage and frame readback.

**Code and related references** — [`lib/artix7.tsv`](../../lib/artix7.tsv), [`lib/artix7_io.tsv`](../../lib/artix7_io.tsv), [`lib/artix7_small.tsv`](../../lib/artix7_small.tsv), [`scripts/artix7_io.py`](../../scripts/artix7_io.py), [`scripts/artix7_fabric.py`](../../scripts/artix7_fabric.py), [`gui/src/engine/artix7/parts.rs`](../../gui/src/engine/artix7/parts.rs) · `layout_part`, [`gui/src/engine/artix7/parts.rs`](../../gui/src/engine/artix7/parts.rs) · `verify_header`, [`tests/nextpnr/check_artix7_fabric.py`](../../tests/nextpnr/check_artix7_fabric.py), [`tests/nextpnr/check_artix7_images.py`](../../tests/nextpnr/check_artix7_images.py), [`tests/nextpnr/artix7_inventory.tcl`](../../tests/nextpnr/artix7_inventory.tcl), [`tests/nextpnr/check_artix7_packages.py`](../../tests/nextpnr/check_artix7_packages.py), [`tests/nextpnr/artix7_pins.tcl`](../../tests/nextpnr/artix7_pins.tcl), [`gui/src/core.rs`](../../gui/src/core.rs) · `artix_io_banks`, [`gui/src/bin/fpgaflow.rs`](../../gui/src/bin/fpgaflow.rs) · `cmd_devices`, [`gui/src/main.rs`](../../gui/src/main.rs) · `picker_match`, [`gui/src/engine/artix7.rs`](../../gui/src/engine/artix7.rs) · `resolve`, [`gui/src/engine/artix7/xdc.rs`](../../gui/src/engine/artix7/xdc.rs) · `prepare`, [`gui/src/engine/artix7/netlist.rs`](../../gui/src/engine/artix7/netlist.rs) · `normalize`, [`gui/src/engine/artix7/memory.rs`](../../gui/src/engine/artix7/memory.rs) · `convert`, [`gui/src/engine/artix7/banks.rs`](../../gui/src/engine/artix7/banks.rs) · `rebuild`, [`gui/src/engine/artix7/frames.rs`](../../gui/src/engine/artix7/frames.rs) · `assemble`, [`gui/src/engine/artix7/frames/bitstream.rs`](../../gui/src/engine/artix7/frames/bitstream.rs) · `image`, [`gui/src/engine/artix7/frames/stepdown.rs`](../../gui/src/engine/artix7/frames/stepdown.rs) · `expand`, [`gui/src/engine/artix7/frames.rs`](../../gui/src/engine/artix7/frames.rs) · `hp_tag`, [`gui/src/engine/artix7/netlist.rs`](../../gui/src/engine/artix7/netlist.rs) · `restore_unknown_outputs`, [`gui/src/engine/transition.rs`](../../gui/src/engine/transition.rs) · `sat_proof_rejects_changed_async_reset`, [`tests/nextpnr/ram_dual_tb.v`](../../tests/nextpnr/ram_dual_tb.v), [`gui/src/engine/artix7/netlist.rs`](../../gui/src/engine/artix7/netlist.rs) · `lut_sites`, [`scripts/analyze_artix7.py`](../../scripts/analyze_artix7.py), [`gui/src/engine/artix7/delay.rs`](../../gui/src/engine/artix7/delay.rs) · `cache_key`, [`gui/src/ip.rs`](../../gui/src/ip.rs) · `CATALOG`, [`gui/src/chip_planner.rs`](../../gui/src/chip_planner.rs) · `artix_grid`, [`scripts/install_openxc7.py`](../../scripts/install_openxc7.py), [`scripts/build_artix7_router.py`](../../scripts/build_artix7_router.py), [`gui/src/engine/artix7/router.rs`](../../gui/src/engine/artix7/router.rs) · `choose`, [`scripts/prepare_artix7_library.py`](../../scripts/prepare_artix7_library.py), [`gui/src/engine/artix7/library.rs`](../../gui/src/engine/artix7/library.rs) · `stage`, [`gui/src/engine/artix7.rs`](../../gui/src/engine/artix7.rs) · `map_luts`, [`tests/yosys/compare_xc7_libraries.py`](../../tests/yosys/compare_xc7_libraries.py), [`patches/yosys/0016-load-xc7-templates-on-demand.patch`](../../patches/yosys/0016-load-xc7-templates-on-demand.patch), [`patches/yosys/0017-xc7-distributed-memory-delay.patch`](../../patches/yosys/0017-xc7-distributed-memory-delay.patch), [`gui/src/engine/artix7/remap.rs`](../../gui/src/engine/artix7/remap.rs) · `prepare`, [`gui/src/engine/parity.rs`](../../gui/src/engine/parity.rs) · `rewrite`, [`gui/src/engine/parity/basis.rs`](../../gui/src/engine/parity/basis.rs) · `factor`, [`gui/src/engine/objective.rs`](../../gui/src/engine/objective.rs) · `batch`, [`gui/src/engine/artix7/remap/arithmetic.rs`](../../gui/src/engine/artix7/remap/arithmetic.rs) · `plan`, [`gui/src/engine/artix7/remap/arithmetic/tests.rs`](../../gui/src/engine/artix7/remap/arithmetic/tests.rs), [`tests/nextpnr/check_artix7_arithmetic.py`](../../tests/nextpnr/check_artix7_arithmetic.py), [`tests/nextpnr/check_artix7_io.py`](../../tests/nextpnr/check_artix7_io.py), [`gui/src/engine/artix7/xdc.rs`](../../gui/src/engine/artix7/xdc.rs) · `validate_io`, [`gui/src/engine/artix7/remap/dual.rs`](../../gui/src/engine/artix7/remap/dual.rs) · `pair_luts`, [`gui/src/engine/transition.rs`](../../gui/src/engine/transition.rs) · `prove`, [`patches/yosys/0015-skip-empty-xilinx-init-slices.patch`](../../patches/yosys/0015-skip-empty-xilinx-init-slices.patch), [`tests/yosys/compare_xc7_init.py`](../../tests/yosys/compare_xc7_init.py), [`patches/nextpnr-artix7/0001-index-router-wires-by-tile.patch`](../../patches/nextpnr-artix7/0001-index-router-wires-by-tile.patch), [`patches/nextpnr-artix7/0002-buffer-fasm.patch`](../../patches/nextpnr-artix7/0002-buffer-fasm.patch), [`patches/nextpnr-artix7/0003-cache-placement-rejections.patch`](../../patches/nextpnr-artix7/0003-cache-placement-rejections.patch), [`patches/nextpnr-artix7/0004-reuse-wire-lookups.patch`](../../patches/nextpnr-artix7/0004-reuse-wire-lookups.patch), [`patches/nextpnr-artix7/0005-artix-shared-dies.patch`](../../patches/nextpnr-artix7/0005-artix-shared-dies.patch), [`patches/nextpnr-artix7/0006-stop-unreachable-worker-search.patch`](../../patches/nextpnr-artix7/0006-stop-unreachable-worker-search.patch), [`patches/nextpnr-artix7/0007-pack-secondary-ff.patch`](../../patches/nextpnr-artix7/0007-pack-secondary-ff.patch), [`patches/nextpnr-artix7/0008-cache-placement-timing-weights.patch`](../../patches/nextpnr-artix7/0008-cache-placement-timing-weights.patch), [`patches/nextpnr-artix7/0012-measure-delay-sources.patch`](../../patches/nextpnr-artix7/0012-measure-delay-sources.patch), [`patches/nextpnr-artix7/0013-index-routing-names.patch`](../../patches/nextpnr-artix7/0013-index-routing-names.patch), [`patches/nextpnr-artix7/0014-skip-zero-load-lookup.patch`](../../patches/nextpnr-artix7/0014-skip-zero-load-lookup.patch), [`scripts/compare_series7_router.py`](../../scripts/compare_series7_router.py), [`scripts/build_series7_delays.py`](../../scripts/build_series7_delays.py), [`tests/nextpnr/test_series7_delays.py`](../../tests/nextpnr/test_series7_delays.py), [`results/series7/delays/README.md`](../../results/series7/delays/README.md), [`results/series7/delays/catalog.csv`](../../results/series7/delays/catalog.csv), [`results/series7/delays/verified.json`](../../results/series7/delays/verified.json), [`results/series7/delays/summary.csv`](../../results/series7/delays/summary.csv), [`results/series7/delays/trials.csv`](../../results/series7/delays/trials.csv), [`results/series7/delays/repeat_summary.csv`](../../results/series7/delays/repeat_summary.csv), [`results/series7/delays/repeat_trials.csv`](../../results/series7/delays/repeat_trials.csv), [`tests/nextpnr/test_series7_router.py`](../../tests/nextpnr/test_series7_router.py), [`results/series7/router/README.md`](../../results/series7/router/README.md), [`results/series7/router/summary.csv`](../../results/series7/router/summary.csv), [`results/series7/router/trials.csv`](../../results/series7/router/trials.csv), [`results/series7/router/memory.csv`](../../results/series7/router/memory.csv), [`results/series7/router/workers.csv`](../../results/series7/router/workers.csv), [`results/series7/router/catalog.csv`](../../results/series7/router/catalog.csv), [`tests/nextpnr/test_artix7_build.py`](../../tests/nextpnr/test_artix7_build.py), [`tests/nextpnr/compare_artix7.py`](../../tests/nextpnr/compare_artix7.py), [`tests/nextpnr/check_artix7_ram.py`](../../tests/nextpnr/check_artix7_ram.py), [`tests/nextpnr/check_artix7_pairs.py`](../../tests/nextpnr/check_artix7_pairs.py), [`tests/nextpnr/ram18_tb.v`](../../tests/nextpnr/ram18_tb.v), [`gui/src/engine/artix7/ram18.v`](../../gui/src/engine/artix7/ram18.v), [`scripts/benchmark_artix7.py`](../../scripts/benchmark_artix7.py), [`designs/counter_artix7/design.cfg`](../../designs/counter_artix7/design.cfg), [`results/artix7/README.md`](../../results/artix7/README.md), [`results/artix7/series7_router.csv`](../../results/artix7/series7_router.csv), [`results/artix7/series7_router_pins.csv`](../../results/artix7/series7_router_pins.csv)

- Primary · [Setup and devices](setup.md)
- Primary · [Setup and devices / Artix-7 with OpenXC7](setup.md#artix-7-with-openxc7)
- Primary · [Setup and devices / Artix-7 mapping](setup.md#artix-7-mapping)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Related procedure · [Build and optimization / Choose an Artix-7 objective](build.md#choose-an-artix-7-objective)
- Related procedure · [Build and optimization / Compare registered products](build.md#compare-registered-products)

## Projects

**Verify** — Create and reopen a copy. Confirm top, source list and target.

**Code and related references** — [`gui/src/start.rs`](../../gui/src/start.rs) · `SAMPLES`, [`gui/src/workspace.rs`](../../gui/src/workspace.rs) · `NewProjectWizard`, [`gui/src/main.rs`](../../gui/src/main.rs) · `save_project_cfg`, [`gui/src/engine.rs`](../../gui/src/engine.rs) · `is_tb_name`, [`designs/fir_ecp5/design.cfg`](../../designs/fir_ecp5/design.cfg)

- Primary · [Projects and files](projects.md)
- Primary · [Projects and files / Create a project](projects.md#create-a-project)
- Primary · [Projects and files / Open an existing design](projects.md#open-an-existing-design)
- Primary · [Projects and files / Understand design.cfg](projects.md#understand-designcfg)
- Primary · [Projects and files / Write a self-checking test](projects.md#write-a-self-checking-test)
- Overview · [LogicRook Studio handbook](README.md)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Related procedure · [Setup and devices / Choose a supported part](setup.md#choose-a-supported-part)
- Related procedure · [Setup and devices / Artix-7 with OpenXC7](setup.md#artix-7-with-openxc7)
- Walkthrough · [First build with the FIR filter](first-build.md)
- Walkthrough · [First build · FIR filter / 1. Copy the ECP5 example](first-build.md#1-copy-the-ecp5-example)
- Walkthrough · [First build · FIR filter / 2. Read the source and check it](first-build.md#2-read-the-source-and-check-it)
- Related procedure · [Editor and shortcuts / Navigate a large project](editor.md#navigate-a-large-project)
- Related procedure · [Constraints and IP / Assign ports to pins](design.md#assign-ports-to-pins)
- Related procedure · [Constraints and IP / Generate a PLL](design.md#generate-a-pll)
- Related procedure · [Constraints and IP / Add a core or a memory image](design.md#add-a-core-or-a-memory-image)
- Related procedure · [System builder / Describe a system as text](system.md#describe-a-system-as-text)
- Related procedure · [Simulation and waveforms / Choose a model](simulation.md#choose-a-model)
- Related procedure · [Build and optimization / Choose an ECP5 objective](build.md#choose-an-ecp5-objective)
- Related procedure · [Build and optimization / Choose a Gowin objective](build.md#choose-a-gowin-objective)
- Related procedure · [Build and optimization / Choose an Artix-7 objective](build.md#choose-an-artix-7-objective)
- Related procedure · [Export and programming / Save a build](delivery.md#save-a-build)
- Automation · [Command line / Synthesize for a device](cli.md#synthesize-for-a-device)
- Automation · [Command line / Build with open tools](cli.md#build-with-open-tools)
- Automation · [Command line / Build a bitstream with external tools](cli.md#build-a-bitstream-with-external-tools)
- Recovery or definition · [Troubleshooting / Installation and project problems](help.md#installation-and-project-problems)
- Maintenance · [Updating the guide / Capture real screens](maintain.md#capture-real-screens)

**Review images** — [commands](images/commands.png), [device](images/device.png), [examples](images/examples.png), [ip-library](images/ip-library.png), [ip](images/ip.png), [new-project](images/new-project.png), [pins](images/pins.png), [projects](images/projects.png)

## Editor

**Verify** — Search unsaved text, run a command and undo Replace all.

**Code and related references** — [`gui/src/editor.rs`](../../gui/src/editor.rs) · `CodeEditor`, [`gui/src/explorer.rs`](../../gui/src/explorer.rs) · `FileList`, [`gui/src/commands.rs`](../../gui/src/commands.rs) · `Palette`, [`gui/src/search.rs`](../../gui/src/search.rs) · `ProjectSearch`, [`gui/src/main.rs`](../../gui/src/main.rs) · `handle_shortcuts`

- Primary · [Editor and shortcuts](editor.md)
- Primary · [Editor and shortcuts / Navigate a large project](editor.md#navigate-a-large-project)
- Primary · [Editor and shortcuts / Arrange the workspace](editor.md#arrange-the-workspace)
- Primary · [Editor and shortcuts / Diagnose a source error](editor.md#diagnose-a-source-error)
- Primary · [Editor and shortcuts / Keyboard reference](editor.md#keyboard-reference)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Walkthrough · [First build · FIR filter / 2. Read the source and check it](first-build.md#2-read-the-source-and-check-it)
- Walkthrough · [First build · FIR filter / 4. Configure and build](first-build.md#4-configure-and-build)
- Related procedure · [Projects and files / Create a project](projects.md#create-a-project)
- Related procedure · [Projects and files / Open an existing design](projects.md#open-an-existing-design)
- Related procedure · [System builder / Add a register](system.md#add-a-register)
- Related procedure · [Simulation and waveforms / Read a waveform](simulation.md#read-a-waveform)
- Related procedure · [Reports, timing and chip / Explore the physical layout](analysis.md#explore-the-physical-layout)
- Recovery or definition · [Troubleshooting / Installation and project problems](help.md#installation-and-project-problems)

**Review images** — [appearance](images/appearance.png), [chip](images/chip.png), [commands](images/commands.png), [editor](images/editor.png), [new-project](images/new-project.png), [shortcuts](images/shortcuts.png), [simulation](images/simulation.png)

## Layout

**Verify** — Compare narrow and wide layouts, focus and contrast.

**Code and related references** — [`gui/src/theme.rs`](../../gui/src/theme.rs) · `apply_with_contrast`, [`gui/src/workspace.rs`](../../gui/src/workspace.rs) · `StudioSettings`, [`gui/src/main.rs`](../../gui/src/main.rs) · `editor_side_panels`, [`gui/src/main.rs`](../../gui/src/main.rs) · `draw_logo`, [`gui/assets/brand/README.md`](../../gui/assets/brand/README.md), [`scripts/build_icons.py`](../../scripts/build_icons.py), [`docs/guide/tools/template.html`](../../docs/guide/tools/template.html), [`README.md`](../../README.md)

- Primary · [Editor and shortcuts](editor.md)
- Primary · [Editor and shortcuts / Arrange the workspace](editor.md#arrange-the-workspace)
- Primary · [Editor and shortcuts / Keyboard reference](editor.md#keyboard-reference)
- Recovery or definition · [Troubleshooting / Installation and project problems](help.md#installation-and-project-problems)

**Review images** — [appearance](images/appearance.png), [shortcuts](images/shortcuts.png)

## Lint

**Verify** — Introduce a syntax error in a copy. Follow the first diagnostic.

**Code and related references** — [`gui/src/core.rs`](../../gui/src/core.rs) · `spawn_lint`, [`gui/src/main.rs`](../../gui/src/main.rs) · `start_lint`, [`gui/src/bin/fpgaflow.rs`](../../gui/src/bin/fpgaflow.rs) · `cmd_lint`

- Primary · [Editor and shortcuts](editor.md)
- Primary · [Editor and shortcuts / Diagnose a source error](editor.md#diagnose-a-source-error)
- Primary · [Editor and shortcuts / Keyboard reference](editor.md#keyboard-reference)
- Walkthrough · [First build · FIR filter / 2. Read the source and check it](first-build.md#2-read-the-source-and-check-it)
- Recovery or definition · [Troubleshooting / Simulation and implementation problems](help.md#simulation-and-implementation-problems)

**Review images** — [shortcuts](images/shortcuts.png)

## Console

**Verify** — Filter, wrap, copy and resume following a log.

**Code and related references** — [`gui/src/console.rs`](../../gui/src/console.rs) · `LogBuf`, [`gui/src/commands.rs`](../../gui/src/commands.rs) · `toggle_console`, [`gui/src/main.rs`](../../gui/src/main.rs) · `ConsoleTab`

- Primary · [Editor and shortcuts](editor.md)
- Primary · [Editor and shortcuts / Arrange the workspace](editor.md#arrange-the-workspace)
- Primary · [Editor and shortcuts / Diagnose a source error](editor.md#diagnose-a-source-error)
- Related procedure · [Build and optimization / Follow the stages](build.md#follow-the-stages)
- Recovery or definition · [Troubleshooting / Simulation and implementation problems](help.md#simulation-and-implementation-problems)

**Review images** — [appearance](images/appearance.png)

## Pins

**Verify** — Find A2, test a conflicting assignment, apply and save in a copy.

**Code and related references** — [`gui/src/chip_planner.rs`](../../gui/src/chip_planner.rs) · `PinPlanner`, [`gui/src/main.rs`](../../gui/src/main.rs) · `page_constraints`, [`gui/src/workspace.rs`](../../gui/src/workspace.rs) · `find_constraints_file`, [`designs/fir_ecp5/pins.lpf`](../../designs/fir_ecp5/pins.lpf)

- Primary · [Constraints and IP](design.md)
- Primary · [Constraints and IP / Assign ports to pins](design.md#assign-ports-to-pins)
- Primary · [Constraints and IP / Let a pin float](design.md#let-a-pin-float)
- Primary · [Constraints and IP / Translate a constraint file](design.md#translate-a-constraint-file)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Related procedure · [Setup and devices / Choose a supported part](setup.md#choose-a-supported-part)
- Related procedure · [Setup and devices / Spartan-7, Kintex-7 and Zynq-7000](setup.md#spartan-7-kintex-7-and-zynq-7000)
- Related procedure · [Setup and devices / Gowin with OSS CAD Suite](setup.md#gowin-with-oss-cad-suite)
- Walkthrough · [First build · FIR filter / 2. Read the source and check it](first-build.md#2-read-the-source-and-check-it)
- Related procedure · [Projects and files / Understand design.cfg](projects.md#understand-designcfg)
- Related procedure · [System builder / Add hardware blocks](system.md#add-hardware-blocks)
- Related procedure · [Build and optimization / Follow the stages](build.md#follow-the-stages)
- Related procedure · [Export and programming / Hardware workflow and limits](delivery.md#hardware-workflow-and-limits)
- Recovery or definition · [Troubleshooting / Simulation and implementation problems](help.md#simulation-and-implementation-problems)
- Recovery or definition · [Troubleshooting / Glossary](help.md#glossary)

**Review images** — [device](images/device.png), [pins](images/pins.png)

## Constraints

**Verify** — Convert the FIR LPF to PCF. Inspect lost properties and warnings.

**Code and related references** — [`gui/src/core.rs`](../../gui/src/core.rs) · `translate_constraints`, [`gui/src/main.rs`](../../gui/src/main.rs) · `converter`, [`gui/src/bin/fpgaflow.rs`](../../gui/src/bin/fpgaflow.rs) · `cmd_constraints`, [`docs/constraints.md`](../../docs/constraints.md)

- Primary · [Constraints and IP](design.md)
- Primary · [Constraints and IP / Translate a constraint file](design.md#translate-a-constraint-file)
- Primary · [Constraints and IP / Add a core or a memory image](design.md#add-a-core-or-a-memory-image)
- Recovery or definition · [Troubleshooting / Simulation and implementation problems](help.md#simulation-and-implementation-problems)

**Review images** — [ip-library](images/ip-library.png)

## Ip

**Verify** — Test every exported core. Check library filters, PLL input, generated HDL, overwrite prompts and memory preview.

**Code and related references** — [`gui/src/ip.rs`](../../gui/src/ip.rs) · `CATALOG`, [`lib/ip/LICENSE`](../../lib/ip/LICENSE), [`licenses/README.md`](../../licenses/README.md), [`gui/src/graph.rs`](../../gui/src/graph.rs) · `Graph`, [`gui/src/graph_ui.rs`](../../gui/src/graph_ui.rs) · `Editor`, [`lib/ip/ports.json`](../../lib/ip/ports.json), [`scripts/graph_ports.py`](../../scripts/graph_ports.py), [`tests/ip/check_graph.py`](../../tests/ip/check_graph.py), [`lib/ip/index.rs`](../../lib/ip/index.rs), [`tests/ip/check_catalog.py`](../../tests/ip/check_catalog.py), [`tests/ip/vectors.json`](../../tests/ip/vectors.json), [`tests/ip/map_catalog.py`](../../tests/ip/map_catalog.py), [`tests/ip/route_catalog.py`](../../tests/ip/route_catalog.py), [`lib/ip/pipelined/fir_smoother.v`](../../lib/ip/pipelined/fir_smoother.v), [`lib/ip/pipelined/signed_product.v`](../../lib/ip/pipelined/signed_product.v), [`lib/ip/pipelined/population_count.v`](../../lib/ip/pipelined/population_count.v), [`scripts/report_ip.py`](../../scripts/report_ip.py), [`gui/src/bin/fpgaflow.rs`](../../gui/src/bin/fpgaflow.rs) · `cmd_ip`, [`gui/src/wizards.rs`](../../gui/src/wizards.rs) · `WizardsHub`, [`gui/src/main.rs`](../../gui/src/main.rs) · `page_ip`, [`gui/src/main.rs`](../../gui/src/main.rs) · `overwrite_dialog`

- Primary · [Constraints and IP](design.md)
- Primary · [Constraints and IP / Generate a PLL](design.md#generate-a-pll)
- Primary · [Constraints and IP / Add a core or a memory image](design.md#add-a-core-or-a-memory-image)
- Primary · [Constraints and IP / Wire a block diagram](design.md#wire-a-block-diagram)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Related procedure · [System builder / Add hardware blocks](system.md#add-hardware-blocks)
- Automation · [Command line / Build a block diagram](cli.md#build-a-block-diagram)
- Automation · [Command line / Export IP from the library](cli.md#export-ip-from-the-library)
- Recovery or definition · [Troubleshooting / Simulation and implementation problems](help.md#simulation-and-implementation-problems)

**Review images** — [diagram](images/diagram.png), [ip-library](images/ip-library.png), [ip](images/ip.png)

## Simulation

**Verify** — Check generated stimulus, explicit PASS and deliberate FAIL.

**Code and related references** — [`gui/src/main.rs`](../../gui/src/main.rs) · `start_sim`, [`gui/src/engine.rs`](../../gui/src/engine.rs) · `run_native_sim`, [`gui/src/bin/fpgaflow.rs`](../../gui/src/bin/fpgaflow.rs) · `cmd_sim`, [`docs/guide/counter/counter_tb.v`](../../docs/guide/counter/counter_tb.v)

- Primary · [Simulation and waveforms](simulation.md)
- Primary · [Simulation and waveforms / Choose a model](simulation.md#choose-a-model)
- Primary · [Simulation and waveforms / Read a waveform](simulation.md#read-a-waveform)
- Primary · [Simulation and waveforms / Compare source and routed behavior](simulation.md#compare-source-and-routed-behavior)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Walkthrough · [First build · FIR filter / 3. Simulate before building](first-build.md#3-simulate-before-building)
- Related procedure · [Projects and files / Write a self-checking test](projects.md#write-a-self-checking-test)
- Related procedure · [Editor and shortcuts / Keyboard reference](editor.md#keyboard-reference)
- Related procedure · [Constraints and IP / Let a pin float](design.md#let-a-pin-float)
- Related procedure · [Constraints and IP / Add a core or a memory image](design.md#add-a-core-or-a-memory-image)
- Related procedure · [System builder / Describe a system as text](system.md#describe-a-system-as-text)
- Automation · [Command line / Run a specific simulation](cli.md#run-a-specific-simulation)
- Recovery or definition · [Troubleshooting / Simulation and implementation problems](help.md#simulation-and-implementation-problems)

**Review images** — [ip-library](images/ip-library.png), [shortcuts](images/shortcuts.png), [simulation](images/simulation.png)

## Analyzer

**Verify** — Simulate the core, run the RISC-V capture on the virtual board twice without reconnecting, repeat the routed captures and check both output formats.

**Code and related references** — [`gui/src/scope_ui.rs`](../../gui/src/scope_ui.rs) · `Analyzer`, [`gui/src/scope_ui/setup.rs`](../../gui/src/scope_ui/setup.rs), [`gui/src/scope/settings.rs`](../../gui/src/scope/settings.rs) · `Settings`, [`gui/src/scope/client.rs`](../../gui/src/scope/client.rs), [`gui/src/scope/protocol.rs`](../../gui/src/scope/protocol.rs), [`gui/src/scope/signals.rs`](../../gui/src/scope/signals.rs), [`gui/src/scope/instrument.rs`](../../gui/src/scope/instrument.rs) · `wrapper`, [`gui/src/engine/scope_build.rs`](../../gui/src/engine/scope_build.rs), [`gui/src/virtual_fpga/scope.rs`](../../gui/src/virtual_fpga/scope.rs), [`gui/src/bin/fpgaflow.rs`](../../gui/src/bin/fpgaflow.rs) · `cmd_scope`, [`lib/debug/ff_live_scope.v`](../../lib/debug/ff_live_scope.v), [`tests/virtual/live_scope_tb.v`](../../tests/virtual/live_scope_tb.v), [`tests/nextpnr/check_live_scope.py`](../../tests/nextpnr/check_live_scope.py), [`results/scope/live.csv`](../../results/scope/live.csv)

- Primary · [Simulation and waveforms](simulation.md)
- Primary · [Simulation and waveforms / Look inside a running design](simulation.md#look-inside-a-running-design)
- Automation · [Command line / Capture with the live analyzer](cli.md#capture-with-the-live-analyzer)

## System

**Verify** — Create the example, follow the tutorial on the virtual board, run every mode of check_system.py and compare the tables with runtime.h and the block headers.

**Code and related references** — [`gui/src/system.rs`](../../gui/src/system.rs), [`gui/src/system/config.rs`](../../gui/src/system/config.rs) · `System`, [`gui/src/system/generate.rs`](../../gui/src/system/generate.rs) · `check_block`, [`gui/src/system/files.rs`](../../gui/src/system/files.rs) · `FileState`, [`gui/src/system/project.rs`](../../gui/src/system/project.rs), [`gui/src/system/firmware.rs`](../../gui/src/system/firmware.rs) · `find_compiler`, [`gui/src/system/loader.rs`](../../gui/src/system/loader.rs) · `Follower`, [`gui/src/system_ui.rs`](../../gui/src/system_ui.rs), [`gui/src/system_ui/hardware.rs`](../../gui/src/system_ui/hardware.rs), [`gui/src/system_ui/program.rs`](../../gui/src/system_ui/program.rs), [`gui/src/connection.rs`](../../gui/src/connection.rs) · `Connection`, [`gui/src/engine/system_build.rs`](../../gui/src/engine/system_build.rs), [`gui/src/virtual_fpga/scope.rs`](../../gui/src/virtual_fpga/scope.rs) · `SystemSimulation`, [`gui/src/bin/fpgaflow/system.rs`](../../gui/src/bin/fpgaflow/system.rs) · `HELP`, [`lib/system/ff_system_core.v`](../../lib/system/ff_system_core.v), [`lib/system/ff_system_link.v`](../../lib/system/ff_system_link.v), [`lib/system/ff_system_gpio.v`](../../lib/system/ff_system_gpio.v), [`lib/system/ff_system_uart.v`](../../lib/system/ff_system_uart.v), [`lib/system/ff_system_spi.v`](../../lib/system/ff_system_spi.v), [`lib/system/ff_system_i2c.v`](../../lib/system/ff_system_i2c.v), [`lib/system/ff_system_pwm.v`](../../lib/system/ff_system_pwm.v), [`lib/system/example/fade.v`](../../lib/system/example/fade.v), [`lib/system/firmware/runtime.h`](../../lib/system/firmware/runtime.h), [`lib/system/firmware/runtime.c`](../../lib/system/firmware/runtime.c), [`lib/system/firmware/start.S`](../../lib/system/firmware/start.S), [`tests/system/check_system.py`](../../tests/system/check_system.py), [`tests/system/system_tb.v`](../../tests/system/system_tb.v), [`results/system/README.md`](../../results/system/README.md), [`results/system/size.csv`](../../results/system/size.csv)

- Primary · [System builder](system.md)
- Primary · [System builder / Build your first system](system.md#build-your-first-system)
- Primary · [System builder / Change the C program](system.md#change-the-c-program)
- Primary · [System builder / Add a register](system.md#add-a-register)
- Primary · [System builder / Use a real board](system.md#use-a-real-board)
- Primary · [System builder / Add hardware blocks](system.md#add-hardware-blocks)
- Primary · [System builder / Registers and C helpers](system.md#registers-and-c-helpers)
- Primary · [System builder / Describe a system as text](system.md#describe-a-system-as-text)
- Primary · [System builder / Fix a problem](system.md#fix-a-problem)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Related procedure · [Projects and files / Run firmware without a board](projects.md#run-firmware-without-a-board)
- Related procedure · [Simulation and waveforms / Try a virtual board](simulation.md#try-a-virtual-board)
- Automation · [Command line / Build and load a system](cli.md#build-and-load-a-system)
- Recovery or definition · [Troubleshooting / Simulation and implementation problems](help.md#simulation-and-implementation-problems)

**Review images** — [virtual-board](images/virtual-board.png)

## Waveforms

**Verify** — Load VCD, inspect A and B and reload a saved layout.

**Code and related references** — [`gui/src/waveform.rs`](../../gui/src/waveform.rs) · `WaveformViewer`, [`gui/src/main.rs`](../../gui/src/main.rs) · `open_waveform`, [`gui/src/engine/gowin/bsram.rs`](../../gui/src/engine/gowin/bsram.rs) · `normalize`, [`gui/src/engine/gowin/sp9.v`](../../gui/src/engine/gowin/sp9.v), [`gui/src/scope.rs`](../../gui/src/scope.rs) · `to_vcd`, [`lib/debug/ff_scope.v`](../../lib/debug/ff_scope.v), [`tests/nextpnr/check_scope.py`](../../tests/nextpnr/check_scope.py), [`tests/nextpnr/check_scope_port.py`](../../tests/nextpnr/check_scope_port.py), [`scripts/read_scope.py`](../../scripts/read_scope.py), [`results/scope/uart.csv`](../../results/scope/uart.csv)

- Primary · [Simulation and waveforms](simulation.md)
- Primary · [Simulation and waveforms / Look inside a running design](simulation.md#look-inside-a-running-design)
- Primary · [Simulation and waveforms / Capture signals with the logic analyzer](simulation.md#capture-signals-with-the-logic-analyzer)
- Primary · [Simulation and waveforms / Read a waveform](simulation.md#read-a-waveform)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Walkthrough · [First build · FIR filter / 3. Simulate before building](first-build.md#3-simulate-before-building)
- Related procedure · [Projects and files / Write a self-checking test](projects.md#write-a-self-checking-test)
- Automation · [Command line / Run a specific simulation](cli.md#run-a-specific-simulation)
- Recovery or definition · [Troubleshooting / Simulation and implementation problems](help.md#simulation-and-implementation-problems)
- Recovery or definition · [Troubleshooting / Glossary](help.md#glossary)

**Review images** — [simulation](images/simulation.png)

## Build

**Verify** — Check automatic and explicit seed counts, forced build and cancellation.

**Code and related references** — [`gui/src/main.rs`](../../gui/src/main.rs) · `build_at_effort`, [`gui/src/engine.rs`](../../gui/src/engine.rs) · `prepare_build`, [`gui/src/engine/routing.rs`](../../gui/src/engine/routing.rs) · `seed_count`, [`gui/src/widgets.rs`](../../gui/src/widgets.rs) · `LiveBuild`

- Primary · [Build and optimization](build.md)
- Primary · [Build and optimization / Follow the stages](build.md#follow-the-stages)
- Primary · [Build and optimization / Set effort and seeds](build.md#set-effort-and-seeds)
- Primary · [Build and optimization / Choose an ECP5 objective](build.md#choose-an-ecp5-objective)
- Primary · [Build and optimization / Choose a Gowin objective](build.md#choose-a-gowin-objective)
- Primary · [Build and optimization / Try GW5A output registers without timing](build.md#try-gw5a-output-registers-without-timing)
- Primary · [Build and optimization / Choose an Artix-7 objective](build.md#choose-an-artix-7-objective)
- Primary · [Build and optimization / Compare registered products](build.md#compare-registered-products)
- Primary · [Build and optimization / Understand a reused result](build.md#understand-a-reused-result)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Overview · [Start here / What a build produces](README.md#what-a-build-produces)
- Related procedure · [Setup and devices / Artix-7 mapping](setup.md#artix-7-mapping)
- Walkthrough · [First build with the FIR filter](first-build.md)
- Walkthrough · [First build · FIR filter / 4. Configure and build](first-build.md#4-configure-and-build)
- Related procedure · [Projects and files / Understand design.cfg](projects.md#understand-designcfg)
- Related procedure · [Editor and shortcuts / Keyboard reference](editor.md#keyboard-reference)
- Related procedure · [Simulation and waveforms / Compare source and routed behavior](simulation.md#compare-source-and-routed-behavior)
- Related procedure · [Reports, timing and chip / Interpret the verdict](analysis.md#interpret-the-verdict)
- Related procedure · [Reports, timing and chip / Trace a timing miss](analysis.md#trace-a-timing-miss)
- Automation · [Command line / Repeat the FIR build](cli.md#repeat-the-fir-build)
- Recovery or definition · [Troubleshooting / Simulation and implementation problems](help.md#simulation-and-implementation-problems)
- Recovery or definition · [Troubleshooting / Glossary](help.md#glossary)

**Review images** — [editor](images/editor.png), [reports](images/reports.png), [shortcuts](images/shortcuts.png), [timing](images/timing.png)

## Objectives

**Verify** — Compare ECP5 Performance and Balanced on FIR. Check 7-series placement and timing cutoffs. Simulate DSP pairing and fallbacks, test swapped cascade bits and compare identical timing models.

**Code and related references** — [`gui/src/engine/artix7.rs`](../../gui/src/engine/artix7.rs) · `synthesis`, [`scripts/fetch_sources.sh`](../../scripts/fetch_sources.sh), [`scripts/build_artix7_router.py`](../../scripts/build_artix7_router.py), [`patches/yosys/0018-xc7-registered-product-pairs.patch`](../../patches/yosys/0018-xc7-registered-product-pairs.patch), [`patches/nextpnr-artix7/0015-time-registered-products.patch`](../../patches/nextpnr-artix7/0015-time-registered-products.patch), [`patches/nextpnr-artix7/yosys-dsp-COPYING.txt`](../../patches/nextpnr-artix7/yosys-dsp-COPYING.txt), [`gui/src/engine/artix7/router.rs`](../../gui/src/engine/artix7/router.rs) · `product_timing`, [`gui/src/engine/artix7.rs`](../../gui/src/engine/artix7.rs) · `fast_route`, [`gui/src/engine/artix7/router.rs`](../../gui/src/engine/artix7/router.rs) · `fast_placement`, [`patches/nextpnr-artix7/0016-time-input-registered-products.patch`](../../patches/nextpnr-artix7/0016-time-input-registered-products.patch), [`patches/nextpnr-artix7/0017-scale-fast-placement.patch`](../../patches/nextpnr-artix7/0017-scale-fast-placement.patch), [`patches/nextpnr-artix7/0018-reuse-routing-timing.patch`](../../patches/nextpnr-artix7/0018-reuse-routing-timing.patch), [`results/series7/large/routing.csv`](../../results/series7/large/routing.csv), [`results/series7/large/wire_locations.csv`](../../results/series7/large/wire_locations.csv), [`results/series7/large/wire_locations.patch`](../../results/series7/large/wire_locations.patch), [`patches/nextpnr-artix7/0019-reuse-search-costs.patch`](../../patches/nextpnr-artix7/0019-reuse-search-costs.patch), [`results/series7/large/wire_costs.csv`](../../results/series7/large/wire_costs.csv), [`patches/nextpnr-artix7/0020-reduce-placement-probes.patch`](../../patches/nextpnr-artix7/0020-reduce-placement-probes.patch), [`patches/nextpnr-artix7/0021-spread-dense-register-banks.patch`](../../patches/nextpnr-artix7/0021-spread-dense-register-banks.patch), [`patches/nextpnr-artix7/0022-reuse-placement-equations.patch`](../../patches/nextpnr-artix7/0022-reuse-placement-equations.patch), [`results/series7/large/equations.csv`](../../results/series7/large/equations.csv), [`results/series7/large/equation_checks.csv`](../../results/series7/large/equation_checks.csv), [`scripts/compare_series7_spread.py`](../../scripts/compare_series7_spread.py), [`tests/nextpnr/test_series7_spread.py`](../../tests/nextpnr/test_series7_spread.py), [`results/series7/enables/spread/README.md`](../../results/series7/enables/spread/README.md), [`results/series7/enables/spread/seeds.csv`](../../results/series7/enables/spread/seeds.csv), [`results/series7/enables/spread/verified.csv`](../../results/series7/enables/spread/verified.csv), [`results/series7/enables/spread/controls.csv`](../../results/series7/enables/spread/controls.csv), [`results/series7/large/placement_probes.csv`](../../results/series7/large/placement_probes.csv), [`tests/nextpnr/check_series7_placement.py`](../../tests/nextpnr/check_series7_placement.py), [`results/series7/large/placement_checks.csv`](../../results/series7/large/placement_checks.csv), [`scripts/compare_series7_placement.py`](../../scripts/compare_series7_placement.py), [`tests/nextpnr/check_series7_large.py`](../../tests/nextpnr/check_series7_large.py), [`tests/nextpnr/test_series7_placement.py`](../../tests/nextpnr/test_series7_placement.py), [`results/series7/large/README.md`](../../results/series7/large/README.md), [`results/series7/large/sources.json`](../../results/series7/large/sources.json), [`results/series7/large/samples.csv`](../../results/series7/large/samples.csv), [`results/series7/large/refinement.csv`](../../results/series7/large/refinement.csv), [`results/series7/large/verification.csv`](../../results/series7/large/verification.csv), [`results/series7/large/verification_before_sweep.csv`](../../results/series7/large/verification_before_sweep.csv), [`results/series7/large/vex_startup.csv`](../../results/series7/large/vex_startup.csv), [`gui/src/engine/transition.rs`](../../gui/src/engine/transition.rs) · `large_transition_proof_checks_data_clock_reset_and_output`, [`gui/src/engine/artix7.rs`](../../gui/src/engine/artix7.rs) · `product_timing_note`, [`gui/src/engine/artix7/remap.rs`](../../gui/src/engine/artix7/remap.rs) · `product_pairs`, [`gui/src/engine/artix7/netlist.rs`](../../gui/src/engine/artix7/netlist.rs) · `unpack`, [`gui/src/engine/hard_blocks.rs`](../../gui/src/engine/hard_blocks.rs) · `pair`, [`gui/src/engine/transition.rs`](../../gui/src/engine/transition.rs) · `sat_proof_detects_swapped_dsp_cascade_bits`, [`gui/src/engine/reuse.rs`](../../gui/src/engine/reuse.rs), [`tests/yosys/check_xc7_products.py`](../../tests/yosys/check_xc7_products.py), [`tests/nextpnr/check_series7_products.py`](../../tests/nextpnr/check_series7_products.py), [`tests/nextpnr/check_series7_product_timing.py`](../../tests/nextpnr/check_series7_product_timing.py), [`scripts/check_fpga_benchmarks.py`](../../scripts/check_fpga_benchmarks.py), [`tests/nextpnr/test_family_benchmarks.py`](../../tests/nextpnr/test_family_benchmarks.py), [`THIRD_PARTY_LICENSES.md`](../../THIRD_PARTY_LICENSES.md), [`results/series7/products/README.md`](../../results/series7/products/README.md), [`results/series7/products/cases.csv`](../../results/series7/products/cases.csv), [`results/series7/products/fixtures.csv`](../../results/series7/products/fixtures.csv), [`results/series7/products/routes.csv`](../../results/series7/products/routes.csv), [`results/series7/products/tools.json`](../../results/series7/products/tools.json), [`results/series7/products/common_router.csv`](../../results/series7/products/common_router.csv), [`results/series7/products/summary.csv`](../../results/series7/products/summary.csv), [`results/series7/products/trials.csv`](../../results/series7/products/trials.csv), [`results/series7/products/fast_summary.csv`](../../results/series7/products/fast_summary.csv), [`results/series7/products/fast_trials.csv`](../../results/series7/products/fast_trials.csv), [`results/series7/products/verification.csv`](../../results/series7/products/verification.csv), [`gui/src/engine/artix7/remap.rs`](../../gui/src/engine/artix7/remap.rs) · `prepare`, [`gui/src/engine/parity.rs`](../../gui/src/engine/parity.rs) · `candidate`, [`gui/src/engine/artix7/remap/arithmetic.rs`](../../gui/src/engine/artix7/remap/arithmetic.rs) · `build`, [`gui/src/engine/artix7/remap/arithmetic/shared.rs`](../../gui/src/engine/artix7/remap/arithmetic/shared.rs) · `pack`, [`gui/src/engine/artix7/remap/arithmetic/enable.rs`](../../gui/src/engine/artix7/remap/arithmetic/enable.rs) · `pack`, [`scripts/compare_series7_enables.py`](../../scripts/compare_series7_enables.py), [`tests/nextpnr/test_series7_enables.py`](../../tests/nextpnr/test_series7_enables.py), [`results/series7/enables/README.md`](../../results/series7/enables/README.md), [`results/series7/enables/trials.csv`](../../results/series7/enables/trials.csv), [`results/series7/enables/summary.csv`](../../results/series7/enables/summary.csv), [`results/series7/enables/stock.csv`](../../results/series7/enables/stock.csv), [`gui/src/engine/artix7/remap/dual.rs`](../../gui/src/engine/artix7/remap/dual.rs) · `pack_fast`, [`gui/src/engine/artix7.rs`](../../gui/src/engine/artix7.rs) · `fast_route`, [`results/series7/enables/fast/README.md`](../../results/series7/enables/fast/README.md), [`results/series7/enables/fast/trials.csv`](../../results/series7/enables/fast/trials.csv), [`results/series7/enables/fast/summary.csv`](../../results/series7/enables/fast/summary.csv), [`results/series7/enables/fast/stock.csv`](../../results/series7/enables/fast/stock.csv), [`scripts/compare_series7_carry.py`](../../scripts/compare_series7_carry.py), [`results/series7/carry/README.md`](../../results/series7/carry/README.md), [`results/series7/carry/trials.csv`](../../results/series7/carry/trials.csv), [`results/series7/carry/summary.csv`](../../results/series7/carry/summary.csv), [`results/series7/carry/area_trials.csv`](../../results/series7/carry/area_trials.csv), [`results/series7/carry/area_summary.csv`](../../results/series7/carry/area_summary.csv), [`scripts/benchmark_series7.py`](../../scripts/benchmark_series7.py), [`tests/nextpnr/check_series7_profiles.py`](../../tests/nextpnr/check_series7_profiles.py), [`results/series7/profiles/README.md`](../../results/series7/profiles/README.md), [`gui/src/engine/objective.rs`](../../gui/src/engine/objective.rs) · `Mapping`, [`gui/src/engine/objective.rs`](../../gui/src/engine/objective.rs) · `prefer_placement`, [`gui/src/engine/objective.rs`](../../gui/src/engine/objective.rs) · `choose`, [`gui/src/engine/routing.rs`](../../gui/src/engine/routing.rs) · `jobs`, [`scripts/compare_series7_batch.py`](../../scripts/compare_series7_batch.py), [`tests/nextpnr/test_series7_batch.py`](../../tests/nextpnr/test_series7_batch.py), [`results/series7/batch/README.md`](../../results/series7/batch/README.md), [`results/series7/batch/summary.csv`](../../results/series7/batch/summary.csv), [`results/series7/batch/trials.csv`](../../results/series7/batch/trials.csv), [`gui/src/engine/artix7/remap/dual.rs`](../../gui/src/engine/artix7/remap/dual.rs) · `pair_luts`, [`gui/src/engine/artix7.rs`](../../gui/src/engine/artix7.rs) · `map_luts`, [`gui/src/core.rs`](../../gui/src/core.rs) · `Objective`, [`gui/src/main.rs`](../../gui/src/main.rs) · `build_options`, [`gui/src/report.rs`](../../gui/src/report.rs) · `verification`, [`gui/src/bin/fpgaflow.rs`](../../gui/src/bin/fpgaflow.rs) · `cmd_build`, [`README.md`](../../README.md)

- Primary · [Build and optimization](build.md)
- Primary · [Build and optimization / Choose an ECP5 objective](build.md#choose-an-ecp5-objective)
- Primary · [Build and optimization / Choose a Gowin objective](build.md#choose-a-gowin-objective)
- Primary · [Build and optimization / Try GW5A output registers without timing](build.md#try-gw5a-output-registers-without-timing)
- Primary · [Build and optimization / Choose an Artix-7 objective](build.md#choose-an-artix-7-objective)
- Primary · [Build and optimization / Compare registered products](build.md#compare-registered-products)
- Related procedure · [Setup and devices / Artix-7 mapping](setup.md#artix-7-mapping)
- Walkthrough · [First build · FIR filter / 4. Configure and build](first-build.md#4-configure-and-build)
- Walkthrough · [First build · FIR filter / 5. Explain the result](first-build.md#5-explain-the-result)
- Related procedure · [Projects and files / Understand design.cfg](projects.md#understand-designcfg)
- Related procedure · [Reports, timing and chip / Compare utilization and history](analysis.md#compare-utilization-and-history)
- Automation · [Command line / Repeat the FIR build](cli.md#repeat-the-fir-build)
- Recovery or definition · [Troubleshooting / Simulation and implementation problems](help.md#simulation-and-implementation-problems)

**Review images** — [editor](images/editor.png), [history](images/history.png), [reports](images/reports.png)

## Cache

**Verify** — Repeat, change frequency, edit RTL and force a fresh build.

**Code and related references** — [`gui/src/engine/reuse.rs`](../../gui/src/engine/reuse.rs) · `covers`, [`gui/src/core.rs`](../../gui/src/core.rs) · `BuildReport`, [`docs/performance.md`](../../docs/performance.md)

- Primary · [Build and optimization](build.md)
- Primary · [Build and optimization / Understand a reused result](build.md#understand-a-reused-result)
- Related procedure · [Reports, timing and chip / Compare utilization and history](analysis.md#compare-utilization-and-history)
- Automation · [Command line / Repeat the FIR build](cli.md#repeat-the-fir-build)
- Recovery or definition · [Troubleshooting / Simulation and implementation problems](help.md#simulation-and-implementation-problems)

**Review images** — [history](images/history.png)

## Reports

**Verify** — Compare Summary and History, resources, selected seed and logs.

**Code and related references** — [`gui/src/report.rs`](../../gui/src/report.rs) · `summary`, [`gui/src/main.rs`](../../gui/src/main.rs) · `report_history`, [`gui/src/workspace.rs`](../../gui/src/workspace.rs) · `record_build`

- Primary · [Reports, timing and chip view](analysis.md)
- Primary · [Reports, timing and chip / Interpret the verdict](analysis.md#interpret-the-verdict)
- Primary · [Reports, timing and chip / Compare utilization and history](analysis.md#compare-utilization-and-history)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Related procedure · [Setup and devices / Artix-7 mapping](setup.md#artix-7-mapping)
- Walkthrough · [First build · FIR filter / 5. Explain the result](first-build.md#5-explain-the-result)
- Related procedure · [Build and optimization / Choose an ECP5 objective](build.md#choose-an-ecp5-objective)
- Related procedure · [Build and optimization / Choose a Gowin objective](build.md#choose-a-gowin-objective)
- Related procedure · [Build and optimization / Try GW5A output registers without timing](build.md#try-gw5a-output-registers-without-timing)
- Related procedure · [Build and optimization / Choose an Artix-7 objective](build.md#choose-an-artix-7-objective)
- Related procedure · [Export and programming / Save a build](delivery.md#save-a-build)
- Automation · [Command line / Interpret build exit codes](cli.md#interpret-build-exit-codes)
- Recovery or definition · [Troubleshooting / Sharing a failure](help.md#sharing-a-failure)

**Review images** — [history](images/history.png), [reports](images/reports.png)

## Verification

**Verify** — Exercise verified, failed and skipped-check builds. Compare Icarus with the native gate evaluator, check registered and combinational outputs, direct startup resets and fallback for mixed resets, replay injected faults and check both timing tables.

**Code and related references** — [`gui/src/core.rs`](../../gui/src/core.rs) · `verdict`, [`gui/src/engine.rs`](../../gui/src/engine.rs) · `classify_formal`, [`gui/src/engine/hard_blocks.rs`](../../gui/src/engine/hard_blocks.rs), [`gui/src/engine/clocked.rs`](../../gui/src/engine/clocked.rs), [`gui/src/engine/clocked/tests.rs`](../../gui/src/engine/clocked/tests.rs), [`gui/src/engine/transition.rs`](../../gui/src/engine/transition.rs), [`scripts/compare_clocked_checks.py`](../../scripts/compare_clocked_checks.py), [`scripts/compare_clocked_objectives.py`](../../scripts/compare_clocked_objectives.py), [`gui/src/engine.rs`](../../gui/src/engine.rs) · `capture_output`, [`results/clocked/objectives/README.md`](../../results/clocked/objectives/README.md), [`results/clocked/objectives/summary.csv`](../../results/clocked/objectives/summary.csv), [`results/clocked/objectives/trials.csv`](../../results/clocked/objectives/trials.csv), [`results/clocked/README.md`](../../results/clocked/README.md), [`results/clocked/trials.csv`](../../results/clocked/trials.csv), [`results/clocked/summary.csv`](../../results/clocked/summary.csv), [`results/clocked/sweep.csv`](../../results/clocked/sweep.csv), [`tests/nextpnr/test_family_benchmarks.py`](../../tests/nextpnr/test_family_benchmarks.py), [`docs/checks.md`](../../docs/checks.md), [`README.md`](../../README.md)

- Primary · [Reports, timing and chip view](analysis.md)
- Primary · [Reports, timing and chip / Interpret the verdict](analysis.md#interpret-the-verdict)
- Overview · [Start here / What a build produces](README.md#what-a-build-produces)
- Walkthrough · [First build · FIR filter / 4. Configure and build](first-build.md#4-configure-and-build)
- Walkthrough · [First build · FIR filter / 5. Explain the result](first-build.md#5-explain-the-result)
- Related procedure · [Projects and files / Write a self-checking test](projects.md#write-a-self-checking-test)
- Related procedure · [Simulation and waveforms / Choose a model](simulation.md#choose-a-model)
- Related procedure · [Simulation and waveforms / Compare source and routed behavior](simulation.md#compare-source-and-routed-behavior)
- Related procedure · [Build and optimization / Follow the stages](build.md#follow-the-stages)
- Related procedure · [Build and optimization / Compare registered products](build.md#compare-registered-products)
- Related procedure · [Build and optimization / Understand a reused result](build.md#understand-a-reused-result)
- Related procedure · [Export and programming / Inspect the image without a board](delivery.md#inspect-the-image-without-a-board)
- Automation · [Command line / Repeat the FIR build](cli.md#repeat-the-fir-build)
- Automation · [Command line / Interpret build exit codes](cli.md#interpret-build-exit-codes)
- Recovery or definition · [Troubleshooting / Simulation and implementation problems](help.md#simulation-and-implementation-problems)
- Recovery or definition · [Troubleshooting / Glossary](help.md#glossary)
- Maintenance · [Updating the guide / Release checks](maintain.md#release-checks)

**Review images** — [editor](images/editor.png), [program](images/program.png), [reports](images/reports.png)

## Timing

**Verify** — Review slack, a timing miss and a design without a clocked path.

**Code and related references** — [`gui/src/analysis.rs`](../../gui/src/analysis.rs) · `AnalysisView`, [`gui/src/main.rs`](../../gui/src/main.rs) · `page_timing`, [`gui/src/core.rs`](../../gui/src/core.rs) · `frequency_caption`

- Primary · [Reports, timing and chip view](analysis.md)
- Primary · [Reports, timing and chip / Interpret the verdict](analysis.md#interpret-the-verdict)
- Primary · [Reports, timing and chip / Trace a timing miss](analysis.md#trace-a-timing-miss)
- Primary · [Reports, timing and chip / Explore the physical layout](analysis.md#explore-the-physical-layout)
- Walkthrough · [First build · FIR filter / 5. Explain the result](first-build.md#5-explain-the-result)
- Walkthrough · [First build · FIR filter / 6. Follow a path and save your work](first-build.md#6-follow-a-path-and-save-your-work)
- Related procedure · [Constraints and IP / Translate a constraint file](design.md#translate-a-constraint-file)
- Related procedure · [Constraints and IP / Generate a PLL](design.md#generate-a-pll)
- Related procedure · [Build and optimization / Set effort and seeds](build.md#set-effort-and-seeds)
- Recovery or definition · [Troubleshooting / Simulation and implementation problems](help.md#simulation-and-implementation-problems)
- Recovery or definition · [Troubleshooting / Glossary](help.md#glossary)

**Review images** — [chip](images/chip.png), [ip](images/ip.png), [reports](images/reports.png), [timing](images/timing.png)

## Chip

**Verify** — Step through matches and follow a path back to source.

**Code and related references** — [`gui/src/chip_planner.rs`](../../gui/src/chip_planner.rs) · `ChipPlanner`, [`gui/src/main.rs`](../../gui/src/main.rs) · `page_chip`, [`gui/src/main.rs`](../../gui/src/main.rs) · `handle_cross_probe`

- Primary · [Reports, timing and chip view](analysis.md)
- Primary · [Reports, timing and chip / Trace a timing miss](analysis.md#trace-a-timing-miss)
- Primary · [Reports, timing and chip / Explore the physical layout](analysis.md#explore-the-physical-layout)
- Walkthrough · [First build · FIR filter / 6. Follow a path and save your work](first-build.md#6-follow-a-path-and-save-your-work)

**Review images** — [chip](images/chip.png), [timing](images/timing.png)

## Export

**Verify** — Read both reports and inspect ZIP and CLI output contents.

**Code and related references** — [`gui/src/workspace.rs`](../../gui/src/workspace.rs) · `export_project_zip_dialog`, [`gui/src/main.rs`](../../gui/src/main.rs) · `export_report`, [`gui/src/bin/fpgaflow.rs`](../../gui/src/bin/fpgaflow.rs) · `export_results`

- Primary · [Export and programming](delivery.md)
- Primary · [Export and programming / Save a build](delivery.md#save-a-build)
- Primary · [Export and programming / Inspect the image without a board](delivery.md#inspect-the-image-without-a-board)
- Walkthrough · [First build · FIR filter / 6. Follow a path and save your work](first-build.md#6-follow-a-path-and-save-your-work)
- Automation · [Command line / Repeat the FIR build](cli.md#repeat-the-fir-build)
- Recovery or definition · [Troubleshooting / Sharing a failure](help.md#sharing-a-failure)

**Review images** — [program](images/program.png)

## Program

**Verify** — Inspect target and checksum. Test restrictions without writing hardware.

**Code and related references** — [`gui/src/workspace.rs`](../../gui/src/workspace.rs) · `tools_for_flow`, [`gui/src/workspace.rs`](../../gui/src/workspace.rs) · `flash_supported`, [`gui/src/main.rs`](../../gui/src/main.rs) · `page_program`, [`gui/src/main.rs`](../../gui/src/main.rs) · `program_confirm_dialog`

- Primary · [Export and programming](delivery.md)
- Primary · [Export and programming / Inspect the image without a board](delivery.md#inspect-the-image-without-a-board)
- Primary · [Export and programming / Hardware workflow and limits](delivery.md#hardware-workflow-and-limits)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Overview · [Start here / What a build produces](README.md#what-a-build-produces)
- Walkthrough · [First build · FIR filter / 6. Follow a path and save your work](first-build.md#6-follow-a-path-and-save-your-work)
- Related procedure · [System builder / Use a real board](system.md#use-a-real-board)
- Recovery or definition · [Troubleshooting / Sharing a failure](help.md#sharing-a-failure)

**Review images** — [program](images/program.png)

## Cli

**Verify** — Run help and the documented commands. Check status and files.

**Code and related references** — [`gui/src/bin/fpgaflow.rs`](../../gui/src/bin/fpgaflow.rs) · `help_text`, [`gui/src/core.rs`](../../gui/src/core.rs) · `exit_code`, [`bin/fpgaflow`](../../bin/fpgaflow), [`docs/getting-started.md`](../../docs/getting-started.md), [`docs/install.md`](../../docs/install.md)

- Primary · [Command line](cli.md)
- Primary · [Command line / Choose the executable](cli.md#choose-the-executable)
- Primary · [Command line / Synthesize for a device](cli.md#synthesize-for-a-device)
- Primary · [Command line / Build with open tools](cli.md#build-with-open-tools)
- Primary · [Command line / Build a bitstream with external tools](cli.md#build-a-bitstream-with-external-tools)
- Primary · [Command line / List boards and create a project](cli.md#list-boards-and-create-a-project)
- Primary · [Command line / Build a block diagram](cli.md#build-a-block-diagram)
- Primary · [Command line / Export IP from the library](cli.md#export-ip-from-the-library)
- Primary · [Command line / Repeat the FIR build](cli.md#repeat-the-fir-build)
- Primary · [Command line / Run a specific simulation](cli.md#run-a-specific-simulation)
- Primary · [Command line / Capture with the live analyzer](cli.md#capture-with-the-live-analyzer)
- Primary · [Command line / Build and load a system](cli.md#build-and-load-a-system)
- Primary · [Command line / Interpret build exit codes](cli.md#interpret-build-exit-codes)
- Overview · [Start here / Find a task](README.md#find-a-task)
- Related procedure · [Setup and devices / Install a release](setup.md#install-a-release)
- Related procedure · [Setup and devices / Install chip data](setup.md#install-chip-data)
- Related procedure · [Setup and devices / Artix-7 with OpenXC7](setup.md#artix-7-with-openxc7)
- Related procedure · [Setup and devices / Spartan-7, Kintex-7 and Zynq-7000](setup.md#spartan-7-kintex-7-and-zynq-7000)
- Related procedure · [Setup and devices / Gowin with OSS CAD Suite](setup.md#gowin-with-oss-cad-suite)
- Related procedure · [Setup and devices / Artix-7 mapping](setup.md#artix-7-mapping)
- Related procedure · [Projects and files / Write a self-checking test](projects.md#write-a-self-checking-test)
- Related procedure · [Constraints and IP / Let a pin float](design.md#let-a-pin-float)
- Related procedure · [Constraints and IP / Translate a constraint file](design.md#translate-a-constraint-file)
- Related procedure · [System builder / Describe a system as text](system.md#describe-a-system-as-text)
- Related procedure · [Build and optimization / Set effort and seeds](build.md#set-effort-and-seeds)
- Related procedure · [Build and optimization / Choose an ECP5 objective](build.md#choose-an-ecp5-objective)
- Related procedure · [Build and optimization / Choose a Gowin objective](build.md#choose-a-gowin-objective)
- Related procedure · [Build and optimization / Try GW5A output registers without timing](build.md#try-gw5a-output-registers-without-timing)
- Related procedure · [Build and optimization / Choose an Artix-7 objective](build.md#choose-an-artix-7-objective)
- Related procedure · [Build and optimization / Compare registered products](build.md#compare-registered-products)
- Related procedure · [Build and optimization / Understand a reused result](build.md#understand-a-reused-result)
- Related procedure · [Export and programming / Save a build](delivery.md#save-a-build)
- Recovery or definition · [Troubleshooting / Sharing a failure](help.md#sharing-a-failure)
- Maintenance · [Updating the guide / Release checks](maintain.md#release-checks)

**Review images** — [databases](images/databases.png)

## Maintenance

**Verify** — Regenerate, run --check and exercise the offline reader.

**Code and related references** — [`docs/guide/tools/build.py`](../../docs/guide/tools/build.py), [`docs/guide/tools/catalog.py`](../../docs/guide/tools/catalog.py), [`docs/guide/tools/capture.py`](../../docs/guide/tools/capture.py), [`docs/guide/tools/capture.rs`](../../docs/guide/tools/capture.rs), [`docs/guide/tools/template.html`](../../docs/guide/tools/template.html)

- Primary · [Maintaining the handbook](maintain.md)
- Primary · [Updating the guide / Find everything affected](maintain.md#find-everything-affected)
- Primary · [Updating the guide / Capture real screens](maintain.md#capture-real-screens)
- Primary · [Updating the guide / Release checks](maintain.md#release-checks)
