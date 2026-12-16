#!/usr/bin/env python3
# gen_designs.py [name ...]   writes the hard IP test designs designs/hip_<ip>_<part>/ (Verilog, design.cfg; pins.pcf
# comes from iCEcube2's choice, tests/hardip/ice_ref.sh). Default: all. Existing pins.pcf and iceref/ stay.
# Every design has the same frame: a shift register fed from one input pin drives all inputs of the IP, every output
# of the IP goes into its own position of a signature register that leaves on one pin. So a design needs few pins (it
# fits the 16 and 30 ball packages) and a swapped or lost port changes the trace of the functional check.
import os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# part: nextpnr device, package, iCEcube2 device file, library, part, package, technology
PARTS = {
	"hx1k": ("hx1k", "tq144", "ICE40P01", "ice40HX1K", "iCE40HX1K", "TQ144", "SBTiCE40"),
	"lp1k": ("lp1k", "cm81", "ICE40P01", "ice40LP1K", "iCE40LP1K", "CM81", "SBTiCE40"),
	"lp384": ("lp384", "cm49", "ICE40P03", "ice40LP384", "iCE40LP384", "CM49", "SBTiCE40"),
	"hx4k": ("hx4k", "tq144", "ICE40P08", "ice40HX4KA", "iCE40HX4K", "TQ144", "SBTiCE40"),
	"lp4k": ("lp4k", "cm81", "ICE40P08", "ice40LP8K", "iCE40LP4K", "CM81", "SBTiCE40"),
	"hx8k": ("hx8k", "ct256", "ICE40P08", "ice40HX8K", "iCE40HX8K", "CT256", "SBTiCE40"),
	"lp8k": ("lp8k", "cm81", "ICE40P08", "ice40LP8K", "iCE40LP8K", "CM81", "SBTiCE40"),
	"up5k": ("up5k", "sg48", "ICE40T05", "ice40UP5K", "iCE40UP5K", "SG48", "SBTiCE40UP"),
	"up3k": ("up3k", "uwg30", "ICE40T05", "ice40UP5K", "iCE40UP3K", "UWG30", "SBTiCE40UP"),
	"u1k": ("u1k", "sg48", "ICE40T04", "ice40TH4K", "iCE5LP1K", "SG48", "SBTiCE5LP"),
	"u2k": ("u2k", "sg48", "ICE40T04", "ice40TH4K", "iCE5LP2K", "SG48", "SBTiCE5LP"),
	"u4k": ("u4k", "sg48", "ICE40T04", "ice40TH4K", "iCE5LP4K", "SG48", "SBTiCE5LP"),
	"ul1k": ("ul1k", "cm36a", "ICE40T01", "ice40BT1K", "iCE40UL1K", "CM36A", "SBTiCE40UL"),
	"ul640": ("ul1k", "cm36a", "ICE40T01", "ice40BT1K", "iCE40UL640", "CM36A", "SBTiCE40UL"),
}
ALL = list(PARTS)
ULTRA = ["up5k", "up3k", "u1k", "u2k", "u4k", "ul1k", "ul640"]
UP = ["up5k", "up3k"]
U5LP = ["u1k", "u2k", "u4k"]
UL = ["ul1k", "ul640"]
DIES = ["hx1k", "hx8k", "up5k", "u4k", "ul1k"]	# one part per die with a PLL
CELLS_PRE = 'YOSYS_PRE="read_verilog -lib ../../tests/hardip/cells_extra.v;"	# cells Yosys\'s library lacks'


def conns(prefix, sig, n, base=0):
	"""ports PREFIX<n-1>..PREFIX0 connected to sig[base+n-1]..sig[base]"""
	return ", ".join(".%s%d(%s[%d])" % (prefix, i, sig, base + i) for i in reversed(range(n)))


def design(what, n_sr, n_sig, body, ports="", dom="clk", head="", pre=""):
	"""Verilog of a design: stimulus and signature on clock dom, body between them"""
	shift = "{misr[%d:0], misr[%d]}" % (n_sig - 2, n_sig - 1) if n_sig > 1 else "misr"
	return pre + """// %s
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q%s);
%s	reg [%d:0] sr = 0;
	wire [%d:0] sig;
	reg [%d:0] misr = 0;
	always @(posedge %s) begin
		sr <= rst ? %d'd0 : {sr[%d:0], sin ^ sr[%d]};
		misr <= rst ? %d'd0 : %s ^ sig;
	end
	assign q = misr[%d];
%s
endmodule
""" % (what, ports, head, n_sr - 1, n_sig - 1, n_sig - 1, dom, n_sr, n_sr - 2, n_sr - 1, n_sig, shift, n_sig - 1, body.rstrip("\n"))


# PLL: 48 MHz in, PFD 12 MHz, VCO 768 MHz, 48 MHz out; the same on every part
PLL_DIV = ".DIVR(4'd3), .DIVF(7'd63), .DIVQ(3'd4), .FILTER_RANGE(3'd1)"


def pll_core(part):
	return design("SB_PLL40_CORE, SIMPLE feedback, both outputs used", 8, 3, """
	wire c, lock;
	SB_PLL40_CORE #(.FEEDBACK_PATH("SIMPLE"), .PLLOUT_SELECT("GENCLK"), %s) pll (.REFERENCECLK(clk), .PLLOUTGLOBAL(g), .PLLOUTCORE(c),
		.LOCK(lock), .RESETB(~rst), .BYPASS(1'b0));
	reg [1:0] t = 0;
	always @(posedge c) t <= {t[0], sr[0] ^ t[1]};
	assign sig = {lock, t};
""" % PLL_DIV, dom="g", head="\twire g;\n"), ""


def pll_pad(part):
	return design("SB_PLL40_PAD, half rate output: the reference clock comes from the PLL's own pad", 8, 3, """
	wire c, lock;
	SB_PLL40_PAD #(.FEEDBACK_PATH("SIMPLE"), .PLLOUT_SELECT("GENCLK_HALF"), %s) pll (.PACKAGEPIN(clk), .PLLOUTGLOBAL(g), .PLLOUTCORE(c),
		.LOCK(lock), .RESETB(~rst), .BYPASS(1'b0));
	reg [1:0] t = 0;
	always @(posedge c) t <= {t[0], sr[0] ^ t[1]};
	assign sig = {lock, t};
""" % PLL_DIV, dom="g", head="\twire g;\n"), ""


