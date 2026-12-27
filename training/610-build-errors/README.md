# When a build stops

Find which stage stopped, read the error, fix it and rebuild.

[Watch the video](https://logicrook.dev/videos/610-build-errors/) (1:07)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Build a design with a missing pin**

   Sooner or later, a build stops. Let's cause that on purpose. I've added a new output called pulse, and forgot something. Now I press Build, and we'll see how it ends.

2. **Check which stage stopped in Results**

   Red. First, see how far it got. Synthesis is green, so the code itself is fine. It stopped at place and route, and nothing after that was started.

3. **Read the first error in Output**

   The reason is down here, in the output. It made several attempts, and they all failed the same way. And this is why. The output called pulse has no pin.

4. **Open the pin file and fix line 6**

   So I open the pin file. And there it is, on line 6, but switched off by the hash in front. I take that away, and pulse gets pin 96.

5. **Rebuild to save and verify**

   Build again. That also saves the file. Now it runs right to the end, and it's verified.

6. **Confirm all six pins are placed**

   All six signals have a pin now. So that's my routine. Which stage stopped, then the first error. The later ones often come from the first.
