// SPDX-License-Identifier: MPL-2.0
//! Convert the subset of FASM emitted by nextpnr-xilinx to full Artix-7
//! frames. This path consumes the user's Project X-Ray database directly.
//! Return an error for anything that needs the reference assembler. The
//! caller discards the entire attempt before falling back.
mod bitstream;
mod stepdown;
pub(super) use bitstream::same_image;
use serde::Deserialize;
use std::collections::{BTreeMap, HashMap, HashSet};
use std::fs;
use std::path::Path;

#[derive(Deserialize)]
struct Tile {
    #[serde(rename = "type")]
    kind: String,
    bits: Regions,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Regions {
    #[serde(rename = "CLB_IO_CLK")]
    logic: Option<Region>,
    #[serde(rename = "BLOCK_RAM")]
    ram: Option<Region>,
}
#[derive(Deserialize)]
struct Region {
    #[serde(rename = "baseaddr", deserialize_with = "read_hex")]
    base: u32,
    frames: u32,
    offset: i32,
    words: u32,
    alias: Option<Alias>,
}
fn read_hex<'de, D: serde::Deserializer<'de>>(d: D) -> Result<u32, D::Error> {
    let value = <&str>::deserialize(d)?;
    u32::from_str_radix(value.trim_start_matches("0x"), 16).map_err(serde::de::Error::custom)
}
#[derive(Deserialize)]
struct Alias {
    #[serde(rename = "type")]
    kind: String,
    start_offset: i32,
    sites: HashMap<String, String>,
}

struct Bit {
    column: u32,
    index: u32,
    high: bool,
}
struct Segment {
    ram: bool,
    bits: Vec<Bit>,
}

#[derive(Default)]
struct Index {
    pseudos: HashSet<String>,
    features: HashMap<String, BTreeMap<u16, Segment>>,
    loaded: HashSet<String>,
}

fn decimal(s: &str) -> Result<u16, String> {
    if !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit()) {
        if let Ok(value) = s.parse() {
            return Ok(value);
        }
    }
    Err(format!("Invalid feature index {s}"))
}
fn name_and_index(raw: &str) -> Result<(&str, Option<&str>), String> {
    if let Some((name, suffix)) = raw.split_once('[') {
        return Ok((
            name,
            Some(suffix.strip_suffix(']').ok_or("Missing closing bracket")?),
        ));
    }
    Ok((raw, None))
}
fn optional(path: &Path) -> Result<String, String> {
    match fs::read_to_string(path) {
        Ok(s) => Ok(s),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(String::new()),
        Err(e) => Err(format!("{}: {e}", path.display())),
    }
}

impl Index {
    fn load(&mut self, db: &Path, kind: &str) -> Result<(), String> {
        if self.loaded.contains(kind) {
            return Ok(());
        }
        if kind.is_empty() || !kind.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_') {
            return Err("Unknown tile name".into());
        }
        let stem = kind.to_ascii_lowercase();
        for line in optional(&db.join(format!("ppips_{stem}.db")))?
            .lines()
            .filter(|l| !l.trim().is_empty())
        {
            let mut tokens = line.split_whitespace();
            let name = tokens.next().ok_or("Missing pseudo-pip")?;
            if !matches!(tokens.next(), Some("default" | "always" | "hint"))
                || tokens.next().is_some()
            {
                return Err(format!("Unsupported pseudo-pip {name}"));
            }
            self.pseudos.insert(name.to_owned());
        }
        for (suffix, ram) in [("", false), (".block_ram", true)] {
            let data = optional(&db.join(format!("segbits_{stem}{suffix}.db")))?;
            for line in data.lines().filter(|l| !l.trim().is_empty()) {
                let mut tokens = line.split_whitespace();
                let (name, addr) = name_and_index(tokens.next().ok_or("Missing segment feature")?)?;
                let address = addr.map(decimal).transpose()?.unwrap_or(0);
                let mut bits = Vec::new();
                for word in tokens {
                    let (column, index) = word
                        .trim_start_matches('!')
                        .split_once('_')
                        .ok_or("Invalid segment bit")?;
                    bits.push(Bit {
                        column: decimal(column)?.into(),
                        index: decimal(index)?.into(),
                        high: !word.starts_with('!'),
                    });
                }
                if bits.is_empty()
                    || self
                        .features
                        .entry(name.to_owned())
                        .or_default()
                        .insert(address, Segment { ram, bits })
                        .is_some()
                {
                    return Err(format!("Empty or ambiguous segment {name}"));
                }
            }
        }
        self.loaded.insert(kind.to_owned());
        Ok(())
    }
}

