// Small helpers for programs on a LogicRook system. There is no malloc, printf or floating point.
#ifndef RUNTIME_H
#define RUNTIME_H
#include <stddef.h>
#include <stdint.h>

// ---- console. A line feed is sent as carriage return and line feed.
void print(const char *text);
void print_char(char c);
void print_dec(int32_t value);
void print_hex(uint32_t value);     // always 8 digits
int key(void);                      // the next typed byte, or -1 when there is none

// ---- time
uint64_t clocks(void);              // since the program started
void delay_ms(uint32_t ms);

// ---- interrupts
// Calls `handler` while the source requests an interrupt. It must remove the cause before it
// returns, or it is called again. A null handler turns the source off.
// Sources: 0 the timer (SYSTEM_TIMER_AT), 1 to 15 the block in that slot, such as FADE_SLOT,
// 16 a typed byte.
#define TIMER_INTERRUPT 0
#define CONSOLE_INTERRUPT 16
void on_interrupt(int source, void (*handler)(void));

// Ends the program. Studio shows the code. Returning from main does the same.
void sys_exit(int code) __attribute__((noreturn));

void *memcpy(void *to, const void *from, size_t size);
void *memmove(void *to, const void *from, size_t size);
void *memset(void *to, int value, size_t size);
int memcmp(const void *a, const void *b, size_t size);

// ---- bits of the library blocks' registers
#define FF_UART_READY 1u            // STATUS: DATA can be written
#define FF_UART_RECEIVED 2u
#define FF_UART_LOST 4u             // write 1 to clear
#define FF_UART_BAD_FRAME 8u        // write 1 to clear
#define FF_UART_SENT 16u            // nothing is waiting or on the line
#define FF_UART_EMPTY 0x80000000u   // DATA: there was no byte

#define FF_SPI_BUSY 1u              // STATUS
#define FF_SPI_DONE 2u              // write 1 to clear
#define FF_SPI_CPHA 1u              // CONTROL
#define FF_SPI_CPOL 2u
#define FF_SPI_SELECT 4u
#define FF_SPI_HALF(clocks) ((uint32_t)(clocks) << 16)

#define FF_I2C_START 1u             // COMMAND
#define FF_I2C_WRITE 2u
#define FF_I2C_READ 4u
#define FF_I2C_ACK 8u
#define FF_I2C_STOP 16u
#define FF_I2C_BUSY 1u              // STATUS
#define FF_I2C_ACKED 2u
#define FF_I2C_STUCK 4u
#define FF_I2C_DONE 8u              // write 1 to clear

#endif

// SPDX-License-Identifier: ISC
// ISC License
//
// Copyright (c) 2026 the ice40opt contributors
//
// Permission to use, copy, modify, and/or distribute this software for any
// purpose with or without fee is hereby granted, provided that the above
// copyright notice and this permission notice appear in all copies.
//
// THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
// WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
// MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
// ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
// WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
// ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
// OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
