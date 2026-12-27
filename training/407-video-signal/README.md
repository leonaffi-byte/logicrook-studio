# See a video signal as a picture

Stream a 64 by 48 pixel pattern to the virtual board video panel.

[Watch the video](https://logicrook.dev/videos/407-video-signal/) (1:08)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Connect the three video signals**

   You can even see a picture on the virtual board, if your design makes one. The Video button adds the three signals it needs. I add the reset as well, so everything starts at zero.

2. **How valid, start of frame and RGB work**

   Three signals, that's all. The first one says that there's a pixel now. The second one marks the first pixel of every picture. And the third one is the color, eight bits for each pixel.

3. **Set the clock speed and run**

   The picture is small, 64 by 48 pixels, but that's still three thousand clocks. So I choose the highest speed, a hundred thousand clocks per second. Then I press Run, and it takes a moment to compile.

4. **Watch the 64 by 48 picture live**

   And there it is. Moving color bars, and a red square that bounces off the edges. The LEDs count the pictures.

5. **Pause and change the pattern in Verilog**

   Let's change something. This number picks the background. Zero means bars. I make it a one.

6. **Run again and see the new pattern**

   Back up, and I run it again. Now we get a checkerboard. It's only a simulation, not a real monitor. But mistakes in a picture are a lot easier to see here than in a waveform.
