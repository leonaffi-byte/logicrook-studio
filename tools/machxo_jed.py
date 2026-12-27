#!/usr/bin/env python3
# machxo_jed.py (ISC) <design.bit> <design.jed> [--config design.config] [--package PKG] [--name NAME]
#   the flash (JEDEC) file of a MachXO2 / MachXO3 (LF) / MachXO3D bitstream (MachXO3D: xo3d_jed), for programming the on-chip configuration flash (a .bit only loads the
#   SRAM). The configuration flash holds the bitstream's own command stream, minus the device check (VERIFY_ID) and the first control
#   register write, with the frame CRC taken again over what is left, PROGRAM DONE moved to the end of a 16-byte page and one blank
#   (0xFF) page after it; the rest of the configuration flash is 0, then the user flash (UFM, "TAG DATA") when it is in use. The feature
#   row (64 bits) and feature bits (16) set the configuration ports and the primary I2C address; the usercode is the bitstream's
#   (written as text when the constraints gave it as ASCII); CONFIG_SECURE=ON sets the security fuse (G1).
#   Fuse checksum: the 16-bit sum of the fuse map read as bytes, fuse 0 the LSB of byte 0. File checksum: the sum of every byte from STX
#   to ETX. Layout and rules measured on the vendor flow's flash files (internal probes, 2026-11-16): the same rows, checksums
#   and feature row come out of the vendor bitstream (--check).
#   --config: the text configuration (nextpnr's), read for ".sysconfig KEY VALUE" lines that set the feature row (see FEATURE).
#   machxo_jed.py --check <probe dir>...: vendor .bit -> flash file, compared with the vendor's own (internal test data).
import os, re, sys

# die (by its configuration frame count): bits per frame, flash pages (16 bytes each) in all, of them user flash (UFM); the LCMXO2-256
# (no user flash) has its last page all ones
DIES = {
	186: ("LCMXO2-256", 504, 575, 0),
	215: ("LCMXO2-640", 888, 1343, 192),
	333: ("LCMXO2-1200", 1080, 2687, 512),
	420: ("LCMXO2-2000", 1272, 3838, 640),
	623: ("LCMXO2-4000", 1560, 6526, 768),
	770: ("LCMXO2-7000", 1992, 11260, 2048),
	888: ("LCMXO3-9400", 2376, 16124, 3584),
}
FEATURE_DEFAULT = ("0" * 64, "0000010001100000")


def crc16(data, crc=0):
	for val in data:
		for i in range(7, -1, -1):
			f = crc >> 15
			crc = ((crc << 1) & 0xFFFF) | ((val >> i) & 1)
			if f:
				crc ^= 0x8005
	return crc


def crc_fin(crc):
	for _ in range(16):
		f = crc >> 15
		crc = (crc << 1) & 0xFFFF
		if f:
			crc ^= 0x8005
	return crc


CMD_LEN = {0x3B: 4, 0xE2: 8, 0x22: 8, 0x23: 8, 0x02: 12, 0x46: 4, 0x79: 4, 0xCE: 4}	# 0xCE: the security setting (CONFIG_SECURE=ON)


def frames_end(s, p, bits_per_frame):
	"""s[p] is the frame write command (0x82 plain, 0xB8 compressed): the offset after the last frame's data"""
	if p + 4 > len(s):
		raise ValueError("truncated frame write command")
	cmd, meta, count = s[p], s[p + 1], s[p + 2] << 8 | s[p + 3]
	if not (meta & 0x80 and meta & 0x40 and not meta & 0x0F):
		raise ValueError(f"frame options 0x{meta:02x}: CRC once at the end, no dummy bytes expected")
	nbytes = bits_per_frame // 8
	p += 4
	if cmd == 0x82:
		end = p + count * nbytes
		if end > len(s):
			raise ValueError("truncated uncompressed frame data")
		return end
	if cmd != 0xB8:
		raise ValueError(f"unexpected frame command {hex(cmd)}")
	nbytes += 7 - (nbytes - 1) % 8	# compressed frames: padded to 64 bits
	for _ in range(count):	# prefix code: 0 (zero byte), 100xxx (one bit set), 101xxx (dictionary), 11xxxxxxxx (literal); a frame is whole bytes
		bit = 0
		for _ in range(nbytes):
			b_idx = p + (bit >> 3)
			if b_idx >= len(s):
				raise ValueError("truncated compressed frame data")
			b = s[b_idx] >> (7 - (bit & 7)) & 1
			if not b:
				bit += 1
				continue
			b2_idx = p + ((bit + 1) >> 3)
			if b2_idx >= len(s):
				raise ValueError("truncated compressed frame data")
			b2 = s[b2_idx] >> (7 - ((bit + 1) & 7)) & 1
			bit += 10 if b2 else 6
		p += (bit + 7) >> 3
		if p > len(s):
			raise ValueError("truncated compressed frame data")
	return p


