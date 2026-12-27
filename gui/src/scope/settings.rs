// SPDX-License-Identifier: MPL-2.0
//! Live analyzer settings (`scope.json`) and the probe map that names captured bits.

use crate::workspace::{BoardPreset, BOARD_PRESETS};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{fs, path::{Path, PathBuf}};

pub const SETTINGS_FILE: &str = "scope.json";
pub const MAP_DIR: &str = ".scope";
pub const DEPTHS: [u32; 3] = [256, 1024, 4096];
pub const MAX_PROBES: u32 = 32;
pub const BAUD: u64 = 115_200;

#[derive(Serialize, Deserialize, Clone, Debug, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct UartPins {
    pub tx: String,
    pub rx: String,
    pub io: String,
}

/// A slice of a named signal, in the bit numbering of the HDL. The trigger has one letter per
/// bit, `msb` first: x ignore, 0 low, 1 high, r rising, f falling, e either edge.
#[derive(Serialize, Deserialize, Clone, Debug, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Probe {
    pub name: String,
    pub msb: i64,
    pub lsb: i64,
    pub trigger: String,
}

impl Probe {
    pub fn width(&self) -> u32 {
        range_width(self.msb, self.lsb)
    }
}

fn range_width(msb: i64, lsb: i64) -> u32 {
    u32::try_from(msb.abs_diff(lsb).saturating_add(1)).unwrap_or(u32::MAX)
}

fn total(widths: impl Iterator<Item = u32>) -> u32 {
    widths.fold(0, u32::saturating_add)
}

#[derive(Serialize, Deserialize, Clone, Debug, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Settings {
    pub version: u32,
    #[serde(default)]
    pub board: Option<String>,
    /// Takes precedence over the pins of `board`.
    #[serde(default)]
    pub pins: Option<UartPins>,
    pub clock: String,
    /// The real frequency. Never taken from the project's timing target.
    pub clock_hz: u64,
    pub depth: u32,
    pub pre: u32,
    #[serde(default)]
    pub take_uart: bool,
    pub probes: Vec<Probe>,
}

impl Settings {
    pub fn load(project: &Path) -> Result<Self, String> {
        let path = project.join(SETTINGS_FILE);
        let text = fs::read_to_string(&path).map_err(|e| format!("Cannot read {}: {e}", path.display()))?;
        let settings: Self = serde_json::from_str(&text).map_err(|e| format!("{}: {e}", path.display()))?;
        settings.validate()?;
        Ok(settings)
    }

    pub fn save(&self, project: &Path) -> Result<(), String> {
        self.validate()?;
        let path = crate::core::project_file(project, SETTINGS_FILE)?;
        let text = serde_json::to_string_pretty(self).map_err(|e| e.to_string())? + "\n";
        fs::write(&path, text).map_err(|e| format!("Cannot write {}: {e}", path.display()))
    }

    pub fn validate(&self) -> Result<(), String> {
        if self.version != 1 {
            return Err(format!("Unsupported analyzer settings version {}.", self.version));
        }
        if !DEPTHS.contains(&self.depth) {
            return Err(format!("Unsupported depth {}. Choose 256, 1024 or 4096 samples.", self.depth));
        }
        if self.pre >= self.depth {
            return Err(format!("The pre-trigger amount must be 0 to {}.", self.depth - 1));
        }
        if !(1..=MAX_PROBES).contains(&self.width()) {
            return Err(format!("Choose 1 to {MAX_PROBES} probe bits. The settings have {}.", self.width()));
        }
        for (i, p) in self.probes.iter().enumerate() {
            if p.trigger.chars().count() != p.width() as usize || !p.trigger.chars().all(|c| "x01rfe".contains(c)) {
                return Err(format!(
                    "The trigger of {} needs {} letters from x 0 1 r f e, not \"{}\".",
                    p.name, p.width(), p.trigger
                ));
            }
            if p.width() > 1 && p.trigger.contains(['r', 'f', 'e']) {
                return Err(format!("{}: an edge trigger needs a single-bit probe.", p.name));
            }
            let span = |p: &Probe| (p.msb.min(p.lsb), p.msb.max(p.lsb));
            let (low, high) = span(p);
            if self.probes[..i].iter().any(|q| q.name == p.name && span(q).0 <= high && low <= span(q).1) {
                return Err(format!("{} is probed twice.", p.name));
            }
        }
        if self.board.is_some() {
            self.preset()?;
        }
        Ok(())
    }

