// The program of the system. system.h has a name for every register, and runtime.h the helpers.
#include "system.h"

static void show(int speed) {
    print("Hello. Fade speed ");
    print_dec(speed);
}

int main(void) {
    int speed = 7;
    FADE_SPEED = speed;
    show(speed);
    print(". Press + or - to change it.\n");
    for (;;) {
        int c = key();
        if (c != '+' && c != '-') continue;
        if (c == '+' && speed < 9) speed++;
        if (c == '-' && speed > 1) speed--;
        FADE_SPEED = speed;
        show(speed);
        print("\n");
    }
}
