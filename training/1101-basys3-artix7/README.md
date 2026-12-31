# Build for a Basys 3 (Artix-7)

Check OpenXC7, write Artix-7 XDC pins and build for Basys 3.

[Watch the video](https://logicrook.dev/videos/1101-basys3-artix7/) (1:47)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Check OpenXC7 in Toolchain details**

   Artix-7 needs an optional free kit called OpenXC7. Open Toolchain details to check it. It's ready, added with install_openxc7.py.

2. **Check chip, clock and pins.xdc**

   Now I open the Basys 3 project. The bar shows XC7A35T, CPG236 and 100 MHz. In pins.xdc, each pin sets PACKAGE_PIN and IOSTANDARD, and create_clock sets 10 ns.

3. **Check pin banks and voltage rules**

   Check pin banks before adding LEDs. The LEDs sit in Bank 14. The clock W5 sits in Bank 34. Each bank shares one supply voltage.

4. **Expand to 8 LEDs with drive and slew**

   Now I expand to eight LEDs. LEDS becomes eight in counter.v and its testbench. Four more Bank 14 pins join pins.xdc, with DRIVE 4 and SLEW SLOW to limit edge current.

5. **Verify all 256 values in simulation**

   Check the eight-bit counter first. Click Simulate to run the testbench. It passes after checking all 256 values.

6. **Switch to Fast build and build**

   Now back in the editor, I switch Objective to Fast build and pick one seed. Click Build to synthesize, route with OpenXC7, pack the bitstream and verify the routed netlist. Six stages, all green and verified.

7. **Read the verdict and physical LUTs**

   Close the console and open Reports. It's Verified at 339 MHz, using 28 physical LUT sites. Two outputs can share one LUT6, so 52 logical entries fit in 28 sites.

8. **Check readback and software-only limits**

   On the right is design.bit, 2.1 MB. Frame readback matched, though timing is a router estimate and no hardware was tested. Check your pins against the schematic first.
