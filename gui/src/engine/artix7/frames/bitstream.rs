//! In-memory port of Project X-Ray's uncompressed Series-7 xc7frames2bit
//! writer. See THIRD_PARTY_LICENSES.md (ISC, Project X-Ray Authors 2017-2020).
//! The packet order, ECC and file header match OpenXC7 930365e9, except that
//! both CRC packets carry a real CRC where xc7frames2bit resets it. Always
//! decode the resulting file independently with the installed bitread tool.
use super::super::parts;
use super::{FrameSet, WORDS};
use crate::chipdb::sha256_hex;
use std::path::Path;
use std::sync::OnceLock;

const ECC_WORD: usize = 50;
const ECC_MASK: u32 = 0x1fff;
const NOP: u32 = 0x2000_0000;
const ROW_SHIFT: usize = 17;
/// Series-7 CRC-32C (Castagnoli) reflected polynomial (UG470).
const CRC32C_POLY: u32 = 0x82F6_3B78;

struct CrcTables {
    byte: [u32; 256],
    reg: [u32; 32],
    zero_frame: [[u32; 256]; 4],
    zero_frame_base: u32,
}

fn crc_shift(mut v: u32, n: u32) -> u32 {
    for _ in 0..n {
        v = if v & 1 != 0 {
            (v >> 1) ^ CRC32C_POLY
        } else {
            v >> 1
        };
    }
    v
}

fn crc_tables() -> &'static CrcTables {
    static TABLES: OnceLock<CrcTables> = OnceLock::new();
    TABLES.get_or_init(|| {
        let mut byte = [0u32; 256];
        for i in 0..256 {
            byte[i] = crc_shift(i as u32, 8);
        }
        let mut reg = [0u32; 32];
        for i in 0..32 {
            reg[i] = crc_shift(i as u32, 5);
        }
        let step_word = |mut c: u32, r: u8, w: u32| -> u32 {
            c ^= w;
            for _ in 0..4 {
                c = (c >> 8) ^ byte[(c & 0xff) as usize];
            }
            (c >> 5) ^ reg[((c ^ r as u32) & 0x1f) as usize]
        };
        let step_zero_frame = |mut c: u32| -> u32 {
            for _ in 0..WORDS {
                c = step_word(c, 2, 0);
            }
            c
        };
        // Precompute the GF(2)-affine transition of a 101-word zero FDRI frame.
        let zero_frame_base = step_zero_frame(0);
        let mut basis = [0u32; 32];
        for i in 0..32 {
            basis[i] = step_zero_frame(1u32 << i) ^ zero_frame_base;
        }
        let mut zero_frame = [[0u32; 256]; 4];
        for (chunk, table) in zero_frame.iter_mut().enumerate() {
            let off = chunk * 8;
            for (v, slot) in table.iter_mut().enumerate() {
                let mut acc = 0u32;
                for bit in 0..8 {
                    if (v >> bit) & 1 != 0 {
                        acc ^= basis[off + bit];
                    }
                }
                *slot = acc;
            }
        }
        CrcTables {
            byte,
            reg,
            zero_frame,
            zero_frame_base,
        }
    })
}

fn crc32c_word(mut crc: u32, reg: u8, word: u32) -> u32 {
    let t = crc_tables();
    crc ^= word;
    for _ in 0..4 {
        crc = (crc >> 8) ^ t.byte[(crc & 0xff) as usize];
    }
    (crc >> 5) ^ t.reg[((crc ^ reg as u32) & 0x1f) as usize]
}

fn crc32c_zero_frame(crc: u32) -> u32 {
    let t = crc_tables();
    t.zero_frame_base
        ^ t.zero_frame[0][(crc & 0xff) as usize]
        ^ t.zero_frame[1][((crc >> 8) & 0xff) as usize]
        ^ t.zero_frame[2][((crc >> 16) & 0xff) as usize]
        ^ t.zero_frame[3][((crc >> 24) & 0xff) as usize]
}

