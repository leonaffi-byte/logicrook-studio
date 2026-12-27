# Run a design on a virtual board

Try switches, buttons, LEDs and digits without hardware.

[Watch the video](https://logicrook.dev/videos/401-first-board/) (1:16)

## Files

This lesson needs no files.

## Steps

1. **Open Virtual FPGA from the start page**

   No board on your desk? You can still try one. Click Virtual FPGA on the Start page. It doesn't need a cable, or even a build.

2. **Pick a board and check the simulator line**

   It starts with a simple board. I'll take the Basys 3 instead, which has sixteen switches, sixteen LEDs and a small display. This line is important. What you see is a simulation of the code, not a real board.

3. **Step one clock cycle at a time**

   Step moves the clock by one. The demo is a counter, so I click it three times. Two LEDs show a binary three, and the display agrees.

4. **Flip switches while paused or running**

   Every switch flips the LED above it. I move switch 15, and its LED lights up, even though the clock isn't running. With a second switch, the value down here changes as well.

5. **Clear the switches and press Run**

   Clear switches puts them all back. Now press Run. The LEDs count in binary, at ten clocks per second, so you can follow it with your eyes.

6. **Use board buttons to hold or clear**

   The buttons work, too. While I hold U, the counter stops. When I let go, it carries on. And C sets it back to zero.

7. **Pause to inspect the state**

   Pause stops the clock, and everything stays as it is. Reset would start from the beginning. And further down is the code of this demo. You can change it right here.
