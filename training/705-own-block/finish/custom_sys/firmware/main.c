// Call a custom Verilog block over the system bus.
#include "system.h"

static unsigned add_in_hw(unsigned a, unsigned b) {
    unsigned sum = 0;
    ADDER_VALUE = a; ADDER_LIMIT = b;
    sum = ADDER_SUM;
    return sum;
}

int main(void) {
    unsigned a = 19, b = 23;
    print_dec(a); print(" + "); print_dec(b);
    print(" = "); print_dec(add_in_hw(a, b));
    print("  (press + to add 1)\n");
    for (;;) {
        if (key() == '+') {
            a++;
            print_dec(a); print(" + "); print_dec(b);
            print(" = "); print_dec(add_in_hw(a, b));
            print("\n");
        }
    }
}