def pll_2fcore(part):
	return design("SB_PLL40_2F_CORE, PHASE_AND_DELAY feedback, port B the 90 degree shift register output", 8, 5, """
	wire ca, cb, gb, lock;
	SB_PLL40_2F_CORE #(.FEEDBACK_PATH("PHASE_AND_DELAY"), .SHIFTREG_DIV_MODE(1'b0), .PLLOUT_SELECT_PORTA("SHIFTREG_0deg"), .PLLOUT_SELECT_PORTB("SHIFTREG_90deg"),
		.DELAY_ADJUSTMENT_MODE_RELATIVE("FIXED"), .FDA_RELATIVE(4'd5), %s) pll (.REFERENCECLK(clk), .PLLOUTGLOBALA(g), .PLLOUTCOREA(ca), .PLLOUTGLOBALB(gb), .PLLOUTCOREB(cb),
		.LOCK(lock), .RESETB(~rst), .BYPASS(1'b0));
	reg t0 = 0, t1 = 0, t2 = 0, t3 = 0;
	always @(posedge ca) t0 <= sr[0] ^ t1;
	always @(posedge gb) t1 <= sr[1] ^ t2;
	always @(posedge cb) t2 <= sr[2] ^ t0;
	always @(negedge ca) t3 <= sr[3] ^ t2;
	assign sig = {lock, t3, t2, t1, t0};
""" % PLL_DIV, dom="g", head="\twire g;\n"), ""


def pll_2pad(part):
	return design("SB_PLL40_2_PAD, DELAY feedback with a fixed feedback delay: port A the pad's clock, port B the PLL", 8, 4, """
	wire ca, cb, lock;
	SB_PLL40_2_PAD #(.FEEDBACK_PATH("DELAY"), .DELAY_ADJUSTMENT_MODE_FEEDBACK("FIXED"), .FDA_FEEDBACK(4'd9), .PLLOUT_SELECT_PORTB("GENCLK_HALF"), %s) pll (.PACKAGEPIN(clk),
		.PLLOUTGLOBALA(ga), .PLLOUTCOREA(ca), .PLLOUTGLOBALB(g), .PLLOUTCOREB(cb), .LOCK(lock), .RESETB(~rst), .BYPASS(1'b0));
	reg t0 = 0, t1 = 0, t2 = 0;
	always @(posedge ca) t0 <= sr[0] ^ t1;
	always @(posedge ga) t1 <= sr[1] ^ t2;
	always @(posedge cb) t2 <= sr[2] ^ t0;
	assign sig = {lock, t2, t1, t0};
""" % PLL_DIV, dom="g", head="\twire g, ga;\n"), ""


def pll_2fpad(part):
	return design("SB_PLL40_2F_PAD, EXTERNAL feedback from the fabric", 8, 4, """
	wire ca, cb, gb, lock;
	reg fb = 0;
	always @(posedge g) fb <= ~fb;
	SB_PLL40_2F_PAD #(.FEEDBACK_PATH("EXTERNAL"), .PLLOUT_SELECT_PORTA("GENCLK"), .PLLOUT_SELECT_PORTB("GENCLK_HALF"), %s) pll (.PACKAGEPIN(clk), .EXTFEEDBACK(fb),
		.PLLOUTGLOBALA(g), .PLLOUTCOREA(ca), .PLLOUTGLOBALB(gb), .PLLOUTCOREB(cb), .LOCK(lock), .RESETB(~rst), .BYPASS(1'b0));
	reg t0 = 0, t1 = 0, t2 = 0;
	always @(posedge ca) t0 <= sr[0] ^ t1;
	always @(posedge gb) t1 <= sr[1] ^ t2;
	always @(posedge cb) t2 <= sr[2] ^ t0;
	assign sig = {lock, t2, t1, t0};
""" % PLL_DIV, dom="g", head="\twire g;\n"), ""


def pll_dyn(part):
	return design("SB_PLL40_2F_CORE: dynamic delays, BYPASS, LATCHINPUTVALUE and ICEGATE, test ports SDI, SCLK, SDO: every input from the fabric", 16, 6, """
	wire ca, cb, gb, lock, sdo;
	SB_PLL40_2F_CORE #(.FEEDBACK_PATH("DELAY"), .DELAY_ADJUSTMENT_MODE_FEEDBACK("DYNAMIC"), .DELAY_ADJUSTMENT_MODE_RELATIVE("DYNAMIC"), .PLLOUT_SELECT_PORTA("GENCLK"),
		.PLLOUT_SELECT_PORTB("GENCLK_HALF"), .ENABLE_ICEGATE_PORTA(1'b1), .ENABLE_ICEGATE_PORTB(1'b1), .TEST_MODE(1'b1), %s) pll (.REFERENCECLK(clk),
		.PLLOUTGLOBALA(g), .PLLOUTCOREA(ca), .PLLOUTGLOBALB(gb), .PLLOUTCOREB(cb), .DYNAMICDELAY(sr[7:0]), .BYPASS(sr[8]), .LATCHINPUTVALUE(sr[9]),
		.SDI(sr[10]), .SCLK(sr[11]), .SDO(sdo), .LOCK(lock), .RESETB(~rst));
	reg t0 = 0, t1 = 0, t2 = 0;
	always @(posedge ca) t0 <= sr[0] ^ t1;
	always @(posedge gb) t1 <= sr[1] ^ t2;
	always @(posedge cb) t2 <= sr[2] ^ t0;
	assign sig = {sdo, lock, t2, t1, t0, sr[15]};
""" % PLL_DIV, dom="g", head="\twire g;\n"), ""


