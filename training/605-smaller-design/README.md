# Make a design smaller

Use the Minimum area objective to cut logic cell usage.

[Watch the video](https://logicrook.dev/videos/605-smaller-design/) (1:12)

## Files

You begin in the program itself. [finish](finish/) shows the project at the end.

## Steps

1. **Start from the Performance baseline**

   This filter runs on an ECP5. It takes 548 lookup tables and reaches almost 136 MHz. We only need 40. That's speed we can trade for space.

2. **Switch Objective to Minimum area**

   In Build settings there's a menu called Objective. Right now it says Performance. Minimum area tells the tool to look for the smallest version that still meets the clock.

3. **Rebuild with Minimum area**

   Now build again. It prepares four versions of the logic and tries the smallest one first. If that one is fast enough and passes the checks, it's done. Then we go to Reports.

4. **Read the new cell count**

   We're at 492 now, that's 56 fewer. The speed went down by 2 MHz, which nobody will miss at this clock. And the build is still Verified.

5. **Check the mapping comparison table**

   Under Verification, you can see all four versions, from 492 up to 548. The first one was small enough and fast enough, so the others were skipped.

6. **Compare both builds in History**

   History puts both builds one above the other. Ten percent less logic, for one change in a menu. Multipliers and memory blocks are counted separately, and this setting won't shrink those.
