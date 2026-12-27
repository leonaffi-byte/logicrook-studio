# Record the board as a waveform

Capture virtual board actions to a VCD and trace every clock edge.

[Watch the video](https://logicrook.dev/videos/408-record-board/) (1:04)

## Files

This lesson needs no files.

## Steps

1. **Enable Record waveform before stepping**

   LEDs only tell you how things ended. But this board is a simulation, so it can write down every signal on the way. For that, I tick Record waveform before the first clock.

2. **Step the counter and press button B0**

   Now I give it something to record. Five single clocks, and the LEDs show a five. That's four plus one, if you read the lights. Button B0 sets the counter back to zero. Then four more clocks.

3. **Save the VCD and open the waveform**

   This button saves the recording and opens it. Do that before you press Reset, or it's gone.

4. **Inspect board pins and internal signals**

   Here's the recording. There are the pins of the board, and count as well. That one is inside the design, and no LED belongs to it.

5. **Find the button press in the waveform**

   This is the moment when I pressed the button. And further down, you see what it did. The count was at five, and with the next clock it's back at zero.

6. **Place cursor A to read exact values**

   If you click into the waveform, a cursor stays there. This column then shows all values at that moment. That's handy when something was too quick for your eyes.
