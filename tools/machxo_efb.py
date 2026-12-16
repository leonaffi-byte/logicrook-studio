#!/usr/bin/env python3
# machxo_efb.py (ISC): the EFB's register image, which a MachXO2 / XO3 / XO3D bitstream carries after the configuration frames (command
# 0x72: first register, byte count, bytes; libtrellis keeps it as ".efb_init <first register>" + bytes). One image per block in use:
# primary I2C 0x40 (5 bytes), secondary I2C 0x4A (5), SPI 0x54 (10), timer / counter 0x5E (18). Layout measured on the vendor flow's
# builds of 2026-11-16 (internal probes): each field moved one parameter at a time. encode() is what nextpnr writes (patch 0018),
# decode() what tools/machxo_vlog.py puts back on the instance, both the same as lib/machxo/prims_sim.v's model sets its registers.
# Parameters with no trace in the image (EFB_WB_CLK_FREQ, I2C*_BUS_PERF, TC_SCLK_SEL, ...) are not recovered: same_image() compares
# two parameter sets by their images.

# the block's pins (lib/machxo/prims_bb.v); EFBB (MachXO3D) adds the tamper pins
EFB_IN = (["WBCLKI", "WBRSTI", "WBCYCI", "WBSTBI", "WBWEI"] + [f"WBADRI{i}" for i in range(8)] + [f"WBDATI{i}" for i in range(8)]
	+ [f"PLL0DATI{i}" for i in range(8)] + ["PLL0ACKI"] + [f"PLL1DATI{i}" for i in range(8)] + ["PLL1ACKI"]
	+ ["I2C1SCLI", "I2C1SDAI", "I2C2SCLI", "I2C2SDAI", "SPISCKI", "SPIMISOI", "SPIMOSII", "SPISCSN", "TCCLKI", "TCRSTN", "TCIC", "UFMSN"])
EFB_OUT = ([f"WBDATO{i}" for i in range(8)] + ["WBACKO", "PLLCLKO", "PLLRSTO", "PLL0STBO", "PLL1STBO", "PLLWEO"] + [f"PLLADRO{i}" for i in range(5)]
	+ [f"PLLDATO{i}" for i in range(8)] + ["I2C1SCLO", "I2C1SCLOEN", "I2C1SDAO", "I2C1SDAOEN", "I2C2SCLO", "I2C2SCLOEN", "I2C2SDAO",
	"I2C2SDAOEN", "I2C1IRQO", "I2C2IRQO", "SPISCKO", "SPISCKEN", "SPIMISOO", "SPIMISOEN", "SPIMOSIO", "SPIMOSIEN"] + [f"SPIMCSN{i}" for i in range(8)]
	+ ["SPICSNEN", "SPIIRQO", "TCINT", "TCOC", "WBCUFMIRQ", "CFGWAKE", "CFGSTDBY"])
EFB_TAMPER_IN, EFB_TAMPER_OUT = ["TAMPERDETEN", "TAMPERLOCKSRC", "TAMPERDETCLK"], ["TAMPERDET", "TAMPERTYPE0", "TAMPERTYPE1", "TAMPERSRC0", "TAMPERSRC1"]

CCLK = {1: 1, 8: 2, 64: 3, 256: 4, 1024: 5}
TC_MODE = {"WATCHDOG": 0, "CTCM": 1, "FASTPWM": 2, "PFCPWM": 3}
OC_MODE = {"TOGGLE": 1, "WAVE_GENERATOR": 2}


def _s(p, k, d):
	v = p.get(k, d)
	return v.strip('"') if isinstance(v, str) else v


def _i(p, k, d):
	v = _s(p, k, d)
	if isinstance(v, str):
		v = int(v, 2) if v.startswith("0b") else int(v, 0)
	return int(v)


def _on(p, k, d="DISABLED"):
	return _s(p, k, d) in ("ENABLED", "ON")


