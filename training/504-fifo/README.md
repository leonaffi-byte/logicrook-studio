# Add a FIFO to your design

Set width and depth, wire up full and empty, and verify in sim.

[Watch the video](https://logicrook.dev/videos/504-fifo/) (1:07)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Open Synchronous FIFO in IP cores**

   One part of a design writes in bursts, and another one reads at its own pace. A FIFO sits in between and keeps the words in order. You'll find it under IP cores. These are its ports.

2. **Set the word width and depth**

   How big should it be? Each word gets 16 bits, and 16 words are enough for this test. The line below says how much memory that takes.

3. **Check read latency and the status flags**

   Two things are good to know before you use it. The data comes one clock after you ask for it. And when it's full or empty, extra requests are ignored. Full, empty and count tell you where you stand.

4. **Add the module and wire it into the design**

   Add to project saves the file. In this design it's already connected, every port to its signal.

5. **Simulate writing until full goes high**

   F5 runs the test. It writes sixteen words without reading any. Count reaches hex 10, that's sixteen, and full goes high. One more word is ignored.

6. **Read the words back until empty returns**

   Now it reads. Full drops, and the words come out in the order they went in. At the end, count is back at zero, and empty goes high.