def pll_two(part):
	return design("two PLLs on one die: SB_PLL40_CORE and SB_PLL40_2F_CORE", 8, 5, """
	wire g1, c1, lock0, ca, lock1;
	SB_PLL40_CORE #(.FEEDBACK_PATH("SIMPLE"), %s) pll0 (.REFERENCECLK(clk), .PLLOUTGLOBAL(g), .PLLOUTCORE(c1), .LOCK(lock0), .RESETB(~rst), .BYPASS(1'b0));
	SB_PLL40_2F_CORE #(.FEEDBACK_PATH("SIMPLE"), .PLLOUT_SELECT_PORTA("GENCLK"), .PLLOUT_SELECT_PORTB("GENCLK_HALF"), %s) pll1 (.REFERENCECLK(clk),
		.PLLOUTGLOBALA(g1), .PLLOUTCOREA(ca), .LOCK(lock1), .RESETB(~rst), .BYPASS(1'b0));
	reg t0 = 0, t1 = 0, t2 = 0;
	always @(posedge c1) t0 <= sr[0] ^ t1;
	always @(posedge g1) t1 <= sr[1] ^ t2;
	always @(posedge ca) t2 <= sr[2] ^ t0;
	assign sig = {lock1, lock0, t2, t1, t0};
""" % (PLL_DIV, PLL_DIV), dom="g", head="\twire g;\n"), ""


def warmboot(part):
	return design("SB_WARMBOOT: BOOT, S1, S0 from the fabric (simulated as a log of the three inputs)", 4, 2, """
	SB_WARMBOOT wb (.BOOT(&sr[3:1]), .S1(sr[1]), .S0(sr[2]));
	assign sig = sr[1:0];
"""), ""


# hip_warmboot's two signature bits cancel, so its trace is constant; its iCEcube2 references stay valid only with that source
def warmboot2(part):
	return design("SB_WARMBOOT: BOOT, S1, S0 from the fabric, with a signature that changes", 4, 2, """
	SB_WARMBOOT wb (.BOOT(&sr[3:1]), .S1(sr[1]), .S0(sr[2]));
	assign sig = {sr[3], sr[0]};
"""), ""


def gb(part):
	return design("global buffers: SB_GB_IO on the clock pad and on a data pad, SB_GB on a divided clock and on a reset from the fabric", 6, 6, """
	wire clk_d, rst_g, gin_g, gin_d;
	SB_GB_IO #(.PIN_TYPE(6'b000001)) io0 (.PACKAGE_PIN(clk), .GLOBAL_BUFFER_OUTPUT(clk_g));
	SB_GB_IO #(.PIN_TYPE(6'b000001)) io1 (.PACKAGE_PIN(gin), .GLOBAL_BUFFER_OUTPUT(gin_g), .D_IN_0(gin_d));
	reg div = 0;
	always @(posedge clk_g) div <= ~div;
	SB_GB gdiv (.USER_SIGNAL_TO_GLOBAL_BUFFER(div), .GLOBAL_BUFFER_OUTPUT(clk_d));
	reg rr = 0;	// the reset changes only when the divided clock falls: no race between the two in a zero-delay simulation
	always @(posedge clk_g) if (div) rr <= sr[5] & sr[4];
	SB_GB grst (.USER_SIGNAL_TO_GLOBAL_BUFFER(rr), .GLOBAL_BUFFER_OUTPUT(rst_g));
	reg [2:0] c = 0;
	always @(posedge clk_d, posedge rst_g) if (rst_g) c <= 0; else c <= c + 1;
	reg [1:0] e = 0;
	always @(posedge clk_g) if (gin_g) e <= e + 1;
	assign sig = {e, c, gin_d};
""", dom="clk_g", head="\twire clk_g;\n", ports=", input gin"), ""


def osc(part, hfdiv="0b00", fabric=False, trim=False, lf=True, trimpar=""):
	attr = "(* ROUTE_THROUGH_FABRIC=1 *) " if fabric else ""
	tr = ""
	par = '.CLKHF_DIV("%s")' % hfdiv
	if trim:
		par += trimpar
		tr = conns("TRIM", "sr", 10, 2) + ", "
	what = "SB_HFOSC (divider %s%s%s)%s, enables from the fabric, a counter in each oscillator's domain" % (hfdiv,
		", through the fabric" if fabric else "", ", trim inputs from the fabric" if trim else "",
		" and SB_LFOSC" if lf else "")
	lfo = """
	wire lf;
	%sSB_LFOSC lfosc (.CLKLFPU(pu), .CLKLFEN(en), .CLKLF(lf));
	reg [1:0] lc = 0;
	always @(posedge lf) lc <= lc + 1;""" % attr if lf else ""
	return design(what, 12, 5 if lf else 3, """
	reg [8:0] t = 0;
	reg pu = 0, en = 0;
	always @(posedge clk) begin
		t <= rst ? 9'd0 : t + 1;
		pu <= ~rst & (pu | (&t[3:0]));	// with a reset: Synplify ignores initial values, a flip-flop that is only ever set becomes constant 1
		en <= ~rst & pu & ~&t[8:7];
	end
	wire hf;
	%sSB_HFOSC #(%s) hfosc (%s.CLKHFPU(pu), .CLKHFEN(en), .CLKHF(hf));
	reg [3:0] hc = 0;
	always @(posedge hf) hc <= hc + 1;%s
	assign sig = {%shc[3:2], sr[11]};
""" % (attr, par, tr, lfo, "lc, " if lf else "")), ""


def rgba(part, mode="0b0"):
	return design("SB_RGBA_DRV, CURRENT_MODE %s, a different current on each pad" % mode, 5, 1, """
	SB_RGBA_DRV #(.CURRENT_MODE("%s"), .RGB0_CURRENT("0b000001"), .RGB1_CURRENT("0b000011"), .RGB2_CURRENT("0b000111")) drv (.CURREN(sr[4]), .RGBLEDEN(sr[3]),
		.RGB0PWM(sr[0]), .RGB1PWM(sr[1]), .RGB2PWM(sr[2]), .RGB0(rgb0), .RGB1(rgb1), .RGB2(rgb2));
	assign sig = sr[4];
""" % mode, ports=", output rgb0, output rgb1, output rgb2"), ""


def rgb(part):
	return design("SB_LED_DRV_CUR and SB_RGB_DRV, a different current on each pad (iCEcube2's SB_RGB_DRV has no CURRENT_MODE)", 5, 1, """
	wire pu;
	SB_LED_DRV_CUR cur (.EN(sr[4]), .LEDPU(pu));
	SB_RGB_DRV #(.RGB0_CURRENT("0b000001"), .RGB1_CURRENT("0b000011"), .RGB2_CURRENT("0b000111")) drv (.RGBPU(pu), .RGBLEDEN(sr[3]),
		.RGB0PWM(sr[0]), .RGB1PWM(sr[1]), .RGB2PWM(sr[2]), .RGB0(rgb0), .RGB1(rgb1), .RGB2(rgb2));
	assign sig = sr[4];
""", ports=", output rgb0, output rgb1, output rgb2"), ""


