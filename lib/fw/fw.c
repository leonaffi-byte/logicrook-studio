// Benchmark firmware for the functional check: exercises RV32IM or RV32I (mul/div/rem, shifts, byte/half/word loads and
// stores, branches, calls) and writes results to the IO port (address 0x1000: a load reads din, a store sets dout to
// the parity of the stored word). The check compares dout cycle by cycle between RTL and the routed bitstream.
#include <stdint.h>
#define IO (*(volatile uint32_t *)0x1000)

static uint8_t buf[16];

static uint32_t crc32(const uint8_t *p, int n, uint32_t c)
{
	for (int i = 0; i < n; i++) {
		c ^= p[i];
		for (int k = 0; k < 8; k++)
			c = (c >> 1) ^ (0xedb88320u & -(c & 1));
	}
	return c;
}

static void sort16(uint16_t *a, int n)
{
	for (int i = 1; i < n; i++) {
		uint16_t v = a[i];
		int j = i - 1;
		while (j >= 0 && a[j] > v) {
			a[j + 1] = a[j];
			j--;
		}
		a[j + 1] = v;
	}
}

int main(void)
{
	uint32_t x = 0x12345678, s = 0;
	for (;;) {
		uint32_t d = IO & 1;
#ifdef __riscv_mul
		x = x * 1103515245u + 12345u + d;
#else	// RV32I (no multiplier): shifts and adds
		x = (x << 5) + (x >> 3) + x + 12345u + d;
#endif
		int32_t sx = (int32_t)x;
#ifdef __riscv_mul
		uint32_t q = x / ((x >> 7) | 3);
		int32_t r = sx % (int32_t)((x & 0xff) | 1);
		uint64_t m = (uint64_t)x * (uint64_t)(s | 1);
		int64_t ms = (int64_t)sx * (int64_t)r;
#else
		uint32_t q = x ^ (x >> 7);
		int32_t r = sx >> (x & 7);
		uint64_t m = ((uint64_t)x << 13) + s;
		int64_t ms = (int64_t)sx << 3;
#endif
		s ^= q + (uint32_t)r + (uint32_t)(m >> 32) + (uint32_t)(ms >> 32) + (x << (s & 31)) + ((uint32_t)sx >> (x & 31));
		s += (uint32_t)(sx >> (s & 31));
		IO = s;
		for (int i = 0; i < 16; i++)
#ifdef __riscv_mul
			buf[i] = (uint8_t)(s >> (i & 24)) + i * d;
#else
			buf[i] = (uint8_t)(s >> (i & 24)) + (i & -d);
#endif
		uint16_t *h = (uint16_t *)buf;
		sort16(h, 8);
		IO = h[s & 7];
		s = crc32(buf + (s & 7), 4, s);
		IO = s;
		IO = s >> 1;
		IO = (uint32_t)(int8_t)buf[(s >> 3) & 15] + h[s & 7];
	}
}