// A cleared bit is an explicit constraint. Track both polarities even
// though the emitted word alone cannot distinguish a clear from no write.
const WORDS: usize = 101;
struct Frame {
    words: [u32; WORDS],
    touched: [u32; WORDS],
}
impl Frame {
    fn new() -> Self {
        Self {
            words: [0; WORDS],
            touched: [0; WORDS],
        }
    }
    fn assign(&mut self, word: usize, mask: u32, high: bool) -> Result<(), String> {
        if word >= WORDS {
            return Err("Invalid frame word".into());
        }
        if self.touched[word] & mask != 0 && (self.words[word] & mask != 0) != high {
            return Err("Conflicting frame bit assignments".into());
        }
        self.touched[word] |= mask;
        if high {
            self.words[word] |= mask
        }
        Ok(())
    }
}

struct Feature<'a> {
    tile: &'a str,
    key: &'a str,
    low: u16,
    digits: &'a str,
}
// Direct, single-ended Kintex-7 HP pads. Unsupported differential,
// registered and serializer configurations stay on the reference path.
fn hp_tag(tile: &str, key: &str) -> Option<(&'static str, Option<&'static str>)> {
    if !tile.starts_with("RIOB18_X") && !tile.starts_with("RIOB18_SING_X") {
        return None;
    }
    let (site, tag) = key.split_once('.')?;
    let site = match site {
        "IOB_Y0" => "IOB_Y0",
        "IOB_Y1" => "IOB_Y1",
        _ => return None,
    };
    if tile.starts_with("RIOB18_SING_") && (tag.ends_with(".IN") || tag.ends_with(".IN_ONLY")) {
        return None;
    }
    let glue = match tag {
        "LVCMOS12_LVCMOS15_LVCMOS18.IN" | "LVCMOS12_LVCMOS15_LVCMOS18_SSTL12_SSTL135_SSTL15.IN_ONLY" => {
            // The pinned RIOB18 table defines this bit only for Y1.
            (site == "IOB_Y1").then_some("IBUF_HP_BANK_GLUE")
        }
        "LVCMOS18.DRIVE.I12" | "LVCMOS15_LVCMOS18.DRIVE.I12_I16_I2_I4_I6_I8" => Some("OBUF_HP_BANK_GLUE"),
        "PULLTYPE.NONE" | "LVCMOS12_LVCMOS15_LVCMOS18.SLEW.SLOW" => None,
        _ => return None,
    };
    Some((site, glue))
}

fn check_hp(db: &Path, die: &str, text: &str) -> Result<(), String> {
    if !text.contains("IOB18") {
        return Ok(());
    }
    if !die.starts_with("xc7k")
        || crate::chipdb::sha256_file(&db.join("segbits_riob18.db")).ok().as_deref()
            != Some("ae7b3d54fef5406d8decab1a890a66db5c00b86672442ee04ba31eeaca5eac51")
    {
        return Err("Unqualified high-performance I/O bank database".into());
    }
    for line in text.lines() {
        let Some((_, ologic)) = line.split_once(".OLOGIC_Y") else { continue };
        let tag = ologic.split_once('.').map(|(_, t)| t.trim());
        if !matches!(tag, Some("OQUSED" | "OMUX.D1" | "OSERDES.DATA_RATE_TQ.BUF" | "ZINV_T1")) {
            return Err("High-performance output logic needs reference expansion".into());
        }
    }
    Ok(())
}

