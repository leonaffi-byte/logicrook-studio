#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Independent Spartan-3E and Spartan-6 bitstream decoder using Project Combine.

Reads the configuration frames of a finished Xilinx .bit file (UG332 for
Spartan-3E, UG380 for Spartan-6) and maps every set bit through the pinned
Project Combine database (spartan3.txt / spartan6.txt, 0BSD), completely
independent of Silinx's own bit databases.

Reports:
  - Header, IDCODE, startup clock, and CRC verification
  - Every decoded active feature (routing PIPs/muxes, slice/LUT configs, IOB
    modes/standards/drive/slew, BRAM configs & initialized DATA, DSP/MULT,
    BUFGMUX/clocking, DCM/PLL)
  - Every disagreement: unexplained set bits, invalid enum/mux bit patterns,
    and optional XDL cross-check mismatches.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import re
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
PRJCOMBINE_REV = "234343d23e737e57f2727630e19008b509d7d522"
PRJCOMBINE_HASHES = {
    "spartan3": "40802d9fa2c64a7b30911fe4a8246aaf443c43d5e383cba16dc788ad05983131",
    "spartan6": "013c6f0d3a3b7c1be6a345e522f8e0ad1f23ae1d5627b40c89dfb066358e46d9",
}

# ---------------------------------------------------------------------------
# Independent .bit parsers (UG332 Spartan-3E, UG380 Spartan-6)
# ---------------------------------------------------------------------------


def parse_bit_header(raw: bytes) -> tuple[dict[str, str], int]:
    if len(raw) > 32 * 1024 * 1024:
        raise ValueError("Xilinx .bit file exceeds 32 MiB limit")
    if len(raw) < 16 or raw[0:2] != b"\x00\x09":
        raise ValueError("Invalid Xilinx .bit header preamble")
    idx = 2 + int.from_bytes(raw[0:2], "big")
    if idx + 2 > len(raw) or raw[idx : idx + 2] != b"\x00\x01":
        raise ValueError("Malformed Xilinx .bit header prefix")
    idx += 2
    fields: dict[str, str] = {}
    while idx < len(raw):
        tag = chr(raw[idx])
        idx += 1
        if tag == "e":
            if idx + 4 > len(raw):
                raise ValueError("Truncated 'e' payload length in .bit header")
            plen = int.from_bytes(raw[idx : idx + 4], "big")
            fields["e_len"] = str(plen)
            payload_off = idx + 4
            if len(raw) - payload_off != plen:
                raise ValueError(f"Payload length mismatch: header={plen}, actual={len(raw) - payload_off}")
            return fields, payload_off
        if tag not in ("a", "b", "c", "d"):
            raise ValueError(f"Unexpected .bit header tag {tag!r}")
        if idx + 2 > len(raw):
            raise ValueError(f"Truncated length for .bit header tag {tag!r}")
        flen = int.from_bytes(raw[idx : idx + 2], "big")
        idx += 2
        if idx + flen > len(raw):
            raise ValueError(f"Truncated value for .bit header tag {tag!r}")
        fields[tag] = raw[idx : idx + flen].rstrip(b"\x00").decode("ascii", errors="replace")
        idx += flen
    raise ValueError("Missing 'e' payload section in .bit header")


def _s3e_crc_step(crc: int, reg: int, word: int) -> int:
    for i in range(37):
        bit = ((word >> i) & 1) if i < 32 else ((reg >> (i - 32)) & 1)
        fb = (crc ^ bit) & 1
        crc >>= 1
        if fb:
            crc ^= 0xA001
    return crc


def _s6_crc_step(crc: int, reg: int, word: int) -> int:
    c = ((crc << 1) & 0x3FFFFF) ^ (0x9081 if (crc & 0x200000) else 0)
    return (c ^ (reg << 16) ^ word) & 0x3FFFFF


@dataclass
class ParsedBitstream:
    family: str  # "spartan3" or "spartan6"
    header: dict[str, str]
    idcode: int
    registers: dict[str, list[int]]
    crc_checks: list[tuple[int, int]]
    # Project Combine bit coordinates:
    # main_frames[frame_idx] -> bytearray/bytes of length frame_len (0/1 per bit) or raw words
    frame_len: int
    main_frames_words: list[list[int]]  # big-endian words per frame (32-bit for S3E, 16-bit for S6)
    # S6-only sections:
    bram_frames_words: list[list[int]] = field(default_factory=list)
    iob_words: list[int] = field(default_factory=list)
    rewrites: list[tuple[tuple[int, int], list[int]]] = field(default_factory=list)
    pad_frame_indices: set[int] = field(default_factory=set)

    def get_main_bit(self, frame: int, pc_bit: int) -> int:
        words = self.main_frames_words[frame]
        if self.family == "spartan3":
            # Project Combine parse.rs: word i covers bits [frame_len-(i+1)*32 .. frame_len-i*32) LSB0
            # => pc_bit maps to word i = (frame_len - 1 - pc_bit) // 32, bit_in_word = pc_bit % 32
            widx = (self.frame_len - 1 - pc_bit) >> 5
            bpos = pc_bit & 31
            return (words[widx] >> bpos) & 1
        else:
            widx = (self.frame_len - 1 - pc_bit) >> 4
            bpos = pc_bit & 15
            return (words[widx] >> bpos) & 1

    def get_bram_bit(self, frame: int, pc_bit: int) -> int:
        words = self.bram_frames_words[frame]
        bram_len = len(words) * 16
        widx = (bram_len - 1 - pc_bit) >> 4
        bpos = pc_bit & 15
        return (words[widx] >> bpos) & 1

    def get_iob_bit(self, pc_bit: int) -> int:
        iob_len = len(self.iob_words) * 16
        widx = (iob_len - 1 - pc_bit) >> 4
        bpos = pc_bit & 15
        return (self.iob_words[widx] >> bpos) & 1


def parse_bitstream(raw: bytes) -> ParsedBitstream:
    hdr, payload_off = parse_bit_header(raw)
    part_hdr = hdr.get("b", "").lower()
    sync = raw.find(b"\xAA\x99\x55\x66", payload_off)
    if sync < 0:
        raise ValueError("Missing Xilinx sync word 0xAA995566")
    if part_hdr.startswith("6s"):
        return _parse_s6(raw, sync + 4, hdr)
    elif part_hdr.startswith("3s"):
        return _parse_s3e(raw, sync + 4, hdr)
    # Fallback: sniff IDCODE by trying S6 then S3E
    try:
        return _parse_s6(raw, sync + 4, hdr)
    except Exception:
        return _parse_s3e(raw, sync + 4, hdr)


def _parse_s3e(raw: bytes, start: int, hdr: dict[str, str]) -> ParsedBitstream:
    REG_NAMES = {
        0: "CRC", 1: "FAR", 2: "FDRI", 3: "FDRO", 4: "CMD", 5: "CTL",
        6: "MASK", 7: "STAT", 8: "LOUT", 9: "COR", 10: "MFWR", 11: "FLR",
        12: "KEY", 13: "CBC", 14: "IDCODE",
    }
    nwords = (len(raw) - start) // 4
    words = [int.from_bytes(raw[start + 4 * i : start + 4 * i + 4], "big") for i in range(nwords)]
    regs: dict[str, list[int]] = {}
    crc_checks: list[tuple[int, int]] = []
    fdri: list[int] = []
    crc = 0
    last_reg = 0
    k = 0
    while k < len(words):
        h = words[k]
        k += 1
        t = h >> 29
        op = (h >> 27) & 3
        if t == 1:
            if h == 0x20000000 or op == 0:  # NOP must not clobber last_reg before Type-2 FDRI
                continue
            reg = (h >> 13) & 0x3FFF
            cnt = h & 0x7FF
            if op != 2:  # ignore non-write packets (e.g. READ) without clobbering regs/last_reg/CRC
                k += cnt
                continue
            if k + cnt > len(words):
                raise ValueError("Truncated S3E Type-1 packet")
            last_reg = reg
            data = words[k : k + cnt]
            k += cnt
            if reg == 0:  # CRC
                for d in data:
                    crc_checks.append((d, crc))
                    crc = 0
            elif reg != 8:  # UG332 excludes LOUT from CRC calculation
                for d in data:
                    if reg == 4 and d == 7:  # CMD RCRC
                        crc = 0
                    else:
                        crc = _s3e_crc_step(crc, reg, d)
            rname = REG_NAMES.get(reg, f"R{reg}")
            if cnt:
                regs[rname] = data
            if reg == 2:
                fdri.extend(data)
        elif t == 2:
            if op == 0:
                continue
            cnt = h & 0x7FFFFFF
            if op != 2:
                k += cnt
                continue
            if k + cnt > len(words):
                raise ValueError("Truncated S3E Type-2 packet")
            data = words[k : k + cnt]
            k += cnt
            if last_reg != 8:  # UG332 excludes LOUT from CRC calculation
                for d in data:
                    crc = _s3e_crc_step(crc, last_reg, d)
            if last_reg == 2:
                fdri.extend(data)
                if k < len(words):
                    # Auto-CRC word right after Type 2 FDRI
                    auto = words[k]
                    k += 1
                    crc_checks.append((auto, crc))
                    crc = 0
    flr = regs.get("FLR", [0])[0]
    fw = flr + 1
    if fw <= 1:
        raise ValueError(f"Invalid S3E FLR={flr}")
    # Note: S3E FDRI includes 1 pad frame at the end
    nframes = len(fdri) // fw
    frames = [fdri[i * fw : (i + 1) * fw] for i in range(nframes)]
    idcode = regs.get("IDCODE", [0])[0]
    return ParsedBitstream(
        family="spartan3",
        header=hdr,
        idcode=idcode,
        registers=regs,
        crc_checks=crc_checks,
        frame_len=fw * 32,
        main_frames_words=frames,
        pad_frame_indices={nframes - 1} if nframes > 0 else set(),
    )


