# Draw a design as blocks

Place blocks, wire buses and check rules before exporting.

[Watch the video](https://logicrook.dev/videos/506-block-diagram/) (1:02)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start with the three-block diagram**

   You don't have to write everything as text. On this page, you build a design from blocks. It starts with three of them: a divider, a counter and a display decoder. Clock and reset are connected for you.

2. **Adjust the clock divider on b1**

   Click a block to change it. This one ticks once every 25 million clocks. For a simulation that's far too slow, so I set it to 4.

3. **Add a Hex ASCII block from the catalog**

   Now a new block. I'd like to have the counter as a character, too. So I search for hex ascii, and add it. Here it is, b4.

4. **Wire a bus slice and a constant**

   It isn't connected yet. Nibble gets its value from the counter, starting at bit 4, so that's the upper half. Lowercase gets a fixed zero.

5. **Live checks reject a feedback cycle**

   What if you connect something that can't work? I send the display output back to the counter. That's refused, because loops aren't supported. The old connection stays as it was.

6. **Review the wired diagram and live Verilog**

   All four blocks are connected. And below is the same design as Verilog. It has kept up with every change.
