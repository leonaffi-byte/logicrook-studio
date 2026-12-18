// SPDX-License-Identifier: MPL-2.0
//! Serial frames of `lib/debug/ff_live_scope.v` and the FFS2 capture file.

use super::settings::{ScopeMap, Settings, DEPTHS, MAX_PROBES};
use std::fmt::Write;

pub const IDENTIFY: u8 = 0x01;
pub const CONFIGURE: u8 = 0x02;
pub const ARM: u8 = 0x03;
pub const STOP: u8 = 0x04;
pub const TRIGGER_NOW: u8 = 0x05;
pub const STATUS: u8 = 0x06;
/// Replies carry the command with this bit set.
pub const REPLY: u8 = 0x80;
pub const CAPTURE: u8 = 0x90;

pub const STATE_IDLE: u8 = 0;
pub const STATE_ARMED: u8 = 1;
pub const STATE_TRIGGERED: u8 = 2;
pub const STATE_SENDING: u8 = 3;
pub const ERROR_BUSY: u8 = 3;

const MARKER: [u8; 2] = [0xa5, 0x5a];
const IDENTITY_LEN: usize = 15;
const CAPTURE_HEAD: usize = 3;
const MAX_CAPTURE: usize = CAPTURE_HEAD + 4096 * 4;

pub fn crc16(data: &[u8]) -> u16 {
    data.iter().fold(0xffff, |crc, byte| {
        (0..8).fold(crc ^ (*byte as u16) << 8, |crc, _| {
            if crc & 0x8000 != 0 { crc << 1 ^ 0x1021 } else { crc << 1 }
        })
    })
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Frame {
    pub kind: u8,
    pub payload: Vec<u8>,
}

pub fn encode(kind: u8, payload: &[u8]) -> Vec<u8> {
    let length = u16::try_from(payload.len()).expect("frame payload fits in 16 bits");
    let mut out = MARKER.to_vec();
    out.push(kind);
    out.extend(length.to_le_bytes());
    out.extend(payload);
    let crc = crc16(&out[2..]);
    out.extend(crc.to_le_bytes());
    out
}

/// Lengths the core can send. Anything else is noise, and waiting for it would hide real frames.
fn plausible(kind: u8, length: usize) -> bool {
    match kind {
        0x81 => matches!(length, 2 | IDENTITY_LEN),
        0x82..=0x86 => length == 2,
        // A system: its identity, the states after stop, run and status, and the checksum.
        0xa0 => length == 24,
        0xa1 | 0xa4 | 0xa5 => length == 6,
        0xa3 => length == 2,
        CAPTURE => (CAPTURE_HEAD + 256..=MAX_CAPTURE).contains(&length),
        _ => false,
    }
}

/// Whether a complete, undamaged reply starts here.
fn is_reply(bytes: &[u8]) -> bool {
    let [a, b, kind, low, high, ..] = *bytes else { return false };
    let length = u16::from_le_bytes([low, high]) as usize;
    [a, b] == MARKER && kind != CAPTURE && plausible(kind, length)
        && bytes.get(length + 5..length + 7).is_some_and(|crc| crc == crc16(&bytes[2..length + 5]).to_le_bytes())
}

/// A part of the stream of a board, in its order.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Item {
    Frame(Frame),
    /// Console output of a system.
    Text(Vec<u8>),
}

/// Finds frames in a byte stream that may start, break off or be damaged anywhere.
#[derive(Default)]
pub struct Decoder {
    buffer: Vec<u8>,
    /// This many bytes of the buffer belong to a damaged frame. They are searched, but are no text.
    damaged: usize,
}

impl Decoder {
    pub fn push(&mut self, bytes: &[u8]) -> Vec<Frame> {
        self.push_all(bytes).into_iter().filter_map(|item| match item {
            Item::Frame(frame) => Some(frame),
            Item::Text(_) => None,
        }).collect()
    }

