# What design.cfg does

Edit the file that sets your top module, sources, clock and chip.

[Watch the video](https://logicrook.dev/videos/206-design-cfg/) (1:15)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Open design.cfg from the Files pane**

   Every project has one small text file that says how to build it. It's called design.cfg, and it sits here with your other files. There's one setting per line, so any text editor can read it.

2. **TOP and SRCS choose what gets built**

   TOP is the name of the top module. Write it exactly as in the code, because capital letters count. SRCS lists the design files, with a space in between. The testbench doesn't belong here.

3. **CLK, FREQ, DEVICE and PACKAGE**

   CLK is the clock input, and FREQ is the speed you want, in megahertz. The three lines below name the chip family, the chip and its package.

4. **Change FREQ and see the top bar update**

   I change FREQ from twelve to twenty-four and press Ctrl+S. Do save before you use the buttons in the top bar, because they write to this same file. And there it is at the top, twenty-four megahertz.

5. **Add a second source file to SRCS**

   Our top module uses prescaler, which lives in a file of its own. So prescaler.v goes into the list too, inside the quotes, and I save. Forget this, and the build complains that a module is missing.

6. **Build to confirm the updated config**

   Ctrl+B starts a trial build with both files. The timing check now uses twenty-four megahertz, and the design passes. If you keep your code under version control, this file belongs there too.
