# Build for an older CPLD

Fit a Verilog design to an XC9572XL and inspect the JEDEC output.

[Watch the video](https://logicrook.dev/videos/1003-older-chips/) (1:10)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start with a small counter and pin file**

   Do you still have a board with an older chip on it? Some of those are supported, too. My example is a small counter, and this file says which signal goes to which pin.

2. **Open the extra bitstream tools**

   These chips aren't in the normal list. You'll find them here, under Synthesis and bitstreams. I tick Open bitstream tools, so I only see the ones that don't need any other software.

3. **Find XC9572XL and open its fitter**

   Then I search for the chip. Select it, and there's a button to build for it. Now it wants to know a few things.

4. **Pick the VQ44 order code and pin file**

   The exact part comes first. It should match what's printed on your chip. Then the file with the pins. You always need that one here, because the pins aren't chosen for you.

5. **Fit the logic and write the JEDEC file**

   The clock is already filled in. Now I press Build bitstream, and it doesn't take long. The result is a file for the programmer. It was also read back and checked, every single fuse.

6. **Understand the Unverified label**

   It still says Unverified, and it means that. This was only checked in software, never on a real chip. The speed is an estimate from the data sheet, too. So be careful with the first test.
