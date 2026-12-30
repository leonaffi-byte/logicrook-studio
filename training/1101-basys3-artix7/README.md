# Build for a Basys 3 (Artix-7 with OpenXC7)

Install the optional OpenXC7 toolchain, write valid Artix-7 XDC constraints with `PACKAGE_PIN`, `IOSTANDARD` and electrical properties, check UG471 bank voltage rules and build a verified Basys 3 bitstream.

Status: Planned & scripted (ready to record — video not yet published). Target length: 1:55.

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Commands referenced

```powershell
# 1. Install the pinned OpenXC7 distribution beside the native toolchain
python scripts/install_openxc7.py

# 2. Confirm OpenXC7 and inspect Artix-7 parts and CPG236 bank pins
fpgaflow doctor
fpgaflow devices --family Artix
fpgaflow devices --device XC7A35T --pins CPG236

# 3. Simulate and build the Basys 3 counter
fpgaflow sim basys3_counter
fpgaflow build basys3_counter --seeds 1 --objective fast-build -o basys3-out
```

## Steps

1. **Install OpenXC7 beside the native toolchain**

   Building for Xilinx Artix-7 uses the optional OpenXC7 distribution for routing and bitstream packing while keeping LogicRook's own Yosys synthesis and verification checks. Run `python scripts/install_openxc7.py` from the checkout — it verifies the archive's SHA-256 digest before extracting. Then run `fpgaflow doctor` to confirm OpenXC7 reports OK.

2. **Inspect the Basys 3 starter project and pins.xdc**

   Open `start/basys3_counter`. The project targets `XC7A35T` in package `CPG236`, speed grade `1`, at `100` MHz. Open `pins.xdc`: on Xilinx 7-series, each pin uses `PACKAGE_PIN` and `IOSTANDARD` inside `set_property -dict`, plus one primary `create_clock -period 10 [get_ports clk]`. The project frequency in `design.cfg` and the XDC clock period must agree.

3. **Check UG471 bank voltage rules before expanding the pins**

   Run `fpgaflow devices --device XC7A35T --pins CPG236` or hover over the part in **Target device**. All eight lower Basys 3 LEDs — `U16`, `E19`, `U19`, `V19`, `W18`, `U15`, `U14`, `V14` — sit in **Bank 14**, while the 100 MHz oscillator `W5` sits in **Bank 34**. Following AMD UG471, every output in one bank shares a single supply voltage. If you mistakenly assign `LVCMOS18` to one LED in Bank 14 while another uses `LVCMOS33`, LogicRook stops before routing and names both conflicting ports.

4. **Expand to eight LEDs and add DRIVE and SLEW properties**

   Update `LEDS` from 4 to 8 in `counter.v` and `tb_counter.v`, then add `led[4]` through `led[7]` in `pins.xdc` using `W18`, `U15`, `U14` and `V14` with `IOSTANDARD LVCMOS33`. On high-range 7-series outputs you can also set `DRIVE` and `SLEW` in the same `-dict`, such as `DRIVE 4 SLEW SLOW`, to limit output edge current on the LED pins.

5. **Run the testbench, then build with Fast build**

   Press **F5** to verify all 256 counter values in simulation. Next, switch **Objective** to **Fast build** (`OBJECTIVE=fast-build` in `design.cfg`) and press **Ctrl+B**. LogicRook synthesizes, places and routes with OpenXC7, writes `design.fasm` and `design.bit`, decodes the bitstream back with the independent OpenXC7 decoder, and runs post-route simulation and formal equivalence checks.

6. **Read physical LUT sites and pack.log**

   Open **Reports**. Notice LogicRook reports physical **LUT sites** — two compatible outputs can share one physical 6-input LUT — alongside the logical count in the notes. Open `pack.log` in the build folder to confirm the device IDCODE and decoded frame readback matched. Remember that Artix-7 timing is a router estimate and no physical board was tested here, so review your constraints against the board schematic before programming.
