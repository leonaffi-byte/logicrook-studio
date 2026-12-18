#include "system.h"

// The compilers recognise loops that copy, fill or multiply, and replace them with a call to the
// very function that holds the loop. They leave a loop with an asm statement alone.
#define KEEP_LOOP __asm__ volatile ("")

void print_char(char c) {
    if (c == '\n') SYSTEM_CONSOLE = '\r';
    SYSTEM_CONSOLE = (uint8_t)c;
}

void print(const char *text) {
    while (*text) print_char(*text++);
}

void print_dec(int32_t value) {
    uint32_t left = (uint32_t)value;
    if (value < 0) {
        print_char('-');
        left = -left;
    }
    int started = 0;
    for (uint32_t step = 1000000000u; step; ) {
        char digit = '0';
        while (left >= step) {
            left -= step;
            digit++;
        }
        started |= digit != '0' || step == 1;
        if (started) print_char(digit);
        // step / 10 without a division
        static const uint32_t smaller[] = {100000000, 10000000, 1000000, 100000, 10000, 1000, 100, 10, 1, 0};
        int i = 0;
        while (smaller[i] >= step) i++;
        step = smaller[i];
    }
}

void print_hex(uint32_t value) {
    for (int shift = 28; shift >= 0; shift -= 4) print_char("0123456789abcdef"[value >> shift & 15]);
}

int key(void) {
    uint32_t value = SYSTEM_CONSOLE;
    return value >> 31 ? -1 : (int)value;
}

uint64_t clocks(void) {
    // Reading the low word keeps the high word that belongs to it. An interrupt between the two
    // reads may replace it, so read again until nothing changed.
    uint32_t high, low, again;
    do {
        low = SYSTEM_TIME_LO;
        high = SYSTEM_TIME_HI;
        again = SYSTEM_TIME_LO;
    } while (SYSTEM_TIME_HI != high || again < low);
    return (uint64_t)high << 32 | low;
}

void delay_ms(uint32_t ms) {
    uint32_t start = SYSTEM_TIME_LO;
    for (; ms; ms--) {
        while (SYSTEM_TIME_LO - start < CLOCK_HZ / 1000) {}
        start += CLOCK_HZ / 1000;
    }
}

static void (*volatile handlers[17])(void);

// PicoRV32's maskirq a0, a0: a set bit blocks that interrupt. Returns the mask before.
static uint32_t block_interrupts(uint32_t mask) {
    register uint32_t a0 __asm__("a0") = mask;
    __asm__ volatile (".word 0x0605050b" : "+r"(a0) : : "memory");
    return a0;
}

void on_interrupt(int source, void (*handler)(void)) {
    if (source < 0 || source > 16) return;
    uint32_t bit = 1u << source;
    // A handler may call this function too, so nothing may come between the read and the write.
    uint32_t before = block_interrupts(~0u);
    handlers[source] = handler;
    uint32_t enabled = SYSTEM_IRQ_ENABLE & ~bit;
    SYSTEM_IRQ_ENABLE = handler ? enabled | bit : enabled;
    block_interrupts(before);
}

// Called by start.S. The other registers are saved there.
void system_interrupt(void) {
    uint32_t pending = SYSTEM_IRQ_PENDING & SYSTEM_IRQ_ENABLE;
    for (int source = 0; pending; source++, pending >>= 1) {
        // An earlier handler may just have turned this one off.
        if (pending & 1 && handlers[source]) handlers[source]();
    }
}

void sys_exit(int code) {
    for (;;) SYSTEM_EXIT = (uint32_t)code;
}

// The compilers may call these four themselves.
void *memcpy(void *to, const void *from, size_t size) {
    uint8_t *t = to;
    const uint8_t *f = from;
    for (; size; size--) {
        *t++ = *f++;
        KEEP_LOOP;
    }
    return to;
}

void *memmove(void *to, const void *from, size_t size) {
    uint8_t *t = to;
    const uint8_t *f = from;
    if ((uintptr_t)t <= (uintptr_t)f) return memcpy(to, from, size);
    while (size--) {
        t[size] = f[size];
        KEEP_LOOP;
    }
    return to;
}

void *memset(void *to, int value, size_t size) {
    for (uint8_t *t = to; size; size--) {
        *t++ = (uint8_t)value;
        KEEP_LOOP;
    }
    return to;
}

int memcmp(const void *a, const void *b, size_t size) {
    const uint8_t *x = a, *y = b;
    for (; size; size--, x++, y++) {
        if (*x != *y) return *x < *y ? -1 : 1;
        KEEP_LOOP;
    }
    return 0;
}

// ---- Arithmetic that RV32I lacks. Clang and GCC call these names. Only the used ones are kept.
// A division by zero gives all ones and the dividend, as the RISC-V divide instructions do.
typedef union {
    uint64_t all;
    struct { uint32_t low, high; } part;
} Wide;

