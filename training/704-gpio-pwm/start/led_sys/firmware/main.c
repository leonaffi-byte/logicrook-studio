// Control LEDs with GPIO (on/off) and PWM (dimming).
#include "system.h"

int main(void) {
    unsigned pat = 0xA5;

    print("LEDs ready. Press + to flip.\n");
    for (;;) {
        if (key() == '+') {
            pat = (~pat) & 0xFF;
            GPIO_OUT = pat;
            print("Flipped\n");
        }
    }
}
