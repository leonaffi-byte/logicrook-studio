// SPDX-License-Identifier: MPL-2.0
//! Waveform viewer.
//!
//! * [`parse_vcd_str`] / [`parse_vcd_file`] turn an IEEE 1364 value change dump into
//!   [`VcdData`]. Aliased identifiers share one [`Wave`], so big hierarchical dumps stay compact.
//! * [`WaveformViewer`] is the interactive view: a virtualised signal browser on the left and a
//!   painted wave canvas (signal names, value at cursor A, waves) with a time ruler, two cursors,
//!   per-signal radix / analog / colour, and decimation so million-edge clocks stay smooth.

use crate::theme::{self, icon, pal};
use eframe::egui;
use egui::{pos2, vec2, Align, Align2, Color32, FontId, Key, Layout, Margin, PointerButton, Rect, RichText, Sense, Ui};
use serde::{Deserialize, Serialize};
use std::borrow::Cow;
use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::mpsc::{self, Receiver, TryRecvError};
use std::time::Duration;

// -------------------------------------------------------------------------------------------
// Radix & presets
// -------------------------------------------------------------------------------------------

#[derive(Clone, Copy, PartialEq, Eq, Debug, Serialize, Deserialize)]
pub enum Radix {
    Hex,
    Unsigned,
    Signed,
    Binary,
    Ascii,
}

impl Radix {
    pub const ALL: [Radix; 5] = [Radix::Hex, Radix::Unsigned, Radix::Signed, Radix::Binary, Radix::Ascii];

    pub fn label(self) -> &'static str {
        match self {
            Radix::Hex => "Hex",
            Radix::Unsigned => "Dec",
            Radix::Signed => "Signed",
            Radix::Binary => "Bin",
            Radix::Ascii => "ASCII",
        }
    }

    pub fn next(self) -> Self {
        match self {
            Radix::Hex => Radix::Unsigned,
            Radix::Unsigned => Radix::Signed,
            Radix::Signed => Radix::Binary,
            Radix::Binary => Radix::Ascii,
            Radix::Ascii => Radix::Hex,
        }
    }
}

/// One signal of a saved waveform layout. `color_idx` 0 means the theme default colour,
/// 1..=6 pick one of the categorical colours.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct SignalPresetEntry {
    pub full_name: String,
    pub radix: Radix,
    pub analog: bool,
    pub color_idx: u8,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct WaveformPreset {
    pub signals: Vec<SignalPresetEntry>,
}

const CUSTOM_COLORS: usize = 6;

fn custom_color(i: u8) -> Color32 {
    let p = pal();
    [p.cat_logic, p.cat_ff, p.cat_io, p.cat_bram, p.cat_dsp, p.cat_clock][i as usize % CUSTOM_COLORS]
}

// -------------------------------------------------------------------------------------------
// Data model
// -------------------------------------------------------------------------------------------

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum SignalKind {
    /// Single-bit net or variable.
    Bit,
    /// Multi-bit vector (also `integer`).
    Bus,
    /// `real` / `realtime` variable.
    Real,
    /// Named `event`.
    Event,
    /// String variable (non-standard, written by some simulators).
    Text,
}

/// Value changes of one VCD identifier. Bit vectors are stored normalised: lowercase,
/// exactly `width` characters of `0 1 x z`. Real values are stored as their decimal text.
#[derive(Clone, Debug, Default)]
pub struct Wave {
    pub times: Vec<u64>,
    pub values: Vec<Cow<'static, str>>,
    width: usize,
    kind: Option<SignalKind>,
}

impl Wave {
    fn new(width: usize, kind: SignalKind) -> Self {
        Self {
            times: Vec::new(),
            values: Vec::new(),
            width,
            kind: Some(kind),
        }
    }

    pub fn len(&self) -> usize {
        self.times.len()
    }

    pub fn is_empty(&self) -> bool {
        self.times.is_empty()
    }

    /// Value at time `t`; `"x"` before the first change.
    pub fn value_at(&self, t: u64) -> &str {
        let i = self.times.partition_point(|&ts| ts <= t);
        if i == 0 {
            "x"
        } else {
            &self.values[i - 1]
        }
    }

    fn push(&mut self, t: u64, v: Cow<'static, str>) {
        let dedupe = self.kind != Some(SignalKind::Event);
        if let Some(&last_t) = self.times.last() {
            if t < last_t {
                return; // non-monotonic dump: ignore
            }
            let n = self.values.len();
            if t == last_t {
                if dedupe && n >= 2 && self.values[n - 2] == v {
                    self.times.pop();
                    self.values.pop();
                } else {
                    self.values[n - 1] = v;
                }
                return;
            }
            if dedupe && self.values[n - 1] == v {
                return;
            }
        }
        self.times.push(t);
        self.values.push(v);
    }
}

#[derive(Clone, Debug)]
pub struct VcdSignal {
    pub id: String,
    /// Hierarchical name without the bit range, e.g. `tb.dut.count`.
    pub full_name: String,
    /// Leaf name without the bit range, e.g. `count`.
    pub short_name: String,
    /// Declared bit range, e.g. `[31:0]`, or empty.
    pub range: String,
    pub scope: String,
    pub width: usize,
    /// VCD variable type as written (`wire`, `reg`, `integer`, `real`, ...).
    pub var_type: String,
    pub kind: SignalKind,
    /// Index into [`VcdData::waves`].
    pub wave: usize,
}

impl VcdSignal {
    /// Leaf name with its range shown exactly once (`cyc[31:0]`).
    pub fn display_name(&self) -> String {
        if !self.range.is_empty() {
            format!("{}{}", self.short_name, self.range)
        } else if self.kind == SignalKind::Bus && self.width > 1 {
            format!("{}[{}:0]", self.short_name, self.width - 1)
        } else {
            self.short_name.clone()
        }
    }

    /// Hierarchical name with its range shown exactly once (`tb.cyc[31:0]`).
    pub fn full_display_name(&self) -> String {
        if self.scope.is_empty() {
            self.display_name()
        } else {
            format!("{}.{}", self.scope, self.display_name())
        }
    }
}

#[derive(Clone, Debug, Default)]
pub struct VcdData {
    pub path: Option<PathBuf>,
    pub timescale: String,
    pub timescale_ps: f64,
    pub max_time: u64,
    pub signals: Vec<VcdSignal>,
    pub waves: Vec<Wave>,
    /// Scope paths in declaration (depth-first) order.
    pub scopes: Vec<String>,
    /// Which signals of the file are missing here, for the user.
    pub left_out: Option<String>,
}

impl VcdData {
    pub fn wave_of(&self, sig: usize) -> &Wave {
        &self.waves[self.signals[sig].wave]
    }

    pub fn value_at(&self, sig: usize, t: u64) -> &str {
        self.wave_of(sig).value_at(t)
    }

    pub fn format_at(&self, sig: usize, t: u64, radix: Radix) -> String {
        let s = &self.signals[sig];
        format_value(self.value_at(sig, t), s.width, s.kind, radix)
    }
}

// -------------------------------------------------------------------------------------------
// Parser
// -------------------------------------------------------------------------------------------

fn parse_timescale_ps(ts: &str) -> f64 {
    let s = ts.trim().to_lowercase();
    let num_end = s.find(|c: char| !c.is_ascii_digit() && c != '.').unwrap_or(s.len());
    let num: f64 = s[..num_end].trim().parse().unwrap_or(1.0);
    let mult = match s[num_end..].trim() {
        "fs" => 0.001,
        "ps" => 1.0,
        "ns" => 1_000.0,
        "us" => 1_000_000.0,
        "ms" => 1_000_000_000.0,
        "s" => 1_000_000_000_000.0,
        _ => 1_000.0,
    };
    num * mult
}

fn skip_to_end<'a>(it: &mut impl Iterator<Item = &'a str>) {
    for t in it.by_ref() {
        if t == "$end" {
            break;
        }
    }
}

/// Split `$var` reference tokens into (name, range). Handles `cyc [31:0]` and `cyc[31:0]`.
fn split_name_range(parts: &[&str]) -> (String, String) {
    let Some(first) = parts.first() else {
        return (String::new(), String::new());
    };
    let rest: String = parts[1..].concat();
    if rest.starts_with('[') {
        return (first.to_string(), rest);
    }
    if !rest.is_empty() {
        return (parts.concat(), String::new());
    }
    if first.ends_with(']') {
        if let Some(lb) = first.rfind('[') {
            if lb > 0 && first[lb..].contains(':') {
                return (first[..lb].to_string(), first[lb..].to_string());
            }
        }
    }
    (first.to_string(), String::new())
}

fn norm_bit(c: char) -> char {
    match c {
        '0' | 'l' | 'L' => '0',
        '1' | 'h' | 'H' => '1',
        'z' | 'Z' => 'z',
        _ => 'x',
    }
}

fn scalar_cow(c: char) -> Cow<'static, str> {
    Cow::Borrowed(match norm_bit(c) {
        '0' => "0",
        '1' => "1",
        'z' => "z",
        _ => "x",
    })
}

/// Wider signals are left out. Every change of a signal is stored with all its bits, so a few bytes
/// of a broken file could fill the memory. A frame buffer of 1024 x 1024 bits still opens.
const MAX_SIGNAL_WIDTH: u64 = 1 << 20;
/// Signals after these are left out. One takes about 0.5 KB, so this many need 2.5 GB.
const MAX_SIGNALS: usize = 5_000_000;
/// Wider values show as hex: the time for decimal grows with the square of the width and would stop the view.
const MAX_DECIMAL_WIDTH: usize = 1 << 16;

/// Normalise a binary vector to exactly `width` chars, applying VCD left-extension rules.
fn normalize_bits(raw: &str, width: usize) -> String {
    let width = width.max(1);
    // Simulators normally emit an ASCII binary string with leading zeros
    // omitted. Copy those runs directly without allocating a Vec<char>.
    let n = if raw.is_ascii() {
        let bits = &raw[raw.len().saturating_sub(width)..];
        if bits.bytes().all(|b| matches!(b, b'0' | b'1')) {
            if bits.len() == width { return bits.to_owned(); }
            let mut value = String::with_capacity(width);
            value.extend(std::iter::repeat_n('0', width - bits.len()));
            value.push_str(bits);
            return value;
        }
        raw.len()
    } else {
        raw.chars().count()
    };
    let mut value = String::with_capacity(width);
    if n < width {
        let pad = match raw.chars().next().map(norm_bit) {
            Some('x') => 'x',
            Some('z') => 'z',
            _ => '0',
        };
        value.extend(std::iter::repeat_n(pad, width - n));
    }
    value.extend(raw.chars().skip(n.saturating_sub(width)).map(norm_bit));
    value
}

/// Parse VCD text. Returns `Err` for input that is not a VCD or declares no signals.
/// Memory for the stored values. Each change of a signal is stored with all its bits, so a small file with a wide
/// signal could ask for more than the computer has.
const MAX_VALUE_BYTES: usize = 2 << 30;

pub fn parse_vcd_str(text: &str, path: Option<PathBuf>) -> Result<VcdData, String> {
    parse_vcd_within(text, path, MAX_VALUE_BYTES)
}

fn parse_vcd_within(text: &str, path: Option<PathBuf>, max_value_bytes: usize) -> Result<VcdData, String> {
    let mut data = VcdData {
        path,
        timescale: "1ns".into(),
        timescale_ps: 1_000.0,
        ..Default::default()
    };
    let mut toks = text.split_ascii_whitespace();
    let mut scopes: Vec<&str> = Vec::new();
    let mut seen_scopes: HashSet<String> = HashSet::new();
    let mut id_to_wave: HashMap<&str, usize> = HashMap::new();
    let mut saw_keyword = false;
    let mut too_wide = Vec::new();
    let mut too_many = 0;

    // ---- header
    while let Some(tok) = toks.next() {
        match tok {
            "$timescale" => {
                saw_keyword = true;
                let mut parts = Vec::new();
                for t in toks.by_ref() {
                    if t == "$end" {
                        break;
                    }
                    parts.push(t);
                }
                let ts = parts.concat();
                if !ts.is_empty() {
                    data.timescale_ps = parse_timescale_ps(&ts);
                    data.timescale = ts;
                }
            }
            "$scope" => {
                saw_keyword = true;
                let _kind = toks.next();
                if let Some(name) = toks.next() {
                    if name != "$end" {
                        scopes.push(name);
                        let path = scopes.join(".");
                        if seen_scopes.insert(path.clone()) {
                            data.scopes.push(path);
                        }
                        skip_to_end(&mut toks);
                    }
                }
            }
            "$upscope" => {
                saw_keyword = true;
                scopes.pop();
                skip_to_end(&mut toks);
            }
            "$var" => {
                saw_keyword = true;
                let var_type = toks.next().unwrap_or("wire").to_string();
                let width = toks.next().unwrap_or("1");
                let width = width.parse::<u64>().unwrap_or(if width.bytes().all(|b| b.is_ascii_digit()) { u64::MAX } else { 1 });
                let id = toks.next().unwrap_or("");
                let mut parts = Vec::new();
                for t in toks.by_ref() {
                    if t == "$end" {
                        break;
                    }
                    parts.push(t);
                }
                let (short_name, range) = split_name_range(&parts);
                if id.is_empty() || id == "$end" || short_name.is_empty() {
                    continue;
                }
                if width > MAX_SIGNAL_WIDTH {
                    too_wide.push(short_name);
                    continue;
                }
                if data.signals.len() >= MAX_SIGNALS {
                    too_many += 1;
                    continue;
                }
                let width = width as usize;
                let kind = match var_type.as_str() {
                    "real" | "realtime" | "shortreal" => SignalKind::Real,
                    "event" => SignalKind::Event,
                    "string" => SignalKind::Text,
                    _ if width > 1 => SignalKind::Bus,
                    _ => SignalKind::Bit,
                };
                let wave = *id_to_wave.entry(id).or_insert_with(|| {
                    data.waves.push(Wave::new(width, kind));
                    data.waves.len() - 1
                });
                let scope = scopes.join(".");
                let full_name = if scope.is_empty() {
                    short_name.clone()
                } else {
                    format!("{scope}.{short_name}")
                };
                data.signals.push(VcdSignal {
                    id: id.to_string(),
                    full_name,
                    short_name,
                    range,
                    scope,
                    width: width.max(1),
                    var_type,
                    kind,
                    wave,
                });
            }
            "$enddefinitions" => {
                saw_keyword = true;
                skip_to_end(&mut toks);
                break;
            }
            t if t.starts_with('$') => {
                saw_keyword = true;
                skip_to_end(&mut toks);
            }
            _ => {
                if !saw_keyword {
                    return Err("This file is not a VCD waveform.".into());
                }
            }
        }
    }
    let mut left_out = Vec::new();
    if !too_wide.is_empty() {
        let names = too_wide.iter().take(3).map(String::as_str).collect::<Vec<_>>().join(", ");
        let more = if too_wide.len() > 3 { format!(" and {} more", too_wide.len() - 3) } else { String::new() };
        left_out.push(format!("Left out, wider than {MAX_SIGNAL_WIDTH} bits: {names}{more}."));
    }
    if too_many > 0 {
        left_out.push(format!("Only the first {MAX_SIGNALS} signals are shown, {too_many} are left out."));
    }
    if data.signals.is_empty() {
        return Err(if !left_out.is_empty() {
            left_out.join(" ")
        } else if saw_keyword {
            "The VCD file declares no signals.".into()
        } else {
            "This file is not a VCD waveform.".into()
        });
    }

    // A VCD uses the shortest identifiers for its first (and often hottest)
    // signals. Avoid hashing the same single-byte names on every transition.
    let mut short = [None; 128];
    for (&name, &index) in &id_to_wave {
        if let &[byte] = name.as_bytes() {
            short[byte as usize] = Some(index);
        }
    }
    let lookup = |name: &str| match name.as_bytes() {
        &[byte] => short[byte as usize],
        _ => id_to_wave.get(name).copied(),
    };

    // ---- value changes (token based: several changes may share one line)
    let mut cur_time: u64 = 0;
    let mut stored = 0;
    while let Some(tok) = toks.next() {
        if stored > max_value_bytes {
            left_out.push(format!("The file has more values than fit in {} GB: it is shown up to time {cur_time}.", MAX_VALUE_BYTES >> 30));
            break;
        }
        let b = tok.as_bytes()[0];
        match b {
            b'#' => {
                if let Ok(t) = tok[1..].parse::<u64>() {
                    cur_time = t;
                    data.max_time = data.max_time.max(t);
                }
            }
            b'$' => match tok {
                "$dumpvars" | "$dumpall" | "$dumpon" | "$dumpoff" | "$end" => {}
                _ => skip_to_end(&mut toks),
            },
            b'b' | b'B' => {
                let val = &tok[1..];
                if let Some(id) = toks.next() {
                    if let Some(w) = lookup(id) {
                        let wave = &mut data.waves[w];
                        let v = if wave.width <= 1 && wave.kind == Some(SignalKind::Bit) {
                            scalar_cow(val.chars().last().unwrap_or('x'))
                        } else {
                            Cow::Owned(normalize_bits(val, wave.width))
                        };
                        stored += v.len();
                        wave.push(cur_time, v);
                    }
                }
            }
            b'r' | b'R' => {
                let val = &tok[1..];
                if let Some(id) = toks.next() {
                    if let Some(w) = lookup(id) {
                        let v = match val.parse::<f64>() {
                            Ok(f) => Cow::Owned(f.to_string()),
                            Err(_) => Cow::Borrowed("x"),
                        };
                        stored += v.len();
                        data.waves[w].push(cur_time, v);
                    }
                }
            }
            b's' | b'S' => {
                let val = tok[1..].to_string();
                if let Some(id) = toks.next() {
                    if let Some(w) = lookup(id) {
                        stored += val.len();
                        data.waves[w].push(cur_time, Cow::Owned(val));
                    }
                }
            }
            b'0' | b'1' | b'x' | b'X' | b'z' | b'Z' | b'u' | b'U' | b'w' | b'W' | b'l' | b'L' | b'h' | b'H' | b'-' => {
                let mut id = &tok[1..];
                if id.is_empty() {
                    id = toks.next().unwrap_or("");
                }
                if let Some(w) = lookup(id) {
                    let wave = &mut data.waves[w];
                    let v = if wave.width > 1 && matches!(wave.kind, Some(SignalKind::Bus)) {
                        Cow::Owned(normalize_bits(&tok[..1], wave.width))
                    } else {
                        scalar_cow(b as char)
                    };
                    stored += v.len();
                    wave.push(cur_time, v);
                }
            }
            _ => {}
        }
    }
    data.left_out = (!left_out.is_empty()).then(|| left_out.join(" "));
    Ok(data)
}