    fn preset(&self) -> Result<Option<&'static BoardPreset>, String> {
        let Some(id) = &self.board else { return Ok(None) };
        BOARD_PRESETS.iter().find(|b| b.id == id).map(Some)
            .ok_or_else(|| format!("Unknown board {id}. See fpgaflow boards."))
    }

    pub fn pins(&self) -> Result<UartPins, String> {
        if let Some(pins) = &self.pins {
            let valid = |s: &str| !s.is_empty() && s.chars().all(|c| c.is_ascii_alphanumeric() || c == '_');
            if ![&pins.tx, &pins.rx, &pins.io].iter().all(|s| valid(s)) || pins.tx == pins.rx {
                return Err("Enter two different UART pins and their I/O standard, from the schematic of the board.".into());
            }
            return Ok(pins.clone());
        }
        let board = self.preset()?
            .ok_or("Choose a board or enter its UART pins. Studio does not guess them.")?;
        let (Some(tx), Some(rx)) = (board.uart_tx, board.uart_rx) else {
            return Err(format!("No known UART receive pin for {}. Enter both UART pins from its schematic.", board.name));
        };
        Ok(UartPins { tx: tx.into(), rx: rx.into(), io: board.uart_io.into() })
    }

    /// Both ends sample mid-bit, so the rounded divider must stay close to the standard rate.
    pub fn clks_per_bit(&self) -> Result<u32, String> {
        if self.clock_hz < 8 * BAUD {
            return Err("The capture clock must be at least 0.92 MHz for the 115200 baud link.".into());
        }
        let divider = (self.clock_hz + BAUD / 2) / BAUD;
        let error = (divider as f64 * BAUD as f64 / self.clock_hz as f64 - 1.0).abs() * 100.0;
        if error > 2.5 {
            return Err(format!(
                "A {} Hz capture clock cannot make 115200 baud: the rate would be {error:.1} % off. Use a faster clock.",
                self.clock_hz
            ));
        }
        u32::try_from(divider).ok().filter(|d| *d <= 65_535)
            .ok_or_else(|| "The capture clock frequency is too high.".into())
    }

    pub fn width(&self) -> u32 {
        total(self.probes.iter().map(Probe::width))
    }

    pub fn map(&self, top: &str) -> ScopeMap {
        ScopeMap {
            version: 1,
            top: top.into(),
            clock: self.clock.clone(),
            period_ps: ((1_000_000_000_000 + self.clock_hz / 2) / self.clock_hz.max(1)).min(u32::MAX as u64) as u32,
            depth: self.depth,
            probes: self.probes.iter()
                .map(|p| MapProbe { name: p.name.clone(), msb: p.msb, lsb: p.lsb })
                .collect(),
        }
    }
}

#[derive(Serialize, Deserialize, Clone, Debug, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct MapProbe {
    pub name: String,
    pub msb: i64,
    pub lsb: i64,
}

impl MapProbe {
    pub fn width(&self) -> u32 {
        range_width(self.msb, self.lsb)
    }
}

/// What a debug image captures. The first probe occupies the lowest sample bits. The device
/// reports the hash, so a capture is never shown under the names of another build.
#[derive(Serialize, Deserialize, Clone, Debug, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct ScopeMap {
    pub version: u32,
    pub top: String,
    pub clock: String,
    pub period_ps: u32,
    pub depth: u32,
    pub probes: Vec<MapProbe>,
}

