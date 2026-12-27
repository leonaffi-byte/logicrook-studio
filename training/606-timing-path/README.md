# Read a timing path

Find the slowest path, read cell and wire delays and jump to code.

[Watch the video](https://logicrook.dev/videos/606-timing-path/) (1:29)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Read the top timing summary**

   This design stops at 113 MHz. The Timing page shows what holds it back. We asked for 100 MHz, so each clock has 10 nanoseconds, and 1.21 are left over. The slowest path takes the other 8.79.

2. **Find where the worst path starts**

   Further down is that path, step by step. It runs from one register to another. This one starts at ra. Clock to Q is the time the register needs to show its new value, 0.54 nanoseconds.

3. **Separate wire delay from cell delay**

   From there it's wire, cell, wire, cell. Routing is the wire. This first one costs 1.27 nanoseconds. Logic is a lookup table, only 0.45. The column called Total adds it all up.

4. **Follow the path to the end register**

   Scroll down to the end. Here's a long wire, 1.49 nanoseconds in one hop. Setup is the last line, at register acc. The total is 8.66. That's a second estimate, so it's a little off the one at the top.

5. **Jump straight to the source line**

   These names are hard to read, so use the Source column. It says mac8.v, line 8. Or click the code icon in the first row, and the editor opens at that register.

6. **Connect the path back to your Verilog**

   Here's ra, and line 18 is where the time goes, a multiplication and an addition in one clock. Now you know where to help. A register in the middle would cut that path in two.
