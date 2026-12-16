// fw_stim.c (ISC): firmware for a stronger functional check of the RV32I core: every few instructions a store to the IO port, whose parity is dout, so that a wrong value in the register file,
// ALU, shifter, memory path or branch shows within a few cycles, rather than after a long computation like lib/fw/fw.c.
#include <stdint.h>
#define IO (*(volatile uint32_t *)0x1000)

static volatile uint32_t w[8];
static volatile uint16_t h[8];
static volatile int8_t c[8];

int main(void)
{
	uint32_t x = 0x12345678, s = 1;
	for (uint32_t n = 0;; n++) {
		uint32_t d = IO & 1;
		x = (x << 5) + (x >> 3) + x + 12345u + d;
		IO = x;
		IO = x >> 8;
		IO = x >> 16;
		IO = x & 0xff;
		s = s + (x ^ (s >> 1));
		IO = s;
		IO = s << (x & 31);
		IO = s >> (x & 31);
		IO = (uint32_t)((int32_t)s >> (x & 31));
		IO = (int32_t)x < (int32_t)s;
		IO = x < s;
		IO = x - s;
		IO = x | s;
		IO = x & s;
		w[n & 7] = x;
		h[n & 7] = (uint16_t)x;
		c[n & 7] = (int8_t)s;
		IO = w[(n + 3) & 7];
		IO = h[(n + 5) & 7];
		IO = (int32_t)c[(n + 1) & 7];
		if ((int32_t)x < 0)
			IO = x + 1;
		else
			IO = x + 3;
		if (x > s)
			IO = s + 5;
		if (x == s)
			IO = s + 7;
	}
}
