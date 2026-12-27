# Send bytes to your design

Drive UART RX with Send byte, read the reply and handle busy.

[Watch the video](https://logicrook.dev/videos/405-send-bytes/) (0:57)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Map uart_rx and uart_tx on Generic FPGA**

   This time, we're the ones who send. The design is tiny. It returns whatever comes in. In the port list I connect both serial lines, one to receive and one to transmit.

2. **Set clocks per bit and playback speed**

   We don't want to wait long. So each bit gets only eight clocks. A whole byte now needs 81 of them, and I run them at a thousand per second.

3. **Send a byte while paused**

   65 is the number for a capital A. Send byte puts it on the line. The clock was standing still, so this moves it by one step.

4. **See the busy message when sending too early**

   That byte is still on its way. What if I already send the next one? Busy, byte dropped. The first one isn't harmed.

5. **Run the board so the echoed letter arrives**

   So I press Run and let the first one finish. And there it is, our letter A.

6. **Send another byte while running**

   Now it keeps running. I change the number to 66 and send that, too. There's the B, right behind it.
