# Measure time in a waveform

Find out how often a signal really fires.

[Watch the video](https://logicrook.dev/videos/305-measure-time/) (1:07)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **The question: how often does "pulse" fire?**

   This design raises a short pulse now and then. I want to know exactly how often. You could count grid lines, but that's a good way to get it wrong.

2. **Click near an edge to place cursor A**

   So click the pulse row, close to one of the edges. Cursor A lands on the edge itself, even when your aim is a little off.

3. **Step from edge to edge**

   These two arrows take the cursor to the previous or the next change of that signal. The first press stops at the falling edge. The second one brings us to the next pulse.

4. **Right-click to place cursor B**

   Now right-click the pulse we came from. That drops a second cursor, and the time between the two is shaded.

5. **Read the distance and the frequency**

   The answer is up here in the corner. The gap is one microsecond, so the pulse repeats at one megahertz. With a 100 MHz clock, that's once every hundred cycles.

6. **Ctrl + wheel: zoom in on an edge**

   Want to look closer? Hold Ctrl and roll the wheel over the cursor. Now each clock cycle is visible, and the pulse turns out to be exactly one cycle wide.

7. **Fit the whole run, remove cursor B**

   This button brings the whole run back into view. The cross in the corner removes cursor B, and you're ready for the next measurement.