pub fn parse_vcd_file(path: &Path) -> Result<VcdData, String> {
    let bytes = fs::read(path).map_err(|e| format!("cannot read the file ({e})"))?;
    if path.extension().is_some_and(|ext| ext.eq_ignore_ascii_case("ffs")) {
        return parse_vcd_str(&crate::scope::protocol::ffs_to_vcd(&bytes)?, Some(path.to_path_buf()));
    }
    let text = String::from_utf8_lossy(&bytes);
    parse_vcd_str(&text, Some(path.to_path_buf()))
}

// -------------------------------------------------------------------------------------------
// Value formatting
// -------------------------------------------------------------------------------------------

fn to_hex(bits: &[u8]) -> String {
    let mut out = Vec::with_capacity(bits.len() / 4 + 1);
    let mut end = bits.len();
    while end > 0 {
        let start = end.saturating_sub(4);
        let nib = &bits[start..end];
        let c = if nib.iter().all(|&b| b == b'z') {
            'z'
        } else if nib.iter().any(|&b| b == b'x' || b == b'z') {
            'x'
        } else {
            let v = nib.iter().fold(0u32, |a, &b| (a << 1) | u32::from(b == b'1'));
            char::from_digit(v, 16).unwrap_or('0').to_ascii_uppercase()
        };
        out.push(c);
        end = start;
    }
    out.iter().rev().collect()
}

/// Unsigned decimal of a clean 0/1 bit string of any width.
fn to_dec(bits: &[u8]) -> String {
    if bits.len() <= 128 {
        let v = bits.iter().fold(0u128, |a, &b| (a << 1) | u128::from(b == b'1'));
        return v.to_string();
    }
    // Little-endian base-1e9 limbs.
    let mut limbs: Vec<u32> = vec![0];
    for part in bits.chunks(29) {
        let mut carry = part.iter().fold(0, |a, &b| (a << 1) | u64::from(b == b'1'));
        for l in limbs.iter_mut() {
            let v = (u64::from(*l) << part.len()) + carry;
            *l = (v % 1_000_000_000) as u32;
            carry = v / 1_000_000_000;
        }
        if carry > 0 {
            limbs.push(carry as u32);
        }
    }
    let mut s = limbs.last().copied().unwrap_or(0).to_string();
    for l in limbs.iter().rev().skip(1) {
        s.push_str(&format!("{l:09}"));
    }
    s
}

fn negate_twos(bits: &[u8]) -> Vec<u8> {
    let mut out: Vec<u8> = bits.iter().map(|&b| if b == b'1' { b'0' } else { b'1' }).collect();
    for b in out.iter_mut().rev() {
        if *b == b'0' {
            *b = b'1';
            break;
        }
        *b = b'0';
    }
    out
}

fn format_real(v: f64) -> String {
    if v == 0.0 {
        return "0".into();
    }
    let a = v.abs();
    if !(1e-3..1e7).contains(&a) {
        return format!("{v:.4e}");
    }
    trim_num(format!("{v:.6}"))
}

fn trim_num(s: String) -> String {
    if s.contains('.') {
        s.trim_end_matches('0').trim_end_matches('.').to_string()
    } else {
        s
    }
}

/// Format a raw stored value for display.
///
/// Bit vectors of any width are supported; nibbles containing x/z show as `x`/`z` digits in hex.
/// Decimal and ASCII fall back to hex when the value contains x or z, decimal also when it is very wide.
pub fn format_value(raw: &str, width: usize, kind: SignalKind, radix: Radix) -> String {
    match kind {
        SignalKind::Real => match raw.parse::<f64>() {
            Ok(v) => format_real(v),
            Err(_) => "x".into(),
        },
        SignalKind::Text => raw.to_string(),
        SignalKind::Bit | SignalKind::Event => raw.chars().next().map(norm_bit).unwrap_or('x').to_string(),
        SignalKind::Bus => {
            let norm = normalize_bits(raw, width);
            let bits = norm.as_bytes();
            let has_xz = bits.iter().any(|&b| b == b'x' || b == b'z');
            if has_xz && radix != Radix::Binary {
                if bits.iter().all(|&b| b == b'x') {
                    return "x".into();
                }
                if bits.iter().all(|&b| b == b'z') {
                    return "z".into();
                }
                return to_hex(bits);
            }
            match radix {
                Radix::Unsigned | Radix::Signed if bits.len() > MAX_DECIMAL_WIDTH => to_hex(bits),
                Radix::Binary => norm,
                Radix::Hex => to_hex(bits),
                Radix::Unsigned => to_dec(bits),
                Radix::Signed => {
                    if bits.len() > 1 && bits[0] == b'1' {
                        format!("-{}", to_dec(&negate_twos(bits)))
                    } else {
                        to_dec(bits)
                    }
                }
                Radix::Ascii => {
                    let pad = (8 - bits.len() % 8) % 8;
                    let mut padded = vec![b'0'; pad];
                    padded.extend_from_slice(bits);
                    padded
                        .chunks(8)
                        .map(|c| {
                            let v = c.iter().fold(0u8, |a, &b| (a << 1) | u8::from(b == b'1'));
                            if (0x20..=0x7E).contains(&v) {
                                v as char
                            } else {
                                '.'
                            }
                        })
                        .collect()
                }
            }
        }
    }
}

/// Numeric value of a stored value for analog plots; NaN for x/z.
fn numeric_value(raw: &str, kind: SignalKind, signed: bool) -> f64 {
    match kind {
        SignalKind::Real => raw.parse().unwrap_or(f64::NAN),
        _ => {
            let b = raw.as_bytes();
            if b.iter().any(|&c| c != b'0' && c != b'1') {
                return f64::NAN;
            }
            let v = b.iter().fold(0f64, |a, &c| a * 2.0 + f64::from(u8::from(c == b'1')));
            if signed && b.len() > 1 && b[0] == b'1' {
                v - 2f64.powi(b.len() as i32)
            } else {
                v
            }
        }
    }
}

// -------------------------------------------------------------------------------------------
// Time helpers
// -------------------------------------------------------------------------------------------

const UNITS: [(f64, &str); 6] = [
    (1e12, "s"),
    (1e9, "ms"),
    (1e6, "µs"),
    (1e3, "ns"),
    (1.0, "ps"),
    (1e-3, "fs"),
];

fn unit_for(ps: f64) -> (f64, &'static str) {
    let a = ps.abs();
    for u in UNITS {
        if a >= u.0 {
            return u;
        }
    }
    UNITS[UNITS.len() - 1]
}

/// Human time for a picosecond value, e.g. `1.25 µs`.
pub fn format_ps(ps: f64) -> String {
    if ps == 0.0 {
        return "0".into();
    }
    let (div, unit) = unit_for(ps);
    format!("{} {}", trim_num(format!("{:.3}", ps / div)), unit)
}

/// Human time for a tick count in the dump's timescale.
pub fn format_time(ticks: u64, timescale_ps: f64) -> String {
    format_ps(ticks as f64 * timescale_ps)
}

fn format_freq(hz: f64) -> String {
    let (div, unit) = if hz >= 1e9 {
        (1e9, "GHz")
    } else if hz >= 1e6 {
        (1e6, "MHz")
    } else if hz >= 1e3 {
        (1e3, "kHz")
    } else {
        (1.0, "Hz")
    };
    format!("{} {}", trim_num(format!("{:.3}", hz / div)), unit)
}

fn nice_step(raw: f64) -> f64 {
    if raw <= 0.0 || !raw.is_finite() {
        return 1.0;
    }
    let p = 10f64.powf(raw.log10().floor());
    let n = raw / p;
    let m = if n <= 1.0 {
        1.0
    } else if n <= 2.0 {
        2.0
    } else if n <= 5.0 {
        5.0
    } else {
        10.0
    };
    m * p
}

/// Keep the two cursor readouts in time order even when both hit an edge.
/// Return false if only the compact A/B labels will fit.
fn place_cursor_flags(bounds: Rect, left: &mut Rect, right: &mut Rect) -> bool {
    const GAP: f32 = 3.0;
    let width = left.width() + GAP + right.width();
    if width > bounds.width() {
        return false;
    }
    if left.right() + GAP > right.left() {
        let x = ((left.left() + right.right() - width) * 0.5).clamp(bounds.left(), (bounds.right() - width).max(bounds.left()));
        *left = Rect::from_min_size(pos2(x, left.top()), left.size());
        *right = Rect::from_min_size(pos2(left.right() + GAP, right.top()), right.size());
    }
    true
}

/// Preserve the local signal and bit range when a scope is too long for its column.
fn fit_signal(label: &str, max_chars: usize) -> String {
    let Some((scope, leaf)) = label.rsplit_once('.') else { return fit_text(label, max_chars) };
    let room = max_chars.saturating_sub(leaf.chars().count() + 1);
    if room < 2 {
        return fit_text(leaf, max_chars);
    }
    if scope.starts_with('_') && scope.chars().count() > room {
        let tail: String = scope.chars().skip(scope.chars().count() - room + 1).collect();
        return format!("…{tail}.{leaf}");
    }
    format!("{}.{leaf}", fit_text(scope, room))
}

fn fit_text(s: &str, max_chars: usize) -> String {
    let n = s.chars().count();
    if n <= max_chars {
        s.to_string()
    } else if max_chars == 0 {
        String::new()
    } else {
        let mut t: String = s.chars().take(max_chars - 1).collect();
        t.push('…');
        t
    }
}

// -------------------------------------------------------------------------------------------
// Drawing helpers
// -------------------------------------------------------------------------------------------

/// Geometry of one wave lane on screen.
struct Lane<'a> {
    p: &'a egui::Painter,
    x0: f32,
    x1: f32,
    view_start: f64,
    span: f64,
    data_end: f64,
    y_hi: f32,
    y_lo: f32,
    lw: f32,
    ppp: f32,
    odd: bool,
}

impl Lane<'_> {
    fn x(&self, t: f64) -> f32 {
        self.x0 + (((t - self.view_start) / self.span) as f32) * (self.x1 - self.x0)
    }
    fn t(&self, x: f32) -> f64 {
        self.view_start + f64::from((x - self.x0) / (self.x1 - self.x0)) * self.span
    }
    fn clampx(&self, x: f32) -> f32 {
        x.clamp(self.x0 - 4.0, self.x1 + 4.0)
    }
    /// Snap a coordinate so `lw`-wide lines land on whole physical pixels.
    fn snap(&self, v: f32) -> f32 {
        if self.odd {
            ((v * self.ppp).floor() + 0.5) / self.ppp
        } else {
            (v * self.ppp).round() / self.ppp
        }
    }
    fn mid(&self) -> f32 {
        self.snap((self.y_hi + self.y_lo) * 0.5)
    }
    fn hline(&self, xa: f32, xb: f32, y: f32, c: Color32) {
        self.p.hline(xa..=xb, self.snap(y), theme::stroke(self.lw, c));
    }
    fn vline(&self, x: f32, ya: f32, yb: f32, c: Color32) {
        self.p.vline(self.snap(x), ya.min(yb)..=ya.max(yb), theme::stroke(self.lw, c));
    }
    fn hatch(&self, xa: f32, xb: f32, ya: f32, yb: f32, c: Color32) {
        let h = yb - ya;
        if h <= 0.0 || xb <= xa {
            return;
        }
        let mut s = ((xa - h) / 6.0).floor() * 6.0;
        let st = theme::stroke(1.0, c);
        while s < xb {
            let ua = ((xa - s) / h).max(0.0);
            let ub = ((xb - s) / h).min(1.0);
            if ua < ub {
                self.p.line_segment([pos2(s + ua * h, yb - ua * h), pos2(s + ub * h, yb - ub * h)], st);
            }
            s += 6.0;
        }
    }
    fn x_block(&self, xa: f32, xb: f32) {
        let c = pal().wave_x;
        self.p.rect_filled(Rect::from_min_max(pos2(xa, self.y_hi), pos2(xb, self.y_lo)), 0.0, c.gamma_multiply(0.14));
        self.hatch(xa, xb, self.y_hi, self.y_lo, c.gamma_multiply(0.45));
        self.hline(xa, xb, self.y_hi, c.gamma_multiply(0.8));
        self.hline(xa, xb, self.y_lo, c.gamma_multiply(0.8));
    }
}

enum Seg {
    /// One value from `x0` to `x1`; `None` means "before the first change" (x).
    Value { x0: f32, x1: f32, k: Option<usize> },
    /// Transitions narrower than `min_w` merged into one busy block.
    Dense { x0: f32, x1: f32 },
}

/// Walk the visible segments of `times`, merging sub-pixel transitions. Cost is
/// O(visible segments + pixels·log N), independent of the total edge count.
fn segments(lane: &Lane, times: &[u64], min_w: f32, mut f: impl FnMut(Seg)) {
    let n = times.len();
    let end_view = lane.view_start + lane.span;
    let data_end = lane.data_end.max(times.last().map_or(0.0, |&t| t as f64));
    if n == 0 {
        f(Seg::Value { x0: lane.x(0.0), x1: lane.x(data_end), k: None });
        return;
    }
    if times[0] as f64 > lane.view_start {
        f(Seg::Value { x0: lane.x(0.0), x1: lane.x(times[0] as f64), k: None });
    }
    let tf = |i: usize| times[i] as f64;
    let mut k = times.partition_point(|&t| (t as f64) <= lane.view_start).saturating_sub(1);
    while k < n {
        let t0 = tf(k);
        if t0 > end_view {
            break;
        }
        let x0 = lane.x(t0);
        let x1 = lane.x(if k + 1 < n { tf(k + 1) } else { data_end });
        if x1 - x0 >= min_w || k + 1 >= n {
            f(Seg::Value { x0, x1, k: Some(k) });
            k += 1;
            continue;
        }
        let mut j = k + 1;
        loop {
            let xj = lane.x(tf(j));
            if xj > lane.x1 || j + 1 >= n {
                break;
            }
            if lane.x(tf(j + 1)) - xj >= min_w {
                break;
            }
            let lim = lane.t(xj + min_w);
            let j2 = times.partition_point(|&t| (t as f64) < lim);
            j = j2.saturating_sub(1).max(j + 1).min(n - 1);
        }
        f(Seg::Dense { x0, x1: lane.x(tf(j)) });
        k = j;
    }
}

#[derive(Clone, Copy, PartialEq)]
enum Level {
    Hi,
    Lo,
    Z,
    X,
}