fn parse(line: &str) -> Result<Feature<'_>, String> {
    let (lhs, rhs) = match line.split_once('=') {
        Some((name, value)) => (name.trim(), Some(value.trim())),
        None => (line, None),
    };
    let (name, range) = name_and_index(lhs)?;
    if !name
        .bytes()
        .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'.')
    {
        return Err("Unsupported FASM syntax".into());
    }
    let (tile, key) = name.split_once('.').ok_or("No tile in feature")?;
    // OpenXC7 adds bank-level and clock features for these tags.
    if (name.contains("STEPDOWN")
        && (range.is_some() || rhs.is_some() || !stepdown::supported(tile, key)))
        || (tile.contains("IOB18") && (range.is_some() || rhs.is_some() || hp_tag(tile,key).is_none()))
        || name.contains("HCLK_CK_BUFRCLK")
        || (tile.starts_with("INT_L_X62") && key.contains("GFAN0.GND_WIRE")
            && (key != "GFAN0.GND_WIRE" || range.is_some() || rhs.is_some()
                || !tile.starts_with("INT_L_X62Y")))
    {
        return Err("Bank or clock expansion needed".into());
    }
    let (low, digits) = match (range, rhs) {
        (None, None) => (0, "1"),
        (Some(n), None) => (decimal(n)?, "1"),
        (Some(range), Some(value)) => {
            let (msb, lsb) = range.split_once(':').ok_or("Expected bit range")?;
            let (low, high) = (decimal(lsb)?, decimal(msb)?);
            let (width, digits) = value.split_once("'b").ok_or("Expected binary literal")?;
            if high < low
                || digits.len() != usize::from(high - low) + 1
                || digits.len() != usize::from(decimal(width)?)
                || !digits.bytes().all(|b| matches!(b, b'0' | b'1'))
            {
                return Err("Invalid FASM vector".into());
            }
            (low, digits)
        }
        _ => return Err("Unsupported FASM assignment".into()),
    };
    Ok(Feature {
        tile,
        key,
        low,
        digits,
    })
}

struct Assembler<'a> {
    db: &'a Path,
    grid: HashMap<String, Tile>,
    frames: HashMap<u32, Frame>,
    index: Index,
}
impl<'a> Assembler<'a> {
    fn new(db: &'a Path, die: &str) -> Result<Self, String> {
        let raw = fs::read(db.join(die).join("tilegrid.json")).map_err(|e| e.to_string())?;
        let grid: HashMap<String, Tile> =
            serde_json::from_slice(&raw).map_err(|e| e.to_string())?;
        let mut regions = HashSet::new();
        for tile in grid.values() {
            for r in [&tile.bits.logic, &tile.bits.ram].into_iter().flatten() {
                // Kintex GTX interface tiles at a row boundary describe a
                // two-word window before the first word. Include its frame
                // addresses in the inventory. An actual feature still has
                // to resolve to a valid word in apply() and Frame::assign.
                let boundary = tile.kind == "GTX_INT_INTERFACE" && r.offset == -2 && r.words == 2;
                if r.frames > 128
                    || (r.offset < 0 && !boundary)
                    || r.offset >= WORDS as i32
                    || r.base.checked_add(r.frames).is_none()
                {
                    return Err("Invalid frame region".into());
                }
                regions.insert((r.base, r.frames));
            }
        }
        let mut frames = HashMap::new();
        for (base, count) in regions {
            for a in base..base + count {
                frames.entry(a).or_insert_with(Frame::new);
            }
        }
        Ok(Self {
            db,
            grid,
            frames,
            index: Index::default(),
        })
    }

