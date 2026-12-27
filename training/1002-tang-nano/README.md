# Build for a Tang Nano 9K

Use OSS CAD Suite to create and build a Gowin project.

[Watch the video](https://logicrook.dev/videos/1002-tang-nano/) (1:15)

## Files

You begin in the program itself. [finish](finish/) shows the project at the end.

## Steps

1. **Gowin needs a separate free tool package**

   The Tang Nano 9K has a Gowin chip, and that takes a few extra tools. Under Toolchain details I can see if they're there. Mine are. They come with a free package called OSS CAD Suite.

2. **Create a Tang Nano 9K project**

   Now a new project. I give it a name and type the name of the board. There it is. A small counter is enough for a start, so I click Create project.

3. **Check the chip, clock, and CST pin file**

   The chip and the 27 MHz clock came with the board. So did the pins. On Gowin this file ends in CST, and it also sets the voltage level for each pin.

4. **Build and pack the bitstream with Apicula**

   Then I press Build, like for any other chip. The first build takes a moment. Six stages, all green.

5. **Check the verdict and timing in Reports**

   And the report? It's verified. 193 MHz would be possible, and the board runs at 27, so there's a lot of room. The simulation and the formal check have both passed.

6. **Find the packed design.fs file**

   This is the file for the board, design.fs. But read this line, too. It was only checked in software, not on a real board. So test it carefully the first time.