def flash_stream(bit):
	"""a .bit file -> (the command stream the configuration flash holds, usercode, die)"""
	i = bit.find(b"\xff\xff\xbd\xb3")
	if i < 0:
		raise ValueError("no bitstream preamble")
	s = bit[i:]
	p = 4
	while p < len(s) and s[p] == 0xFF:
		p += 1
	if p + 4 > len(s) or s[p] != 0x3B:
		found = f"0x{s[p]:02x}" if p < len(s) else "EOF"
		raise ValueError(f"expected LSC_RESET_CRC, found {found}")
	out = bytearray(s[:p + 4])
	p += 4
	idc = s.find(bytes([0xE2, 0, 0, 0]), p)
	if idc >= 0 and idc + 8 <= len(s) and s[idc + 5:idc + 6] == bytes([0x2E]):
		raise SystemExit("machxo_jed.py: a MachXO3D bitstream: its flash file (two configuration images, no feature row) is not written yet")
	cmds, init = bytearray(), None
	while p < len(s) and s[p] not in (0x82, 0xB8):	# up to the frames
		c = s[p]
		if c == 0xFF:
			p += 1
			continue
		n = CMD_LEN.get(c)
		if not n:
			raise ValueError(f"unexpected command 0x{c:02x} before the frames")
		if p + n > len(s):
			raise ValueError(f"truncated command 0x{c:02x} before the frames")
		if c == 0x46:
			init = s[p:p + n]
		elif c not in (0xE2, 0x22, 0xCE):	# the device check, control register 0 and the security command (the flash file's
			# security fuse, G1, instead) are not in the flash copy
			cmds += s[p:p + n]
		p += n
	if p + 4 > len(s):
		raise ValueError("truncated bitstream before frame write command")
	if not init:
		raise ValueError("no LSC_INIT_ADDRESS")
	# the flash copy has the compression dictionary before LSC_INIT_ADDRESS, as the vendor flow writes it (ecppack writes it after)
	out += cmds + init
	crc_part = bytearray(cmds + init)	# what the frame CRC covers in the flash copy (dummy 0xFF opcodes are not part of it)
	count = s[p + 2] << 8 | s[p + 3]
	if count not in DIES:
		raise ValueError(f"no flash layout for a die with {count} frames")
	die = DIES[count]
	e = frames_end(s, p, die[1])
	if e + 2 > len(s):
		raise ValueError("truncated frame CRC")
	vcrc = crc_fin(crc16(s[p:e], crc16(nodummy(s[i0(s):p]))))	# the bitstream's own CRC, as a check of the frame walk
	if vcrc != (s[e] << 8 | s[e + 1]):
		raise ValueError("frame CRC mismatch: frame walk or stream not understood")
	out += s[p:e]
	crc_part += s[p:e]
	c = crc_fin(crc16(crc_part))
	out += bytes([c >> 8, c & 0xFF])
	rest = s[e + 2:]
	d = rest.rfind(b"\x5e\x00\x00\x00")
	if d < 0:
		raise ValueError("no PROGRAM DONE")
	# after the frames: dummies and EFB register writes, the usercode (+ CRC), block RAM writes (address, data, a CRC when the write's
	# options ask for one), control register 0 (and 1 on MachXO3D); the vendor flow writes the block RAM before the usercode, ecppack after
	pre, ucmd, ebr, final = bytearray(), b"", bytearray(), bytearray()
	i = 0
	while i < d:
		c = rest[i]
		if c == 0xFF:
			(ebr if ebr else pre).append(0xFF)
			i += 1
		elif c == 0x72:
			if i + 4 > d:
				raise ValueError("truncated 0x72 command after the frames")
			n = 4 + rest[i + 3]
			if i + n > d:
				raise ValueError("truncated 0x72 payload after the frames")
			pre += rest[i:i + n]; i += n
		elif c == 0xC2:
			if i + 10 > d:
				raise ValueError("truncated usercode command after the frames")
			ucmd = rest[i:i + 10]; i += 10
		elif c == 0xF6:
			if i + 8 > d:
				raise ValueError("truncated 0xF6 command after the frames")
			ebr += rest[i:i + 8]; i += 8
		elif c == 0xB2:
			if i + 4 > d:
				raise ValueError("truncated 0xB2 command after the frames")
			n = 4 + (rest[i + 2] << 8 | rest[i + 3]) * 9 + (2 if rest[i + 1] & 0x80 else 0)
			if i + n > d:
				raise ValueError("truncated 0xB2 payload after the frames")
			ebr += rest[i:i + n]; i += n
		elif c in (0x22, 0x23):
			if i + 8 > d:
				raise ValueError(f"truncated control command 0x{c:02x} after the frames")
			final += rest[i:i + 8]; i += 8
		else:
			raise ValueError(f"unexpected command 0x{c:02x} after the frames")
	usercode = ucmd[4:8].hex().upper() if ucmd else "00000000"
	if ebr:
		# block RAM contents: a flash section of their own (EBR_INIT DATA). The configuration part ends with the usercode and control
		# register 0 with bit 31 set; the block RAM part starts with four 0xFF and ends as a stream does (control register 0, PROGRAM DONE)
		while ebr and ebr[-1] == 0xFF:
			ebr.pop()
		while len(pre) > 8 and pre[-1] == 0xFF and pre[-9:] == b"\xff" * 9:	# the security / SED space; dummies past it lead the RAM part
			pre.pop()
		# the vendor stream writes control register 0 twice when there is block RAM: with bit 31 (the configuration part's end), then
		# as before; ecppack once, so the first is made from it
		ctl = [final[k:k + 8] for k in range(0, len(final), 8)]
		c0 = [x for x in ctl if x[0] == 0x22]
		if len(c0) >= 2:
			first = c0[0]
			ctl.remove(first)
		else:
			v = int.from_bytes(c0[0][4:8], "big") if c0 else 0x40000000
			first = bytes([0x22, 0, 0, 0]) + (v | 0x80000000).to_bytes(4, "big")
		out += pre + ucmd + first
		out += b"\xff" * ((16 - len(out) % 16) % 16)
		part = bytearray(b"\xff" * 4) + ebr + b"".join(ctl)
		part += b"\xff" * ((16 - (len(part) + 4) % 16) % 16) + b"\x5e\x00\x00\x00" + b"\xff" * 16
		return bytes(out), usercode, die, bytes(part)
	out += rest[:d]
	out += b"\xff" * ((16 - (len(out) + 4) % 16) % 16) + b"\x5e\x00\x00\x00" + b"\xff" * 16
	return bytes(out), usercode, die, None