    /// Frames, and the text between them. Bytes that may start a frame are held back.
    pub fn push_all(&mut self, bytes: &[u8]) -> Vec<Item> {
        self.buffer.extend(bytes);
        let mut items = Vec::new();
        // Everything before `at` is done, and before `taken` it has also been returned.
        let (mut at, mut taken) = (0, 0);
        loop {
            let rest = &self.buffer[at..];
            let Some(skip) = rest.iter().position(|b| *b == MARKER[0]) else {
                at = self.buffer.len();
                break;
            };
            at += skip;
            let rest = &rest[skip..];
            if rest.len() >= 2 && rest[1] != MARKER[1] {
                at += 1;
                continue;
            }
            if rest.len() < 5 {
                break;
            }
            let length = u16::from_le_bytes([rest[3], rest[4]]) as usize;
            if !plausible(rest[2], length) {
                at += 1;
                continue;
            }
            let Some(frame) = rest.get(..length + 7) else {
                // The core sends no reply during a capture, so a reply means that the capture broke off.
                let Some(reply) = (5..rest.len()).find(|&i| rest[2] == CAPTURE && is_reply(&rest[i..])) else { break };
                self.damaged = self.damaged.max(at + reply);
                at += reply;
                continue;
            };
            if crc16(&frame[2..length + 5]).to_le_bytes() == frame[length + 5..] {
                let frame_item = Item::Frame(Frame { kind: frame[2], payload: frame[5..length + 5].to_vec() });
                let end = at + frame.len();
                self.take_text(taken, at, &mut items);
                items.push(frame_item);
                (at, taken) = (end, end);
            } else {
                self.damaged = self.damaged.max(at + frame.len());
                at += 1;
            }
        }
        self.take_text(taken, at, &mut items);
        self.buffer.drain(..at);
        self.damaged = self.damaged.saturating_sub(at);
        items
    }

    fn take_text(&self, from: usize, to: usize, items: &mut Vec<Item>) {
        let from = from.max(self.damaged);
        if from < to {
            items.push(Item::Text(self.buffer[from..to].to_vec()));
        }
    }

    /// Ends the wait for the rest of a frame and returns the bytes held back, if they can be text.
    pub fn release(&mut self) -> Vec<u8> {
        let text = if self.capture_started() { Vec::new() } else { self.buffer.split_off(self.damaged.min(self.buffer.len())) };
        self.give_up();
        text
    }

    /// Whether the bytes held back are the start of a capture.
    pub fn capture_started(&self) -> bool {
        self.buffer.get(2) == Some(&CAPTURE) && self.buffer.len() >= 5
    }

    /// Drops the bytes held back. They belong to a frame that will not be finished.
    pub fn give_up(&mut self) {
        self.buffer.clear();
        self.damaged = 0;
    }

    /// Bytes held back for an unfinished frame, for progress display.
    pub fn pending(&self) -> usize {
        self.buffer.len()
    }
}