fn regs_crc_from(mut crc: u32, words: &[u32]) -> u32 {
    let mut i = 0;
    while i < words.len() {
        let h = words[i];
        i += 1;
        if h == NOP {
            continue;
        }
        let reg = ((h >> 13) & 0x1f) as u8;
        let count = (h & 0x7ff) as usize;
        for _ in 0..count {
            if i >= words.len() {
                break;
            }
            let v = words[i];
            i += 1;
            if reg == 4 && v == 7 {
                crc = 0;
            } else if reg != 8 {
                crc = crc32c_word(crc, reg, v);
            }
        }
    }
    crc
}

// Parse only the exact region tables in our pinned kit. Different
// packages and IDCODEs can use the same region table. A changed serialization
// also goes through the external packer, which has a full YAML parser.
fn addresses(yaml: &str, part: &str, id: u32) -> Result<Vec<u32>, String> {
    let (digest, count) = match parts::die_name(part) {
        Some("xc7s15") => (
            "39f578785f2a98cf03ea3f402596a03ad3a1dc20a0a72f9db2b1df46545075a3",
            1324,
        ),
        Some("xc7k355t") => (
            "a1a6ea7cc513cfb09cac72e89ec5379e0d924e7169d5686e49e2704bfd648aa5",
            34752,
        ),
        Some("xc7k410t") => (
            "2ac7404b4572a8a4b904038acf4d44f5ed0fe15c6674338f4a3e6b49620935fe",
            39268,
        ),
        Some("xc7k480t") => (
            "05d901a6ff2f55eabcbb7db4885761cd538522c209b8c118e402562c6451b90f",
            46336,
        ),
        Some("xc7s25") => (
            "c72d68f1d0dbc2388ba47e597b7d5ad355461e023f47e46fd5388ed8a384f08d",
            3060,
        ),
        Some("xc7a50t") => (
            "ac93a89b8017feffec2f487d55ca1a2a4a017635b3e781f6ebb7fafed950da43",
            5408,
        ),
        Some("xc7a100t") => (
            "5174105d1e45010d0c807fe010998ead0eb95eef9d021036964ff34a95f64f35",
            9448,
        ),
        Some("xc7a200t") => (
            "b0ad33398198959e599b7122d3cfc20e4529195fb1b42df01cf9aa9b3115f0e8",
            24060,
        ),
        Some("xc7k160t") => (
            "8e50ef9892babd9f07bf7cd5fab78f81552d2969ee3f6a3aa965c75f8ab5aaa1",
            16540,
        ),
        Some("xc7k325t") => (
            "e3f23bd6c0fe0ce92b594b15de54d1c4994119e566d40250d2bab536ce1c7842",
            28292,
        ),
        Some("xc7k70t") => (
            "7de3f5cd521201eb1017edff7a28384fbd8954847d1ad1367936f321d25d11c1",
            7432,
        ),
        Some("xc7s100") => (
            "ab811a5d00652ac53eb3e895e8c4a94e14e62f0feca1363a4aab240e329fcfb1",
            9104,
        ),
        Some("xc7s50") => (
            "ac93a89b8017feffec2f487d55ca1a2a4a017635b3e781f6ebb7fafed950da43",
            5408,
        ),
        Some("xc7z010") => (
            "3abad04a2b1f4bc6a4cbe8976e27b4a5042c14e3089d5620a16d069abaacebc0",
            5144,
        ),
        Some("xc7z015") => (
            "81641636a2537a05b1de77634f1036d7c030c8a186d65fc21709108c8d06bcd6",
            8672,
        ),
        Some("xc7z020") => (
            "78ac8a1f29f2850aa39e40d11d91610516c04562ea2a03c00a55d78a8e6b203d",
            9996,
        ),
        Some("xc7z030") => (
            "45ee0f5cf807f10e20952ddc5e5c0184f13dd984293781e9141ac262c7d0df4e",
            14780,
        ),
        Some("xc7z045") => (
            "e8275aa8d695814d2144ac82123aba39637a27b5cf7c4d64cf70ccfd8664c4c1",
            32940,
        ),
        Some("xc7z100") => (
            "4494da3e4d06fa093a72e180933a91feff1a327140e6d7f06f5c5ae50230cb7d",
            43076,
        ),
        _ => return Err("Unsupported 7-series geometry".into()),
    };
    let header = format!("!<xilinx/xc7series/part>\nidcode: {id:#x}\nglobal_clock_regions:\n");
    let table = yaml
        .strip_prefix(&header)
        .ok_or("Part or IDCODE mismatch")?;
    if sha256_hex(table.as_bytes()) != digest {
        return Err("Unqualified frame layout".into());
    }
    let number = |s: &str| s.parse::<u32>().map_err(|_| "Invalid frame coordinate");
    let mut out = Vec::with_capacity(count);
    let (mut half, mut row, mut block, mut column) = (0, 0, 0, 0);
    for line in table.lines() {
        // XC7S6 and XC7S15 have just one top row. X-Ray emits an
        // explicit empty map for the bottom half in this pinned layout.
        if line.trim() == "{}" {
            continue;
        }
        let (key, value) = line.trim().split_once(':').ok_or("Invalid frame layout")?;
        match value.trim() {
            "!<xilinx/xc7series/global_clock_region>" => half = u32::from(key == "bottom"),
            "!<xilinx/xc7series/row>" => row = number(key)?,
            "!<xilinx/xc7series/configuration_bus>" => {
                block = match key {
                    "CLB_IO_CLK" => 0,
                    "BLOCK_RAM" => 1,
                    _ => return Err("Unsupported configuration bus".into()),
                }
            }
            "!<xilinx/xc7series/configuration_column>" => column = number(key)?,
            "" => continue,
            n if key == "frame_count" => {
                let base = (block << 23) | (half << 22) | (row << ROW_SHIFT) | (column << 7);
                out.extend(base..base + number(n)?);
            }
            _ => return Err("Unsupported layout field".into()),
        }
    }
    out.sort_unstable();
    if out.len() != count || out.windows(2).any(|p| p[0] == p[1]) {
        return Err("Unexpected Series-7 frame inventory".into());
    }
    Ok(out)
}