def irdrv(part, current="0b0000000011"):
	return design("SB_LED_DRV_CUR and SB_IR_DRV", 3, 1, """
	wire pu;
	SB_LED_DRV_CUR cur (.EN(sr[2]), .LEDPU(pu));
	SB_IR_DRV #(.IR_CURRENT("%s")) drv (.IRPU(pu), .IRLEDEN(sr[1]), .IRPWM(sr[0]), .IRLED(irled));
	assign sig = sr[2];
""" % current, ports=", output irled"), CELLS_PRE


def ir400(part):
	return design("SB_IR400_DRV", 3, 1, """
	SB_IR400_DRV #(.IR400_CURRENT("0b00000011")) drv (.CURREN(sr[2]), .IRLEDEN(sr[1]), .IRPWM(sr[0]), .IRLED(irled));
	assign sig = sr[2];
""", ports=", output irled"), CELLS_PRE


def ir500(part):
	return design("SB_IR500_DRV: both LED outputs", 3, 1, """
	SB_IR500_DRV #(.IR500_CURRENT("0b000000111111"), .CURRENT_MODE("0b1")) drv (.CURREN(sr[2]), .IRLEDEN(sr[1]), .IRPWM(sr[0]), .IRLED1(irled1), .IRLED2(irled2));
	assign sig = sr[2];
""", ports=", output irled1, output irled2"), CELLS_PRE


def barcode(part):
	return design("SB_BARCODE_DRV", 3, 1, """
	SB_BARCODE_DRV #(.BARCODE_CURRENT("0b0011"), .CURRENT_MODE("0b1")) drv (.CURREN(sr[2]), .BARCODEEN(sr[1]), .BARCODEPWM(sr[0]), .BARCODE(bc));
	assign sig = sr[2];
""", ports=", output bc"), CELLS_PRE


def ledda(part):
	return design("SB_LEDDA_IP, every input from the fabric, its PWM outputs into the RGB driver and the signature", 16, 4, """
	wire [2:0] pwm;
	wire on;
	SB_LEDDA_IP led (.LEDDCS(sr[0]), .LEDDCLK(clk), %s, %s, .LEDDDEN(sr[13]), .LEDDEXE(sr[14]),
		.PWMOUT0(pwm[0]), .PWMOUT1(pwm[1]), .PWMOUT2(pwm[2]), .LEDDON(on));
	SB_RGBA_DRV #(.CURRENT_MODE("0b1"), .RGB0_CURRENT("0b000001"), .RGB1_CURRENT("0b000011"), .RGB2_CURRENT("0b000111")) drv (.CURREN(1'b1), .RGBLEDEN(sr[15]),
		.RGB0PWM(pwm[0]), .RGB1PWM(pwm[1]), .RGB2PWM(pwm[2]), .RGB0(rgb0), .RGB1(rgb1), .RGB2(rgb2));
	assign sig = {on, pwm};
""" % (conns("LEDDDAT", "sr", 8, 1), conns("LEDDADDR", "sr", 4, 9)), ports=", output rgb0, output rgb1, output rgb2"), ""


def i2c_core(i, ba, n, attr="", site=0):
	return """	%sSB_I2C #(.I2C_SLAVE_INIT_ADDR("0b11111000%s"), .BUS_ADDR74("%s")) i2c%d (.SBCLKI(clk), .SBRWI(sr[%d]), .SBSTBI(sr[%d]), %s, %s,
		.SCLI(sr[%d]), .SDAI(sr[%d]), %s,
		.SBACKO(sig[%d]), .I2CIRQ(sig[%d]), .I2CWKUP(sig[%d]), .SCLO(sig[%d]), .SCLOE(sig[%d]), .SDAO(sig[%d]), .SDAOE(sig[%d]));
""" % (attr, ("01", "10")[site], ba, i, n, n + 1, conns("SBADRI", "sr", 8, n + 2), conns("SBDATI", "sr", 8, n + 10), n + 18, n + 19, conns("SBDATO", "sig", 8, i * 15),
	   i * 15 + 8, i * 15 + 9, i * 15 + 10, i * 15 + 11, i * 15 + 12, i * 15 + 13, i * 15 + 14)


def i2c(part, attr="", cores=(0, 1)):
	what = "%s, every input from the fabric%s" % ("both SB_I2C cores" if len(cores) == 2 else "SB_I2C core %d" % cores[0], (", SDA delays " + ("on" if "= 1" in attr else "off")) if attr else "")
	body = "".join(i2c_core(k, ("0b0001", "0b0011")[c], k * 3, attr, c) for k, c in enumerate(cores))
	return design(what, 18 + 3 * len(cores), 15 * len(cores), body), ""


def spi_core(i, ba, n):
	return """	SB_SPI #(.BUS_ADDR74("%s")) spi%d (.SBCLKI(clk), .SBRWI(sr[%d]), .SBSTBI(sr[%d]), %s, %s,
		.MI(sr[%d]), .SI(sr[%d]), .SCKI(sr[%d]), .SCSNI(sr[%d]), %s,
		.SBACKO(sig[%d]), .SPIIRQ(sig[%d]), .SPIWKUP(sig[%d]), .SO(sig[%d]), .SOE(sig[%d]), .MO(sig[%d]), .MOE(sig[%d]), .SCKO(sig[%d]), .SCKOE(sig[%d]),
		%s, %s);
""" % (ba, i, n, n + 1, conns("SBADRI", "sr", 8, n + 2), conns("SBDATI", "sr", 8, n + 10), n + 18, n + 19, n + 20, n + 21, conns("SBDATO", "sig", 8, i * 25),
	   i * 25 + 8, i * 25 + 9, i * 25 + 10, i * 25 + 11, i * 25 + 12, i * 25 + 13, i * 25 + 14, i * 25 + 15, i * 25 + 16,
	   conns("MCSNO", "sig", 4, i * 25 + 17), conns("MCSNOE", "sig", 4, i * 25 + 21))


