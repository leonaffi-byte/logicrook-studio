# Add UART, SPI, I2C and timer interrupts

Extend a ULX3S RISC-V system with UART, SPI and I2C blocks, handle timer interrupts with `on_interrupt`, and verify the session with a `system.json` test sequence.

Status: Planned & scripted (ready to record — video not yet published). Target length: 1:55.

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start from a ULX3S system with 32 KB of memory**

   In the earlier System lessons we used the HX8K Breakout with eight kilobytes of RAM. Here we start on the Radiona ULX3S, an ECP5-85F board running at 25 MHz with 32 kilobytes of memory — plenty of room for extra buses and interrupt handlers. Right now slot 1 only holds `leds`, an eight-bit GPIO driving the board LEDs.

2. **Add auxiliary UART, SPI and I2C peripherals**

   Click **Add peripheral** and add three built-in blocks: a second serial port named `serial` in slot 2, an SPI master named `spi` in slot 3, and an I2C master named `i2c` in slot 4. Notice why we name the second serial port `serial` instead of `uart`: `uart` is reserved for the system console. Each block keeps its own fixed Wishbone slot at `0x10002000`, `0x10003000` and `0x10004000`, and Studio copies `ff_system_uart.v`, `ff_system_spi.v` and `ff_system_i2c.v` into the project automatically.

3. **Check generated register macros in firmware/system.h**

   When you save `system.json`, Studio regenerates `bus_lab.v`, `tb_bus_lab.v` and `firmware/system.h`. Every new block gets ready-made register names in C — `SERIAL_DATA`, `SPI_CONTROL`, `I2C_COMMAND` and their status bit masks in `runtime.h` — while `bus_lab.lpf` keeps the ULX3S clock, console UART and LED pins intact until you assign expansion pins with **Choose pins**.

4. **Arm a periodic timer interrupt with on_interrupt**

   In `firmware/main.c`, write a short `on_tick` handler that increments `ticks`, writes the count to `LEDS_OUT`, and schedules the next interrupt by setting `SYSTEM_TIMER_AT = SYSTEM_TIME_LO + TICK_CLKS`. Writing `SYSTEM_TIMER_AT` clears the pending timer request so the handler doesn't re-enter immediately. Then register it with `on_interrupt(TIMER_INTERRUPT, on_tick)`.

5. **Drive UART, SPI and I2C from C — and check I2C status bits**

   Below the timer setup, send one byte on `serial` after checking `FF_UART_READY`, shift `0xA5` over `spi` using `FF_SPI_HALF(4) | FF_SPI_SELECT` and clear `FF_SPI_DONE`, and run a one-byte I2C START, WRITE and STOP sequence with `I2C_COMMAND = FF_I2C_START | FF_I2C_WRITE | FF_I2C_STOP`. Because `FF_I2C_DONE` is raised even on a NACK or a stuck-clock timeout, always inspect `FF_I2C_STUCK` and `FF_I2C_ACKED` explicitly — printing `I2C STUCK`, `I2C ACK` or `I2C NACK`. In the standalone testbench, pull-ups hold `i2c_scl` and `i2c_sda` high with no slave attached, so `I2C NACK` is the honest expected outcome.

6. **Write an automated test sequence in system.json**

   Open `system.json` and add a `test` array with `expect` and `send` steps: wait for `UART OK`, `SPI OK`, `I2C NACK` and `IRQ ticks 3`, then send the letter `t` and expect `Ticks: `. Studio writes those exact checks straight into `tb_bus_lab.v`.

7. **Press F5 to run the automated system testbench**

   Press **F5** (or run `fpgaflow sim bus_lab`). The generated testbench boots `firmware.hex` on PicoRV32, checks that no bus access traps or faults, types `t` over the simulated serial line and prints `PASS: every expected text appeared`. As with every System project, software checks do not replace testing your external pin wiring and I2C pull-up resistors on a real board.
