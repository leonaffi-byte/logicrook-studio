// SPDX-License-Identifier: ISC
#include "pl.h"

// A callable, privileged bare-metal routine, not a boot image.
int ps_probe(uintptr_t mapped_base) {
    return ff_led_test(mapped_base, 0xa5);
}
