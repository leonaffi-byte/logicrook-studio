# SPDX-License-Identifier: MPL-2.0
# constraints.py   reads PCF, LPF, PDC and a clock subset of SDC into one list of pins and clocks, checks it, and writes the file the
# family's nextpnr reads. Nothing is dropped silently: every statement ends as a pin, a clock, a pass-through setting, a note
# ("dropped", it has no effect on this flow) or an error (it stops the build). A statement that is not known at all is an error,
# because it may be a typo of one that matters.
import re
from collections import OrderedDict

FLOW_FORMAT = {"ice40": "pcf", "ecp5": "lpf", "machxo2": "lpf", "nexus": "pdc"}
FORMATS = ("pcf", "lpf", "pdc", "sdc")

# statements that exist and that this flow cannot apply; anything else unknown is an error
SDC_DROPPED = {"create_generated_clock", "derive_clocks", "derive_pll_clocks", "derive_clock_uncertainty", "set_clock_groups", "set_clock_latency",
	"set_clock_uncertainty", "set_false_path", "set_input_delay", "set_max_delay", "set_min_delay", "set_multicycle_path", "set_output_delay",
	"set_input_transition", "set_load", "set_max_fanout", "set_driving_cell", "set_propagated_clock", "set_units", "set_time_format"}
PDC_DROPPED = {"ldc_prohibit", "ldc_create_region", "ldc_create_group", "ldc_set_vcc", "ldc_set_attribute"}
LPF_DROPPED = {"CLOCK_TO_OUT", "CLOCK_JITTER", "DEFINE", "INPUT_SETUP", "INPUT", "MAXDELAY", "MAXSKEW", "MULTICYCLE", "OUTPUT", "PGROUP", "PROHIBIT",
	"REGION", "TEMPERATURE", "UGROUP", "VOLTAGE", "VREF", "HOLD", "GSR_NET", "RCF", "IOBUF_ALLPORTS"}
# IO settings each output format can carry
LPF_ATTRS = {"IO_TYPE", "PULLMODE", "DRIVE", "SLEWRATE", "HYSTERESIS", "CLAMP", "OPENDRAIN", "DIFFRESISTOR", "DIFFDRIVE", "TERMINATION", "DRIVE_PULLMODE", "BANK_VCC",
	"VREF", "INBUF", "PCICLAMP"}
PDC_ATTRS = LPF_ATTRS | {"GLITCHFILTER", "SLEWRATE"}


class Note:
	def __init__(self, level, where, text):
		self.level, self.where, self.text = level, where, text

	def __str__(self):
		return "%s: %s: %s" % (self.level, self.where, self.text)


class Constraints:
	def __init__(self):
		self.pins = OrderedDict()	# port bit -> site
		self.attrs = OrderedDict()	# port bit -> {setting: value}
		self.clocks = OrderedDict()	# port or net -> (MHz, "port" or "net")
		self.passthrough = []	# (format, verbatim statement): SYSCONFIG, ldc_set_sysconfig
		self.notes = []
		self.where = {}	# (kind, name) -> "file:line"

	def err(self, where, text):
		self.notes.append(Note("error", where, text))

	def warn(self, where, text):
		self.notes.append(Note("dropped", where, text))

	def info(self, where, text):
		self.notes.append(Note("note", where, text))

	def errors(self):
		return [n for n in self.notes if n.level == "error"]

	def dropped(self):
		return [n for n in self.notes if n.level == "dropped"]

	def add_pin(self, port, site, where):
		old = self.pins.get(port)
		if old is not None and old != site:
			self.err(where, "port %s is on pin %s here and on pin %s at %s" % (port, site, old, self.where[("pin", port)]))
			return
		if old == site:
			self.info(where, "port %s on pin %s is given twice" % (port, site))
			return
		for p, s in self.pins.items():
			if s == site:
				self.err(where, "pin %s is given to both %s and %s (%s)" % (site, p, port, self.where[("pin", p)]))
				return
		self.pins[port] = site
		self.where[("pin", port)] = where

	def add_attr(self, port, key, value, where):
		a = self.attrs.setdefault(port, OrderedDict())
		if key in a and a[key] != value:
			self.err(where, "port %s: %s=%s here and %s=%s at %s" % (port, key, value, key, a[key], self.where[("attr", port, key)]))
			return
		a[key] = value
		self.where[("attr", port, key)] = where

	def add_clock(self, name, mhz, kind, where):
		if mhz <= 0:
			self.err(where, "clock %s: frequency must be above 0, got %g MHz" % (name, mhz))
			return
		old = self.clocks.get(name)
		if old is not None and abs(old[0] - mhz) > 1e-6:
			self.err(where, "clock %s: %.3f MHz here and %.3f MHz at %s" % (name, mhz, old[0], self.where[("clk", name)]))
			return
		self.clocks[name] = (mhz, kind)
		self.where[("clk", name)] = where