def spi(part, cores=(0, 1)):
	what = "%s, every input from the fabric" % ("both SB_SPI cores" if len(cores) == 2 else "SB_SPI core %d" % cores[0])
	body = "".join(spi_core(k, ("0b0000", "0b0010")[c], k * 3) for k, c in enumerate(cores))
	return design(what, 23 + 3 * len(cores), 25 * len(cores), body), ""


def i2c_fifo(part, cores=(0, 1)):
	def core(i, addr, n):
		return """	SB_I2C_FIFO #(.I2C_SLAVE_ADDR("%s")) i2c%d (.CLKI(clk), .CSI(sr[%d]), .WEI(sr[%d]), .STBI(sr[%d]), %s, %s, .SCLI(sr[%d]), .SDAI(sr[%d]), .FIFORST(sr[%d]),
		%s, .ACKO(sig[%d]), .I2CIRQ(sig[%d]), .I2CWKUP(sig[%d]), .SCLO(sig[%d]), .SCLOE(sig[%d]), .SDAO(sig[%d]), .SDAOE(sig[%d]), .SRWO(sig[%d]),
		.TXFIFOAEMPTY(sig[%d]), .TXFIFOEMPTY(sig[%d]), .TXFIFOFULL(sig[%d]), .RXFIFOAFULL(sig[%d]), .RXFIFOFULL(sig[%d]), .RXFIFOEMPTY(sig[%d]), .MRDCMPL(sig[%d]));
""" % ((addr, i, n, n + 1, n + 2, conns("ADRI", "sr", 4, n + 3), conns("DATI", "sr", 10, n + 7), n + 17, n + 18, n + 19, conns("DATO", "sig", 10, i * 25)) +
		   tuple(i * 25 + 10 + k for k in range(15)))
	what = "%s, every input from the fabric" % ("both SB_I2C_FIFO cores" if len(cores) == 2 else "SB_I2C_FIFO core %d" % cores[0])
	body = "".join(core(k, ("0b1111100001", "0b1111100010")[c], k * 3) for k, c in enumerate(cores))
	return design(what, 22 + 3 * len(cores), 25 * len(cores), body), CELLS_PRE


def ir_ip(part):
	return design("SB_IR_IP, every input from the fabric", 18, 12, """
	SB_IR_IP ir (.CLKI(clk), .CSI(sr[0]), .WEI(sr[1]), .EXE(sr[2]), .LEARN(sr[3]), .IRIN(sr[4]), .DENI(sr[5]), %s, %s,
		.IROUT(sig[0]), .BUSY(sig[1]), .DRDY(sig[2]), .ERR(sig[3]), %s);
""" % (conns("ADRI", "sr", 4, 6), conns("WDATA", "sr", 8, 10), conns("RDATA", "sig", 8, 4))), CELLS_PRE


def spram(part):
	def inst(i, adr):
		return """	SB_SPRAM256KA ram%d (.ADDRESS(%s), .DATAIN({d[%d:0], d[15:%d]}), .MASKWREN(sr[3:0] | 4'd%d), .WREN(we), .CHIPSELECT(cs%s), .CLOCK(clk),
		.STANDBY(sb & sr[%d]), .SLEEP(sl & sr[%d]), .POWEROFF(po | sr[%d]), .DATAOUT(sig[%d:%d]));
""" % (i, adr, i, i + 1, 1 << i, "" if i == 0 else " | sr[%d]" % i, 4 + i, 8 + i, 12 + i, i * 16 + 15, i * 16)
	return design("all four SB_SPRAM256KA: written at a counter's address, read back 5 addresses behind it", 16, 64, """
	reg [14:0] cnt = 0;
	always @(posedge clk) cnt <= cnt + 1;
	wire we = cnt[0];
	wire [13:0] a = we ? cnt[14:1] : cnt[14:1] - 14'd5;
	wire [15:0] d = sr ^ cnt[14:0];
	wire cs = ~&cnt[8:5];
	wire sb = &cnt[14:11];
	wire sl = &cnt[14:12] & ~cnt[11];
	wire po = ~(&cnt[14:12] & cnt[11:10] == 2'b01);
""" + inst(0, "a") + inst(1, "a ^ 14'h1555") + inst(2, "~a") + inst(3, "{a[6:0], a[13:7]}")), ""


# hip_spram reads addresses and nibbles it has not written: unknown in simulation, so the signature is unknown from then on. Its iCEcube2
# references stay valid only with that source. Here each address gets a full write, a masked write, then two reads.
def spram2(part):
	def inst(i, adr):
		return """	SB_SPRAM256KA ram%d (.ADDRESS(%s), .DATAIN({d[%d:0], d[15:%d]}), .MASKWREN(full ? 4'hf : sr[3:0]), .WREN(we), .CHIPSELECT(cs | sr[%d]), .CLOCK(clk),
		.STANDBY(sb & sr[%d]), .SLEEP(sl & sr[%d]), .POWEROFF(po | sr[%d]), .DATAOUT(o[%d:%d]));
""" % (i, adr, i, i + 1, i, 4 + i, 8 + i, 12 + i, i * 16 + 15, i * 16)
	return design("all four SB_SPRAM256KA: each address written in full, written under a mask, read twice; the output after a read in the signature", 16, 64, """
	wire [63:0] o;
	reg [14:0] cnt = 0;
	always @(posedge clk) cnt <= cnt + 1;
	wire we = ~cnt[1];
	wire full = ~|cnt[1:0];
	wire cs = cnt[1:0] != 2'b01;
	assign sig = &cnt[1:0] ? o : 64'd0;	// the simulation model's output is unknown after a write
	wire [12:0] a = cnt[14:2];
	wire [15:0] d = sr ^ cnt[14:0];
	wire sb = &cnt[14:11];
	wire sl = &cnt[14:12] & ~cnt[11];
	wire po = ~(&cnt[14:12] & cnt[11:10] == 2'b01);
""" + inst(0, "{1'b0, a}") + inst(1, "{1'b1, a}") + inst(2, "{~a, 1'b0}") + inst(3, "{a[6:0], a[12:7], 1'b1}")), ""