def i0(s):
	"""offset after LSC_RESET_CRC"""
	p = 4
	while p < len(s) and s[p] == 0xFF:
		p += 1
	if p + 4 > len(s):
		raise ValueError("truncated bitstream before LSC_RESET_CRC")
	return p + 4


def nodummy(cmds):
	out, i = bytearray(), 0
	while i < len(cmds):
		c = cmds[i]
		if c == 0xFF:
			i += 1
			continue
		n = CMD_LEN.get(c)
		if not n or i + n > len(cmds):
			raise ValueError(f"unexpected or truncated command 0x{c:02x}")
		out += cmds[i:i + n]
		i += n
	return bytes(out)


def idcode_of(bit):
	"""the IDCODE a .bit checks (VERIFY_ID) in its preamble header, or None"""
	i = bit.find(b"\xff\xff\xbd\xb3")
	if i < 0:
		return None
	s = bit[i:]
	p = 4
	while p < len(s) and s[p] == 0xFF:
		p += 1
	while p < len(s) and s[p] not in (0x82, 0xB8):
		c = s[p]
		if c == 0xFF:
			p += 1
			continue
		if c == 0xE2 and p + 8 <= len(s) and s[p + 1:p + 4] == b"\x00\x00\x00":
			return int.from_bytes(s[p + 4:p + 8], "big")
		n = CMD_LEN.get(c)
		if not n or p + n > len(s):
			break
		p += n
	return None