fn draw_bits(lane: &Lane, w: &Wave, color: Color32) {
    let p = pal();
    let mut prev: Option<Level> = None;
    let fill = color.gamma_multiply(0.10);
    let mid = lane.mid();
    segments(lane, &w.times, 2.0, |seg| match seg {
        Seg::Value { x0, x1, k } => {
            let c = k.map(|k| w.values[k].chars().next().unwrap_or('x')).unwrap_or('x');
            let lvl = match c {
                '1' => Level::Hi,
                '0' => Level::Lo,
                'z' => Level::Z,
                _ => Level::X,
            };
            let xa = lane.clampx(x0);
            let xb = lane.clampx(x1);
            if xb <= xa {
                return;
            }
            let y_of = |l: Level| match l {
                Level::Hi => lane.y_hi,
                Level::Lo => lane.y_lo,
                _ => mid,
            };
            if let Some(pl) = prev {
                if pl != lvl && x0 >= lane.x0 {
                    let (ya, yb, ec) = if pl == Level::X || lvl == Level::X {
                        (lane.y_hi, lane.y_lo, p.wave_x)
                    } else {
                        (y_of(pl), y_of(lvl), color)
                    };
                    lane.vline(x0, ya, yb, ec);
                }
            }
            match lvl {
                Level::Hi => {
                    lane.p.rect_filled(Rect::from_min_max(pos2(xa, lane.y_hi), pos2(xb, lane.y_lo)), 0.0, fill);
                    lane.hline(xa, xb, lane.y_hi, color);
                }
                Level::Lo => lane.hline(xa, xb, lane.y_lo, color),
                Level::Z => lane.hline(xa, xb, mid, p.wave_z),
                Level::X => lane.x_block(xa, xb),
            }
            prev = Some(lvl);
        }
        Seg::Dense { x0, x1 } => {
            let xa = lane.clampx(x0);
            let xb = lane.clampx(x1.max(x0 + 1.0));
            lane.p.rect_filled(Rect::from_min_max(pos2(xa, lane.y_hi), pos2(xb, lane.y_lo)), 0.0, color.gamma_multiply(0.45));
            lane.hline(xa, xb, lane.y_hi, color);
            lane.hline(xa, xb, lane.y_lo, color);
            prev = None;
        }
    });
}

#[allow(clippy::too_many_arguments)]
fn draw_bus(lane: &Lane, w: &Wave, sig: &VcdSignal, radix: Radix, color: Color32, font: &FontId, gw: f32) {
    let p = pal();
    let mid = lane.mid();
    segments(lane, &w.times, 3.0, |seg| match seg {
        Seg::Value { x0, x1, k } => {
            let raw: &str = k.map(|k| &*w.values[k]).unwrap_or("x");
            let xa = lane.clampx(x0);
            let xb = lane.clampx(x1);
            if xb <= xa {
                return;
            }
            let all_z = sig.kind != SignalKind::Text && !raw.is_empty() && raw.bytes().all(|b| b == b'z');
            if all_z {
                lane.hline(xa, xb, mid, p.wave_z);
                if x0 >= lane.x0 {
                    lane.vline(x0, lane.y_hi, lane.y_lo, p.wave_z.gamma_multiply(0.6));
                }
                return;
            }
            let has_x = match sig.kind {
                SignalKind::Text => false,
                SignalKind::Real => raw == "x",
                _ => raw.bytes().any(|b| b == b'x' || b == b'z'),
            };
            let c = if has_x { p.wave_x } else { color };
            let seg_w = x1 - x0;
            let bev = (seg_w * 0.5).min(4.0);
            let bl = if x0 >= lane.x0 - 2.0 { bev } else { 0.0 };
            let br = if x1 <= lane.x1 + 2.0 { bev } else { 0.0 };
            let pts = vec![
                pos2(xa, mid),
                pos2(xa + bl, lane.y_hi),
                pos2(xb - br, lane.y_hi),
                pos2(xb, mid),
                pos2(xb - br, lane.y_lo),
                pos2(xa + bl, lane.y_lo),
            ];
            lane.p.add(egui::Shape::convex_polygon(pts, c.gamma_multiply(if has_x { 0.16 } else { 0.14 }), theme::stroke(lane.lw, c)));
            if has_x {
                lane.hatch(xa + bl, xb - br, lane.y_hi + 1.0, lane.y_lo - 1.0, c.gamma_multiply(0.4));
            }
            let la = (xa + bl).max(lane.x0) + 4.0;
            let lb = (xb - br).min(lane.x1) - 4.0;
            if lb - la >= gw {
                let txt = format_value(raw, sig.width, sig.kind, radix);
                let shown = fit_text(&txt, ((lb - la) / gw).floor() as usize);
                if !shown.is_empty() {
                    lane.p.text(pos2((la + lb) * 0.5, mid), Align2::CENTER_CENTER, shown, font.clone(), p.text);
                }
            }
        }
        Seg::Dense { x0, x1 } => {
            let xa = lane.clampx(x0);
            let xb = lane.clampx(x1.max(x0 + 1.0));
            lane.p.rect_filled(Rect::from_min_max(pos2(xa, lane.y_hi), pos2(xb, lane.y_lo)), 0.0, color.gamma_multiply(0.40));
            lane.hline(xa, xb, lane.y_hi, color);
            lane.hline(xa, xb, lane.y_lo, color);
        }
    });
}

fn draw_events(lane: &Lane, w: &Wave, color: Color32) {
    segments(lane, &w.times, 2.0, |seg| match seg {
        Seg::Value { x0, k: Some(_), .. } if x0 >= lane.x0 && x0 <= lane.x1 => {
            lane.vline(x0, lane.y_hi, lane.y_lo, color);
            lane.p.circle_filled(pos2(lane.snap(x0), lane.y_hi), 2.5, color);
        }
        Seg::Dense { x0, x1 } => {
            let xa = lane.clampx(x0);
            let xb = lane.clampx(x1.max(x0 + 1.0));
            lane.p.rect_filled(Rect::from_min_max(pos2(xa, lane.y_hi), pos2(xb, lane.y_lo)), 0.0, color.gamma_multiply(0.45));
        }
        _ => {}
    });
}

struct AnalogCache {
    vals: Vec<f64>,
    min: f64,
    max: f64,
}

impl AnalogCache {
    fn build(w: &Wave, kind: SignalKind, signed: bool) -> Self {
        let vals: Vec<f64> = w.values.iter().map(|v| numeric_value(v, kind, signed)).collect();
        let (mut min, mut max) = (f64::INFINITY, f64::NEG_INFINITY);
        for &v in &vals {
            if v.is_finite() {
                min = min.min(v);
                max = max.max(v);
            }
        }
        if !min.is_finite() {
            min = 0.0;
            max = 1.0;
        }
        if (max - min).abs() < 1e-12 {
            min -= 0.5;
            max += 0.5;
        }
        Self { vals, min, max }
    }
}

fn draw_analog(lane: &Lane, w: &Wave, cache: &AnalogCache, color: Color32) {
    let p = pal();
    let range = cache.max - cache.min;
    let yv = |v: f64| lane.y_lo - (((v - cache.min) / range) as f32) * (lane.y_lo - lane.y_hi);
    let n = w.times.len();
    if n == 0 {
        lane.x_block(lane.clampx(lane.x(0.0)), lane.clampx(lane.x(lane.data_end)));
        return;
    }
    let data_end = lane.data_end.max(w.times[n - 1] as f64);
    let end_view = lane.view_start + lane.span;
    let i0 = w.times.partition_point(|&t| (t as f64) <= lane.view_start).saturating_sub(1);
    let i1 = w.times.partition_point(|&t| (t as f64) <= end_view);
    let width_px = (lane.x1 - lane.x0).max(1.0);
    let st = theme::stroke(lane.lw, color);
    if (i1.saturating_sub(i0) as f32) <= width_px * 2.0 {
        if w.times[0] as f64 > lane.view_start {
            lane.x_block(lane.clampx(lane.x(0.0)), lane.clampx(lane.x(w.times[0] as f64)));
        }
        let mut prev_y: Option<f32> = None;
        for k in i0..n {
            let t0 = w.times[k] as f64;
            if t0 > end_view {
                break;
            }
            let t1 = if k + 1 < n { w.times[k + 1] as f64 } else { data_end };
            let xa = lane.clampx(lane.x(t0));
            let xb = lane.clampx(lane.x(t1));
            let v = cache.vals[k];
            if !v.is_finite() {
                lane.x_block(xa, xb.max(xa + 1.0));
                prev_y = None;
                continue;
            }
            let y = lane.snap(yv(v));
            lane.p.rect_filled(Rect::from_min_max(pos2(xa, y), pos2(xb, lane.y_lo)), 0.0, color.gamma_multiply(0.10));
            if let Some(py) = prev_y {
                lane.p.line_segment([pos2(xa, py), pos2(xa, y)], st);
            }
            lane.p.line_segment([pos2(xa, y), pos2(xb, y)], st);
            prev_y = Some(y);
        }
    } else {
        // Per-pixel min/max envelope.
        let mut px = lane.x0.max(lane.x(0.0)).floor();
        let mut prev: Option<(f32, f32)> = None;
        while px < lane.x1 {
            let ta = lane.t(px);
            let tb = lane.t(px + 1.0);
            if ta > data_end {
                break;
            }
            let a = w.times.partition_point(|&t| (t as f64) <= ta).saturating_sub(1);
            let b = w.times.partition_point(|&t| (t as f64) < tb).max(a + 1).min(n);
            let stride = ((b - a) / 64).max(1);
            let (mut lo, mut hi) = (f64::INFINITY, f64::NEG_INFINITY);
            let mut i = a;
            while i < b {
                let v = cache.vals[i];
                if v.is_finite() {
                    lo = lo.min(v);
                    hi = hi.max(v);
                }
                i += stride;
            }
            if lo.is_finite() {
                let (y_top, y_bot) = (yv(hi), yv(lo));
                let (y_top, y_bot) = match prev {
                    Some((pt, pb)) => (y_top.min(pb), y_bot.max(pt)),
                    None => (y_top, y_bot),
                };
                lane.p.line_segment([pos2(px + 0.5, y_top), pos2(px + 0.5, y_bot.max(y_top + 1.0))], st);
                prev = Some((yv(hi), yv(lo)));
            } else {
                prev = None;
            }
            px += 1.0;
        }
    }
    let f = FontId::monospace(9.5);
    let lc = p.text_faint;
    lane.p.text(pos2(lane.x0 + 4.0, lane.y_hi), Align2::LEFT_TOP, format_real(cache.max), f.clone(), lc);
    lane.p.text(pos2(lane.x0 + 4.0, lane.y_lo), Align2::LEFT_BOTTOM, format_real(cache.min), f, lc);
}

fn snap_time(w: &Wave, t: f64, tol: f64) -> f64 {
    let i = w.times.partition_point(|&x| (x as f64) <= t);
    let mut best = t;
    let mut bd = tol;
    for j in [i.wrapping_sub(1), i] {
        if let Some(&c) = w.times.get(j) {
            let dd = (c as f64 - t).abs();
            if dd <= bd {
                bd = dd;
                best = c as f64;
            }
        }
    }
    best
}

// -------------------------------------------------------------------------------------------
// Viewer
// -------------------------------------------------------------------------------------------

#[derive(Clone, Copy, Default, Debug)]
struct RowStyle {
    radix: Option<Radix>,
    analog: Option<bool>,
    color: Option<u8>,
}

#[derive(Clone, Copy)]
struct Eff {
    radix: Radix,
    analog: bool,
    color: Color32,
}

struct ScopeNode {
    name: String,
    depth: usize,
    signals: Vec<usize>,
}

#[derive(Clone, Copy)]
enum BrowserRow {
    Scope(usize),
    Signal(usize),
}

enum RowAction {
    Select(usize),
    SetRadix(usize, Option<Radix>),
    SetAnalog(usize, bool),
    SetColor(usize, Option<u8>),
    MoveUp(usize),
    MoveDown(usize),
    Move(usize, usize),
    Remove(usize),
}

enum BrowserAction {
    Toggle(usize),
    ToggleScope(usize),
    AddScope(usize),
    RemoveScope(usize),
}

enum UiAction {
    Open,
    SaveLayout,
    SaveLayoutAs,
    LoadLayout,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum Source {
    File,
    /// From the live analyzer. The next one replaces it in the same view.
    Capture,
    CurrentRun,
    PreviousRun,
}

struct Loading {
    source: Source,
    path: PathBuf,
    rx: Receiver<Result<VcdData, String>>,
}

/// Files larger than this are parsed on a background thread.
const BACKGROUND_PARSE_BYTES: u64 = 4 * 1024 * 1024;
const BROWSER_ROW_H: f32 = 22.0;

/// Keep geometry for the entire trace, but only format and paint rows in the viewport.
/// Offsets includes one extra entry for the bottom of the last row.
#[derive(Default)]
struct WaveRows {
    indices: Vec<usize>,
    row_height: f32,
    offsets: Vec<f32>,
    scoped: HashMap<usize, String>,
}

impl WaveRows {
    fn rebuild(&mut self, d: &VcdData, indices: &[usize], rh: f32, styles: &HashMap<usize, RowStyle>) {
        if self.row_height == rh && self.indices == indices && !self.offsets.is_empty() {
            return;
        }
        self.row_height = rh;
        self.indices.clear();
        self.indices.extend_from_slice(indices);
        self.offsets.clear();
        self.offsets.push(0.0);
        self.scoped.clear();
        let mut counts = HashMap::with_capacity(indices.len());
        let mut y = 0.0;
        for &i in indices {
            let s = &d.signals[i];
            *counts.entry(s.short_name.as_str()).or_insert(0usize) += 1;
            let analog = matches!(s.kind, SignalKind::Bus | SignalKind::Real)
                && styles.get(&i).and_then(|st| st.analog).unwrap_or(s.kind == SignalKind::Real);
            y += if analog { (rh * 2.4).round() } else { rh };
            self.offsets.push(y);
        }

        // Use just the immediate scope when it distinguishes the two signals.
        // Several blocks can have an identically named child, e.g. a.dut and b.dut.
        let mut parents = HashMap::new();
        for &i in indices {
            let s = &d.signals[i];
            if counts[s.short_name.as_str()] == 1 {
                continue;
            }
            let parent = s.scope.rsplit('.').next().unwrap_or_default();
            let key = (parent, s.short_name.as_str());
            let label = if let Some(first) = parents.insert(key, i) {
                self.scoped.insert(first, d.signals[first].full_display_name());
                s.full_display_name()
            } else if parent.is_empty() {
                s.display_name()
            } else {
                format!("{parent}.{}", s.display_name())
            };
            self.scoped.insert(i, label);
        }
    }

    fn row_at(&self, y: f32) -> Option<usize> {
        let r = self.offsets.partition_point(|&top| top <= y).checked_sub(1)?;
        (r < self.indices.len()).then_some(r)
    }

    fn viewport(&self, scroll: f32, height: f32) -> std::ops::Range<usize> {
        let start = self.offsets.partition_point(|&y| y <= scroll).saturating_sub(1);
        let end = self.offsets.partition_point(|&y| y < scroll + height);
        start..end.min(self.indices.len())
    }

    fn insertion_point(&self, y: f32) -> usize {
        if y < 0.0 {
            return 0;
        }
        let Some(r) = self.row_at(y) else { return self.indices.len() };
        r + usize::from(y >= (self.offsets[r] + self.offsets[r + 1]) * 0.5)
    }
}

pub struct WaveformViewer {
    pub data: Option<VcdData>,
    /// Signals shown in the wave view, in display order (indices into `VcdData::signals`).
    pub visible_indices: Vec<usize>,
    pub preset_dir: Option<PathBuf>,
    pub default_radix: Radix,
    pub search: String,
    pub show_browser: bool,
    pub view_start: f64,
    pub view_span: f64,
    /// Cursor A (primary) in ticks.
    pub cursor_t1: u64,
    /// Cursor B (reference) in ticks.
    pub cursor_t2: Option<u64>,
    pub row_height: f32,
    /// Latest status message (shown in the view's status bar).
    pub status: String,
    status_error: bool,
    visible_set: HashSet<usize>,
    styles: HashMap<usize, RowStyle>,
    // browser
    lower_names: Vec<String>,
    scope_nodes: Vec<ScopeNode>,
    /// Tree indent level of each signal (its scope depth + 1).
    sig_depth: Vec<usize>,
    collapsed: HashSet<usize>,
    tree_mode: bool,
    browser_rows: Vec<BrowserRow>,
    browser_key: Option<(String, bool, u64)>,
    browser_gen: u64,
    // canvas
    rows: WaveRows,
    scroll_y: f32,
    selected: Option<usize>,
    drag_row: Option<usize>,
    analog_cache: HashMap<(usize, bool), AnalogCache>,
    kb_focus: bool,
    loading: Option<Loading>,
    source: Source,
}

impl Default for WaveformViewer {
    fn default() -> Self {
        Self {
            data: None,
            visible_indices: Vec::new(),
            preset_dir: None,
            default_radix: Radix::Hex,
            search: String::new(),
            show_browser: true,
            view_start: 0.0,
            view_span: 1000.0,
            cursor_t1: 0,
            cursor_t2: None,
            row_height: 26.0,
            status: String::new(),
            status_error: false,
            visible_set: HashSet::new(),
            styles: HashMap::new(),
            lower_names: Vec::new(),
            scope_nodes: Vec::new(),
            sig_depth: Vec::new(),
            collapsed: HashSet::new(),
            tree_mode: true,
            browser_rows: Vec::new(),
            browser_key: None,
            browser_gen: 0,
            rows: WaveRows::default(),
            scroll_y: 0.0,
            selected: None,
            drag_row: None,
            analog_cache: HashMap::new(),
            kb_focus: false,
            loading: None,
            source: Source::File,
        }
    }
}

fn file_label(path: Option<&Path>) -> String {
    path.and_then(|p| p.file_name())
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_else(|| "waveform".into())
}

impl WaveformViewer {
    pub fn set_preset_dir(&mut self, dir: Option<PathBuf>) {
        self.preset_dir = dir;
    }

