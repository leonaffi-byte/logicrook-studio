# Add lights and a dimmer

Add GPIO and PWM peripherals and drive LEDs from C.

[Watch the video](https://logicrook.dev/videos/704-gpio-pwm/) (1:15)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Add a GPIO block for the board LEDs**

   For the usual things, you don't have to write any Verilog. Add peripheral has a list of ready blocks. I take GPIO, which switches pins on and off. And I connect it to the LEDs.

2. **Add a PWM block for dimming**

   On and off isn't enough for dimming. PWM does that. It switches so fast that an LED only looks darker. You set the period once, and then a level for each output.

3. **Drive both blocks in two lines of C**

   In C, that takes two lines. The first one sets the pattern for the LEDs, the second one the three brightness levels. Save it, and we can try it.

4. **See GPIO light the virtual board**

   I've connected the virtual board and opened the view. Four LEDs are on, exactly as in our pattern.

5. **Flip the LED pattern live**

   Now watch the LEDs. I press plus in the console, and they swap. The other four are on.

6. **Move the board LEDs over to PWM**

   The LEDs can only belong to one block. So I take them away from GPIO, and give them to PWM, in the same place.

7. **Watch PWM pulse the LEDs**

   Connect again, and there's the dimmer. L0 is fully on. The next two flicker, because we see it in slow motion. On a real board, your eyes would only notice that they're darker.
