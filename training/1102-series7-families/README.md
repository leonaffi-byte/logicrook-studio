# Spartan-7, Zynq-7000 PL and Kintex-7

Inspect 7-series package pins and banks offline with `fpgaflow devices --pins`, retarget portable Verilog from an Arty S7-50 to a PYNQ-Z2 without touching HDL, and check Kintex-7 high-performance bank limits.

Status: Planned & scripted (ready to record — video not yet published). Target length: 1:50.

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Commands referenced

```powershell
# Inspect supported 7-series families and offline package pin/bank tables
fpgaflow devices --family Spartan-7 --long
fpgaflow devices --device XC7S50 --pins CSGA324
fpgaflow devices --device XC7Z020 --pins CLG400
fpgaflow devices --device XC7K325T --pins FFG900

# Build the starter Arty S7-50 project or the retargeted PYNQ-Z2 project
fpgaflow build s7_led_demo --seeds 1 -o s7-out

# Optional: trial build for Kintex-7 (do not load trial-pin images onto hardware)
fpgaflow build s7_led_demo/led_chaser.v --device xc7k325tffg900-2 --top led_chaser --freq 100 --auto-pins --seeds 1 -o trial-kintex
```

## Steps

1. **One OpenXC7 installation covers four Xilinx 7-series families**

   Once OpenXC7 is installed from Lesson 1101, **Target device** unlocks Artix-7, Spartan-7, Zynq-7000 PL and Kintex-7. Run `fpgaflow devices --family Spartan-7 --long` to check which parts work with the stock kit and which smaller or extended parts — like `XC7S6`, `XC7S15` or full I/O on `XC7S75`/`XC7S100` — need the LogicRook router and `scripts/build_series7_databases.py`.

2. **Start with a portable 4-LED chaser on Digilent Arty S7-50**

   Open `start/s7_led_demo`. It targets `XC7S50` in `CSGA324` at 12 MHz. In `pins_artys7.xdc`, the 12 MHz clock is on `F14` (period 83.333 ns) and the four LEDs are on `E18`, `F13`, `E13` and `H15`, all `LVCMOS33` in Bank 15. Press **F5** to confirm the self-checking testbench passes.

3. **Look up PYNQ-Z2 and KC705 pins offline with fpgaflow devices --pins**

   Before moving the design to a TUL PYNQ-Z2 (`XC7Z020`, `CLG400`), run `fpgaflow devices --device XC7Z020 --pins CLG400` to inspect every user I/O pin and bank offline — or click **Copy pin list** in **Target device**. Clock `H16` and `led[2..3]` (`N16`, `M14`) sit in Bank 35, while `led[0..1]` (`R14`, `P14`) sit in Bank 34.

4. **Retarget design.cfg and XDC to Zynq-7000 PL (PYNQ-Z2)**

   Switch `design.cfg` to `FAMILY=zynq7`, `DEVICE=XC7Z020`, `PACKAGE=CLG400` and `FREQ=125`. Replace the Arty S7 pin file with `pins_pynqz2.xdc`, mapping `clk` to `H16` with `create_clock -period 8.000 [get_ports clk]` and `led[0..3]` to `R14`, `P14`, `N16` and `M14` (`LVCMOS33`). Notice `led_chaser.v` doesn't change by a single line.

5. **Understand what Zynq-7000 PL builds cover**

   Build `finish/s7_led_demo` and check `flow.json` for `XC7Z020`, `CLG400`, timing, simulation and formal status. Keep in mind that Zynq-7000 builds in LogicRook target the **programmable logic (PL) only** — configuring or booting the ARM processing system, MIO and DDR needs a separate PS workflow.

6. **Check Kintex-7 high-performance bank limits**

   Run `fpgaflow devices --device XC7K325T --pins FFG900` to inspect a Kintex-7 part such as the AMD KC705. Kintex-7 mixes 1.8 V high-performance (HP) banks with 3.3 V high-range (HR) banks — for example, KC705 puts its differential 200 MHz `LVDS` clock (`AD12`/`AD11`) and `led[0..3]` (`LVCMOS15`) in HP Bank 33, and `led[4..7]` (`LVCMOS25`) in HR banks 13, 17 and 18. LogicRook rejects standards above 1.8 V on HP banks automatically. Never program trial `--auto-pins` images onto hardware.
