// The timer interrupts a loop that holds a known value in every register. The handler calls
// nested functions that use many registers themselves.
#include "system.h"

void hold_registers(void);

__asm__(
    ".text\n"
    ".globl hold_registers\n"
    "hold_registers:\n"
    "    addi sp, sp, -192\n"
    "    .irp n, 1,3,4,8,9,18,19,20,21,22,23,24,25,26,27\n"
    "    sw x\\n, 4*\\n(sp)\n"
    "    .endr\n"
    "    .irp n, 1,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,28,29,30,31\n"
    "    li x\\n, 0x01030507 * \\n\n"
    "    .endr\n"
    "    li x27, 120\n"
    "1:  addi x27, x27, -1\n"
    "    bnez x27, 1b\n"
    // The space below sp belongs to handlers, so use more of the frame.
    "    addi sp, sp, -128\n"
    "    .irp n, 1,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31\n"
    "    sw x\\n, 4*\\n(sp)\n"
    "    .endr\n"
    "    lw x3, 128+4*3(sp)\n"
    "    lw x4, 128+4*4(sp)\n"
    "    mv a0, sp\n"
    "    call check_registers\n"
    "    addi sp, sp, 128\n"
    "    .irp n, 1,3,4,8,9,18,19,20,21,22,23,24,25,26,27\n"
    "    lw x\\n, 4*\\n(sp)\n"
    "    .endr\n"
    "    addi sp, sp, 192\n"
    "    ret\n");

static volatile uint32_t wrong, interrupts, result;

void check_registers(const uint32_t *held) {
    for (uint32_t n = 1; n < 32; n++) {
        if (n != 2 && held[n] != (n == 27 ? 0 : 0x01030507u * n)) wrong |= 1u << n;
    }
}

__attribute__((noinline)) static uint32_t mix(uint32_t depth, uint32_t a, uint32_t b, uint32_t c, uint32_t d,
                                              uint32_t e, uint32_t f, uint32_t g) {
    if (!depth) return a ^ b ^ c ^ d ^ e ^ f ^ g;
    uint32_t left = mix(depth - 1, b, c, d, e, f, g, a + depth);
    uint32_t right = mix(depth - 1, g, a, b, c, d, e, f - depth);
    return left * 3 + right + a + b * 5 + c + d + e + f + g;
}

static void on_timer(void) {
    interrupts++;
    result = mix(2, 1, 2, 3, 4, 5, 6, interrupts);
    // A called function may change all of these, and the compilers rarely use them all.
    __asm__ volatile (".irp n, 1,5,6,7,10,11,12,13,14,15,16,17,28,29,30,31\n    li x\\n, -\\n\n    .endr" : : : "ra", "t0", "t1", "t2",
                      "t3", "t4", "t5", "t6", "a0", "a1", "a2", "a3", "a4", "a5", "a6", "a7");
    SYSTEM_TIMER_AT = SYSTEM_TIME_LO + 1000 + interrupts % 64 * 29;
}

int main(void) {
    SYSTEM_TIMER_AT = SYSTEM_TIME_LO + 100;
    on_interrupt(TIMER_INTERRUPT, on_timer);
    for (int i = 0; i < 150; i++) hold_registers();
    on_interrupt(TIMER_INTERRUPT, 0);
    uint32_t after = interrupts;
    for (int i = 0; i < 10; i++) hold_registers();
    print(after < 50 ? "few interrupts " : "enough interrupts ");
    print(after == interrupts ? "off " : "not off ");
    print_hex(wrong);
    print("\n");
    return wrong != 0;
}
