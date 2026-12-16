#!/usr/bin/env python3
# sim_cells.py <cells_sim.v>   Yosys's iCE40 simulation models with the black boxes of the hard IP replaced by stand-ins,
# printed to stdout. They are not models of the silicon: the functional check (check.sh) simulates the RTL and the
# bitstream with the same stand-ins, so they show that the ports and parameters reach the IP, not what the IP does.
#  - PLL: output clock = reference clock (port B inverted, so that ports A and B can be told apart), LOCK rises after 8
#    reference clock cycles (RESETB high); frequencies and phases are not modelled. SDO = parity of the other inputs.
#  - HFOSC, LFOSC: free-running clocks once powered up and enabled; HFOSC at its real frequency (CLKHF_DIV), TRIM moves it
#    a little, LFOSC much faster than 10 kHz, so that a simulation sees it.
#  - LED, IR and barcode drivers: the pad is low when enabled, with the PWM input high and a current set, otherwise high;
#    the current's value only matters as zero / not zero (the values are compared by equiv_bb.py and tests/hardip/ipcmp.py).
#  - I2C, SPI, LEDDA, IR_IP, I2C_FIFO: "connection" stand-ins with no behaviour of the real block: a state register clocked
#    by the clock port, into which all inputs are folded, and every output a different mix of state and inputs. A lost or
#    swapped port changes the outputs. The core's site parameter (BUS_ADDR74, the low bits of I2C_SLAVE_ADDR) seeds the state.
#  - WARMBOOT, LED_DRV_CUR, the pull-up enables of SB_IO_I3C: no outputs; "HIP <cell> <time> <inputs>" lines in the simulation log on every change.
#  - FILTER_50NS: a wire.
import re, sys

text = open(sys.argv[1]).read()
count = dict()


def ports_of(header):
	"""(direction, name, width) of a module's ANSI port list"""
	out, d, w = [], None, 1
	for tok in re.sub(r"//.*", "", header).replace("(", " ").replace(")", " ").replace(";", " ").split(","):
		m = re.match(r"\s*(?:(input|output|inout)\s+)?(?:\[(\d+):0\]\s+)?(\w+)\s*$", tok)
		if not m:
			continue
		if m.group(1):
			d, w = m.group(1), 1
		if m.group(2):
			w = int(m.group(2)) + 1
		out.append((d, m.group(3), w))
	return out


def one(n):
	return "(%s === 1'b1)" % n


def pll(ports):
	ref = "REFERENCECLK" if any(n == "REFERENCECLK" for _, n, _ in ports) else "PACKAGEPIN"
	lines = ["\t// functional stand-in (scripts/sim_cells.py): output clocks = reference clock",
	         "\treg [3:0] lock_cnt = 0;",
	         "\talways @(posedge %s) if (RESETB === 1'b0) lock_cnt <= 0; else if (lock_cnt != 8) lock_cnt <= lock_cnt + 1;" % ref,
	         "\tassign LOCK = lock_cnt == 8;"]
	for d, n, _ in ports:
		if n.startswith("PLLOUT"):
			lines.append("\tassign %s = %s%s;" % (n, "~" if n.endswith("B") else "", ref))
	ins = ["BYPASS", "LATCHINPUTVALUE", "SDI", "SCLK", "EXTFEEDBACK"] + ["DYNAMICDELAY[%d]" % i for i in range(8)]
	lines.append("\tassign SDO = %s;" % " ^ ".join(one(i) for i in ins))
	return lines


def osc(prefix, half, div=False):
	"""a clock from a delay loop: 8 half periods after power-up, while enabled"""
	c = "CLK%s" % prefix
	lines = ["\t// stand-in (scripts/sim_cells.py)", "\treg r = 1'b0;", "\tinteger up = 0;", "\tassign %s = r;" % c]
	if div:
		lines += ["\treal half = %s * (CLKHF_DIV == \"0b11\" ? 8 : CLKHF_DIV == \"0b10\" ? 4 : CLKHF_DIV == \"0b01\" ? 2 : 1);" % half,
		          "\twire [9:0] t = {%s};" % ", ".join(one("TRIM%d" % i) for i in reversed(range(10))),
		          "\twire [3:0] tn = t[0] + t[1] + t[2] + t[3] + t[4] + t[5] + t[6] + t[7] + t[8] + t[9];",
		          "\talways begin",
		          "\t\t#(half + (TRIM_EN == \"0b1\" ? 0.05 * tn : 0.0));"]
	else:
		lines += ["\talways begin", "\t\t#%s;" % half]
	lines += ["\t\tif (%sPU !== 1'b1) begin up = 0; r = 1'b0; end" % c,
	          "\t\telse if (up < 8) up = up + 1;",
	          "\t\telse if (%sEN === 1'b1) r = ~r;" % c,
	          "\t\telse r = 1'b0;",
	          "\tend"]
	return lines


