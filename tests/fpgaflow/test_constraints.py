#!/usr/bin/env python3
# test_constraints.py   tests of lib/fpgaflow/constraints.py, no other tools needed: every file in bad/ must give an error naming its line, every
# statement in dropped/ must come back as a note and never vanish, and PCF -> LPF -> PDC -> SDC -> PCF must keep pins, settings that exist there,
# and clocks. Prints FAIL lines and "ALL PASS"; exit status 1 on any failure.
import os, sys, tempfile

H = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(H, "..", "..", "lib", "fpgaflow"))
import constraints as C

fails = 0


def fail(msg):
	global fails
	fails += 1
	print("FAIL " + msg)


def load(path):
	c = C.Constraints()
	C.read(path, c)
	return c


# errors, by file. "text" must be in the error message
BAD = {
	"missing_pin.pcf": "expected: set_io", "two_pins.pcf": "on pin 22 here and on pin 21", "shared_pin.pcf": "given to both", "typo.pcf": "unknown PCF command",
	"bad_pullup.pcf": "-pullup takes", "bad_option.pcf": "unknown set_io option", "bad_freq.pcf": "expected: set_frequency", "neg_freq.pcf": "must be above 0",
	"no_semicolon.lpf": "closing ';'", "typo.lpf": "unknown LPF statement", "bad_locate.lpf": "expected: LOCATE", "bad_iobuf.lpf": "without '='", "bad_unit.lpf": "unit",
	"zero_period.lpf": "bad value", "two_freqs.lpf": "MHz here", "no_port.pdc": "expected: ldc_set_location", "two_ports.pdc": "2 ports", "bad_iobuf.pdc": "without '='",
	"unbalanced.pdc": "unbalanced", "typo.pdc": "unknown PDC command", "bad_period.sdc": "-period needs", "no_period.sdc": "without -period", "neg_period.sdc": "-period needs",
	"wildcard.sdc": "wildcard", "typo.sdc": "unknown SDC command", "pdc_in_sdc.sdc": "belongs in a PDC", "wrong_ext.xdc": "unknown constraint file type",
}
for f in sorted(os.listdir(os.path.join(H, "bad"))):
	if f not in BAD:
		fail("bad/%s has no expectation" % f)
for f, text in BAD.items():
	c = load(os.path.join(H, "bad", f))
	e = c.errors()
	if not e:
		fail("%s: no error" % f)
	elif not any(text in n.text for n in e):
		fail("%s: expected %r, got %s" % (f, text, [str(n) for n in e]))
	elif f != "wrong_ext.xdc" and ":" not in e[0].where:
		fail("%s: the error does not name a line: %s" % (f, e[0]))

# dropped statements: each one reported, and no error
DROP = {"all.sdc": 6, "all.lpf": 4, "all.pdc": 1}
for f, n in DROP.items():
	c = load(os.path.join(H, "dropped", f))
	if c.errors():
		fail("dropped/%s: errors %s" % (f, [str(x) for x in c.errors()]))
	if len(c.dropped()) != n:
		fail("dropped/%s: %d reported, expected %d: %s" % (f, len(c.dropped()), n, [str(x) for x in c.dropped()]))

# settings a format cannot carry are reported when written
c = load(os.path.join(H, "dropped", "all.lpf"))
n0 = len(c.dropped())
t = C.write(c, "pcf")
if not any("IO_TYPE" in x.text for x in c.dropped()[n0:]):
	fail("LPF to PCF: IO_TYPE was not reported")
if not any("MCCLK_FREQ" in x.text for x in c.dropped()[n0:]):
	fail("LPF to PCF: SYSCONFIG was not reported")
if "set_io clk A2" not in t:
	fail("LPF to PCF: pin lost: %r" % t)
c = load(os.path.join(H, "dropped", "all.lpf"))
if "SYSCONFIG MCCLK_FREQ=38.8;" not in C.write(c, "lpf"):
	fail("LPF to LPF: SYSCONFIG lost")
if not any("WEIRD" in x.text for x in c.dropped()):
	fail("LPF to LPF: an unknown IOBUF setting was not reported")
c = load(os.path.join(H, "dropped", "all.pdc"))
if "ldc_set_sysconfig" not in C.write(c, "pdc"):
	fail("PDC to PDC: sysconfig lost")