def _parse_s6(raw: bytes, start: int, hdr: dict[str, str]) -> ParsedBitstream:
    REG6 = [
        "CRC", "FAR_MAJ", "FAR_MIN", "FDRI", "FDRO", "CMD", "CTL", "MASK",
        "STAT", "LOUT", "COR1", "COR2", "PWRDN_REG", "FLR", "IDCODE", "CWDT",
        "HC_OPT_REG", None, "CSBO", "GENERAL1", "GENERAL2", "GENERAL3",
        "GENERAL4", "GENERAL5", "MODE_REG", "PU_GWE", "PU_GTS", "MFWR",
        "CCLK_FREQ", "SEU_OPT", "EXP_SIGN", "RDBK_SIGN", "BOOTSTS", "EYE_MASK",
        "CBC_REG",
    ]
    nwords = (len(raw) - start) // 2
    words = [int.from_bytes(raw[start + 2 * i : start + 2 * i + 2], "big") for i in range(nwords)]
    regs: dict[str, list[int]] = {}
    crc_checks: list[tuple[int, int]] = []
    chunks: list[tuple[tuple[int, int], list[int]]] = []
    crc = 0
    k = 0
    while k < len(words):
        h = words[k]
        k += 1
        t = h >> 13
        op = (h >> 11) & 3
        reg = (h >> 5) & 0x3F
        if t == 1 and op == 0:
            continue
        if t == 1:
            cnt = h & 0x1F
        elif t == 2:
            if k + 2 > len(words):
                raise ValueError("Truncated S6 Type-2 packet length")
            cnt = (words[k] << 16) | words[k + 1]
            k += 2
        else:
            continue
        if k + cnt > len(words):
            raise ValueError("Truncated S6 packet payload")
        data = words[k : k + cnt]
        k += cnt
        if op != 2:
            continue
        if reg == 0:  # CRC
            if cnt == 2:
                exp = (data[0] << 16) | data[1]
                crc_checks.append((exp, crc))
            continue
        for d in data:
            if reg == 5 and d == 7:  # CMD RCRC
                crc = 0
            else:
                crc = _s6_crc_step(crc, reg, d)
        if reg == 3:  # FDRI
            if cnt:
                far = tuple(regs.get("FAR_MAJ", [0, 0])[:2])
                chunks.append((far, data))
            if t == 2 and k + 2 <= len(words):
                exp = (words[k] << 16) | words[k + 1]
                crc_checks.append((exp, crc))
                k += 2
        else:
            rname = REG6[reg] if reg < len(REG6) and REG6[reg] else f"R{reg}"
            regs[rname] = data
    if not chunks:
        raise ValueError("Spartan-6 bitstream has no FDRI data")
    idcode_w = regs.get("IDCODE", [0, 0])
    idcode = ((idcode_w[0] << 16) | idcode_w[1]) if len(idcode_w) >= 2 else 0
    # Raw FDRI will be split into main / bram / iob once the chip geometry is known
    return ParsedBitstream(
        family="spartan6",
        header=hdr,
        idcode=idcode,
        registers=regs,
        crc_checks=crc_checks,
        frame_len=1040,
        main_frames_words=[chunks[0][1]],  # temporarily holds flat fdri words until split
        rewrites=chunks[1:],
    )


# ---------------------------------------------------------------------------
# Project Combine database loader (spartan3.txt / spartan6.txt)
# ---------------------------------------------------------------------------


def load_prjcombine_text(family: str, db_dir: Path | None = None) -> str:
    candidates: list[Path] = []
    if db_dir is not None:
        candidates.append(db_dir / f"{family}.txt")
    candidates.append(ROOT / "work" / "xilinx" / f"{family}.txt")
    data: bytes | None = None
    for p in candidates:
        if p.is_file():
            data = p.read_bytes()
            break
    if data is None:
        url = f"https://raw.githubusercontent.com/prjunnamed/prjcombine/{PRJCOMBINE_REV}/databases/{family}.txt"
        req = urllib.request.Request(url, headers={"User-Agent": "logicrook-spartan-decode"})
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = resp.read()
    digest = hashlib.sha256(data).hexdigest()
    if digest != PRJCOMBINE_HASHES[family]:
        raise ValueError(f"SHA-256 mismatch for Project Combine {family}.txt: {digest}")
    return data.decode("utf-8")


@dataclass
class BitRef:
    rect: str
    rect_idx: int  # 0 if unindexed
    frame: int
    bit: int
    inv: bool  # True if prefixed with '!'


@dataclass
class BitItem:
    kind: str  # "mux", "enum", "bool", "bitvec", "progbuf", "proginv", "optinv", "pair_mux", "test_mux"
    owner: str  # bel or switchbox name
    name: str
    bits: list[BitRef]
    values: dict[str, int] | None = None  # for mux/enum/pair_mux/test_mux: value_name -> int bitpattern (MSB first as written in 0b...)
    inv_bits: list[bool] = field(default_factory=list)


@dataclass
class TileClass:
    name: str
    bitrects: list[tuple[str, int, str]]  # (base_name, index, spec) in declaration order
    items: list[BitItem]


BITREF_RE = re.compile(r"(!?)([A-Z0-9_]+)(?:\[(\d+)\])?\[(\d+)\]\[(\d+)\]")


def _parse_bitref(tok: str) -> BitRef:
    m = BITREF_RE.fullmatch(tok.strip())
    if not m:
        raise ValueError(f"Cannot parse bitref: {tok!r}")
    return BitRef(
        rect=m.group(2),
        rect_idx=int(m.group(3)) if m.group(3) is not None else 0,
        frame=int(m.group(4)),
        bit=int(m.group(5)),
        inv=m.group(1) == "!",
    )


def _parse_bitrefs(spec: str) -> list[BitRef]:
    return [
        BitRef(
            rect=m.group(2),
            rect_idx=int(m.group(3)) if m.group(3) is not None else 0,
            frame=int(m.group(4)),
            bit=int(m.group(5)),
            inv=m.group(1) == "!",
        )
        for m in BITREF_RE.finditer(spec)
    ]


def parse_tile_classes(txt: str) -> dict[str, TileClass]:
    """Parse all tile_class blocks from Project Combine spartan3.txt / spartan6.txt."""
    result: dict[str, TileClass] = {}
    lines = txt.splitlines()
    n = len(lines)
    i = 0
    while i < n:
        ln = lines[i]
        if ln.startswith("\t\ttile_class ") and ln.endswith("{"):
            tname = ln.strip().split()[1]
            bitrects: list[tuple[str, int, str]] = []
            items: list[BitItem] = []
            owner = ""
            i += 1
            while i < n and lines[i] != "\t\t}":
                s = lines[i].strip()
                if not s or s.startswith("//"):
                    i += 1
                    continue
                if s.startswith("bitrect "):
                    # bitrect MAIN[0]: Vertical (31, rev 64);
                    m = re.match(r"bitrect\s+([A-Z0-9_]+)(?:\[(\d+)\])?:\s*(.+);", s)
                    if m:
                        bitrects.append((m.group(1), int(m.group(2)) if m.group(2) else 0, m.group(3)))
                    i += 1
                    continue
                if s.startswith("switchbox ") or s.startswith("bel "):
                    owner = s.split()[1]
                    i += 1
                    continue
                if s == "}":
                    owner = ""
                    i += 1
                    continue
                if "@" not in s:
                    i += 1
                    continue

                # Statements with '@' (may span multiple lines until ';' or '{')
                stmt = s
                while not stmt.endswith(";") and not stmt.endswith("{") and i + 1 < n:
                    i += 1
                    nxt = lines[i].strip()
                    if nxt and not nxt.startswith("//"):
                        stmt += " " + nxt
                s = stmt
                if s.startswith(("mux ", "test_mux ", "pair_mux ")):
                    kind = s.split()[0]
                    at_idx = s.index("@")
                    lhs = s[len(kind) : at_idx].strip()
                    rhs = s[at_idx + 1 :].strip()
                    brace = rhs.endswith("{")
                    bit_spec = rhs[:-1].strip() if brace else rhs.rstrip(";").strip()
                    brefs = _parse_bitrefs(bit_spec)
                    vals: dict[str, int] = {}
                    if brace:
                        i += 1
                        while i < n and lines[i].strip() != "}":
                            vs = lines[i].strip()
                            if vs and not vs.startswith("//"):
                                m = re.match(r"(.+?)\s*=\s*0b([01]+)\s*,?", vs)
                                if m:
                                    vals[m.group(1).strip()] = int(m.group(2), 2)
                            i += 1
                    items.append(BitItem(kind=kind, owner=owner, name=lhs, bits=brefs, values=vals))
                    i += 1
                    continue
                if s.startswith("attribute "):
                    at_idx = s.index("@")
                    aname = s[len("attribute ") : at_idx].strip()
                    rhs = s[at_idx + 1 :].strip()
                    if rhs.endswith("{"):
                        bit_spec = rhs[:-1].strip()
                        brefs = _parse_bitrefs(bit_spec)
                        vals = {}
                        i += 1
                        while i < n and lines[i].strip() != "}":
                            vs = lines[i].strip()
                            if vs and not vs.startswith("//"):
                                m = re.match(r"(\S+)\s*=\s*0b([01]+)\s*,?", vs)
                                if m:
                                    vals[m.group(1)] = int(m.group(2), 2)
                            i += 1
                        items.append(BitItem(kind="enum", owner=owner, name=aname, bits=brefs, values=vals))
                    else:
                        bit_spec = rhs.rstrip(";").strip()
                        brefs = _parse_bitrefs(bit_spec)
                        kind = "bool" if (len(brefs) == 1 and not bit_spec.startswith("[")) else "bitvec"
                        items.append(BitItem(kind=kind, owner=owner, name=aname, bits=brefs))
                    i += 1
                    continue
                if s.startswith(("progbuf ", "proginv ", "input ")):
                    tok0 = s.split()[0]
                    at_idx = s.index("@")
                    lhs = s[len(tok0) : at_idx].strip()
                    bit_spec = s[at_idx + 1 :].rstrip(";").strip()
                    brefs = _parse_bitrefs(bit_spec)
                    kind = "optinv" if tok0 == "input" else tok0
                    items.append(BitItem(kind=kind, owner=owner, name=lhs, bits=brefs))
                    i += 1
                    continue
                i += 1
            result[tname] = TileClass(name=tname, bitrects=bitrects, items=items)
        i += 1
    return result


