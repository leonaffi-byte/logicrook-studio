# Let a pin float

Drive 1'bz on a shared line and verify tri-state in sim and build.

[Watch the video](https://logicrook.dev/videos/509-floating-pin/) (1:04)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Why a shared pin needs high impedance**

   When two chips share a wire, only one of them may talk at a time. The other one has to let go. This part decides whether it's our turn. And if it isn't, the pin gets a z. We let go of the wire.

2. **Simulate to see the floating state**

   I press F5 to simulate. See the line in the middle? It's not high, and it's not low. The pin is floating.

3. **Read z, 1 and 0 on the waveform**

   If I click there, the value column says z. Over here, enable is on. The pin goes high, then low, and then it lets go again.

4. **Build the design for the chip**

   That's the simulation. A real chip needs a special output for this, so let's see if we get one. I press Build.

5. **Check how the report verifies the pin**

   And now the report. The routed design was compared with the code. The pin was floating about half of the time, in both of them. The formal check looked at it, too, the value and whether the pin is driven.

6. **Verified with the tri-state output intact**

   So it's verified, with a pin that can really let go. One piece of advice. Use the z only at the pin itself, not somewhere deep in your design.
