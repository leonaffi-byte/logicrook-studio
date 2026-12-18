// The program of the system. system.h has a name for every register, and runtime.h the helpers.
#include "system.h"

int main(void) {
    print("Hello\n");
    for (;;) {
        LEDS_OUT = LEDS_OUT + 1;
        delay_ms(250);
    }
}
