# Save your waveform layout

Arrange signals once and bring that exact view back on later runs.

[Watch the video](https://logicrook.dev/videos/307-wave-layout/) (1:08)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start with the default signal list**

   After a simulation, you get a list of signals that the program picked. This one is for debugging, and I don't need it today.

2. **Remove signals you don't need**

   Click it and press Delete, and it's gone. On the left, its tick is gone too. That's also the place to bring it back.

3. **Drag rows into a logical order**

   Next, the order. I like clock and reset at the top, so I drag them there. Now they come first, and the four outputs follow below.

4. **Style the signals you care about**

   The outputs should be readable, too. Tag becomes text, and the sine becomes an amber curve. All of this belongs to the layout, the order, the formats and the colours.

5. **Save the layout with the project**

   I don't want to do this again tomorrow. So I open the Layout menu and click Save layout. It goes into the project folder, in a small file of its own.

6. **Clear the view or start fresh**

   Does it really work? Clear all removes every signal. Zero in view, and an empty screen.

7. **Load the layout to bring everything back**

   Open Layout again, but this time choose Load layout. Here's the file. Open it, and everything is back, in the same order and with the same curve.