    // The pinned fasm2frames tries an optional marker ten rows above
    // one X62 ground tie. Its choice depends on set iteration order.
    // Stay native only when every possible choice has no extra bits.
    // A missing mirror or marker is ignored by that reference converter.
    fn check_gfan_mirror(&self, row: &str) -> Result<(), String> {
        let y = decimal(row)?.checked_add(10).ok_or("Invalid GFAN row")?;
        let Some(tile) = self.grid.get(&format!("INT_L_X62Y{y}")) else {
            return Ok(());
        };
        const MARKER: &str = "INT_L.GFAN_TIE_ROOT_GLUE";
        if tile.kind != "INT_L"
            || tile.bits.logic.as_ref().is_some_and(|r| r.alias.is_some())
            || tile.bits.ram.is_some()
            || self.index.features.contains_key(MARKER)
            || self.index.pseudos.contains(MARKER)
        {
            return Err("GFAN tie needs reference expansion".into());
        }
        Ok(())
    }

    fn apply(&mut self, feature: Feature<'_>) -> Result<(), String> {
        let tile = self
            .grid
            .get(feature.tile)
            .ok_or_else(|| format!("Unknown tile {}", feature.tile))?;
        let mut key = format!("{}.{}", tile.kind, feature.key);
        self.index.load(self.db, &tile.kind)?;
        if feature.key == "GFAN0.GND_WIRE" {
            if let Some(row) = feature.tile.strip_prefix("INT_L_X62Y") {
                if tile.kind != "INT_L" || tile.bits.logic.as_ref().is_some_and(|r| r.alias.is_some()) {
                    return Err("Unqualified GFAN source tile".into());
                }
                self.check_gfan_mirror(row)?;
            }
        }
        if self.index.pseudos.contains(&key) {
            return Ok(());
        }
        if let Some(alias) = tile.bits.logic.as_ref().and_then(|r| r.alias.as_ref()) {
            self.index.load(self.db, &alias.kind)?;
            let (site, rest) = feature.key.split_once('.').unwrap_or((feature.key, ""));
            let renamed = alias.sites.get(site).map(String::as_str).unwrap_or(site);
            key = format!("{}.{renamed}", alias.kind);
            if !rest.is_empty() {
                key.push('.');
                key.push_str(rest);
            }
            if self.index.pseudos.contains(&key) {
                return Ok(());
            }
        }
        for (n, bit) in feature.digits.bytes().rev().enumerate() {
            if bit == b'0' {
                continue;
            }
            let address = feature.low + n as u16;
            let seg = self
                .index
                .features
                .get(&key)
                .and_then(|f| f.get(&address))
                .ok_or_else(|| format!("No segment for {key}[{address}]"))?;
            let region = if seg.ram {
                &tile.bits.ram
            } else {
                &tile.bits.logic
            };
            let r = region.as_ref().ok_or("Segment without region")?;
            let shift = r.alias.as_ref().map_or(0, |a| a.start_offset);
            let offset = r.offset.checked_sub(shift).ok_or("Invalid alias offset")?;
            for bit in &seg.bits {
                if bit.column >= r.frames {
                    return Err("Column outside segment".into());
                }
                let word = offset
                    .checked_add((bit.index / 32) as i32)
                    .ok_or("Invalid word offset")?;
                let frame = self
                    .frames
                    .get_mut(&(r.base + bit.column))
                    .ok_or("Unknown frame address")?;
                frame.assign(usize::try_from(word).map_err(|_| "Negative frame word")?, 1u32 << (bit.index % 32), bit.high)?;
            }
        }
        Ok(())
    }
}

pub(super) struct FrameSet {
    frames: HashMap<u32, Frame>,
}

impl FrameSet {
    pub(super) fn expected(&self) -> HashMap<(u32, u32), u32> {
        let mut expected = HashMap::new();
        for (&addr, frame) in &self.frames {
            for (i, &word) in frame.words.iter().enumerate() {
                if word != 0 {
                    expected.insert((addr, i as u32), word);
                }
            }
        }
        expected
    }