def iood(part):
	return design("SB_IO_OD on an LED pad", 2, 1, """
	SB_IO_OD #(.PIN_TYPE(6'b011001)) od (.PACKAGEPIN(led), .DOUT0(sr[0]));
	assign sig = sr[1];
""", ports=", output led"), ""


def i3c(part, res="", pull=0, weak=0):
	attr = '(* PULLUP_RESISTOR = "%s" *) ' % res if res else ""
	pu = ".PULLUP(1'b%d), .WEAK_PULLUP(1'b%d)" % (pull, weak)
	return design("SB_IO_I3C on both I3C pads: tristate output, pull-up enables from the fabric, PULLUP %d, WEAK_PULLUP %d%s" % (pull, weak, ", resistor " + res if res else ""), 6, 2, """
	wire [1:0] d;
	%sSB_IO_I3C #(.PIN_TYPE(6'b101001), %s) p0 (.PACKAGE_PIN(i3c0), .OUTPUT_ENABLE(sr[1]), .D_OUT_0(sr[0]), .D_IN_0(d[0]), .PU_ENB(sr[4]), .WEAK_PU_ENB(sr[5]));
	%sSB_IO_I3C #(.PIN_TYPE(6'b101001), %s) p1 (.PACKAGE_PIN(i3c1), .OUTPUT_ENABLE(sr[3]), .D_OUT_0(sr[2]), .D_IN_0(d[1]), .PU_ENB(sr[5]), .WEAK_PU_ENB(sr[4]));
	assign sig = d & {sr[3], sr[1]};	// an open pad reads x: only while its output is enabled
""" % (attr, pu, attr, pu), ports=", inout i3c0, inout i3c1"), ""


def pads_i2c(part, site):
	return design("SB_I2C core %d with its SCL and SDA on tristate pads" % site, 21, 12, """
	wire scli, sdai, sclo, scloe, sdao, sdaoe;
	SB_IO #(.PIN_TYPE(6'b101001), .PULLUP(1'b0)) pscl (.PACKAGE_PIN(scl), .OUTPUT_ENABLE(scloe), .D_OUT_0(sclo), .D_IN_0(scli));
	SB_IO #(.PIN_TYPE(6'b101001), .PULLUP(1'b0)) psda (.PACKAGE_PIN(sda), .OUTPUT_ENABLE(sdaoe), .D_OUT_0(sdao), .D_IN_0(sdai));
	SB_I2C #(.I2C_SLAVE_INIT_ADDR("%s"), .BUS_ADDR74("%s")) i2c0 (.SBCLKI(clk), .SBRWI(sr[0]), .SBSTBI(sr[1]), %s, %s, .SCLI(scli), .SDAI(sdai), %s,
		.SBACKO(sig[8]), .I2CIRQ(sig[9]), .I2CWKUP(sig[10]), .SCLO(sclo), .SCLOE(scloe), .SDAO(sdao), .SDAOE(sdaoe));
	assign sig[11] = sclo ^ scloe ^ sdao ^ sdaoe;
""" % (("0b1111100001", "0b1111100010")[site], ("0b0001", "0b0011")[site], conns("SBADRI", "sr", 8, 2), conns("SBDATI", "sr", 8, 10), conns("SBDATO", "sig", 8)), ports=", inout scl, inout sda"), ""


def pads_spi(part, site):
	return design("SB_SPI core %d with SO, MO, SCK and one chip select on tristate pads, MI and SCSN on input pads" % site, 19, 13, """
	wire so, soe, mo, moe, scko, sckoe, scki, cs, csoe, si, mi;
	SB_IO #(.PIN_TYPE(6'b101001)) pmo (.PACKAGE_PIN(mosi), .OUTPUT_ENABLE(moe), .D_OUT_0(mo), .D_IN_0(si));
	SB_IO #(.PIN_TYPE(6'b101001)) pso (.PACKAGE_PIN(miso), .OUTPUT_ENABLE(soe), .D_OUT_0(so), .D_IN_0(mi));
	SB_IO #(.PIN_TYPE(6'b101001)) psck (.PACKAGE_PIN(sck), .OUTPUT_ENABLE(sckoe), .D_OUT_0(scko), .D_IN_0(scki));
	SB_IO #(.PIN_TYPE(6'b011001)) pcs (.PACKAGE_PIN(csn), .D_OUT_0(cs));
	SB_SPI #(.BUS_ADDR74("%s")) spi0 (.SBCLKI(clk), .SBRWI(sr[0]), .SBSTBI(sr[1]), %s, %s, .MI(mi), .SI(si), .SCKI(scki), .SCSNI(scsn), %s,
		.SBACKO(sig[8]), .SPIIRQ(sig[9]), .SPIWKUP(sig[10]), .SO(so), .SOE(soe), .MO(mo), .MOE(moe), .SCKO(scko), .SCKOE(sckoe), .MCSNO0(cs), .MCSNOE0(csoe));
	assign sig[12:11] = {so ^ soe ^ mo ^ moe, scko ^ sckoe ^ cs ^ csoe};
""" % (("0b0000", "0b0010")[site], conns("SBADRI", "sr", 8, 2), conns("SBDATI", "sr", 8, 10), conns("SBDATO", "sig", 8)),
		ports=", inout mosi, inout miso, inout sck, output csn, input scsn"), ""


def filt(part):
	# not sr[0], sr[1] on a 2-bit stimulus: sr[1] is sr[0] one cycle later, the signature's shift cancels it and q stays 0
	return design("both SB_FILTER_50NS", 3, 2, """
	SB_FILTER_50NS f0 (.FILTERIN(sr[0]), .FILTEROUT(sig[0]));
	SB_FILTER_50NS f1 (.FILTERIN(sr[2]), .FILTEROUT(sig[1]));
"""), ""


def smcclk(part):
	return design("SB_SMCCLK: a counter in its domain, sampled into the signature", 3, 2, """
	wire c;
	SB_SMCCLK s (.CLK(c));
	reg [1:0] n = 0;
	always @(posedge c) n <= n + 1;
	reg t = 0;
	always @(posedge clk) t <= n[1];
	assign sig = {t ^ sr[2], sr[0]};
"""), CELLS_PRE


