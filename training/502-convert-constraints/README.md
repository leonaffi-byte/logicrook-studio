# Reuse a pin file from another tool

Translate XDC, PCF or LPF constraints and check dropped lines.

[Watch the video](https://logicrook.dev/videos/502-convert-constraints/) (1:07)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Load an existing constraint file**

   Say you're moving a design from another board, and all you have is its old pin file. Load it here. The format is recognized, it's an XDC file.

2. **Pick the target format and convert**

   Our new chip is an iCE40, and that family uses a different format. Choose PCF, and click Convert.

3. **Check pins and the converted clock**

   The lines look different now, but they say the same. Seven ports with their pins. And the clock. A period of 10 nanoseconds has become 100 MHz.

4. **Read the note on omitted settings**

   Don't skip the small print. Seven pins and one clock were translated. Drive strength, slew rate and pull resistors were not, because this format has no place for them.

5. **LPF keeps I/O standards too**

   For an ECP5, choose LPF instead and convert again. That format can store the voltage standard, so this time it's included.

6. **Copy the output and remap the pins**

   Back to PCF. Copy the result into a pin file of your own. One job is left for you. The old pins, like W5, don't exist on the new chip. The Pin planner shows which ones you still have to choose.