    pub(super) fn encode(&self) -> Vec<u8> {
        let mut addresses: Vec<_> = self.frames.keys().copied().collect();
        addresses.sort_unstable();
        let mut out = Vec::with_capacity(addresses.len() * 1124);
        let mut item = |x: u32, separator: u8| {
            out.extend_from_slice(b"0x");
            if x == 0 {
                out.extend_from_slice(b"00000000");
            } else {
                for i in (0..8).rev() {
                    out.push(b"0123456789ABCDEF"[((x >> (i * 4)) & 15) as usize]);
                }
            }
            out.push(separator);
        };
        for addr in addresses {
            item(addr, b' ');
            let words = &self.frames[&addr].words;
            for (i, &v) in words.iter().enumerate() {
                item(v, if i + 1 == WORDS { b'\n' } else { b',' });
            }
        }
        out
    }
}

// fasm2frames adds the part's mandatory features to the routed design.
// Fail closed if a pinned feature file disappears or changes.
fn append_part_features(db: &Path, part: &str, text: &mut String) -> Result<(), String> {
    let path = db.join(part).join("required_features.fasm");
    let expected = match part {
        "xc7z010clg400-1" => "899966167308aa91e3651f66bba8611ee465acaf8e58bd3ba87d5b1777c0f625",
        "xc7z020clg400-1" => "aedbb30dc143aaec2ca2bc76597ca4ebe546aa7913f0e4de710cecf3e0f31f23",
        // The newer X-Ray data in the full-pin extension adds three
        // configuration-center features for every Z035 and Z045 package.
        _ if db.ends_with("xc7-pins/zynq7")
            && matches!(super::parts::die_name(part), Some("xc7z045")) =>
        {
            "92072ab695643f2cb863a78d16296c1ba17fb731a2605575ad8a50605f2c23b1"
        }
        _ if !path.try_exists().map_err(|e| e.to_string())? => return Ok(()),
        _ => return Err(format!("Unknown mandatory features for {part}")),
    };
    let extra = fs::read_to_string(&path).map_err(|e| format!("Cannot read {}: {e}", path.display()))?;
    if crate::chipdb::sha256_hex(extra.as_bytes()) != expected {
        return Err(format!("Unexpected mandatory features for {part}"));
    }
    text.push('\n');
    text.push_str(&extra);
    Ok(())
}

