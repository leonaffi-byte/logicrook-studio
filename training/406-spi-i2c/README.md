# Talk to a virtual SPI or I2C chip

Write and read back the virtual I2C memory at address 0x50.

[Watch the video](https://logicrook.dev/videos/406-spi-i2c/) (1:13)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Check the I2C address, offset and data**

   The virtual board has a small memory chip on an I2C bus. Like most of them, it has an address, hex 50. My design writes one byte into it, an A5, and then reads it back.

2. **Connect scl, sda and rst in Custom ports**

   This button adds the two wires of the bus. My design has a reset as well, so I type that in behind them.

3. **Raise the clock speed and press Run**

   Ten clocks a second is very slow for this. I'll take a thousand. One byte there and back needs a few hundred clocks. Then I press Run, and the first LEDs come on.

4. **Read the messages in Bus activity**

   Under Bus activity you see what went over the wires. Here's our byte on its way to the memory, and here it comes back.

5. **Verify the returned byte on the LEDs**

   The LEDs show what my design has received. On, off, on, off, off, on, off, on. In hex, that's A5.

6. **Change the data byte to 0x3C**

   Let's make sure that's no accident. I stop it, clear the list and turn the A5 into a 3C, right here in the source.

7. **Run again and confirm the new value**

   Then I run it once more, and there's the 3C, in the list and on the LEDs. SPI has its own button. There you get your own bytes back.
