// Initial values, the memory functions and printing.
#include "system.h"

static volatile int data = 41;
static volatile int zero;
static volatile unsigned char odd[7];
static const volatile short table[4] = {-1, 2, -300, 32767};
static const char *const names[] = {"first", "second"};
static char text[24] = "0123456789abcdef";

static void show(const char *s) {
    print(s);
    print(";");
}

int main(void) {
    data++;
    zero++;
    odd[6]++;
    print_dec(data + zero * 100 + odd[6] * 1000);
    show("");
    for (int i = 0; i < 4; i++) {
        print_dec(table[i]);
        show("");
    }
    show(names[zero]);
    static const int32_t edges[] = {0, 7, -7, 10, 99, 100, 1000000000, 2147483647, -2147483647 - 1, 4096, -100200300};
    for (unsigned i = 0; i < sizeof edges / sizeof *edges; i++) {
        print_dec(edges[i]);
        show("");
    }
    print("\n");
    // Volatile sizes keep the compilers from replacing the calls.
    volatile size_t ten = 10, none = 0;
    show(memmove(text + 3, text, ten));
    show(memmove(text, text + 5, ten));
    show(memset(text + 2, 'x' + 256, ten / 2));
    show(memcpy(text + 16, "tail", ten / 2));
    show(memcpy(text, "lost", none));
    print_dec(memcmp("abc", "abd", ten / 3) < 0);
    print_dec(memcmp("ab\xff", "ab\x01", ten / 3) > 0);
    print_dec(memcmp("same!", "same?", ten / 3 + 1) == 0);
    print_hex(0xdeadbeefu);
    print("\n");
    return data - 42;
}