pub(super) fn assemble(
    root: &Path,
    db: &Path,
    part: &str,
    die: &str,
    input: &Path,
) -> Result<FrameSet, String> {
    // Pin the conversion rules. A different release may require its own
    // additional features, even if all requested segments still resolve.
    let package = root.join("lib/python3.12/site-packages/prjxray");
    for (path, expected) in [
        (
            root.join("libexec/fasm2frames"),
            "976beec9e8c9ed2269a415a7856a7aef137718e6dd6b9140c315b4e7f4fa9b74",
        ),
        (
            db.join("mapping/devices.yaml"),
            match die.as_bytes().get(3) {
                Some(b'a') => "e5ebd51966bcfddb9b04078203231810df64f5afd3e3a608a5fb8fdc7d3c3304",
                Some(b's') if die == "xc7s15" || db.ends_with("xc7-pins/spartan7") => "42d332f9310bb5d21014d91ffc31e799b39f81b9702031d940197b9b17d54c15",
                Some(b's') => "3893152181ecd610b13f837e1d4f7ee23500733c9b322fff227de52ec0483cb7",
                Some(b'k') if matches!(die, "xc7k355t" | "xc7k410t") => "df79dc196694fba804eeec0201f3b831e438185b6bd910b18dd5cbb7ec4f61df",
                Some(b'k') => "f151d6bc335329b6518c648ecbec567dea760d6851ca5667114af94e5271e11f",
                Some(b'z') => "5ac0c937e0f8572885fec47ad0d84e9664c5aef1ec239bfdc80083bafee77593",
                _ => return Err(format!("Unknown 7-series fabric {die}")),
            },
        ),
        (
            db.join("mapping/parts.yaml"),
            match die.as_bytes().get(3) {
                Some(b'a') => "4c35219ab79439746b75f73482a8bfa1ad9b39315ad8838a7fbd22a4ff292db5",
                Some(b's') if die == "xc7s15" || db.ends_with("xc7-pins/spartan7") => "6be51871111ee11364736e86a283fde7626a38c29cebe1aebb417bc51d510441",
                Some(b's') => "37def28d5540a6a13857d5da0ff2d2f3a244fa6c752bf97debf6a51efaf6a9b4",
                Some(b'k') if matches!(die, "xc7k355t" | "xc7k410t") => "15b800adb3a0ad9f1a462fc0399cba8ea9d6e053d955a055845a126c53d65235",
                Some(b'k') => "744ea9dd8fd2f8a50125cd974e071e81b221fd3a8a6d1e1ce3059eb4a004480b",
                Some(b'z') => "da36758c5ab315cb5b6665a2c82f808990077c19f74ab92075d0070fd9ee38a1",
                _ => return Err(format!("Unknown 7-series fabric {die}")),
            },
        ),
        (
            package.join("fasm_assembler.py"),
            "738fb5979a65f518aa095e77bc475af470d82762c4e6a998a31c39caf403cb90",
        ),
        (
            package.join("tile_segbits.py"),
            "e7e43973d9e5f0c72c4f2fe23b0541a2b3be9441bfa473250294c8fec7c556db",
        ),
        (
            package.join("tile_segbits_alias.py"),
            "0cbb861e32baaf11cc242241ee1f6388c604c9e2dd1074b159bb4101de6c4202",
        ),
        (
            package.join("db.py"),
            "4d7240443cf4435adfc92e859a138117deba457dd1cda21db3cbc3076e7b8f24",
        ),
        (
            package.join("grid.py"),
            "5210c7aac07ee79bae4c6a91dfd147dd9d6d801e0dee3d8d6ebdbe5dfac3d06e",
        ),
    ] {
        let data = fs::read(path).map_err(|e| e.to_string())?;
        if crate::chipdb::sha256_hex(&data) != expected {
            return Err("Unqualified OpenXC7 revision".into());
        }
    }
    let mut text = fs::read_to_string(input).map_err(|e| e.to_string())?;
    append_part_features(db, part, &mut text)?;
    check_hp(db,die,&text)?;
    let mut hp = HashSet::new();
    let mut assembler = Assembler::new(db, die)?;
    let mut bank_use = text.contains("STEPDOWN").then(stepdown::BankUse::default);
    for (n, line) in text.lines().enumerate() {
        let line = line.trim();
        if line.starts_with('#') || line.is_empty() {
            continue;
        }
        parse(line)
            .and_then(|feature| {
                if let Some(bank_use) = &mut bank_use {
                    bank_use.observe(&feature);
                }
                if let Some((site, Some(glue))) = hp_tag(feature.tile,feature.key) {
                    hp.insert((feature.tile,site,glue));
                }
                assembler.apply(feature)
            })
            .map_err(|e| format!("FASM line {}: {e}", n + 1))?;
    }
    for (tile,site,glue) in hp {
        assembler.apply(Feature { tile, key: &format!("{site}.{glue}"), low:0,digits:"1" })?;
    }
    if let Some(bank_use) = bank_use {
        bank_use.expand(&mut assembler, part)?;
    }
    Ok(FrameSet {
        frames: assembler.frames,
    })
}