def led(pads):
	"""pads: (pad, enable expression, pwm port, current parameter, its zero value)"""
	lines = ["\t// stand-in (scripts/sim_cells.py): open drain, low when on"]
	for pad, en, pwm, cur, zero in pads:
		lines.append("\tassign %s = (%s && %s && %s != \"%s\") ? 1'b0 : 1'b1;" % (pad, en, one(pwm), cur, zero))
	return lines


RGB_ZERO = "0b000000"


def rgba(ports):
	en = "%s && %s" % (one("CURREN"), one("RGBLEDEN"))
	return led([("RGB%d" % i, en, "RGB%dPWM" % i, "RGB%d_CURRENT" % i, RGB_ZERO) for i in range(3)])


def rgb(ports):
	return led([("RGB%d" % i, one("RGBLEDEN"), "RGB%dPWM" % i, "RGB%d_CURRENT" % i, RGB_ZERO) for i in range(3)])


def log(cell, names):
	sig = "{%s}" % ", ".join(names)
	return ["\t// stand-in (scripts/sim_cells.py): its inputs in the simulation log",
	        "\treg [%d:0] seen = 0;" % (len(names) - 1),
	        # (known values only: Icarus also runs cells nothing instantiates, with open inputs)
	        "\talways #6.123 if (^%s !== 1'bx && %s !== seen) begin seen = %s; $display(\"HIP %s %%0t %%b\", $time, seen); end" % (sig, sig, sig, cell)]


def connect(ports, clock, seed="32'd0"):
	"""the connection stand-in"""
	ins = [n for d, n, _ in ports if d == "input" and n != clock]
	outs = [n for d, n, _ in ports if d == "output"]
	lines = ["\t// connection stand-in (scripts/sim_cells.py), not a model of the block",
	         "\twire [%d:0] in = {%s};" % (len(ins) - 1, ", ".join(one(i) for i in ins)),
	         "\treg [31:0] st = 32'h9e3779b9 ^ %s;" % seed,
	         "\twire [31:0] fold = %s;" % " ^ ".join("(32'd%d * in[%d])" % (((2 * i + 1) * 0x10001 * 2654435761) & 0xffffffff, i) for i in range(len(ins))),
	         "\talways @(posedge %s) st <= {st[30:0], st[31] ^ st[21] ^ st[1] ^ st[0]} ^ fold;" % clock]
	for k, o in enumerate(outs):
		lines.append("\tassign %s = st[%d] ^ in[%d];" % (o, (k * 7 + 3) % 32, k % len(ins)))
	return lines


# cell -> function(ports) -> lines of the stand-in, for the black boxes in Yosys's library
STANDIN = {
	"SB_HFOSC": lambda p: osc("HF", "10.417", div=True),
	"SB_LFOSC": lambda p: osc("LF", "517.0"),
	"SB_RGBA_DRV": rgba,
	"SB_RGB_DRV": rgb,
	"SB_LED_DRV_CUR": lambda p: ["\tassign LEDPU = EN;"] + log("LED_DRV_CUR", ["EN"]),
	"SB_I2C": lambda p: connect(p, "SBCLKI", "BUS_ADDR74"),
	"SB_SPI": lambda p: connect(p, "SBCLKI", "BUS_ADDR74"),
	"SB_LEDDA_IP": lambda p: connect(p, "LEDDCLK"),
	"SB_FILTER_50NS": lambda p: ["\tassign FILTEROUT = FILTERIN;"],
}
for name in ("CORE", "PAD", "2_PAD", "2F_CORE", "2F_PAD"):
	STANDIN["SB_PLL40_%s" % name] = pll


def replace(m):
	name = m.group(2)
	if name not in STANDIN:
		return m.group(0)
	count[name] = count.get(name, 0) + 1
	return "module %s%s%s%s\nendmodule" % (name, m.group(3), m.group(4), "\n".join(STANDIN[name](ports_of(m.group(3)))))


out = re.sub(r"\(\* blackbox \*\)\s*\n(module (SB_\w+)\s*(\(.*?\);)(.*?)endmodule)", replace, text, flags=re.S)
# SB_WARMBOOT has no outputs; its attribute list differs
out = re.sub(r"\(\* blackbox, keep \*\)\s*\nmodule SB_WARMBOOT \((.*?)\);\s*endmodule",
             lambda m: "module SB_WARMBOOT (%s);\n%s\nendmodule" % (m.group(1), "\n".join(log("WARMBOOT", ["BOOT", "S1", "S0"]))), out, flags=re.S)

