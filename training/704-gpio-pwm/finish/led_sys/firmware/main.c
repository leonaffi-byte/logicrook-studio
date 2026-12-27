// Control LEDs with GPIO (on/off) and PWM (dimming).
#include "system.h"

int main(void) {
    unsigned pat = 0xA5;
    GPIO_DIR = 0xFF; GPIO_OUT = pat;
    PWM_PERIOD = 255; PWM_LEVEL0 = 255; PWM_LEVEL1 = 200; PWM_LEVEL2 = 80;
    print("LEDs ready. Press + to flip.\n");
    for (;;) {
        if (key() == '+') {
            pat = (~pat) & 0xFF;
            GPIO_OUT = pat;
            print("Flipped\n");
        }
    }
}