// The Hamming syndrome uses the hardware's bit numbering, skipping the
// parity positions. Visit only set bits. The thirteenth bit is overall parity.
fn ecc(words: &[u32; WORDS]) -> u32 {
    let mut syndrome = 0u32;
    for (i, &value) in words.iter().enumerate() {
        let mut bits = if i == ECC_WORD {
            value & !ECC_MASK
        } else {
            value
        };
        if bits == 0 {
            continue;
        }
        let base = (i as u32 * 32)
            + match i {
                0..=6 => 0x1320,
                7..=37 => 0x1340,
                _ => 0x1360,
            };
        while bits != 0 {
            syndrome ^= base + bits.trailing_zeros();
            bits &= bits - 1;
        }
    }
    syndrome ^ (((syndrome & 0xfff).count_ones() & 1) << 12)
}

fn field(out: &mut Vec<u8>, tag: u8, value: &str) {
    out.push(tag);
    out.extend_from_slice(&((value.len() + 1) as u16).to_be_bytes());
    out.extend_from_slice(value.as_bytes());
    out.push(0);
}

fn header(out: &mut Vec<u8>, part: &str, now: u64) {
    let utc = crate::workspace::format_utc_compact(now);
    out.extend_from_slice(b"\x00\x09\x0f\xf0\x0f\xf0\x0f\xf0\x0f\xf0\x00\x00\x01");
    // Preserve the xc7frames2bit file format, including its generator field.
    field(out, b'a', "design.frames;Generator=xc7frames2bit");
    field(out, b'b', part);
    field(out, b'c', &utc[..10].replace('-', "/"));
    field(out, b'd', &format!("{}:{:02}", &utc[11..16], now % 60));
    out.push(b'e');
    out.extend_from_slice(&[0; 4]);
}

fn emit(out: &mut Vec<u8>, words: &[u32]) {
    for word in words {
        out.extend_from_slice(&word.to_be_bytes());
    }
}

