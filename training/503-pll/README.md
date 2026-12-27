# Make a new clock with a PLL

Pick a target frequency, check the error and wire up locked.

[Watch the video](https://logicrook.dev/videos/503-pll/) (1:15)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Set the input and target frequencies**

   Your board has one clock, but the design often needs another. That's what a PLL is for. Let's ask for 50 MHz from an input of 12.

2. **Read the real frequency and error**

   There's a catch. It multiplies and divides by whole numbers. From 12 MHz, the closest it gets is 48. That's four percent off. You get a warning here, so you don't find out later.

3. **Match the board clock for zero error**

   But our board has a 25 MHz clock. With that as the input, the numbers change. Now it's exactly 50 MHz, with no error.

4. **Add a reset port and read the preview**

   I also want a reset for it. Below you see the module that comes out. Clock in, reset, clock out, and a signal called locked. We'll need that last one.

5. **Add the generated module to the project**

   Add to project saves it as a file. Inside is the chip's own PLL, with all the numbers filled in.

6. **Connect it and hold reset until locked**

   A file alone does nothing, so here it's connected. The 25 MHz clock goes in, and the 50 MHz clock comes out. This line keeps the design in reset until the PLL is locked. Before that, the clock isn't stable.

7. **Check the wired design with F7**

   F7 checks both files. No errors, so the new clock is ready for a build.
