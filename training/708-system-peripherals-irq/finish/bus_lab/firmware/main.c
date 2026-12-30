// ULX3S System Builder Part 2: UART, SPI, I2C peripherals and timer interrupts.
#include "system.h"

static const uint32_t TICK_CLKS = 12000u;
static volatile uint32_t ticks = 0;

static void on_tick(void) {
    ticks++;
    LEDS_OUT = ticks & 0xFFu;
    // Writing SYSTEM_TIMER_AT clears the pending timer interrupt and schedules the next one.
    SYSTEM_TIMER_AT = SYSTEM_TIME_LO + TICK_CLKS;
}

int main(void) {
    // 1. Arm the periodic timer interrupt.
    SYSTEM_TIMER_AT = SYSTEM_TIME_LO + TICK_CLKS;
    on_interrupt(TIMER_INTERRUPT, on_tick);

    // 2. Send one byte on the auxiliary UART (slot 2).
    SERIAL_DIVIDER = 16u;
    while ((SERIAL_STATUS & FF_UART_READY) == 0u) {}
    SERIAL_DATA = 'A';
    while ((SERIAL_STATUS & FF_UART_SENT) == 0u) {}
    print("UART OK\n");

    // 3. Transfer one byte on SPI (slot 3).
    SPI_CONTROL = FF_SPI_HALF(4u) | FF_SPI_SELECT;
    SPI_DATA = 0xA5u;
    while ((SPI_STATUS & FF_SPI_DONE) == 0u) {}
    SPI_STATUS = FF_SPI_DONE;
    SPI_CONTROL = FF_SPI_HALF(4u);
    print("SPI OK\n");

    // 4. Issue a single-byte I2C START + WRITE + STOP sequence (slot 4).
    I2C_QUARTER = 4u;
    I2C_DATA = 0xA0u;
    I2C_COMMAND = FF_I2C_START | FF_I2C_WRITE | FF_I2C_STOP;
    while ((I2C_STATUS & FF_I2C_DONE) == 0u) {}
    I2C_STATUS = FF_I2C_DONE;
    print("I2C OK\n");

    // 5. Wait for three timer interrupts, then report ticks on 't'.
    while (ticks < 3u) {}
    print("IRQ ticks ");
    print_dec((int32_t)ticks);
    print("\n");

    for (;;) {
        int c = key();
        if (c == 't') {
            print("Ticks: ");
            print_dec((int32_t)ticks);
            print("\n");
        }
    }
}