# SB_IO_I3C: Yosys's model has no use for the pull-up enables, they only reach the simulation log
out = re.sub(r"(module SB_IO_I3C \(.*?\);)", lambda m: m.group(1) + "\n" + "\n".join(log("IO_I3C", ["PU_ENB", "WEAK_PU_ENB"])), out, count=1, flags=re.S)

# cells Yosys's library lacks (UltraLite and iCE5LP)
EXTRA = """
module SB_IR400_DRV (input CURREN, input IRLEDEN, input IRPWM, output IRLED);
	parameter IR400_CURRENT = "0b00000000";
	parameter CURRENT_MODE = "0b0";
%s
endmodule
module SB_IR500_DRV (input CURREN, input IRLEDEN, input IRPWM, output IRLED1, output IRLED2);
	parameter IR500_CURRENT = "0b000000000000";
	parameter CURRENT_MODE = "0b0";
%s
endmodule
module SB_BARCODE_DRV (input CURREN, input BARCODEEN, input BARCODEPWM, output BARCODE);
	parameter BARCODE_CURRENT = "0b0000";
	parameter CURRENT_MODE = "0b0";
%s
endmodule
module SB_IR_DRV (input IRPU, input IRLEDEN, input IRPWM, output IRLED);
	parameter IR_CURRENT = "0b0000000000";
	parameter CURRENT_MODE = "0b0";
%s
endmodule
""" % ("\n".join(led([("IRLED", one("CURREN") + " && " + one("IRLEDEN"), "IRPWM", "IR400_CURRENT", "0b00000000")])),
       "\n".join(led([("IRLED1", one("CURREN") + " && " + one("IRLEDEN"), "IRPWM", "IR500_CURRENT", "0b000000000000"),
                      ("IRLED2", one("CURREN") + " && " + one("IRLEDEN"), "IRPWM", "IR500_CURRENT", "0b000000000000")])),
       "\n".join(led([("BARCODE", one("CURREN") + " && " + one("BARCODEEN"), "BARCODEPWM", "BARCODE_CURRENT", "0b0000")])),
       "\n".join(led([("IRLED", one("IRLEDEN"), "IRPWM", "IR_CURRENT", "0b0000000000")])))
I2C_FIFO = "input CLKI, input CSI, input WEI, input STBI, input ADRI3, input ADRI2, input ADRI1, input ADRI0, input DATI9, input DATI8, " \
           "input DATI7, input DATI6, input DATI5, input DATI4, input DATI3, input DATI2, input DATI1, input DATI0, input SCLI, input SDAI, " \
           "input FIFORST, output DATO9, output DATO8, output DATO7, output DATO6, output DATO5, output DATO4, output DATO3, output DATO2, " \
           "output DATO1, output DATO0, output ACKO, output I2CIRQ, output I2CWKUP, output SCLO, output SCLOE, output SDAO, output SDAOE, " \
           "output SRWO, output TXFIFOAEMPTY, output TXFIFOEMPTY, output TXFIFOFULL, output RXFIFOAFULL, output RXFIFOFULL, output RXFIFOEMPTY, output MRDCMPL"
IR_IP = "input CLKI, input CSI, input WEI, input EXE, input LEARN, input IRIN, input DENI, input ADRI3, input ADRI2, input ADRI1, input ADRI0, " \
        "input WDATA7, input WDATA6, input WDATA5, input WDATA4, input WDATA3, input WDATA2, input WDATA1, input WDATA0, output IROUT, output BUSY, " \
        "output DRDY, output ERR, output RDATA7, output RDATA6, output RDATA5, output RDATA4, output RDATA3, output RDATA2, output RDATA1, output RDATA0"
EXTRA += "module SB_I2C_FIFO (%s);\n\tparameter I2C_SLAVE_ADDR = \"0b1111100001\";\n%s\nendmodule\n" % (I2C_FIFO, "\n".join(connect(ports_of(I2C_FIFO), "CLKI", "I2C_SLAVE_ADDR[15:0]")))
# iCE5LP: iCEcube2 adds this oscillator on its own, it clocks the flip-flop behind the output enable it gives some output pads
EXTRA += "module SB_SMCCLK (output CLK);\n\treg r = 1'b0;\n\tassign CLK = r;\n\talways begin #3 r = 1'b1; #997 r = 1'b0; end\nendmodule\n"
EXTRA += "module SB_IR_IP (%s);\n%s\nendmodule\n" % (IR_IP, "\n".join(connect(ports_of(IR_IP), "CLKI")))

# the delays of the oscillators and the log are in ns; the rest of the library has no delays
sys.stdout.write("`timescale 1ns / 1ps\n" + out + EXTRA)
sys.stderr.write("sim_cells.py: %d PLL models, stand-ins for %s\n" % (sum(v for k, v in count.items() if "PLL" in k), " ".join(sorted(k for k in count if "PLL" not in k))))