uint32_t __mulsi3(uint32_t a, uint32_t b) {
    uint32_t sum = 0;
    for (; b; a <<= 1, b >>= 1) if (b & 1) {
        sum += a;
        KEEP_LOOP;
    }
    return sum;
}

static uint32_t divide(uint32_t a, uint32_t b, uint32_t *rest) {
    uint32_t quotient = 0, r = 0;
    for (int i = 0; i < 32; i++) {
        uint32_t carry = r >> 31;
        r = r << 1 | a >> 31;
        a <<= 1;
        quotient <<= 1;
        if (carry || r >= b) {
            r -= b;
            quotient |= 1;
            KEEP_LOOP;
        }
    }
    *rest = r;
    return quotient;
}

uint32_t __udivsi3(uint32_t a, uint32_t b) {
    uint32_t rest;
    return divide(a, b, &rest);
}

uint32_t __umodsi3(uint32_t a, uint32_t b) {
    uint32_t rest;
    divide(a, b, &rest);
    return rest;
}

int32_t __divsi3(int32_t a, int32_t b) {
    uint32_t rest, q = divide(a < 0 ? -(uint32_t)a : (uint32_t)a, b < 0 ? -(uint32_t)b : (uint32_t)b, &rest);
    return (int32_t)(b && (a ^ b) < 0 ? -q : b ? q : ~0u);
}

int32_t __modsi3(int32_t a, int32_t b) {
    uint32_t rest;
    divide(a < 0 ? -(uint32_t)a : (uint32_t)a, b < 0 ? -(uint32_t)b : (uint32_t)b, &rest);
    return (int32_t)(a < 0 ? -rest : rest);
}

uint64_t __ashldi3(uint64_t value, int by) {
    Wide v = {value}, out = v;
    if (by >= 32) {
        out.part.high = v.part.low << (by - 32);
        out.part.low = 0;
    } else if (by) {
        out.part.high = v.part.high << by | v.part.low >> (32 - by);
        out.part.low = v.part.low << by;
    }
    return out.all;
}

uint64_t __lshrdi3(uint64_t value, int by) {
    Wide v = {value}, out = v;
    if (by >= 32) {
        out.part.low = v.part.high >> (by - 32);
        out.part.high = 0;
    } else if (by) {
        out.part.low = v.part.low >> by | v.part.high << (32 - by);
        out.part.high = v.part.high >> by;
    }
    return out.all;
}

int64_t __ashrdi3(int64_t value, int by) {
    Wide v = {(uint64_t)value}, out = v;
    int32_t high = (int32_t)v.part.high;
    if (by >= 32) {
        out.part.low = (uint32_t)(high >> (by - 32));
        out.part.high = (uint32_t)(high >> 31);
    } else if (by) {
        out.part.low = v.part.low >> by | v.part.high << (32 - by);
        out.part.high = (uint32_t)(high >> by);
    }
    return (int64_t)out.all;
}

uint64_t __muldi3(uint64_t a, uint64_t b) {
    uint64_t sum = 0;
    for (; b; a += a, b >>= 1) if (b & 1) {
        sum += a;
        KEEP_LOOP;
    }
    return sum;
}

static uint64_t divide_wide(uint64_t a, uint64_t b, uint64_t *rest) {
    uint64_t quotient = 0, r = 0;
    for (int i = 0; i < 64; i++) {
        int carry = (int64_t)r < 0;
        r = r << 1 | a >> 63;
        a <<= 1;
        quotient <<= 1;
        if (carry || r >= b) {
            r -= b;
            quotient |= 1;
            KEEP_LOOP;
        }
    }
    *rest = r;
    return quotient;
}

uint64_t __udivdi3(uint64_t a, uint64_t b) {
    uint64_t rest;
    return divide_wide(a, b, &rest);
}

uint64_t __umoddi3(uint64_t a, uint64_t b) {
    uint64_t rest;
    divide_wide(a, b, &rest);
    return rest;
}

int64_t __divdi3(int64_t a, int64_t b) {
    uint64_t rest, q = divide_wide(a < 0 ? -(uint64_t)a : (uint64_t)a, b < 0 ? -(uint64_t)b : (uint64_t)b, &rest);
    return (int64_t)(b && (a ^ b) < 0 ? -q : b ? q : ~0ull);
}

int64_t __moddi3(int64_t a, int64_t b) {
    uint64_t rest;
    divide_wide(a < 0 ? -(uint64_t)a : (uint64_t)a, b < 0 ? -(uint64_t)b : (uint64_t)b, &rest);
    return (int64_t)(a < 0 ? -rest : rest);
}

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
