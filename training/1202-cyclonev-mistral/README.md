# Build for Intel Cyclone V

Set up Mistral, check QSF pin rules and build a verified image.

[Watch the video](https://logicrook.dev/videos/1202-cyclonev-mistral/) (1:55)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Check the patched Cyclone V router**

   Cyclone V builds use an optional router built with build_mistral.py. Open Toolchain details to check it. That script patches nextpnr-mistral to export pin states for routed verification.

2. **Check DE10-Nano and location-only QSF**

   Open the breathing PWM starter. It targets a DE10-Nano at 50 MHz with eight LEDs. Mistral fixes outputs to 3.3 V LVTTL, so QSF files accept location lines only. Every port needs an explicit fabric pin.

3. **Review reserved pins in Pin planner**

   Open Constraints to inspect the package layout. Automatic pin assignment is off for Cyclone V. Configuration, JTAG, HPS and transceiver pins are refused before routing, leaving fabric pins only.

4. **Retarget from DE10-Nano to DE1-SoC**

   Now retarget from DE10-Nano to the ten-LED DE1-SoC. Switch design.cfg to 5CSEMA5F31C6, package F31, and set LEDS to 10. Update the QSF to clock AF14 and LEDs V16 through Y21.

5. **Simulate the DE1-SoC PWM testbench**

   Run the updated testbench before building. Press F5 to simulate the ten-LED PWM design. Duty rises cleanly from 6 to 255 of 256 cycles with all ten LEDs matching.

6. **Build the RBF image with one seed**

   Back in Editor, open Build settings and set Seeds to one. Start the Cyclone V build and open Reports. It returns Verified after 2000-cycle simulation and formal checks, at 204 MHz versus 50 MHz.

7. **Check ALM usage, RBF output and limits**

   It uses 78 combinational cells and 36 flip-flops. Mistral writes the 6.7 MB design.rbf image. Multipliers use logic, and PLLs, HPS, transceivers and speed grades aren't modeled. Checks run in software only.