# the enables also on during reset: a register still unknown when reset ends would stay in the signature for good
def mac(part):
	return design("two SB_MAC16: 16x16 multiplier with registers, two 8x8 multipliers with add and subtract", 64, 64, """
	SB_MAC16 #(.A_REG(1'b1), .B_REG(1'b1), .PIPELINE_16x16_MULT_REG2(1'b1), .TOPOUTPUT_SELECT(2'b11), .BOTOUTPUT_SELECT(2'b11), .A_SIGNED(1'b1), .B_SIGNED(1'b0))
		m0 (.CLK(clk), .CE(sr[63] | rst), .A(sr[15:0]), .B(sr[31:16]), .C(16'd0), .D(16'd0), .ADDSUBTOP(1'b0), .ADDSUBBOT(1'b0), .AHOLD(1'b0), .BHOLD(1'b0), .CHOLD(1'b0), .DHOLD(1'b0), .IRSTTOP(1'b0), .IRSTBOT(1'b0), .ORSTTOP(1'b0), .ORSTBOT(1'b0), .OLOADTOP(1'b0), .OLOADBOT(1'b0), .OHOLDTOP(1'b0), .OHOLDBOT(1'b0), .CI(1'b0), .ACCUMCI(1'b0), .SIGNEXTIN(1'b0), .O(sig[31:0]));
	SB_MAC16 #(.TOP_8x8_MULT_REG(1'b1), .BOT_8x8_MULT_REG(1'b1), .TOPADDSUB_UPPERINPUT(1'b1), .TOPADDSUB_LOWERINPUT(2'b10), .BOTADDSUB_UPPERINPUT(1'b1), .BOTADDSUB_LOWERINPUT(2'b10), .TOPOUTPUT_SELECT(2'b00),
		.BOTOUTPUT_SELECT(2'b00), .MODE_8x8(1'b1), .BOTADDSUB_CARRYSELECT(2'b00), .TOPADDSUB_CARRYSELECT(2'b00))
		m1 (.CLK(clk), .CE(sr[62] | rst), .A(sr[47:32]), .B(sr[61:46]), .C(sr[15:0]), .D(sr[31:16]), .ADDSUBTOP(sr[60]), .ADDSUBBOT(sr[59]), .AHOLD(1'b0), .BHOLD(1'b0), .CHOLD(1'b0), .DHOLD(1'b0), .IRSTTOP(1'b0), .IRSTBOT(1'b0), .ORSTTOP(1'b0), .ORSTBOT(1'b0), .OLOADTOP(1'b0), .OLOADBOT(1'b0), .OHOLDTOP(1'b0), .OHOLDBOT(1'b0), .CI(1'b0), .ACCUMCI(1'b0), .SIGNEXTIN(1'b0), .O(sig[63:32]));
"""), ""


def ram(part, neg=True):
	cells = []
	for i, (cell, wclk, rclk, w, r) in enumerate((("SB_RAM40_4K", "WCLK", "RCLK", 0, 0), ("SB_RAM40_4KNR", "WCLK", "RCLKN", 1, 1),
	                                              ("SB_RAM40_4KNW", "WCLKN", "RCLK", 2, 2), ("SB_RAM40_4KNRNW", "WCLKN", "RCLKN", 3, 3))):
		if not neg:
			cell, wclk, rclk = "SB_RAM40_4K", "WCLK", "RCLK"
		cells.append("""	%s #(.WRITE_MODE(%d), .READ_MODE(%d)) ram%d (.RDATA(sig[%d:%d]), .RADDR(sr[%d:%d]), .%s(clk), .RCLKE(sr[%d] | rst), .RE(sr[%d] | rst),
		.WADDR(sr[%d:%d]), .%s(clk), .WCLKE(sr[%d]), .WE(sr[%d]), .WDATA(sr[%d:%d]), .MASK(sr[%d:%d]));
""" % (cell, w, r, i, i * 16 + 15, i * 16, i + 10, i, rclk, i + 11, i + 12, i + 25, i + 15, wclk, i + 26, i + 27, i + 43, i + 28, i + 59, i + 44))
	return design("every SB_RAM40_4K variant, each in another mode of width", 64, 64, "".join(cells)), ""


GEN = {}
PINS = {}	# designs whose pins are chosen here, not by iCEcube2
BORROW = {"hip_filter_up3k": "hip_i2c_up3k", "hip_filter_up5k": "hip_i2c_up5k", "hip_hftrim_up5k": "hip_i2c_up5k", "hip_hftrimen_up5k": "hip_i2c_up5k",
          "hip_i2c_u1k": "hip_hfdiv_u1k", "hip_spi_u1k": "hip_hfdiv_u1k", "hip_i2cfifo_ul640": "hip_i2cfifo0_ul640", "hip_pll_ul640": "hip_iood_ul640",
          "hip_warmboot_lp384": "hip_gb_lp384"}
# the IR pad (21,21,0) of the iCE5LP is not bonded in SG48 (iCEcube2: E2803): these on CM36, where it is (ball A1)
PKG = {"hip_irdrv%s_%s" % (v, p): ("cm36", "CM36") for v in ("", "2", "3", "4", "5", "6") for p in ("u1k", "u2k", "u4k")}


def add(name, part, fn, *a, **k):
	GEN["hip_%s_%s" % (name, part)] = (part, fn, a, k)


for p in ALL:
	add("warmboot", p, warmboot)
	add("warmboot2", p, warmboot2)
	BORROW["hip_warmboot2_%s" % p] = "hip_warmboot_%s" % p
	add("gb", p, gb)
	if p != "lp384":
		add("pll", p, pll_core)
for p in DIES + ["hx4k", "lp8k", "up3k"]:
	add("pllpad", p, pll_pad)
	add("pll2fcore", p, pll_2fcore)
	add("pll2pad", p, pll_2pad)
	add("pll2fpad", p, pll_2fpad)
for p in DIES:
	add("plldyn", p, pll_dyn)
add("pll2x", "hx8k", pll_two)
# iCE5LP: the global network of each global pad, from a fixed pin for the second SB_GB_IO
for pin in (20, 35, 37):	# 23, 39: refused by iCEcube2 (E2792, SB_IO_OD location)
	add("gbpad%d" % pin, "u4k", gb)
	PINS["hip_gbpad%d_u4k" % pin] = "set_io rst 26\nset_io sin 27\nset_io q 28\nset_io clk 44\nset_io gin %d\n" % pin
