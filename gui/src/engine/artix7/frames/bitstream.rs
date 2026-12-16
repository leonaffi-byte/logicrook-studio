//! In-memory port of Project X-Ray's uncompressed Series-7 xc7frames2bit
//! writer. See THIRD_PARTY_LICENSES.md (ISC, Project X-Ray Authors 2017-2020).
//! The packet order, ECC and file header match OpenXC7 930365e9. Always
//! decode the resulting file independently with the installed bitread tool.
use super::super::parts;
use super::{FrameSet, WORDS};
use crate::chipdb::sha256_hex;
use std::path::Path;

const ECC_WORD: usize = 50;
const ECC_MASK: u32 = 0x1fff;
const NOP: u32 = 0x2000_0000;
const ROW_SHIFT: usize = 17;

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

fn begin(out: &mut Vec<u8>, id: u32) -> usize {
    // Bus width detection, sync, reset CRC, configuration options and IDCODE.
    emit(out, &[u32::MAX; 8]);
    emit(
        out,
        &[
            0xbb,
            0x1122_0044,
            u32::MAX,
            u32::MAX,
            0xaa99_5566,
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
        ],
    );
    emit(out, &[NOP; 8]);
    // Start at FAR zero, issue WCFG, then a type-2 FDRI packet.
    emit(out, &[0x3000_2001, 0, 0x3000_8001, 1, NOP, 0x3000_4000, 0]);
    out.len() - 4
}

fn finish(out: &mut Vec<u8>) {
    // CRC reset, restore, last frame, startup, control registers and DESYNC.
    emit(
        out,
        &[
            0x3000_8001,
            7,
            NOP,
            NOP,
            0x3000_8001,
            10,
            NOP,
            0x3000_8001,
            3,
        ],
    );
    emit(out, &[NOP; 100]);
    emit(
        out,
        &[
            0x3000_8001,
            5,
            NOP,
            0x3000_2001,
            0x03be_0000,
            0x3000_c001,
            0x501,
            0x3000_a001,
            0x501,
            0x3000_8001,
            7,
            NOP,
            NOP,
            0x3000_8001,
            13,
        ],
    );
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
        let fdri = begin(&mut out, id);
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
                emit(&mut out, &frame.words[..ECC_WORD]);
                emit(&mut out, &[frame.words[ECC_WORD] | check]);
                emit(&mut out, &frame.words[ECC_WORD + 1..]);
            } else {
                // The tile grid omits real, unused addresses. Keep their
                // positions so subsequent configuration words land correctly.
                out.resize(out.len() + 4 * WORDS, 0);
            }
            // Also pad the last row. The high bits encode bus, half and row.
            if order.get(i + 1).map(|next| next >> ROW_SHIFT) != Some(address >> ROW_SHIFT) {
                out.resize(out.len() + 8 * WORDS, 0);
            }
        }
        if visited != self.frames.len() {
            return Err("Configuration includes frames outside this part".into());
        }
        let size = ((out.len() - fdri - 4) / 4) as u32;
        out[fdri..fdri + 4].copy_from_slice(&(0x5000_0000 | size).to_be_bytes());
        finish(&mut out);
        let bytes = (out.len() - start) as u32;
        out[start - 4..start].copy_from_slice(&bytes.to_be_bytes());
        Ok(out)
    }
}

// The two writers may run in different seconds. Ignore only the decimal
// digits in fields c and d. Keep tags, lengths, separators and every packet.
pub(in crate::engine::artix7) fn same_image(part: &str, a: &[u8], b: &[u8]) -> bool {
    let mut example = Vec::new();
    header(&mut example, part, 0);
    let start = example.len() - 31;
    if a.len() != b.len()
        || a.len() <= example.len()
        || a[..start] != example[..start]
        || b[..start] != example[..start]
    {
        return false;
    }
    for i in start..example.len() - 4 {
        if example[i].is_ascii_digit() {
            if !a[i].is_ascii_digit() || !b[i].is_ascii_digit() {
                return false;
            }
        } else if a[i] != example[i] || b[i] != example[i] {
            return false;
        }
    }
    a[example.len() - 4..] == b[example.len() - 4..]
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

    #[test]
    fn only_date_and_time_can_differ() {
        let part = "xc7a12tcpg238-1";
        let mut a = Vec::new();
        let mut b = Vec::new();
        header(&mut a, part, 0);
        header(&mut b, part, 1_700_000_000);
        begin(&mut a, 0x037c3093);
        begin(&mut b, 0x037c3093);
        assert!(same_image(part, &a, &b));
        assert!(!same_image(part, &[], &[]));
        assert!(!same_image("xc7a25tcpg238-1", &a, &b));
        for i in 0..b.len() {
            b[i] ^= 0x80;
            assert!(!same_image(part, &a, &b));
            b[i] ^= 0x80;
        }
    }
}