def feature_row(sysconfig, idcode=None):
	"""(feature row, feature bits) as the flash file writes them (bit strings) from the configuration's SYSCONFIG settings (.sysconfig
	lines and the CFG0/CFG1 SYSCONFIG enums nextpnr writes, the ports an EFB needs among them). Feature bits, counted from the left as
	the file writes them (the vendor flow's flash files, xofuzz/sys, 2026-11-16; MachXO2 and MachXO3 alike): 4 MY_ASSP=ON; 5 the
	PROGRAMN pin off (SDM_PORT none), 6 INITN, 7 DONE (SDM_PORT=PROGRAMN_DONE[_INITN]); 9 the slave SPI port off; 10 the I2C port off;
	11 MASTER_SPI_PORT=ENABLE, with 13 on the MachXO3. The 64-bit row: the I2C slave address, the rest 0 for every setting probed."""
	e, f = list(FEATURE_DEFAULT[0]), list(FEATURE_DEFAULT[1])
	xo3 = idcode is not None and idcode >> 28 != 0	# MachXO2 IDCODEs 0x012B..., MachXO3 0x412B... (L), 0x612B... (LF), 0xC/0xE...
	on = lambda k: sysconfig.get(k, "").upper() in ("ON", "ENABLE")
	f[4] = "1" if on("MY_ASSP") else "0"
	sdm = sysconfig.get("SDM_PORT", "DISABLE").upper()
	f[5] = "0" if sdm.startswith("PROGRAMN") else "1"
	f[6] = "1" if sdm == "PROGRAMN_DONE_INITN" else "0"
	f[7] = "1" if sdm.startswith("PROGRAMN_DONE") else "0"
	f[9] = "0" if on("SLAVE_SPI_PORT") else "1"
	f[10] = "0" if on("I2C_PORT") else "1"
	if on("MASTER_SPI_PORT"):
		f[11] = "1"
		if xo3:
			f[13] = "1"
	a = sysconfig.get("I2C_SLAVE_ADDR")	# the EFB's I2C slave address (primary or secondary): its bits 9..2, E[40] = bit 2
	if a:
		v = int(a, 2) if a.startswith("0b") else int(a, 0)
		for k in range(8):
			e[40 + k] = "1" if v >> (k + 2) & 1 else "0"
	return "".join(e), "".join(f)


def read_sysconfig(path):
	sc = {}
	for line in open(path):
		if line.startswith(".sysconfig "):
			_, k, v = line.split(None, 2)
			sc[k] = v.strip()
		elif line.startswith("enum: SYSCONFIG."):	# the configuration ports and SDM_PORT, as CFG0/CFG1 settings
			_, k, v = line.split(None, 2)
			sc[k[len("SYSCONFIG."):]] = v.strip()
	return sc


def has_secure(bit):
	"""the security command (CONFIG_SECURE=ON) among a .bit's commands before the first LSC_INIT_ADDRESS"""
	i = bit.find(b"\xff\xff\xbd\xb3")
	p = bit.find(bytes([0x46, 0, 0, 0]), i)
	return 0 <= i < bit.find(bytes([0xCE, 0, 0, 0]), i) < p


