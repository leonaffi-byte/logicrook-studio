// SPDX-License-Identifier: MPL-2.0
//! Check Apicula's uncompressed GW1/GW2 .fs output before accepting an untimed build.
//! See apycula/bslib.py and Bitstream_GW1_2 in apycula/gowin_pack.py.
//! This checks the file, not the physical part, speed grade or board wiring.
use std::path::Path;

pub(in crate::engine) fn check(path: &Path, die: &str) -> Result<String, String> {
    let text = std::fs::read_to_string(path).map_err(|err| err.to_string())?;
    let frames = validate(&text, die)?;
    Ok(format!(
        "Checked {die} device ID, {frames} frame CRCs and configuration checksum in the bitstream file."
    ))
}

fn crc16_arc(mut crc: u16, bytes: &[u8]) -> u16 {
    for &byte in bytes {
        crc ^= u16::from(byte);
        for _ in 0..8 {
            crc = (crc >> 1) ^ if crc & 1 == 1 { 0xa001 } else { 0 };
        }
    }
    crc
}

fn decode(line: Option<&str>, len: usize) -> Result<Vec<u8>, String> {
    let bits = line.ok_or("truncated image")?.as_bytes();
    if bits.len() != len * 8 {
        return Err(format!("expected {} bits, got {}", len * 8, bits.len()));
    }
    let mut bytes = Vec::with_capacity(len);
    for chunk in bits.chunks_exact(8) {
        let mut byte = 0u8;
        for &bit in chunk {
            if !matches!(bit, b'0' | b'1') {
                return Err("nonbinary configuration data".into());
            }
            byte = (byte << 1) | (bit - b'0');
        }
        bytes.push(byte);
    }
    Ok(bytes)
}

fn validate(text: &str, die: &str) -> Result<usize, String> {
    // IDCODE write, fuse rows, bytes per row, number of block RAM rows.
    // Apicula appends 256 frames per RAM row when it emits initialization data.
    let (id, rows, width, ram_rows) = match die {
        "GW1NZ-1" => (0x0600_0000_0100_681b_u64, 274, 152, 1),
        "GW2A-18" => (0x0600_0000_0000_081b_u64, 1342, 422, 3),
        _ => return Err(format!("unknown untimed device {die}")),
    };
    let mut lines = text.lines().filter(|l| !l.starts_with("//"));
    if decode(lines.next(), 20)? != [0xff; 20]
        || decode(lines.next(), 2)? != [0xff; 2]
        || decode(lines.next(), 2)? != [0xa5, 0xc3]
    {
        return Err("invalid synchronization sequence".into());
    }
    let device = decode(lines.next(), 8)?;
    if device != id.to_be_bytes() {
        return Err(format!("wrong device ID for {die}"));
    }
    // The first frame CRC covers the header except sync and SPI address.
    let mut crc = crc16_arc(0, &device);
    for (cmd, len) in [(0x10, 8), (0x51, 8), (0x0b, 4), (0xd2, 8), (0x12, 4)] {
        let data = decode(lines.next(), len)?;
        if data[0] != cmd || (cmd == 0x10 && data[6] & 0x20 != 0) {
            return Err("unexpected or compressed configuration header".into());
        }
        if cmd != 0xd2 {
            crc = crc16_arc(crc, &data);
        }
    }
    let count = decode(lines.next(), 4)?;
    let frames = usize::from(u16::from_be_bytes([count[2], count[3]]));
    if count[..2] != [0x3b, 0x80] || (frames != rows && frames != rows + 256 * ram_rows) {
        return Err(format!("invalid frame count for {die}"));
    }
    crc = crc16_arc(crc, &count);
    let mut sum = 0u16;
    let restart = crc16_arc(0, &[0xff; 6]);
    for row in 0..frames {
        let bytes = decode(lines.next(), width + 8)?;
        let (data, tail) = bytes.split_at(width);
        if tail[2..] != [0xff; 6] || tail[..2] != crc16_arc(crc, data).to_le_bytes() {
            return Err(format!("bad CRC or padding in frame {}", row + 1));
        }
        crc = restart;
        // The footer checksum covers the main array, excluding RAM data.
        if row < rows {
            for word in data.chunks_exact(2) {
                sum = sum.wrapping_add(u16::from_be_bytes([word[0], word[1]]));
            }
        }
    }
    let mut end = [0xff; 20];
    end[18..].copy_from_slice(&[0x34, 0x73]);
    let checksum = (0x0a00_0000_0000_0000_u64 | u64::from(sum)).to_be_bytes();
    if decode(lines.next(), 20)? != end
        || decode(lines.next(), 8)? != checksum
        || decode(lines.next(), 8)? != [0xff; 8]
        || decode(lines.next(), 4)? != [8, 0, 0, 0]
        || decode(lines.next(), 8)? != [0xff; 8]
        || decode(lines.next(), 2)? != [0xff; 2]
        || lines.next().is_some()
    {
        return Err("invalid configuration checksum or footer".into());
    }
    Ok(frames)
}