# ---------------------------------------------------------------------------
# Device & chip parser + grid expansion (matching expand.rs / expanded.rs)
# ---------------------------------------------------------------------------


def parse_devices_and_chips(txt: str) -> tuple[dict[str, dict], dict[str, str], dict[int, str]]:
    chips = dict(re.findall(r"^chip (\w+) \{\n(.*?)^\}", txt, re.M | re.S))
    devices: dict[str, dict] = {}
    idcode_to_dev: dict[int, str] = {}
    for dname, body in re.findall(r"^device (\w+) \{\n(.*?)^\}", txt, re.M | re.S):
        cm = re.search(r"chip (\w+);", body)
        idm = re.search(r"device_data IDCODE = 0b([01]{32});", body)
        disabled = re.findall(r"disabled ([^;]+);", body)
        idcode = int(idm.group(1), 2) if idm else None
        devices[dname] = {
            "name": dname,
            "chip": cm.group(1) if cm else None,
            "idcode": idcode,
            "disabled": disabled,
        }
        if idcode is not None and dname.startswith("xc") and not dname.endswith("l"):
            idcode_to_dev.setdefault(idcode, dname)
    return devices, chips, idcode_to_dev


@dataclass
class RectMap:
    kind: str  # "main", "bram", "iob", "reg"
    frame: int = 0
    width: int = 0
    bit: int = 0
    height: int = 0
    reg_name: str = ""


@dataclass
class TileInstance:
    label: str
    tcls_name: str
    rects: dict[tuple[str, int], RectMap]


