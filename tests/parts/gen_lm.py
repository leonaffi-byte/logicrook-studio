#!/usr/bin/env python3
# gen_lm.py   writes the iCE40LM4K feature designs designs/lm_<what>_lm4k/: the hard IP test frame of tests/hardip/gen_designs.py on the LM4K (PLL modes, global buffers,
# warm boot, block RAM), its I2C, SPI and oscillator designs (no such cell in IceStorm's LM4K chip database: nextpnr must refuse them, not build something), and three
# benchmarks with the sources of designs/ (carry chains, a UART, a CPU with firmware). Pins: iCEcube2's choice (tests/hardip/ice_ref.sh), as for the hard IP tests.
import importlib.util, os, shutil

H = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(H))
spec = importlib.util.spec_from_file_location("gen_designs", os.path.join(ROOT, "tests", "hardip", "gen_designs.py"))
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)

LM = ("lm4k", "cm49", "ICE40R04", "ice40LM4K", "iCE40LM4K", "CM49", "SBTiCE40LM")
g.PARTS["lm4k"] = LM
CFG = 'DEVICE=%s\nPACKAGE=%s\nICE_DEV=%s.dev\nICE_LIB=%s.lib\nICE_PART=%s\nICE_PKG=%s\nICE_TECH=%s\n' % LM

FEATURES = {
	"warmboot": g.warmboot, "warmboot2": g.warmboot2, "gb": g.gb, "pll": g.pll_core, "pllpad": g.pll_pad, "pll2fcore": g.pll_2fcore, "pll2pad": g.pll_2pad, "pll2fpad": g.pll_2fpad,
	"plldyn": g.pll_dyn, "ram": g.ram, "i2c": g.i2c, "spi": g.spi, "hfosc": g.osc,
}


def write_cfg(d, head):
	with open(os.path.join(d, "design.cfg"), "w", newline="\n") as f:
		f.write(head + CFG)


for what, fn in FEATURES.items():
	d = os.path.join(ROOT, "designs", "lm_%s_lm4k" % what)
	os.makedirs(d, exist_ok=True)
	src, extra = fn("lm4k")
	with open(os.path.join(d, "hip.v"), "w", newline="\n") as f:
		f.write(src)
	write_cfg(d, 'TOP=hip\nSRCS="hip.v"\nCLK=clk\nFREQ=48\n' + (extra + "\n" if extra else ""))

# benchmarks: sources as they are; ice_ref.sh of tests/hardip copies hip.v, so tests/parts/ice_ref_bench.sh is used for them
for name, src, head in (("acc8", "acc8_lp4k", 'TOP=acc8\nSRCS="acc8.v"\nCLK=clk\nFREQ=48\n'),
                        ("uart", "uart_u1k", 'TOP=uart\nSRCS="uart.v"\nCLK=clk\nFREQ=48\n'),
                        ("rv32i", "rv32i_hx4k", 'TOP=multi_rv\nSRCS="picorv32.v rv32i.v"\nCLK=clk\nTB=lib/tb/tb_multi_rv.v\nFREQ=20\n')):
	d = os.path.join(ROOT, "designs", "lm_%s_lm4k" % name)
	os.makedirs(d, exist_ok=True)
	for fn in os.listdir(os.path.join(ROOT, "designs", src)):
		if fn.endswith(".v"):
			shutil.copy(os.path.join(ROOT, "designs", src, fn), d)
	write_cfg(d, head)
print("ok")