/// Bytes of one capture on the line.
pub fn capture_len(map: &ScopeMap) -> usize {
    CAPTURE_HEAD + map.depth as usize * map.width().div_ceil(8) as usize + encode(CAPTURE, &[]).len()
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Identity {
    pub width: u8,
    pub depth: u32,
    pub period_ps: u32,
    pub hash: [u8; 8],
}

pub fn parse_identity(p: &[u8]) -> Result<Identity, String> {
    if p.len() != IDENTITY_LEN {
        return Err("The analyzer sent an incomplete identity.".into());
    }
    if p[0] != 1 {
        return Err(format!("The analyzer uses protocol version {}. Rebuild the debug image.", p[0]));
    }
    let depth = 1u32.checked_shl(p[2] as u32).unwrap_or(0);
    if !(1..=MAX_PROBES).contains(&(p[1] as u32)) || !DEPTHS.contains(&depth) {
        return Err("The analyzer reported an unsupported width or depth.".into());
    }
    Ok(Identity {
        width: p[1],
        depth,
        period_ps: u32::from_le_bytes(p[3..7].try_into().unwrap()),
        hash: p[7..15].try_into().unwrap(),
    })
}

pub fn configure_payload(s: &Settings) -> Result<[u8; 18], String> {
    s.validate()?;
    let mut out = [0u8; 18];
    out[..2].copy_from_slice(&(s.pre as u16).to_le_bytes());
    // Letters are written most significant bit first. Samples start at the least significant.
    let letters = s.probes.iter().flat_map(|p| p.trigger.bytes().rev());
    for (bit, letter) in letters.enumerate() {
        let code = b"x01rfe".iter().position(|c| *c == letter).unwrap() as u8;
        out[2 + bit / 2] |= code << (4 * (bit % 2));
    }
    Ok(out)
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Capture {
    pub map: ScopeMap,
    /// Index of the trigger sample.
    pub trigger: u32,
    /// Captured by request instead of a trigger match.
    pub forced: bool,
    /// One value per clock, oldest first. The first probe is in the lowest bits.
    pub samples: Vec<u32>,
}

impl Capture {
    pub fn parse(map: ScopeMap, payload: &[u8]) -> Result<Self, String> {
        let width = map.width();
        if !(1..=MAX_PROBES).contains(&width) || !DEPTHS.contains(&map.depth) || map.period_ps == 0 {
            return Err("The probe map is not valid.".into());
        }
        let size = width.div_ceil(8) as usize;
        if payload.len() != CAPTURE_HEAD + map.depth as usize * size {
            return Err("The capture size does not match the probe map.".into());
        }
        let trigger = u16::from_le_bytes([payload[0], payload[1]]) as u32;
        if trigger >= map.depth || payload[2] > 1 {
            return Err("The capture header is not valid.".into());
        }
        let samples: Vec<u32> = payload[CAPTURE_HEAD..]
            .chunks_exact(size)
            .map(|c| c.iter().rev().fold(0, |v, b| v << 8 | *b as u32))
            .collect();
        if samples.iter().any(|v| (*v as u64) >> width != 0) {
            return Err("The capture has data outside its probes.".into());
        }
        Ok(Self { map, trigger, forced: payload[2] == 1, samples })
    }

    fn payload(&self) -> Vec<u8> {
        let size = self.map.width().div_ceil(8) as usize;
        let mut out = (self.trigger as u16).to_le_bytes().to_vec();
        out.push(self.forced.into());
        for v in &self.samples {
            out.extend(&v.to_le_bytes()[..size]);
        }
        out
    }

    pub fn to_vcd(&self) -> String {
        let mut out = format!(
            "$timescale 1ps $end\n$scope module {} $end\n$var wire 1 t trigger $end\n",
            self.map.top
        );
        for (i, p) in self.map.probes.iter().enumerate() {
            let mut path: Vec<&str> = p.name.split('.').collect();
            let leaf = path.pop().unwrap_or_default();
            for scope in &path {
                writeln!(out, "$scope module {scope} $end").unwrap();
            }
            let range = match (p.msb, p.lsb) {
                (0, 0) => String::new(),
                (a, b) if a == b => format!(" [{a}]"),
                (a, b) => format!(" [{a}:{b}]"),
            };
            writeln!(out, "$var wire {} p{i} {leaf}{range} $end", p.width()).unwrap();
            out += &"$upscope $end\n".repeat(path.len());
        }
        out += "$upscope $end\n$enddefinitions $end\n";
        let period = self.map.period_ps as u64;
        let mut last: Vec<Option<u32>> = vec![None; self.map.probes.len()];
        for (i, sample) in self.samples.iter().enumerate() {
            writeln!(out, "#{}", i as u64 * period).unwrap();
            if i == 0 || i as u32 == self.trigger || i as u32 == self.trigger + 1 {
                writeln!(out, "{}t", u8::from(i as u32 == self.trigger)).unwrap();
            }
            let mut low = 0;
            for (k, p) in self.map.probes.iter().enumerate() {
                let width = p.width();
                let value = ((*sample as u64 >> low) & ((1u64 << width) - 1)) as u32;
                low += width;
                if last[k].replace(value) == Some(value) {
                    continue;
                }
                if width == 1 {
                    writeln!(out, "{value}p{k}").unwrap();
                } else {
                    writeln!(out, "b{value:0w$b} p{k}", w = width as usize).unwrap();
                }
            }
        }
        writeln!(out, "#{}\n0t", self.samples.len() as u64 * period).unwrap();
        out
    }

    /// FFS2: marker, map length (4), map as JSON, capture payload, CRC-16 of all of it.
    pub fn to_ffs(&self) -> Vec<u8> {
        let map = serde_json::to_vec(&self.map).expect("probe map");
        let mut out = b"FFS2".to_vec();
        out.extend((map.len() as u32).to_le_bytes());
        out.extend(map);
        out.extend(self.payload());
        let crc = crc16(&out);
        out.extend(crc.to_le_bytes());
        out
    }

    pub fn from_ffs(file: &[u8]) -> Result<Self, String> {
        if !file.starts_with(b"FFS2") {
            return Err("This is not an FFS2 capture.".into());
        }
        let damaged = || "The capture file is damaged.".to_string();
        let (data, crc) = file.split_at(file.len().checked_sub(2).filter(|n| *n >= 8).ok_or_else(damaged)?);
        if crc16(data).to_le_bytes() != crc {
            return Err(damaged());
        }
        let length = u32::from_le_bytes(data[4..8].try_into().unwrap()) as usize;
        let map = data[8..].get(..length).ok_or_else(damaged)?;
        Self::parse(serde_json::from_slice(map).map_err(|_| damaged())?, &data[8 + length..])
    }
}

/// Opens both capture formats.
pub fn ffs_to_vcd(bytes: &[u8]) -> Result<String, String> {
    if bytes.starts_with(b"FFS2") {
        Capture::from_ffs(bytes).map(|c| c.to_vcd())
    } else {
        super::to_vcd(bytes)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::scope::settings::{MapProbe, Probe};
    use crate::waveform::parse_vcd_str;

    fn map() -> ScopeMap {
        let probe = |name: &str, msb, lsb| MapProbe { name: name.into(), msb, lsb };
        ScopeMap {
            version: 1,
            top: "demo".into(),
            clock: "clk".into(),
            period_ps: 83_333,
            depth: 256,
            probes: vec![
                probe("core.state", 6, 0),
                probe("core.valid", 0, 0),
                probe("lane[1].u.hi", 5, 5),
            ],
        }
    }

    fn payload() -> Vec<u8> {
        let mut data = vec![40, 0, 0];
        for i in 0..256u16 {
            // state counts, valid rises at the trigger, hi[5] is high on every third sample
            let sample = (i & 0x7f) | u16::from(i >= 40) << 7 | u16::from(i % 3 == 0) << 8;
            data.extend(sample.to_le_bytes());
        }
        data
    }

    #[test]
    fn known_frame() {
        // Both values come from tests/nextpnr/check_live_scope.py.
        assert_eq!(encode(0x01, &[]), [0xa5, 0x5a, 0x01, 0x00, 0x00, 0xac, 0xfb]);
        assert_eq!(crc16(b"123456789"), 0x29b1);
    }

    #[test]
    fn decoder_recovers() {
        let good = encode(0x86, &[0, 0]);
        let mut bad = good.clone();
        *bad.last_mut().unwrap() ^= 1;
        let mut stream = vec![0x00, 0xa5, 0xa5, 0x5a, 0x86]; // noise that looks like a start
        stream.extend(&bad);
        stream.extend(&good[..6]); // cut short
        stream.extend(&good);
        let expected = [Frame { kind: 0x86, payload: vec![0, 0] }];
        assert_eq!(Decoder::default().push(&stream), expected);
        let mut d = Decoder::default();
        let one_at_a_time: Vec<Frame> = stream.iter().flat_map(|b| d.push(&[*b])).collect();
        assert_eq!(one_at_a_time, expected);

        // A length no device sends must not hold back the frame behind it.
        for head in [[0xa5, 0x5a, 0x90, 0x04, 0x40], [0xa5, 0x5a, 0x86, 0x03, 0x00], [0xa5, 0x5a, 0x33, 0x00, 0x00]] {
            let mut d = Decoder::default();
            assert!(d.push(&head).is_empty());
            assert_eq!(d.push(&good), expected);
        }
    }

    #[test]
    fn replies_end_a_capture_that_was_cut_short() {
        let mut capture = vec![5, 0, 0];
        capture.extend([0xa5; 1024]);
        let stream = encode(CAPTURE, &capture);
        let reply = encode(0x81, &[1; IDENTITY_LEN]);
        let mut d = Decoder::default();
        assert!(d.push(&stream[..600]).is_empty());
        assert_eq!(d.push(&reply[..9]), []);
        assert_eq!(d.push(&reply[9..]), [Frame { kind: 0x81, payload: vec![1; IDENTITY_LEN] }]);
        assert_eq!(d.pending(), 0);
        // Without a reply the caller decides when to give up.
        assert!(d.push(&stream[..600]).is_empty() && d.capture_started());
        d.give_up();
        assert!(d.pending() == 0 && !d.capture_started());
        assert_eq!(d.push(&stream).len(), 1);
    }

    /// Text and frames in order, with neighbouring text joined.
    fn items(chunks: &[&[u8]]) -> Vec<Item> {
        let mut d = Decoder::default();
        let mut out: Vec<Item> = Vec::new();
        let mut add = |item: Item| match (out.last_mut(), item) {
            (Some(Item::Text(last)), Item::Text(more)) => last.extend(more),
            (_, item) => out.push(item),
        };
        for chunk in chunks {
            d.push_all(chunk).into_iter().for_each(&mut add);
        }
        let rest = d.release();
        if !rest.is_empty() {
            add(Item::Text(rest));
        }
        out
    }

    #[test]
    fn text_and_frames_are_separated() {
        let reply = |kind, payload: &[u8]| Item::Frame(Frame { kind, payload: payload.into() });
        let text = |t: &str| Item::Text(t.into());
        // In UTF-8, "åZ" contains the marker A5 5A.
        let parts = [
            (text("åZ one\r\n"), "åZ one\r\n".as_bytes().to_vec()),
            (reply(0xa5, &[1, 0, 0, 0, 0, 0]), encode(0xa5, &[1, 0, 0, 0, 0, 0])),
            (text("two åååZåZ"), "two åååZåZ".into()),
            (reply(0xa0, &[0xa5; 24]), encode(0xa0, &[0xa5; 24])),
            (reply(0xa3, b"\xa5\x5a"), encode(0xa3, b"\xa5\x5a")),
            (text("\u{0}three å"), "\u{0}three å".into()),
        ];
        let stream = parts.iter().flat_map(|(_, bytes)| bytes.clone()).collect::<Vec<_>>();
        let expected = parts.into_iter().map(|(item, _)| item).collect::<Vec<_>>();
        assert_eq!(items(&[&stream]), expected);
        for at in 0..stream.len() {
            assert_eq!(items(&[&stream[..at], &stream[at..]]), expected, "split at {at}");
        }
        assert_eq!(items(&stream.chunks(1).collect::<Vec<_>>()), expected);
    }

    #[test]
    fn damaged_frames_are_not_text() {
        let good = encode(0xa4, &[1, 0, 0, 0, 0, 0]);
        let mut bad = good.clone();
        bad[7] ^= 4;
        let frame = Item::Frame(Frame { kind: 0xa4, payload: vec![1, 0, 0, 0, 0, 0] });
        assert_eq!(items(&[b"a", &bad, b"b", &good]), [Item::Text(b"ab".to_vec()), frame.clone()]);
        // A capture that broke off is no text either.
        let mut capture = vec![5, 0, 0];
        capture.extend([0x41; 1024]);
        assert_eq!(items(&[b"a", &encode(CAPTURE, &capture)[..600], &good, b"b"]),
            [Item::Text(b"a".to_vec()), frame, Item::Text(b"b".to_vec())]);
        assert_eq!(items(&[&encode(CAPTURE, &capture)[..600]]), []);
    }

    /// Bytes that the simulated system core sent, and the split of tests/system/check_system.py.
    #[test]
    fn decoder_agrees_with_the_core() {
        let hex = include_str!("../../../tests/system/recorded.txt");
        let mut lines = hex.lines().filter(|l| !l.starts_with('#'));
        let bytes = |text: &str| -> Vec<u8> {
            (0..text.len() / 2).map(|i| u8::from_str_radix(&text[2 * i..2 * i + 2], 16).unwrap()).collect()
        };
        let mut sessions = 0;
        while let (Some(stream), Some(text), Some(frames)) = (lines.next(), lines.next(), lines.next()) {
            let (mut got_text, mut got_frames) = (Vec::new(), Vec::new());
            for item in items(&bytes(stream).chunks(7).collect::<Vec<_>>()) {
                match item {
                    Item::Text(t) => got_text.extend(t),
                    Item::Frame(f) => got_frames.push(format!("{:02x}:{}", f.kind, f.payload.iter().map(|b| format!("{b:02x}")).collect::<String>())),
                }
            }
            assert_eq!(got_text, bytes(text));
            assert_eq!(got_frames.join(" "), frames);
            sessions += 1;
        }
        assert!(sessions >= 15, "{sessions}");
    }

    #[test]
    fn identity_fields() {
        let mut p = vec![1, 9, 12];
        p.extend(83_333u32.to_le_bytes());
        p.extend([1, 2, 3, 4, 5, 6, 7, 8]);
        let id = parse_identity(&p).unwrap();
        assert_eq!(id, Identity { width: 9, depth: 4096, period_ps: 83_333, hash: [1, 2, 3, 4, 5, 6, 7, 8] });
        assert!(parse_identity(&p[..14]).is_err());
        for (at, value) in [(0, 2), (1, 0), (1, 33), (2, 7), (2, 13)] {
            let mut bad = p.clone();
            bad[at] = value;
            assert!(parse_identity(&bad).is_err(), "{at} {value}");
        }
    }

    #[test]
    fn configuration_bits() {
        let s = Settings {
            version: 1,
            board: None,
            pins: None,
            clock: "clk".into(),
            clock_hz: 12_000_000,
            depth: 1024,
            pre: 0x0102,
            take_uart: false,
            probes: vec![
                Probe { name: "a".into(), msb: 2, lsb: 0, trigger: "x01".into() },
                Probe { name: "b".into(), msb: 0, lsb: 0, trigger: "r".into() },
                Probe { name: "c".into(), msb: 0, lsb: 0, trigger: "f".into() },
                Probe { name: "d".into(), msb: 0, lsb: 0, trigger: "e".into() },
            ],
        };
        // Probe bits 0 to 5 are a[0]=1, a[1]=0, a[2]=x, b rising, c falling, d either.
        let mut expected = [0u8; 18];
        expected[..5].copy_from_slice(&[0x02, 0x01, 0x12, 0x30, 0x54]);
        assert_eq!(configure_payload(&s).unwrap(), expected);
    }

    #[test]
    fn capture_to_waveform() {
        let capture = Capture::parse(map(), &payload()).unwrap();
        assert_eq!((capture.trigger, capture.forced, capture.samples.len()), (40, false, 256));
        let data = parse_vcd_str(&capture.to_vcd(), None).unwrap();
        let names: Vec<String> = data.signals.iter().map(|s| s.full_display_name()).collect();
        assert_eq!(names, ["demo.trigger", "demo.core.state[6:0]", "demo.core.valid", "demo.lane[1].u.hi[5]"]);
        let at = |sample: u64| sample * 83_333;
        assert_eq!(data.timescale_ps, 1.0);
        for i in [0u64, 39, 40, 41, 127, 128, 255] {
            assert_eq!(data.value_at(0, at(i)), if i == 40 { "1" } else { "0" }, "trigger at {i}");
            assert_eq!(data.value_at(1, at(i)), format!("{:07b}", i & 0x7f), "state at {i}");
            assert_eq!(data.value_at(2, at(i)), if i >= 40 { "1" } else { "0" });
            assert_eq!(data.value_at(3, at(i)), if i % 3 == 0 { "1" } else { "0" });
        }
        assert_eq!(data.max_time, at(256));
    }

    #[test]
    fn malformed_captures_are_rejected() {
        let good = payload();
        assert!(Capture::parse(map(), &good[..good.len() - 1]).is_err());
        for (at, value) in [(1, 1), (2, 2), (4, 0x02)] {
            let mut bad = good.clone();
            bad[at] |= value;
            assert!(Capture::parse(map(), &bad).is_err(), "byte {at}");
        }
    }

    #[test]
    fn ffs2_round_trip() {
        let mut data = payload();
        data[2] = 1;
        let capture = Capture::parse(map(), &data).unwrap();
        let file = capture.to_ffs();
        assert!(file.starts_with(b"FFS2"));
        assert_eq!(Capture::from_ffs(&file).unwrap(), capture);
        assert_eq!(ffs_to_vcd(&file).unwrap(), capture.to_vcd());
        for at in [0, 5, 60, 400, file.len() - 1] {
            let mut bad = file.clone();
            bad[at] ^= 1;
            assert!(Capture::from_ffs(&bad).is_err(), "byte {at}");
        }
        for size in [0, 3, 8, 20, file.len() - 1] {
            assert!(Capture::from_ffs(&file[..size]).is_err());
        }
    }

    #[test]
    fn ffs1_still_opens() {
        let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let old = std::fs::read(root.join("results/scope/icestick.ffs")).unwrap();
        assert_eq!(ffs_to_vcd(&old).unwrap(), crate::scope::to_vcd(&old).unwrap());
        assert!(ffs_to_vcd(b"nothing").is_err());

        let path = std::env::temp_dir().join(format!("live {}.ffs", std::process::id()));
        std::fs::write(&path, Capture::parse(map(), &payload()).unwrap().to_ffs()).unwrap();
        let opened = crate::waveform::parse_vcd_file(&path);
        std::fs::remove_file(&path).unwrap();
        assert_eq!(opened.unwrap().signals.len(), 4);
    }
}