fn begin(out: &mut Vec<u8>, id: u32) -> (usize, u32) {
    // Bus width detection, sync, reset CRC, configuration options and IDCODE.
    emit(out, &[u32::MAX; 8]);
    emit(out, &[0xbb, 0x1122_0044, u32::MAX, u32::MAX, 0xaa99_5566]);
    let head_a = [
        NOP,
        0x3002_2001,
        0,
        0x3002_0001,
        0,
        0x3000_8001,
        0,
        NOP,
        0x3000_8001,
        7,
        NOP,
        NOP,
        0x3002_6001,
        0,
        0x3001_2001,
        0x0200_3fe5,
        0x3001_c001,
        0,
        0x3001_8001,
        id,
        0x3000_8001,
        9,
        NOP,
        0x3000_c001,
        0x401,
        0x3000_a001,
        0x501,
        0x3000_c001,
        0,
        0x3003_0001,
        0,
    ];
    let head_b = [0x3000_2001, 0, 0x3000_8001, 1, NOP];
    emit(out, &head_a);
    emit(out, &[NOP; 8]);
    // Start at FAR zero, issue WCFG, then a type-2 FDRI packet.
    emit(out, &head_b);
    let crc = regs_crc_from(regs_crc_from(0, &head_a), &head_b);
    emit(out, &[0x3000_4000, 0]);
    (out.len() - 4, crc)
}

fn finish(out: &mut Vec<u8>, crc1: u32) {
    // Emit global Series-7 CRC-32C (`0x3000_0001`), restore, last frame, startup,
    // control registers, trailing CRC-32C, and DESYNC (UG470).
    const TAIL_A: &[u32] = &[
        NOP,
        NOP,
        0x3000_8001,
        10,
        NOP,
        0x3000_8001,
        3,
    ];
    const TAIL_B: &[u32] = &[
        0x3000_8001,
        5,
        NOP,
        0x3000_2001,
        0x03be_0000,
        0x3000_c001,
        0x501,
        0x3000_a001,
        0x501,
    ];
    emit(out, &[0x3000_0001, crc1]);
    emit(out, TAIL_A);
    emit(out, &[NOP; 100]);
    emit(out, TAIL_B);
    let crc2 = regs_crc_from(regs_crc_from(0, TAIL_A), TAIL_B);
    emit(out, &[0x3000_0001, crc2, NOP, NOP, 0x3000_8001, 13]);
    emit(out, &[NOP; 400]);
}

impl FrameSet {
    pub(in crate::engine::artix7) fn image(
        &self,
        part: &str,
        layout: &Path,
    ) -> Result<Vec<u8>, String> {
        let yaml = std::fs::read_to_string(layout).map_err(|e| e.to_string())?;
        let id = parts::idcode(part).ok_or("Missing 7-series IDCODE")?;
        let order = addresses(&yaml, part, id)?;
        let mut out = Vec::with_capacity(4096 + order.len() * WORDS * 4 + 24 * WORDS * 4);
        header(&mut out, part, crate::workspace::now_secs());
        let start = out.len();
        let (fdri, mut crc) = begin(&mut out, id);
        let mut visited = 0;
        for (i, &address) in order.iter().enumerate() {
            if let Some(frame) = self.frames.get(&address) {
                visited += 1;
                // The input contains configuration bits only. Let bitread
                // remove the newly calculated ECC during independent readback.
                if frame.words[ECC_WORD] & ECC_MASK != 0 {
                    return Err("Frame contains data in ECC positions".into());
                }
                let check = ecc(&frame.words);
                for (w_idx, &w) in frame.words.iter().enumerate() {
                    let word = if w_idx == ECC_WORD { w | check } else { w };
                    out.extend_from_slice(&word.to_be_bytes());
                    crc = crc32c_word(crc, 2, word);
                }
            } else {
                // The tile grid omits real, unused addresses. Keep their
                // positions so subsequent configuration words land correctly.
                out.resize(out.len() + 4 * WORDS, 0);
                crc = crc32c_zero_frame(crc);
            }
            // Also pad the last row (2 zero frames). The high bits encode bus, half and row.
            if order.get(i + 1).map(|next| next >> ROW_SHIFT) != Some(address >> ROW_SHIFT) {
                out.resize(out.len() + 8 * WORDS, 0);
                crc = crc32c_zero_frame(crc32c_zero_frame(crc));
            }
        }
        if visited != self.frames.len() {
            return Err("Configuration includes frames outside this part".into());
        }
        let size = ((out.len() - fdri - 4) / 4) as u32;
        out[fdri..fdri + 4].copy_from_slice(&(0x5000_0000 | size).to_be_bytes());
        finish(&mut out, crc);
        let bytes = (out.len() - start) as u32;
        out[start - 4..start].copy_from_slice(&bytes.to_be_bytes());
        Ok(out)
    }
}