    /// True while a large VCD is being parsed in the background.
    pub fn is_loading(&self) -> bool {
        self.loading.is_some()
    }

    fn set_status(&mut self, msg: impl Into<String>, error: bool) {
        self.status = msg.into();
        self.status_error = error;
    }

    fn style(&self, i: usize) -> RowStyle {
        self.styles.get(&i).copied().unwrap_or_default()
    }

    fn eff_style(&self, d: &VcdData, i: usize) -> Eff {
        let s = self.style(i);
        let p = pal();
        let kind = d.signals[i].kind;
        let analog_ok = matches!(kind, SignalKind::Bus | SignalKind::Real);
        Eff {
            radix: s.radix.unwrap_or(self.default_radix),
            analog: analog_ok && s.analog.unwrap_or(kind == SignalKind::Real),
            color: s.color.map(custom_color).unwrap_or(match kind {
                SignalKind::Bit => p.wave_bit,
                SignalKind::Bus | SignalKind::Text => p.wave_bus,
                SignalKind::Real => p.cat_clock,
                SignalKind::Event => p.cat_io,
            }),
        }
    }

    fn add_signal(&mut self, i: usize) {
        if self.visible_set.insert(i) {
            self.visible_indices.push(i);
        }
    }

    fn remove_signals(&mut self, set: &HashSet<usize>) {
        self.visible_indices.retain(|i| !set.contains(i));
        for i in set {
            self.visible_set.remove(i);
        }
        if self.selected.is_some_and(|s| set.contains(&s)) {
            self.selected = None;
        }
    }

    fn set_visible(&mut self, v: Vec<usize>) {
        self.visible_set = v.iter().copied().collect();
        self.visible_indices = v;
    }

    pub fn save_preset(&self, path: &Path) -> Result<String, String> {
        let Some(ref d) = self.data else {
            return Err("Open a waveform first.".into());
        };
        let mut preset = WaveformPreset::default();
        for &idx in &self.visible_indices {
            if let Some(sig) = d.signals.get(idx) {
                let s = self.style(idx);
                let e = self.eff_style(d, idx);
                preset.signals.push(SignalPresetEntry {
                    full_name: sig.full_name.clone(),
                    radix: s.radix.unwrap_or(self.default_radix),
                    analog: e.analog,
                    color_idx: s.color.map(|c| c + 1).unwrap_or(0),
                });
            }
        }
        let txt = serde_json::to_string_pretty(&preset).map_err(|e| e.to_string())?;
        fs::write(path, txt).map_err(|e| format!("Could not save the layout: {e}"))?;
        Ok(format!(
            "Saved layout with {} signals to {}",
            preset.signals.len(),
            file_label(Some(path))
        ))
    }

    /// Apply a saved layout. Nothing changes unless at least one preset signal matches.
    pub fn load_preset(&mut self, path: &Path) -> Result<String, String> {
        let Some(ref d) = self.data else {
            return Err("Open a waveform first.".into());
        };
        let txt = fs::read_to_string(path).map_err(|e| format!("Could not read the layout: {e}"))?;
        let preset: WaveformPreset =
            serde_json::from_str(&txt).map_err(|_| "This file is not a waveform layout.".to_string())?;
        let mut by_name: HashMap<String, usize> = HashMap::new();
        for (i, s) in d.signals.iter().enumerate() {
            by_name.entry(s.full_name.clone()).or_insert(i);
            by_name.entry(s.full_display_name()).or_insert(i);
            by_name.entry(format!("{}{}", s.full_name, s.range)).or_insert(i);
        }
        for (i, s) in d.signals.iter().enumerate() {
            by_name.entry(s.short_name.clone()).or_insert(i);
        }
        let mut vis = Vec::new();
        let mut seen = HashSet::new();
        let mut styles = HashMap::new();
        for e in &preset.signals {
            if let Some(&i) = by_name.get(&e.full_name) {
                if seen.insert(i) {
                    vis.push(i);
                }
                styles.insert(
                    i,
                    RowStyle {
                        radix: Some(e.radix),
                        analog: Some(e.analog),
                        color: if e.color_idx == 0 { None } else { Some((e.color_idx - 1) % CUSTOM_COLORS as u8) },
                    },
                );
            }
        }
        if vis.is_empty() {
            return Err("None of the layout's signals exist in this waveform.".into());
        }
        let total = preset.signals.len();
        let n = vis.len();
        self.set_visible(vis);
        self.styles = styles;
        self.rows.offsets.clear();
        self.scroll_y = 0.0;
        Ok(if n == total {
            format!("Applied layout ({n} signals)")
        } else {
            format!("Applied layout ({n} of {total} signals found)")
        })
    }

    /// Open a VCD file. Large files are parsed on a background thread; the current
    /// waveform stays visible until the new one is ready. On error the old data is kept.
    pub fn load_file(&mut self, path: &Path) {
        self.load(path, Source::File);
    }

    /// A new capture of the same probes keeps the zoom, the scroll position and the cursors.
    pub fn load_capture(&mut self, path: &Path) {
        self.load(path, Source::Capture);
    }

    pub fn load_simulation(&mut self, path: &Path) {
        self.load(path, Source::CurrentRun);
    }

    // Keep the signal selection and an inspectable trace if a rerun fails.
    // A slow parse can finish after another run has already started.
    pub fn begin_simulation(&mut self) {
        if self.source == Source::CurrentRun {
            self.source = Source::PreviousRun;
        }
        if let Some(parse) = &mut self.loading {
            if parse.source == Source::CurrentRun {
                parse.source = Source::PreviousRun;
            }
        }
    }

    pub fn trace_label(&self) -> Option<String> {
        let trace = self.data.as_ref()?;
        match self.source {
            Source::File | Source::Capture => Some(format!("Viewing {}", file_label(trace.path.as_deref()))),
            Source::PreviousRun => Some("Viewing previous run".into()),
            Source::CurrentRun => None,
        }
    }

    fn load(&mut self, path: &Path, source: Source) {
        // Ignore the result of any older, still pending parse.
        self.loading = None;
        let size = fs::metadata(path).map(|m| m.len()).unwrap_or(0);
        if size > BACKGROUND_PARSE_BYTES {
            let (tx, rx) = mpsc::channel();
            let p = path.to_path_buf();
            std::thread::spawn(move || {
                let _ = tx.send(parse_vcd_file(&p));
            });
            self.loading = Some(Loading { path: path.to_path_buf(), rx, source });
            self.set_status(format!("Loading {}…", file_label(Some(path))), false);
            return;
        }
        match parse_vcd_file(path) {
            Ok(v) => self.install(v, source),
            Err(e) => self.set_status(format!("Could not open {}: {}", file_label(Some(path)), e), true),
        }
    }

    fn poll_loading(&mut self, ctx: &egui::Context) {
        let res = match self.loading.as_ref() {
            None => return,
            Some(l) => match l.rx.try_recv() {
                Ok(r) => Some(r),
                Err(TryRecvError::Empty) => {
                    ctx.request_repaint_after(Duration::from_millis(80));
                    return;
                }
                Err(TryRecvError::Disconnected) => None,
            },
        };
        let Some(loading) = self.loading.take() else { return };
        match res {
            Some(Ok(v)) => self.install(v, loading.source),
            Some(Err(e)) => self.set_status(format!("Could not open {}: {}", file_label(Some(&loading.path)), e), true),
            None => self.set_status("The waveform could not be loaded.", true),
        }
    }

    fn install(&mut self, vcd: VcdData, source: Source) {
        let view = (source == Source::Capture && self.source == Source::Capture && self.data.is_some())
            .then_some((self.view_start, self.view_span, self.scroll_y, self.cursor_t1, self.cursor_t2));
        let selected = self.selected.and_then(|i| Some(self.data.as_ref()?.signals.get(i)?.full_name.clone()));
        self.source = source;
        // Remember the current view by name so a re-run keeps the user's signal list.
        let prev: Vec<(String, RowStyle)> = match &self.data {
            Some(old) => self
                .visible_indices
                .iter()
                .filter_map(|&i| old.signals.get(i).map(|s| (s.full_name.clone(), self.style(i))))
                .collect(),
            None => Vec::new(),
        };
        let name = file_label(vcd.path.as_deref());
        let n = vcd.signals.len();

        self.lower_names = vcd.signals.iter().map(|s| s.full_display_name().to_lowercase()).collect();
        self.scope_nodes = build_scopes(&vcd);
        self.sig_depth = vec![0; n];
        for node in &self.scope_nodes {
            for &i in &node.signals {
                self.sig_depth[i] = node.depth + 1;
            }
        }
        self.collapsed = self
            .scope_nodes
            .iter()
            .enumerate()
            .filter(|(_, s)| s.depth >= 2)
            .map(|(i, _)| i)
            .collect();
        self.browser_key = None;
        self.browser_gen += 1;
        self.analog_cache.clear();
        self.rows = WaveRows::default();
        self.styles.clear();
        self.selected = None;
        self.drag_row = None;
        self.scroll_y = 0.0;
        self.cursor_t1 = 0;
        self.cursor_t2 = None;

        let mut kept = 0;
        if !prev.is_empty() {
            let by_name: HashMap<&str, usize> =
                vcd.signals.iter().enumerate().map(|(i, s)| (s.full_name.as_str(), i)).collect();
            let mut vis = Vec::with_capacity(prev.len());
            let mut seen = HashSet::with_capacity(prev.len());
            for (nm, st) in &prev {
                if let Some(&i) = by_name.get(nm.as_str()) {
                    if seen.insert(i) {
                        vis.push(i);
                        self.styles.insert(i, *st);
                    }
                }
            }
            kept = vis.len();
            self.set_visible(vis);
        }
        self.data = Some(vcd);
        self.fit_all();
        if let (Some((start, span, scroll, t1, t2)), true, Some(data)) = (view, kept > 0, &self.data) {
            let tmax = Self::extent(data);
            self.selected = data.signals.iter().position(|s| Some(&s.full_name) == selected.as_ref());
            (self.view_start, self.view_span, self.scroll_y) = (start, span, scroll);
            self.cursor_t1 = t1.min(tmax as u64);
            self.cursor_t2 = t2.map(|t| t.min(tmax as u64));
            self.clamp_view(tmax);
        }

        let mut msg = if kept > 0 {
            format!("Reloaded {name}, kept {kept} signals in view")
        } else {
            format!("Loaded {name} ({n} signals)")
        };
        if kept == 0 {
            let mut applied = false;
            if let Some(dir) = self.preset_dir.clone() {
                let auto = dir.join("waveform_preset.json");
                if auto.is_file() {
                    if let Ok(m) = self.load_preset(&auto) {
                        msg = format!("Loaded {name} · {m}");
                        applied = true;
                    }
                }
            }
            if !applied {
                self.auto_pick();
            }
        }
        let left_out = self.data.as_ref().and_then(|d| d.left_out.as_ref());
        if let Some(left_out) = left_out {
            msg += &format!(". {left_out}");
        }
        self.set_status(msg, left_out.is_some());
    }

    fn auto_pick(&mut self) {
        let Some(d) = &self.data else { return };
        // Do not fill the initial view with aliases of the same named signal.
        // All entries remain available in the browser and saved layouts.
        let mut seen = HashSet::new();
        let mut picked: Vec<usize> = d
            .signals
            .iter()
            .enumerate()
            .filter(|(_, s)| {
                s.scope.matches('.').count() <= 1 && !s.short_name.starts_with('_') && !s.short_name.starts_with('$')
            })
            .filter(|(_, s)| seen.insert((s.wave, &s.short_name, s.width, &s.range)))
            .map(|(i, _)| i)
            .take(32)
            .collect();
        if picked.is_empty() {
            picked = (0..d.signals.len().min(32)).collect();
        }
        self.set_visible(picked);
    }

    fn extent(d: &VcdData) -> f64 {
        d.max_time.max(10) as f64
    }

    fn clamp_view(&mut self, tmax: f64) {
        let max_span = tmax * 1.1;
        self.view_span = self.view_span.clamp(2.0, max_span.max(2.0));
        let max_start = (tmax - self.view_span * 0.5).max(0.0);
        self.view_start = self.view_start.clamp(0.0, max_start);
    }

    fn zoom_at(&mut self, factor: f64, anchor_t: f64, tmax: f64) {
        let frac = ((anchor_t - self.view_start) / self.view_span).clamp(0.0, 1.0);
        self.view_span *= factor;
        self.clamp_view(tmax);
        self.view_start = anchor_t - self.view_span * frac;
        self.clamp_view(tmax);
    }

    pub fn fit_all(&mut self) {
        if let Some(ref d) = self.data {
            let tmax = Self::extent(d);
            self.view_start = 0.0;
            self.view_span = tmax * 1.02;
            self.clamp_view(tmax);
        }
    }

    /// Zoom by `factor` (< 1 zooms in) keeping the point at `anchor_frac` of the view fixed.
    pub fn zoom(&mut self, factor: f64, anchor_frac: f64) {
        if let Some(ref d) = self.data {
            let tmax = Self::extent(d);
            let anchor = self.view_start + self.view_span * anchor_frac.clamp(0.0, 1.0);
            self.zoom_at(factor, anchor, tmax);
        }
    }

    fn zoom_keyboard(&mut self, factor: f64) {
        let a = self.cursor_t1 as f64;
        if a >= self.view_start && a <= self.view_start + self.view_span {
            if let Some(ref d) = self.data {
                let tmax = Self::extent(d);
                self.zoom_at(factor, a, tmax);
            }
        } else {
            self.zoom(factor, 0.5);
        }
    }

    /// Move cursor A to the previous/next value change of the selected signal.
    fn jump_edge(&mut self, forward: bool) {
        let (Some(sel), Some(d)) = (self.selected, self.data.as_ref()) else {
            return;
        };
        let w = d.wave_of(sel);
        let t = self.cursor_t1;
        let next = if forward {
            let i = w.times.partition_point(|&x| x <= t);
            w.times.get(i).copied()
        } else {
            let i = w.times.partition_point(|&x| x < t);
            if i > 0 {
                Some(w.times[i - 1])
            } else {
                None
            }
        };
        if let Some(nt) = next {
            self.cursor_t1 = nt;
            let tf = nt as f64;
            if tf < self.view_start || tf > self.view_start + self.view_span {
                let tmax = Self::extent(d);
                self.view_start = tf - self.view_span * 0.5;
                self.clamp_view(tmax);
            }
        }
    }

    // ---------------------------------------------------------------------------------------
    // UI
    // ---------------------------------------------------------------------------------------