def jed_text(stream, usercode, die, feature, package="", name="", ufm=None, ebr=None, ebr_in_ufm=False, usercode_text=None,
		my_assp=False, secure=False):
	"""the whole flash file (str, CRLF line ends). ufm: (first user flash page, page bytes ...) of a design with the user flash on;
	ebr: the block RAM section of flash_stream(), after the configuration (the vendor flow's default) or, ebr_in_ufm (SYSCONFIG
	CONFIGURATION=CFG_EBRUFM), at the start of the user flash with the rest of the configuration flash 0xFF"""
	diename, _, total, ufm_pages = die
	if not (total and ufm_pages is not None):
		raise ValueError(f"{diename}: flash layout not measured yet")
	cfg_area = total - ufm_pages
	page = lambda b: [b[k:k + 16] for k in range(0, len(b), 16)]
	rows = page(stream)
	if len(rows) > cfg_area:
		raise SystemExit(f"machxo_jed.py: the bitstream needs {len(rows)} flash pages, the configuration flash of the {diename} has "
			f"{cfg_area}: build it compressed (ecppack --compress, SYSCONFIG COMPRESS_CONFIG=ON)")
	if ebr_in_ufm and ufm is not None:
		raise SystemExit("machxo_jed.py: block RAM contents in the user flash and user flash data together: layout not measured")
	if ebr_in_ufm and not ufm_pages:
		raise SystemExit(f"machxo_jed.py: the {diename} has no user flash for the block RAM contents")
	sections = []	# (note, first page, pages)
	if ebr_in_ufm and ebr:
		sections.append((None, 0, rows + [b"\xff" * 16] * (cfg_area - len(rows))))
		sections.append(("EBR_INIT DATA", cfg_area, page(ebr)))
	else:
		sections.append((None, 0, rows))
		if ebr:
			sections.append(("EBR_INIT DATA", len(rows), page(ebr)))
	used = sections[-1][1] + len(sections[-1][2])
	end = cfg_area + ufm[0] if ufm is not None else total
	if used > end:
		raise SystemExit(f"machxo_jed.py: the configuration and block RAM contents need {used} flash pages, {end} are free")
	filler = [bytes(16)] * (end - used)
	if diename == "LCMXO2-256" and filler and end == total:	# this die's last page is all ones
		filler[-1] = b"\xff" * 16
	sections.append(("END CONFIG DATA", used, filler))
	if ufm is not None:
		first, data = ufm
		sections.append(("TAG DATA", end, [bytes(data[k]) if k < len(data) else bytes(16) for k in range(total - end)]))
	fuses = bytearray(total * 16)	# bytes in flash order; the fuse checksum reads them LSB-first
	lines = ["\x02*", "NOTE JEDEC file for the configuration flash*"]
	if name:
		lines.append(f"NOTE DESIGN NAME:\t{name}*")
	lines.append(f"NOTE DEVICE NAME:\t{diename}{('-' + package) if package else ''}*")
	if my_assp:	# the vendor flow's notes (the custom IDCODE is not set from the constraints)
		lines += ["NOTE my_ASSP Enabled.*", "NOTE my_ASSP 0x00000000*"]
	qp = re.search(r"(\d+)$", package or "")
	if qp:
		lines.append(f"QP{qp.group(1)}*")
	w = len(str(total * 128))
	lines += [f"QF{total * 128}*", f"G{1 if secure else 0}*", "F0*"]
	for note, first, pages in sections:
		if note:
			lines.append(f"NOTE {note}*")
		lines.append(f"L{first * 128:0{w}d}" if first == 0 else f"L{first * 128}")
		for k, b in enumerate(pages):
			lines.append("".join(f"{x:08b}" for x in b))
			fuses[(first + k) * 16:(first + k) * 16 + 16] = b
		lines.append("*")
	fsum = 0
	for b in fuses:	# flash byte b holds fuses 8k..8k+7 MSB first; the checksum byte has fuse 8k as its LSB
		fsum += int(f"{b:08b}"[::-1], 2)
	lines.append(f"C{fsum & 0xFFFF:04X}*")
	lines += ["NOTE FEATURE_ROW*", f"E{feature[0]}", f"{feature[1]}*", "NOTE User Electronic Signature Data*",
		f"UA{usercode_text}*" if usercode_text is not None else f"UH{usercode}*"]
	text = "\r\n".join(lines) + "\r\n\x03"
	return text + f"{sum(text.encode('ascii')) & 0xFFFF:04X}" + "\r\n"