/// The packets of a native image as xc7frames2bit writes them: it puts the command RCRC where the
/// native writer puts a CRC. Walks every packet and checks both CRC values on the way (UG470).
fn without_crc(packets: &[u8]) -> Result<Vec<u8>, String> {
    let mut out = packets.to_vec();
    let word = |at: usize| packets.get(at..at + 4).map(|w| u32::from_be_bytes(w.try_into().unwrap()));
    let sync = 0xaa99_5566u32.to_be_bytes();
    let mut pos = packets.windows(4).position(|w| w == sync).ok_or("Missing sync word")? + 4;
    let (mut crc, mut reg, mut checks) = (0, 0, 0);
    while let Some(head) = word(pos) {
        let start = pos;
        pos += 4;
        if head == NOP {
            continue;
        }
        let count = if head >> 18 == 0x0c00 && (head >> 11) & 3 == 0 {
            reg = ((head >> 13) & 0x1f) as u8;
            head & 0x7ff
        } else if head >> 27 == 10 && reg == 2 {
            head & 0x07ff_ffff
        } else {
            return Err(format!("Invalid packet header 0x{head:08x}"));
        };
        for _ in 0..count {
            let value = word(pos).ok_or("Truncated packet")?;
            pos += 4;
            if reg == 0 {
                if (count, value) != (1, crc) {
                    return Err(format!("CRC-32C mismatch: got 0x{value:08x}, expected 0x{crc:08x}"));
                }
                checks += 1;
                out[start..pos].copy_from_slice(&[0x30, 0, 0x80, 1, 0, 0, 0, 7]);
                crc = 0;
            } else if reg == 4 && value == 7 {
                crc = 0;
            } else if reg != 8 {
                crc = crc32c_word(crc, reg, value);
            }
        }
    }
    if pos != packets.len() || checks != 2 {
        return Err(format!("Expected two CRC packets, found {checks}"));
    }
    Ok(out)
}

