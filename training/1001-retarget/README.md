# Move a design to another chip

Retarget portable Verilog from iCE40 to ECP5 and compare results.

[Watch the video](https://logicrook.dev/videos/1001-retarget/) (1:15)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start with portable Verilog on iCE40**

   Sometimes a design has to move to another chip. This one calculates a checksum. It's plain Verilog, and nothing in it is made for one special chip. On the iCE40 it can run at 378 MHz and takes 26 cells.

2. **Pick the new ECP5 chip and package**

   First I click the chip name, up here in the bar. This is the new one, an ECP5. The package has to match the one on your board.

3. **Compare the old PCF and new LPF pins**

   The pins need more care. In the old file they're plain numbers. The clock is on 21, for example. The new chip has names like A2, and it wants a different kind of file. So I've written a second one.

4. **Build the same Verilog for ECP5**

   The program takes the pin file that fits the chip. So I only press Build and wait a few seconds for all six stages. Verified again, now at 471 MHz.

5. **Open Reports History to compare chips**

   How do the two compare? For that I open the reports. This page shows the last build, and all of them are under History.

6. **Compare speed and size across families**

   Every build gets a line here. The ECP5 is faster, but it takes 32 LUTs instead of 26. Both builds are verified, and I didn't change a single line of Verilog.
