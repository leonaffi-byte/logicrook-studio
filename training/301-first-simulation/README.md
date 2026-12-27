# Run your first simulation

Check a design in simulation without writing a testbench.

[Watch the video](https://logicrook.dev/videos/301-first-simulation/) (1:20)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start with a design and no testbench**

   Here's a four-bit counter. Does it count? You'd like to know that before you build anything. There's no test for it yet, and for a first look you don't need one.

2. **Press F5 to run the simulation**

   Press F5, or click Simulate at the top. The design is compiled, it runs, and the waveform opens.

3. **Automatic clock and reset, 256 cycles**

   Something has to feed the counter, so the program made up its own inputs. There's a 10 nanosecond clock, and a reset that lasts five cycles. It stops after 256 cycles, and it says that it checked nothing.

4. **Zoom in on the first cycles**

   I close the console to get more room. All 256 cycles are squeezed into one screen, so there isn't much to see. Hold Ctrl, point near the start, and roll the wheel.

5. **Follow clock, reset and count**

   Now you can follow it. The x at the start means unknown. Nothing has set the counter yet. While reset is high, it stays at zero. Then reset goes low, and it counts up with every clock.

6. **Click to read values at any time**

   Click anywhere in the waveform, and you get a cursor. This column shows the value of every signal at that point. Click somewhere else, and the values follow.

7. **What Automatic means**

   One more thing. Automatic means it uses your testbench if there is one, and makes up inputs if there isn't. The yellow note says that nobody has checked the result. For that you need a real test, and that's next.