pub(super) fn same_frames(native: &[u8], reference: &[u8]) -> bool {
    // Python's text writer uses CRLF on Windows. Preserve every other byte,
    // including empty lines, missing words and the final newline.
    native.split(|c| *c == b'\n').eq(reference
        .split(|c| *c == b'\n')
        .map(|row| row.strip_suffix(b"\r").unwrap_or(row)))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn explicit_clear_and_set_are_constraints() {
        let mut f = Frame::new();
        f.assign(100, 1 << 31, false).unwrap();
        assert!(f.assign(100, 1 << 31, true).is_err());
        assert!(f.assign(101, 1, false).is_err());
        f.assign(100, 1, true).unwrap();
        f.assign(100, 1, true).unwrap();
        assert!(f.assign(100, 1, false).is_err());
        assert_eq!(f.words[100], 1);
    }
    #[test]
    fn hp_bank_tags_are_site_and_direction_specific() {
        let tile="RIOB18_X43Y11";
        assert_eq!(hp_tag(tile,"IOB_Y0.LVCMOS12_LVCMOS15_LVCMOS18.IN"),Some(("IOB_Y0",None)));
        assert_eq!(hp_tag(tile,"IOB_Y1.LVCMOS12_LVCMOS15_LVCMOS18.IN"),Some(("IOB_Y1", Some("IBUF_HP_BANK_GLUE"))));
        assert_eq!(hp_tag(tile,"IOB_Y0.LVCMOS18.DRIVE.I12"),Some(("IOB_Y0", Some("OBUF_HP_BANK_GLUE"))));
        assert_eq!(hp_tag(tile,"IOB_Y1.LVCMOS12_LVCMOS15_LVCMOS18.SLEW.SLOW"),Some(("IOB_Y1", None)));
        assert!(parse("RIOB18_X43Y11.IOB_Y0.LVDS.IN_DIFF").is_err());
        assert!(parse("LIOB18_X81Y11.IOB_Y0.LVCMOS18.DRIVE.I12").is_err());
    }

    #[test]
    fn reject_unsupported_bank_tags_and_malformed_ranges() {
        for bad in [
            "IOB_X1Y1.IOB.STEPDOWN",
            "INT_L_X62Y1.GFAN0.GND_WIRE[0]",
            "INT_L_X62Y1.GFAN0.GND_WIRE = 1",
            "INT_L_X62Y1.OTHER.GFAN0.GND_WIRE",
            "LIOB18_X1Y0.IOB.IN",
            "HCLK_L_X1Y0.B.HCLK_CK_BUFRCLK3",
            "L.X[2:0] = 2'b10",
            "L.X[2:0] = 3'b1001",
            "L.X[2:0] = 3'bx00",
            "L.X[0:1] = 2'b11",
            "L.X[65536]",
            "L.X[2:0]",
            "L.X = 1",
        ] {
            assert!(parse(bad).is_err(), "{bad}");
        }
        let f = parse("DSP_R_X9Y25.DSP48.DSP_0.ZADREG[0]").unwrap();
        assert_eq!((f.low, f.digits), (0, "1"));
    }
    #[test]
    fn ground_tie_still_writes_the_route_and_rejects_optional_mirror_bits() {
        let grid = serde_json::from_str(r#"{
            "INT_L_X62Y1":{"type":"INT_L","bits":{"CLB_IO_CLK":{
                "baseaddr":"0x00000010","offset":0,"frames":2,"words":2}}},
            "INT_L_X62Y11":{"type":"INT_L","bits":{}}
        }"#).unwrap();
        let mut index = Index::default();
        index.loaded.insert("INT_L".into());
        index.features.entry("INT_L.GFAN0.GND_WIRE".into()).or_default().insert(0,
            Segment { ram: false, bits: vec![Bit { column: 1, index: 5, high: true }] });
        let mut a = Assembler {
            db: Path::new(""), grid, index,
            frames: HashMap::from([(17, Frame::new())]),
        };
        let tie = "INT_L_X62Y1.GFAN0.GND_WIRE";
        a.apply(parse(tie).unwrap()).unwrap();
        assert_eq!(a.frames[&17].words[0], 1 << 5);
        assert!(a.check_gfan_mirror("65535").is_err());
        assert!(a.check_gfan_mirror("a").is_err());
        a.index.features.insert("INT_L.GFAN_TIE_ROOT_GLUE".into(), BTreeMap::new());
        assert!(a.apply(parse(tie).unwrap()).is_err());
        a.grid.remove("INT_L_X62Y11");
        a.apply(parse(tie).unwrap()).unwrap();
        a.index.features.remove("INT_L.GFAN0.GND_WIRE");
        assert!(a.apply(parse(tie).unwrap()).is_err());
    }

    #[test]
    #[ignore = "requires OpenXC7 and a reference XC7Z020 SHA-512 build with X62 ground ties"]
    fn zynq_ground_ties_match_reference_frames_and_image() {
        let root = std::path::PathBuf::from(std::env::var_os("FPGAFLOW_OPENXC7").unwrap());
        let out = std::path::PathBuf::from(std::env::var_os("FPGAFLOW_XC7_GROUND_TIE_RUN").unwrap());
        let db = root.join("share/nextpnr/external/prjxray-db/zynq7");
        let part = "xc7z020clg400-1";
        let input = out.join("design.fasm");
        let text = fs::read_to_string(&input).unwrap();
        assert!(text.lines().filter(|s| s.starts_with("INT_L_X62Y")
            && s.ends_with(".GFAN0.GND_WIRE")).count() > 1);
        let frames = assemble(&root, &db, part, "xc7z020", &input).unwrap();
        let reference = fs::read(out.join("design.frames")).unwrap();
        assert!(same_frames(&frames.encode(), &reference));
        let image = frames.image(part, &db.join(part).join("part.yaml")).unwrap();
        assert!(same_image(part, &image, &fs::read(out.join("design.bit")).unwrap()));
    }

    #[test]
    fn alias_index_and_vector_order_use_physical_words() {
        let grid=serde_json::from_str(r#"{"T":{"type":"SING","bits":{"CLB_IO_CLK":{"baseaddr":"0x00000010","offset":0,"frames":2,"words":2,
            "alias":{"type":"FULL","sites":{"S0":"S1"},"start_offset":2}}}}}"#).unwrap();
        let mut index = Index::default();
        index.loaded.extend(["SING".into(), "FULL".into()]);
        let segments = index.features.entry("FULL.S1.INIT".into()).or_default();
        for addr in 3..=6 {
            segments.insert(
                addr,
                Segment {
                    ram: false,
                    bits: vec![Bit {
                        column: 1,
                        index: 64 + addr as u32,
                        high: true,
                    }],
                },
            );
        }
        let mut a = Assembler {
            db: Path::new(""),
            grid,
            index,
            frames: HashMap::from([(17, Frame::new())]),
        };
        a.apply(parse("T.S0.INIT[6:3] = 4'b1101").unwrap()).unwrap();
        assert_eq!(a.frames[&17].words[0], 0b1101000);
        assert!(a.apply(parse("T.S0.INIT[7]").unwrap()).is_err());
        assert!(a.apply(parse("T.S0.NO_FEATURE").unwrap()).is_err());
    }
    #[test]
    fn missing_extended_zynq_features_prevent_assembly() {
        let absent = Path::new("missing-toolchain/xc7-pins/zynq7");
        let mut text = String::new();
        for part in ["xc7z035ffg900-1", "xc7z045ffv676-2"] {
            assert!(append_part_features(absent, part, &mut text).is_err());
            assert!(append_part_features(Path::new("missing-toolchain/zynq7"), part, &mut text).is_ok());
        }
        assert!(text.is_empty());
    }

    #[test]
    fn comparisons_tolerate_only_line_endings() {
        assert!(same_frames(b"a\nb\n", b"a\r\nb\r\n"));
        for wrong in [b"a\nb".as_slice(), b"a\nX\n", b"a\n\nb\n", b"b\na\n"] {
            assert!(!same_frames(b"a\nb\n", wrong));
        }
    }
}