# MachXO3D, by IDCODE (low 28 bits): configuration flash pages (16 bytes; both configuration images' sectors), user flash pages (UFM0)
XO3D = {
	0x12E1043: ("LCMXO3D-9400", 12542, 3582),	# LCMXO3D-9400HE / LAMXO3D-9400HE
	0x12E2043: ("LCMXO3D-4300", 5759, 767),
	0x12E3043: ("LCMXO3D-9400", 12542, 3582),
}


def xo3d_die(bit):
	ic = idcode_of(bit)
	return XO3D.get(ic & 0x0FFFFFFF) if ic is not None else None


def xo3d_jed(bit, package="", name="", usercode_text=None, secure=False):
	"""the flash file of a MachXO3D bitstream (str, CRLF line ends). Measured on the vendor flow's flash files of both dies (27 designs,
	2026-11-16): the configuration pages are the bitstream itself from its preamble (six 0xFF, then 0xBDB3) to the end, padded with 0xFF
	to a whole page, the rest of the configuration flash 0; the user flash (UFM0) its first page all ones, the rest 0; no feature row (the
	MachXO3D keeps its port settings in the bitstream); security fuse G1 with CONFIG_SECURE=ON; checksums as on the MachXO2."""
	die = xo3d_die(bit)
	if die is None:
		raise ValueError("not a supported MachXO3D bitstream")
	diename, cfg_area, ufm_pages = die
	i = bit.find(b"\xff\xff\xbd\xb3")
	if i < 0:
		raise ValueError("no bitstream preamble")
	img = b"\xff" * 4 + bit[i:]
	img += b"\xff" * ((16 - len(img) % 16) % 16)
	rows = [img[k:k + 16] for k in range(0, len(img), 16)]
	if len(rows) > cfg_area:
		raise SystemExit(f"machxo_jed.py: the bitstream needs {len(rows)} flash pages, the configuration flash of the {diename} has "
			f"{cfg_area}: build it compressed (ecppack --compress, SYSCONFIG COMPRESS_CONFIG=ON)")
	u = max(bit.rfind(bytes([0xC2, 0, 0, 0]), i), bit.rfind(bytes([0xC2, 0x80, 0, 0]), i))	# 0x80: the command's CRC follows
	usercode = bit[u + 4:u + 8].hex().upper() if u >= 0 else "00000000"
	sections = [(None, 0, rows), ("END CONFIG DATA", len(rows), [bytes(16)] * (cfg_area - len(rows))),
		("USER MEMORY DATA UFM0", cfg_area, [b"\xff" * 16] + [bytes(16)] * (ufm_pages - 1))]
	total = cfg_area + ufm_pages
	lines = ["\x02*", "NOTE JEDEC file for the configuration flash*"]
	if name:
		lines.append(f"NOTE DESIGN NAME:\t{name}*")
	lines.append(f"NOTE DEVICE NAME:\t{diename}{('-' + package) if package else ''}*")
	w = len(str(total * 128))
	lines += [f"QF{total * 128}*", f"G{1 if secure else 0}*", "F0*"]
	fsum = 0
	for note, first, pages in sections:
		if note:
			lines.append(f"NOTE {note}*")
		lines.append(f"L{first * 128:0{w}d}" if first == 0 else f"L{first * 128}")
		for b in pages:
			lines.append("".join(f"{x:08b}" for x in b))
			fsum += sum(int(f"{x:08b}"[::-1], 2) for x in b)
		lines.append("*")
	lines += [f"C{fsum & 0xFFFF:04X}*", "NOTE User Electronic Signature Data*",
		f"UA{usercode_text}*" if usercode_text is not None else f"UH{usercode}*"]
	text = "\r\n".join(lines) + "\r\n\x03"
	return text + f"{sum(text.encode('ascii')) & 0xFFFF:04X}" + "\r\n"


