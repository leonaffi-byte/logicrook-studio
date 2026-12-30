// Starter ULX3S system: drives the 8 board LEDs and prints a greeting.
#include "system.h"

int main(void) {
    LEDS_OUT = 0x55u;
    print("ULX3S bus lab ready.\n");
    for (;;) {
        int c = key();
        if (c == '+') {
            LEDS_OUT = (LEDS_OUT + 1u) & 0xFFu;
            print("LEDs: ");
            print_hex(LEDS_OUT);
            print("\n");
        }
    }
}
