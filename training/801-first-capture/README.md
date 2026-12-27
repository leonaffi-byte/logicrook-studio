# Capture signals from a running design

Probe internal signals on the virtual board without editing code.

[Watch the video](https://logicrook.dev/videos/801-first-capture/) (1:17)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start with a normal Verilog design**

   Sometimes you'd like to look inside a design while it runs. These registers here, for example, never leave the chip. The usual trick is to wire them to pins. The analyzer saves you that work.

2. **Pick the internal signals to watch**

   It has already found the signals in the code. I tick the three I want, pulse, count and burst. Together they take 10 of the 32 bits we have.

3. **Set a trigger and choose the board**

   When should it record? At the moment pulse goes high, so I choose Rising edge. Then the board. I take the HX8K, and the clock is filled in for me.

4. **Connect to the virtual board**

   We'll do this on the virtual board. Connect takes a copy of the design, adds the recorder and starts it. When it's green, we can begin.

5. **Arm the analyzer to capture**

   Arm means get ready and wait for the trigger. That doesn't take long here. And we have a recording, a bit more than a thousand clocks.

6. **Inspect the trigger point**

   The trigger is at sample 256, so we also see what came before it. I click it and zoom in. Pulse goes high at count 40, and burst follows one clock later.

7. **Your Verilog files stay untouched**

   And what about the code? Back to the editor. Nothing has changed. The recorder was only in the copy.
