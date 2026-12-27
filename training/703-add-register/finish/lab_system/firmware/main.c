// The program of the system. system.h has a name for every register.
#include "system.h"

int main(void) {
    FADE_SPEED = 4;
    print("Fade speed 4\n");
    FADE_TAG = 42;
    print("Tag "); print_dec(FADE_TAG); print("\n");
    for (;;) { }
}