for p in ULTRA:
	add("osc", p, osc)
for p, v in (("up5k", UP), ("u4k", U5LP), ("ul1k", UL)):
	for q in v:
		add("hfdiv", q, osc, hfdiv="0b10", lf=False)
	add("oscfab", p, osc, hfdiv="0b01", fabric=True)
	add("hfdiv3", p, osc, hfdiv="0b11", lf=False)
add("hftrim", "up5k", osc, trim=True, lf=False)		# iCEcube2 knows no parameter TRIM_EN
add("hftrimen", "up5k", osc, trim=True, lf=False, trimpar=', .TRIM_EN("0b1")')
for p in UP + UL:
	add("rgba", p, rgba)
	add("rgbam1", p, rgba, mode="0b1")
	add("ledda", p, ledda)
for p in U5LP:
	add("rgb", p, rgb)
	add("irdrv", p, irdrv)
# the other current bits, against iCEcube2 (which takes only thermometer codes)
add("irdrv2", "u4k", irdrv, current="0b0000001111")
add("irdrv3", "u4k", irdrv, current="0b0000111111")
add("irdrv5", "u4k", irdrv, current="0b0011111111")
add("irdrv6", "u4k", irdrv, current="0b0000000001")
add("irdrv4", "u4k", irdrv, current="0b1111111111")
for p in UP + U5LP:
	add("i2c", p, i2c)
	add("spi", p, spi)
	add("i2c0", p, i2c, cores=(0,))
	add("i2c1", p, i2c, cores=(1,))
	add("spi0", p, spi, cores=(0,))
	add("spi1", p, spi, cores=(1,))
for p in UP + ["u4k"]:
	add("i2cnodly", p, i2c, attr="(* SDA_INPUT_DELAYED = 0, SDA_OUTPUT_DELAYED = 0 *) ")
	add("i2cdly", p, i2c, attr="(* SDA_INPUT_DELAYED = 1, SDA_OUTPUT_DELAYED = 1 *) ")
for p, s in (("up5k", 0), ("up3k", 0), ("u4k", 0), ("up5k", 1), ("u4k", 1), ("u1k", 1)):
	add("i2cpads%d" % s, p, pads_i2c, site=s)
	add("spipads%d" % s, p, pads_spi, site=s)
for p in UL:
	add("i2cfifo", p, i2c_fifo)
	add("i2cfifo0", p, i2c_fifo, cores=(0,))
	add("i2cfifo1", p, i2c_fifo, cores=(1,))
	add("irip", p, ir_ip)
	add("ir400", p, ir400)
	add("ir500", p, ir500)
	add("barcode", p, barcode)
for p in UP:
	add("spram", p, spram)
	add("spram2", p, spram2)
	BORROW["hip_spram2_%s" % p] = "hip_spram_%s" % p
	add("i3c", p, i3c)
	add("i3cpu", p, i3c, res="3P3K", pull=1, weak=1)
	add("filter", p, filt)
# the settings of the pull-ups, each on one part (the two UltraPlus are the same die)
add("i3cweak", "up5k", i3c, weak=1)
add("i3cweak3", "up5k", i3c, res="3P3K", weak=1)
add("i3cpull3", "up5k", i3c, res="3P3K", pull=1)
add("i3cpull6", "up5k", i3c, res="6P8K", pull=1)
add("i3cpull10", "up5k", i3c, res="10K", pull=1, weak=1)
for p in UP + U5LP + UL:
	add("iood", p, iood)


# no iCEcube2 reference for these (no new vendor runs): the pins of hip_gb on the same part
for p in U5LP:
	add("smcclk", p, smcclk)
	BORROW["hip_smcclk_%s" % p] = "hip_gb_%s" % p
for p in U5LP + UP:
	add("mac", p, mac)
	BORROW["hip_mac_%s" % p] = "hip_gb_%s" % p
for p in ALL:
	if p != "lp384":
		add("ram", p, ram)
		BORROW["hip_ram_%s" % p] = "hip_gb_%s" % p
# the same modes with positive clocks, which do not depend on where a die holds the polarity
for p in U5LP + UP:
	add("rampos", p, ram, neg=False)
	BORROW["hip_rampos_%s" % p] = "hip_gb_%s" % p


def write(name):
	part, fn, a, k = GEN[name]
	dev, pkg, idev, ilib, ipart, ipkg, itech = PARTS[part]
	pkg, ipkg = PKG.get(name, (pkg, ipkg))
	src, extra = fn(part, *a, **k)
	d = os.path.join(ROOT, "designs", name)
	os.makedirs(d, exist_ok=True)
	with open(os.path.join(d, "hip.v"), "w", newline="\n") as f:
		f.write(src)
	with open(os.path.join(d, "design.cfg"), "w", newline="\n") as f:
		f.write("""TOP=hip
SRCS="hip.v"
CLK=clk
DEVICE=%s
PACKAGE=%s
FREQ=48
ICE_DEV=%s.dev
ICE_LIB=%s.lib
ICE_PART=%s
ICE_PKG=%s
ICE_TECH=%s
""" % (dev, pkg, idev, ilib, ipart, ipkg, itech))
		if extra:
			f.write(extra + "\n")
	if name in PINS:
		with open(os.path.join(d, "pins.pcf"), "w", newline="\n") as f:
			f.write(PINS[name])


if __name__ == "__main__":
	names = sys.argv[1:] or sorted(GEN)
	if names == ["-l"]:
		print("\n".join(sorted(GEN)))
		sys.exit(0)
	for n in names:
		write(n)
	# iCEcube2 refuses these, so it chooses no pins: for the open flow the pins of a design with the same frame on the same package
	for n, sib in BORROW.items():
		p = os.path.join(ROOT, "designs", n, "pins.pcf")
		q = os.path.join(ROOT, "designs", sib, "pins.pcf")
		if n in GEN and not os.path.exists(p) and os.path.exists(q):
			ports = re.findall(r"(?:input|output|inout)\s+(\w+)", re.search(r"module hip \((.*?)\);", open(os.path.join(ROOT, "designs", n, "hip.v")).read()).group(1))
			with open(p, "w", newline="\n") as f:
				f.writelines(l for l in open(q).read().splitlines(True) if l.split()[1] in ports)
	print("%d designs" % len(names))