// The two writers may run in different seconds. Ignore only the decimal
// digits in fields c and d. Keep tags, lengths, separators and every packet,
// apart from the two CRC packets of the native image.
pub(in crate::engine::artix7) fn same_image(part: &str, native: &[u8], reference: &[u8]) -> bool {
    let mut example = Vec::new();
    header(&mut example, part, 0);
    let start = example.len() - 31;
    if native.len() != reference.len()
        || native.len() <= example.len()
        || native[..start] != example[..start]
        || reference[..start] != example[..start]
    {
        return false;
    }
    for i in start..example.len() - 4 {
        if example[i].is_ascii_digit() {
            if !native[i].is_ascii_digit() || !reference[i].is_ascii_digit() {
                return false;
            }
        } else if native[i] != example[i] || reference[i] != example[i] {
            return false;
        }
    }
    let packets = example.len();
    native[packets - 4..packets] == reference[packets - 4..packets]
        && without_crc(&native[packets..]).is_ok_and(|image| image == reference[packets..])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn single_bit_positions_and_reserved_parity() {
        let mut words = [0; WORDS];
        for (word, base) in [
            (0, 0x1320u32),
            (6, 0x13e0),
            (7, 0x1420),
            (37, 0x17e0),
            (38, 0x1820),
            (100, 0x1fe0),
        ] {
            for bit in 0..32 {
                words[word] = 1 << bit;
                let value = base + bit;
                assert_eq!(
                    ecc(&words),
                    value ^ (((value & 0xfff).count_ones() & 1) << 12)
                );
                words[word] = 0;
            }
        }
        words[50] = ECC_MASK;
        assert_eq!(ecc(&words), 0);
        words[50] |= 1 << 13;
        assert_ne!(ecc(&words), 0);
    }

    const PART: &str = "xc7a35tcpg236-1";
    const ID: u32 = 0x0362_d093;

    /// A small image with one used frame, and the offset of its FDRI packet.
    fn sample(now: u64) -> (Vec<u8>, usize) {
        let mut raw = Vec::new();
        header(&mut raw, PART, now);
        let start = raw.len();
        let (fdri, mut crc) = begin(&mut raw, ID);
        let mut frame = [0u32; WORDS];
        frame[0] = 0xa5a5_5a5a;
        frame[50] = 0x0001_0000;
        frame[50] |= ecc(&frame);
        frame[100] = 0xdead_beef;
        for &w in &frame {
            raw.extend_from_slice(&w.to_be_bytes());
            crc = crc32c_word(crc, 2, w);
        }
        // Two zero padding frames
        raw.resize(raw.len() + 8 * WORDS, 0);
        crc = crc32c_zero_frame(crc32c_zero_frame(crc));
        let size = ((raw.len() - fdri - 4) / 4) as u32;
        raw[fdri..fdri + 4].copy_from_slice(&(0x5000_0000 | size).to_be_bytes());
        finish(&mut raw, crc);
        let bytes = (raw.len() - start) as u32;
        raw[start - 4..start].copy_from_slice(&bytes.to_be_bytes());
        (raw, fdri)
    }

    /// The same image from xc7frames2bit: RCRC in place of both CRC packets.
    fn reference(now: u64) -> Vec<u8> {
        let mut raw = sample(now).0;
        let packets: Vec<_> = raw.windows(4).enumerate().filter(|(_, w)| *w == [0x30, 0, 0, 1]).map(|(i, _)| i).collect();
        assert_eq!(packets.len(), 2);
        for at in packets {
            raw[at..at + 8].copy_from_slice(&[0x30, 0, 0x80, 1, 0, 0, 0, 7]);
        }
        raw
    }

    #[test]
    fn comparison_allows_only_the_time_and_two_right_crc_packets() {
        let (native, _) = sample(0);
        let want = reference(1_700_000_000);
        assert!(same_image(PART, &native, &want));
        assert!(!same_image(PART, &[], &[]));
        assert!(!same_image("xc7a25tcpg238-1", &native, &want));
        // The reference tool never writes a CRC, and the native writer always does.
        assert!(!same_image(PART, &native, &native));
        assert!(!same_image(PART, &want, &want));
        for (mut a, mut b, first) in [(native.clone(), want.clone(), true), (native, want, false)] {
            for i in 0..a.len() {
                let image = if first { &mut a } else { &mut b };
                image[i] ^= 0x80;
                assert!(!same_image(PART, &a, &b), "byte {i}");
                let image = if first { &mut a } else { &mut b };
                image[i] ^= 0x80;
            }
        }
    }

    #[test]
    fn crc_matches_the_bit_serial_definition() {
        // UG470: 32 data bits, then the 5-bit register address, least significant bit first
        let serial = |crc: u32, reg: u8, word: u32| {
            (0..37).fold(crc, |crc, bit| {
                let input = (((u64::from(reg) << 32) | u64::from(word)) >> bit) as u32 & 1;
                crc_shift(crc ^ input, 1)
            })
        };
        let mut want = 0;
        let mut got = 0;
        for i in 0..2000u32 {
            let (reg, word) = ((i % 31) as u8, i.wrapping_mul(0x9e37_79b9));
            want = serial(want, reg, word);
            got = crc32c_word(got, reg, word);
            assert_eq!(got, want);
            // the shortcut for an empty frame
            if i % 100 == 0 {
                let slow = (0..WORDS).fold(got, |crc, _| crc32c_word(crc, 2, 0));
                assert_eq!(crc32c_zero_frame(got), slow);
            }
        }
    }

    #[test]
    fn image_carries_two_crc_packets_that_cover_every_register() {
        let (raw, fdri) = sample(1_700_000_000);
        let mut head = Vec::new();
        header(&mut head, PART, 0);
        let packets = head.len();
        assert!(without_crc(&raw[packets..]).is_ok());
        // Single-bit flips in the IDCODE, the frame data or the last CTL0 value must fail the CRC.
        let id = raw.windows(4).position(|w| w == ID.to_be_bytes()).unwrap();
        let ctl0 = raw.len() - 407 * 4 + 3;
        for (label, offset) in [("IDCODE", id + 3), ("frame", fdri + 8), ("CTL0", ctl0)] {
            let mut corrupt = raw.clone();
            corrupt[offset] ^= 1;
            let err = without_crc(&corrupt[packets..]).expect_err(label);
            assert!(err.contains("CRC-32C mismatch"), "{label}: {err}");
        }
    }
}