pub fn hex(hash: &[u8; 8]) -> String {
    hash.iter().map(|b| format!("{b:02x}")).collect()
}

impl ScopeMap {
    pub fn hash(&self) -> [u8; 8] {
        let text = serde_json::to_vec(self).expect("probe map");
        Sha256::digest(text)[..8].try_into().unwrap()
    }

    pub fn width(&self) -> u32 {
        total(self.probes.iter().map(MapProbe::width))
    }

    fn path(project: &Path, hash: &[u8; 8]) -> PathBuf {
        project.join(MAP_DIR).join(format!("{}.json", hex(hash)))
    }

    pub fn save(&self, project: &Path) -> Result<PathBuf, String> {
        let path = Self::path(project, &self.hash());
        let write = || {
            fs::create_dir_all(project.join(MAP_DIR))?;
            crate::core::replace_file(&path, serde_json::to_vec_pretty(self)?)
        };
        write().map_err(|e: std::io::Error| format!("Cannot save the probe map {}: {e}", path.display()))?;
        Ok(path)
    }

    /// A map that no longer matches its own name counts as missing.
    pub fn find(project: &Path, hash: &[u8; 8]) -> Result<Option<Self>, String> {
        let path = Self::path(project, hash);
        match fs::read(&path) {
            Ok(data) => Ok(serde_json::from_slice::<Self>(&data).ok().filter(|m| m.hash() == *hash)),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
            Err(e) => Err(format!("Cannot read {}: {e}", path.display())),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Folder(PathBuf);
    impl Folder {
        fn new(tag: &str) -> Self {
            let dir = std::env::temp_dir().join(format!("ff scope {tag} {}", std::process::id()));
            let _ = fs::remove_dir_all(&dir);
            let project = dir.join("my project");
            fs::create_dir_all(&project).unwrap();
            Self(project)
        }
    }
    impl Drop for Folder {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(self.0.parent().unwrap());
        }
    }

    fn probe(name: &str, msb: i64, lsb: i64, trigger: &str) -> Probe {
        Probe { name: name.into(), msb, lsb, trigger: trigger.into() }
    }

    fn sample() -> Settings {
        Settings {
            version: 1,
            board: Some("ice40hx8k".into()),
            pins: None,
            clock: "clk".into(),
            clock_hz: 12_000_000,
            depth: 1024,
            pre: 256,
            take_uart: false,
            probes: vec![probe("core.cpu_state", 6, 0, "xxxxxxx"), probe("core.mem_valid", 0, 0, "r")],
        }
    }

    #[test]
    fn settings_round_trip() {
        let dir = Folder::new("round");
        let s = sample();
        s.save(&dir.0).unwrap();
        assert!(dir.0.join("scope.json").is_file());
        assert_eq!(Settings::load(&dir.0).unwrap(), s);
        assert_eq!(s.width(), 8);
        fs::write(dir.0.join("scope.json"), r#"{"version":1,"clock":"clk","surprise":2}"#).unwrap();
        assert!(Settings::load(&dir.0).is_err());
    }

    #[test]
    fn invalid_settings_are_rejected() {
        sample().validate().unwrap();
        let cases: Vec<(&str, fn(&mut Settings))> = vec![
            ("version", |s| s.version = 2),
            ("1 to 32", |s| s.probes.clear()),
            ("1 to 32", |s| s.probes = vec![probe("wide", 32, 0, &"x".repeat(33))]),
            ("depth", |s| s.depth = 512),
            ("pre-trigger", |s| s.pre = s.depth),
            ("trigger", |s| s.probes[0].trigger = "xx".into()),
            ("trigger", |s| s.probes[1].trigger = "z".into()),
            ("edge", |s| s.probes[0].trigger = "xxxxxxr".into()),
            ("core.cpu_state", |s| s.probes.push(probe("core.cpu_state", 8, 6, "xxx"))),
            ("board", |s| s.board = Some("no such board".into())),
        ];
        for (expected, change) in cases {
            let mut s = sample();
            change(&mut s);
            let err = s.validate().expect_err(expected);
            assert!(err.to_lowercase().contains(expected), "{expected}: {err}");
        }
        // Separate slices of one signal are fine, in either bit order.
        let mut s = sample();
        s.probes = vec![probe("bus", 7, 4, "xxxx"), probe("bus", 0, 3, "01xx")];
        s.validate().unwrap();
        assert_eq!(s.width(), 8);
    }

    #[test]
    fn pins_require_an_explicit_choice() {
        let mut s = sample();
        let board = s.pins().unwrap();
        assert_eq!((board.tx.as_str(), board.rx.as_str(), board.io.as_str()), ("B12", "B10", "LVCMOS33"));
        s.board = None;
        assert!(s.pins().unwrap_err().contains("Choose a board or enter its UART pins"));
        let own = UartPins { tx: "A1".into(), rx: "A2".into(), io: "LVCMOS33".into() };
        s.pins = Some(own.clone());
        assert_eq!(s.pins().unwrap(), own);
        s.board = Some("ice40hx8k".into());
        assert_eq!(s.pins().unwrap(), own);
        for (tx, rx, io) in [("A1", "", "LVCMOS33"), ("", "A2", "LVCMOS33"), ("A1", "A 2", "LVCMOS33"), ("A1", "A1", "LVCMOS33"), ("A1", "A2", "")] {
            s.pins = Some(UartPins { tx: tx.into(), rx: rx.into(), io: io.into() });
            assert!(s.pins().unwrap_err().contains("UART pins"), "{tx} {rx} {io}");
        }
        // A board without a known receive pin needs explicit pins.
        s.pins = None;
        s.board = Some("icepi".into());
        assert!(s.pins().unwrap_err().contains("receive pin"));
    }

    #[test]
    fn uart_rate() {
        let mut s = sample();
        for (hz, divider) in [(12_000_000, 104), (921_600, 8), (25_000_000, 217), (100_000_000, 868)] {
            s.clock_hz = hz;
            assert_eq!(s.clks_per_bit().unwrap(), divider);
        }
        s.clock_hz = 900_000;
        assert!(s.clks_per_bit().unwrap_err().contains("0.92 MHz"));
        s.clock_hz = 1_000_000;
        assert!(s.clks_per_bit().unwrap_err().contains("3.7 %"));
        s.clock_hz = 0;
        assert!(s.clks_per_bit().is_err());
    }

    #[test]
    fn map_hash_changes() {
        let dir = Folder::new("map");
        let map = sample().map("demo");
        assert_eq!(map.period_ps, 83_333);
        assert_eq!(map.width(), 8);
        let changes: Vec<fn(&mut ScopeMap)> = vec![
            |m| m.probes[0].name = "other".into(),
            |m| m.probes[0].msb = 5,
            |m| m.probes.reverse(),
            |m| m.depth = 256,
            |m| m.period_ps = 40_000,
            |m| m.clock = "pclk".into(),
        ];
        for change in changes {
            let mut other = map.clone();
            change(&mut other);
            assert_ne!(other.hash(), map.hash());
        }
        // The trigger is a run-time choice and must not need a rebuild.
        let mut armed = sample();
        armed.probes[1].trigger = "f".into();
        armed.pre = 0;
        assert_eq!(armed.map("demo").hash(), map.hash());

        assert_eq!(ScopeMap::find(&dir.0, &map.hash()).unwrap(), None);
        let path = map.save(&dir.0).unwrap();
        assert_eq!(path.parent().unwrap(), dir.0.join(".scope"));
        assert_eq!(ScopeMap::find(&dir.0, &map.hash()).unwrap(), Some(map.clone()));
        let edited = fs::read_to_string(&path).unwrap().replace("mem_valid", "mem_ready");
        fs::write(&path, edited).unwrap();
        assert_eq!(ScopeMap::find(&dir.0, &map.hash()).unwrap(), None);
    }
}