    /// Draw the whole waveform view. Fills the available rect of `ui` (do not put it inside
    /// a ScrollArea).
    pub fn ui(&mut self, ui: &mut Ui) {
        let p = pal();
        self.poll_loading(ui.ctx());
        let mut actions: Vec<UiAction> = Vec::new();

        egui::TopBottomPanel::top("wave_toolbar")
            .frame(egui::Frame::none().fill(if p.dark { p.input } else { p.panel }).inner_margin(Margin::symmetric(8.0, 4.0)))
            .show_inside(ui, |ui| self.toolbar(ui, &mut actions));
        egui::TopBottomPanel::bottom("wave_status")
            .frame(egui::Frame::none().fill(p.panel).inner_margin(Margin::symmetric(10.0, 3.0)))
            .show_inside(ui, |ui| self.status_bar(ui));

        if let Some(d) = self.data.take() {
            if self.show_browser {
                let browser = egui::SidePanel::left("wave_browser")
                    .resizable(true)
                    .default_width(260.0)
                    .width_range(180.0..=(ui.available_width() * 0.5).max(200.0))
                    .frame(egui::Frame::none().fill(if p.dark { p.panel } else { p.chrome }).stroke(theme::stroke(1.0, p.divider)).inner_margin(Margin::symmetric(8.0, 6.0)))
                    .show_inside(ui, |ui| self.browser(ui, &d));
                theme::resize_grip(&browser.response, egui::panel::Side::Left, "wave_browser");
            }
            egui::CentralPanel::default()
                .frame(egui::Frame::none().fill(p.bg))
                .show_inside(ui, |ui| self.canvas(ui, &d));
            self.data = Some(d);
        } else {
            egui::CentralPanel::default()
                .frame(egui::Frame::none().fill(p.bg).inner_margin(Margin::same(16.0)))
                .show_inside(ui, |ui| {
                    if self.loading.is_some() {
                        ui.vertical_centered(|ui| {
                            ui.add_space((ui.available_height() * 0.3).max(24.0));
                            theme::spinner(ui, 22.0);
                            ui.add_space(8.0);
                            ui.label(theme::muted(self.status.clone()));
                        });
                    } else if theme::empty_state(
                        ui,
                        icon::WAVE_SQUARE,
                        "No waveform loaded",
                        "Run a simulation to capture waveforms, or open an existing VCD file.",
                        Some((icon::FOLDER_OPEN, "Open VCD or FFS capture")),
                    ) {
                        actions.push(UiAction::Open);
                    }
                });
        }

        for a in actions {
            self.run_action(a);
        }
    }

    fn run_action(&mut self, a: UiAction) {
        match a {
            UiAction::Open => {
                let mut dlg = rfd::FileDialog::new().add_filter("VCD waveform or LogicRook capture", &["vcd","ffs"]);
                if let Some(ref dir) = self.preset_dir {
                    dlg = dlg.set_directory(dir);
                }
                if let Some(p) = dlg.pick_file() {
                    self.load_file(&p);
                }
            }
            UiAction::SaveLayout | UiAction::SaveLayoutAs => {
                let target = match (&a, &self.preset_dir) {
                    (UiAction::SaveLayout, Some(dir)) => Some(dir.join("waveform_preset.json")),
                    _ => rfd::FileDialog::new()
                        .set_file_name("waveform_preset.json")
                        .add_filter("Waveform layout", &["json"])
                        .save_file(),
                };
                if let Some(p) = target {
                    match self.save_preset(&p) {
                        Ok(m) => self.set_status(m, false),
                        Err(m) => self.set_status(m, true),
                    }
                }
            }
            UiAction::LoadLayout => {
                let mut dlg = rfd::FileDialog::new().add_filter("Waveform layout", &["json"]);
                if let Some(ref dir) = self.preset_dir {
                    dlg = dlg.set_directory(dir);
                }
                if let Some(p) = dlg.pick_file() {
                    match self.load_preset(&p) {
                        Ok(m) => self.set_status(m, false),
                        Err(m) => self.set_status(m, true),
                    }
                }
            }
        }
    }