def _num(s):
	try:
		return float(s)
	except ValueError:
		return None


def read_pcf(text, name, c):
	for i, raw in enumerate(text.split("\n"), 1):
		where = "%s:%d" % (name, i)
		w = re.sub(r"#.*", "", raw).split()
		if not w:
			continue
		if w[0] == "set_io":
			w = w[1:]
			attrs = []
			while w and w[0].startswith("-"):
				o = w.pop(0)
				if o in ("-nowarn", "--warn-no-port"):
					continue
				if o in ("-pullup", "-pullup_resistor"):
					if not w:
						c.err(where, "%s without a value" % o)
						break
					v = w.pop(0)
					if o == "-pullup":
						if v in ("yes", "1"):
							attrs.append(("PULLMODE", "UP"))
						elif v in ("no", "0"):
							attrs.append(("PULLMODE", "NONE"))
						else:
							c.err(where, "-pullup takes yes or no, got %r" % v)
					else:
						if v not in ("3P3K", "6P8K", "10K", "100K"):
							c.err(where, "-pullup_resistor takes 3P3K, 6P8K, 10K or 100K, got %r" % v)
						attrs.append(("PULLUP_RESISTOR", v))
				else:
					c.err(where, "unknown set_io option %s" % o)
			if len(w) != 2:
				c.err(where, "expected: set_io [options] <port> <pin>, got %r" % raw.strip())
				continue
			c.add_pin(w[0], w[1], where)
			for k, v in attrs:
				c.add_attr(w[0], k, v, where)
		elif w[0] == "set_frequency":
			f = _num(w[2]) if len(w) == 3 else None
			if f is None:
				c.err(where, "expected: set_frequency <net> <MHz>, got %r" % raw.strip())
				continue
			c.add_clock(w[1], f, "net", where)	# PCF names a net; a port of that name is taken as the port (validate)
		else:
			c.err(where, "unknown PCF command %r" % w[0])


def _lpf_words(s):
	# words of one statement; a quoted name is one word, without its quotes
	return [a or b for a, b in re.findall(r'"([^"]*)"|(\S+)', s)]


def read_lpf(text, name, c):
	text = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)
	buf, start = "", 0
	for i, raw in enumerate(text.split("\n"), 1):
		line = re.sub(r"(#|//).*", "", raw).strip()
		if not line:
			continue
		if not buf.strip():
			start = i
		buf += " " + line
		while ";" in buf:
			st, buf = buf.split(";", 1)
			if st.strip():
				_lpf_statement(st.strip(), "%s:%d" % (name, start), c)
			start = i
	if buf.strip():
		c.err("%s:%d" % (name, start), "statement without its closing ';': %r" % buf.strip()[:60])


def _lpf_statement(st, where, c):
	w = _lpf_words(st)
	verb = w[0].upper()
	if verb == "LOCATE":
		if len(w) == 5 and w[1].upper() == "COMP" and w[3].upper() == "SITE":
			c.add_pin(w[2], w[4], where)
		elif len(w) >= 2 and w[1].upper() in ("UGROUP", "PGROUP", "VREF"):
			c.warn(where, "LOCATE %s: placement groups are not applied: %s" % (w[1], st))
		else:
			c.err(where, "expected: LOCATE COMP \"<port>\" SITE \"<pin>\"; got %s" % st)
	elif verb == "IOBUF":
		if len(w) < 4 or w[1].upper() != "PORT":
			c.err(where, "expected: IOBUF PORT \"<port>\" <setting>=<value> ...; got %s" % st)
			return
		for kv in w[3:]:
			if "=" not in kv:
				c.err(where, "IOBUF setting without '=': %r" % kv)
				continue
			k, v = kv.split("=", 1)
			c.add_attr(w[2], k.upper(), v.strip('"'), where)
	elif verb in ("FREQUENCY", "PERIOD"):
		_lpf_clock(verb, w, st, where, c)
	elif verb in ("SYSCONFIG", "BANK", "USE"):
		c.passthrough.append(("lpf", st + ";"))
	elif verb == "BLOCK":
		c.warn(where, "BLOCK: paths are not excluded from the timing figure: %s" % st)
	elif verb in LPF_DROPPED:
		c.warn(where, "%s is not applied: %s" % (verb, st))
	else:
		c.err(where, "unknown LPF statement %r" % w[0])


