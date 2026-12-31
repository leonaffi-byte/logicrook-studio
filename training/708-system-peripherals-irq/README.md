# Add UART, SPI, I2C and timer interrupts

Extend a ULX3S system with serial buses, interrupts and a test.

[Watch the video](https://logicrook.dev/videos/708-system-peripherals-irq/) (1:38)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start on ULX3S with 32 KB of RAM**

   Most designs talk to more than LEDs. This ULX3S runs at 25 MHz with 32 KB of RAM. Right now slot 1 holds only the board LEDs.

2. **Add serial, SPI and I2C peripherals**

   Use Add peripheral for three built-in buses. A second port gets named serial, since uart belongs to the console. Then SPI and I2C. Each takes its own Wishbone slot.

3. **Check generated macros in system.h**

   Saving regenerates the top module, testbench and C header. In system.h we get macros like SERIAL DATA. Below sit SPI CONTROL and I2C COMMAND, keeping existing pins intact.

4. **Arm a periodic timer interrupt in main.c**

   Here is the updated code in main.c. The tick handler drives the LEDs and writes SYSTEM TIMER AT, clearing the pending request. In main, we arm the timer and call on interrupt.

5. **Exercise UART, SPI and I2C in firmware**

   Next, main drives all three buses. It sends a byte on serial and shifts hex A5 on SPI. Because done sets even without a slave, we check stuck and acked. With pull-ups and no slave, I2C NACK is honest.

6. **Define the test sequence and simulate**

   In system.json, the test array lists expected lines and keys. It waits for each bus and three ticks, then sends t. Click Simulate to compile the C program and run the generated testbench.

7. **Read the passing simulation output**

   The testbench boots the program, watches for faults and types t over serial. Every bus line and three ticks print in order. It passes, though software checks never replace verifying board wiring and pull-ups.