    fn toolbar(&mut self, ui: &mut Ui, actions: &mut Vec<UiAction>) {
        let p = pal();
        ui.horizontal(|ui| {
            let compact = ui.available_width() < 880.0;
            ui.spacing_mut().item_spacing.x = 2.0;
            if compact { ui.spacing_mut().button_padding.x = 5.0; }
            theme::icon_toggle(ui, &mut self.show_browser, icon::SIDEBAR, "Show signal browser");
            if theme::icon_button(ui, icon::FOLDER_OPEN, "Open VCD or FFS capture").clicked() {
                actions.push(UiAction::Open);
            }
            let has = self.data.is_some();
            ui.add_space(4.0);
            ui.separator();
            ui.add_space(4.0);
            ui.add_enabled_ui(has, |ui| {
                ui.spacing_mut().item_spacing.x = 2.0;
                if theme::icon_button(ui, icon::MAGNIFYING_GLASS_PLUS, "Zoom in (+)").clicked() {
                    self.zoom_keyboard(0.5);
                }
                if theme::icon_button(ui, icon::MAGNIFYING_GLASS_MINUS, "Zoom out (−)").clicked() {
                    self.zoom_keyboard(2.0);
                }
                if theme::icon_button(ui, icon::CORNERS_OUT, "Fit to window (F)").clicked() {
                    self.fit_all();
                }
                ui.add_space(4.0);
                ui.separator();
                ui.add_space(4.0);
                let sel = self.selected.is_some();
                ui.add_enabled_ui(sel, |ui| {
                    ui.spacing_mut().item_spacing.x = 2.0;
                    if theme::icon_button(ui, icon::ARROW_LINE_LEFT, "Previous change of selected signal (Ctrl+←)")
                        .clicked()
                    {
                        self.jump_edge(false);
                    }
                    if theme::icon_button(ui, icon::ARROW_LINE_RIGHT, "Next change of selected signal (Ctrl+→)")
                        .clicked()
                    {
                        self.jump_edge(true);
                    }
                });
                ui.add_space(4.0);
                ui.separator();
                ui.add_space(6.0);
                if compact {
                    egui::ComboBox::from_id_salt("wave_radix")
                        .width(84.0)
                        .selected_text(self.default_radix.label())
                        .show_ui(ui, |ui| {
                            for radix in Radix::ALL {
                                ui.selectable_value(&mut self.default_radix, radix, radix.label());
                            }
                        }).response.on_hover_text("Default signal format");
                } else {
                    let options = Radix::ALL.map(|r| (r, r.label()));
                    theme::segmented(ui, &mut self.default_radix, &options);
                }
                ui.add_space(6.0);
                let label = if compact { icon::BOOKMARK_SIMPLE.to_owned() } else { format!("{}  Layout", icon::BOOKMARK_SIMPLE) };
                ui.menu_button(RichText::new(label).color(p.text_muted), |ui| {
                    let save_hint = if self.preset_dir.is_some() {
                        "Save signal list, radix and colours with the project"
                    } else {
                        "Save signal list, radix and colours"
                    };
                    if ui.button(format!("{}  Save layout", icon::FLOPPY_DISK)).on_hover_text(save_hint).clicked() {
                        actions.push(UiAction::SaveLayout);
                        ui.close_menu();
                    }
                    if ui.button(format!("{}  Save layout as…", icon::DOWNLOAD_SIMPLE)).clicked() {
                        actions.push(UiAction::SaveLayoutAs);
                        ui.close_menu();
                    }
                    if ui.button(format!("{}  Load layout…", icon::UPLOAD_SIMPLE)).clicked() {
                        actions.push(UiAction::LoadLayout);
                        ui.close_menu();
                    }
                }).response.on_hover_text("Save or load waveform layout");
            });

            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                ui.spacing_mut().item_spacing.x = 10.0;
                let Some(d) = self.data.as_ref() else { return };
                let ts = d.timescale_ps;
                let mono = FontId::monospace(12.0);
                let mut clear_b = false;
                let a = format!("A {}", format_time(self.cursor_t1, ts));
                if let Some(b) = self.cursor_t2 {
                    if theme::icon_button(ui, icon::X, "Clear cursor B (Esc)").clicked() {
                        clear_b = true;
                    }
                    let dt_ps = self.cursor_t1.abs_diff(b) as f64 * ts;
                    let delta = format!("Δ {}", format_ps(dt_ps));
                    let second = format!("B {}", format_time(b, ts));
                    let freq = if dt_ps > 0.0 { format_freq(1e12 / dt_ps) } else { String::new() };
                    let full = format!("{a}    {second}    {delta}    {freq}");
                    let needed = ui.fonts(|fonts| fonts.layout_no_wrap(full.clone(), mono.clone(), p.text).size().x);
                    if ui.available_width() >= needed {
                        if !freq.is_empty() {
                            ui.label(RichText::new(freq).font(mono.clone()).color(p.text_muted)).on_hover_text("1 / Δt");
                        }
                        ui.label(RichText::new(delta).font(mono.clone()).color(p.text));
                        ui.label(RichText::new(second).font(mono.clone()).color(p.cursor_b));
                        ui.label(RichText::new(a).font(mono).color(p.cursor_a));
                    } else {
                        ui.add(egui::Label::new(RichText::new(delta).font(mono).color(p.text)).truncate()).on_hover_text(full);
                    }
                } else {
                    let hint = "Right-click or Shift+click to place cursor B. Drag to pan and Ctrl+wheel to zoom.";
                    if ui.available_width() >= 300.0 {
                        ui.label(theme::faint("Right-click to place cursor B")).on_hover_text(hint);
                    }
                    ui.label(RichText::new(a).font(mono).color(p.cursor_a)).on_hover_text(hint);
                }
                if clear_b {
                    self.cursor_t2 = None;
                }
            });
        });
    }

    fn status_bar(&mut self, ui: &mut Ui) {
        let p = pal();
        ui.horizontal(|ui| {
            ui.spacing_mut().item_spacing.x = 6.0;
            if self.loading.is_some() {
                theme::spinner(ui, 12.0);
            }
            if let Some(d) = &self.data {
                let filename = file_label(d.path.as_deref());
                let max = (ui.available_width() * 0.25).min(320.0);
                ui.scope(|ui| {
                    ui.set_max_width(max);
                    ui.add(egui::Label::new(RichText::new(&filename).size(12.0).color(p.text)).truncate())
                        .on_hover_text(filename);
                });
                let sep = || theme::faint("·").size(12.0);
                ui.label(sep());
                ui.label(theme::muted(format!("{} signals", d.signals.len())).size(12.0));
                ui.label(sep());
                ui.label(theme::muted(format!("0 – {}", format_time(d.max_time, d.timescale_ps))).size(12.0));
                ui.label(sep());
                ui.label(theme::muted(format!("timescale {}", d.timescale)).size(12.0));
            }
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                if self.status.is_empty() {
                    return;
                }
                let text = if self.status_error {
                    RichText::new(format!("{}  {}", icon::WARNING_CIRCLE, self.status)).size(12.0).color(p.danger)
                } else {
                    theme::faint(&self.status).size(12.0)
                };
                ui.add(egui::Label::new(text).truncate()).on_hover_text(&self.status);
            });
        });
    }

    // ---------------------------------------------------------------------------------------
    // Signal browser
    // ---------------------------------------------------------------------------------------

    fn rebuild_browser_rows(&mut self, d: &VcdData) {
        let q = self.search.trim().to_lowercase();
        let key = (q.clone(), self.tree_mode, self.browser_gen);
        if self.browser_key.as_ref() == Some(&key) {
            return;
        }
        let mut rows = Vec::new();
        if !q.is_empty() {
            let terms: Vec<&str> = q.split_whitespace().collect();
            for (i, ln) in self.lower_names.iter().enumerate() {
                if terms.iter().all(|t| ln.contains(t)) {
                    rows.push(BrowserRow::Signal(i));
                }
            }
        } else if self.tree_mode {
            let mut hide_below: Option<usize> = None;
            for (si, s) in self.scope_nodes.iter().enumerate() {
                if let Some(dp) = hide_below {
                    if s.depth > dp {
                        continue;
                    }
                    hide_below = None;
                }
                rows.push(BrowserRow::Scope(si));
                if self.collapsed.contains(&si) {
                    hide_below = Some(s.depth);
                } else {
                    rows.extend(s.signals.iter().map(|&i| BrowserRow::Signal(i)));
                }
            }
        } else {
            rows.extend((0..d.signals.len()).map(BrowserRow::Signal));
        }
        self.browser_rows = rows;
        self.browser_key = Some(key);
    }

    fn browser(&mut self, ui: &mut Ui, d: &VcdData) {
        let p = pal();
        let w = ui.available_width();
        theme::search_field(ui, &mut self.search, "Filter signals", (w - 44.0).max(60.0));
        ui.add_space(2.0);
        self.rebuild_browser_rows(d);
        let filtering = !self.search.trim().is_empty();
        // Filtered browser rows contain only matches, never scope headers.
        ui.horizontal(|ui| {
            ui.spacing_mut().item_spacing.x = 2.0;
            let mut tree = self.tree_mode;
            if theme::icon_toggle(ui, &mut tree, icon::TREE_STRUCTURE, "Group by scope").changed() {
                self.tree_mode = tree;
            }
            let add_tip = if filtering { "Add all matching signals to the view" } else { "Add all listed signals to the view" };
            if theme::icon_button(ui, icon::PLUS, add_tip).clicked() {
                let list: Vec<usize> = self
                    .browser_rows
                    .iter()
                    .filter_map(|r| if let BrowserRow::Signal(i) = r { Some(*i) } else { None })
                    .collect();
                for i in list {
                    self.add_signal(i);
                }
            }
            if theme::icon_button(ui, icon::BROOM, "Remove all signals from the view").clicked() {
                self.set_visible(Vec::new());
                self.selected = None;
            }
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                let txt = if filtering {
                    format!("{} of {}", self.browser_rows.len(), d.signals.len())
                } else {
                    format!("{} in view", self.visible_indices.len())
                };
                ui.label(theme::faint(txt).size(11.5));
            });
        });
        ui.add_space(2.0);
        theme::hline(ui);

        if self.browser_rows.is_empty() {
            ui.add_space(16.0);
            ui.vertical_centered(|ui| {
                ui.label(theme::muted(if filtering { "No signals match the filter." } else { "This dump has no signals." }));
            });
            return;
        }

        let mut acts: Vec<BrowserAction> = Vec::new();
        ui.spacing_mut().item_spacing.y = 0.0;
        let n = self.browser_rows.len();
        egui::ScrollArea::vertical()
            .id_salt("wave_browser_rows")
            .auto_shrink([false, false])
            .show_rows(ui, BROWSER_ROW_H, n, |ui, range| {
                let mono = FontId::monospace(12.0);
                let prop = FontId::proportional(12.5);
                let iconf = FontId::proportional(14.0);
                for r in range {
                    let row = self.browser_rows[r];
                    let (rect, resp) = ui.allocate_exact_size(vec2(ui.available_width(), BROWSER_ROW_H), Sense::click());
                    let painter = ui.painter_at(rect);
                    if resp.hovered() {
                        painter.rect_filled(rect, 4.0, p.surface_alt);
                    }
                    let cy = rect.center().y;
                    match row {
                        BrowserRow::Scope(si) => {
                            let s = &self.scope_nodes[si];
                            let x = rect.left() + 4.0 + s.depth as f32 * 12.0;
                            let open = !self.collapsed.contains(&si);
                            painter.text(
                                pos2(x, cy),
                                Align2::LEFT_CENTER,
                                if open { icon::CARET_DOWN } else { icon::CARET_RIGHT },
                                iconf.clone(),
                                p.text_faint,
                            );
                            painter.text(pos2(x + 16.0, cy), Align2::LEFT_CENTER, icon::FOLDER_SIMPLE, iconf.clone(), p.text_muted);
                            let g = painter.layout_no_wrap(s.name.clone(), theme::medium(12.5), p.text);
                            let gw = g.size().x;
                            painter.galley(pos2(x + 36.0, cy - g.size().y * 0.5), g, p.text);
                            if !s.signals.is_empty() {
                                painter.text(
                                    pos2(x + 42.0 + gw, cy),
                                    Align2::LEFT_CENTER,
                                    s.signals.len().to_string(),
                                    FontId::proportional(11.0),
                                    p.text_faint,
                                );
                            }
                            if resp.clicked() {
                                acts.push(BrowserAction::ToggleScope(si));
                            }
                            resp.context_menu(|ui| {
                                if ui.button(format!("{}  Add signals in this scope", icon::PLUS)).clicked() {
                                    acts.push(BrowserAction::AddScope(si));
                                    ui.close_menu();
                                }
                                if ui.button(format!("{}  Remove them from the view", icon::MINUS)).clicked() {
                                    acts.push(BrowserAction::RemoveScope(si));
                                    ui.close_menu();
                                }
                            });
                        }
                        BrowserRow::Signal(i) => {
                            let s = &d.signals[i];
                            let depth = if !filtering && self.tree_mode {
                                self.sig_depth.get(i).copied().unwrap_or(0)
                            } else {
                                0
                            };
                            let x = rect.left() + 4.0 + depth as f32 * 12.0 + if depth > 0 { 4.0 } else { 0.0 };
                            let on = self.visible_set.contains(&i);
                            painter.text(
                                pos2(x, cy),
                                Align2::LEFT_CENTER,
                                if on { icon::CHECK_SQUARE } else { icon::SQUARE },
                                iconf.clone(),
                                if on { p.accent } else { p.text_faint },
                            );
                            let tag = match s.kind {
                                SignalKind::Real => "real".to_string(),
                                SignalKind::Event => "event".to_string(),
                                SignalKind::Text => "string".to_string(),
                                SignalKind::Bus => s.width.to_string(),
                                SignalKind::Bit => String::new(),
                            };
                            let tag_w = if tag.is_empty() { 0.0 } else { 28.0 };
                            let text_clip = Rect::from_min_max(pos2(x + 18.0, rect.top()), pos2(rect.right() - tag_w - 4.0, rect.bottom()));
                            let tp = painter.with_clip_rect(text_clip);
                            if filtering || !self.tree_mode {
                                let scope_txt = if s.scope.is_empty() { String::new() } else { format!("{}.", s.scope) };
                                let g = tp.layout_no_wrap(scope_txt, prop.clone(), p.text_faint);
                                let sw = g.size().x;
                                tp.galley(pos2(x + 20.0, cy - g.size().y * 0.5), g, p.text_faint);
                                tp.text(pos2(x + 20.0 + sw, cy), Align2::LEFT_CENTER, s.display_name(), mono.clone(), p.text);
                            } else {
                                tp.text(pos2(x + 20.0, cy), Align2::LEFT_CENTER, s.display_name(), mono.clone(), p.text);
                            }
                            if !tag.is_empty() {
                                painter.text(pos2(rect.right() - 6.0, cy), Align2::RIGHT_CENTER, tag, FontId::proportional(11.0), p.text_faint);
                            }
                            if resp.clicked() {
                                acts.push(BrowserAction::Toggle(i));
                            }
                            resp.on_hover_text(s.full_display_name());
                        }
                    }
                }
            });

        for a in acts {
            match a {
                BrowserAction::Toggle(i) => {
                    if self.visible_set.contains(&i) {
                        self.remove_signals(&HashSet::from([i]));
                    } else {
                        self.add_signal(i);
                    }
                }
                BrowserAction::ToggleScope(si) => {
                    if !self.collapsed.remove(&si) {
                        self.collapsed.insert(si);
                    }
                    self.browser_gen += 1;
                }
                BrowserAction::AddScope(si) => {
                    let list = self.scope_nodes[si].signals.clone();
                    for i in list {
                        self.add_signal(i);
                    }
                }
                BrowserAction::RemoveScope(si) => {
                    let set: HashSet<usize> = self.scope_nodes[si].signals.iter().copied().collect();
                    self.remove_signals(&set);
                }
            }
        }
    }

    // ---------------------------------------------------------------------------------------
    // Wave canvas
    // ---------------------------------------------------------------------------------------

    fn row_menu(&self, ui: &mut Ui, d: &VcdData, si: usize, row: usize, acts: &mut Vec<RowAction>) {
        let s = &d.signals[si];
        let st = self.style(si);
        let eff = self.eff_style(d, si);
        ui.set_min_width(190.0);
        ui.label(theme::faint(s.full_display_name()).size(11.5));
        ui.separator();
        if s.kind == SignalKind::Bus {
            theme::section_label(ui, "Radix");
            for r in Radix::ALL {
                if ui.radio(st.radix == Some(r), r.label()).clicked() {
                    acts.push(RowAction::SetRadix(si, Some(r)));
                    ui.close_menu();
                }
            }
            if ui.radio(st.radix.is_none(), format!("Default ({})", self.default_radix.label())).clicked() {
                acts.push(RowAction::SetRadix(si, None));
                ui.close_menu();
            }
            ui.separator();
        }
        if matches!(s.kind, SignalKind::Bus | SignalKind::Real) {
            let mut a = eff.analog;
            if ui.checkbox(&mut a, "Analog plot").changed() {
                acts.push(RowAction::SetAnalog(si, a));
                ui.close_menu();
            }
            ui.separator();
        }
        theme::section_label(ui, "Colour");
        ui.horizontal(|ui| {
            ui.spacing_mut().item_spacing.x = 4.0;
            for c in 0..CUSTOM_COLORS as u8 {
                let (rect, resp) = ui.allocate_exact_size(vec2(18.0, 18.0), Sense::click());
                ui.painter().rect_filled(rect.shrink(2.0), 4.0, custom_color(c));
                if st.color == Some(c) {
                    ui.painter().rect_stroke(rect, 5.0, theme::stroke(1.5, pal().text));
                }
                if resp.clicked() {
                    acts.push(RowAction::SetColor(si, Some(c)));
                    ui.close_menu();
                }
            }
            if theme::icon_button(ui, icon::ARROW_COUNTER_CLOCKWISE, "Default colour").clicked() {
                acts.push(RowAction::SetColor(si, None));
                ui.close_menu();
            }
        });
        ui.separator();
        if ui.add_enabled(row > 0, egui::Button::new(format!("{}  Move up", icon::ARROW_UP))).clicked() {
            acts.push(RowAction::MoveUp(row));
            ui.close_menu();
        }
        if ui
            .add_enabled(row + 1 < self.visible_indices.len(), egui::Button::new(format!("{}  Move down", icon::ARROW_DOWN)))
            .clicked()
        {
            acts.push(RowAction::MoveDown(row));
            ui.close_menu();
        }
        if ui.button(format!("{}  Remove from view", icon::TRASH)).clicked() {
            acts.push(RowAction::Remove(si));
            ui.close_menu();
        }
    }

    fn canvas(&mut self, ui: &mut Ui, d: &VcdData) {
        let p = pal();
        let full = ui.available_rect_before_wrap();
        ui.allocate_rect(full, Sense::hover());
        if full.width() < 240.0 || full.height() < 90.0 {
            return;
        }
        let painter = ui.painter_at(full);
        let ppp = ui.ctx().pixels_per_point();
        let phys = (1.5 * ppp).round().max(1.0);
        let lw = phys / ppp;
        let odd = (phys as i32) % 2 == 1;

        const RULER_H: f32 = 30.0;
        const OVERVIEW_H: f32 = 14.0;
        const SB_W: f32 = 10.0;
        let name_w = (full.width() * 0.17).clamp(120.0, 260.0);
        let val_w = (full.width() * 0.11).clamp(80.0, 170.0);
        let x_names = full.left();
        let x_vals = x_names + name_w;
        let wave_x0 = x_vals + val_w;
        let wave_x1 = full.right() - SB_W;
        let body_top = full.top() + RULER_H;
        let body_bot = full.bottom() - OVERVIEW_H;
        let wave_rect = Rect::from_min_max(pos2(wave_x0, body_top), pos2(wave_x1, body_bot));
        let ruler_rect = Rect::from_min_max(pos2(wave_x0, full.top()), pos2(wave_x1, body_top));
        let rows_rect = Rect::from_min_max(pos2(x_names, body_top), pos2(wave_x1, body_bot));
        let label_rect = Rect::from_min_max(pos2(x_names, body_top), pos2(wave_x0, body_bot));
        let sb_rect = Rect::from_min_max(pos2(wave_x1, body_top), pos2(full.right(), body_bot));
        let ov_rect = Rect::from_min_max(pos2(wave_x0, body_bot), pos2(wave_x1, full.bottom()));
        let wave_w = wave_rect.width().max(1.0);
        let tmax = Self::extent(d);
        self.clamp_view(tmax);

        // ---- row layout
        let rh = self.row_height;
        self.rows.rebuild(d, &self.visible_indices, rh, &self.styles);
        let total_h = self.rows.offsets[self.visible_indices.len()];
        let mut acts: Vec<RowAction> = Vec::new();
        let view_h = rows_rect.height();
        let max_scroll = (total_h - view_h).max(0.0);

        // ---- wheel & focus
        let hover = ui.input(|i| i.pointer.hover_pos());
        let over = ui.rect_contains_pointer(full);
        if ui.input(|i| i.pointer.any_pressed()) {
            self.kb_focus = over;
        }
        if over {
            let (sd, zd) = ui.input(|i| (i.smooth_scroll_delta, i.zoom_delta()));
            if (zd - 1.0).abs() > 1e-4 {
                let anchor = hover
                    .filter(|h| h.x >= wave_x0 && h.x <= wave_x1)
                    .map(|h| self.view_start + f64::from((h.x - wave_x0) / wave_w) * self.view_span)
                    .unwrap_or(self.view_start + self.view_span * 0.5);
                self.zoom_at(1.0 / f64::from(zd), anchor, tmax);
            }
            if sd.y != 0.0 {
                self.scroll_y -= sd.y;
            }
            if sd.x != 0.0 {
                self.view_start -= f64::from(sd.x / wave_w) * self.view_span;
                self.clamp_view(tmax);
            }
        }
        self.scroll_y = self.scroll_y.clamp(0.0, max_scroll);

        // ---- interactions
        let wave_resp = ui.interact(wave_rect, ui.id().with("wv_area"), Sense::click_and_drag());
        let ruler_resp = ui.interact(ruler_rect, ui.id().with("wv_ruler"), Sense::click_and_drag());
        let ov_resp = ui.interact(ov_rect, ui.id().with("wv_overview"), Sense::click_and_drag());
        let sb_resp = ui.interact(sb_rect, ui.id().with("wv_scrollbar"), Sense::click_and_drag());

        if wave_resp.dragged_by(PointerButton::Primary) || wave_resp.dragged_by(PointerButton::Middle) {
            self.view_start -= f64::from(wave_resp.drag_delta().x / wave_w) * self.view_span;
            self.clamp_view(tmax);
            ui.ctx().set_cursor_icon(egui::CursorIcon::Grabbing);
        }
        if sb_resp.dragged() && view_h > 0.0 {
            self.scroll_y = (self.scroll_y + sb_resp.drag_delta().y * total_h / view_h).clamp(0.0, max_scroll);
        } else if sb_resp.clicked() {
            if let Some(pp) = sb_resp.interact_pointer_pos() {
                let f = (pp.y - body_top) / view_h;
                self.scroll_y = (f * total_h - view_h * 0.5).clamp(0.0, max_scroll);
            }
        }
        if ov_resp.clicked() || ov_resp.dragged() {
            if let Some(pp) = ov_resp.interact_pointer_pos() {
                let t = f64::from((pp.x - ov_rect.left()) / ov_rect.width().max(1.0)) * tmax;
                self.view_start = t - self.view_span * 0.5;
                self.clamp_view(tmax);
            }
        }

        let scroll = self.scroll_y;
        let row_at = |y: f32| -> Option<usize> {
            if y < body_top || y > body_bot {
                return None;
            }
            self.rows.row_at(y - body_top + scroll)
        };
        let x_to_t = |x: f32, vs: f64, sp: f64| vs + f64::from((x - wave_x0) / wave_w) * sp;

        let shift = ui.input(|i| i.modifiers.shift);
        if wave_resp.clicked() || wave_resp.secondary_clicked() {
            if let Some(pp) = wave_resp.interact_pointer_pos() {
                let mut t = x_to_t(pp.x, self.view_start, self.view_span);
                let tol = self.view_span / f64::from(wave_w) * 6.0;
                if let Some(r) = row_at(pp.y) {
                    t = snap_time(d.wave_of(self.visible_indices[r]), t, tol);
                    self.selected = Some(self.visible_indices[r]);
                }
                let tt = t.round().clamp(0.0, tmax) as u64;
                if wave_resp.secondary_clicked() || shift {
                    self.cursor_t2 = Some(tt);
                } else {
                    self.cursor_t1 = tt;
                }
            }
        }
        if ruler_resp.clicked() || ruler_resp.dragged_by(PointerButton::Primary) || ruler_resp.secondary_clicked() {
            if let Some(pp) = ruler_resp.interact_pointer_pos() {
                let tt = x_to_t(pp.x, self.view_start, self.view_span).round().clamp(0.0, tmax) as u64;
                if ruler_resp.secondary_clicked() || shift {
                    self.cursor_t2 = Some(tt);
                } else {
                    self.cursor_t1 = tt;
                }
            }
        }

        // ---- keyboard
        if (self.kb_focus || over) && !ui.ctx().wants_keyboard_input() {
            let (k_f, k_in, k_out, k_l, k_r, k_u, k_dn, k_del, k_esc, ctrl) = ui.input(|i| {
                (
                    i.key_pressed(Key::F),
                    i.key_pressed(Key::Plus) || i.key_pressed(Key::Equals),
                    i.key_pressed(Key::Minus),
                    i.key_pressed(Key::ArrowLeft),
                    i.key_pressed(Key::ArrowRight),
                    i.key_pressed(Key::ArrowUp),
                    i.key_pressed(Key::ArrowDown),
                    i.key_pressed(Key::Delete),
                    i.key_pressed(Key::Escape),
                    i.modifiers.command || i.modifiers.ctrl,
                )
            });
            if !ctrl {
                if k_f {
                    self.view_start = 0.0;
                    self.view_span = tmax * 1.02;
                    self.clamp_view(tmax);
                }
                if k_in {
                    let a = self.cursor_t1 as f64;
                    let anchor = if a >= self.view_start && a <= self.view_start + self.view_span {
                        a
                    } else {
                        self.view_start + self.view_span * 0.5
                    };
                    self.zoom_at(0.5, anchor, tmax);
                }
                if k_out {
                    let anchor = self.view_start + self.view_span * 0.5;
                    self.zoom_at(2.0, anchor, tmax);
                }
                if k_l {
                    self.view_start -= self.view_span * 0.1;
                    self.clamp_view(tmax);
                }
                if k_r {
                    self.view_start += self.view_span * 0.1;
                    self.clamp_view(tmax);
                }
            } else {
                // Ctrl+arrows: jump between value changes (needs self.data, which is taken here)
                if (k_l || k_r) && self.selected.is_some() {
                    let sel = self.selected.unwrap_or(0);
                    let w = d.wave_of(sel);
                    let t = self.cursor_t1;
                    let next = if k_r {
                        w.times.get(w.times.partition_point(|&x| x <= t)).copied()
                    } else {
                        let i = w.times.partition_point(|&x| x < t);
                        (i > 0).then(|| w.times[i - 1])
                    };
                    if let Some(nt) = next {
                        self.cursor_t1 = nt;
                        let tf = nt as f64;
                        if tf < self.view_start || tf > self.view_start + self.view_span {
                            self.view_start = tf - self.view_span * 0.5;
                            self.clamp_view(tmax);
                        }
                    }
                }
            }
            if (k_u || k_dn) && !self.visible_indices.is_empty() {
                let cur = self.selected.and_then(|s| self.visible_indices.iter().position(|&v| v == s));
                let nr = match (cur, k_dn) {
                    (None, _) => 0,
                    (Some(r), true) => (r + 1).min(self.visible_indices.len() - 1),
                    (Some(r), false) => r.saturating_sub(1),
                };
                self.selected = Some(self.visible_indices[nr]);
                // keep it in view
                let top = self.rows.offsets[nr];
                let bottom = self.rows.offsets[nr + 1];
                if top < self.scroll_y {
                    self.scroll_y = top;
                } else if bottom > self.scroll_y + view_h {
                    self.scroll_y = (bottom - view_h).clamp(0.0, max_scroll);
                }
            }
            if k_del {
                if let Some(s) = self.selected {
                    acts.push(RowAction::Remove(s));
                }
            }
            if k_esc {
                self.cursor_t2 = None;
            }
        }

        let vs = self.view_start;
        let sp = self.view_span;
        let t_to_x = |t: f64| wave_x0 + ((t - vs) / sp) as f32 * wave_w;

        // ---- backgrounds
        let labels_bg = if p.dark { p.chrome } else { p.rail };
        painter.rect_filled(Rect::from_min_max(full.min, pos2(wave_x0, full.bottom())), 0.0, labels_bg);
        painter.rect_filled(Rect::from_min_max(pos2(wave_x0, full.top()), pos2(full.right(), full.bottom())), 0.0, p.code_bg);
        painter.rect_filled(Rect::from_min_max(full.min, pos2(full.right(), body_top)), 0.0, p.panel);
        painter.rect_filled(Rect::from_min_max(pos2(x_names, body_bot), full.max), 0.0, p.panel);
        let hdr = theme::semibold(10.5);
        let ry = full.top() + RULER_H * 0.5;
        painter.text(pos2(x_names + 10.0, ry), Align2::LEFT_CENTER, "SIGNAL", hdr.clone(), p.text_faint);
        painter.text(pos2(x_vals + 8.0, ry), Align2::LEFT_CENTER, "VALUE AT A", hdr, p.text_faint);

        // ---- ruler ticks and grid
        let ts = d.timescale_ps.max(1e-6);
        let span_ps = sp * ts;
        let step_ps = nice_step(span_ps / f64::from((wave_w / 110.0).max(2.0))).max(nice_step(ts));
        let (udiv, uname) = unit_for(step_ps);
        let tick_font = FontId::monospace(10.5);
        let grid = theme::stroke(1.0, p.border.gamma_multiply(0.55));
        let rp = painter.with_clip_rect(ruler_rect);
        let wp = painter.with_clip_rect(wave_rect);
        let minor = step_ps / 5.0;
        let mut tk = (vs * ts / minor).floor() * minor;
        let end_ps = (vs + sp) * ts;
        let mut guard = 0;
        while tk <= end_ps && guard < 2000 {
            guard += 1;
            let x = (t_to_x(tk / ts) * ppp).round() / ppp + 0.5 / ppp;
            let major = ((tk / step_ps).round() * step_ps - tk).abs() < minor * 0.01;
            if x >= wave_x0 {
                if major {
                    rp.vline(x, (body_top - 9.0)..=body_top, theme::stroke(1.0, p.text_faint));
                    let v = (tk / udiv * 1000.0).round() / 1000.0;
                    rp.text(
                        pos2(x + 4.0, full.top() + 9.0),
                        Align2::LEFT_CENTER,
                        format!("{} {}", trim_num(format!("{v:.3}")), uname),
                        tick_font.clone(),
                        p.text_muted,
                    );
                    wp.vline(x, body_top..=body_bot, grid);
                } else {
                    rp.vline(x, (body_top - 4.0)..=body_top, theme::stroke(1.0, p.border_strong));
                }
            }
            tk += minor;
        }
        // data end marker
        let x_end = t_to_x(d.max_time as f64);
        if x_end > wave_x0 && x_end < wave_x1 {
            wp.rect_filled(
                Rect::from_min_max(pos2(x_end, body_top), pos2(wave_x1, body_bot)),
                0.0,
                p.panel.gamma_multiply(0.6),
            );
        }

        // ---- rows
        let label_p = painter.with_clip_rect(label_rect);
        let rows_p = painter.with_clip_rect(rows_rect);
        let mono = FontId::monospace(12.0);
        let lane_font = FontId::monospace(11.5);
        let gw = ui.fonts(|f| f.glyph_width(&mono, '0')).max(1.0);
        let gw_lane = ui.fonts(|f| f.glyph_width(&lane_font, '0')).max(1.0);
        let dragging_rows = self.drag_row.is_some();
        for r in self.rows.viewport(scroll, view_h) {
            let si = self.visible_indices[r];
            let y0 = body_top + (self.rows.offsets[r] - scroll);
            let y1 = body_top + (self.rows.offsets[r + 1] - scroll);
            let sig = &d.signals[si];
            let eff = self.eff_style(d, si);
            let row_rect = Rect::from_min_max(pos2(x_names, y0), pos2(wave_x1, y1));
            if self.selected == Some(si) {
                rows_p.rect_filled(row_rect, 0.0, p.accent_soft);
                label_p.rect_filled(row_rect, 0.0, p.selected);
                label_p.vline(x_names + 1.5, row_rect.y_range(), theme::stroke(3.0, p.accent));
            } else if r % 2 == 1 {
                rows_p.rect_filled(row_rect, 0.0, p.surface_alt.gamma_multiply(0.35));
            }
            rows_p.hline(x_names..=wave_x1, y1 - 0.5, theme::stroke(1.0, p.border.gamma_multiply(0.5)));
            let cy = if eff.analog { y0 + rh * 0.5 } else { (y0 + y1) * 0.5 };

            let label = self.rows.scoped.get(&si).map(|s| Cow::Borrowed(s.as_str()))
                .unwrap_or_else(|| Cow::Owned(sig.display_name()));
            let name = fit_signal(&label, ((name_w - 18.0) / gw).max(1.0) as usize);
            label_p.text(pos2(x_names + 10.0, cy), Align2::LEFT_CENTER, name, mono.clone(), p.text);
            let raw = d.value_at(si, self.cursor_t1);
            let val = format_value(raw, sig.width, sig.kind, eff.radix);
            let vcol = if sig.kind != SignalKind::Text && sig.kind != SignalKind::Real && raw.contains('x') {
                p.wave_x
            } else if sig.kind != SignalKind::Text && raw.contains('z') {
                p.wave_z
            } else {
                p.text
            };
            label_p.text(
                pos2(x_vals + 8.0, cy),
                Align2::LEFT_CENTER,
                fit_text(&val, ((val_w - 14.0) / gw).max(1.0) as usize),
                mono.clone(),
                vcol,
            );

            let hit = Rect::from_min_max(pos2(x_names, y0.max(body_top)), pos2(wave_x0, y1.min(body_bot)));
            if hit.height() > 1.0 {
                let resp = ui.interact(hit, ui.id().with(("wv_row", si)), Sense::click_and_drag());
                if resp.clicked() {
                    acts.push(RowAction::Select(si));
                }
                if resp.drag_started() {
                    self.drag_row = Some(r);
                }
                resp.context_menu(|ui| self.row_menu(ui, d, si, r, &mut acts));
                if !dragging_rows {
                    resp.on_hover_text(format!("{}\nRight-click for radix, colour and more", sig.full_display_name()));
                }
            }

            let lane = Lane {
                p: &wp,
                x0: wave_x0,
                x1: wave_x1,
                view_start: vs,
                span: sp,
                data_end: d.max_time as f64,
                y_hi: y0 + 5.0,
                y_lo: y1 - 6.0,
                lw,
                ppp,
                odd,
            };
            let w = d.wave_of(si);
            if eff.analog {
                let signed = sig.kind == SignalKind::Bus && eff.radix == Radix::Signed;
                let cache = self
                    .analog_cache
                    .entry((sig.wave, signed))
                    .or_insert_with(|| AnalogCache::build(w, sig.kind, signed));
                draw_analog(&lane, w, cache, eff.color);
            } else {
                match sig.kind {
                    SignalKind::Bit => draw_bits(&lane, w, eff.color),
                    SignalKind::Event => draw_events(&lane, w, eff.color),
                    _ => draw_bus(&lane, w, sig, eff.radix, eff.color, &lane_font, gw_lane),
                }
            }
        }

        if self.visible_indices.is_empty() {
            painter.text(
                wave_rect.center(),
                Align2::CENTER_CENTER,
                if self.show_browser {
                    "Tick signals in the browser to add them to the view."
                } else {
                    "Open the signal browser to add signals to the view."
                },
                FontId::proportional(13.0),
                p.text_muted,
            );
        }

        // ---- drag reorder
        if let Some(from) = self.drag_row {
            let (down, ptr) = ui.input(|i| (i.pointer.primary_down(), i.pointer.hover_pos()));
            let target = ptr.map(|pp| self.rows.insertion_point(pp.y - body_top + scroll));
            if let Some(tgt) = target {
                let ly = body_top + (self.rows.offsets[tgt] - scroll);
                rows_p.hline(x_names..=wave_x0, ly, theme::stroke(2.0, p.accent));
            }
            if !down {
                if let Some(tgt) = target {
                    acts.push(RowAction::Move(from, tgt));
                }
                self.drag_row = None;
            }
        }

        // ---- cursors and hover guide
        let flag = |x: f32, text: String, color: Color32| {
            let g = painter.layout_no_wrap(text, FontId::monospace(10.5), p.bg);
            let w = g.size().x + 6.0;
            let left = (x - w * 0.5).clamp(wave_x0, (wave_x1 - w).max(wave_x0));
            (Rect::from_min_size(pos2(left, body_top - 15.0), vec2(w, 14.0)), g, color)
        };
        let xa = t_to_x(self.cursor_t1 as f64);
        let xb = self.cursor_t2.map(|b| t_to_x(b as f64));
        if let Some(xb) = xb {
            let lo = xa.min(xb).max(wave_x0);
            let hi = xa.max(xb).min(wave_x1);
            if hi > lo {
                wp.rect_filled(Rect::from_min_max(pos2(lo, body_top), pos2(hi, body_bot)), 0.0, p.cursor_b.gamma_multiply(0.07));
            }
        }

        // Paint labels after both lines. When the ruler is very narrow the
        // toolbar still shows the two full times and the interval.
        let cursor = |x: f32, time: u64, name: &str, color: Color32| {
            if !(wave_x0..=wave_x1).contains(&x) {
                return None;
            }
            wp.vline(x, body_top..=body_bot, theme::stroke(lw, color));
            let full = flag(x, format!("{name} {}", format_time(time, ts)), color);
            Some(if full.0.width() <= wave_w { full } else { flag(x, name.into(), color) })
        };
        let mut b = self.cursor_t2.zip(xb).and_then(|(t, x)| cursor(x, t, "B", p.cursor_b));
        let mut a = cursor(xa, self.cursor_t1, "A", p.cursor_a);
        if let (Some(a), Some(b), Some(xb)) = (&mut a, &mut b, xb) {
            let place = |ra: &mut Rect, rb: &mut Rect| {
                if xa <= xb { place_cursor_flags(ruler_rect, ra, rb) } else { place_cursor_flags(ruler_rect, rb, ra) }
            };
            if !place(&mut a.0, &mut b.0) {
                *a = flag(xa, "A".into(), p.cursor_a);
                *b = flag(xb, "B".into(), p.cursor_b);
                place(&mut a.0, &mut b.0);
            }
        }
        if let Some(hp) = hover.filter(|hp| wave_rect.contains(*hp) && !wave_resp.dragged()) {
            wp.vline(hp.x, body_top..=body_bot, theme::stroke(1.0, p.text_faint.gamma_multiply(0.6)));
            let text = format_time(x_to_t(hp.x, vs, sp).max(0.0).round() as u64, ts);
            let (mut r, g, color) = flag(hp.x, text, p.text_faint);
            if [&a, &b].into_iter().flatten().any(|f| r.expand(2.0).intersects(f.0)) {
                r = r.translate(vec2(0.0, 18.0));
            }
            if r.width() <= wave_w {
                painter.rect_filled(r, 3.0, color);
                painter.galley(r.center() - g.size() * 0.5, g, p.bg);
            }
        }
        for (r, g, color) in [a, b].into_iter().flatten() {
            rp.rect_filled(r, 3.0, color);
            rp.galley(r.center() - g.size() * 0.5, g, p.bg);
        }

        // ---- dividers
        let div = theme::stroke(1.0, p.divider);
        painter.vline(x_vals, full.top()..=body_bot, div);
        painter.vline(wave_x0, full.top()..=full.bottom(), div);
        painter.hline(full.x_range(), body_top, div);
        painter.hline(full.x_range(), body_bot, div);

        // ---- overview strip
        let ovi = ov_rect.shrink2(vec2(0.0, 3.0));
        painter.rect_filled(ovi, 3.0, p.surface_alt);
        let ox = |t: f64| ovi.left() + (t / tmax) as f32 * ovi.width();
        let win = Rect::from_min_max(pos2(ox(vs).max(ovi.left()), ovi.top()), pos2(ox(vs + sp).min(ovi.right()), ovi.bottom()));
        painter.rect_filled(win, 3.0, p.accent_soft);
        painter.rect_stroke(win, 3.0, theme::stroke(1.0, p.accent.gamma_multiply(0.7)));
        painter.vline(ox(self.cursor_t1 as f64), ovi.y_range(), theme::stroke(1.0, p.cursor_a));
        if let Some(b) = self.cursor_t2 {
            painter.vline(ox(b as f64), ovi.y_range(), theme::stroke(1.0, p.cursor_b));
        }

        // ---- vertical scrollbar
        if max_scroll > 0.0 {
            let th = (view_h * view_h / total_h).max(24.0);
            let ty = body_top + (self.scroll_y / max_scroll) * (view_h - th);
            let col = if sb_resp.hovered() || sb_resp.dragged() { p.text_faint } else { p.border_strong };
            painter.rect_filled(Rect::from_min_size(pos2(sb_rect.left() + 3.0, ty), vec2(SB_W - 5.0, th)), 3.0, col);
        }

        // ---- apply row actions
        for a in acts {
            match a {
                RowAction::Select(si) => self.selected = Some(si),
                RowAction::SetRadix(si, r) => self.styles.entry(si).or_default().radix = r,
                RowAction::SetAnalog(si, on) => {
                    self.styles.entry(si).or_default().analog = Some(on);
                    self.rows.offsets.clear();
                }
                RowAction::SetColor(si, c) => self.styles.entry(si).or_default().color = c,
                RowAction::MoveUp(r) => {
                    if r > 0 {
                        self.visible_indices.swap(r, r - 1);
                    }
                }
                RowAction::MoveDown(r) => {
                    if r + 1 < self.visible_indices.len() {
                        self.visible_indices.swap(r, r + 1);
                    }
                }
                RowAction::Move(from, to) => {
                    if from < self.visible_indices.len() {
                        let item = self.visible_indices.remove(from);
                        let to = if to > from { to - 1 } else { to }.min(self.visible_indices.len());
                        self.visible_indices.insert(to, item);
                    }
                }
                RowAction::Remove(si) => self.remove_signals(&HashSet::from([si])),
            }
        }
    }
}

