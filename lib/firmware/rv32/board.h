// SPDX-License-Identifier: ISC
#ifndef FPGAFLOW_BOARD_H
#define FPGAFLOW_BOARD_H
#define LED_REG  (*(volatile unsigned *)0x10000000u)
#define UART_TX  (*(volatile unsigned *)0x10000004u)
#define UART_BUSY (*(volatile unsigned *)0x10000008u)
static inline void gpio_write(unsigned value) { LED_REG = value; }
static inline unsigned gpio_read(void) { return LED_REG; }
static inline void uart_putc(unsigned byte) {
    while (UART_BUSY & 1u) {}
    UART_TX = byte & 255u;
}
#endif
