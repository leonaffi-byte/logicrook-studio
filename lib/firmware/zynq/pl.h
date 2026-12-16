// SPDX-License-Identifier: ISC
// Call only after clocks, PL configuration, resets and device-memory mapping.
#ifndef FPGAFLOW_ZYNQ_PL_H
#define FPGAFLOW_ZYNQ_PL_H
#include <stdint.h>
#define FF_INTERFACE_ID 0x46465031u
static inline uint32_t ff_read(uintptr_t address) {
    uint32_t data = *(volatile uint32_t *)address;
    __asm__ volatile ("dmb sy" ::: "memory");
    return data;
}
static inline void ff_write(uintptr_t address, uint32_t data) {
    *(volatile uint32_t *)address = data;
    __asm__ volatile ("dmb sy" ::: "memory");
}
static inline int ff_led_test(uintptr_t base, uint8_t pattern) {
    if (ff_read(base) != FF_INTERFACE_ID) return 1;
    ff_write(base + 4u, pattern);
    return ff_read(base + 4u) == pattern ? 0 : 2;
}
#endif