#[cfg(test)]
mod tests {
    use super::*;

    // Zeroed GW1NZ-1 frames. The on-disk CRC bytes were calculated with
    // Apicula's make_crc16_arc, independently of the decoder under test.
    fn fixture(ram: bool) -> String {
        let (count, first_crc) = if ram { (530, 0x3ad3) } else { (274, 0x3da3) };
        let mut lines = vec![
            "//CheckSum: 0x0000".into(),
            "1".repeat(160),
            "1".repeat(16),
            format!("{:016b}", 0xa5c3),
            format!("{:064b}", 0x0600_0000_0100_681b_u64),
            format!("{:064b}", 0x1000_0000_00ae_0000_u64),
            format!("{:064b}", 0x5100_ffff_ffff_ffff_u64),
            format!("{:032b}", 0x0b00_0000),
            format!("{:064b}", 0xd200_ffff_0000_0000_u64),
            format!("{:032b}", 0x1200_0000),
            format!("{:016b}{count:016b}", 0x3b80),
        ];
        for row in 0..count {
            let crc = if row == 0 { first_crc } else { 0x65c5 };
            lines.push(format!("{}{crc:016b}{}", "0".repeat(1216), "1".repeat(48)));
        }
        lines.extend([
            format!("{}{:016b}", "1".repeat(144), 0x3473),
            format!("{:064b}", 0x0a00_0000_0000_0000_u64),
            "1".repeat(64),
            format!("{:032b}", 0x0800_0000),
            "1".repeat(64),
            "1".repeat(16),
        ]);
        lines.join("\r\n")
    }

    #[test]
    fn accepts_main_array_and_initialized_ram() {
        assert_eq!(crc16_arc(0, b"123456789"), 0xbb3d);
        assert_eq!(validate(&fixture(false), "GW1NZ-1"), Ok(274));
        assert_eq!(validate(&fixture(true), "GW1NZ-1"), Ok(530));
    }

    #[test]
    fn rejects_wrong_id_bad_frames_and_incomplete_footer() {
        let image = fixture(false);
        assert!(validate(&image, "GW2A-18")
            .unwrap_err()
            .contains("device ID"));
        let mut lines: Vec<_> = image.lines().collect();
        for (index, bit, reason) in [
            (10, 31, "frame count"),
            (11, 355, "CRC"),
            (12, 1216, "CRC"),
            (284, 1279, "padding"),
            (286, 63, "checksum"),
        ] {
            let mut changed = lines[index].to_owned();
            let replace = if changed.as_bytes()[bit] == b'0' {
                "1"
            } else {
                "0"
            };
            changed.replace_range(bit..bit + 1, replace);
            let mut test = lines.clone();
            test[index] = &changed;
            assert!(validate(&test.join("\n"), "GW1NZ-1")
                .unwrap_err()
                .contains(reason));
        }
        lines.pop();
        assert!(validate(&lines.join("\n"), "GW1NZ-1").is_err());
        assert!(validate(&(image + "\n00000000"), "GW1NZ-1").is_err());
    }
}
