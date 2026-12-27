# Put your own design on the board

Map custom Verilog port names to Generic FPGA and edit live.

[Watch the video](https://logicrook.dev/videos/403-own-design-board/) (1:07)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Load your Verilog and check its port names**

   Now your own code on the virtual board. I've loaded a file, and its module was found. But the ports have other names than the board. The clock is called sys_clk, and the LEDs are called lights.

2. **Map each panel signal to your port name**

   So we write down what belongs together. First the name on the board, then the name in your code, for the clock, the reset, the switches and the LEDs. The reset comes by itself, for one clock at the start.

3. **Run the design and watch the chasing light**

   Press Run, and the code is compiled and started. One light moves along the row. That's our design at work.

4. **Flip switches S0 and S1 to steer it**

   The switches are connected as well. Switch zero makes it faster. Now it moves with every clock. Switch one sends it the other way.

5. **Edit the code right inside the panel**

   Want to change something? You don't have to leave this window. I pause it, and here's the starting pattern, with a single one in it. I'll add another one. After an edit, the simulation resets by itself.

6. **Run again to see the updated pattern**

   I press Run again, so it compiles the new code. Now two lights are moving. If you like the result, Save copy keeps it.