fn build_scopes(d: &VcdData) -> Vec<ScopeNode> {
    let mut nodes: Vec<ScopeNode> = Vec::new();
    let mut idx: HashMap<String, usize> = HashMap::new();
    let mut ensure = |path: &str, nodes: &mut Vec<ScopeNode>| -> usize {
        if let Some(&i) = idx.get(path) {
            return i;
        }
        let name = if path.is_empty() {
            "(top level)".to_string()
        } else {
            path.rsplit('.').next().unwrap_or(path).to_string()
        };
        let depth = if path.is_empty() { 0 } else { path.matches('.').count() };
        nodes.push(ScopeNode { name, depth, signals: Vec::new() });
        idx.insert(path.to_string(), nodes.len() - 1);
        nodes.len() - 1
    };
    for s in &d.scopes {
        ensure(s, &mut nodes);
    }
    for (i, s) in d.signals.iter().enumerate() {
        let n = ensure(&s.scope, &mut nodes);
        nodes[n].signals.push(i);
    }
    nodes
}

// -------------------------------------------------------------------------------------------
// Tests
// -------------------------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    const SAMPLE: &str = "$date today $end
$version Icarus $end
$comment multi word
  comment with #5 and b101 ! inside $end
$timescale 1 ps $end
$scope module tb $end
$var wire 1 ! clk $end
$var reg 32 \" cyc [31:0] $end
$var real 64 # temp $end
$var wire 8 $ data[7:0] $end
$var wire 200 % wide [199:0] $end
$scope module dut $end
$var wire 1 ! clk $end
$upscope $end
$upscope $end
$enddefinitions $end
$dumpvars
0!
b0 \"
r0.5 #
bx $
$end
#10 1! b101 \" r3.14 #
$comment ignored 1! $end
#20 0! b1111zzzz $
#30
";

    fn sample() -> VcdData {
        parse_vcd_str(SAMPLE, None).expect("parse")
    }

    fn idx(d: &VcdData, full: &str) -> usize {
        d.signals.iter().position(|s| s.full_name == full).expect(full)
    }

    #[test]
    fn parses_header_and_aliases() {
        let d = sample();
        assert_eq!(d.signals.len(), 6);
        assert_eq!(d.timescale_ps, 1.0);
        assert_eq!(d.max_time, 30);
        let a = idx(&d, "tb.clk");
        let b = idx(&d, "tb.dut.clk");
        assert_eq!(d.signals[a].wave, d.signals[b].wave, "aliased ids share one wave");
        assert_eq!(d.scopes, vec!["tb".to_string(), "tb.dut".to_string()]);
    }

    #[test]
    fn narrow_signal_column_keeps_the_bus_range() {
        assert_eq!(fit_signal("__auto_tb.dout[7:0]", 13), "…tb.dout[7:0]");
        assert_eq!(fit_signal("core0.dut.din[3:0]", 15), "core0….din[3:0]");
        assert_eq!(fit_signal("dut.clk", 7), "dut.clk");
        assert_eq!(fit_signal("tb.rst", 3), "rst");
        assert_eq!(fit_signal("clk", 0), "");
    }

    #[test]
    fn auto_pick_hides_matching_aliases_but_manual_add_shows_both_scopes() {
        let d = sample();
        let clk = idx(&d, "tb.clk");
        let alias = idx(&d, "tb.dut.clk");
        let mut viewer = WaveformViewer::default();
        viewer.install(d, Source::File);
        assert!(viewer.visible_set.contains(&clk));
        assert!(!viewer.visible_set.contains(&alias));
        viewer.add_signal(alias);
        let mut rows = WaveRows::default();
        rows.rebuild(viewer.data.as_ref().unwrap(), &viewer.visible_indices, 26.0, &viewer.styles);
        assert_eq!(rows.scoped[&clk], "tb.clk");
        assert_eq!(rows.scoped[&alias], "dut.clk");
        assert_eq!(rows.scoped.len(), 2);
        viewer.install(sample(), Source::File);
        assert!(viewer.visible_set.contains(&alias));
        viewer.remove_signals(&HashSet::from([alias]));
        rows.rebuild(viewer.data.as_ref().unwrap(), &viewer.visible_indices, 26.0, &viewer.styles);
        assert!(rows.scoped.is_empty());
    }

    #[test]
    fn a_new_capture_keeps_the_whole_view() {
        let mut v = WaveformViewer::default();
        v.install(sample(), Source::Capture);
        let n = v.visible_indices.len();
        assert!(n > 1);
        v.zoom(0.5, 0.5);
        (v.scroll_y, v.selected, v.cursor_t1, v.cursor_t2) = (12.0, Some(v.visible_indices[1]), 3, Some(7));
        let state = |v: &WaveformViewer| {
            (v.visible_indices.clone(), v.view_start, v.view_span, v.scroll_y, v.selected, v.cursor_t1, v.cursor_t2)
        };
        let before = state(&v);
        v.install(sample(), Source::Capture);
        assert_eq!(state(&v), before);
        // A file opens from the start.
        v.install(sample(), Source::File);
        assert_eq!((v.view_start, v.scroll_y, v.selected, v.cursor_t2), (0.0, 0.0, None, None));
    }

    #[test]
    fn repeated_parent_names_and_distinct_waves_are_not_merged() {
        let mut d = sample();
        let a = idx(&d, "tb.clk");
        let b = idx(&d, "tb.dut.clk");
        d.signals[a].scope = "left.dut".into();
        d.signals[b].scope = "right.dut".into();
        d.signals[b].wave = d.signals[1].wave;
        let mut viewer = WaveformViewer::default();
        viewer.data = Some(d);
        viewer.auto_pick();
        assert!(viewer.visible_set.contains(&a) && viewer.visible_set.contains(&b));
        let mut rows = WaveRows::default();
        rows.rebuild(viewer.data.as_ref().unwrap(), &viewer.visible_indices, 26.0, &viewer.styles);
        assert_eq!(rows.scoped[&a], "left.dut.clk");
        assert_eq!(rows.scoped[&b], "right.dut.clk");
    }

    #[test]
    fn visible_rows_and_drag_positions_follow_mixed_heights_and_reordering() {
        let d = sample();
        let digital = idx(&d, "tb.clk");
        let analog = idx(&d, "tb.temp");
        let mut rows = WaveRows::default();
        let styles = HashMap::new();
        rows.rebuild(&d, &[digital, analog, 1], 10.0, &styles);
        assert_eq!(rows.offsets, [0.0, 10.0, 34.0, 44.0]);
        assert_eq!(rows.viewport(10.0, 24.0), 1..2);
        assert_eq!(rows.viewport(33.0, 20.0), 1..3);
        assert_eq!(rows.row_at(9.9), Some(0));
        assert_eq!(rows.row_at(10.0), Some(1));
        assert_eq!(rows.row_at(44.0), None);
        assert_eq!(rows.insertion_point(-1.0), 0);
        assert_eq!(rows.insertion_point(21.0), 1);
        assert_eq!(rows.insertion_point(22.0), 2);
        assert_eq!(rows.insertion_point(50.0), 3);
        rows.rebuild(&d, &[analog, digital, 1], 10.0, &styles);
        assert_eq!(rows.offsets, [0.0, 24.0, 34.0, 44.0]);
        rows.rebuild(&d, &[analog, digital, 1], 20.0, &styles);
        assert_eq!(rows.offsets, [0.0, 48.0, 68.0, 88.0]);
        rows.rebuild(&d, &[], 20.0, &styles);
        assert_eq!(rows.viewport(0.0, 40.0), 0..0);
        assert_eq!(rows.insertion_point(10.0), 0);
    }

    #[test]
    fn bus_range_shown_once() {
        let d = sample();
        let c = &d.signals[idx(&d, "tb.cyc")];
        assert_eq!(c.short_name, "cyc");
        assert_eq!(c.range, "[31:0]");
        assert_eq!(c.display_name(), "cyc[31:0]");
        assert_eq!(c.full_display_name(), "tb.cyc[31:0]");
        let dd = &d.signals[idx(&d, "tb.data")];
        assert_eq!(dd.display_name(), "data[7:0]");
    }

    #[test]
    fn multiple_changes_on_one_line_and_comments() {
        let d = sample();
        let clk = idx(&d, "tb.clk");
        assert_eq!(d.value_at(clk, 5), "0");
        assert_eq!(d.value_at(clk, 10), "1");
        assert_eq!(d.value_at(clk, 25), "0");
        let cyc = idx(&d, "tb.cyc");
        assert_eq!(d.format_at(cyc, 15, Radix::Unsigned), "5");
        assert_eq!(d.format_at(cyc, 15, Radix::Hex), "00000005");
        // The $comment body must not have produced changes.
        assert_eq!(d.wave_of(clk).len(), 3);
    }

    #[test]
    fn value_before_first_change_is_x() {
        let txt = "$timescale 1ns $end $var wire 4 a v $end $enddefinitions $end #5 b1010 a #9";
        let d = parse_vcd_str(txt, None).unwrap();
        assert_eq!(d.value_at(0, 0), "x");
        assert_eq!(d.format_at(0, 0, Radix::Hex), "x");
        assert_eq!(d.format_at(0, 6, Radix::Hex), "A");
    }

    #[test]
    fn real_values() {
        let d = sample();
        let t = idx(&d, "tb.temp");
        assert_eq!(d.signals[t].kind, SignalKind::Real);
        assert_eq!(d.format_at(t, 0, Radix::Hex), "0.5");
        assert_eq!(d.format_at(t, 12, Radix::Hex), "3.14");
    }

    #[test]
    fn xz_nibbles_in_hex() {
        let d = sample();
        let dd = idx(&d, "tb.data");
        assert_eq!(d.format_at(dd, 0, Radix::Hex), "x");
        assert_eq!(d.format_at(dd, 20, Radix::Hex), "Fz");
        assert_eq!(d.format_at(dd, 20, Radix::Binary), "1111zzzz");
        assert_eq!(format_value("10x1", 8, SignalKind::Bus, Radix::Hex), "0x");
    }

    #[test]
    fn wide_values_format() {
        // 132 ones: hex is 33 'F' digits, decimal is 2^132 - 1.
        let ones = "1".repeat(132);
        assert_eq!(format_value(&ones, 132, SignalKind::Bus, Radix::Hex), "F".repeat(33));
        assert_eq!(
            format_value(&ones, 132, SignalKind::Bus, Radix::Unsigned),
            "5444517870735015415413993718908291383295"
        );
        assert_eq!(format_value(&ones, 132, SignalKind::Bus, Radix::Signed), "-1");
        let power = format!("1{}", "0".repeat(200));
        assert_eq!(
            format_value(&power, 201, SignalKind::Bus, Radix::Unsigned),
            "1606938044258990275541962092341162602522202993782792835301376"
        );
        let wide = "1".repeat(MAX_DECIMAL_WIDTH + 4);
        assert!(format_value(&wide, wide.len(), SignalKind::Bus, Radix::Unsigned).starts_with("FFFF"));
        let mut v = "0".repeat(199);
        v.push('1');
        assert_eq!(format_value(&v, 200, SignalKind::Bus, Radix::Hex), format!("{}1", "0".repeat(49)));
        let d = sample();
        let w = idx(&d, "tb.wide");
        assert_eq!(d.signals[w].width, 200);
        assert_eq!(d.format_at(w, 0, Radix::Hex), "x");
    }

    #[test]
    fn signed_and_ascii() {
        assert_eq!(format_value("11111110", 8, SignalKind::Bus, Radix::Signed), "-2");
        assert_eq!(format_value("01111111", 8, SignalKind::Bus, Radix::Signed), "127");
        assert_eq!(format_value("0100100001101001", 16, SignalKind::Bus, Radix::Ascii), "Hi");
        assert_eq!(format_value("101", 8, SignalKind::Bus, Radix::Unsigned), "5");
    }

    #[test]
    fn garbage_is_rejected() {
        assert!(parse_vcd_str("hello world, this is not a waveform", None).is_err());
        assert!(parse_vcd_str("", None).is_err());
        assert!(parse_vcd_str("$timescale 1ns $end $enddefinitions $end", None).is_err());
    }

    #[test]
    fn decimation_bounds_work_for_dense_clock() {
        // 1M-edge clock: segment iteration must stay bounded by pixels, not edges.
        let mut w = Wave::new(1, SignalKind::Bit);
        for i in 0..1_000_000u64 {
            w.push(i * 5, scalar_cow(if i % 2 == 0 { '0' } else { '1' }));
        }
        assert_eq!(w.len(), 1_000_000);
        let painter = egui::Painter::new(
            egui::Context::default(),
            egui::LayerId::background(),
            Rect::from_min_size(pos2(0.0, 0.0), vec2(1000.0, 100.0)),
        );
        let lane = Lane {
            p: &painter,
            x0: 0.0,
            x1: 1000.0,
            view_start: 0.0,
            span: 5_000_000.0,
            data_end: 5_000_000.0,
            y_hi: 0.0,
            y_lo: 20.0,
            lw: 1.0,
            ppp: 1.0,
            odd: true,
        };
        let mut calls = 0;
        segments(&lane, &w.times, 2.0, |_| calls += 1);
        assert!(calls < 50, "dense clock produced {calls} segments");
        // Zoomed in: every edge is visible as its own segment.
        let lane2 = Lane { span: 100.0, ..lane };
        let mut vals = 0;
        segments(&lane2, &w.times, 2.0, |s| {
            if matches!(s, Seg::Value { .. }) {
                vals += 1
            }
        });
        assert!((20..=22).contains(&vals), "{vals}");
    }

    #[test]
    fn vector_padding_truncation_and_mixed_identifier_lengths() {
        assert_eq!(normalize_bits("101", 8), "00000101");
        assert_eq!(normalize_bits("10101", 3), "101");
        assert_eq!(normalize_bits("ZH0", 5), "zzz10");
        assert_eq!(normalize_bits("01Xl", 2), "x0");
        assert_eq!(normalize_bits("π1", 4), "xxx1");
        let text = "$var wire 4 ! a $end $var wire 4 !! b $end $enddefinitions $end #0 b1 ! bZ !! #1 b0 !!";
        let data = parse_vcd_str(text, None).unwrap();
        assert_eq!(data.value_at(0, 0), "0001");
        assert_eq!(data.value_at(1, 0), "zzzz");
        assert_eq!(data.value_at(1, 1), "0000");
    }

    #[test]
    fn close_cursor_labels_fit_at_either_edge_of_the_ruler() {
        let bounds = Rect::from_min_size(pos2(200.0, 30.0), vec2(260.0, 30.0));
        let label = |x, w| Rect::from_min_size(pos2(x, 45.0), vec2(w, 14.0));
        for (x, y) in [(200.0, 200.0), (313.0, 314.0), (390.0, 410.0), (210.0, 400.0)] {
            let (mut left, mut right) = (label(x, 70.0), label(y, 50.0));
            assert!(place_cursor_flags(bounds, &mut left, &mut right));
            assert!(bounds.contains_rect(left) && bounds.contains_rect(right));
            assert!(left.right() + 3.0 <= right.left());
            if x == 210.0 {
                assert_eq!((left.left(), right.left()), (x, y));
            }
        }
        let tiny = Rect::from_min_size(bounds.min, vec2(30.0, 30.0));
        assert!(!place_cursor_flags(tiny, &mut label(200.0, 60.0), &mut label(200.0, 40.0)));
        assert!(place_cursor_flags(tiny, &mut label(200.0, 13.0), &mut label(200.0, 13.0)));
    }

    #[test]
    fn time_formatting() {
        assert_eq!(format_time(1500, 1.0), "1.5 ns");
        assert_eq!(format_time(0, 1000.0), "0");
        assert_eq!(format_time(2, 1_000_000.0), "2 µs");
        assert_eq!(format_freq(1e12 / 10_000.0), "100 MHz");
    }

    #[test]
    fn a_slow_waveform_is_labelled_as_previous_on_rerun() {
        let mut viewer = WaveformViewer::default();
        let (tx, rx) = mpsc::channel();
        viewer.loading = Some(Loading { path: "trace.vcd".into(), rx, source: Source::CurrentRun });
        viewer.begin_simulation();
        assert!(tx.send(Ok(sample())).is_ok());
        viewer.poll_loading(&egui::Context::default());
        assert_eq!(viewer.trace_label().as_deref(), Some("Viewing previous run"));
        viewer.install(sample(), Source::CurrentRun);
        assert!(viewer.trace_label().is_none());
        viewer.begin_simulation();
        assert_eq!(viewer.trace_label().as_deref(), Some("Viewing previous run"));
        viewer.install(sample(), Source::File);
        viewer.begin_simulation();
        assert_eq!(viewer.source, Source::File);
    }

    #[test]
    fn preset_load_is_non_destructive() {
        let mut v = WaveformViewer {
            data: Some(sample()),
            ..Default::default()
        };
        v.set_visible(vec![0, 1]);
        let dir = std::env::temp_dir().join(format!("fpgaflow_wave_test_{}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        let bad = dir.join("bad.json");
        fs::write(&bad, r#"{"signals":[{"full_name":"nope.sig","radix":"Hex","analog":false,"color_idx":0}]}"#).unwrap();
        assert!(v.load_preset(&bad).is_err());
        assert_eq!(v.visible_indices, vec![0, 1]);
        let good = dir.join("good.json");
        // Old presets stored names with the range appended; still match.
        fs::write(&good, r#"{"signals":[{"full_name":"tb.cyc[31:0]","radix":"Unsigned","analog":false,"color_idx":2}]}"#).unwrap();
        assert!(v.load_preset(&good).is_ok());
        let cyc = v.data.as_ref().unwrap().signals.iter().position(|s| s.full_name == "tb.cyc").unwrap();
        assert_eq!(v.visible_indices, vec![cyc]);
        assert_eq!(v.style(cyc).radix, Some(Radix::Unsigned));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn a_small_file_cannot_ask_for_all_memory() {
        let changes: String = (1..=100).map(|t| format!("#{t}\nb{} w\n", t % 2)).collect();
        let text = format!("$timescale 1ns $end\n$var wire 1000 w bus $end\n$enddefinitions $end\n{changes}");
        let all = parse_vcd_str(&text, None).unwrap();
        assert_eq!((all.wave_of(0).len(), all.left_out), (100, None));
        let part = parse_vcd_within(&text, None, 10_000).unwrap();
        assert_eq!(part.wave_of(0).len(), 11);
        assert!(part.left_out.unwrap().ends_with("it is shown up to time 11."));
    }

    #[test]
    fn a_signal_that_is_too_wide_is_left_out_and_the_rest_opens() {
        let frame = 320 * 240;
        let text = format!(
            "$timescale 1ns $end\n$scope module tb $end\n$var reg 8 ! count [7:0] $end\n$var reg {frame} \" frame [{}:0] $end\n\
             $var reg 4294967295 # huge $end\n$var reg 99999999999999999999999999 $ endless $end\n$upscope $end\n\
             $enddefinitions $end\n#0\nb1 !\nb1 \"\nb1 #\nb1 $\n#10\nb11 !\n",
            frame - 1
        );
        let d = parse_vcd_str(&text, None).unwrap();
        assert_eq!(d.signals.iter().map(|s| s.full_name.as_str()).collect::<Vec<_>>(), ["tb.count", "tb.frame"]);
        assert_eq!((d.value_at(0, 10), d.value_at(1, 0).len()), ("00000011", frame));

        let mut viewer = WaveformViewer::default();
        viewer.install(d, Source::File);
        assert!(viewer.status.contains("Left out, wider than 1048576 bits: huge, endless."), "{}", viewer.status);
        assert!(viewer.status_error);

        let only = "$var wire 4294967295 ! big $end\n$enddefinitions $end\n#0\nb1 !\n";
        assert!(parse_vcd_str(only, None).unwrap_err().ends_with("bits: big."));
    }
}