def _lpf_clock(verb, w, st, where, c):
	if len(w) < 5 or w[1].upper() not in ("PORT", "NET"):
		c.err(where, "expected: %s PORT|NET \"<name>\" <value> <unit>; got %s" % (verb, st))
		return
	v = _num(w[3])
	if v is None or v <= 0:
		c.err(where, "%s %s: bad value %r" % (verb, w[2], w[3]))
		return
	u = w[4].upper()
	if verb == "FREQUENCY":
		f = {"MHZ": 1.0, "KHZ": 1e-3, "HZ": 1e-6}.get(u)
		if f is None:
			c.err(where, "FREQUENCY %s: unit %r, expected MHz, kHz or Hz" % (w[2], w[4]))
			return
		mhz = v * f
	else:
		f = {"NS": 1.0, "PS": 1e-3, "US": 1e3}.get(u)
		if f is None:
			c.err(where, "PERIOD %s: unit %r, expected ns, ps or us" % (w[2], w[4]))
			return
		mhz = 1000.0 / (v * f)
	c.add_clock(w[2], mhz, w[1].lower(), where)


def _tcl_statements(text):
	# (line, [words]) of a Tcl-like file: comments, ";" and backslash-newline; a word in {} or [] is kept whole with its brackets
	out = []
	line, i, n = 1, 0, len(text)
	words, cur, first, unbalanced = [], None, 1, None
	while i < n:
		ch = text[i]
		if ch == "\\" and i + 1 < n and text[i + 1] == "\n":
			i += 2
			line += 1
			continue
		if ch == "#" and cur is None and not words:
			while i < n and text[i] != "\n":
				i += 1
			continue
		if ch in "\n;":
			if cur is not None:
				words.append(cur)
				cur = None
			if words:
				out.append((first, words))
			words = []
			if ch == "\n":
				line += 1
			i += 1
			continue
		if ch in " \t\r":
			if cur is not None:
				words.append(cur)
				cur = None
			i += 1
			continue
		if cur is None:
			cur = ""
			if not words:
				first = line
		if ch in "{[" and (cur == "" or ch == "["):
			# whole bracketed word, nested
			op, cl = ch, "}" if ch == "{" else "]"
			depth, j = 0, i
			while j < n:
				if text[j] == op:
					depth += 1
				elif text[j] == cl:
					depth -= 1
					if depth == 0:
						break
				elif text[j] == "\n":
					line += 1
				j += 1
			if j >= n:
				unbalanced = line
				out.append((first, ["\0unbalanced", ch]))
				return out
			cur += text[i:j + 1]
			i = j + 1
			continue
		if ch == '"':
			j = text.find('"', i + 1)
			if j < 0:
				out.append((first, ["\0unbalanced", ch]))
				return out
			cur += text[i + 1:j]
			i = j + 1
			continue
		cur += ch
		i += 1
	if cur is not None:
		words.append(cur)
	if words:
		out.append((first, words))
	return out


def _unbrace(s):
	return s[1:-1].strip() if s.startswith("{") and s.endswith("}") else s


def _objects(word):
	# [get_ports {a b}] -> ("port", ["a", "b"]); None if it is not an object query
	m = re.fullmatch(r"\[\s*(get_ports|get_nets|get_clocks|get_pins|get_cells)\s+(.*)\]", word, flags=re.S)
	if not m:
		return None
	kind = {"get_ports": "port", "get_nets": "net", "get_clocks": "clock", "get_pins": "pin", "get_cells": "cell"}[m.group(1)]
	body = m.group(2).strip()
	if body.startswith("{") and body.endswith("}"):
		names = body[1:-1].split()
	else:
		names = body.split()
	return kind, [n.strip("{}\\") for n in names]


def read_tcl(text, name, c, fmt):
	for line, w in _tcl_statements(text):
		where = "%s:%d" % (name, line)
		if w[0] == "\0unbalanced":
			c.err(where, "unbalanced %s" % w[1])
			continue
		cmd = w[0]
		if cmd == "create_clock":
			_create_clock(w, where, c)
		elif cmd == "ldc_set_location" and fmt == "pdc":
			_ldc_location(w, where, c)
		elif cmd == "ldc_set_port" and fmt == "pdc":
			_ldc_port(w, where, c)
		elif cmd == "ldc_set_sysconfig" and fmt == "pdc":
			c.passthrough.append(("pdc", " ".join(w)))
		elif cmd in SDC_DROPPED or (fmt == "pdc" and cmd in PDC_DROPPED):
			c.warn(where, "%s is not applied, the timing figure does not take it into account: %s" % (cmd, " ".join(w)[:100]))
		elif cmd.startswith("ldc_") and fmt == "sdc":
			c.err(where, "%s belongs in a PDC file, not in an SDC file" % cmd)
		else:
			c.err(where, "unknown %s command %r" % (fmt.upper(), cmd))


