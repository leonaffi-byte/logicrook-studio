# Try more seeds for a better result

Use Effort and Seeds when a design misses timing by a little.

[Watch the video](https://logicrook.dev/videos/603-effort-seeds/) (1:17)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **One seed missed a tight clock target**

   This design should run at 110 MHz, and it missed by 3. That's annoyingly close. Before you rewrite any code, look down here. The tool tried only one placement.

2. **What a seed is, and how Effort sets it**

   Every placement starts from a random number, the seed. Another seed gives another layout. Effort decides how many it tries, from 4 to 16 for this family. But here, Seeds is fixed at one.

3. **Switch Seeds to Automatic and rebuild**

   So I set it back to Automatic. With normal effort, that's eight tries. Then click Build. The Verilog stays as it is, and a few seconds later we can open Reports.

4. **Read the seed chart in Reports**

   Eight bars, and the line is our 110 MHz. Seven of them are too slow, somewhere between 102 and almost 110. Seed 4 made it, with 113.77 MHz.

5. **Open the table of runs**

   Compare seeds opens the details of every try. Seed 4 is marked as selected. It doesn't matter that others came later, the best valid run is the one you get.

6. **Same Verilog, verified result**

   Back at the top, the verdict is Verified, with almost 4 MHz to spare, and we didn't touch the code. I use Fast while I'm editing, Normal most of the time, and more seeds when it's this close.