# round trip through the file formats
SRC = """set_io -pullup yes rst A1
set_io q[0] B2
set_frequency clk 48.5
"""
with tempfile.TemporaryDirectory() as T:
	p = os.path.join(T, "a.pcf")
	open(p, "w").write(SRC)
	c0 = load(p)
	for fmt in ("lpf", "pdc"):
		q = os.path.join(T, "b." + fmt)
		open(q, "w").write(C.write(load(p), fmt))
		c1 = load(q)
		if c1.errors() or c1.pins != c0.pins or set(c1.clocks) != set(c0.clocks) or abs(c1.clocks["clk"][0] - 48.5) > 1e-3:
			fail("PCF to %s: %s %s %s" % (fmt, c1.pins, c1.clocks, [str(x) for x in c1.notes]))
			continue
		if c1.attrs.get("rst", {}).get("PULLMODE") != "UP":
			fail("PCF to %s: pull-up lost: %s" % (fmt, c1.attrs))
		back = os.path.join(T, "c.pcf")
		open(back, "w").write(C.write(c1, "pcf"))
		c2 = load(back)
		if c2.errors() or c2.pins != c0.pins or c2.attrs.get("rst", {}).get("PULLMODE") != "UP":
			fail("%s back to PCF: %s %s" % (fmt, c2.pins, c2.attrs))
	s = os.path.join(T, "d.sdc")
	open(s, "w").write(C.write(load(p), "sdc"))
	c3 = load(s)
	if c3.errors() or abs(c3.clocks["clk"][0] - 48.5) > 1e-3 or c3.pins:
		fail("PCF to SDC: %s %s %s" % (c3.pins, c3.clocks, [str(x) for x in c3.notes]))

# against ports and pins
ports = {"clk": {"direction": "input", "bits": [1]}, "q": {"direction": "output", "bits": [2, 3]}}
c = C.Constraints()
C.read_pcf("set_io clk 1\nset_io q[0] 2\nset_io q[1] 3\n", "t.pcf", c)
C.validate(c, ports, {"1", "2", "3"}, "pk")
if c.errors():
	fail("a good file gives errors: %s" % [str(x) for x in c.errors()])
c = C.Constraints()
C.read_pcf("set_io clk 1\nset_io q[0] 2\nset_io q[1] 99\nset_io nosuch 3\nset_frequency nosuchclk 10\n", "t.pcf", c)
C.validate(c, ports, {"1", "2", "3"}, "pk")
txt = " ".join(str(x) for x in c.notes)
for want in ("pin 99 of port q[1] is not a pin of package pk", "port nosuch is not in the design"):
	if want not in txt:
		fail("missing error %r in %s" % (want, txt))
if "nosuchclk" not in txt:
	fail("a clock net that is no port is not mentioned")
c = C.Constraints()
C.read_pcf("set_io clk 1\n", "t.pcf", c)
C.validate(c, ports, None, None)
if not any("2 port bits have no pin: q[0], q[1]" in x.text for x in c.errors()):
	fail("ports without a pin are not reported: %s" % [str(x) for x in c.notes])
c = C.Constraints()
C.read_tcl("create_clock -period 8 [get_ports {clk}]\ncreate_clock -period 20 [get_nets {pll_out}]\n", "t.sdc", c, "sdc")
C.validate(c, ports, None, None, allow_unconstrained=True)
if c.errors() or c.clocks["clk"][1] != "port" or c.clocks["pll_out"][1] != "net" or abs(c.clocks["clk"][0] - 125) > 1e-6:
	fail("SDC clocks: %s %s" % (c.clocks, [str(x) for x in c.notes]))

# the units of the LPF clocks
c = C.Constraints()
C.read_lpf("""PERIOD PORT "a" 40 NS;
FREQUENCY PORT "b" 1000 KHZ;
FREQUENCY NET "n" 50000000 HZ;
PERIOD NET "m" 2000 PS;
""", "t.lpf", c)
for n, want in (("a", 25.0), ("b", 1.0), ("n", 50.0), ("m", 500.0)):
	if n not in c.clocks or abs(c.clocks[n][0] - want) > 1e-6:
		fail("LPF clock %s: expected %g MHz, got %s" % (n, want, c.clocks.get(n)))

# BANK and USE pass through to LPF and report dropped when translating to PCF
c = C.Constraints()
C.read_lpf('BANK 0 VCCIO 3.3 V;\nUSE PRIMARY NET "clk";\nLOCATE COMP "clk" SITE "A2";\n', "b.lpf", c)
if c.errors() or c.dropped():
	fail("LPF BANK/USE gave errors or dropped: %s" % [str(x) for x in c.notes])
out_lpf = C.write(c, "lpf")
if "BANK 0 VCCIO 3.3 V;" not in out_lpf or 'USE PRIMARY NET "clk";' not in out_lpf:
	fail("LPF BANK/USE not preserved: %r" % out_lpf)
c2 = C.Constraints()
C.read_lpf('BANK 0 VCCIO 3.3 V;\nLOCATE COMP "clk" SITE "A2";\n', "b.lpf", c2)
C.write(c2, "pcf")
if not any("BANK 0 VCCIO" in x.text for x in c2.dropped()):
	fail("LPF BANK to PCF was not reported dropped")

print("FAILED %d" % fails if fails else "ALL PASS")
sys.exit(1 if fails else 0)