def check(dirs):
	"""vendor .bit -> flash file, compared with the vendor's flash file: rows, layout, fuse checksum, usercode (the feature row needs the
	design's settings and the header is free text: not compared)"""
	ok = bad = 0
	for d in dirs:
		b, j = os.path.join(d, "dia", "top.bit"), os.path.join(d, "dia", "top.jed")
		if not (os.path.exists(b) and os.path.exists(j)):
			continue
		want = open(j, "rb").read().decode("ascii").replace("\r\n", "\n")
		bit = open(b, "rb").read()
		if xo3d_die(bit):
			try:
				ua = re.search(r"\nUA(.*)\*\n", want)
				got = xo3d_jed(bit, usercode_text=ua and ua.group(1), secure=has_secure(bit)).replace("\r\n", "\n")
			except (ValueError, AssertionError, SystemExit) as e:
				bad += 1; print("FAIL", d, e); continue
			strip = lambda t: re.sub(r"\x02.*?\nQF", "QF", re.sub(r"\x03.*", "", t), flags=re.S)
			if strip(got) == strip(want):
				ok += 1
			else:
				bad += 1
				g, w = strip(got).split("\n"), strip(want).split("\n")
				k = next((i for i in range(min(len(g), len(w))) if g[i] != w[i]), min(len(g), len(w)))
				print("DIFF", d, "line", k, "got", g[k][:60] if k < len(g) else "EOF", "want", w[k][:60] if k < len(w) else "EOF")
			continue
		try:
			stream, uc, die, ebr = flash_stream(open(b, "rb").read())
			ufm = None
			m = re.search(r"NOTE TAG DATA\*\nL(\d+)\n([01\n]+?)\*", want)
			if m:
				ufm = (int(m.group(1)) // 128 - (die[2] - die[3]), [int(r, 2).to_bytes(16, "big") for r in m.group(2).split()])
			m = re.search(r"NOTE EBR_INIT DATA\*\nL(\d+)", want)
			in_ufm = bool(m) and int(m.group(1)) // 128 >= die[2] - (die[3] or 0)
			ua = re.search(r"\nUA(.*)\*\n", want)
			got = jed_text(stream, uc, die, FEATURE_DEFAULT, ufm=ufm, ebr=ebr, ebr_in_ufm=in_ufm, usercode_text=ua and ua.group(1),
				my_assp="NOTE my_ASSP Enabled" in want, secure=has_secure(open(b, "rb").read())).replace("\r\n", "\n")
		except (ValueError, AssertionError, SystemExit) as e:
			bad += 1; print("FAIL", d, e); continue
		strip = lambda t: re.sub(r"\x02.*?\nQF", "QF", re.sub(r"\nE[01]+\n[01]+\*", "", re.sub(r"\x03.*", "", t)), flags=re.S)
		if strip(got) == strip(want):
			ok += 1
		else:
			bad += 1
			g, w = strip(got).split("\n"), strip(want).split("\n")
			k = next((i for i in range(min(len(g), len(w))) if g[i] != w[i]), min(len(g), len(w)))
			print("DIFF", d, "line", k, "got", g[k][:60] if k < len(g) else "EOF", "want", w[k][:60] if k < len(w) else "EOF")
	print(ok, "match,", bad, "differ")
	return bad == 0


def bit_from_jed(path, idcode, ctrl0=0x40000000):
	"""the flash file's configuration stream as a loadable bitstream again (the device check and control register 0 put back, the frame
	CRC taken again): a round trip for tests, the bitstream unpacks to the same configuration"""
	t = open(path, "rb").read().decode("ascii").replace("\r\n", "\n")
	m = re.search(r"\nL0+\n([01\n]+?)\*", t)
	s = b"".join(int(r, 2).to_bytes(16, "big") for r in m.group(1).split())
	p = i0(s)
	head = bytes([0xE2, 0, 0, 0]) + idcode.to_bytes(4, "big") + bytes([0x22, 0, 0, 0]) + ctrl0.to_bytes(4, "big") + b"\xff" * 4
	q = p
	while s[q] not in (0x82, 0xB8):
		q += 1 if s[q] == 0xFF else CMD_LEN[s[q]]
	e = frames_end(s, q, DIES[s[q + 2] << 8 | s[q + 3]][1])
	c = crc_fin(crc16(s[q:e], crc16(nodummy(head + s[p:q]))))
	d = s.rfind(b"\x5e\x00\x00\x00")
	return b"\xff\x00Lattice\x00" + s[:p] + head + s[p:e] + bytes([c >> 8, c & 0xFF]) + s[e + 2:d + 4] + b"\xff" * 4


def secure_bit(bit):
	"""SYSCONFIG CONFIG_SECURE=ON on a bitstream: the command 0xCE in place of the four dummy bytes before LSC_INIT_ADDRESS, as the vendor
	flow writes it (no readback after configuration), the frame CRC taken again"""
	i = bit.find(b"\xff\xff\xbd\xb3")
	if i < 0:
		raise ValueError("no bitstream preamble")
	s = bytearray(bit[i:])
	p = s.find(b"\x46\x00\x00\x00", i0(s))
	if p >= 4 and s[p - 4:p] == bytes([0xCE, 0, 0, 0]):
		return bytes(bit)
	if p < 4 or s[p - 4:p] != b"\xff" * 4:
		raise ValueError("no dummy bytes before LSC_INIT_ADDRESS")
	s[p - 4:p] = bytes([0xCE, 0, 0, 0])
	q = p
	while q < len(s) and s[q] not in (0x82, 0xB8):
		if s[q] == 0xFF:
			q += 1
		else:
			n = CMD_LEN.get(s[q])
			if not n or q + n > len(s):
				raise ValueError(f"unexpected or truncated command 0x{s[q]:02x}")
			q += n
	if q + 4 > len(s):
		raise ValueError("truncated bitstream before frame write command")
	count = s[q + 2] << 8 | s[q + 3]
	if count not in DIES:
		raise ValueError(f"no layout for a die with {count} frames")
	e = frames_end(bytes(s), q, DIES[count][1])
	if e + 2 > len(s):
		raise ValueError("truncated frame CRC")
	c = crc_fin(crc16(bytes(s[q:e]), crc16(nodummy(bytes(s[i0(s):q])))))
	s[e:e + 2] = bytes([c >> 8, c & 0xFF])
	return bytes(bit[:i]) + bytes(s)


def main(argv):
	if argv and argv[0] == "--secure":	# --secure <design.bit>: in place
		# the result first: opening the file for writing empties it, and secure_bit can refuse the bitstream
		b = secure_bit(open(argv[1], "rb").read())
		open(argv[1], "wb").write(b)
		return
	if argv and argv[0] == "--check":
		import glob
		sys.exit(0 if check([d for a in argv[1:] for d in glob.glob(a)]) else 1)
	if argv and argv[0] == "--to-bit":	# --to-bit <design.jed> <idcode hex> <out.bit>
		b = bit_from_jed(argv[1], int(argv[2], 16))
		open(argv[3], "wb").write(b)
		return
	opts = {}
	for k in ("--config", "--package", "--name"):
		if k in argv:
			i = argv.index(k); opts[k] = argv[i + 1]; del argv[i:i + 2]
	if len(argv) != 2:
		sys.exit(__doc__ or "usage: machxo_jed.py <design.bit> <design.jed> [--config C] [--package P] [--name N]")
	bit = open(argv[0], "rb").read()
	sc = read_sysconfig(opts["--config"]) if "--config" in opts else {}
	if xo3d_die(bit):
		text = xo3d_jed(bit, opts.get("--package", ""), opts.get("--name", ""), usercode_text=sc.get("USERCODE_ASCII"),
			secure=has_secure(bit) or sc.get("CONFIG_SECURE", "").upper() == "ON").encode("ascii")
		open(argv[1], "wb").write(text)
		return
	stream, uc, die, ebr = flash_stream(bit)
	text = jed_text(stream, uc, die, feature_row(sc, idcode_of(bit)), opts.get("--package", ""), opts.get("--name", ""), ebr=ebr,
		ebr_in_ufm=sc.get("CONFIGURATION") == "CFG_EBRUFM", usercode_text=sc.get("USERCODE_ASCII"),
		my_assp=sc.get("MY_ASSP", "").upper() == "ON", secure=has_secure(bit) or sc.get("CONFIG_SECURE", "").upper() == "ON").encode("ascii")
	open(argv[1], "wb").write(text)


if __name__ == "__main__":
	main(sys.argv[1:])