def encode(p):
	"""parameters (Verilog values, quoted or not) -> {first register: bytes}"""
	img = {}
	for n, base in ((1, 0x40), (2, 0x4A)):
		if _on(p, f"EFB_I2C{n}"):
			d = _i(p, f"I2C{n}_CLK_DIVIDER", 1) - 1
			img[base] = [0x80 | (0x40 if _on(p, f"I2C{n}_GEN_CALL") else 0) | (0x20 if _on(p, f"I2C{n}_WAKEUP") else 0), 0x04, d & 0xFF,
				(d >> 8) & 0x03, 0]
	if _on(p, "EFB_SPI"):
		b = [0] * 10
		b[1] = 0x80 | (0x40 if _on(p, "SPI_WAKEUP") else 0)
		b[2] = (1 if _on(p, "SPI_LSB_FIRST") else 0) | (2 if _on(p, "SPI_PHASE_ADJ") else 0) | (4 if _on(p, "SPI_CLK_INV") else 0) | \
			(0x28 if _on(p, "SPI_SLAVE_HANDSHAKE") else 0)
		b[3] = _i(p, "SPI_CLK_DIVIDER", 1) - 1
		# master: the mode bit, and the chip selects, bit n clear for each SPIMCSN<n> in use (p["_SPIMCSN"]: their mask, the routing's;
		# the vendor flow's builds: SPIMCSN0-3 0xF0, SPIMCSN1 0xFD, none 0xFF)
		master = _s(p, "SPI_MODE", "SLAVE") == "MASTER"
		b[2] |= 0x80 if master else 0
		b[4] = 0xFF & ~int(p.get("_SPIMCSN", 0)) if master else 0xFF
		b[9] = (0x10 if _on(p, "SPI_INTR_TXRDY") else 0) | (0x08 if _on(p, "SPI_INTR_RXRDY") else 0) | \
			(0x04 if _on(p, "SPI_INTR_TXOVR") else 0) | (0x02 if _on(p, "SPI_INTR_RXOVR") else 0)
		img[0x54] = b
	if _on(p, "EFB_TC"):
		b = [0] * 18
		# bits 7:6: the reset input open 0x80, tied high 0x40 (p["_TCRSTN"]: "open" / "high", the routing's), the global reset off 0xC0
		rst = {"open": 0x80, "high": 0x40}.get(p.get("_TCRSTN", ""), 0)
		b[0] = (0xC0 if _s(p, "GSR", "ENABLED") == "DISABLED" else rst) | (CCLK[_i(p, "TC_CCLK_SEL", 1)] << 3)
		b[1] = 0x40 | (0x20 if _on(p, "TC_ICAPTURE") else 0) | (0x10 if _s(p, "TC_TOP_SEL", "ON") == "ON" else 0) | \
			(OC_MODE[_s(p, "TC_OC_MODE", "TOGGLE")] << 2) | TC_MODE[_s(p, "TC_MODE", "CTCM")]
		top, ocr = _i(p, "TC_TOP_SET", 65535), _i(p, "TC_OCR_SET", 32767)
		b[2:6] = [top & 0xFF, top >> 8, ocr & 0xFF, ocr >> 8]
		b[17] = (1 if _on(p, "TC_OV_INT") else 0) | (2 if _on(p, "TC_OCR_INT") else 0) | (4 if _on(p, "TC_ICR_INT") else 0)
		img[0x5E] = b
	return img


def decode(img):
	"""{first register: bytes} -> parameters (Verilog values) of what the image holds"""
	p = {}
	inv = lambda d, v: next(k for k, x in d.items() if x == v)
	for n, base in ((1, 0x40), (2, 0x4A)):
		b = img.get(base)
		if b:
			p[f"EFB_I2C{n}"] = '"ENABLED"'
			p[f"I2C{n}_GEN_CALL"] = '"ENABLED"' if b[0] & 0x40 else '"DISABLED"'
			p[f"I2C{n}_WAKEUP"] = '"ENABLED"' if b[0] & 0x20 else '"DISABLED"'
			p[f"I2C{n}_CLK_DIVIDER"] = str((b[2] | (b[3] << 8)) + 1)
	b = img.get(0x54)
	if b:
		p["EFB_SPI"] = '"ENABLED"'
		for k, m in (("SPI_WAKEUP", (1, 0x40)), ("SPI_LSB_FIRST", (2, 1)), ("SPI_PHASE_ADJ", (2, 2)), ("SPI_CLK_INV", (2, 4)),
				("SPI_SLAVE_HANDSHAKE", (2, 0x28)), ("SPI_INTR_TXRDY", (9, 0x10)), ("SPI_INTR_RXRDY", (9, 0x08)),
				("SPI_INTR_TXOVR", (9, 0x04)), ("SPI_INTR_RXOVR", (9, 0x02))):
			p[k] = '"ENABLED"' if b[m[0]] & m[1] else '"DISABLED"'
		p["SPI_CLK_DIVIDER"] = str(b[3] + 1)
		p["SPI_MODE"] = '"MASTER"' if b[2] & 0x80 else '"SLAVE"'
		p["_SPIMCSN"] = str(~b[4] & 0xFF)
	b = img.get(0x5E)
	if b:
		p["EFB_TC"] = '"ENABLED"'
		p["GSR"] = '"DISABLED"' if b[0] & 0xC0 == 0xC0 else '"ENABLED"'
		p["TC_CCLK_SEL"] = str(inv(CCLK, (b[0] >> 3) & 7))
		p["TC_MODE"] = f'"{inv(TC_MODE, b[1] & 3)}"'
		p["TC_OC_MODE"] = f'"{inv(OC_MODE, (b[1] >> 2) & 3)}"'
		p["TC_TOP_SEL"] = '"ON"' if b[1] & 0x10 else '"OFF"'
		p["TC_ICAPTURE"] = '"ENABLED"' if b[1] & 0x20 else '"DISABLED"'
		p["TC_TOP_SET"] = str(b[2] | (b[3] << 8))
		p["TC_OCR_SET"] = str(b[4] | (b[5] << 8))
		p["TC_OV_INT"], p["TC_OCR_INT"], p["TC_ICR_INT"] = ('"ON"' if b[17] & m else '"OFF"' for m in (1, 2, 4))
	return p


def same_image(a, b):
	return encode(a) == encode(b)


if __name__ == "__main__":	# round trip over the vendor-flow probes' images (internal test data)
	import glob, sys
	bad = 0
	for f in sys.argv[1:]:
		d = open(f, "rb").read()
		i = d.find(b"\xff\xff\x72")
		img = {}
		if i >= 0:
			i += 2
			while d[i] == 0x72:
				ln = d[i + 3]
				img[d[i + 2]] = list(d[i + 4:i + 4 + ln])
				i += 4 + ln
		if encode(decode(img)) != img:
			bad += 1
			print("round trip differs:", f, img, encode(decode(img)))
	print(len(sys.argv) - 1, "images,", bad, "differ")
