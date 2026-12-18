// Applies every arithmetic helper to the operands in vectors.h and prints one checksum for each.
// The typed letter chooses a part of the operands, so that parts can run side by side.
#include "system.h"
#include "vectors.h"

uint64_t __ashldi3(uint64_t value, int by);
uint64_t __lshrdi3(uint64_t value, int by);
int64_t __ashrdi3(int64_t value, int by);

static uint32_t sums[13];

static void add(int which, uint64_t value) {
    uint32_t s = sums[which];
    s = (s << 5 | s >> 27) + (uint32_t)value;
    sums[which] = (s << 5 | s >> 27) + (uint32_t)(value >> 32);
}

int main(void) {
    print("?");
    int part;
    while ((part = key()) < 0) {}
    for (unsigned i = (unsigned)(part - 'a'); i < COUNT; i += PARTS) {
        uint64_t a = vectors[i][0], b = vectors[i][1];
        uint32_t x = (uint32_t)a, y = (uint32_t)b;
        add(0, x * y);
        add(1, x / y);
        add(2, x % y);
        add(3, (uint32_t)((int32_t)x / (int32_t)y));
        add(4, (uint32_t)((int32_t)x % (int32_t)y));
        add(5, a * b);
        add(6, a / b);
        add(7, a % b);
        add(8, (uint64_t)((int64_t)a / (int64_t)b));
        add(9, (uint64_t)((int64_t)a % (int64_t)b));
        add(10, __ashldi3(a, y & 63));
        add(11, __lshrdi3(a, y & 63));
        add(12, (uint64_t)__ashrdi3((int64_t)a, y & 63));
    }
    for (int i = 0; i < 13; i++) {
        print_hex(sums[i]);
        print(i < 12 ? " " : "\n");
    }
    return 0;
}
