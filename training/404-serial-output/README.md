# Read the serial output

Set clocks per bit and read UART text on a virtual board.

[Watch the video](https://logicrook.dev/videos/404-serial-output/) (1:00)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Check Generated project and UART TX**

   This design sends text over a serial line. On a real board, you'd need a cable and a terminal to see it. Here I loaded the project, and a small monitor appeared.

2. **Check CLKS_PER_BIT and the uart_tx port**

   It has to know how long one bit takes. That's in the code. 104 clocks for each bit, which gives the usual 115200 baud. And this is the output it listens to.

3. **Turn up the speed to 100000 cycles/s**

   One letter takes about a thousand clocks. At ten clocks per second, you'd wait almost two minutes for it. So I choose the fastest speed, a hundred thousand.

4. **Run the board and read the serial text**

   Now press Run, and give it a second. There's the text, line after line.

5. **Clear the log and pause the run**

   Clear empties the monitor, and new lines keep coming in. Pause stops everything, so you can read in peace.

6. **Confirm the board LED and full view**

   By the way, this LED changes with every message. I like a small sign of life like that on a real board, too. Now change the text in the code, and see if it arrives.
