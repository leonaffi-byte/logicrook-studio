# See your design on the chip

Explore placed logic, pins, density and critical paths on the die.

[Watch the video](https://logicrook.dev/videos/608-chip-view/) (1:09)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Where your placed logic sits**

   This is the chip, seen from above. Every small square is a tile, and the colored ones are in use. That's our filter. On the right, you can see how much of everything it takes.

2. **Check density and the critical path**

   There are two ways to color it. Density shows where it gets crowded. The warmer the color, the fuller the tile. And this line is the slowest path. It limits the speed of the whole design.

3. **Hide nets and zoom into tiles**

   All those thin lines are connections. I go back to Resources and switch them off. With Coordinates, each tile shows its position. Hold Control and turn the wheel to zoom in.

4. **Check I/O pins along the edge**

   Fit brings back the whole chip. The yellow tiles at the edge are the pins. They're also in a list. I click A2, where the clock comes in, and its tile gets marked.

5. **Search for a cell or net by name**

   You can also search for a name from your code. I type acc0, one of the big sums. More than 800 hits, and they all light up on the chip.

6. **Inspect a match and jump to code**

   Enter takes me to the first one. I see where it sits, and how many places it feeds. And Show in code opens the line it came from.
