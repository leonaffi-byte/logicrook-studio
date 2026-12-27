# Pick the chip and the package

Switch target device, package, speed grade and clock frequency.

[Watch the video](https://logicrook.dev/videos/106-choose-chip/) (1:06)

## Files

You begin in the program itself. [finish](finish/) shows the project at the end.

## Steps

1. **Open Target device from the top bar**

   Sometimes a design has to move to another chip. Click the chip in the top bar, and you get a list of everything that's supported.

2. **Search by an exact printed part number**

   If you have a datasheet, or the part itself in front of you, type the full part number. That one number gives you the chip, the package and the speed grade.

3. **Click Change to pick another package**

   You can also choose by hand. Click Change. Under Package are all the cases this chip comes in.

4. **Choose the speed grade and check status**

   We keep the package. The speed grade hides in the order code. It's the digit before BG, and I'll take a 7. Software checked means that builds for this chip went through the checks, on a computer and not on a board.

5. **Apply the new target with Use device**

   That's the one, so click Use device. The top bar shows the new chip. One warning, though. A new package has other pins, so look at your pin file again.

6. **Set the target clock frequency in the top bar**

   The clock is right next to it. Click on 40 MHz, type 50, and press Enter. Both changes are now in design.cfg, and the next build will use them.