def expand_s6_chip(chip_body: str, disabled: list[str], tclasses: dict[str, TileClass]) -> tuple[dict, list[TileInstance]]:
    """Expand a Spartan-6 chip matching prjcombine/public/spartan6/src/expand.rs."""
    cols_blk = re.search(r"columns \{\n(.*?)\n\t\}", chip_body, re.S).group(1)
    rows_blk = re.search(r"rows \{\n(.*?)\n\t\}", chip_body, re.S).group(1)

    cols: list[dict] = []
    for ln in cols_blk.splitlines():
        s = ln.split("//")[0].strip().rstrip(",")
        if not s:
            continue
        parts = [p.strip() for p in s.split("+")]
        kind = parts[0]
        io_s = "none"
        io_n = "none"
        for p in parts[1:]:
            if p == "io_s":
                io_s = "both"
            elif p == "io_s_inner":
                io_s = "inner"
            elif p == "io_s_outer":
                io_s = "outer"
            elif p == "io_n":
                io_n = "both"
            elif p == "io_n_inner":
                io_n = "inner"
            elif p == "io_n_outer":
                io_n = "outer"
        cols.append({"kind": kind, "io_s": io_s, "io_n": io_n})

    rows: list[dict] = []
    for ln in rows_blk.splitlines():
        s = ln.split("//")[0].strip().rstrip(",")
        if not s:
            continue
        parts = [p.strip() for p in s.split("+")]
        rows.append({"io_w": "io_w" in parts, "io_e": "io_e" in parts})

    ncols = len(cols)
    nrows = len(rows)
    nregs = nrows // 16
    col_clk = next(i for i, c in enumerate(cols) if c["kind"] == "clexl_clk")
    row_clk = nrows // 2

    WIDTH = {
        "clexl": 30, "clexm": 31, "clexl_clk": 31, "bram": 25,
        "dsp": 24, "dsp_gt": 31, "dsp_plus": 31, "io": 30,
    }
    col_width = [WIDTH[c["kind"]] for c in cols]

    # Build frame layout matching fill_frame_info() — plus note Silinx/bitstream has 2 pad frames per row
    # Wait: in raw bitstream FDRI, each row has sum(col_width)+4 + 2 pad frames!
    col_frame: list[list[int]] = []
    spine_frame: list[int] = []
    bram_frame: list[dict[int, int]] = []
    pad_frames: set[int] = set()
    fidx = 0
    bfidx = 0
    for reg in range(nregs):
        spine_frame.append(fidx)
        fidx += 4
        cf = []
        bf = {}
        for c, cd in enumerate(cols):
            cf.append(fidx)
            fidx += col_width[c]
            if cd["kind"] == "bram":
                bf[c] = bfidx
                bfidx += 4
        col_frame.append(cf)
        bram_frame.append(bf)
        pad_frames.add(fidx)
        pad_frames.add(fidx + 1)
        fidx += 2

    total_main_frames = fidx
    total_bram_frames = bfidx  # each is 18 * 1040 bits = 18 * 65 words

    # Build IOB bit offsets matching fill_iob_frame_info()
    iob_frame: dict[tuple[int, int], int] = {}
    reg_frame: dict[str, int] = {}
    iob_len = 0
    # East column (col = ncols-1), bottom to top
    for r in range(nrows):
        if r == row_clk:
            reg_frame["E"] = iob_len
            iob_len += 384
        if rows[r]["io_e"]:
            iob_frame[(ncols - 1, r)] = iob_len
            iob_len += 128
    # North row (row = nrows-1), right to left
    for c in range(ncols - 1, -1, -1):
        if cols[c]["kind"] == "clexl_clk":
            reg_frame["N"] = iob_len
            iob_len += 384
        if cols[c]["io_n"] in ("inner", "both"):
            iob_frame[(c, nrows - 2)] = iob_len
            iob_len += 128
        if cols[c]["io_n"] in ("outer", "both"):
            iob_frame[(c, nrows - 1)] = iob_len
            iob_len += 128
    # West column (col = 0), top to bottom
    for r in range(nrows - 1, -1, -1):
        if rows[r]["io_w"]:
            iob_frame[(0, r)] = iob_len
            iob_len += 128
        if r == row_clk:
            reg_frame["W"] = iob_len
            iob_len += 384
    # South row (row = 0), left to right
    for c in range(ncols):
        if cols[c]["io_s"] in ("inner", "both"):
            iob_frame[(c, 1)] = iob_len
            iob_len += 128
        if cols[c]["io_s"] in ("outer", "both"):
            iob_frame[(c, 0)] = iob_len
            iob_len += 128
        if cols[c]["kind"] == "clexl_clk":
            reg_frame["S"] = iob_len
            iob_len += 384

    def btile_main(c: int, r: int) -> RectMap:
        reg = r // 16
        rd = r % 16
        bit = 64 * rd + (0 if rd < 8 else 16)
        return RectMap("main", col_frame[reg][c], col_width[c], bit, 64)

    def btile_spine(r: int) -> RectMap:
        reg = r // 16
        rd = r % 16
        bit = 64 * rd + (0 if rd < 8 else 16)
        return RectMap("main", spine_frame[reg], 4, bit, 64)

    def btile_hclk(c: int, r: int) -> RectMap:
        reg = r // 16
        return RectMap("main", col_frame[reg][c], col_width[c], 64 * 8, 16)

    def btile_bram(c: int, r: int) -> RectMap:
        reg = r // 16
        rd = r % 16
        return RectMap("bram", bram_frame[reg][c] + rd // 4, 1, 0, 18720)

    def btile_iob(c: int, r: int) -> RectMap:
        return RectMap("iob", 0, 1, iob_frame[(c, r)], 128)

    def btile_clk(d: str) -> RectMap:
        return RectMap("iob", 0, 1, reg_frame[d], 384)

    dis_clb = {int(m.group(1)) for s in disabled for m in [re.fullmatch(r"clb X(\d+)", s)] if m}
    dis_bram = {(int(m.group(1)), int(m.group(2))) for s in disabled for m in [re.fullmatch(r"bram X(\d+) REG(\d+)", s)] if m}
    dis_dsp = {(int(m.group(1)), int(m.group(2))) for s in disabled for m in [re.fullmatch(r"dsp X(\d+) REG(\d+)", s)] if m}

    # Site holes
    site_holes: set[tuple[int, int]] = set()
    for c in range(ncols):
        if cols[c]["io_n"] != "none":
            site_holes.add((c, nrows - 1))
            site_holes.add((c, nrows - 2))
        if cols[c]["io_s"] != "none":
            site_holes.add((c, 0))
            site_holes.add((c, 1))
    site_holes.add((col_clk, row_clk))

    # CMT rows
    if nrows in (64, 80):
        dcms = [(8, "DCM_BUFPLL_BUF_S"), (nrows - 24, "DCM_BUFPLL_BUF_N")]
        plls = [(24, "PLL_BUFPLL_OUT1_S"), (nrows - 8, "PLL_BUFPLL_OUT1_N")]
    elif nrows == 128:
        dcms = [
            (8, "DCM_BUFPLL_BUF_S"),
            (40, "DCM_BUFPLL_BUF_S_MID"),
            (nrows - 56, "DCM_BUFPLL_BUF_N"),
            (nrows - 24, "DCM_BUFPLL_BUF_N_MID"),
        ]
        plls = [
            (24, "PLL_BUFPLL_OUT1_S"),
            (56, "PLL_BUFPLL_OUT0_S"),
            (nrows - 40, "PLL_BUFPLL_OUT0_N"),
            (nrows - 8, "PLL_BUFPLL_OUT1_N"),
        ]
    else:
        dcms = [
            (8, "DCM_BUFPLL_BUF_S"),
            (40, "DCM_BUFPLL_BUF_S_MID"),
            (72, "DCM_BUFPLL_BUF_S_MID"),
            (nrows - 88, "DCM_BUFPLL_BUF_N"),
            (nrows - 56, "DCM_BUFPLL_BUF_N_MID"),
            (nrows - 24, "DCM_BUFPLL_BUF_N_MID"),
        ]
        plls = [
            (24, "PLL_BUFPLL_OUT1_S"),
            (56, "PLL_BUFPLL_S"),
            (88, "PLL_BUFPLL_OUT0_S"),
            (nrows - 72, "PLL_BUFPLL_OUT0_N"),
            (nrows - 40, "PLL_BUFPLL_N"),
            (nrows - 8, "PLL_BUFPLL_OUT1_N"),
        ]

    ioi_cells: set[tuple[int, int]] = set()
    tiles: list[TileInstance] = []

    def add_single(label: str, tcls: str, rmap: RectMap, rname: str = "MAIN") -> None:
        if tcls in tclasses:
            tiles.append(TileInstance(label, tcls, {(rname, 0): rmap}))

    # CMT holes & tiles
    for r, bkind in dcms:
        site_holes.add((col_clk, r - 1))
        site_holes.add((col_clk, r))
        ioi_cells.add((col_clk, r - 1))
        ioi_cells.add((col_clk, r))
        add_single(f"INTF_CMT_IOI_X{col_clk}Y{r-1}", "INTF_CMT_IOI", btile_main(col_clk, r - 1))
        add_single(f"INTF_CMT_IOI_X{col_clk}Y{r}", "INTF_CMT_IOI", btile_main(col_clk, r))
        rmaps = {}
        for i in range(16):
            rmaps[("MAIN", i)] = btile_main(col_clk, r - 8 + i)
            rmaps[("CLK", i)] = btile_spine(r - 8 + i)
        tiles.append(TileInstance(f"CMT_DCM_X{col_clk}Y{r}", "CMT_DCM", rmaps))
        add_single(f"{bkind}_X{col_clk}Y{r}", bkind, btile_spine(r - 7))

    for r, bkind in plls:
        site_holes.add((col_clk, r - 1))
        site_holes.add((col_clk, r))
        ioi_cells.add((col_clk, r))
        add_single(f"INTF_CMT_X{col_clk}Y{r-1}", "INTF_CMT", btile_main(col_clk, r - 1))
        add_single(f"INTF_CMT_IOI_X{col_clk}Y{r}", "INTF_CMT_IOI", btile_main(col_clk, r))
        rmaps = {}
        for i in range(16):
            rmaps[("MAIN", i)] = btile_main(col_clk, r - 8 + i)
            rmaps[("CLK", i)] = btile_spine(r - 8 + i)
        tiles.append(TileInstance(f"CMT_PLL_X{col_clk}Y{r}", "CMT_PLL", rmaps))
        add_single(f"{bkind}_X{col_clk}Y{r}", bkind, btile_spine(r - 7))

    # IO tiles (W, E, N, S)
    for r in range(nrows):
        if rows[r]["io_w"]:
            ioi_cells.add((0, r))
            add_single(f"INTF_IOI_X0Y{r}", "INTF_IOI", btile_main(0, r))
            add_single(f"IOI_WE_X0Y{r}", "IOI_WE", btile_main(0, r))
            add_single(f"IOB_X0Y{r}", "IOB", btile_iob(0, r))
        else:
            add_single(f"INTF_X0Y{r}", "INTF", btile_main(0, r))
            if r == 0:
                add_single("CNR_SW", "CNR_SW", btile_main(0, 0))
            elif r == nrows - 1:
                add_single("CNR_NW", "CNR_NW", btile_main(0, nrows - 1))
        if r % 16 == 8:
            add_single(f"HCLK_IOI_X0Y{r}", "HCLK_IOI", btile_hclk(0, r))

        if rows[r]["io_e"]:
            ioi_cells.add((ncols - 1, r))
            add_single(f"INTF_IOI_X{ncols-1}Y{r}", "INTF_IOI", btile_main(ncols - 1, r))
            add_single(f"IOI_WE_X{ncols-1}Y{r}", "IOI_WE", btile_main(ncols - 1, r))
            add_single(f"IOB_X{ncols-1}Y{r}", "IOB", btile_iob(ncols - 1, r))
        else:
            add_single(f"INTF_X{ncols-1}Y{r}", "INTF", btile_main(ncols - 1, r))
            if r == 0:
                tiles.append(TileInstance("CNR_SE", "CNR_SE", {("MAIN", 0): btile_main(ncols - 1, 0), ("MAIN", 1): btile_main(ncols - 1, 1)}))
            elif r == nrows - 2:
                tiles.append(TileInstance("CNR_NE", "CNR_NE", {("MAIN", 0): btile_main(ncols - 1, nrows - 2), ("MAIN", 1): btile_main(ncols - 1, nrows - 1)}))
        if r % 16 == 8:
            add_single(f"HCLK_IOI_X{ncols-1}Y{r}", "HCLK_IOI", btile_hclk(ncols - 1, r))

    for c in range(ncols):
        if cols[c]["io_n"] != "none":
            for rr, unused in ((nrows - 1, cols[c]["io_n"] == "inner"), (nrows - 2, cols[c]["io_n"] == "outer")):
                ioi_cells.add((c, rr))
                add_single(f"INTF_IOI_X{c}Y{rr}", "INTF_IOI", btile_main(c, rr))
                add_single(f"IOI_SN_X{c}Y{rr}", "IOI_SN", btile_main(c, rr))
                if not unused:
                    add_single(f"IOB_X{c}Y{rr}", "IOB", btile_iob(c, rr))
        if cols[c]["io_s"] != "none":
            for rr, unused in ((0, cols[c]["io_s"] == "inner"), (1, cols[c]["io_s"] == "outer")):
                ioi_cells.add((c, rr))
                add_single(f"INTF_IOI_X{c}Y{rr}", "INTF_IOI", btile_main(c, rr))
                add_single(f"IOI_SN_X{c}Y{rr}", "IOI_SN", btile_main(c, rr))
                if not unused:
                    add_single(f"IOB_X{c}Y{rr}", "IOB", btile_iob(c, rr))

    # INT + INTF + CLE + BRAM + DSP + HCLK
    for c in range(ncols):
        ck = cols[c]["kind"]
        for r in range(nrows):
            itcls = "INT_IOI" if (c, r) in ioi_cells else "INT"
            add_single(f"{itcls}_X{c}Y{r}", itcls, btile_main(c, r))
            if (c, r) not in site_holes and ck in ("bram", "dsp", "dsp_gt", "dsp_plus"):
                add_single(f"INTF_X{c}Y{r}", "INTF", btile_main(c, r))
            if r % 16 == 8:
                add_single(f"HCLK_X{c}Y{r}", "HCLK", btile_hclk(c, r))
        if ck in ("clexl", "clexm", "clexl_clk") and c not in dis_clb:
            tcls = "CLEXM" if ck == "clexm" else "CLEXL"
            htcls = "HCLK_CLEXM" if ck == "clexm" else "HCLK_CLEXL"
            for r in range(nrows):
                if (c, r) in site_holes:
                    continue
                add_single(f"{tcls}_X{c}Y{r}", tcls, btile_main(c, r))
                if r % 16 == 8:
                    add_single(f"{htcls}_X{c}Y{r}", htcls, btile_hclk(c, r))
        elif ck == "bram":
            for r in range(0, nrows, 4):
                if (c, r // 16) in dis_bram or (c, r) in site_holes:
                    continue
                rmaps = {("MAIN", j): btile_main(c, r + j) for j in range(4)}
                rmaps[("DATA", 0)] = btile_bram(c, r)
                tiles.append(TileInstance(f"BRAM_X{c}Y{r}", "BRAM", rmaps))
        elif ck in ("dsp", "dsp_gt", "dsp_plus"):
            for r in range(0, nrows, 4):
                if (c, r // 16) in dis_dsp or (c, r) in site_holes:
                    continue
                rmaps = {("MAIN", j): btile_main(c, r + j) for j in range(4)}
                tiles.append(TileInstance(f"DSP_X{c}Y{r}", "DSP", rmaps))
                if r % 16 == 8:
                    add_single(f"HCLK_CLEXL_X{c}Y{r}", "HCLK_CLEXL", btile_hclk(c, r))

    # Spine: CLKC, HCLK_ROW, CLK_W/E/S/N, PCILOGICSE
    add_single(f"INTF_X{col_clk}Y{row_clk}", "INTF", btile_main(col_clk, row_clk))
    add_single(f"CLKC_X{col_clk}Y{row_clk}", "CLKC", btile_main(col_clk, row_clk))
    for r in range(8, nrows, 16):
        add_single(f"HCLK_ROW_X{col_clk}Y{r}", "HCLK_ROW", btile_spine(r - 1))
    add_single("CLK_W", "CLK_W", btile_clk("W"))
    add_single("CLK_E", "CLK_E", btile_clk("E"))
    add_single("CLK_S", "CLK_S", btile_clk("S"))
    add_single("CLK_N", "CLK_N", btile_clk("N"))
    # PCILOGICSE at W and E (col=0, row_clk) and (col=ncols-1, row_clk)
    add_single("PCILOGICSE_W", "PCILOGICSE", btile_main(0, row_clk))
    add_single("PCILOGICSE_E", "PCILOGICSE", btile_main(ncols - 1, row_clk))

    geom = {
        "ncols": ncols,
        "nrows": nrows,
        "nregs": nregs,
        "row_frames": total_main_frames // nregs,
        "total_main_frames": total_main_frames,
        "total_bram_frames": total_bram_frames,
        "iob_len": iob_len,
        "pad_frames": pad_frames,
        "col_frame": col_frame,
        "col_width": col_width,
        "spine_frame": spine_frame,
        "iob_frame": iob_frame,
        "reg_frame": reg_frame,
    }
    return geom, tiles


def expand_s3e_chip(chip_body: str, tclasses: dict[str, TileClass]) -> tuple[dict, list[TileInstance]]:
    """Expand a Spartan-3E chip matching prjcombine/public/virtex2/src/expand.rs."""
    cols_blk = re.search(r"columns \{\n(.*?)\n\t\}", chip_body, re.S).group(1)
    rows_blk = re.search(r"rows \{\n(.*?)\n\t\}", chip_body, re.S).group(1)
    col_clk = int(re.search(r"col_clk X(\d+);", chip_body).group(1))
    clkv_m = re.search(r"cols_clkv X(\d+), X(\d+);", chip_body)
    cols_clkv = (int(clkv_m.group(1)), int(clkv_m.group(2))) if clkv_m else None
    has_ll = "has_ll;" in chip_body
    dcms_m = re.search(r"dcms (\w+);", chip_body)
    dcms_kind = dcms_m.group(1) if dcms_m else "2"
    rows_ram_m = re.search(r"rows_ram Y(\d+),\s*Y(\d+);", chip_body)
    rows_ram = (int(rows_ram_m.group(1)), int(rows_ram_m.group(2))) if rows_ram_m else None
    rows_hclk = [
        (int(m.group(1)), int(m.group(2)), int(m.group(3)))
        for m in re.finditer(r"row_hclk Y(\d+) = Y(\d+)..Y(\d+);", chip_body)
    ]

    cols: list[dict] = []
    for ln in cols_blk.splitlines():
        s = ln.split("//")[0].strip().rstrip(",")
        if not s:
            continue
        parts = [p.strip() for p in s.split("+")]
        kraw = parts[0]
        if kraw.startswith("bram "):
            kind = "bram_cont"
            bcont = int(kraw.split()[1])
        else:
            kind = kraw
            bcont = 0
        io_spec = parts[1] if len(parts) > 1 else "none"
        cols.append({"kind": kind, "bcont": bcont, "io": io_spec})

    rows: list[str] = []
    for ln in rows_blk.splitlines():
        s = ln.split("//")[0].strip().rstrip(",")
        if not s:
            continue
        rows.append(s)

    ncols = len(cols)
    nrows = len(rows)
    row_mid = nrows // 2

    # Frame layout matching fill_frame_info() for Spartan3E
    fidx = 0
    clkv_frame = 0
    if cols_clkv is None:
        spine_frame = 0
        num_spine = 2
    elif has_ll:
        spine_frame = 2
        num_spine = 4
    else:
        spine_frame = 2
        num_spine = 3
    fidx += num_spine
    term_w_frame = fidx
    fidx += 2
    col_frame = [0] * ncols
    for c, cd in enumerate(cols):
        col_frame[c] = fidx
        if cd["kind"] in ("bram", "bram_cont"):
            continue
        fidx += 19
    term_e_frame = fidx
    fidx += 2
    bram_frame: dict[int, int] = {}
    for c, cd in enumerate(cols):
        if cd["kind"] == "bram":
            bram_frame[c] = fidx
            fidx += 76
    for c, cd in enumerate(cols):
        if cd["kind"] == "bram":
            col_frame[c] = fidx
            fidx += 19
    for c, cd in enumerate(cols):
        if cd["kind"] == "bram_cont":
            col_frame[c] = bram_frame[c - cd["bcont"]] + (cd["bcont"] - 1) * 19

    frame_len = 32 + nrows * 64  # Wait: 16 bottom + nrows*64 + 16 top = 32 + nrows*64 (check vs FLR!)

    def btile_main(c: int, r: int) -> RectMap:
        return RectMap("main", col_frame[c], 19, 16 + 64 * r, 64)

    def btile_bram(c: int, r: int) -> RectMap:
        return RectMap("main", bram_frame[c], 76, 16 + 64 * r, 256)

    def btile_term_h(c: int, r: int) -> RectMap:
        fr = term_w_frame if c == 0 else term_e_frame
        return RectMap("main", fr, 2, 16 + 64 * r, 64)

    def btile_term_v(c: int, r: int) -> RectMap:
        bit = 7 if r == 0 else (16 + 64 * nrows)
        return RectMap("main", col_frame[c], 19, bit, 5)

    def btile_spine(r: int) -> RectMap:
        w = 2 if has_ll else 1
        return RectMap("main", spine_frame, w, 16 + 64 * r, 64)

    def btile_spine_end(r: int) -> RectMap:
        w = 2 if has_ll else 1
        bit = 0 if r == 0 else (16 + 64 * nrows)
        return RectMap("main", spine_frame, w, bit, 16)

    def btile_clkv(c: int, r: int) -> RectMap:
        fr = clkv_frame + (0 if c < col_clk else 1)
        return RectMap("main", fr, 1, 16 + 64 * r, 64)

    def btile_hclk(c: int, r: int) -> RectMap:
        hidx = next(idx for idx, (hm, _, _) in enumerate(rows_hclk) if hm == r)
        if r <= row_mid:
            bit = hidx
        else:
            rh = len(rows_hclk) - hidx - 1
            bit = 16 + 64 * nrows + (11 if has_ll else 12) + rh
        return RectMap("main", col_frame[c], 19, bit, 1)

    tiles: list[TileInstance] = []
    holes: set[tuple[int, int]] = set()

    def add_single(label: str, tcls: str, rmap: RectMap, rname: str = "MAIN") -> None:
        if tcls in tclasses:
            tiles.append(TileInstance(label, tcls, {(rname, 0): rmap}))

    # Project Combine public/virtex2/src/expand.rs::fill_cnr: the corner
    # termination and its general-interconnect switch box are separate.
    for c in (0, ncols - 1):
        for r in (0, nrows - 1):
            add_single(f"INT_CLB_X{c}Y{r}", "INT_CLB", btile_main(c, r))
    add_single("CNR_SW", "CNR_SW_S3E", btile_term_h(0, 0), "TERM_H")
    add_single("CNR_NW", "CNR_NW_S3E", btile_term_h(0, nrows - 1), "TERM_H")
    add_single("CNR_SE", "CNR_SE_S3E", btile_term_h(ncols - 1, 0), "TERM_H")
    add_single("CNR_NE", "CNR_NE_S3E", btile_term_h(ncols - 1, nrows - 1), "TERM_H")

    # DCMs (and holes)
    dcm_pairs: list[tuple[str, int, int]] = []
    if dcms_kind in ("2", "two"):
        dcm_pairs = [("SingleS", col_clk, 1), ("SingleN", col_clk, nrows - 2)]
    elif dcms_kind in ("4", "four"):
        dcm_pairs = [("S", col_clk, 1), ("N", col_clk, nrows - 2)]
    elif dcms_kind in ("8", "eight"):
        dcm_pairs = [
            ("S", col_clk, 1),
            ("N", col_clk, nrows - 2),
            # public/virtex2/src/chip.rs::get_dcm_pairs (Spartan3E)
            ("W", 9, row_mid),
            ("E", ncols - 1 - 9, row_mid),
        ]
    for dkind, cx, cy in dcm_pairs:
        if dkind == "S":
            for x in range(cx - 4, cx + 4):
                for y in range(cy, cy + 4):
                    holes.add((x, y))
            add_single(f"INT_DCM_X{cx-1}Y{cy}", "INT_DCM", btile_main(cx - 1, cy))
            add_single(f"INT_DCM_X{cx}Y{cy}", "INT_DCM", btile_main(cx, cy))
            tiles.append(TileInstance(f"DCM_SW_X{cx-1}Y{cy}", "DCM_S3E_SW", {
                **{("MAIN_C", j): btile_main(cx - 1, cy + j) for j in range(4)},
                **{("MAIN_S", j): btile_main(cx - 4, cy + j) for j in range(4)},
            }))
            tiles.append(TileInstance(f"DCM_SE_X{cx}Y{cy}", "DCM_S3E_SE", {
                **{("MAIN_C", j): btile_main(cx, cy + j) for j in range(4)},
                **{("MAIN_S", j): btile_main(cx + 3, cy + j) for j in range(4)},
            }))
        elif dkind == "SingleS":
            for x in range(cx - 1, cx + 4):
                for y in range(cy, cy + 4):
                    holes.add((x, y))
            add_single(f"INT_DCM_DUMMY_X{cx-1}Y{cy}", "INT_DCM_S3E_DUMMY", btile_main(cx - 1, cy))
            add_single(f"INT_DCM_X{cx}Y{cy}", "INT_DCM", btile_main(cx, cy))
            tiles.append(TileInstance(f"DCM_SE_X{cx}Y{cy}", "DCM_S3E_SE", {
                **{("MAIN_C", j): btile_main(cx, cy + j) for j in range(4)},
                **{("MAIN_S", j): btile_main(cx + 3, cy + j) for j in range(4)},
            }))
        elif dkind == "N":
            for x in range(cx - 4, cx + 4):
                for y in range(cy - 3, cy + 1):
                    holes.add((x, y))
            add_single(f"INT_DCM_X{cx-1}Y{cy}", "INT_DCM", btile_main(cx - 1, cy))
            add_single(f"INT_DCM_X{cx}Y{cy}", "INT_DCM", btile_main(cx, cy))
            tiles.append(TileInstance(f"DCM_NW_X{cx-1}Y{cy}", "DCM_S3E_NW", {
                ("MAIN_C", 0): btile_main(cx - 1, cy),
                ("MAIN_C", 1): btile_main(cx - 1, cy - 3),
                ("MAIN_C", 2): btile_main(cx - 1, cy - 2),
                ("MAIN_C", 3): btile_main(cx - 1, cy - 1),
                ("MAIN_S", 0): btile_main(cx - 4, cy - 3),
                ("MAIN_S", 1): btile_main(cx - 4, cy - 2),
                ("MAIN_S", 2): btile_main(cx - 4, cy - 1),
                ("MAIN_S", 3): btile_main(cx - 4, cy),
            }))
            tiles.append(TileInstance(f"DCM_NE_X{cx}Y{cy}", "DCM_S3E_NE", {
                ("MAIN_C", 0): btile_main(cx, cy),
                ("MAIN_C", 1): btile_main(cx, cy - 3),
                ("MAIN_C", 2): btile_main(cx, cy - 2),
                ("MAIN_C", 3): btile_main(cx, cy - 1),
                ("MAIN_S", 0): btile_main(cx + 3, cy - 3),
                ("MAIN_S", 1): btile_main(cx + 3, cy - 2),
                ("MAIN_S", 2): btile_main(cx + 3, cy - 1),
                ("MAIN_S", 3): btile_main(cx + 3, cy),
            }))
        elif dkind == "SingleN":
            for x in range(cx - 1, cx + 4):
                for y in range(cy - 3, cy + 1):
                    holes.add((x, y))
            add_single(f"INT_DCM_DUMMY_X{cx-1}Y{cy}", "INT_DCM_S3E_DUMMY", btile_main(cx - 1, cy))
            add_single(f"INT_DCM_X{cx}Y{cy}", "INT_DCM", btile_main(cx, cy))
            tiles.append(TileInstance(f"DCM_NE_X{cx}Y{cy}", "DCM_S3E_NE", {
                ("MAIN_C", 0): btile_main(cx, cy),
                ("MAIN_C", 1): btile_main(cx, cy - 3),
                ("MAIN_C", 2): btile_main(cx, cy - 2),
                ("MAIN_C", 3): btile_main(cx, cy - 1),
                ("MAIN_S", 0): btile_main(cx + 3, cy - 3),
                ("MAIN_S", 1): btile_main(cx + 3, cy - 2),
                ("MAIN_S", 2): btile_main(cx + 3, cy - 1),
                ("MAIN_S", 3): btile_main(cx + 3, cy),
            }))
        elif dkind == "W":
            for x in range(cx, cx + 4):
                for y in range(cy - 4, cy + 4):
                    holes.add((x, y))
            add_single(f"INT_DCM_X{cx}Y{cy-1}", "INT_DCM", btile_main(cx, cy - 1))
            add_single(f"INT_DCM_X{cx}Y{cy}", "INT_DCM", btile_main(cx, cy))
            tiles.append(TileInstance(f"DCM_WS_X{cx}Y{cy-1}", "DCM_S3E_WS", {
                ("MAIN_C", 0): btile_main(cx, cy - 1),
                ("MAIN_C", 1): btile_main(cx, cy - 4),
                ("MAIN_C", 2): btile_main(cx, cy - 3),
                ("MAIN_C", 3): btile_main(cx, cy - 2),
                ("MAIN_S", 0): btile_main(cx + 3, cy - 4),
                ("MAIN_S", 1): btile_main(cx + 3, cy - 3),
                ("MAIN_S", 2): btile_main(cx + 3, cy - 2),
                ("MAIN_S", 3): btile_main(cx + 3, cy - 1),
            }))
            tiles.append(TileInstance(f"DCM_WN_X{cx}Y{cy}", "DCM_S3E_WN", {
                **{("MAIN_C", j): btile_main(cx, cy + j) for j in range(4)},
                **{("MAIN_S", j): btile_main(cx + 3, cy + j) for j in range(4)},
            }))
        elif dkind == "E":
            for x in range(cx - 3, cx + 1):
                for y in range(cy - 4, cy + 4):
                    holes.add((x, y))
            add_single(f"INT_DCM_X{cx}Y{cy-1}", "INT_DCM", btile_main(cx, cy - 1))
            add_single(f"INT_DCM_X{cx}Y{cy}", "INT_DCM", btile_main(cx, cy))
            tiles.append(TileInstance(f"DCM_ES_X{cx}Y{cy-1}", "DCM_S3E_ES", {
                ("MAIN_C", 0): btile_main(cx, cy - 1),
                ("MAIN_C", 1): btile_main(cx, cy - 4),
                ("MAIN_C", 2): btile_main(cx, cy - 3),
                ("MAIN_C", 3): btile_main(cx, cy - 2),
                ("MAIN_S", 0): btile_main(cx - 3, cy - 4),
                ("MAIN_S", 1): btile_main(cx - 3, cy - 3),
                ("MAIN_S", 2): btile_main(cx - 3, cy - 2),
                ("MAIN_S", 3): btile_main(cx - 3, cy - 1),
            }))
            tiles.append(TileInstance(f"DCM_EN_X{cx}Y{cy}", "DCM_S3E_EN", {
                **{("MAIN_C", j): btile_main(cx, cy + j) for j in range(4)},
                **{("MAIN_S", j): btile_main(cx - 3, cy + j) for j in range(4)},
            }))

    # BRAM holes
    for c, cd in enumerate(cols):
        if cd["kind"] == "bram":
            b0 = (rows_ram[0] + 1) if rows_ram else 1
            b1 = rows_ram[1] if rows_ram else (nrows - 1)
            for x in range(c, c + 4):
                for y in range(b0, b1):
                    holes.add((x, y))
            for r in range(b0, b1):
                add_single(f"INT_BRAM_X{c}Y{r}", "INT_BRAM_S3E", btile_main(c, r))
                if (r - b0) % 4 == 0:
                    rmaps = {("MAIN", j): btile_main(c, r + j) for j in range(4)}
                    rmaps[("DATA", 0)] = btile_bram(c, r)
                    tiles.append(TileInstance(f"BRAM_X{c}Y{r}", "BRAM_S3E", rmaps))

    # CLBs
    for c, cd in enumerate(cols):
        if cd["kind"] == "io":
            continue
        for r in range(1, nrows - 1):
            if (c, r) in holes:
                continue
            add_single(f"INT_CLB_X{c}Y{r}", "INT_CLB", btile_main(c, r))
            add_single(f"CLB_X{c}Y{r}", "CLB", btile_main(c, r))

    # IOI & IOB (N, S, W, E)
    IOB_N_COUNT = {"io single": 1, "io double 0": 2, "io triple 0": 3, "io quad 0": 4}
    for side, r in (("S", 0), ("N", nrows - 1)):
        for c, cd in enumerate(cols):
            if cd["kind"] == "io":
                continue
            add_single(f"INT_IOI_X{c}Y{r}", "INT_IOI_S3E", btile_main(c, r))
            add_single(f"IOI_X{c}Y{r}", "IOI_S3E", btile_main(c, r))
            add_single(f"RANDOR_X{c}Y{r}", "RANDOR", btile_main(c, r))
            cnt = IOB_N_COUNT.get(cd["io"])
            if cnt:
                tcls = f"IOB_S3E_{side}{cnt}"
                if cnt == 1:
                    tiles.append(TileInstance(f"{tcls}_X{c}Y{r}", tcls, {("TERM", 0): btile_term_v(c, r)}))
                else:
                    tiles.append(TileInstance(f"{tcls}_X{c}Y{r}", tcls, {("TERM", j): btile_term_v(c + j, r) for j in range(cnt)}))

    for side, c in (("W", 0), ("E", ncols - 1)):
        for r in range(1, nrows - 1):
            add_single(f"INT_IOI_X{c}Y{r}", "INT_IOI_S3E", btile_main(c, r))
            add_single(f"IOI_X{c}Y{r}", "IOI_S3E", btile_main(c, r))
            cnt = IOB_N_COUNT.get(rows[r])
            if cnt:
                tcls = f"IOB_S3E_{side}{cnt}"
                if cnt == 1:
                    tiles.append(TileInstance(f"{tcls}_X{c}Y{r}", tcls, {("TERM", 0): btile_term_h(c, r)}))
                else:
                    tiles.append(TileInstance(f"{tcls}_X{c}Y{r}", tcls, {("TERM", j): btile_term_h(c, r + j) for j in range(cnt)}))

    # Clocks: CLK_S_S3E, CLK_N_S3E, CLK_W_S3E, CLK_E_S3E, HCLK, CLKQC_S3E, LLH, LLV_S3E
    tiles.append(TileInstance("CLK_S_S3E", "CLK_S_S3E", {("MAIN", 0): btile_spine(0), ("TERM", 0): btile_spine_end(0)}))
    tiles.append(TileInstance("CLK_N_S3E", "CLK_N_S3E", {("MAIN", 0): btile_spine(nrows - 1), ("TERM", 0): btile_spine_end(nrows - 1)}))
    for side, c in (("W", 0), ("E", ncols - 1)):
        tiles.append(TileInstance(f"CLK_{side}_S3E", f"CLK_{side}_S3E", {
            ("MAIN", 0): btile_main(c, row_mid - 1),
            ("MAIN", 1): btile_main(c, row_mid),
            ("TERM", 0): btile_term_h(c, row_mid - 2),
            ("TERM", 1): btile_term_h(c, row_mid - 1),
            ("TERM", 2): btile_term_h(c, row_mid),
            ("TERM", 3): btile_term_h(c, row_mid + 1),
        }))
    for hm, _, _ in rows_hclk:
        for c in range(ncols):
            add_single(f"HCLK_X{c}Y{hm}", "HCLK", btile_hclk(c, hm), "MAIN")
    if cols_clkv:
        for cc in cols_clkv:
            tiles.append(TileInstance(f"CLKQC_X{cc}", "CLKQC_S3E", {
                ("CLK_S", 0): btile_clkv(cc, row_mid - 1),
                ("CLK_N", 0): btile_clkv(cc, row_mid),
            }))
    if has_ll:
        for r in range(1, nrows - 1):
            add_single(f"LLH_Y{r}", "LLH", btile_spine(r), "CLK")
        hcnt = len(rows_hclk) // 2
        for c in range(1, ncols - 1):
            tiles.append(TileInstance(f"LLV_X{c}", "LLV_S3E", {
                ("LLV_S", 0): RectMap("main", col_frame[c], 19, hcnt, 1),
                ("LLV_N", 0): RectMap("main", col_frame[c], 19, 16 + 64 * nrows + 11 + hcnt, 2),
            }))

    geom = {
        "ncols": ncols,
        "nrows": nrows,
        "total_main_frames": fidx,
        "frame_len": frame_len,
        "col_frame": col_frame,
        "term_w_frame": term_w_frame,
        "term_e_frame": term_e_frame,
        "spine_frame": spine_frame,
        "clkv_frame": clkv_frame,
        "bram_frame": bram_frame,
    }
    return geom, tiles


# ---------------------------------------------------------------------------
# Bitstream decoder + disagreement detector
# ---------------------------------------------------------------------------


def _split_s6_fdri(bs: ParsedBitstream, geom: dict) -> None:
    flat = bs.main_frames_words[0]
    fw = 65
    n_main = geom["total_main_frames"]
    n_bram = geom["total_bram_frames"]
    iob_words_cnt = geom["iob_len"] // 16
    expected = n_main * fw + n_bram * 18 * fw + iob_words_cnt + 1
    if len(flat) != expected:
        raise ValueError(f"S6 FDRI length mismatch: got {len(flat)} words, expected {expected} for geometry")
    main_frames = [flat[i * fw : (i + 1) * fw] for i in range(n_main)]
    off = n_main * fw
    bram_frames = [flat[off + i * 18 * fw : off + (i + 1) * 18 * fw] for i in range(n_bram)]
    off += n_bram * 18 * fw
    iob_words = flat[off : off + iob_words_cnt]
    # Apply rewrites (e.g. RAMB8BWER minor 23 fixup frames) on top of main_frames
    # Rewrite FAR_MAJ[11:8] = row, FAR_MAJ[7:0] = col (0 = spine, 1.. = columns), FAR_MIN = minor
    for far, rwords in bs.rewrites:
        far_maj, far_min = far
        reg = (far_maj >> 8) & 0xF
        col = far_maj & 0xFF
        if col == 0:
            fbase = geom["spine_frame"][reg]
        else:
            fbase = geom["col_frame"][reg][col - 1]
        main_frames[fbase + far_min] = rwords[:fw]
    bs.main_frames_words = main_frames
    bs.bram_frames_words = bram_frames
    bs.iob_words = iob_words
    bs.pad_frame_indices = geom["pad_frames"]


def _resolve_bit(bs: ParsedBitstream, rects: dict[tuple[str, int], RectMap], br: BitRef) -> tuple[tuple[str, int, int], int] | None:
    rm = rects.get((br.rect, br.rect_idx))
    if rm is None:
        return None
    if rm.kind == "main":
        f = rm.frame + br.frame
        b = rm.bit + br.bit
        val = bs.get_main_bit(f, b)
        return ("main", f, b), val
    if rm.kind == "bram":
        f = rm.frame + br.frame
        b = rm.bit + br.bit
        val = bs.get_bram_bit(f, b)
        return ("bram", f, b), val
    if rm.kind == "iob":
        b = rm.bit + br.bit
        val = bs.get_iob_bit(b)
        return ("iob", 0, b), val
    return None


def decode_bitstream(
    raw: bytes,
    *,
    db_dir: Path | None = None,
    device_hint: str | None = None,
    include_routes: bool = False,
) -> dict:
    bs = parse_bitstream(raw)
    txt = load_prjcombine_text(bs.family, db_dir)
    devices, chips, idcode_to_dev = parse_devices_and_chips(txt)
    tclasses = parse_tile_classes(txt)

    dev_name = None
    if device_hint:
        base = device_hint.lower().split("-")[0]
        if base.startswith("xa"):
            base = "xc" + base[2:]
        if base in devices:
            dev_name = base
    if dev_name is None:
        dev_name = idcode_to_dev.get(bs.idcode)
    if dev_name is None or dev_name not in devices:
        raise ValueError(f"Unknown IDCODE 0x{bs.idcode:08x} in Project Combine {bs.family}.txt")

    dev_info = devices[dev_name]
    if dev_info["idcode"] != bs.idcode:
        raise ValueError(
            f"IDCODE mismatch for {dev_name}: bitstream has 0x{bs.idcode:08x}, "
            f"Project Combine expects 0x{dev_info['idcode']:08x}"
        )
    chip_body = chips[dev_info["chip"]]

    if bs.family == "spartan6":
        geom, tiles = expand_s6_chip(chip_body, dev_info["disabled"], tclasses)
        _split_s6_fdri(bs, geom)
    else:
        geom, tiles = expand_s3e_chip(chip_body, tclasses)

    # Collect every set bit (value == 1) in the bitstream, excluding pad frames
    all_set_bits: set[tuple[str, int, int]] = set()
    for fi, fwords in enumerate(bs.main_frames_words):
        if fi in bs.pad_frame_indices:
            continue
        if bs.family == "spartan3":
            for wi, w in enumerate(fwords):
                if not w:
                    continue
                base = bs.frame_len - (wi + 1) * 32
                for j in range(32):
                    if (w >> j) & 1:
                        all_set_bits.add(("main", fi, base + j))
        else:
            for wi, w in enumerate(fwords):
                if not w:
                    continue
                base = bs.frame_len - (wi + 1) * 16
                for j in range(16):
                    if (w >> j) & 1:
                        all_set_bits.add(("main", fi, base + j))
    for fi, fwords in enumerate(bs.bram_frames_words):
        blen = len(fwords) * 16
        for wi, w in enumerate(fwords):
            if not w:
                continue
            base = blen - (wi + 1) * 16
            for j in range(16):
                if (w >> j) & 1:
                    all_set_bits.add(("bram", fi, base + j))
    if bs.iob_words:
        ilen = len(bs.iob_words) * 16
        for wi, w in enumerate(bs.iob_words):
            if not w:
                continue
            base = ilen - (wi + 1) * 16
            for j in range(16):
                if (w >> j) & 1:
                    all_set_bits.add(("iob", 0, base + j))

    # Walk every tile instance and decode every Project Combine bit item
    explained_bits: set[tuple[str, int, int]] = set()
    bit_owners: dict[tuple[str, int, int], list[str]] = {}
    active_features: list[dict] = []
    invalid_features: list[dict] = []
    decoded_luts: dict[str, str] = {}
    decoded_iobs: list[dict] = []
    decoded_bram_data: dict[str, str] = {}

    # An all-zero item cannot contribute an active feature, an invalid
    # encoding or an unexplained set bit. Index the relative coordinates
    # once per tile class instead of materializing millions of zero bits
    # and owner strings (especially on the LX45).
    by_frame = {}
    for kind, frame, bit in all_set_bits:
        by_frame.setdefault((kind, frame), []).append(bit)
    indexes = {}
    for tile in tiles:
        tc = tclasses.get(tile.tcls_name)
        if tc is None:
            continue
        if tc.name not in indexes:
            index = {}
            for j, item in enumerate(tc.items):
                for br in item.bits:
                    frames = index.setdefault((br.rect, br.rect_idx), {})
                    frames.setdefault(br.frame, {}).setdefault(br.bit, []).append(j)
            indexes[tc.name] = index
        candidates = set()
        for key, frames in indexes[tc.name].items():
            rm = tile.rects.get(key)
            if not rm:
                continue
            for offset, items in frames.items():
                frame = rm.frame + offset if rm.kind == "main" else rm.frame
                for bit in by_frame.get((rm.kind, frame), ()):
                    candidates.update(items.get(bit - rm.bit, ()))
        for j in sorted(candidates):
            item = tc.items[j]
            resolved = []
            ok = True
            for br in item.bits:
                r = _resolve_bit(bs, tile.rects, br)
                if r is None:
                    ok = False
                    break
                resolved.append((br, r[0], r[1]))
            if not ok or not resolved:
                continue
            # Record ownership for diagnostics
            for _, pos, raw_v in resolved:
                if not raw_v:
                    continue
                bit_owners.setdefault(pos, []).append(f"{tile.label}.{item.owner}.{item.name}")

            if item.kind in ("mux", "enum", "pair_mux", "test_mux"):
                # Project Combine writes bit vectors MSB-first matching item.bits order;
                # individual '!' inverts the raw bit before matching against 0b... values.
                val_int = 0
                for br, _, raw_v in resolved:
                    eff = (1 - raw_v) if br.inv else raw_v
                    val_int = (val_int << 1) | eff
                inv_map = {}
                for k_name, k_val in (item.values or {}).items():
                    inv_map.setdefault(k_val, []).append(k_name)
                matched = inv_map.get(val_int)
                if matched:
                    # Valid enum/mux value! All set bits participating in this valid item are explained.
                    any_raw_one = False
                    for _, pos, raw_v in resolved:
                        if raw_v:
                            explained_bits.add(pos)
                            any_raw_one = True
                    vname = "/".join(matched)
                    if any_raw_one and vname not in ("off", "NONE", "OFF"):
                        feat = {
                            "tile": tile.label,
                            "owner": item.owner,
                            "name": item.name,
                            "kind": item.kind,
                            "value": vname,
                        }
                        if include_routes and item.name == "MUX_T":
                            feat["positions"] = [pos for _, pos, rv in resolved if rv]
                        active_features.append(feat)
                        if tile.tcls_name.startswith("IOB"):
                            decoded_iobs.append(feat)
                else:
                    # Only flag invalid if at least one bit differs from all-0 raw (or active)
                    if all(raw_v == 0 for _, _, raw_v in resolved):
                        pass
                    else:
                        invalid_features.append({
                            "tile": tile.label,
                            "owner": item.owner,
                            "name": item.name,
                            "kind": item.kind,
                            "raw_bits": "".join(str(rv) for _, _, rv in resolved),
                            "eff_value": f"0b{val_int:0{len(resolved)}b}",
                            "positions": [pos for _, pos, rv in resolved if rv],
                        })
            elif item.kind in ("bool", "progbuf", "proginv", "optinv"):
                br, pos, raw_v = resolved[0]
                eff = (1 - raw_v) if br.inv else raw_v
                # Only raw_v == 1 is a set bit in the bitstream
                if raw_v:
                    explained_bits.add(pos)
                    feat = {
                        "tile": tile.label,
                        "owner": item.owner,
                        "name": item.name,
                        "kind": item.kind,
                        "value": str(eff),
                    }
                    active_features.append(feat)
                    if tile.tcls_name.startswith("IOB"):
                        decoded_iobs.append(feat)
            elif item.kind == "bitvec":
                # LUTs, BRAM DATA, IOB PDRIVE/NDRIVE/SLEW, DCM/PLL params, etc.
                eff_bits = []
                any_raw_one = False
                for br, pos, raw_v in resolved:
                    if raw_v:
                        explained_bits.add(pos)
                        any_raw_one = True
                    eff = (1 - raw_v) if br.inv else raw_v
                    eff_bits.append(eff)
                if any_raw_one:
                    # Hex string (bit 0 = MSB as listed in Project Combine, convert to hex)
                    val_int = 0
                    for eb in eff_bits:
                        val_int = (val_int << 1) | eb
                    hex_len = (len(eff_bits) + 3) // 4
                    hstr = f"0x{val_int:0{hex_len}x}"
                    if item.name in ("F", "G", "A6LUT", "B6LUT", "C6LUT", "D6LUT"):
                        decoded_luts[f"{tile.label}.{item.owner}.{item.name}"] = hstr
                    elif item.name in ("DATA", "DATAP") or item.name.startswith("INIT"):
                        decoded_bram_data[f"{tile.label}.{item.owner}.{item.name}"] = hstr
                    else:
                        feat = {
                            "tile": tile.label,
                            "owner": item.owner,
                            "name": item.name,
                            "kind": "bitvec",
                            "value": hstr,
                        }
                        active_features.append(feat)
                        if tile.tcls_name.startswith("IOB"):
                            decoded_iobs.append(feat)

    # Check unexplained set bits (bits set to 1 that no valid Project Combine item claimed)
    unexplained = sorted(all_set_bits - explained_bits)
    # Classify unexplained bits by region/owner so disagreements are immediately readable
    unexplained_details = []
    for pos in unexplained:
        unexplained_details.append({
            "region": pos[0],
            "frame": pos[1],
            "pc_bit": pos[2],
            "silinx_bit": (bs.frame_len - 1 - pos[2]) if pos[0] == "main" else pos[2],
            "owners": bit_owners.get(pos, []),
        })

    crc_ok = bool(bs.crc_checks) and all(e == c for e, c in bs.crc_checks)
    return {
        "family": bs.family,
        "device": dev_name.upper(),
        "chip": dev_info["chip"],
        "header": bs.header,
        "idcode": f"0x{bs.idcode:08x}",
        "crc_ok": crc_ok,
        "crc_checks": [{"expected": e, "computed": c} for e, c in bs.crc_checks],
        "total_set_bits": len(all_set_bits),
        "explained_set_bits": len(all_set_bits) - len(unexplained),
        "unexplained_set_bits": len(unexplained),
        "invalid_feature_count": len(invalid_features),
        "active_feature_count": len(active_features),
        "active_lut_count": len(decoded_luts),
        "active_bram_data_count": len(decoded_bram_data),
        "unexplained_sample": unexplained_details[:40],
        "invalid_features": invalid_features[:40],
        "decoded_luts": decoded_luts,
        "decoded_bram_data": decoded_bram_data,
        "active_iobs": decoded_iobs,
        **({"features": active_features, "grid": (geom["ncols"], geom["nrows"])} if include_routes else {}),
    }


class S6Routes:
    """Trace combinational I/O paths through decoded muxes, without XDL or Silinx."""

    def __init__(self, report: dict, package: str, db_dir: Path | None = None):
        text = load_prjcombine_text("spartan6", db_dir)
        self.width, self.height = report["grid"]
        self.features = {(f["tile"], f["owner"], f["name"]): f["value"] for f in report["features"]}
        self.luts = report["decoded_luts"]
        part = report["device"].lower()
        body = text.split(f"device {part} {{", 1)[1].split("}", 1)[0]
        bond = dict(re.findall(r"bond (\w+) = (\w+);", body))[package.lower()]
        pins = text.split(f"bond {bond} {{", 1)[1].split("}", 1)[0]
        self.pads = {}
        for pin, side, pos, idx in re.findall(r"pin (\w+) = IOB_([NESW])(\d+)_(\d+);", pins):
            i, n = int(idx), int(pos)
            x, y = {"W": (0, n), "E": (self.width - 1, n),
                    "S": (n, 1 - i // 2), "N": (n, self.height - 2 + i // 2)}[side]
            self.pads[pin] = (x, y, i % 2)
        self.mux = {}
        for (tile, owner, name), value in self.features.items():
            if owner == "INT":
                x, y = map(int, tile.rsplit("_X", 1)[1].split("Y"))
                self.mux[x, y, name] = value
        self.fixed = dict(re.findall(r"permabuf (\S+) = (\S+);", text))
        self.steps = {}
        for kind, direction, body in re.findall(r"connector_class (PASS|TERM)_([NESW]) \{([^}]+)", text):
            for dst, src in re.findall(r"(?:pass|reflect) (\S+) = (\S+);", body):
                self.steps[kind, dst] = (direction, src)
        # Project Combine annotates the fixed BEL/INT connections in each tile class.
        self.wires = {}
        for cls in ("CLEXL", "CLEXM", "IOI_WE", "IOI_SN"):
            body = text.split(f"tile_class {cls} {{", 1)[1].split("\n\t\t}", 1)[0]
            for wire, bel in re.findall(r"// wire (\S+)\s+((?:SLICE|ILOGIC|OLOGIC)\[\d\]\.\S+)", body):
                self.wires[cls, bel] = wire.replace("OUT_BEL", "OUT")

    def source(self, x, y, wire):
        """Walk upstream to an OUT wire. Refuse disconnected or cyclic paths."""
        seen = set()
        while not wire.startswith("OUT["):
            key = x, y, wire
            if key in seen:
                raise ValueError(f"routing cycle at {key}")
            seen.add(key)
            if key in self.mux:
                wire = self.mux[key]
            elif wire in self.fixed:
                wire = self.fixed[wire]
            elif ("PASS", wire) in self.steps:
                direction, src = self.steps["PASS", wire]
                dx, dy = {"N": (0, 1), "S": (0, -1), "W": (-1, 0), "E": (1, 0)}[direction]
                if 0 <= x + dx < self.width and 0 <= y + dy < self.height:
                    x, y, wire = x + dx, y + dy, src
                else:
                    wire = self.steps["TERM", wire][1]
            else:
                raise ValueError(f"no decoded source at {key}")
        return x, y, wire

    def pad(self, pin):
        """Decode the pad's direct data, active-high disable and fabric input wires."""
        x, y, i = self.pads[pin]
        cls = "IOI_WE" if x in (0, self.width - 1) else "IOI_SN"
        tile = f"{cls}_X{x}Y{y}"
        f = self.features
        iob = f"IOB_X{x}Y{y}", f"IOB[{i}]"
        logic = f"OLOGIC[{i}]"
        result = {}
        if f.get((*iob, "OUTPUT_ENABLE")) == "1":
            for key, attr, sel in (("data", "O", "D1"), ("disable", "T", "T1")):
                if f.get((tile, logic, "MUX_" + attr)) != sel:
                    continue
                if (f.get((tile, logic, "ENABLE")) != "1"
                        or f.get((tile, logic, "FF" + attr + "_RANK1_BYPASS")) != "1"
                        or f.get((tile, logic, "MUX_IN_" + attr), "INT") != "INT"):
                    raise ValueError(f"{pin}: inactive or non-fabric {logic}.{sel}")
                result[key] = self.source(x, y, self.wires[cls, f"{logic}.{sel}"])
        if f.get((*iob, "IBUF_MODE"), "").startswith("CMOS_"):
            if f.get((*iob, "I_INV")):
                raise ValueError(f"{pin}: inverted pad input")
            for j in range(2):
                il = f"ILOGIC[{j}]"
                if (f.get((tile, il, "ENABLE")) == "1" and f.get((tile, il, "I_DELAY_ENABLE")) == "0"
                        and f.get((tile, il, "MUX_D"), "IOB_I") == ("IOB_I" if i == j else "OTHER_IOB_I")):
                    result.setdefault("inputs", []).append((x, y, self.wires[cls, f"{il}.FABRICOUT"]))
        return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bit", type=Path, required=True, help="Path to finished Xilinx .bit file")
    ap.add_argument("--device", default=None, help="Optional device hint (e.g. XC6SLX9-CSG324-3)")
    ap.add_argument("--db-dir", type=Path, default=None, help="Directory with spartan3.txt and spartan6.txt")
    ap.add_argument("--json-out", type=Path, default=None, help="Write full JSON report")
    ap.add_argument("--strict", action="store_true", help="Exit 1 if any unexplained bit or invalid feature")
    args = ap.parse_args(argv)

    rep = decode_bitstream(args.bit.read_bytes(), db_dir=args.db_dir, device_hint=args.device)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(rep, indent=2) + "\n", encoding="utf-8")

    print(
        f"{rep['device']} ({rep['header'].get('b','?')}): id={rep['idcode']} crc_ok={rep['crc_ok']} "
        f"set_bits={rep['total_set_bits']} explained={rep['explained_set_bits']} "
        f"unexplained={rep['unexplained_set_bits']} invalid={rep['invalid_feature_count']} "
        f"active_feats={rep['active_feature_count']} luts={rep['active_lut_count']} "
        f"bram_data={rep['active_bram_data_count']}"
    )
    if rep["unexplained_sample"]:
        print(f"  Unexplained bits (first {len(rep['unexplained_sample'])}):")
        for u in rep["unexplained_sample"][:15]:
            print(f"    {u['region']} f={u['frame']} pc_bit={u['pc_bit']} (silinx_bit={u['silinx_bit']}) owners={u['owners']}")
    if rep["invalid_features"]:
        print(f"  Invalid features (first {len(rep['invalid_features'])}):")
        for inv in rep["invalid_features"][:15]:
            print(f"    {inv['tile']}.{inv['owner']}.{inv['name']} ({inv['kind']}): raw={inv['raw_bits']} eff={inv['eff_value']}")
    if args.strict and (not rep["crc_ok"] or rep["unexplained_set_bits"] > 0 or rep["invalid_feature_count"] > 0):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