def _create_clock(w, where, c):
	period, objs, i = None, None, 1
	while i < len(w):
		a = w[i]
		if a == "-period":
			i += 1
			period = _num(w[i]) if i < len(w) else None
			if period is None or period <= 0:
				c.err(where, "create_clock: -period needs a number above 0 (ns), got %r" % (w[i] if i < len(w) else "nothing"))
				return
		elif a == "-name":
			i += 1
		elif a == "-waveform":
			i += 1
			wf = (_unbrace(w[i]) if i < len(w) else "").split()
			if len(wf) != 2 or _num(wf[0]) is None or _num(wf[1]) is None:
				c.err(where, "create_clock: -waveform needs {rise fall}")
				return
			if period is not None and (abs(_num(wf[0])) > 1e-9 or abs(_num(wf[1]) - period / 2) > 1e-6):
				c.warn(where, "create_clock: -waveform %s: the duty cycle is not applied, timing assumes 50 %%" % w[i])
		elif a == "-add":
			c.warn(where, "create_clock -add: more than one clock on a net is not applied")
		elif a.startswith("-"):
			c.err(where, "create_clock: unknown option %s" % a)
			return
		else:
			objs = _objects(a) or ("port", [_unbrace(a)])
		i += 1
	if period is None:
		c.err(where, "create_clock without -period")
		return
	if objs is None:
		c.warn(where, "create_clock with no port or net (a virtual clock) is not applied")
		return
	kind, names = objs
	if kind not in ("port", "net"):
		c.warn(where, "create_clock on get_%ss is not applied: only ports and nets" % kind)
		return
	for n in names:
		if "*" in n or "?" in n:
			c.err(where, "wildcard %r in a clock: name the port" % n)
			continue
		c.add_clock(n, 1000.0 / period, kind, where)


def _ldc_location(w, where, c):
	site, objs, i = None, None, 1
	while i < len(w):
		if w[i] == "-site":
			i += 1
			site = _unbrace(w[i]) if i < len(w) else None
		elif w[i].startswith("["):
			objs = _objects(w[i])
		else:
			c.err(where, "ldc_set_location: unexpected %r" % w[i])
			return
		i += 1
	if not site or objs is None:
		c.err(where, "expected: ldc_set_location -site {<pin>} [get_ports {<port>}]")
		return
	if objs[0] != "port":
		c.warn(where, "ldc_set_location on a %s (not a port) is not applied" % objs[0])
		return
	if len(objs[1]) != 1:
		c.err(where, "ldc_set_location names %d ports for one pin" % len(objs[1]))
		return
	if "*" in objs[1][0]:
		c.err(where, "wildcard %r in a pin location" % objs[1][0])
		return
	c.add_pin(objs[1][0], site, where)


def _ldc_port(w, where, c):
	iobuf, objs, i = None, None, 1
	while i < len(w):
		if w[i] == "-iobuf":
			i += 1
			iobuf = _unbrace(w[i]) if i < len(w) else None
		elif w[i].startswith("["):
			objs = _objects(w[i])
		else:
			c.err(where, "ldc_set_port: unexpected %r" % w[i])
			return
		i += 1
	if iobuf is None or objs is None or objs[0] != "port":
		c.err(where, "expected: ldc_set_port -iobuf {<setting>=<value> ...} [get_ports {<port>}]")
		return
	for port in objs[1]:
		for kv in iobuf.split():
			if "=" not in kv:
				c.err(where, "ldc_set_port setting without '=': %r" % kv)
				continue
			k, v = kv.split("=", 1)
			c.add_attr(port, k.upper(), v, where)


def read(path, c, display=None):
	name = display or path
	ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
	if ext not in FORMATS:
		c.err(name, "unknown constraint file type %r: PCF, LPF, PDC or SDC" % ext)
		return
	try:
		with open(path, encoding="utf-8", errors="replace", newline="") as f:
			text = f.read().replace("\r\n", "\n")
	except OSError as e:
		c.err(name, "cannot read: %s" % e.strerror)
		return
	if ext == "pcf":
		read_pcf(text, name, c)
	elif ext == "lpf":
		read_lpf(text, name, c)
	else:
		read_tcl(text, name, c, ext)


def port_bits(ports):
	# Yosys write_json ports of a module -> {bit name: direction}
	bits = OrderedDict()
	for n, p in ports.items():
		w = len(p["bits"])
		for i in range(w):
			bits[n if w == 1 else "%s[%d]" % (n, i)] = p["direction"]
	return bits


