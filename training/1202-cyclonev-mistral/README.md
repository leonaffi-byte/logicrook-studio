# Build for Intel Cyclone V (DE10-Nano and DE1-SoC with Mistral)

Build the optional `nextpnr-mistral` router with `build_mistral.py`, follow Cyclone V QSF location-only rules, and build a verified breathing-PWM design for Terasic DE10-Nano and DE1-SoC.

Status: Planned & scripted (ready to record — video not yet published). Target length: 1:55.

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Commands referenced

```powershell
# 1. Build nextpnr-mistral with LogicRook's pin-state export patch (run in MSYS2/C++17 build shell)
python scripts/build_mistral.py --work D:\build\mistral --prefix D:\tools\mistral

# 2. Point Studio and the CLI to the built router (or place it in toolchain/mistral/bin)
$env:FPGAFLOW_MISTRAL = "D:\tools\mistral"
fpgaflow doctor

# 3. Inspect permitted fabric pins for a Cyclone V order code
fpgaflow devices --device 5CSEBA6U23I7 --pins
fpgaflow devices --device 5CSEMA5F31C6 --pins

# 4. Simulate and build
fpgaflow sim cv_pwm
fpgaflow build cv_pwm --seeds 3 -o cv-out
```

## Steps

1. **Build nextpnr-mistral with build_mistral.py**

   LogicRook builds for all 417 production Intel Cyclone V order codes using bundled Yosys (`synth_intel_alm`) and an external build of `nextpnr-mistral`. Run `python scripts/build_mistral.py` with fresh `--work` and `--prefix` folders. Using this script matters: it applies a small patch to `mistral/arch.cc` that exports `FPGAFLOW_PIN_*` attributes on every routed cell input so LogicRook can run post-route simulation and formal checks.

2. **Point LogicRook to Mistral and check fpgaflow doctor**

   Set `FPGAFLOW_MISTRAL` to your install prefix — or place `nextpnr-mistral` in `toolchain/mistral/bin` beside the native tools — then run `fpgaflow doctor`. `doctor` confirms the located `nextpnr-mistral` executable and reminds you that routed checks require exported pin states; during a build, the Cyclone V routed netlist checker (`cyclonev/netlist.rs`) verifies that the `FPGAFLOW_PIN_*` attributes are actually present on every routed cell input.

3. **Open the Terasic DE10-Nano starter and check QSF rules**

   Open `start/cv_pwm`. It targets `5CSEBA6U23I7` (`U23`, 50 MHz) with eight active-high LEDs. Open `cv_pwm.qsf`: on Cyclone V, Mistral fixes every output to 3.3 V LVTTL at 16 mA and ignores I/O standards in the QSF, so LogicRook accepts **only** `set_location_assignment PIN_<pin> -to <port>` lines and refuses any other QSF command. Automatic pin assignment is not permitted — every port bit must have an explicit fabric pin.

4. **Check reserved pins before retargeting**

   Run `fpgaflow devices --device 5CSEMA5F31C6 --pins` to see allowed fabric pins on the Terasic DE1-SoC. LogicRook automatically refuses configuration, JTAG, hard processor (HPS) and transceiver pins before routing. For a custom board using one of the five Terasic preset order codes, add `BOARD=custom` to `design.cfg`.

5. **Retarget from DE10-Nano (8 LEDs) to DE1-SoC (10 LEDs)**

   In `finish/cv_pwm`, change `design.cfg` to `DEVICE=5CSEMA5F31C6` and `PACKAGE=F31`, update `LEDS` from `8` to `10` in `cv_pwm.v` and `tb_cv_pwm.v`, and update `cv_pwm.qsf` to the DE1-SoC 50 MHz clock (`PIN_AF14`) and ten LEDs (`PIN_V16` through `PIN_Y21`). Press **F5** to confirm the breathing-PWM testbench passes.

6. **Build the RBF bitstream and read the software verdict**

   Press **Ctrl+B** (or run `fpgaflow build cv_pwm --seeds 3 -o cv-out`). Mistral emits the `.rbf` image during routing, and LogicRook verifies port locations, runs 2,000 cycles of routed simulation and proves formal equivalence against synthesis. Keep the preview limits in mind: multipliers map to ALM logic (`-nodsp`), PLLs, HPS and transceivers are unsupported, timing omits speed grades, and no image has been loaded onto physical hardware here.
