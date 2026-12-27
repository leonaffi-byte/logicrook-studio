# Read buses as numbers, text or curves

Display multi-bit signals in the format that makes sense.

[Watch the video](https://logicrook.dev/videos/306-read-buses/) (1:19)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Every bus starts in hexadecimal**

   This design has a few eight-bit buses, and all of them are shown in hex. That's short, but what does 53 or 97 tell you? Not much.

2. **Switch the whole view to decimal or binary**

   These buttons change all of them together. Dec shows plain numbers. Bin shows every bit. I go back to hex, because each signal can also have its own format.

3. **Show one bus as ASCII text**

   Take the first one, tag. Right-click it, and choose ASCII. It spells S, I, N, E. The other signals stay in hex.

4. **Read a signed bus as negative numbers**

   The next one, sine, can be negative, and hex hides that. Right-click it, and choose Signed. What looked like 97 is really minus 105.

5. **Draw a bus as an analog curve**

   Still, a row of numbers doesn't look like a sine. Right-click it again, and turn on Analog plot. There's the curve, from minus 120 to 120.

6. **Pick a custom colour for a trace**

   With more than one curve, colours help. Right-click the sine and pick one of these. I'll take amber. Now the ramp gets a curve too, in purple, and you can tell them apart.

7. **Every format side by side**

   It's the same data as before, but now you can read it. There's a word, a sine and a ramp. The values at the cursor use the same formats.