def validate(c, ports=None, pinset=None, package=None, allow_unconstrained=False):
	# against the design's ports and the package's pins, when they are known
	if ports is not None:
		bits = port_bits(ports)
		for p in list(c.pins) + [a for a in c.attrs if a not in c.pins]:
			if p not in bits:
				hint = " (the design's ports: %s)" % ", ".join(list(bits)[:12]) if bits else ""
				c.err(c.where.get(("pin", p)) or _attr_where(c, p), "port %s is not in the design%s" % (p, hint))
		for n, (mhz, kind) in list(c.clocks.items()):
			if n in bits:
				c.clocks[n] = (mhz, "port")
			elif kind == "port":
				c.err(c.where[("clk", n)], "clock port %s is not in the design" % n)
			else:
				c.info(c.where[("clk", n)], "clock net %s is not a port: it is looked for after synthesis" % n)
		missing = [b for b in bits if b not in c.pins]
		if missing and not allow_unconstrained:
			c.err("constraints", "%d port bits have no pin: %s" % (len(missing), ", ".join(missing[:20]) + (" ..." if len(missing) > 20 else "")))
	if pinset is not None:
		for p, s in c.pins.items():
			if s not in pinset:
				c.err(c.where[("pin", p)], "pin %s of port %s is not a pin of package %s" % (s, p, package))


def _attr_where(c, port):
	for k, v in c.where.items():
		if k[0] == "attr" and k[1] == port:
			return v
	return "constraints"


def write(c, fmt, flow=None):
	# the text of one format; settings it cannot carry become notes "dropped"
	out = ["# written by fpgaflow from your constraints"]
	if fmt == "pcf":
		for p, s in c.pins.items():
			o = []
			for k, v in c.attrs.get(p, {}).items():
				if k == "PULLMODE" and v.upper() == "UP":
					o.append("-pullup yes")
				elif k == "PULLMODE" and v.upper() == "NONE":
					o.append("-pullup no")
				elif k == "PULLUP_RESISTOR":
					o.append("-pullup_resistor %s" % v)
				else:
					c.warn(c.where.get(("attr", p, k), "constraints"), "port %s: %s=%s has no PCF form: iCE40 IO settings are set by the SB_IO instance and the bank voltage" % (p, k, v))
			out.append("set_io %s%s %s" % ("".join(x + " " for x in o), p, s))
		for n, (mhz, _) in c.clocks.items():
			out.append("set_frequency %s %s" % (n, _g(mhz)))
	elif fmt == "lpf":
		for p, s in c.pins.items():
			out.append('LOCATE COMP "%s" SITE "%s";' % (p, s))
		for p, a in c.attrs.items():
			keep = []
			for k, v in a.items():
				if k in LPF_ATTRS:
					keep.append("%s=%s" % (k, v))
				else:
					c.warn(c.where.get(("attr", p, k), "constraints"), "port %s: %s=%s has no LPF form" % (p, k, v))
			if keep:
				out.append('IOBUF PORT "%s" %s;' % (p, " ".join(keep)))
		for n, (mhz, kind) in c.clocks.items():
			out.append('FREQUENCY %s "%s" %s MHZ;' % (kind.upper(), n, _g(mhz)))
	elif fmt == "pdc":
		for p, s in c.pins.items():
			out.append("ldc_set_location -site {%s} [get_ports {%s}]" % (s, p))
		for p, a in c.attrs.items():
			keep = []
			for k, v in a.items():
				if k in PDC_ATTRS:
					keep.append("%s=%s" % (k, v))
				else:
					c.warn(c.where.get(("attr", p, k), "constraints"), "port %s: %s=%s has no PDC form" % (p, k, v))
			if keep:
				out.append("ldc_set_port -iobuf {%s} [get_ports {%s}]" % (" ".join(keep), p))
		for n, (mhz, kind) in c.clocks.items():
			out.append("create_clock -period %s [get_%ss {%s}]" % (_g(1000.0 / mhz), kind, n))
	elif fmt == "sdc":
		for n, (mhz, kind) in c.clocks.items():
			out.append("create_clock -period %s [get_%ss {%s}]" % (_g(1000.0 / mhz), kind, n))
		if c.pins:
			c.info("constraints", "SDC holds clocks only: %d pins are not in this file" % len(c.pins))
	for f, st in c.passthrough:
		if f == fmt:
			out.append(st)
		else:
			c.warn("constraints", "%s has no %s form: %s" % (f.upper(), fmt.upper(), st))
	return "\n".join(out) + "\n"


def _g(x):
	return ("%.6f" % x).rstrip("0").rstrip(".")
