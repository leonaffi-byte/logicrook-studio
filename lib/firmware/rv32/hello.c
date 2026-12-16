// SPDX-License-Identifier: ISC
#include "board.h"

__attribute__((section(".entry"), noreturn))
void boot(void) {
    static const char message[] = "FPGAFlow\r\n";
    // Exercise the first RAM word. PicoRV32 initializes sp to 0x800.
    volatile unsigned *scratch = (volatile unsigned *)0x400;
    *scratch = 0xa5;
    gpio_write(*scratch);
    if (gpio_read() == 0xa5) {
        for (unsigned i = 0; i < sizeof(message) - 1; ++i)
            uart_putc(message[i]);
    } else {
        gpio_write(0xee);
    }
    for (;;) __asm__ volatile ("nop");
}
