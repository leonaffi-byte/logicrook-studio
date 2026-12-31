// SPDX-License-Identifier: MPL-2.0
//! Chip planner (device floorplan with placement, connections and the critical path) and pin
//! planner (port-to-package-pin assignment merged back into the constraints file).
//!
//! Device geometry and package pin lists come from the bundled toolchain databases:
//! `toolchain/share/icebox` (iCE40 chipdb), `toolchain/share/trellis/database` (ECP5, MachXO2/3)
//! and `toolchain/share/oxide` (Nexus). When a database is missing the views say so instead of
//! inventing data.

use crate::editor::{CodeEditor, Lang};
use crate::theme::{self, icon, pal, Status};
use eframe::egui;
use egui::{Align, Align2, Color32, FontId, Layout, Margin, Pos2, Rect, RichText, Rounding, Sense, Vec2};
use serde_json::Value;
use std::collections::hash_map::DefaultHasher;
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::fs;
use std::hash::{Hash, Hasher};
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::sync::OnceLock;
use std::time::{Duration, Instant, SystemTime};

// =============================================================================================
// Shared types
// =============================================================================================

/// Navigation request emitted by a view; the app shell routes it to the right page.
#[derive(Clone, Debug)]
pub enum CrossProbeAction {
    HighlightChipNet(String),
    HighlightChipPin { port: String, site: String },
    JumpToCodeSymbol(String),
    /// Open `file` (absolute or project-relative path) at 1-based `line`.
    JumpToSource { file: String, line: usize },
}

#[derive(Clone, Copy, PartialEq, Eq, Debug, Hash)]
pub enum CellKind {
    Io,
    Logic,
    Ff,
    Bram,
    Dsp,
    Clock,
    Other,
}

impl CellKind {
    pub const ALL: [CellKind; 7] = [
        CellKind::Logic,
        CellKind::Ff,
        CellKind::Io,
        CellKind::Bram,
        CellKind::Dsp,
        CellKind::Clock,
        CellKind::Other,
    ];

    pub fn classify(cell_type: &str, params: Option<&serde_json::Map<String, Value>>) -> Self {
        let t = cell_type.to_uppercase();
        if t == "PAD" || t.starts_with("IOB") || t.contains("_IO") || t.starts_with("SEIO") || t.starts_with("DIFFIO") || t == "IB" || t == "OB" || t == "BB" {
            Self::Io
        } else if t.starts_with("BUFG") || t.contains("MMCM") || t.contains("PLL") || t.contains("_GB") || t == "DCC" || t == "DCCA" || t.starts_with("OSC") || t.contains("HFOSC") || t.contains("LFOSC") {
            Self::Clock
        } else if t.contains("RAM") || t.contains("DP16KD") || t.contains("PDPW") || t.contains("EBR") || t.contains("SP16K") || t.contains("LRAM") {
            Self::Bram
        } else if t.contains("MAC") || t.contains("MULT") || t.contains("DSP") || t.contains("ALU54") {
            Self::Dsp
        } else if t.starts_with("SLICE_FF") || t.contains("DFF") || t.ends_with("_FF") || t.starts_with("FD1") {
            Self::Ff
        } else if t == "ICESTORM_LC" {
            if let Some(pm) = params {
                if let Some(v) = pm.get("DFF_ENABLE").and_then(|x| x.as_str()) {
                    if v.ends_with('1') {
                        return Self::Ff;
                    }
                }
            }
            Self::Logic
        } else if t.contains("LUT") || t.contains("COMB") || t.contains("CARRY") || t.contains("CCU2") || t.contains("SLICE") {
            Self::Logic
        } else {
            Self::Other
        }
    }

    pub fn index(self) -> usize {
        match self {
            Self::Io => 0,
            Self::Logic => 1,
            Self::Ff => 2,
            Self::Bram => 3,
            Self::Dsp => 4,
            Self::Clock => 5,
            Self::Other => 6,
        }
    }

    pub fn color(self) -> Color32 {
        let p = pal();
        match self {
            Self::Io => p.cat_io,
            Self::Logic => p.cat_logic,
            Self::Ff => p.cat_ff,
            Self::Bram => p.cat_bram,
            Self::Dsp => p.cat_dsp,
            Self::Clock => p.cat_clock,
            Self::Other => p.cat_other,
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Self::Io => "I/O",
            Self::Logic => "Logic",
            Self::Ff => "Registers",
            Self::Bram => "Block RAM",
            Self::Dsp => "DSP",
            Self::Clock => "Clocking",
            Self::Other => "Other",
        }
    }

    fn priority(self) -> u8 {
        match self {
            Self::Dsp => 6,
            Self::Bram => 5,
            Self::Clock => 4,
            Self::Io => 3,
            Self::Ff => 2,
            Self::Logic => 1,
            Self::Other => 0,
        }
    }
}

// =============================================================================================
// Toolchain databases: device grid and package pins
// =============================================================================================

/// Locate `toolchain/share` (cached). Checks `FPGAFLOW_TOOLCHAIN`, the executable's ancestors,
/// the working directory's ancestors and the source checkout.
pub fn toolchain_share_dir() -> Option<PathBuf> {
    static DIR: OnceLock<Option<PathBuf>> = OnceLock::new();
    DIR.get_or_init(find_share_dir).clone()
}

fn find_share_dir() -> Option<PathBuf> {
    let mut cands: Vec<PathBuf> = Vec::new();
    if let Some(tc) = crate::packs::trusted_env_dir_os(std::env::var_os("FPGAFLOW_TOOLCHAIN")) {
        cands.push(tc.join("share"));
    }
    if let Ok(exe) = std::env::current_exe() {
        for anc in exe.ancestors().skip(1).take(5) {
            cands.push(anc.join("toolchain").join("share"));
            cands.push(anc.join("Resources").join("toolchain").join("share"));
        }
    }
    // A portable release must never search the machine that compiled it.
    #[cfg(debug_assertions)]
    cands.push(Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("toolchain").join("share"));
    cands
        .into_iter()
        .find(|p| ["yosys", "icebox", "trellis", "oxide", "nextpnr"].iter().any(|d| p.join(d).is_dir()))
}

/// Share folders that can hold device data: the toolchain's, then the installed chip database packs.
pub fn share_roots() -> Vec<PathBuf> {
    let mut v: Vec<PathBuf> = toolchain_share_dir().into_iter().collect();
    if let Ok(packs) = crate::chipdb::packs_dir() {
        if packs.is_dir() {
            v.push(packs);
        }
    }
    v
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum TileKind {
    Logic,
    Io,
    Ram,
}

/// Physical tile grid of a device.
#[derive(Clone, Debug, Default)]
pub struct DeviceInfo {
    /// Database name of the die (`1k`, `LFE5U-25F`, ...).
    pub name: String,
    pub width: u32,
    pub height: u32,
    /// True when Y grows upwards (iCE40); false when row 0 is the top edge (ECP5, MachXO, Nexus).
    pub y_up: bool,
    /// Tile types when the database provides them (iCE40).
    pub tiles: HashMap<(u32, u32), TileKind>,
}

enum DeviceRef {
    Ice40 { die: &'static str, is_4k: bool },
    Trellis { name: String, dir: PathBuf },
    Nexus { name: String, dir: PathBuf },
}

/// Map an iCE40 part name (`iCE40HX1K`, `hx1k`, `iCE40UP5K-SG48`) to its chipdb die.
fn ice40_die(device: &str) -> Option<(&'static str, bool)> {
    let d: String = device
        .to_lowercase()
        .chars()
        .filter(|c| c.is_ascii_alphanumeric())
        .collect();
    let ice5 = d.starts_with("ice5");
    let s = d
        .strip_prefix("ice40")
        .or_else(|| d.strip_prefix("ice5"))
        .unwrap_or(&d);
    if ice5 || s.starts_with("u1k") || s.starts_with("u2k") || s.starts_with("u4k") {
        return Some(("u4k", false));
    }
    if s.starts_with("up") {
        return Some(("5k", false));
    }
    if s.starts_with("ul") {
        return Some(("ul1k", false));
    }
    if s.starts_with("lm") {
        return Some(("lm4k", false));
    }
    if s.starts_with("lp") || s.starts_with("hx") {
        let rest = &s[2..];
        if rest.starts_with("384") {
            return Some(("384", false));
        }
        if rest.starts_with("1k") || rest.starts_with("640") {
            return Some(("1k", false));
        }
        if rest.starts_with("4k") {
            return Some(("8k", true));
        }
        if rest.starts_with("8k") {
            return Some(("8k", false));
        }
    }
    None
}

fn subdirs(p: &Path) -> Vec<PathBuf> {
    fs::read_dir(p)
        .map(|rd| rd.flatten().map(|e| e.path()).filter(|p| p.is_dir()).collect())
        .unwrap_or_default()
}

/// Longest database directory name that prefixes `up` (e.g. `LCMXO2-1200HC` -> `LCMXO2-1200`).
fn find_db_device(roots: &[PathBuf], up: &str) -> Option<(String, PathBuf)> {
    let mut best: Option<(String, PathBuf)> = None;
    for root in roots {
        for fam in subdirs(root) {
            for dev in subdirs(&fam) {
                let Some(name) = dev.file_name().map(|n| n.to_string_lossy().to_uppercase()) else {
                    continue;
                };
                if up.starts_with(&name)
                    && dev.join("iodb.json").is_file()
                    && best.as_ref().map(|(b, _)| name.len() > b.len()).unwrap_or(true)
                {
                    best = Some((name, dev));
                }
            }
        }
    }
    best
}

fn resolve_device(share: &Path, device: &str) -> Option<DeviceRef> {
    let device = crate::engine::lattice_parts::machxo_die(device, "").unwrap_or(device);
    let mut up: String = device.trim().to_uppercase().replace([' ', '_'], "");
    if up.is_empty() {
        return None;
    }
    if let Some((die, is_4k)) = ice40_die(device) {
        return Some(DeviceRef::Ice40 { die, is_4k });
    }
    for (a, b) in [("LCMXO3LF-", "LCMXO3-"), ("LCMXO3L-", "LCMXO3-")] {
        if let Some(rest) = up.strip_prefix(a) {
            up = format!("{b}{rest}");
        }
    }
    if up.starts_with("LFE5") || up.starts_with("LCMXO") {
        let (name, dir) = find_db_device(&[share.join("trellis").join("database")], &up)?;
        return Some(DeviceRef::Trellis { name, dir });
    }
    if up.starts_with("LIFCL") || up.starts_with("LFD2NX") || up.starts_with("LFCPNX") || up.starts_with("LFMXO5") {
        let roots = [share.join("oxide"), share.join("oxide").join("database")];
        let (name, dir) = find_db_device(&roots, &up)?;
        return Some(DeviceRef::Nexus { name, dir });
    }
    None
}

fn json_grid(path: &Path, name: &str) -> Option<(u32, u32)> {
    let v: Value = serde_json::from_str(&fs::read_to_string(path).ok()?).ok()?;
    for fam in v.get("families")?.as_object()?.values() {
        let Some(devs) = fam.get("devices").and_then(|d| d.as_object()) else {
            continue;
        };
        for (dn, dv) in devs {
            if dn.eq_ignore_ascii_case(name) {
                let rows = dv.get("max_row")?.as_u64()? as u32 + 1;
                let cols = dv.get("max_col")?.as_u64()? as u32 + 1;
                return Some((cols, rows));
            }
        }
    }
    None
}

/// Device grid from the toolchain databases, or `None` when the device is unknown.
// Xilinx site coordinates use independent numbering for each resource type.
// Use Project X-Ray's common routing grid to align logic, I/O, RAM and DSP.
#[derive(Default)]
struct ArtixGrid {
    info: DeviceInfo,
    sites: HashMap<String, (u32, u32)>,
    pins: HashMap<String, String>,
}

fn artix_grid(device: &str, package: &str) -> Option<ArtixGrid> {
    let die = crate::engine::artix7::die_name(device)?;
    let tc = crate::engine::NativeToolchain::detect(&crate::core::find_repo_root())?;
    let root = crate::engine::artix7::root(&tc)?;
    let db = crate::engine::artix7::fabric_database(&root, &tc.root, device);
    let data = fs::read(db.join(die).join("tilegrid.json")).ok()?;
    let grid: Value = serde_json::from_slice(&data).ok()?;
    let mut result = ArtixGrid::default();
    let info = &mut result.info;
    info.name = die.into();
    for tile in grid.as_object()?.values() {
        let x = u32::try_from(tile["grid_x"].as_u64()?).ok()?;
        let y = u32::try_from(tile["grid_y"].as_u64()?).ok()?;
        info.width = info.width.max(x.checked_add(1)?);
        info.height = info.height.max(y.checked_add(1)?);
        if let Some(sites) = tile["sites"].as_object() {
            for name in sites.keys() {
                result.sites.insert(name.clone(), (x,y));
                let kind = if name.starts_with("SLICE_") {
                    TileKind::Logic
                } else if name.starts_with("IOB_") {
                    TileKind::Io
                } else if name.starts_with("RAMB") {
                    TileKind::Ram
                } else { continue };
                info.tiles.insert((x,y),kind);
            }
        }
    }
    if !package.is_empty() && [device, package].iter().all(|s| s.bytes().all(|b| b.is_ascii_alphanumeric())) {
        let part = crate::engine::artix7::default_part(device, package);
        let path = crate::engine::artix7::package_file(&tc.root, &db, &part).ok()?;
        if let Ok(csv) = fs::read_to_string(path) {
            for line in csv.lines().skip(1) {
                let mut parts = line.split(',');
                if let (Some(pin), Some(site)) = (parts.next(), parts.nth(1)) {
                    result.pins.insert(site.to_owned(), pin.to_owned());
                }
            }
        }
    }
    Some(result)
}

pub fn load_device_info(device: &str) -> Option<DeviceInfo> {
    if let Some(grid) = artix_grid(device, "") {
        return Some(grid.info);
    }
    share_roots().iter().find_map(|r| load_device_info_in(r, device))
}

pub fn load_device_info_in(share: &Path, device: &str) -> Option<DeviceInfo> {
    match resolve_device(share, device)? {
        DeviceRef::Ice40 { die, .. } => {
            let f = fs::File::open(share.join("icebox").join(format!("chipdb-{die}.txt"))).ok()?;
            let mut info = DeviceInfo {
                name: die.to_string(),
                y_up: true,
                ..Default::default()
            };
            for line in BufReader::new(f).lines() {
                let Ok(line) = line else { break };
                if line.starts_with(".logic_tile_bits") || line.starts_with(".net") {
                    break;
                }
                let t: Vec<&str> = line.split_whitespace().collect();
                let xy = || -> Option<(u32, u32)> { Some((t.get(1)?.parse().ok()?, t.get(2)?.parse().ok()?)) };
                match t.first().copied() {
                    Some(".device") => {
                        info.width = t.get(2).and_then(|s| s.parse().ok()).unwrap_or(0);
                        info.height = t.get(3).and_then(|s| s.parse().ok()).unwrap_or(0);
                    }
                    Some(".io_tile") => {
                        if let Some(p) = xy() {
                            info.tiles.insert(p, TileKind::Io);
                        }
                    }
                    Some(".logic_tile") => {
                        if let Some(p) = xy() {
                            info.tiles.insert(p, TileKind::Logic);
                        }
                    }
                    Some(".ramb_tile") | Some(".ramt_tile") => {
                        if let Some(p) = xy() {
                            info.tiles.insert(p, TileKind::Ram);
                        }
                    }
                    _ => {}
                }
            }
            (info.width > 0 && info.height > 0).then_some(info)
        }
        DeviceRef::Trellis { name, .. } => {
            let (w, h) = json_grid(&share.join("trellis").join("database").join("devices.json"), &name)?;
            Some(DeviceInfo { name, width: w, height: h, y_up: false, tiles: HashMap::new() })
        }
        DeviceRef::Nexus { name, .. } => {
            let (w, h) = json_grid(&share.join("oxide").join("devices.json"), &name)
                .or_else(|| json_grid(&share.join("oxide").join("database").join("devices.json"), &name))?;
            Some(DeviceInfo { name, width: w, height: h, y_up: false, tiles: HashMap::new() })
        }
    }
}

#[derive(Clone, Debug, Default)]
pub struct PackagePin {
    pub name: String,
    pub bank: Option<i64>,
    /// Die tile of the pad (iCE40, ECP5, MachXO).
    pub tile: Option<(u32, u32)>,
    /// Pad within the tile: iCE40 `z` index ("0"/"1") or Trellis PIO letter ("A".."D").
    pub site: Option<String>,
    /// Special function (VREF, PCLK, ...) when the database lists one.
    pub function: String,
}

#[derive(Clone, Debug, PartialEq)]
pub enum PackageLayout {
    /// Leaded or QFN package with pins numbered counter-clockwise from pin 1.
    Perimeter { total: usize },
    /// Ball grid; `rows` are the row letters in physical order.
    Grid { rows: Vec<String>, cols: u32 },
    /// Bank-by-pad matrix (e.g. GateMate `IO_<BANK>_<PAD>` sites).
    Banks { rows: Vec<String>, cols: Vec<String> },
}

/// User I/O pins of one package.
#[derive(Clone, Debug)]
pub struct PackageInfo {
    pub package: String,
    pub pins: Vec<PackagePin>,
    pub layout: PackageLayout,
    index: HashMap<String, usize>,
}

impl PackageInfo {
    fn new(package: &str, mut pins: Vec<PackagePin>) -> Self {
        pins.sort_by_cached_key(|p| pin_sort_key(&p.name));
        let layout = package_layout(package, &pins);
        let index = pins
            .iter()
            .enumerate()
            .map(|(i, p)| (p.name.to_uppercase(), i))
            .collect();
        Self { package: package.to_string(), pins, layout, index }
    }

    pub fn pin(&self, name: &str) -> Option<&PackagePin> {
        self.index.get(&name.trim().to_uppercase()).map(|&i| &self.pins[i])
    }

    pub fn has_pin(&self, name: &str) -> bool {
        self.pin(name).is_some()
    }
}

fn pin_sort_key(name: &str) -> (usize, String, u32, String) {
    let letters: String = name.chars().take_while(|c| c.is_ascii_alphabetic()).collect();
    let num: u32 = name[letters.len()..]
        .chars()
        .take_while(|c| c.is_ascii_digit())
        .collect::<String>()
        .parse()
        .unwrap_or(0);
    (letters.len(), letters.to_uppercase(), num, name.to_uppercase())
}

/// JEDEC ball-row letters (I, O, Q, S, X, Z are skipped).
fn jedec_rows() -> Vec<String> {
    let single: Vec<char> = "ABCDEFGHJKLMNPRTUVWY".chars().collect();
    let mut v: Vec<String> = single.iter().map(|c| c.to_string()).collect();
    for a in &single {
        for b in &single {
            v.push(format!("{a}{b}"));
        }
    }
    v
}

fn package_layout(package: &str, pins: &[PackagePin]) -> PackageLayout {
    let numeric = !pins.is_empty() && pins.iter().all(|p| p.name.chars().all(|c| c.is_ascii_digit()));
    if numeric {
        let from_name: usize = package
            .chars()
            .skip_while(|c| !c.is_ascii_digit())
            .take_while(|c| c.is_ascii_digit())
            .collect::<String>()
            .parse()
            .unwrap_or(0);
        let max_pin = pins.iter().filter_map(|p| p.name.parse::<usize>().ok()).max().unwrap_or(0);
        let total = from_name.max(max_pin).max(4);
        return PackageLayout::Perimeter { total: total.div_ceil(4) * 4 };
    }
    if !pins.is_empty() && pins.iter().all(|p| p.name.strip_prefix("IO_").and_then(|s| s.split_once('_')).is_some()) {
        let mut rows: Vec<String> = Vec::new();
        let mut cols: Vec<String> = Vec::new();
        for p in pins {
            if let Some((bank, pad)) = p.name.strip_prefix("IO_").and_then(|s| s.split_once('_')) {
                if !rows.iter().any(|r| r == bank) {
                    rows.push(bank.to_string());
                }
                if !cols.iter().any(|c| c == pad) {
                    cols.push(pad.to_string());
                }
            }
        }
        rows.sort();
        cols.sort_by_cached_key(|c| pin_sort_key(c));
        return PackageLayout::Banks { rows, cols };
    }
    let mut present: Vec<String> = Vec::new();
    let mut cols = 0u32;
    for p in pins {
        let (_, letters, num, _) = pin_sort_key(&p.name);
        cols = cols.max(num);
        if !letters.is_empty() && !present.contains(&letters) {
            present.push(letters);
        }
    }
    present.sort_by_key(|a| (a.len(), a.clone()));
    let seq = jedec_rows();
    let rows = match present.iter().map(|r| seq.iter().position(|s| s == r)).collect::<Option<Vec<_>>>() {
        Some(pos) => {
            let last = pos.iter().copied().max().unwrap_or(0);
            seq[..=last].to_vec()
        }
        None => present,
    };
    PackageLayout::Grid { rows, cols: cols.max(1) }
}

/// User I/O pins of `package` on `device`, from the toolchain databases.
pub fn load_package(device: &str, package: &str) -> Result<PackageInfo, String> {
    if device.to_ascii_uppercase().starts_with("5C") {
        let pins = crate::engine::cyclonev_pins(device, package)?.into_iter()
            .map(|(pin, role)| PackagePin { name: pin.into(), function: role.into(), ..Default::default() })
            .collect();
        return Ok(PackageInfo::new(package, pins));
    }
    if device.to_ascii_uppercase().starts_with("CCGM1") {
        let pins = crate::engine::gatemate_pins(device, package)?.into_iter()
            .map(|(pin, role)| PackagePin { name: pin, function: role, ..Default::default() })
            .collect();
        return Ok(PackageInfo::new(package, pins));
    }
    if device.to_ascii_uppercase().starts_with("GW") {
        let pads = crate::engine::gowin::pins(device,package);
        if pads.is_empty() { return Err(format!("Unknown Gowin package {device} {package}")); }
        let pins = pads.into_iter().filter(|p|!p.reserved()).map(|p| PackagePin {
            name: p.name.into(), bank: p.bank.parse().ok(), function: format!("{} {}",p.site,p.functions),
            ..Default::default()
        }).collect();
        return Ok(PackageInfo::new(package,pins));
    }
    if crate::engine::artix7::die_name(device).is_some() {
        if ![device, package].iter().all(|s| !s.is_empty() && s.bytes().all(|b| b.is_ascii_alphanumeric())) {
            return Err("Select a valid 7-series package.".into());
        }
        let tc = crate::engine::NativeToolchain::detect(&crate::core::find_repo_root())
            .ok_or("Install the LogicRook toolchain to read the package database.")?;
        let root = crate::engine::artix7::root(&tc)
            .ok_or("OpenXC7 is not installed or configured (Settings > Databases & Packs).")?;
        let part = crate::engine::artix7::default_part(device, package);
        let db = crate::engine::artix7::fabric_database(&root, &tc.root, &part);
        let csv = crate::engine::artix7::package_file(&tc.root, &db, &part)?;
        let pins = crate::engine::artix7::package_pins(&csv)?.into_iter()
            .map(|(name, bank, function)| PackagePin {
                name, bank: bank.parse().ok(), function, ..Default::default()
            }).collect();
        return Ok(PackageInfo::new(package, pins));
    }
    let roots = share_roots();
    let mut last = Err("The chip database for this device is not installed (Settings > Chip databases).".to_string());
    for r in &roots {
        last = load_package_in(r, device, package);
        if last.is_ok() {
            break;
        }
    }
    last
}

pub fn load_package_in(share: &Path, device: &str, package: &str) -> Result<PackageInfo, String> {
    let pkg = package.trim();
    if device.trim().is_empty() || pkg.is_empty() {
        return Err("Select a device and package to load its pins.".into());
    }
    let unknown = || format!("No package data for {device}.");
    let die = crate::engine::lattice_parts::machxo_die(device, pkg).unwrap_or(device);
    match resolve_device(share, die).ok_or_else(unknown)? {
        DeviceRef::Ice40 { die, is_4k } => {
            let f = fs::File::open(share.join("icebox").join(format!("chipdb-{die}.txt")))
                .map_err(|_| "The iCE40 device database is missing from the toolchain.".to_string())?;
            let want = pkg.to_lowercase();
            let mut sections: BTreeMap<String, Vec<PackagePin>> = BTreeMap::new();
            let mut cur: Option<String> = None;
            for line in BufReader::new(f).lines() {
                let Ok(line) = line else { break };
                let t = line.trim();
                if let Some(rest) = t.strip_prefix(".pins ") {
                    cur = Some(rest.trim().to_lowercase());
                    continue;
                }
                if t.starts_with('.') {
                    if !sections.is_empty() {
                        break;
                    }
                    cur = None;
                    continue;
                }
                let Some(sec) = &cur else { continue };
                let tok: Vec<&str> = t.split_whitespace().collect();
                if tok.len() >= 4 {
                    let tile = match (tok[1].parse::<u32>(), tok[2].parse::<u32>()) {
                        (Ok(x), Ok(y)) => Some((x, y)),
                        _ => None,
                    };
                    sections.entry(sec.clone()).or_default().push(PackagePin {
                        name: tok[0].to_string(),
                        tile,
                        site: Some(tok[3].to_string()),
                        ..Default::default()
                    });
                }
            }
            let key4 = format!("{want}:4k");
            let lookup = if is_4k { &key4 } else { &want };
            if !sections.contains_key(lookup) {
                for (pin, x, y, z) in crate::engine::lattice_parts::extra_ice40_pins(die, lookup) {
                    sections.entry(lookup.clone()).or_default().push(PackagePin {
                        name: pin.into(),
                        tile: Some((x, y)),
                        site: Some(z.to_string()),
                        ..Default::default()
                    });
                }
            }
            let pins = if is_4k && sections.contains_key(&key4) {
                sections.remove(&key4)
            } else {
                sections.remove(&want)
            };
            match pins {
                Some(p) => Ok(PackageInfo::new(pkg, p)),
                None => Err(format!(
                    "Package {} is not available for this device (available: {}).",
                    pkg.to_uppercase(),
                    sections
                        .keys()
                        .filter(|k| !k.contains(':'))
                        .map(|k| k.to_uppercase())
                        .collect::<Vec<_>>()
                        .join(", ")
                )),
            }
        }
        DeviceRef::Trellis { dir, .. } => {
            let txt = fs::read_to_string(dir.join("iodb.json")).map_err(|_| unknown())?;
            let v: Value = serde_json::from_str(&txt).map_err(|_| unknown())?;
            let mut meta: HashMap<(u64, u64, String), (Option<i64>, String)> = HashMap::new();
            for m in v.get("pio_metadata").and_then(|m| m.as_array()).into_iter().flatten() {
                if let (Some(c), Some(r), Some(pio)) = (
                    m.get("col").and_then(|x| x.as_u64()),
                    m.get("row").and_then(|x| x.as_u64()),
                    m.get("pio").and_then(|x| x.as_str()),
                ) {
                    let func = m.get("function").and_then(|f| f.as_str()).unwrap_or("").to_string();
                    meta.insert((c, r, pio.to_string()), (m.get("bank").and_then(|b| b.as_i64()), func));
                }
            }
            let pkgs = v.get("packages").and_then(|p| p.as_object()).ok_or_else(unknown)?;
            let Some((pname, pobj)) = pkgs.iter().find(|(k, _)| k.eq_ignore_ascii_case(pkg)) else {
                let mut names: Vec<&String> = pkgs.keys().collect();
                names.sort();
                return Err(format!(
                    "Package {} is not available for this device (available: {}).",
                    pkg.to_uppercase(),
                    names.iter().map(|s| s.as_str()).collect::<Vec<_>>().join(", ")
                ));
            };
            let mut pins = Vec::new();
            for (name, pv) in pobj.as_object().into_iter().flatten() {
                let col = pv.get("col").and_then(|x| x.as_u64());
                let row = pv.get("row").and_then(|x| x.as_u64());
                let pio = pv.get("pio").and_then(|x| x.as_str()).map(|s| s.to_string());
                let (bank, function) = match (col, row, &pio) {
                    (Some(c), Some(r), Some(p)) => meta.get(&(c, r, p.clone())).cloned().unwrap_or((None, String::new())),
                    _ => (None, String::new()),
                };
                pins.push(PackagePin {
                    name: name.clone(),
                    bank,
                    tile: col.zip(row).map(|(c, r)| (c as u32, r as u32)),
                    site: pio,
                    function,
                });
            }
            Ok(PackageInfo::new(pname, pins))
        }
        DeviceRef::Nexus { dir, .. } => {
            let txt = fs::read_to_string(dir.join("iodb.json")).map_err(|_| unknown())?;
            let v: Value = serde_json::from_str(&txt).map_err(|_| unknown())?;
            let pkgs: Vec<String> = v
                .get("packages")
                .and_then(|p| p.as_array())
                .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                .unwrap_or_default();
            let Some(idx) = pkgs.iter().position(|k| k.eq_ignore_ascii_case(pkg)) else {
                return Err(format!(
                    "Package {} is not available for this device (available: {}).",
                    pkg.to_uppercase(),
                    pkgs.join(", ")
                ));
            };
            let mut pins = Vec::new();
            for pad in v.get("pads").and_then(|p| p.as_array()).into_iter().flatten() {
                let Some(name) = pad.get("pins").and_then(|p| p.get(idx)).and_then(|p| p.as_str()) else {
                    continue;
                };
                if name == "-" || name.is_empty() {
                    continue;
                }
                let function = pad
                    .get("func")
                    .and_then(|f| f.as_array())
                    .map(|a| a.iter().filter_map(|x| x.as_str()).collect::<Vec<_>>().join(", "))
                    .unwrap_or_default();
                pins.push(PackagePin {
                    name: name.to_string(),
                    bank: pad.get("bank").and_then(|b| b.as_i64()),
                    function,
                    ..Default::default()
                });
            }
            Ok(PackageInfo::new(&pkgs[idx], pins))
        }
    }
}

// =============================================================================================
// Critical path reports (nextpnr log)
// =============================================================================================

#[derive(Clone, Debug, Default, PartialEq)]
pub struct CritHop {
    /// `clk-to-q`, `routing`, `logic`, `setup`, `source`, ... (empty for older nextpnr logs).
    pub kind: String,
    pub incr_ns: f64,
    pub total_ns: f64,
    pub source: Option<String>,
    pub net: Option<String>,
    pub sink: Option<String>,
    pub from: Option<(u32, u32)>,
    pub to: Option<(u32, u32)>,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct CritReport {
    /// Text after "Critical path report for", e.g. `clock 'clk' (posedge -> posedge)`.
    pub title: String,
    pub clock_to_clock: bool,
    pub hops: Vec<CritHop>,
    pub logic_ns: f64,
    pub routing_ns: f64,
}

impl CritReport {
    pub fn total_ns(&self) -> f64 {
        if self.logic_ns + self.routing_ns > 0.0 {
            self.logic_ns + self.routing_ns
        } else {
            self.hops.last().map(|h| h.total_ns).unwrap_or(0.0)
        }
    }

    /// Short label: `clk` for clock reports, `<async> → clk` for cross-domain paths.
    pub fn short_label(&self) -> String {
        let quoted: Vec<String> = self
            .title
            .split('\'')
            .skip(1)
            .step_by(2)
            .map(clean_clock_name)
            .collect();
        if quoted.is_empty() {
            return self.title.clone();
        }
        if self.clock_to_clock {
            quoted[0].clone()
        } else {
            quoted.join(" → ")
        }
    }

    pub fn nets(&self) -> impl Iterator<Item = &str> {
        self.hops.iter().filter_map(|h| h.net.as_deref())
    }
}

fn clean_clock_name(s: &str) -> String {
    let s = s.trim();
    let s = s.strip_prefix("posedge ").or_else(|| s.strip_prefix("negedge ")).unwrap_or(s);
    match s.split('$').next() {
        Some(head) if !head.is_empty() => head.to_string(),
        _ => s.to_string(),
    }
}

fn parse_paren_xy(s: &str) -> Option<(u32, u32)> {
    let inner = s.trim().strip_prefix('(')?.strip_suffix(')')?;
    let (a, b) = inner.split_once(',')?;
    Some((a.trim().parse().ok()?, b.trim().parse().ok()?))
}

fn parse_logic_routing(line: &str) -> Option<(f64, f64)> {
    let (l, r) = line.split_once(" ns logic,")?;
    let logic = l.split_whitespace().last()?.parse().ok()?;
    let routing = r.trim().strip_suffix("ns routing")?.trim().parse().ok()?;
    Some((logic, routing))
}

/// Split a nextpnr log into its critical path reports. Each report starts with
/// "Critical path report for ..." and ends with "X ns logic, Y ns routing". When the log holds
/// several runs, the last report for each title wins.
pub fn parse_critical_paths(log: &str) -> Vec<CritReport> {
    let mut out: Vec<CritReport> = Vec::new();
    let mut cur: Option<CritReport> = None;
    let finish = |r: CritReport, out: &mut Vec<CritReport>| {
        if let Some(pos) = out.iter().position(|o| o.title == r.title) {
            out[pos] = r;
        } else {
            out.push(r);
        }
    };
    for raw in log.lines() {
        let line = raw.trim_end();
        let body = line
            .trim_start()
            .strip_prefix("Info:")
            .or_else(|| line.trim_start().strip_prefix("Warning:"))
            .unwrap_or(line)
            .trim();
        if let Some(idx) = body.find("Critical path report for ") {
            if let Some(r) = cur.take() {
                finish(r, &mut out);
            }
            let title = body[idx + "Critical path report for ".len()..].trim().trim_end_matches(':').to_string();
            cur = Some(CritReport {
                clock_to_clock: title.starts_with("clock"),
                title,
                ..Default::default()
            });
            continue;
        }
        let Some(rep) = cur.as_mut() else { continue };
        if let Some((l, r)) = parse_logic_routing(body) {
            rep.logic_ns = l;
            rep.routing_ns = r;
            if let Some(r) = cur.take() {
                finish(r, &mut out);
            }
            continue;
        }
        if body.contains("Max frequency for") || body.starts_with("Slack histogram") || body.contains("Total path delay") {
            if let Some(r) = cur.take() {
                finish(r, &mut out);
            }
            continue;
        }
        let toks: Vec<&str> = body.split_whitespace().collect();
        let Some(kw) = toks.iter().position(|t| matches!(*t, "Source" | "Net" | "Sink")) else {
            continue;
        };
        let nums: Vec<f64> = toks[..kw].iter().filter_map(|t| t.parse::<f64>().ok()).collect();
        if nums.len() >= 2 {
            let kind = toks[..kw]
                .iter()
                .filter(|t| t.parse::<f64>().is_err() && **t != "ns")
                .copied()
                .collect::<Vec<_>>()
                .join(" ");
            rep.hops.push(CritHop {
                kind,
                incr_ns: nums[0],
                total_ns: nums[1],
                ..Default::default()
            });
        }
        let Some(hop) = rep.hops.last_mut() else { continue };
        let Some(name) = toks.get(kw + 1).map(|s| s.to_string()) else { continue };
        match toks[kw] {
            "Source" => hop.source = Some(name),
            "Sink" => hop.sink = Some(name),
            _ => {
                hop.net = Some(name);
                let rest = &toks[kw + 2..];
                if let Some(arrow) = rest.iter().position(|t| *t == "->") {
                    hop.from = rest.get(..arrow).and_then(|s| parse_paren_xy(&s.concat()));
                    hop.to = rest.get(arrow + 1).and_then(|s| parse_paren_xy(s));
                }
            }
        }
    }
    if let Some(r) = cur.take() {
        if !r.hops.is_empty() {
            finish(r, &mut out);
        }
    }
    out
}

// =============================================================================================
// HDL port extraction
// =============================================================================================

#[derive(Clone, Debug, PartialEq)]
enum Tok {
    Id(String),
    Num(String),
    P(char),
}

impl Tok {
    fn is_id(&self, s: &str) -> bool {
        matches!(self, Tok::Id(x) if x == s)
    }
    fn is_p(&self, c: char) -> bool {
        matches!(self, Tok::P(x) if *x == c)
    }
}

const SKIP_DIRECTIVES: &[&str] = &[
    "define", "undef", "include", "timescale", "ifdef", "ifndef", "elsif", "else", "endif",
    "default_nettype", "resetall", "celldefine", "endcelldefine", "line", "pragma", "unconnected_drive",
    "nounconnected_drive", "begin_keywords", "end_keywords",
];

/// Tokenize Verilog/SystemVerilog (comments, attributes and strings removed). Returns tokens and
/// `` `define `` values.
fn vlog_tokens(src: &str) -> (Vec<Tok>, HashMap<String, String>) {
    let b: Vec<char> = src.chars().collect();
    let n = b.len();
    let mut i = 0;
    let mut out = Vec::new();
    let mut defines = HashMap::new();
    let ident = |i: &mut usize| -> String {
        let s = *i;
        while *i < n && (b[*i].is_ascii_alphanumeric() || b[*i] == '_' || b[*i] == '$') {
            *i += 1;
        }
        b[s..*i].iter().collect()
    };
    while i < n {
        let c = b[i];
        if c.is_whitespace() {
            i += 1;
        } else if c == '/' && i + 1 < n && b[i + 1] == '/' {
            while i < n && b[i] != '\n' {
                i += 1;
            }
        } else if c == '/' && i + 1 < n && b[i + 1] == '*' {
            i += 2;
            while i + 1 < n && !(b[i] == '*' && b[i + 1] == '/') {
                i += 1;
            }
            i += 2;
        } else if c == '(' && i + 2 < n && b[i + 1] == '*' && b[i + 2] != ')' {
            i += 2;
            while i + 1 < n && !(b[i] == '*' && b[i + 1] == ')') {
                i += 1;
            }
            i += 2;
        } else if c == '"' {
            i += 1;
            while i < n && b[i] != '"' {
                if b[i] == '\\' {
                    i += 1;
                }
                i += 1;
            }
            i += 1;
            out.push(Tok::Num("0".into()));
        } else if c == '`' {
            i += 1;
            let name = ident(&mut i);
            if SKIP_DIRECTIVES.contains(&name.as_str()) {
                let s = i;
                while i < n && b[i] != '\n' {
                    i += 1;
                }
                if name == "define" {
                    let rest: String = b[s..i].iter().collect();
                    let rest = rest.trim();
                    let mut parts = rest.splitn(2, char::is_whitespace);
                    if let Some(k) = parts.next() {
                        defines.insert(k.to_string(), parts.next().unwrap_or("").trim().to_string());
                    }
                }
            } else {
                out.push(Tok::Id(format!("`{name}")));
            }
        } else if c.is_ascii_alphabetic() || c == '_' || c == '$' {
            out.push(Tok::Id(ident(&mut i)));
        } else if c == '\\' {
            let s = i + 1;
            i += 1;
            while i < n && !b[i].is_whitespace() {
                i += 1;
            }
            out.push(Tok::Id(b[s..i].iter().collect()));
        } else if c.is_ascii_digit() || (c == '\'' && i + 1 < n && "sSdDhHbBoO".contains(b[i + 1])) {
            let s = i;
            while i < n && (b[i].is_ascii_digit() || b[i] == '_') {
                i += 1;
            }
            if i < n && b[i] == '\'' {
                i += 1;
                if i < n && (b[i] == 's' || b[i] == 'S') {
                    i += 1;
                }
                if i < n {
                    i += 1; // base character
                }
                while i < n && (b[i].is_ascii_hexdigit() || "xXzZ_?".contains(b[i])) {
                    i += 1;
                }
            }
            out.push(Tok::Num(b[s..i].iter().collect()));
        } else {
            out.push(Tok::P(c));
            i += 1;
        }
    }
    (out, defines)
}

fn parse_vnum(s: &str) -> Option<i64> {
    let s: String = s.chars().filter(|c| *c != '_').collect();
    if let Some((_, rest)) = s.split_once('\'') {
        let rest = rest.trim_start_matches(['s', 'S']);
        let mut ch = rest.chars();
        let radix = match ch.next()?.to_ascii_lowercase() {
            'd' => 10,
            'h' => 16,
            'b' => 2,
            'o' => 8,
            _ => return None,
        };
        i64::from_str_radix(ch.as_str(), radix).ok()
    } else {
        s.parse().ok()
    }
}

struct Eval<'a> {
    t: &'a [Tok],
    pos: usize,
    params: &'a HashMap<String, i64>,
    defines: &'a HashMap<String, String>,
    depth: u8,
}

impl Eval<'_> {
    fn peek(&self) -> Option<&Tok> {
        self.t.get(self.pos)
    }
    fn peek2(&self) -> Option<&Tok> {
        self.t.get(self.pos + 1)
    }
    fn expr(&mut self) -> Option<i64> {
        let c = self.shift()?;
        if self.peek().is_some_and(|t| t.is_p('?')) {
            self.pos += 1;
            let a = self.expr()?;
            if !self.peek().is_some_and(|t| t.is_p(':')) {
                return None;
            }
            self.pos += 1;
            let b = self.expr()?;
            return Some(if c != 0 { a } else { b });
        }
        Some(c)
    }
    fn shift(&mut self) -> Option<i64> {
        let mut v = self.add()?;
        loop {
            match (self.peek(), self.peek2()) {
                (Some(Tok::P('<')), Some(Tok::P('<'))) => {
                    self.pos += 2;
                    v = v.checked_shl(self.add()? as u32)?;
                }
                (Some(Tok::P('>')), Some(Tok::P('>'))) => {
                    self.pos += 2;
                    v = v.checked_shr(self.add()? as u32)?;
                }
                _ => return Some(v),
            }
        }
    }
    fn add(&mut self) -> Option<i64> {
        let mut v = self.mul()?;
        loop {
            match self.peek() {
                Some(Tok::P('+')) => {
                    self.pos += 1;
                    v = v.checked_add(self.mul()?)?;
                }
                Some(Tok::P('-')) => {
                    self.pos += 1;
                    v = v.checked_sub(self.mul()?)?;
                }
                _ => return Some(v),
            }
        }
    }
    fn mul(&mut self) -> Option<i64> {
        let mut v = self.unary()?;
        loop {
            match (self.peek(), self.peek2()) {
                (Some(Tok::P('*')), Some(Tok::P('*'))) => {
                    self.pos += 2;
                    v = v.checked_pow(self.unary()?.try_into().ok()?)?;
                }
                (Some(Tok::P('*')), _) => {
                    self.pos += 1;
                    v = v.checked_mul(self.unary()?)?;
                }
                (Some(Tok::P('/')), _) => {
                    self.pos += 1;
                    v = v.checked_div(self.unary()?)?;
                }
                (Some(Tok::P('%')), _) => {
                    self.pos += 1;
                    v = v.checked_rem(self.unary()?)?;
                }
                _ => return Some(v),
            }
        }
    }
    fn unary(&mut self) -> Option<i64> {
        match self.peek()? {
            Tok::P('-') => {
                self.pos += 1;
                Some(-self.unary()?)
            }
            Tok::P('+') => {
                self.pos += 1;
                self.unary()
            }
            _ => self.primary(),
        }
    }
    fn primary(&mut self) -> Option<i64> {
        let t = self.peek()?.clone();
        self.pos += 1;
        match t {
            Tok::Num(s) => parse_vnum(&s),
            Tok::P('(') => {
                let v = self.expr()?;
                if self.peek().is_some_and(|t| t.is_p(')')) {
                    self.pos += 1;
                }
                Some(v)
            }
            Tok::Id(name) if name == "$clog2" => {
                if !self.peek().is_some_and(|t| t.is_p('(')) {
                    return None;
                }
                self.pos += 1;
                let v = self.expr()?;
                self.pos += 1;
                let mut r = 0i64;
                while (1i64 << r) < v {
                    r += 1;
                }
                Some(r)
            }
            Tok::Id(name) => {
                if let Some(m) = name.strip_prefix('`') {
                    if self.depth > 8 {
                        return None;
                    }
                    let (toks, _) = vlog_tokens(self.defines.get(m)?);
                    let mut e = Eval { t: &toks, pos: 0, params: self.params, defines: self.defines, depth: self.depth + 1 };
                    e.expr()
                } else {
                    self.params.get(&name).copied().or_else(|| self.params.get(&name.to_lowercase()).copied())
                }
            }
            _ => None,
        }
    }
}

fn eval_tokens(t: &[Tok], params: &HashMap<String, i64>, defines: &HashMap<String, String>) -> Option<i64> {
    if t.is_empty() {
        return None;
    }
    let mut e = Eval { t, pos: 0, params, defines, depth: 0 };
    let v = e.expr()?;
    (e.pos == t.len()).then_some(v)
}

/// Split at `sep` outside (), [] and {}.
fn split_top(t: &[Tok], sep: char) -> Vec<&[Tok]> {
    let mut out = Vec::new();
    let mut depth = 0i32;
    let mut start = 0;
    for (i, tok) in t.iter().enumerate() {
        match tok {
            Tok::P('(') | Tok::P('[') | Tok::P('{') => depth += 1,
            Tok::P(')') | Tok::P(']') | Tok::P('}') => depth -= 1,
            Tok::P(c) if *c == sep && depth == 0 => {
                out.push(&t[start..i]);
                start = i + 1;
            }
            _ => {}
        }
    }
    out.push(&t[start..]);
    out.retain(|s| !s.is_empty());
    out
}

/// Index of the token closing the bracket opened at `open`.
fn matching(t: &[Tok], open: usize) -> Option<usize> {
    let (o, c) = match t.get(open)? {
        Tok::P('(') => ('(', ')'),
        Tok::P('[') => ('[', ']'),
        Tok::P('{') => ('{', '}'),
        _ => return None,
    };
    let mut depth = 0;
    for (i, tok) in t.iter().enumerate().skip(open) {
        if tok.is_p(o) {
            depth += 1;
        } else if tok.is_p(c) {
            depth -= 1;
            if depth == 0 {
                return Some(i);
            }
        }
    }
    None
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub enum PortDir {
    #[default]
    In,
    Out,
    InOut,
}

impl PortDir {
    pub fn label(self) -> &'static str {
        match self {
            PortDir::In => "IN",
            PortDir::Out => "OUT",
            PortDir::InOut => "INOUT",
        }
    }
    fn from_kw(s: &str) -> Option<Self> {
        match s.to_ascii_lowercase().as_str() {
            "input" | "in" => Some(PortDir::In),
            "output" | "out" | "buffer" => Some(PortDir::Out),
            "inout" => Some(PortDir::InOut),
            _ => None,
        }
    }
}

/// Statically known or unresolved width of an HDL port.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PortWidth {
    /// Declared without a vector range (e.g. `input wire clk`, `std_logic`).
    Scalar,
    /// Declared with a statically evaluated range; stores the true bit count even above 1024.
    Known(u64),
    /// Declared with a vector range (e.g. `[WIDTH-1:0]`) whose bounds could not be evaluated.
    Unresolved,
}

#[derive(Clone, Debug, PartialEq, Default)]
pub struct HdlPort {
    pub name: String,
    pub dir: PortDir,
    /// `Some((msb, lsb))` for vectors with statically evaluated bounds.
    pub range: Option<(i64, i64)>,
    /// True when a vector range was present in source but could not be statically evaluated.
    pub unresolved_range: bool,
}

impl HdlPort {
    pub fn width_info(&self) -> PortWidth {
        if self.unresolved_range {
            PortWidth::Unresolved
        } else if let Some((a, b)) = self.range {
            PortWidth::Known(a.abs_diff(b).saturating_add(1))
        } else {
            PortWidth::Scalar
        }
    }
}

#[derive(Clone, Debug, Default)]
pub struct HdlModule {
    pub name: String,
    pub ports: Vec<HdlPort>,
    /// Names of modules/entities instantiated inside this one.
    pub instances: Vec<String>,
}

type RangeToks = (Vec<Tok>, Vec<Tok>);

const VLOG_TYPES: &[&str] = &[
    "wire", "reg", "logic", "signed", "unsigned", "var", "tri", "wand", "wor", "bit", "byte", "int",
    "integer", "shortint", "longint", "supply0", "supply1", "uwire", "tri0", "tri1", "const",
];

const VLOG_KEYWORDS: &[&str] = &[
    "always", "always_ff", "always_comb", "always_latch", "assign", "initial", "begin", "end", "if", "else",
    "case", "casez", "casex", "endcase", "for", "while", "generate", "endgenerate", "genvar", "function",
    "endfunction", "task", "endtask", "wire", "reg", "logic", "integer", "parameter", "localparam", "input",
    "output", "inout", "assert", "property", "typedef", "struct", "enum", "default", "return", "posedge",
    "negedge", "or", "and", "not", "buf", "defparam", "specify", "endspecify", "import", "export", "module",
    "endmodule", "interface", "package", "bit", "int", "var", "automatic", "static", "unique", "priority",
];

/// Direction, packed range and name of one declaration item (`input wire [7:0] din = 0`).
fn parse_decl_item(item: &[Tok]) -> (Option<PortDir>, Option<RangeToks>, Option<String>) {
    let mut dir = None;
    let mut range = None;
    let mut name: Option<String> = None;
    let mut j = 0;
    while j < item.len() {
        match &item[j] {
            Tok::Id(s) if PortDir::from_kw(s).is_some() && name.is_none() && dir.is_none() => {
                dir = PortDir::from_kw(s);
            }
            Tok::Id(s) if VLOG_TYPES.contains(&s.as_str()) => {}
            Tok::P('[') => {
                let Some(close) = matching(item, j) else { break };
                if name.is_some() {
                    break; // unpacked dimension
                }
                let inner = &item[j + 1..close];
                let parts = split_top(inner, ':');
                if parts.len() == 2 && range.is_none() {
                    range = Some((parts[0].to_vec(), parts[1].to_vec()));
                }
                j = close;
            }
            Tok::P('=') => break,
            Tok::P('.') => return (dir, range, None),
            Tok::P('#') | Tok::P('(') => break,
            Tok::Id(s) => name = Some(s.clone()),
            _ => {}
        }
        j += 1;
    }
    (dir, range, name)
}

fn parse_param_assigns(t: &[Tok], params: &mut HashMap<String, i64>, defines: &HashMap<String, String>) {
    for item in split_top(t, ',') {
        if let Some(eq) = item.iter().position(|x| x.is_p('=')) {
            if let Some(Tok::Id(name)) = item[..eq].iter().rev().find(|x| matches!(x, Tok::Id(_))) {
                if let Some(v) = eval_tokens(&item[eq + 1..], params, defines) {
                    params.insert(name.clone(), v);
                }
            }
        }
    }
}

/// Parse every module header and its port/parameter declarations in a Verilog/SV source.
pub fn parse_verilog_modules(src: &str) -> Vec<HdlModule> {
    let (t, defines) = vlog_tokens(src);
    let mut out = Vec::new();
    let mut i = 0;
    while i < t.len() {
        if !(t[i].is_id("module") || t[i].is_id("macromodule")) {
            i += 1;
            continue;
        }
        i += 1;
        let Some(Tok::Id(name)) = t.get(i).cloned() else { continue };
        i += 1;
        let mut params: HashMap<String, i64> = HashMap::new();
        // SV package imports in the header
        while t.get(i).is_some_and(|x| x.is_id("import")) {
            while i < t.len() && !t[i].is_p(';') {
                i += 1;
            }
            i += 1;
        }
        if t.get(i).is_some_and(|x| x.is_p('#')) && t.get(i + 1).is_some_and(|x| x.is_p('(')) {
            if let Some(close) = matching(&t, i + 1) {
                let inner: Vec<Tok> = t[i + 2..close]
                    .iter()
                    .filter(|x| !x.is_id("parameter") && !x.is_id("localparam"))
                    .cloned()
                    .collect();
                parse_param_assigns(&inner, &mut params, &defines);
                i = close + 1;
            }
        }
        let mut header: &[Tok] = &[];
        if t.get(i).is_some_and(|x| x.is_p('(')) {
            if let Some(close) = matching(&t, i) {
                header = &t[i + 1..close];
                i = close + 1;
            }
        }
        let body_start = i;
        let mut body_end = body_start;
        while body_end < t.len() && !t[body_end].is_id("endmodule") {
            body_end += 1;
        }
        // Drop function and task bodies (their `input` declarations are not ports).
        let mut body: Vec<Tok> = Vec::new();
        let mut skip_until: Option<&str> = None;
        for tok in &t[body_start..body_end] {
            if let Some(end) = skip_until {
                if tok.is_id(end) {
                    skip_until = None;
                    body.push(Tok::P(';'));
                }
                continue;
            }
            if tok.is_id("function") {
                skip_until = Some("endfunction");
                continue;
            }
            if tok.is_id("task") {
                skip_until = Some("endtask");
                continue;
            }
            body.push(tok.clone());
        }
        i = body_end + 1;

        // Header ports
        let mut raw: Vec<(String, PortDir, Option<RangeToks>)> = Vec::new();
        let mut order: Vec<String> = Vec::new();
        let mut ansi = false;
        let mut cur_dir = PortDir::In;
        let mut cur_range: Option<RangeToks> = None;
        for item in split_top(header, ',') {
            let (dir, range, pname) = parse_decl_item(item);
            if let Some(d) = dir {
                ansi = true;
                cur_dir = d;
                cur_range = range;
            } else if ansi && range.is_some() {
                cur_range = range;
            }
            let Some(pname) = pname else { continue };
            if ansi {
                raw.push((pname, cur_dir, cur_range.clone()));
            } else {
                order.push(pname);
            }
        }

        // Body: parameters, port declarations, instances
        let mut decls: HashMap<String, (PortDir, Option<RangeToks>)> = HashMap::new();
        let mut instances = Vec::new();
        for stmt in split_top(&body, ';') {
            let Some(first) = stmt.first() else { continue };
            if first.is_id("parameter") || first.is_id("localparam") {
                parse_param_assigns(&stmt[1..], &mut params, &defines);
                continue;
            }
            if let Tok::Id(kw) = first {
                if PortDir::from_kw(kw).is_some() && kw != "in" && kw != "out" && kw != "buffer" {
                    let items = split_top(stmt, ',');
                    let (dir, range, _) = parse_decl_item(items[0]);
                    let dir = dir.unwrap_or_default();
                    for item in items {
                        if let (_, _, Some(n)) = parse_decl_item(item) {
                            decls.insert(n, (dir, range.clone()));
                        }
                    }
                    continue;
                }
            }
            for k in 0..stmt.len() {
                let Tok::Id(m) = &stmt[k] else { continue };
                if VLOG_KEYWORDS.contains(&m.as_str()) || m.starts_with('$') || m.starts_with('`') {
                    continue;
                }
                let lead_ok = k == 0
                    || stmt[k - 1].is_id("begin")
                    || stmt[k - 1].is_id("else")
                    || stmt[k - 1].is_id("generate")
                    || stmt[k - 1].is_id("end")
                    || stmt[k - 1].is_p(')')
                    || (k >= 2 && stmt[k - 2].is_p(':'));
                if !lead_ok {
                    continue;
                }
                let mut j = k + 1;
                if stmt.get(j).is_some_and(|x| x.is_p('#')) {
                    match matching(stmt, j + 1) {
                        Some(c) => j = c + 1,
                        None => continue,
                    }
                }
                if matches!(stmt.get(j), Some(Tok::Id(_))) && stmt.get(j + 1).is_some_and(|x| x.is_p('(') || x.is_p('[')) {
                    if !instances.contains(m) {
                        instances.push(m.clone());
                    }
                    break;
                }
            }
        }
        if !ansi {
            for n in order {
                if let Some((d, r)) = decls.get(&n) {
                    raw.push((n, *d, r.clone()));
                }
            }
        }
        let ports = raw
            .into_iter()
            .map(|(n, dir, r)| {
                let (range, unresolved_range) = match r {
                    Some((a, b)) => match (eval_tokens(&a, &params, &defines), eval_tokens(&b, &params, &defines)) {
                        (Some(va), Some(vb)) => (Some((va, vb)), false),
                        _ => (None, true),
                    },
                    None => (None, false),
                };
                HdlPort {
                    name: n,
                    dir,
                    range,
                    unresolved_range,
                }
            })
            .collect();
        out.push(HdlModule { name, ports, instances });
    }
    out
}

/// Parse VHDL entities (ports and generics) and the entities/components instantiated in the file.
pub fn parse_vhdl_entities(src: &str) -> Vec<HdlModule> {
    let clean: String = src
        .lines()
        .map(|l| match l.find("--") {
            Some(i) => &l[..i],
            None => l,
        })
        .collect::<Vec<_>>()
        .join("\n")
        .to_lowercase();
    let (t, defines) = vlog_tokens(&clean);
    let mut ents: Vec<HdlModule> = Vec::new();
    let mut instances: Vec<String> = Vec::new();
    let mut i = 0;
    while i < t.len() {
        // label : entity work.name | label : name port/generic map | label : component name
        if t[i].is_p(':') && i > 0 {
            match (t.get(i + 1), t.get(i + 2), t.get(i + 3), t.get(i + 4)) {
                (Some(e), Some(Tok::Id(_)), Some(dot), Some(Tok::Id(n))) if e.is_id("entity") && dot.is_p('.') => {
                    instances.push(n.clone());
                }
                (Some(c), Some(Tok::Id(n)), _, _) if c.is_id("component") => instances.push(n.clone()),
                (Some(Tok::Id(n)), Some(m), Some(map), _)
                    if (m.is_id("port") || m.is_id("generic")) && map.is_id("map") =>
                {
                    instances.push(n.clone())
                }
                _ => {}
            }
        }
        if !(t[i].is_id("entity") && t.get(i + 2).is_some_and(|x| x.is_id("is"))) {
            i += 1;
            continue;
        }
        let Some(Tok::Id(name)) = t.get(i + 1).cloned() else {
            i += 1;
            continue;
        };
        i += 3;
        let mut params: HashMap<String, i64> = HashMap::new();
        let mut ports = Vec::new();
        while i < t.len() && !t[i].is_id("end") {
            let is_generic = t[i].is_id("generic");
            let is_port = t[i].is_id("port");
            if (is_generic || is_port) && t.get(i + 1).is_some_and(|x| x.is_p('(')) {
                let Some(close) = matching(&t, i + 1) else { break };
                for item in split_top(&t[i + 2..close], ';') {
                    let Some(colon) = item.iter().position(|x| x.is_p(':')) else { continue };
                    let names: Vec<String> = item[..colon]
                        .iter()
                        .filter_map(|x| if let Tok::Id(s) = x { Some(s.clone()) } else { None })
                        .collect();
                    let rhs = &item[colon + 1..];
                    if is_generic {
                        if let Some(eq) = rhs.windows(2).position(|w| w[0].is_p(':') && w[1].is_p('=')) {
                            if let Some(v) = eval_tokens(&rhs[eq + 2..], &params, &defines) {
                                for n in &names {
                                    params.insert(n.clone(), v);
                                }
                            }
                        }
                        continue;
                    }
                    let Some(Tok::Id(d)) = rhs.first() else { continue };
                    let Some(dir) = PortDir::from_kw(d) else { continue };
                    let mut range = None;
                    let mut unresolved_range = false;
                    if let Some(lp) = rhs.iter().position(|x| x.is_p('(')) {
                        if let Some(rp) = matching(rhs, lp) {
                            let inner = &rhs[lp + 1..rp];
                            if let Some(k) = inner.iter().position(|x| x.is_id("downto") || x.is_id("to")) {
                                if let (Some(a), Some(b)) = (
                                    eval_tokens(&inner[..k], &params, &defines),
                                    eval_tokens(&inner[k + 1..], &params, &defines),
                                ) {
                                    range = Some((a, b));
                                } else {
                                    unresolved_range = true;
                                }
                            }
                        }
                    }
                    for n in names {
                        ports.push(HdlPort {
                            name: n,
                            dir,
                            range,
                            unresolved_range,
                        });
                    }
                }
                i = close + 1;
                continue;
            }
            i += 1;
        }
        ents.push(HdlModule { name, ports, instances: Vec::new() });
    }
    // VHDL files usually hold one entity plus its architecture(s).
    if let Some(first) = ents.first_mut() {
        first.instances = instances;
    }
    ents
}

fn is_testbench_name(name: &str) -> bool {
    let l = name.to_lowercase();
    let stem = l.rsplit(['/', '\\']).next().unwrap_or(&l);
    stem.starts_with("tb_") || stem.starts_with("tb.") || stem.contains("_tb.") || stem.contains("testbench") || stem.starts_with("test_")
}

fn is_verilog_name(name: &str) -> bool {
    let l = name.to_lowercase();
    l.ends_with(".v") || l.ends_with(".sv")
}

fn is_vhdl_name(name: &str) -> bool {
    let l = name.to_lowercase();
    l.ends_with(".vhd") || l.ends_with(".vhdl")
}

/// The top-level design module among `files` (name, content): a module with ports that no
/// other module instantiates. `preferred` (e.g. `TOP=` from design.cfg) wins when present.
pub fn find_top_module(files: &[(&str, &str)], preferred: Option<&str>) -> Option<HdlModule> {
    let mut mods: Vec<HdlModule> = Vec::new();
    for (name, content) in files {
        if is_testbench_name(name) {
            continue;
        }
        if is_verilog_name(name) {
            mods.extend(parse_verilog_modules(content));
        } else if is_vhdl_name(name) {
            mods.extend(parse_vhdl_entities(content));
        }
    }
    if let Some(p) = preferred.filter(|p| !p.is_empty()) {
        if let Some(m) = mods.iter().find(|m| m.name.eq_ignore_ascii_case(p)) {
            return Some(m.clone());
        }
    }
    let used: HashSet<String> = mods.iter().flat_map(|m| m.instances.iter().map(|s| s.to_lowercase())).collect();
    let mut best: Option<&HdlModule> = None;
    for m in &mods {
        let ln = m.name.to_lowercase();
        if m.ports.is_empty() || used.contains(&ln) || ln.starts_with("tb_") || ln.ends_with("_tb") {
            continue;
        }
        let score = |x: &HdlModule| (!x.instances.is_empty(), x.ports.len());
        if best.map(|b| score(m) > score(b)).unwrap_or(true) {
            best = Some(m);
        }
    }
    best.cloned()
}

/// Maximum vector width expanded automatically into per-bit pin entries (`[1023:0]` = 1024 bits).
pub const MAX_EXPAND_BITS: u64 = 1024;

/// Expand vector ports into individual bits (`din[0]`, `din[1]`, ...), skipping unresolved
/// parameterized vectors and oversized vectors (`width > MAX_EXPAND_BITS`) instead of emitting
/// bogus bare scalar pin names. Returns `(expanded_bits, skipped_descriptions)`.
pub fn expand_ports_with_skipped(m: &HdlModule) -> (Vec<(String, PortDir)>, Vec<String>) {
    let mut out = Vec::new();
    let mut skipped = Vec::new();
    for p in &m.ports {
        match p.width_info() {
            PortWidth::Unresolved => {
                skipped.push(format!("{} (parameterized width)", p.name));
            }
            PortWidth::Known(w) if w > MAX_EXPAND_BITS => {
                skipped.push(format!("{} ({w} bits > {MAX_EXPAND_BITS})", p.name));
            }
            PortWidth::Known(_) => {
                if let Some((a, b)) = p.range {
                    let (lo, hi) = (a.min(b), a.max(b));
                    for bit in lo..=hi {
                        out.push((format!("{}[{}]", p.name, bit), p.dir));
                    }
                }
            }
            PortWidth::Scalar => {
                out.push((p.name.clone(), p.dir));
            }
        }
    }
    (out, skipped)
}

/// Expand vector ports into individual bits (`din[0]`, `din[1]`, ...), as pins are assigned per bit.
/// Unresolved parameterized vectors and oversized vectors (`width > MAX_EXPAND_BITS`) are excluded;
/// use [`expand_ports_with_skipped`] to inspect skipped diagnostics.
pub fn expand_ports(m: &HdlModule) -> Vec<(String, PortDir)> {
    expand_ports_with_skipped(m).0
}

// =============================================================================================
// Constraint files: read and merge pin assignments
// =============================================================================================

fn constraint_fmt_for(name: &str) -> Option<&'static str> {
    let l = name.to_lowercase();
    if l.ends_with(".pcf") {
        Some("pcf")
    } else if l.ends_with(".lpf") {
        Some("lpf")
    } else if l.ends_with(".cst") {
        Some("cst")
    } else if l.ends_with(".qsf") {
        Some("qsf")
    } else if l.ends_with(".ccf") {
        Some("ccf")
    } else if l.ends_with(".xdc") {
        Some("xdc")
    } else if l.ends_with(".pdc") {
        Some("pdc")
    } else {
        None
    }
}

/// Split a line into its code and trailing comment.
fn split_comment<'a>(line: &'a str, fmt: &str) -> (&'a str, &'a str) {
    let pos = if matches!(fmt, "lpf" | "cst" | "ccf") {
        line.find('#').into_iter().chain(line.find("//")).min()
    } else {
        line.find('#')
    };
    match pos {
        Some(i) => (&line[..i], &line[i..]),
        None => (line, ""),
    }
}

/// `set_io` statement: (tokens, port index, pin index).
fn pcf_set_io(code: &str) -> Option<(Vec<String>, usize, usize)> {
    let toks: Vec<String> = code.split_whitespace().map(String::from).collect();
    if toks.first().map(|t| t == "set_io" || t == "set_io_ff").unwrap_or(false) {
        let mut pos = Vec::new();
        let mut k = 1;
        while k < toks.len() {
            if toks[k].starts_with('-') {
                if matches!(toks[k].as_str(), "-pullup" | "-pullup_resistor") {
                    k += 1;
                }
            } else {
                pos.push(k);
            }
            k += 1;
        }
        if pos.len() >= 2 {
            return Some((toks, pos[0], pos[1]));
        }
    }
    None
}

fn quoted(s: &str) -> Vec<String> {
    s.split('"').skip(1).step_by(2).map(String::from).collect()
}

fn braced_after(line: &str, key: &str) -> Option<String> {
    let rest = &line[line.find(key)? + key.len()..];
    let rest = rest.trim_start();
    if let Some(r) = rest.strip_prefix('{') {
        Some(r[..r.find('}')?].trim().to_string())
    } else {
        rest.split_whitespace().next().map(|s| s.trim_end_matches(']').to_string())
    }
}

fn pdc_port(line: &str) -> Option<String> {
    let rest = &line[line.find("get_ports")? + "get_ports".len()..];
    let end = rest.rfind(']').unwrap_or(rest.len());
    let p = rest[..end].trim().trim_start_matches('{').trim_end_matches('}').trim();
    (!p.is_empty()).then(|| p.to_string())
}

fn io_type_of(s: &str) -> Option<String> {
    let up = s.to_uppercase();
    let i = up.find("IO_TYPE")?;
    let rest = s[i + 7..].trim_start().strip_prefix('=')?.trim_start();
    let v: String = rest.chars().take_while(|c| c.is_ascii_alphanumeric() || *c == '_').collect();
    (!v.is_empty()).then_some(v)
}

/// Pin locations (and I/O standards) per port in a constraints file.
pub fn parse_pin_constraints(fmt: &str, text: &str) -> BTreeMap<String, (String, Option<String>)> {
    let mut out: BTreeMap<String, (String, Option<String>)> = BTreeMap::new();
    if matches!(fmt,"xdc" | "cst" | "qsf" | "ccf") {
        let c = crate::engine::parse_constraints_text(fmt,text);
        for (port, pin) in c.pins {
            out.entry(port).or_default().0 = pin;
        }
        for (port, io) in c.io_types {
            out.entry(port).or_default().1 = Some(io);
        }
        return out;
    }
    for raw in text.lines() {
        let (code, _) = split_comment(raw, fmt);
        let code = code.trim();
        if code.is_empty() {
            continue;
        }
        match fmt {
            "pcf" => {
                if let Some((t, pi, si)) = pcf_set_io(code) {
                    out.entry(t[pi].clone()).or_insert((String::new(), None)).0 = t[si].clone();
                }
            }
            "lpf" => {
                let up = code.to_uppercase();
                let q = quoted(code);
                if up.starts_with("LOCATE") && up.contains("COMP") && q.len() >= 2 {
                    out.entry(q[0].clone()).or_insert((String::new(), None)).0 = q[1].clone();
                } else if up.starts_with("IOBUF") && !q.is_empty() {
                    if let Some(io) = io_type_of(code) {
                        out.entry(q[0].clone()).or_insert((String::new(), None)).1 = Some(io);
                    }
                }
            }
            _ => {
                if code.starts_with("ldc_set_location") {
                    if let (Some(site), Some(port)) = (braced_after(code, "-site"), pdc_port(code)) {
                        out.entry(port).or_insert((String::new(), None)).0 = site;
                    }
                } else if code.starts_with("ldc_set_port") {
                    if let (Some(io), Some(port)) = (io_type_of(code), pdc_port(code)) {
                        out.entry(port).or_insert((String::new(), None)).1 = Some(io);
                    }
                }
            }
        }
    }
    out
}

/// Merge the planner's assignments into an existing constraints file. Lines for other ports,
/// clocks, comments and options are kept; pin lines are updated in place; ports whose pin was
/// cleared lose their location line; new assignments are appended.
pub fn merge_constraints(fmt: &str, existing: &str, rows: &[PinAssignment]) -> String {
    let want: HashMap<&str, (&str, &str)> = rows
        .iter()
        .filter(|r| !r.site.trim().is_empty())
        .map(|r| (r.port.as_str(), (r.site.trim(), r.iostd.as_str())))
        .collect();
    let cleared: HashSet<&str> = rows.iter().filter(|r| r.site.trim().is_empty()).map(|r| r.port.as_str()).collect();
    let nl = if existing.contains("\r\n") { "\r\n" } else { "\n" };
    let mut located: HashSet<String> = HashSet::new();
    let mut iobuf: HashSet<String> = HashSet::new();
    let mut out: Vec<String> = Vec::new();
    for raw in existing.lines() {
        let (code, comment) = split_comment(raw, fmt);
        let trimmed = code.trim();
        let indent = &code[..code.len() - code.trim_start().len()];
        let with_comment = |s: String| {
            if comment.is_empty() {
                format!("{indent}{s}")
            } else {
                format!("{indent}{s} {comment}")
            }
        };
        match fmt {
            "ccf" => {
                let parsed = crate::engine::parse_constraints_text("ccf", trimmed);
                if parsed.notes.is_empty() {
                    if let Some((port, old_site)) = parsed.pins.iter().next() {
                        if let Some((site, _)) = want.get(port.as_str()) {
                            if located.insert(port.clone()) {
                                if old_site == *site {
                                    out.push(raw.to_string());
                                } else {
                                    let mut c = crate::engine::ParsedConstraints::default();
                                    c.pins.insert(port.clone(), (*site).into());
                                    if let Some(props) = parsed.ccf_io.get(port) {
                                        c.ccf_io.insert(port.clone(), props.clone());
                                    }
                                    out.push(with_comment(
                                        crate::engine::write_constraints_text(&c, "ccf").trim_end().to_string(),
                                    ));
                                }
                            } else if !comment.is_empty() {
                                out.push(format!("{indent}{comment}"));
                            }
                            continue;
                        }
                        if cleared.contains(port.as_str()) {
                            if !comment.is_empty() {
                                out.push(format!("{indent}{comment}"));
                            }
                            continue;
                        }
                    }
                }
            }
            "qsf" => {
                let parsed = crate::engine::parse_constraints_text(fmt, trimmed);
                if let Some((port, old_site)) = parsed.pins.iter().next() {
                    if let Some((site, _)) = want.get(port.as_str()) {
                        if located.insert(port.clone()) {
                            if old_site == *site {
                                out.push(raw.to_string());
                            } else {
                                let mut c = crate::engine::ParsedConstraints::default();
                                c.pins.insert(port.clone(), (*site).into());
                                out.push(with_comment(
                                    crate::engine::write_constraints_text(&c, fmt).trim_end().to_string(),
                                ));
                            }
                        } else if !comment.is_empty() {
                            out.push(format!("{indent}{comment}"));
                        }
                        continue;
                    }
                    if cleared.contains(port.as_str()) {
                        if !comment.is_empty() {
                            out.push(format!("{indent}{comment}"));
                        }
                        continue;
                    }
                }
            }
            "cst" => {
                let parsed = crate::engine::gowin::parse(trimmed);
                if parsed.notes.is_empty() && (!parsed.pins.is_empty() || !parsed.io_types.is_empty()) {
                    // Keep other assignments on the same line, even if only one
                    // of its ports is being edited in the planner.
                    let mut keep = parsed;
                    let edited = |k: &str| want.contains_key(k) || cleared.contains(k);
                    keep.pins.retain(|k,_|!edited(k));
                    keep.io_types.retain(|k,_|!edited(k));
                    for line in crate::engine::gowin::write(&keep).lines() {
                        out.push(format!("{indent}{line}"));
                    }
                    if !comment.is_empty(){out.push(format!("{indent}{comment}"));}
                    continue;
                }
            }
            "xdc" if trimmed.starts_with("set_property ") => {
                let c = crate::engine::artix7::parse(trimmed);
                // Keep unrecognized properties verbatim so that the build diagnoses them.
                if c.notes.is_empty() {
                    if let Some(port) = c.pins.keys().chain(c.io_types.keys()).next() {
                        // Split electrical options out of a mixed -dict before
                        // replacing or clearing its pin assignment. Standalone
                        // options are left verbatim on subsequent edits.
                        if want.contains_key(port.as_str()) || cleared.contains(port.as_str()) {
                            if let Some(props) = c.xdc_io.get(port) {
                                for (key, value) in props {
                                    out.push(format!("{indent}set_property {key} {value} [get_ports {{{port}}}]"));
                                }
                            }
                        }
                        if let Some((site, io)) = want.get(port.as_str()) {
                            if located.insert(port.clone()) {
                                out.push(with_comment(format!("set_property -dict {{PACKAGE_PIN {site} IOSTANDARD {io}}} [get_ports {{{port}}}]")));
                            } else if !comment.is_empty() {
                                out.push(format!("{indent}{comment}"));
                            }
                            continue;
                        }
                        if cleared.contains(port.as_str()) {
                            if !comment.is_empty() {
                                out.push(format!("{indent}{comment}"));
                            }
                            continue;
                        }
                    }
                }
            }
            "xdc" => {}
            "pcf" => {
                if let Some((mut t, pi, si)) = pcf_set_io(trimmed) {
                    let port = t[pi].clone();
                    if let Some((site, _)) = want.get(port.as_str()) {
                        if located.insert(port.clone()) {
                            t[si] = site.to_string();
                            out.push(with_comment(t.join(" ")));
                        }
                        continue;
                    }
                    if cleared.contains(port.as_str()) {
                        continue;
                    }
                }
            }
            "lpf" => {
                let up = trimmed.to_uppercase();
                let q = quoted(trimmed);
                if up.starts_with("LOCATE") && up.contains("COMP") && !q.is_empty() {
                    if let Some((site, _)) = want.get(q[0].as_str()) {
                        if located.insert(q[0].clone()) {
                            out.push(with_comment(format!("LOCATE COMP \"{}\" SITE \"{}\";", q[0], site)));
                        }
                        continue;
                    }
                    if cleared.contains(q[0].as_str()) {
                        continue;
                    }
                } else if up.starts_with("IOBUF") && !q.is_empty() {
                    if let Some((_, io)) = want.get(q[0].as_str()) {
                        iobuf.insert(q[0].clone());
                        let line = match up.find("IO_TYPE") {
                            Some(pos) => {
                                let after = &trimmed[pos..];
                                let end = after
                                    .find(|c: char| c.is_whitespace() || c == ';')
                                    .unwrap_or(after.len());
                                format!("{}IO_TYPE={}{}", &trimmed[..pos], io, &after[end..])
                            }
                            None => format!("{} IO_TYPE={};", trimmed.trim_end_matches(';').trim_end(), io),
                        };
                        out.push(with_comment(line));
                        continue;
                    }
                }
            }
            _ => {
                if trimmed.starts_with("ldc_set_location") {
                    if let Some(port) = pdc_port(trimmed) {
                        if let Some((site, _)) = want.get(port.as_str()) {
                            if located.insert(port.clone()) {
                                out.push(with_comment(format!("ldc_set_location -site {{{site}}} [get_ports {{{port}}}]")));
                            }
                            continue;
                        }
                        if cleared.contains(port.as_str()) {
                            continue;
                        }
                    }
                } else if trimmed.starts_with("ldc_set_port") {
                    if let Some(port) = pdc_port(trimmed) {
                        if let Some((_, io)) = want.get(port.as_str()) {
                            iobuf.insert(port.clone());
                            let line = match (trimmed.find("IO_TYPE="), io_type_of(trimmed)) {
                                (Some(pos), Some(old)) => format!(
                                    "{}IO_TYPE={}{}",
                                    &trimmed[..pos],
                                    io,
                                    &trimmed[pos + 8 + old.len()..]
                                ),
                                _ => trimmed.to_string(),
                            };
                            out.push(with_comment(line));
                            continue;
                        }
                    }
                }
            }
        }
        out.push(raw.to_string());
    }
    while out.last().is_some_and(|l| l.trim().is_empty()) {
        out.pop();
    }
    for r in rows {
        let Some((site, io)) = want.get(r.port.as_str()) else { continue };
        let port = r.port.as_str();
        match fmt {
            "qsf" | "ccf" => {
                if !located.contains(port) {
                    let mut c = crate::engine::ParsedConstraints::default();
                    c.pins.insert(port.into(), (*site).into());
                    out.push(crate::engine::write_constraints_text(&c, fmt).trim_end().into());
                }
            }
            "cst" => {
                out.push(format!("IO_LOC \"{port}\" {site};"));
                out.push(format!("IO_PORT \"{port}\" IO_TYPE={io};"));
            }
            "xdc" => {
                if !located.contains(port) {
                    out.push(format!("set_property -dict {{PACKAGE_PIN {site} IOSTANDARD {io}}} [get_ports {{{port}}}]"));
                }
            }
            "pcf" => {
                if !located.contains(port) {
                    out.push(format!("set_io {port} {site}"));
                }
            }
            "lpf" => {
                if !located.contains(port) {
                    out.push(format!("LOCATE COMP \"{port}\" SITE \"{site}\";"));
                }
                if !iobuf.contains(port) {
                    out.push(format!("IOBUF PORT \"{port}\" IO_TYPE={io};"));
                }
            }
            _ => {
                if !located.contains(port) {
                    out.push(format!("ldc_set_location -site {{{site}}} [get_ports {{{port}}}]"));
                }
                if !iobuf.contains(port) {
                    out.push(format!("ldc_set_port -iobuf {{IO_TYPE={io}}} [get_ports {{{port}}}]"));
                }
            }
        }
    }
    let mut s = out.join(nl);
    s.push_str(nl);
    s
}

// =============================================================================================
// Chip planner
// =============================================================================================

#[derive(Clone, Debug)]
pub struct PlacedCell {
    pub name: String,
    pub cell_type: String,
    pub bel: String,
    pub x: u32,
    pub y: u32,
    pub kind: CellKind,
    /// Package pin of an I/O cell (from the LOC attribute or the package database).
    pub loc_pin: String,
    pub nets: Vec<String>,
    /// First HDL source location (`file`, 1-based line) from the `src` attribute.
    pub src: Option<(String, usize)>,
    search_key: String,
}

#[derive(Clone, Debug)]
pub struct RoutedNet {
    pub name: String,
    pub driver: (u32, u32),
    pub sinks: Vec<(u32, u32)>,
    /// Tiles the routed wires pass through (from the ROUTING attribute).
    pub route_pts: Vec<(u32, u32)>,
    /// Global (clock / set-reset / very high fanout) net; drawn only when selected.
    pub is_clock: bool,
    pub is_critical: bool,
    pub src: Option<(String, usize)>,
    name_lc: String,
    bbox: (u32, u32, u32, u32),
}

#[derive(Clone, Copy, PartialEq, Eq, Default)]
pub enum ChipViewMode {
    #[default]
    Resources,
    Heatmap,
}

#[derive(Clone, PartialEq, Default)]
struct BuildStamp {
    dir: PathBuf,
    device: String,
    package: String,
    json: Option<(SystemTime, u64)>,
    log: Option<(SystemTime, u64)>,
}

fn file_stamp(p: &Path) -> Option<(SystemTime, u64)> {
    let m = fs::metadata(p).ok()?;
    Some((m.modified().ok()?, m.len()))
}

fn build_log_path(dir: &Path) -> Option<PathBuf> {
    ["best.log", "pnr.log", "nextpnr.log"]
        .iter()
        .map(|n| dir.join(n))
        .find(|p| p.is_file())
}

#[derive(Default)]
struct SearchCache {
    query: String,
    tiles: HashSet<(u32, u32)>,
    // Preserve placement order for keyboard navigation, including multiple
    // matching cells on the same tile. Net names come before connected cells.
    nets: Vec<usize>,
    cells: Vec<usize>,
    cursor: Option<usize>,
}

impl SearchCache {
    fn len(&self) -> usize {
        self.nets.len() + self.cells.len()
    }

    fn active_cell(&self) -> Option<usize> {
        self.cells.get(self.cursor?.checked_sub(self.nets.len())?).copied()
    }
}

#[derive(Default)]
pub struct ChipPlanner {
    pub loaded_dir: Option<String>,
    pub device_label: String,
    pub package: String,
    pub grid_w: u32,
    pub grid_h: u32,
    /// True when `grid_w`/`grid_h` come from the device database; false means the grid is the
    /// bounding box of the placed cells.
    pub grid_is_device: bool,
    pub y_up: bool,
    pub tile_kinds: HashMap<(u32, u32), TileKind>,
    pub cells: Vec<PlacedCell>,
    pub tiles: HashMap<(u32, u32), Vec<usize>>,
    pub nets: Vec<RoutedNet>,
    /// Critical path reports from the place-and-route log.
    pub reports: Vec<CritReport>,
    /// Report shown on the die (index into `reports`).
    pub report_idx: usize,
    pub crit_coords: Vec<(u32, u32)>,
    pub max_tile_density: usize,
    pub kind_counts: [usize; 7],
    /// Why no placement could be shown, in plain words.
    pub load_error: Option<String>,

    // View state
    pub zoom: f32,
    pub pan: Vec2,
    pub mode: ChipViewMode,
    pub show_routing: bool,
    pub show_critical: bool,
    pub show_coords: bool,
    pub search: String,
    pub selected_tile: Option<(u32, u32)>,
    pub selected_net: Option<String>,

    stamp: Option<BuildStamp>,
    last_check: f64,
    net_index: HashMap<String, usize>,
    cell_index: HashMap<String, usize>,
    draw_order: Vec<usize>,
    io_cells: Vec<usize>,
    search_cache: SearchCache,
    reveal_tile: Option<(u32, u32)>,
    focus_search: bool,
    drawn_last: (usize, usize),
}

/// Screen mapping of the die.
#[derive(Clone, Copy)]
struct DieView {
    origin: Pos2,
    ts: f32,
    gw: u32,
    gh: u32,
    y_up: bool,
}

impl DieView {
    fn row(&self, y: u32) -> f32 {
        if self.y_up {
            (self.gh.saturating_sub(1).saturating_sub(y)) as f32
        } else {
            y as f32
        }
    }
    fn tile_rect(&self, x: u32, y: u32) -> Rect {
        Rect::from_min_size(
            Pos2::new(self.origin.x + x as f32 * self.ts, self.origin.y + self.row(y) * self.ts),
            Vec2::splat(self.ts),
        )
    }
    fn center(&self, xy: (u32, u32)) -> Pos2 {
        self.tile_rect(xy.0, xy.1).center()
    }
    fn tile_at(&self, p: Pos2) -> Option<(u32, u32)> {
        let tx = ((p.x - self.origin.x) / self.ts).floor();
        let tr = ((p.y - self.origin.y) / self.ts).floor();
        if tx < 0.0 || tr < 0.0 || tx >= self.gw as f32 || tr >= self.gh as f32 {
            return None;
        }
        let row = tr as u32;
        let y = if self.y_up { self.gh - 1 - row } else { row };
        Some((tx as u32, y))
    }
}

fn parse_src_attr(s: &str) -> Option<(String, usize)> {
    let first = s.split('|').next()?.trim();
    let (file, pos) = first.rsplit_once(':')?;
    let line: usize = pos.split('.').next()?.parse().ok()?;
    (!file.is_empty() && line > 0).then(|| (file.to_string(), line))
}

fn parse_bel_xy(bel: &str) -> Option<(u32, u32)> {
    if let Some((x, y)) = bel.split('/').next()?.strip_prefix('X').and_then(|s| s.split_once('Y')) {
        return Some((x.parse().ok()?, y.parse().ok()?));
    }
    // X12/Y7/lc3, X35/Y23/SLICEB.K0, X0/Y15/PIOA, X13/Y8/DCC0
    let mut x = None;
    let mut y = None;
    for part in bel.split('/') {
        if let Some(rest) = part.strip_prefix('X') {
            if let Ok(v) = rest.parse::<u32>() {
                x = Some(v);
            }
        } else if let Some(rest) = part.strip_prefix('Y') {
            if let Ok(v) = rest.parse::<u32>() {
                y = Some(v);
            }
        }
    }
    Some((x?, y?))
}

/// Pad index within an I/O tile: `io1` -> "1" (iCE40), `PIOB` -> "B" (ECP5 / MachXO).
fn io_site_of_bel(bel: &str) -> Option<String> {
    let last = bel.rsplit('/').next()?;
    if let Some(z) = last.strip_prefix("io") {
        return z.parse::<u32>().ok().map(|z| z.to_string());
    }
    last.strip_prefix("PIO").filter(|s| s.len() == 1).map(String::from)
}

/// Unique tiles touched by a ROUTING attribute (`wire;pip;strength;...`).
fn parse_routing_tiles(r: &str) -> Vec<(u32, u32)> {
    let mut seen = HashSet::new();
    let mut pts = Vec::new();
    for seg in r.split(';') {
        if let Some(xy) = parse_bel_xy(seg.trim()) {
            if seen.insert(xy) {
                pts.push(xy);
            }
        }
    }
    pts
}

fn is_top_attr(v: &Value) -> bool {
    match v {
        Value::String(s) => s.trim_start_matches('0') == "1",
        Value::Number(n) => n.as_i64() == Some(1),
        Value::Bool(b) => *b,
        _ => false,
    }
}

/// Module with the yosys `top` attribute, else the one with the most cells.
fn pick_top_module(modules: &serde_json::Map<String, Value>) -> Option<&Value> {
    modules
        .values()
        .find(|m| m.get("attributes").and_then(|a| a.get("top")).map(is_top_attr).unwrap_or(false))
        .or_else(|| {
            modules
                .values()
                .max_by_key(|m| m.get("cells").and_then(|c| c.as_object()).map(|c| c.len()).unwrap_or(0))
        })
}

/// Rank alias names for a net bit: user-visible names (no `$`, not hidden) first, then shorter.
fn net_name_rank(name: &str, hidden: bool) -> (bool, usize, String) {
    (hidden || name.starts_with('$'), name.len(), name.to_string())
}

impl ChipPlanner {
    pub fn new() -> Self {
        Self {
            zoom: 1.0,
            pan: Vec2::ZERO,
            mode: ChipViewMode::Resources,
            show_routing: true,
            show_critical: true,
            show_coords: false,
            ..Default::default()
        }
    }

    /// Load placement from a build directory (reads `post_pnr.json` and the place-and-route log).
    /// Reloads automatically when those files change, even if `out_dir` is the same.
    pub fn load_from_build(&mut self, out_dir: &Path, device_label: &str) {
        let pkg = self.package.clone();
        self.load_build(out_dir, device_label, &pkg);
    }

    /// Like [`load_from_build`](Self::load_from_build), also naming the package so I/O cells can
    /// be labelled with their package pins.
    pub fn load_build(&mut self, out_dir: &Path, device: &str, package: &str) {
        let stamp = BuildStamp {
            dir: out_dir.to_path_buf(),
            device: device.to_string(),
            package: package.to_string(),
            json: file_stamp(&out_dir.join("post_pnr.json")),
            log: build_log_path(out_dir).and_then(|p| file_stamp(&p)),
        };
        if self.stamp.as_ref() == Some(&stamp) {
            return;
        }
        let same_dir = self.stamp.as_ref().map(|s| s.dir == stamp.dir).unwrap_or(false);
        self.stamp = Some(stamp);
        self.parse_build(out_dir, device, package);
        if !same_dir {
            self.zoom = 1.0;
            self.pan = Vec2::ZERO;
            self.selected_tile = None;
            self.selected_net = None;
        } else {
            if self.selected_net.as_ref().is_some_and(|n| !self.net_index.contains_key(n)) {
                self.selected_net = None;
            }
        }
    }

    /// First visit or a cross-probe. The regular UI already polls file changes.
    pub fn ensure_loaded(&mut self, dir: &Path, device: &str, package: &str) {
        if self.stamp.as_ref().is_none_or(|s| s.dir != dir || s.device != device || s.package != package) {
            self.load_build(dir, device, package);
        }
    }

    /// Re-read the loaded build when its files changed on disk. Returns true when reloaded.
    pub fn reload_if_changed(&mut self) -> bool {
        let Some(s) = self.stamp.clone() else { return false };
        let json = file_stamp(&s.dir.join("post_pnr.json"));
        let log = build_log_path(&s.dir).and_then(|p| file_stamp(&p));
        if json == s.json && log == s.log {
            return false;
        }
        self.load_build(&s.dir, &s.device, &s.package);
        true
    }

    fn parse_build(&mut self, out_dir: &Path, device: &str, package: &str) {
        self.loaded_dir = Some(out_dir.display().to_string());
        self.device_label = device.to_string();
        self.package = package.to_string();
        self.cells.clear();
        self.tiles.clear();
        self.nets.clear();
        self.net_index.clear();
        self.cell_index.clear();
        self.draw_order.clear();
        self.io_cells.clear();
        self.reveal_tile = None;
        self.crit_coords.clear();
        self.reports.clear();
        self.report_idx = 0;
        self.kind_counts = [0; 7];
        self.max_tile_density = 1;
        self.search_cache = SearchCache::default();
        self.load_error = None;
        self.tile_kinds.clear();

        let artix = artix_grid(device, package);
        let die = crate::engine::lattice_parts::machxo_die(device, package).unwrap_or(device);
        let dev = if artix.is_none() { load_device_info(die) } else { None };
        let pkg = if artix.is_some() || package.is_empty() { None } else { load_package(device, package).ok() };
        let pin_by_site: HashMap<(u32, u32, String), String> = pkg
            .iter()
            .flat_map(|p| p.pins.iter())
            .filter_map(|p| Some(((p.tile?.0, p.tile?.1, p.site.clone()?), p.name.clone())))
            .collect();

        let post_json = out_dir.join("post_pnr.json");
        let txt = match fs::read_to_string(&post_json) {
            Ok(t) => t,
            Err(_) => {
                self.load_error = Some("This build has no placement data yet. Run place and route to see the floorplan.".into());
                return;
            }
        };
        let Ok(v) = serde_json::from_str::<Value>(&txt) else {
            self.load_error = Some("The placement file could not be read. Rebuild the design to refresh it.".into());
            return;
        };
        let Some(top) = v.get("modules").and_then(|m| m.as_object()).and_then(pick_top_module) else {
            self.load_error = Some("The placement file contains no design.".into());
            return;
        };

        // Net bit -> preferred net name, plus per-net routing tiles and source location.
        let mut bit_to_net: HashMap<i64, (String, bool)> = HashMap::new();
        let mut net_route: HashMap<String, Vec<(u32, u32)>> = HashMap::new();
        let mut net_src: HashMap<String, (String, usize)> = HashMap::new();
        if let Some(netnames) = top.get("netnames").and_then(|n| n.as_object()) {
            for (nname, nobj) in netnames {
                let hidden = nobj.get("hide_name").and_then(|h| h.as_i64()).unwrap_or(0) == 1;
                if let Some(bits) = nobj.get("bits").and_then(|b| b.as_array()) {
                    for id in bits.iter().filter_map(|b| b.as_i64()) {
                        match bit_to_net.get(&id) {
                            Some((cur, ch)) if net_name_rank(cur, *ch) <= net_name_rank(nname, hidden) => {}
                            _ => {
                                bit_to_net.insert(id, (nname.clone(), hidden));
                            }
                        }
                    }
                }
                let attrs = nobj.get("attributes");
                if let Some(r) = attrs.and_then(|a| a.get("ROUTING")).and_then(|r| r.as_str()) {
                    let pts = parse_routing_tiles(r);
                    if !pts.is_empty() {
                        net_route.insert(nname.clone(), pts);
                    }
                }
                if let Some(s) = attrs.and_then(|a| a.get("src")).and_then(|s| s.as_str()).and_then(parse_src_attr) {
                    net_src.insert(nname.clone(), s);
                }
            }
        }

        let mut net_driver: HashMap<String, (u32, u32)> = HashMap::new();
        let mut net_sinks: HashMap<String, Vec<(u32, u32)>> = HashMap::new();
        let (mut max_x, mut max_y) = (0u32, 0u32);
        if let Some(cells) = top.get("cells").and_then(|c| c.as_object()) {
            for (cname, cobj) in cells {
                let ctype = cobj.get("type").and_then(|t| t.as_str()).unwrap_or("");
                let attrs = cobj.get("attributes").and_then(|a| a.as_object());
                let bel = attrs.and_then(|a| a.get("NEXTPNR_BEL")).and_then(|b| b.as_str()).unwrap_or("");
                let site = bel.split('/').next().unwrap_or("");
                let pos = artix.as_ref().and_then(|grid| grid.sites.get(site).copied());
                let Some((x, y)) = pos.or_else(|| parse_bel_xy(bel)) else { continue };
                max_x = max_x.max(x);
                max_y = max_y.max(y);
                let kind = CellKind::classify(ctype, cobj.get("parameters").and_then(|p| p.as_object()));
                self.kind_counts[kind.index()] += 1;
                let mut loc_pin = attrs
                    .and_then(|a| a.get("LOC"))
                    .and_then(|b| b.as_str())
                    .unwrap_or("")
                    .to_string();
                if let Some(pin) = artix.as_ref().and_then(|grid| grid.pins.get(site)) {
                    loc_pin = pin.clone();
                }
                if loc_pin.is_empty() && kind == CellKind::Io {
                    if let Some(site) = io_site_of_bel(bel) {
                        if let Some(pin) = pin_by_site.get(&(x, y, site)) {
                            loc_pin = pin.clone();
                        }
                    }
                }
                let src = attrs.and_then(|a| a.get("src")).and_then(|s| s.as_str()).and_then(parse_src_attr);

                let mut c_nets: Vec<String> = Vec::new();
                let dirs = cobj.get("port_directions").and_then(|d| d.as_object());
                if let Some(conns) = cobj.get("connections").and_then(|c| c.as_object()) {
                    for (pname, bits) in conns {
                        let is_out = dirs
                            .and_then(|d| d.get(pname))
                            .and_then(|s| s.as_str())
                            .map(|s| s == "output")
                            .unwrap_or(false);
                        for id in bits.as_array().into_iter().flatten().filter_map(|b| b.as_i64()) {
                            let Some((nn, _)) = bit_to_net.get(&id) else { continue };
                            if !c_nets.contains(nn) {
                                c_nets.push(nn.clone());
                            }
                            if is_out {
                                net_driver.entry(nn.clone()).or_insert((x, y));
                            } else {
                                let sk = net_sinks.entry(nn.clone()).or_default();
                                if !sk.contains(&(x, y)) {
                                    sk.push((x, y));
                                }
                            }
                        }
                    }
                }
                let mut key = format!("{}\n{}\n{}\n{}", cname, ctype, loc_pin, bel).to_lowercase();
                for n in &c_nets {
                    key.push('\n');
                    key.push_str(&n.to_lowercase());
                }
                let idx = self.cells.len();
                self.cell_index.insert(cname.clone(), idx);
                self.cells.push(PlacedCell {
                    name: cname.clone(),
                    cell_type: ctype.to_string(),
                    bel: bel.to_string(),
                    x,
                    y,
                    kind,
                    loc_pin,
                    nets: c_nets,
                    src,
                    search_key: key,
                });
                self.tiles.entry((x, y)).or_default().push(idx);
                if kind == CellKind::Io {
                    self.io_cells.push(idx);
                }
            }
        }
        if self.cells.is_empty() {
            self.load_error = Some("The placement file has no placed cells.".into());
        }

        match artix.map(|grid| grid.info).or(dev) {
            Some(d) if d.width > max_x && d.height > max_y => {
                self.grid_w = d.width;
                self.grid_h = d.height;
                self.y_up = d.y_up;
                self.tile_kinds = d.tiles;
                self.grid_is_device = true;
            }
            _ => {
                self.grid_w = max_x + 1;
                self.grid_h = max_y + 1;
                self.y_up = ice40_die(device).is_some();
                self.grid_is_device = false;
            }
        }
        self.max_tile_density = self.tiles.values().map(|v| v.len()).max().unwrap_or(1).max(1);

        for (nname, drv) in net_driver {
            let sinks = net_sinks.remove(&nname).unwrap_or_default();
            if sinks.is_empty() {
                continue;
            }
            let route_pts = net_route.remove(&nname).unwrap_or_default();
            let low = nname.to_lowercase();
            let is_clock = low.contains("$glb_") || low.contains("clk") || sinks.len() > 64;
            let mut bb = (drv.0, drv.1, drv.0, drv.1);
            for &(x, y) in &sinks {
                bb = (bb.0.min(x), bb.1.min(y), bb.2.max(x), bb.3.max(y));
            }
            self.nets.push(RoutedNet {
                src: net_src.remove(&nname),
                name: nname,
                driver: drv,
                sinks,
                route_pts,
                is_clock,
                is_critical: false,
                name_lc: low,
                bbox: bb,
            });
        }
        self.nets.sort_by(|a, b| a.name.cmp(&b.name));
        self.net_index = self.nets.iter().enumerate().map(|(i, n)| (n.name.clone(), i)).collect();
        let mut order: Vec<usize> = (0..self.nets.len()).filter(|&i| !self.nets[i].is_clock).collect();
        order.sort_by_key(|&i| self.nets[i].sinks.len());
        self.draw_order = order;

        if let Some(lp) = build_log_path(out_dir) {
            if let Ok(log) = fs::read_to_string(lp) {
                self.reports = parse_critical_paths(&log);
            }
        }
        self.report_idx = self.reports.iter().position(|r| r.clock_to_clock).unwrap_or(0);
        self.apply_report();
    }

    /// Recompute critical-path tiles and net flags for the selected report.
    fn apply_report(&mut self) {
        for n in &mut self.nets {
            n.is_critical = false;
        }
        self.crit_coords.clear();
        let Some(rep) = self.reports.get(self.report_idx) else { return };
        let mut coords: Vec<(u32, u32)> = Vec::new();
        let push = |xy: (u32, u32), v: &mut Vec<(u32, u32)>| {
            if v.last() != Some(&xy) {
                v.push(xy);
            }
        };
        for hop in &rep.hops {
            if let Some(net) = &hop.net {
                if let Some(&i) = self.net_index.get(net) {
                    self.nets[i].is_critical = true;
                }
            }
            match (hop.from, hop.to) {
                (Some(f), Some(t)) => {
                    push(f, &mut coords);
                    push(t, &mut coords);
                }
                _ => {
                    for cell in [&hop.source, &hop.sink].into_iter().flatten() {
                        let base = cell.rsplit_once('.').map(|(c, _)| c).unwrap_or(cell);
                        if let Some(&ci) = self.cell_index.get(base) {
                            push((self.cells[ci].x, self.cells[ci].y), &mut coords);
                        }
                    }
                }
            }
        }
        self.crit_coords = coords;
    }

    pub fn request_search(&mut self) {
        self.focus_search = true;
    }

    pub fn focus_net_or_cell(&mut self, query: &str) {
        let q = query.trim();
        if q.is_empty() {
            return;
        }
        self.search = q.to_string();
        self.refresh_search();
        self.search_cache.cursor = None;
        self.selected_net = None;
        self.selected_tile = None;
        self.reveal_tile = None;
        self.step_match(false);
        if self.selected_net.is_some() {
            self.show_routing = true;
        } else if let Some(i) = self.search_cache.active_cell() {
            self.selected_net = self.cells[i].nets.first().cloned();
        }
    }

    pub fn focus_pin(&mut self, port: &str, site: &str) {
        self.search_cache.cursor = None;
        let pl = port.trim().to_lowercase();
        let site = site.trim();
        let prefix = format!("{pl}$");
        let ios = || self.io_cells.iter().map(|&i| &self.cells[i]);
        let found = ios()
            .find(|c| !site.is_empty() && c.loc_pin.eq_ignore_ascii_case(site))
            .or_else(|| {
                ios().find(|c| {
                    let n = c.name.to_lowercase();
                    !pl.is_empty() && (n == pl || n.starts_with(&prefix))
                })
            });
        if let Some(c) = found {
            self.selected_tile = Some((c.x, c.y));
            self.selected_net = c.nets.first().cloned();
            self.reveal_tile = self.selected_tile;
            self.search = if site.is_empty() { port.to_string() } else { site.to_string() };
        } else {
            self.search = port.to_string();
            self.selected_tile = None;
            self.selected_net = None;
            self.reveal_tile = None;
        }
    }

    fn refresh_search(&mut self) {
        let raw = self.search.trim();
        if raw == self.search_cache.query {
            return;
        }
        let q = raw.to_lowercase();
        let mut tiles = HashSet::new();
        let mut cells = Vec::new();
        let mut nets = Vec::new();
        if !q.is_empty() {
            for (i, c) in self.cells.iter().enumerate() {
                if c.search_key.contains(&q) {
                    cells.push(i);
                    tiles.insert((c.x, c.y));
                }
            }
            for (i, n) in self.nets.iter().enumerate() {
                if n.name_lc.contains(&q) {
                    nets.push(i);
                }
            }
        }
        // Keep exact cross-probes ahead of substring matches, including
        // distinct case-sensitive HDL names which fold to the same text.
        let exact = self.net_index.get(raw).and_then(|i| nets.iter().position(|n| n == i))
            .or_else(|| nets.iter().position(|&i| self.nets[i].name_lc == q));
        if let Some(pos) = exact {
            nets[..=pos].rotate_right(1);
        }
        self.search_cache = SearchCache { query: raw.to_owned(), tiles, nets, cells, cursor: None };
    }

    fn step_match(&mut self, backwards: bool) {
        let hits = &mut self.search_cache;
        let count = hits.len();
        if count == 0 {
            return;
        }
        let next = match (hits.cursor, backwards) {
            (Some(0) | None, true) => count - 1,
            (Some(i), true) => i - 1,
            (None, false) => 0,
            (Some(i), false) => (i + 1) % count,
        };
        hits.cursor = Some(next);
        if let Some(&ni) = hits.nets.get(next) {
            let net = &self.nets[ni];
            self.selected_net = Some(net.name.clone());
            self.selected_tile = Some(net.driver);
        } else if let Some(ci) = hits.active_cell() {
            let cell = &self.cells[ci];
            self.selected_net = None;
            self.selected_tile = Some((cell.x, cell.y));
        }
        self.reveal_tile = self.selected_tile;
    }

    fn search_controls(&mut self, ui: &mut egui::Ui) {
        let width = (ui.available_width() - 48.0).max(80.0);
        let response = theme::search_field(ui, &mut self.search, "Find cell or net", width);
        if std::mem::take(&mut self.focus_search) {
            response.request_focus();
        }
        let enter = response.lost_focus() && ui.input(|i| crate::widgets::pressed_with(i, egui::Key::Enter, |m| !m.command));
        let escape = response.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Escape));
        if escape {
            self.search.clear();
        }
        if response.changed() || escape {
            self.selected_net = None;
            self.selected_tile = None;
            self.reveal_tile = None;
        }
        self.refresh_search();
        response.clone().on_hover_text("Find a cell or net (Ctrl+F). Enter goes forward, Shift+Enter goes back.");
        if enter {
            self.step_match(ui.input(|i| crate::widgets::pressed_with(i, egui::Key::Enter, |m| m.shift)));
            response.request_focus();
        }
        if self.search_cache.query.is_empty() {
            return;
        }
        let count = self.search_cache.len();
        if count == 0 {
            ui.label(theme::muted("No matching cells or nets"));
            return;
        }
        ui.horizontal(|ui| {
            let label = match self.search_cache.cursor {
                Some(i) => format!("{} of {} · {}", i + 1, count, if i < self.search_cache.nets.len() { "Net" } else { "Cell" }),
                None => {
                    let nets = self.search_cache.nets.len();
                    let cells = self.search_cache.cells.len();
                    format!("{nets} net{} · {cells} cell{}", if nets == 1 { "" } else { "s" }, if cells == 1 { "" } else { "s" })
                }
            };
            ui.allocate_ui(Vec2::new((ui.available_width() - 84.0).max(60.0), 28.0), |ui| {
                ui.add(egui::Label::new(theme::small(&label)).truncate()).on_hover_text(&label);
            });
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                let next = theme::icon_button(ui, icon::CARET_DOWN, "Next match (Enter)").clicked();
                let prev = theme::icon_button(ui, icon::CARET_UP, "Previous match (Shift+Enter)").clicked();
                if next || prev {
                    self.step_match(prev);
                    response.request_focus();
                }
            });
        });
    }

    fn fit_tile(&self, rect: Rect) -> f32 {
        let pad = 24.0;
        ((rect.width() - pad * 2.0) / self.grid_w.max(1) as f32)
            .min((rect.height() - pad * 2.0) / self.grid_h.max(1) as f32)
            .max(0.5)
    }

    fn die_view(&self, rect: Rect) -> DieView {
        let ts = self.fit_tile(rect) * self.zoom;
        let die = Vec2::new(self.grid_w as f32 * ts, self.grid_h as f32 * ts);
        DieView {
            origin: rect.center() - die * 0.5 + self.pan,
            ts,
            gw: self.grid_w.max(1),
            gh: self.grid_h.max(1),
            y_up: self.y_up,
        }
    }

    fn zoom_at(&mut self, rect: Rect, anchor: Pos2, factor: f32) {
        let old = self.die_view(rect);
        let new_zoom = (self.zoom * factor).clamp(0.5, 80.0);
        let new_ts = self.fit_tile(rect) * new_zoom;
        let u = (anchor - old.origin) / old.ts;
        let new_origin = anchor - u * new_ts;
        let die = Vec2::new(self.grid_w as f32 * new_ts, self.grid_h as f32 * new_ts);
        self.pan = new_origin - (rect.center() - die * 0.5);
        self.zoom = new_zoom;
    }

    fn fit(&mut self) {
        self.zoom = 1.0;
        self.pan = Vec2::ZERO;
    }

    pub fn ui(&mut self, ui: &mut egui::Ui, trigger_build: &mut bool) -> Option<CrossProbeAction> {
        let now = ui.input(|i| i.time);
        if now - self.last_check > 1.0 {
            self.last_check = now;
            self.reload_if_changed();
        }
        if self.cells.is_empty() {
            let body = self
                .load_error
                .as_deref()
                .filter(|_| self.stamp.is_some())
                .unwrap_or("Build the design to see where its logic, registers and I/O are placed on the device.");
            if theme::empty_state(ui, icon::CPU, "No placement to show", body, Some((icon::HAMMER, "Build design"))) {
                *trigger_build = true;
            }
            return None;
        }
        let mut action = None;
        let p = pal();

        egui::TopBottomPanel::top("chip_toolbar")
            .frame(bar_frame())
            .show_inside(ui, |ui| self.toolbar(ui));
        egui::TopBottomPanel::bottom("chip_status")
            .frame(bar_frame())
            .show_inside(ui, |ui| self.status_bar(ui));
        let inspector = egui::SidePanel::right("chip_inspector")
            .resizable(true)
            .default_width(300.0)
            .width_range(240.0..=520.0)
            .frame(egui::Frame::none().fill(p.inspector).stroke(theme::stroke(1.0, p.divider)).inner_margin(Margin::same(12.0)))
            .show_inside(ui, |ui| {
                self.search_controls(ui);
                ui.add_space(4.0);
                theme::hline(ui);
                ui.add_space(4.0);
                let mut scroll = egui::ScrollArea::vertical()
                    .id_salt("chip_inspector_scroll")
                    .auto_shrink([false, false]);
                if self.reveal_tile.is_some() {
                    scroll = scroll.vertical_scroll_offset(0.0);
                }
                scroll.show(ui, |ui| action = self.inspector(ui));
            });
        theme::resize_grip(&inspector.response, egui::panel::Side::Right, "chip_inspector");
        egui::CentralPanel::default()
            .frame(egui::Frame::none().fill(p.bg))
            .show_inside(ui, |ui| self.canvas(ui));
        action
    }

    fn toolbar(&mut self, ui: &mut egui::Ui) {
        ui.horizontal(|ui| {
            ui.spacing_mut().item_spacing.x = 4.0;
            theme::segmented(
                ui,
                &mut self.mode,
                &[(ChipViewMode::Resources, "Resources"), (ChipViewMode::Heatmap, "Density")],
            );
            ui.add_space(8.0);
            let wide = ui.available_width() >= 725.0;
            theme::toggle_button(ui, &mut self.show_routing, icon::FLOW_ARROW, if wide { "Nets" } else { "" }, "Show connections");
            theme::toggle_button(ui, &mut self.show_critical, icon::LIGHTNING, if wide { "Critical path" } else { "" }, "Highlight the critical path");
            theme::toggle_button(ui, &mut self.show_coords, icon::HASH, if wide { "Coordinates" } else { "" }, "Show tile coordinates when zoomed in");
            ui.add_space(8.0);
            if theme::icon_button(ui, icon::MAGNIFYING_GLASS_MINUS, "Zoom out").clicked() {
                self.zoom = (self.zoom / 1.25).max(0.5);
            }
            if theme::icon_button(ui, icon::MAGNIFYING_GLASS_PLUS, "Zoom in").clicked() {
                self.zoom = (self.zoom * 1.25).min(80.0);
            }
            if theme::icon_button(ui, icon::CORNERS_OUT, "Fit device (F)").clicked() {
                self.fit();
            }
            if self.reports.len() > 1 {
                ui.add_space(8.0);
                let before = self.report_idx;
                let label = |r: &CritReport| {
                    if r.clock_to_clock {
                        format!("Clock {} · {:.2} ns", r.short_label(), r.total_ns())
                    } else {
                        format!("{} · {:.2} ns", r.short_label(), r.total_ns())
                    }
                };
                let cur = self.reports.get(self.report_idx).map(label).unwrap_or_default();
                egui::ComboBox::from_id_salt("chip_crit_report")
                    .selected_text(cur)
                    .width(ui.available_width().clamp(90.0, 220.0))
                    .truncate()
                    .show_ui(ui, |ui| {
                        for (i, r) in self.reports.iter().enumerate() {
                            ui.selectable_value(&mut self.report_idx, i, label(r));
                        }
                    })
                    .response
                    .on_hover_text("Critical path shown on the device");
                if before != self.report_idx {
                    self.apply_report();
                }
            }
            if ui.available_width() >= 88.0 {
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    ui.label(theme::small(format!("{:.0}%", self.zoom * 100.0)))
                        .on_hover_text("Scroll to zoom, drag to pan, double-click to fit");
                });
            }
        });
    }

    fn status_bar(&self, ui: &mut egui::Ui) {
        let p = pal();
        ui.horizontal(|ui| {
            ui.spacing_mut().item_spacing.x = 6.0;
            let dev = if self.device_label.is_empty() { "Device" } else { self.device_label.as_str() };
            let grid = if self.grid_is_device {
                format!("{dev} · {} × {} tiles", self.grid_w, self.grid_h)
            } else {
                format!("{dev} · placed region {} × {} tiles", self.grid_w, self.grid_h)
            };
            ui.label(theme::small(grid));
            ui.label(theme::faint("·"));
            ui.label(theme::small(format!("{} cells · {} nets", self.cells.len(), self.nets.len())));
            if self.show_routing && self.drawn_last.1 > self.drawn_last.0 {
                ui.label(theme::faint("·"));
                let label = format!("{} of {} nets drawn", self.drawn_last.0, self.drawn_last.1);
                ui.add(egui::Label::new(theme::small(label)).truncate())
                    .on_hover_text("Zoom or search to inspect individual connections.");
            }
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                ui.spacing_mut().item_spacing.x = 4.0;
                for k in CellKind::ALL.iter().rev() {
                    let n = self.kind_counts[k.index()];
                    if n == 0 {
                        continue;
                    }
                    if ui.available_width() < 114.0 {
                        break; // The inspector still has the complete resource list.
                    }
                    ui.add_space(6.0);
                    ui.label(RichText::new(format!("{} {}", k.label(), n)).size(11.5).color(p.text_muted));
                    let (r, _) = ui.allocate_exact_size(Vec2::splat(9.0), Sense::hover());
                    ui.painter().rect_filled(r, 2.0, k.color());
                }
            });
        });
    }

    fn inspector(&mut self, ui: &mut egui::Ui) -> Option<CrossProbeAction> {
        let p = pal();
        let mut action = None;

        if let Some(net_name) = self.selected_net.clone() {
            if let Some(&ni) = self.net_index.get(&net_name) {
                let net = &self.nets[ni];
                ui.horizontal(|ui| {
                    theme::section_label(ui, "Net");
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if theme::icon_button(ui, icon::X, "Clear net selection").clicked() {
                            self.search_cache.cursor = None;
                            self.selected_net = None;
                        }
                    });
                });
                ui.add(egui::Label::new(theme::mono(&net.name)).wrap());
                ui.add_space(4.0);
                egui::Grid::new("chip_net_kv").num_columns(2).spacing([12.0, 4.0]).show(ui, |ui| {
                    theme::kv_row(ui, "Fanout", theme::mono(format!("{}", net.sinks.len())));
                    theme::kv_row(ui, "Driver", theme::mono(format!("X{} · Y{}", net.driver.0, net.driver.1)));
                    if !net.route_pts.is_empty() {
                        theme::kv_row(ui, "Routed tiles", theme::mono(format!("{}", net.route_pts.len())));
                    }
                });
                if net.is_critical || net.is_clock {
                    ui.horizontal(|ui| {
                        if net.is_critical {
                            theme::status_chip(ui, Status::Info, "On critical path")
                                .on_hover_text("This net is on the selected path. See Timing for the pass or fail result.");
                        }
                        if net.is_clock {
                            theme::status_chip(ui, Status::Info, "Global net");
                        }
                    });
                }
                ui.add_space(4.0);
                ui.horizontal(|ui| {
                    if theme::button(ui, icon::CODE, "Show in code").on_hover_text("Find this net in the HDL source").clicked() {
                        action = Some(match &net.src {
                            Some((f, l)) => CrossProbeAction::JumpToSource { file: f.clone(), line: *l },
                            None => CrossProbeAction::JumpToCodeSymbol(base_signal_name(&net.name)),
                        });
                    }
                    if theme::ghost_button(ui, icon::CROSSHAIR, "Driver").on_hover_text("Select the driving tile").clicked() {
                        self.selected_tile = Some(net.driver);
                        self.reveal_tile = self.selected_tile;
                    }
                });
                ui.add_space(10.0);
                theme::hline(ui);
                ui.add_space(8.0);
            } else {
                self.selected_net = None;
            }
        }

        if let Some(st) = self.selected_tile {
            ui.horizontal(|ui| {
                theme::section_label(ui, "Tile");
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if theme::icon_button(ui, icon::X, "Clear tile selection").clicked() {
                        self.search_cache.cursor = None;
                        self.selected_tile = None;
                    }
                });
            });
            let kind = match self.tile_kinds.get(&st) {
                Some(TileKind::Io) => " · I/O tile",
                Some(TileKind::Ram) => " · RAM tile",
                Some(TileKind::Logic) => " · logic tile",
                None => "",
            };
            ui.label(theme::title(format!("X{} · Y{}", st.0, st.1)));
            let idxs = self.tiles.get(&st).map(Vec::as_slice).unwrap_or_default();
            ui.label(theme::small(format!("{} placed cell{}{}", idxs.len(), if idxs.len() == 1 { "" } else { "s" }, kind)));
            ui.add_space(6.0);
            // A single tile may contain several matching cells. Put the
            // active match first without copying every cell and its nets.
            let active = self.search_cache.active_cell().filter(|i| idxs.contains(i));
            for ci in active.into_iter().chain(idxs.iter().copied().filter(|&i| Some(i) != active)) {
                let c = &self.cells[ci];
                theme::inset().show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    ui.horizontal(|ui| {
                        theme::tag(ui, c.kind.label(), c.kind.color());
                        ui.label(theme::mono(&c.cell_type).size(11.5));
                        if !c.loc_pin.is_empty() {
                            ui.label(theme::small(format!("pin {}", c.loc_pin)));
                        }
                        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                            if theme::icon_button(ui, icon::CODE, "Show in code").clicked() {
                                action = Some(match &c.src {
                                    Some((f, l)) => CrossProbeAction::JumpToSource { file: f.clone(), line: *l },
                                    None => CrossProbeAction::JumpToCodeSymbol(
                                        c.nets.first().map(|n| base_signal_name(n)).unwrap_or_else(|| c.name.clone()),
                                    ),
                                });
                            }
                        });
                    });
                    ui.add(egui::Label::new(RichText::new(&c.name).monospace().size(11.0).color(p.text_muted)).truncate())
                        .on_hover_text(format!("{}\n{}", c.name, c.bel));
                    if !c.nets.is_empty() {
                        ui.add_space(2.0);
                        ui.horizontal_wrapped(|ui| {
                            ui.spacing_mut().item_spacing = Vec2::new(4.0, 4.0);
                            for nn in c.nets.iter().take(8) {
                                let sel = self.selected_net.as_deref() == Some(nn.as_str());
                                let txt = RichText::new(nn).monospace().size(10.5).color(if sel { p.accent } else { p.text_muted });
                                if ui.selectable_label(sel, txt).on_hover_text("Show this net").clicked() {
                                    self.selected_net = if sel { None } else { Some(nn.clone()) };
                                }
                            }
                            if c.nets.len() > 8 {
                                ui.label(theme::faint(format!("+{} more", c.nets.len() - 8)));
                            }
                        });
                    }
                });
                ui.add_space(4.0);
            }
            return action;
        }

        // Nothing selected: summary
        theme::section_label(ui, "Resources");
        ui.add_space(2.0);
        let total: usize = self.kind_counts.iter().sum::<usize>().max(1);
        let bar_w = (ui.available_width() - 150.0).max(40.0);
        egui::Grid::new("chip_res_grid").num_columns(3).spacing([10.0, 6.0]).show(ui, |ui| {
            for k in CellKind::ALL {
                let n = self.kind_counts[k.index()];
                if n == 0 {
                    continue;
                }
                ui.horizontal(|ui| {
                    theme::dot(ui, k.color(), 4.0);
                    ui.label(k.label());
                });
                ui.label(theme::mono(format!("{n}")));
                theme::bar(ui, n as f32 / total as f32, k.color(), bar_w, 6.0);
                ui.end_row();
            }
        });

        if let Some(rep) = self.reports.get(self.report_idx) {
            ui.add_space(14.0);
            ui.horizontal(|ui| {
                theme::section_label(ui, "Critical path");
                if self.show_critical && !self.crit_coords.is_empty() {
                    let (rect, response) = ui.allocate_exact_size(Vec2::new(46.0, 16.0), Sense::hover());
                    let a = rect.left_center() + Vec2::new(7.0, 0.0);
                    let b = rect.right_center() - Vec2::new(7.0, 0.0);
                    draw_timing_path(ui.painter(), &[a, b], 4.0, |pt| pt);
                    response.on_hover_text("The ring marks the start and the solid dot marks the end.");
                }
            });
            ui.add_space(2.0);
            ui.label(theme::strong(if rep.clock_to_clock {
                format!("Clock {}", rep.short_label())
            } else {
                rep.short_label()
            }));
            ui.label(theme::small(format!(
                "{:.2} ns total · {:.2} ns logic · {:.2} ns routing",
                rep.total_ns(),
                rep.logic_ns,
                rep.routing_ns
            )));
            ui.add_space(4.0);
            for hop in &rep.hops {
                let label = hop
                    .net
                    .as_deref()
                    .or(hop.source.as_deref())
                    .unwrap_or("");
                let net = hop.net.as_ref().filter(|n| self.net_index.contains_key(*n));
                ui.horizontal(|ui| {
                    ui.label(RichText::new(format!("{:>5.2}", hop.total_ns)).monospace().size(11.0).color(p.text_faint));
                    ui.label(RichText::new(if hop.kind.is_empty() { "step" } else { hop.kind.as_str() }).size(11.0).color(p.text_muted));
                    let resp = ui.add(
                        egui::Label::new(RichText::new(label).monospace().size(11.0).color(if net.is_some() { p.accent } else { p.text_muted }))
                            .truncate()
                            .sense(if net.is_some() { Sense::click() } else { Sense::hover() }),
                    );
                    if let Some(net) = net {
                        if resp.on_hover_cursor(egui::CursorIcon::PointingHand)
                            .on_hover_ui_at_pointer(|ui| { ui.label("Inspect net"); ui.monospace(label); }).clicked() {
                            self.selected_net = Some(net.clone());
                            self.show_routing = true;
                            self.selected_tile = hop.from;
                            self.reveal_tile = hop.from.or_else(|| self.net_index.get(net).map(|&i| self.nets[i].driver));
                            self.search_cache.cursor = None;
                        }
                    } else {
                        resp.on_hover_text(label);
                    }
                });
            }
        }

        if !self.io_cells.is_empty() {
            ui.add_space(14.0);
            theme::section_label(ui, &format!("Placed I/O ({})", self.io_cells.len()));
            ui.add_space(2.0);
            self.placed_io(ui);
        }
        if self.selected_tile.is_none() && self.selected_net.is_none() {
            ui.add_space(14.0);
            ui.label(theme::faint("Click a tile to inspect it. Scroll to zoom, drag to pan, double-click to fit."));
        }
        action
    }

    // Use the inspector's existing scroll area, including for devices with
    // hundreds of pins. Only visible rows need text layout or a response.
    fn placed_io(&mut self, ui: &mut egui::Ui) {
        let height = ui.spacing().interact_size.y.max(24.0);
        let stride = height + ui.spacing().item_spacing.y;
        let count = self.io_cells.len();
        let top = ui.cursor().top();
        let clip = ui.clip_rect();
        let first = (((clip.top() - top) / stride).floor() as usize).min(count);
        let end = (((clip.bottom() - top) / stride).ceil() as usize).clamp(first, count);
        ui.add_space(first as f32 * stride);
        ui.skip_ahead_auto_ids(first);
        for &i in &self.io_cells[first..end] {
            let c = &self.cells[i];
            let name = c.name.split('$').next().unwrap_or(&c.name);
            let text = if c.loc_pin.is_empty() {
                format!("{name}  X{}·Y{}", c.x, c.y)
            } else {
                format!("{:<5} {name}", c.loc_pin)
            };
            let row = egui::Button::new(RichText::new(text).monospace().size(11.5))
                .frame(false).truncate().min_size(Vec2::new(ui.available_width(), height));
            let r = ui.add(row).on_hover_text(&c.name);
            if r.clicked() {
                self.selected_tile = Some((c.x, c.y));
                self.reveal_tile = self.selected_tile;
                self.search_cache.cursor = None;
            }
        }
        ui.add_space((count - end) as f32 * stride);
        ui.skip_ahead_auto_ids(count - end);
    }

    fn canvas(&mut self, ui: &mut egui::Ui) {
        let p = pal();
        let (rect, resp) = ui.allocate_exact_size(ui.available_size(), Sense::click_and_drag());
        if rect.width() < 10.0 || rect.height() < 10.0 {
            return;
        }
        if resp.dragged() {
            self.pan += resp.drag_delta();
        }
        if resp.double_clicked() {
            self.fit();
        }
        if resp.hovered() {
            let (scroll, zd) = ui.input(|i| (i.smooth_scroll_delta.y, i.zoom_delta()));
            let factor = if (zd - 1.0).abs() > 1e-3 {
                zd
            } else if scroll.abs() > 0.1 {
                (scroll * 0.003).exp()
            } else {
                1.0
            };
            if factor != 1.0 {
                let anchor = resp.hover_pos().unwrap_or(rect.center());
                self.zoom_at(rect, anchor, factor);
            }
            let (f, plus, minus) = ui.input(|i| {
                (
                    i.key_pressed(egui::Key::F),
                    i.key_pressed(egui::Key::Plus) || i.key_pressed(egui::Key::Equals),
                    i.key_pressed(egui::Key::Minus),
                )
            });
            if f && !ui.ctx().wants_keyboard_input() {
                self.fit();
            }
            if plus && !ui.ctx().wants_keyboard_input() {
                self.zoom_at(rect, rect.center(), 1.25);
            }
            if minus && !ui.ctx().wants_keyboard_input() {
                self.zoom_at(rect, rect.center(), 0.8);
            }
        }

        if let Some(xy) = self.reveal_tile.take() {
            let pt = self.die_view(rect).center(xy);
            if !rect.shrink(12.0).contains(pt) {
                self.pan += rect.center() - pt;
            }
        }
        let painter = ui.painter_at(rect);
        let v = self.die_view(rect);
        let ts = v.ts;
        let die_rect = Rect::from_min_size(v.origin, Vec2::new(v.gw as f32 * ts, v.gh as f32 * ts));
        painter.rect_filled(die_rect.expand(6.0), 6.0, p.surface);
        painter.rect_stroke(die_rect.expand(6.0), 6.0, theme::stroke(1.0, p.border_strong));

        let hovered = resp.hover_pos().and_then(|hp| v.tile_at(hp));
        if resp.clicked() {
            self.search_cache.cursor = None;
            self.selected_tile = hovered;
            self.reveal_tile = hovered;
        }
        let gap = (ts * 0.08).clamp(0.0, 2.0);
        let rounding = Rounding::same((ts * 0.12).clamp(0.0, 2.0));

        // Limit both placement and coordinate work to the viewport when zoomed.
        let x0 = ((rect.left() - v.origin.x) / ts).floor() as u32;
        let x1 = (((rect.right() - v.origin.x) / ts).ceil() as u32).min(v.gw);
        let r0 = ((rect.top() - v.origin.y) / ts).floor() as u32;
        let r1 = (((rect.bottom() - v.origin.y) / ts).ceil() as u32).min(v.gh);
        let tile_y = |row| if v.y_up { v.gh - 1 - row } else { row };
        let coords = self.show_coords && ts >= 30.0;
        if ts >= 3.0 {
            for row in r0..r1 {
                let y = tile_y(row);
                for x in x0..x1 {
                    let tr = v.tile_rect(x, y).shrink(gap);
                    let kind = self.tile_kinds.get(&(x, y));
                    if !self.tile_kinds.is_empty() && kind.is_none() {
                        continue; // corner / unused position
                    }
                    painter.rect_filled(tr, rounding, p.surface_alt);
                    match kind {
                        Some(TileKind::Io) => {
                            painter.rect_filled(tr, rounding, p.cat_io.gamma_multiply(0.12));
                        }
                        Some(TileKind::Ram) => {
                            painter.rect_filled(tr, rounding, p.cat_bram.gamma_multiply(0.14));
                        }
                        _ => {}
                    }
                    if coords && kind.is_some() && !self.tiles.contains_key(&(x, y)) {
                        painter.text(tr.center(), Align2::CENTER_CENTER, format!("{x},{y}"), FontId::monospace(9.0), p.text_faint);
                    }
                }
            }
        } else {
            painter.rect_filled(die_rect, 2.0, p.surface_alt);
        }

        // Occupied tiles
        let q_active = !self.search_cache.query.is_empty();
        let tile_fill = |x, y, idxs: &[usize]| {
            let tr = v.tile_rect(x, y).shrink(gap);
            if !rect.intersects(tr) {
                return None;
            }
            let density = idxs.len() as f32 / self.max_tile_density as f32;
            let fill = match self.mode {
                ChipViewMode::Resources => {
                    let best = idxs
                        .iter()
                        .map(|&i| self.cells[i].kind)
                        .max_by_key(|k| k.priority())
                        .unwrap_or(CellKind::Logic);
                    best.color().gamma_multiply(0.55 + 0.45 * density)
                }
                ChipViewMode::Heatmap => heat_color(density),
            };
            Some((tr, fill))
        };
        let occupied = |x, y, idxs: &[usize]| {
            let Some((tr, fill)) = tile_fill(x, y, idxs) else { return };
            let matched = q_active && self.search_cache.tiles.contains(&(x, y));
            let dim = q_active && !matched;
            let fill = if dim {
                fill.gamma_multiply(0.35)
            } else {
                fill
            };
            painter.rect_filled(tr, rounding, fill);
            if ts >= 28.0 && idxs.len() > 1 && self.mode == ChipViewMode::Resources {
                let cols = (idxs.len() as f32).sqrt().ceil() as usize;
                let sub = (tr.width() - 4.0) / cols.max(1) as f32;
                for (k, &ci) in idxs.iter().enumerate() {
                    let sr = Rect::from_min_size(
                        Pos2::new(tr.min.x + 2.0 + (k % cols) as f32 * sub, tr.min.y + 2.0 + (k / cols) as f32 * sub),
                        Vec2::splat((sub - 1.5).max(1.5)),
                    );
                    let color = self.cells[ci].kind.color();
                    painter.rect_filled(sr, 1.0, if dim { color.gamma_multiply(0.16) } else { color });
                }
            }
            if matched {
                painter.rect_stroke(tr, rounding, theme::stroke(3.5, p.code_bg));
                painter.rect_stroke(tr.expand(1.0), rounding, theme::stroke(2.0, p.warning));
            }
            if coords {
                let label = painter.layout_no_wrap(format!("{x},{y}"), FontId::monospace(9.0), p.text);
                let bounds = Rect::from_center_size(tr.center(), label.size());
                if bounds.width() + 3.0 <= tr.width() {
                    painter.rect_filled(bounds.expand(1.5), 2.0, p.code_bg);
                    painter.galley(bounds.min, label, p.text);
                }
            }
        };
        // For sparse or fully visible designs, scanning occupied tiles is
        // cheaper than hashing every on-screen grid position.
        let visible = x1.saturating_sub(x0).saturating_mul(r1.saturating_sub(r0));
        if (visible as usize) < self.tiles.len() / 4 {
            for row in r0..r1 {
                let y = tile_y(row);
                for x in x0..x1 {
                    if let Some(idxs) = self.tiles.get(&(x, y)) {
                        occupied(x, y, idxs);
                    }
                }
            }
        } else if ts < 28.0 && !q_active {
            // Overview tiles need one rectangle each. Append them under a
            // single paint-list lock, preserving draw order and opacity.
            painter.extend(self.tiles.iter().filter_map(|(&(x, y), idxs)| {
                let (tr, fill) = tile_fill(x, y, idxs)?;
                Some(egui::Shape::rect_filled(tr, rounding, fill))
            }));
        } else {
            for (&(x, y), idxs) in &self.tiles {
                occupied(x, y, idxs);
            }
        }

        // Connections (flylines from driver to sinks)
        let sel_idx = self.selected_net.as_ref().and_then(|n| self.net_index.get(n).copied());
        if self.show_routing {
            let budget = 30_000usize;
            let mut segs = 0usize;
            let mut drawn = 0usize;
            let mut total = 0usize;
            let stroke = theme::stroke(0.8, p.accent.gamma_multiply(if q_active { 0.09 } else { 0.28 }));
            for &ni in &self.draw_order {
                let n = &self.nets[ni];
                if n.is_critical && self.show_critical {
                    continue;
                }
                total += 1;
                let bb = v.tile_rect(n.bbox.0, n.bbox.1).union(v.tile_rect(n.bbox.2, n.bbox.3));
                if !rect.intersects(bb) {
                    continue;
                }
                if segs + n.sinks.len() > budget {
                    continue;
                }
                let p0 = v.center(n.driver);
                for &s in &n.sinks {
                    painter.line_segment([p0, v.center(s)], stroke);
                }
                segs += n.sinks.len();
                drawn += 1;
            }
            self.drawn_last = (drawn, total);
            // Search matches, critical nets and the selection are always drawn, on top.
            let hl = theme::stroke(1.4, p.warning);
            for &ni in &self.search_cache.nets {
                let n = &self.nets[ni];
                if n.sinks.len() > 2000 {
                    continue;
                }
                let p0 = v.center(n.driver);
                for &s in &n.sinks {
                    painter.line_segment([p0, v.center(s)], hl);
                }
            }
            if self.show_critical {
                let cs = theme::stroke(1.4, p.critical_path.gamma_multiply(0.7));
                for n in self.nets.iter().filter(|n| n.is_critical) {
                    let p0 = v.center(n.driver);
                    for &s in &n.sinks {
                        painter.line_segment([p0, v.center(s)], cs);
                    }
                }
            }
        } else {
            self.drawn_last = (0, 0);
        }
        if let Some(ni) = sel_idx {
            let n = &self.nets[ni];
            for &t in &n.route_pts {
                painter.rect_filled(v.tile_rect(t.0, t.1).shrink(gap), rounding, p.accent_soft);
            }
            let st = theme::stroke(2.0, p.accent);
            let p0 = v.center(n.driver);
            for &s in &n.sinks {
                painter.line_segment([p0, v.center(s)], st);
                painter.circle_filled(v.center(s), (ts * 0.12).clamp(1.5, 4.0), p.accent);
            }
            painter.circle_filled(p0, (ts * 0.2).clamp(2.5, 6.0), p.accent);
        }

        // Critical path chain
        if self.show_critical {
            draw_timing_path(&painter, &self.crit_coords, (ts * 0.2).clamp(2.5, 6.0), |c| v.center(c));
        }

        // Selection and hover outlines
        if let Some(st) = self.selected_tile {
            painter.rect_stroke(v.tile_rect(st.0, st.1).expand(1.0), rounding, theme::stroke(2.0, p.text));
        }
        if let Some(ht) = hovered {
            if Some(ht) != self.selected_tile {
                painter.rect_stroke(v.tile_rect(ht.0, ht.1), rounding, theme::stroke(1.0, p.text_muted));
            }
        }

        // Tooltip
        if let Some(ht) = hovered.filter(|_| !resp.dragged()) {
            if let Some(idxs) = self.tiles.get(&ht) {
                egui::show_tooltip_at_pointer(ui.ctx(), ui.layer_id(), egui::Id::new("chip_tile_tip"), |ui| {
                    ui.label(theme::strong(format!("X{} · Y{}", ht.0, ht.1)));
                    ui.label(theme::small(format!("{} cell{}", idxs.len(), if idxs.len() == 1 { "" } else { "s" })));
                    for &ci in idxs.iter().take(6) {
                        let c = &self.cells[ci];
                        ui.horizontal(|ui| {
                            theme::dot(ui, c.kind.color(), 3.5);
                            ui.label(RichText::new(&c.cell_type).monospace().size(11.0));
                            if !c.loc_pin.is_empty() {
                                ui.label(theme::small(format!("pin {}", c.loc_pin)));
                            }
                        });
                    }
                    if idxs.len() > 6 {
                        ui.label(theme::faint(format!("+{} more", idxs.len() - 6)));
                    }
                });
            }
        }

        // Orientation hint
        let hint = if self.y_up { "Y grows upwards" } else { "Row 0 at the top" };
        painter.text(
            rect.left_bottom() + Vec2::new(10.0, -8.0),
            Align2::LEFT_BOTTOM,
            hint,
            FontId::proportional(11.0),
            p.text_faint,
        );
    }
}

/// Use the same ring-to-dot key in the inspector and on the die. The outline
/// keeps the path legible over both saturated resources and empty tiles.
fn draw_timing_path<T: Copy>(painter: &egui::Painter, path: &[T], radius: f32, center: impl Fn(T) -> Pos2) {
    let (Some(&start), Some(&end)) = (path.first(), path.last()) else { return };
    let p = pal();
    let ink = p.critical_path;
    let outline = p.code_bg;
    for stroke in [theme::stroke(5.5, outline), theme::stroke(2.5, ink)] {
        for pair in path.windows(2) {
            painter.line_segment([center(pair[0]), center(pair[1])], stroke);
        }
    }
    let edge = theme::stroke(1.5, outline);
    for &point in path.iter().skip(1).take(path.len().saturating_sub(2)) {
        painter.circle(center(point), radius * 0.7, ink, edge);
    }
    let (a, b) = (center(start), center(end));
    let ring = radius + 1.5;
    painter.circle(a, ring + 1.0, outline, edge);
    painter.circle_stroke(a, ring, theme::stroke(2.0, ink));
    // A path can begin and end on the same tile. Keep the ring visible there.
    let tip = if a == b { radius * 0.55 } else { radius + 1.0 };
    painter.circle(b, tip, ink, edge);
}

/// `crc[1][15]` -> `crc`, `din[7]$SB_IO_IN` -> `din`.
fn base_signal_name(n: &str) -> String {
    let head = n.split('$').next().unwrap_or(n);
    let head = head.split('[').next().unwrap_or(head);
    if head.is_empty() {
        n.to_string()
    } else {
        head.to_string()
    }
}

fn heat_color(t: f32) -> Color32 {
    let p = pal();
    let t = t.clamp(0.0, 1.0);
    if t < 0.5 {
        p.success.lerp_to_gamma(p.warning, t * 2.0)
    } else {
        p.warning.lerp_to_gamma(p.danger, (t - 0.5) * 2.0)
    }
}

fn bar_frame() -> egui::Frame {
    let p = pal();
    egui::Frame::none().fill(if p.dark { p.chrome } else { p.panel }).inner_margin(Margin::symmetric(10.0, 5.0))
}

// =============================================================================================
// Pin planner
// =============================================================================================

#[derive(Clone, Debug)]
pub struct PinAssignment {
    pub port: String,
    /// `IN`, `OUT`, `INOUT`, or empty when the port is only known from the constraints file.
    pub dir: String,
    pub site: String,
    pub iostd: String,
}

#[derive(Default)]
pub struct PinPlanner {
    pub rows: Vec<PinAssignment>,
    pub selected_row: Option<usize>,
    reveal_port: bool,
    // Moving an occupied pin would also change the other port's constraints.
    move_request: Option<String>,
    pub filter: String,
    pub status_msg: String,
    pub last_sync_key: String,
    /// Top-level module the ports were taken from.
    pub top_module: String,
    status_error: bool,
    /// The next rescan is the one that `apply` causes. Its message stays.
    keep_status: bool,
    /// Ports edited in the table that are not yet written to the constraints file.
    pending: HashSet<String>,
    row_keys: Vec<String>,
    package_cache: Option<(String, String, Result<PackageInfo, String>)>,
    /// Bumped when `apply` persists changes so the next sync always reconciles and consumes `keep_status`.
    apply_gen: u64,
    /// Native constraint file name(s) that currently own each port assignment, so saving never
    /// duplicates rows across split constraint files.
    port_owners: HashMap<String, Vec<String>>,
    /// Native constraint files that existed on disk during the last sync.
    known_disk_files: BTreeSet<String>,
    /// Native constraint files that existed on disk when pending edits began (never cleared by
    /// intermediate rescans while `pending` is non-empty), so external file deletion is detected
    /// instead of silently recreating the deleted file.
    pending_disk_files: BTreeSet<String>,
    /// Snapshot of `(site, iostd)` loaded during the last sync so `Apply` only merges ports
    /// actually edited by the user and never overwrites external disk updates on untouched pins.
    loaded_values: HashMap<String, (String, String)>,
    /// Raw on-disk assignment state (`None` when both site and I/O standard are empty,
    /// `Some((site, raw_iostd))` when either is non-empty) from the last sync.
    loaded_disk_state: HashMap<String, Option<(String, String)>>,
    /// Original on-disk baseline recorded when a port first becomes pending, NEVER overwritten
    /// by intermediate rescans so conflicts arriving >2s before `Apply` (including deletions and
    /// standalone I/O-standard edits) are reliably detected.
    pending_baseline: BTreeMap<String, Option<(String, String)>>,
    /// Last synced flow name, used to clear stale per-flow constraint file tracking on chip switches.
    last_sync_flow: String,
    /// Oversized (`> MAX_EXPAND_BITS`) or parameterized vectors skipped during port expansion.
    skipped_vectors: Vec<String>,
    /// Cached project-membership filter avoiding per-frame `is_dir`/`canonicalize` syscalls.
    tab_filter: ProjectTabFilter,
    /// Throttled filesystem change-detection cache for `sync_from_editor`.
    cached_disk_hash: u64,
    cached_disk_dir: Option<PathBuf>,
    last_disk_check: Option<Instant>,
}

fn disk_state_from_parts(site: &str, io: &str) -> Option<(String, String)> {
    let s = site.trim();
    let i = io.trim();
    if s.is_empty() && i.is_empty() {
        None
    } else {
        Some((s.to_string(), i.to_string()))
    }
}

fn record_pending(
    pending: &mut HashSet<String>,
    pending_baseline: &mut BTreeMap<String, Option<(String, String)>>,
    pending_disk_files: &mut BTreeSet<String>,
    known_disk_files: &BTreeSet<String>,
    loaded_disk_state: &HashMap<String, Option<(String, String)>>,
    port: &str,
) {
    if pending.is_empty() {
        pending_disk_files.extend(known_disk_files.iter().cloned());
    }
    if pending.insert(port.to_string()) {
        pending_baseline
            .entry(port.to_string())
            .or_insert_with(|| loaded_disk_state.get(port).cloned().flatten());
    }
}

fn disk_state_eq(
    a: &Option<(String, String)>,
    b: &Option<(String, String)>,
    check_io: bool,
) -> bool {
    match (a, b) {
        (None, None) => true,
        (Some((sa, ioa)), Some((sb, iob))) => {
            sa.eq_ignore_ascii_case(sb) && (!check_io || ioa.eq_ignore_ascii_case(iob))
        }
        _ => false,
    }
}

/// True if the port has a pin that the package does not have.
fn lacks_pin(package: Option<&PackageInfo>, site: &str) -> bool {
    !site.trim().is_empty() && package.is_some_and(|info| !info.has_pin(site))
}

fn pin_count(n: usize) -> String {
    format!("{n} pin{}", if n == 1 { "" } else { "s" })
}

fn is_clock_name(port: &str) -> bool {
    let l = port.to_lowercase();
    l.contains("clk") || l.contains("clock")
}

fn dir_color(port: &str, dir: &str) -> Color32 {
    let p = pal();
    if is_clock_name(port) {
        return p.cat_clock;
    }
    match dir {
        "IN" => p.cat_logic,
        "OUT" => p.cat_io,
        "INOUT" => p.cat_bram,
        _ => p.text_muted,
    }
}

fn iostd_options(flow: &str) -> &'static [&'static str] {
    match flow {
        "ecp5" => &["LVCMOS33", "LVCMOS25", "LVCMOS18", "LVCMOS15", "LVCMOS12", "LVDS", "SSTL15_I", "HSUL12"],
        "nexus" => &["LVCMOS33", "LVCMOS25", "LVCMOS18", "LVCMOS15", "LVCMOS12", "LVDS"],
        _ => &["LVCMOS33", "LVCMOS25", "LVCMOS18", "LVCMOS15", "LVCMOS12", "LVDS25"],
    }
}

/// A project file assembled from disk (`project_dir`) overlaid with any dirty or unsaved editor buffers.
#[derive(Clone, Debug)]
pub struct ProjectFile {
    pub name: String,
    pub path: Option<PathBuf>,
    pub content: String,
}

fn paths_match(a: &Path, b: &Path) -> bool {
    if a == b {
        return true;
    }
    match (fs::canonicalize(a), fs::canonicalize(b)) {
        (Ok(x), Ok(y)) => x == y,
        _ => false,
    }
}

fn path_is_direct_child_of(path: &Path, dir: &Path, canon_dir: Option<&Path>) -> bool {
    let Some(parent) = path.parent() else {
        return false;
    };
    if parent == dir {
        return true;
    }
    if let (Some(cd), Ok(cp)) = (canon_dir, fs::canonicalize(parent)) {
        return cp == cd;
    }
    false
}

/// Caches whether open editor tabs are immediate children of `project_dir` so per-frame change
/// checks (`editor_sources_hash_cached`) perform zero `is_dir`/`canonicalize` syscalls.
#[derive(Default)]
pub struct ProjectTabFilter {
    project_dir: Option<PathBuf>,
    dir_exists: bool,
    canon_dir: Option<PathBuf>,
    membership: HashMap<PathBuf, bool>,
    fs_checks: usize,
}

impl ProjectTabFilter {
    /// Number of filesystem metadata/canonicalize checks performed by this filter.
    pub fn fs_check_count(&self) -> usize {
        self.fs_checks
    }

    /// Synchronizes cached directory state when `project_dir` changes (or on explicit refresh).
    pub fn sync_dir(&mut self, project_dir: Option<&Path>, force: bool) {
        let target = project_dir.map(Path::to_path_buf);
        if !force && self.project_dir == target {
            return;
        }
        self.project_dir = target;
        self.membership.clear();
        if let Some(dir) = project_dir {
            self.fs_checks += 1;
            self.dir_exists = dir.is_dir();
            self.canon_dir = if self.dir_exists {
                self.fs_checks += 1;
                fs::canonicalize(dir).ok()
            } else {
                None
            };
        } else {
            self.dir_exists = false;
            self.canon_dir = None;
        }
    }

    /// Returns whether `tab` belongs directly to the active `project_dir` (immediate child or
    /// unsaved buffer), caching per-path filesystem checks across frames.
    pub fn tab_belongs(&mut self, tab: &crate::editor::EditorTab) -> bool {
        if !self.dir_exists {
            return self.project_dir.is_none();
        }
        let Some(tp) = tab.path.as_deref() else {
            return true;
        };
        if let Some(&cached) = self.membership.get(tp) {
            return cached;
        }
        let Some(dir) = self.project_dir.as_deref() else {
            return true;
        };
        let belongs = if tp.parent() == Some(dir) {
            true
        } else {
            self.fs_checks += 1;
            path_is_direct_child_of(tp, dir, self.canon_dir.as_deref())
        };
        self.membership.insert(tp.to_path_buf(), belongs);
        belongs
    }

    pub fn has_active_dir(&self) -> bool {
        self.dir_exists
    }
}

fn tab_belongs_to_project(tab: &crate::editor::EditorTab, project_dir: Option<&Path>) -> bool {
    let Some(dir) = project_dir.filter(|d| d.is_dir()) else {
        return true;
    };
    match tab.path.as_deref() {
        Some(tp) => {
            let canon_dir = fs::canonicalize(dir).ok();
            path_is_direct_child_of(tp, dir, canon_dir.as_deref())
        }
        // Unsaved in-memory buffers belong to the active workspace when no disk file conflicts.
        None => true,
    }
}

fn is_relevant_project_file(name: &str) -> bool {
    is_verilog_name(name)
        || is_vhdl_name(name)
        || constraint_fmt_for(name).is_some()
        || name.eq_ignore_ascii_case("design.cfg")
}

/// Collects every HDL, constraint and `design.cfg` file in `project_dir` on disk (BOM-stripped,
/// LF-normalised), overlaid with dirty open editor buffers belonging strictly to `project_dir`.
/// Open tabs from unrelated external directories are never included when `project_dir` is set.
pub fn collect_project_files(project_dir: Option<&Path>, editor: &CodeEditor) -> Vec<ProjectFile> {
    let mut files: Vec<ProjectFile> = Vec::new();
    let active_dir = project_dir.filter(|d| d.is_dir());
    if let Some(dir) = active_dir {
        let mut disk_entries: Vec<(String, PathBuf)> = fs::read_dir(dir)
            .into_iter()
            .flatten()
            .flatten()
            .filter_map(|e| {
                let p = e.path();
                if !p.is_file() {
                    return None;
                }
                let name = e.file_name().to_string_lossy().to_string();
                is_relevant_project_file(&name).then_some((name, p))
            })
            .collect();
        disk_entries.sort_by_cached_key(|(n, _)| n.to_lowercase());
        for (name, path) in disk_entries {
            if let Ok((content, _, _)) = crate::editor::read_text_file(&path) {
                files.push(ProjectFile { name, path: Some(path), content });
            }
        }
    }

    for tab in &editor.tabs {
        if tab.unreadable || !is_relevant_project_file(&tab.name) {
            continue;
        }
        if !tab_belongs_to_project(tab, active_dir) {
            continue;
        }
        let existing = match &tab.path {
            Some(tp) => files.iter().position(|f| f.path.as_deref().is_some_and(|p| paths_match(p, tp))),
            None if active_dir.is_some() => files.iter().position(|f| f.name.eq_ignore_ascii_case(&tab.name)),
            None => None,
        };
        match existing {
            Some(idx) => {
                if tab.dirty {
                    files[idx].content = tab.content.clone();
                }
            }
            None => {
                // If an active project directory is open and a clean tab was backed by a disk
                // file that no longer exists on disk, do not reintroduce its stale buffer as live
                // project state.
                let deleted_clean_disk_tab = active_dir.is_some()
                    && !tab.dirty
                    && (tab.path.is_some() || tab.disk_fingerprint.is_some());
                if !deleted_clean_disk_tab {
                    files.push(ProjectFile {
                        name: tab.name.clone(),
                        path: tab.path.clone(),
                        content: tab.content.clone(),
                    });
                }
            }
        }
    }
    files
}

fn parse_top_from_cfg(txt: &str) -> Option<String> {
    let clean = txt.strip_prefix('\u{FEFF}').unwrap_or(txt);
    crate::core::parse_cfg_text(clean)
        .get("TOP")
        .map(|v| v.trim().to_string())
        .filter(|v| !v.is_empty())
}

/// Returns `Some(parsed_top)` when a project-local `design.cfg` tab is open and has unsaved edits,
/// so unsaved `TOP=` changes immediately take precedence over stale saved settings.
fn dirty_design_cfg_top(project_dir: Option<&Path>, editor: &CodeEditor) -> Option<Option<String>> {
    let active_dir = project_dir.filter(|d| d.is_dir());
    editor
        .tabs
        .iter()
        .find(|t| {
            t.dirty
                && !t.unreadable
                && t.name.eq_ignore_ascii_case("design.cfg")
                && tab_belongs_to_project(t, active_dir)
        })
        .map(|t| parse_top_from_cfg(&t.content))
}

fn design_cfg_top(project_dir: Option<&Path>, editor: &CodeEditor) -> Option<String> {
    if let Some(dirty_top) = dirty_design_cfg_top(project_dir, editor) {
        return dirty_top;
    }
    let active_dir = project_dir.filter(|d| d.is_dir());
    if let Some(dir) = active_dir {
        if let Ok((txt, _, _)) = crate::editor::read_text_file(&dir.join("design.cfg")) {
            if let Some(v) = parse_top_from_cfg(&txt) {
                return Some(v);
            }
        }
        return None;
    }
    for t in &editor.tabs {
        if t.name.eq_ignore_ascii_case("design.cfg") {
            if let Some(v) = parse_top_from_cfg(&t.content) {
                return Some(v);
            }
        }
    }
    for t in &editor.tabs {
        if !(is_verilog_name(&t.name) || is_vhdl_name(&t.name)) {
            continue;
        }
        let Some(path) = &t.path else { continue };
        for dir in path.ancestors().skip(1).take(2) {
            if let Ok((txt, _, _)) = crate::editor::read_text_file(&dir.join("design.cfg")) {
                if let Some(v) = parse_top_from_cfg(&txt) {
                    return Some(v);
                }
            }
        }
    }
    None
}

fn effective_preferred_top(
    project_dir: Option<&Path>,
    editor: &CodeEditor,
    preferred: Option<&str>,
) -> Option<String> {
    if let Some(dirty_top) = dirty_design_cfg_top(project_dir, editor) {
        return dirty_top;
    }
    preferred
        .map(str::trim)
        .filter(|p| !p.is_empty())
        .map(str::to_string)
        .or_else(|| design_cfg_top(project_dir, editor))
}

/// Resolves the active project's top module and its containing source file (covering disk files +
/// dirty open editor buffers, with dirty `design.cfg` `TOP=` taking precedence).
pub fn project_top_source(
    project_dir: Option<&Path>,
    editor: &CodeEditor,
    preferred: Option<&str>,
) -> Option<(HdlModule, ProjectFile)> {
    let all = collect_project_files(project_dir, editor);
    let hdl: Vec<&ProjectFile> = all
        .iter()
        .filter(|f| is_verilog_name(&f.name) || is_vhdl_name(&f.name))
        .collect();
    let pairs: Vec<(&str, &str)> = hdl.iter().map(|f| (f.name.as_str(), f.content.as_str())).collect();
    let pref = effective_preferred_top(project_dir, editor, preferred);
    let top = find_top_module(&pairs, pref.as_deref())?;
    let source = hdl
        .iter()
        .find(|f| {
            if is_testbench_name(&f.name) {
                return false;
            }
            if is_verilog_name(&f.name) {
                parse_verilog_modules(&f.content).iter().any(|m| m.name.eq_ignore_ascii_case(&top.name))
            } else if is_vhdl_name(&f.name) {
                parse_vhdl_entities(&f.content).iter().any(|m| m.name.eq_ignore_ascii_case(&top.name))
            } else {
                false
            }
        })
        .copied()
        .cloned()?;
    Some((top, source))
}

/// Top-level ports of the active project preserving exact declared vector indices.
pub fn project_top_ports(
    project_dir: Option<&Path>,
    editor: &CodeEditor,
    preferred: Option<&str>,
) -> Vec<crate::wizards::WizardPort> {
    let all = collect_project_files(project_dir, editor);
    let pairs: Vec<(&str, &str)> = all
        .iter()
        .filter(|f| is_verilog_name(&f.name) || is_vhdl_name(&f.name))
        .map(|f| (f.name.as_str(), f.content.as_str()))
        .collect();
    let pref = effective_preferred_top(project_dir, editor, preferred);
    let Some(top) = find_top_module(&pairs, pref.as_deref()) else {
        return Vec::new();
    };
    top.ports
        .iter()
        .map(|p| crate::wizards::WizardPort {
            name: p.name.clone(),
            range: p.range,
            unresolved_range: p.unresolved_range,
            is_input: p.dir == PortDir::In,
        })
        .collect()
}

/// Cheap filesystem-only fingerprint for project HDL, constraint and `design.cfg` files on disk.
pub fn project_disk_hash(project_dir: Option<&Path>) -> u64 {
    let mut h = DefaultHasher::new();
    project_dir.hash(&mut h);
    if let Some(dir) = project_dir.filter(|d| d.is_dir()) {
        let mut entries: Vec<(String, u64, Option<SystemTime>)> = fs::read_dir(dir)
            .into_iter()
            .flatten()
            .flatten()
            .filter_map(|e| {
                let p = e.path();
                let meta = p.metadata().ok()?;
                if !meta.is_file() {
                    return None;
                }
                let name = e.file_name().to_string_lossy().to_string();
                is_relevant_project_file(&name).then(|| (name, meta.len(), meta.modified().ok()))
            })
            .collect();
        entries.sort_by_cached_key(|(n, _, _)| n.to_lowercase());
        for (name, len, mtime) in entries {
            name.hash(&mut h);
            len.hash(&mut h);
            mtime.hash(&mut h);
        }
    }
    h.finish()
}

/// In-memory fingerprint of open editor tabs relevant to `project_dir` using cached project
/// membership so repeated frames perform zero `is_dir`/`canonicalize` filesystem calls.
pub fn editor_sources_hash_cached(
    filter: &mut ProjectTabFilter,
    project_dir: Option<&Path>,
    editor: &CodeEditor,
) -> u64 {
    filter.sync_dir(project_dir, false);
    let mut h = DefaultHasher::new();
    editor.revision.hash(&mut h);
    let active_dir = filter.has_active_dir();
    for t in &editor.tabs {
        if !t.unreadable && is_relevant_project_file(&t.name) && filter.tab_belongs(t) {
            t.id.hash(&mut h);
            t.name.hash(&mut h);
            t.path.hash(&mut h);
            t.dirty.hash(&mut h);
            if t.dirty || !active_dir || t.path.is_none() {
                t.content.hash(&mut h);
            }
        }
    }
    h.finish()
}

impl PinPlanner {
    /// Rebuild the port table from the project's HDL and constraint files on disk, overlaid with
    /// any dirty or unsaved open editor buffers belonging directly to `project_dir`. Cheap when
    /// nothing changed: filesystem checks are throttled between explicit rescans and applies.
    /// Edits made in the table and not yet applied are kept across rescans. Files for another family, which stay in
    /// the project after a change of the chip, name pins that mean nothing here.
    pub fn sync_from_editor(
        &mut self,
        editor: &CodeEditor,
        project_dir: Option<&Path>,
        flow: &str,
        device: &str,
        package: &str,
        force: bool,
    ) {
        const DISK_CHECK_INTERVAL: Duration = Duration::from_secs(2);
        let dir_buf = project_dir.map(Path::to_path_buf);
        let dir_changed = self.cached_disk_dir != dir_buf;
        let flow_changed = self.last_sync_flow != flow;
        let disk_stale = force
            || dir_changed
            || self.last_disk_check.is_none_or(|t| t.elapsed() >= DISK_CHECK_INTERVAL);
        if disk_stale {
            self.tab_filter.sync_dir(project_dir, true);
            self.cached_disk_hash = project_disk_hash(project_dir);
            self.cached_disk_dir = dir_buf;
            self.last_disk_check = Some(Instant::now());
        }

        let native = crate::workspace::constraints_ext(flow);
        let mut h = DefaultHasher::new();
        flow.hash(&mut h);
        device.hash(&mut h);
        package.hash(&mut h);
        self.apply_gen.hash(&mut h);
        self.cached_disk_hash.hash(&mut h);
        editor_sources_hash_cached(&mut self.tab_filter, project_dir, editor).hash(&mut h);
        let key = format!("{:016x}", h.finish());
        if !force && key == self.last_sync_key {
            return;
        }
        self.last_sync_key = key;
        self.move_request = None;

        if dir_changed || flow_changed {
            self.known_disk_files.clear();
            self.pending_disk_files.clear();
            self.pending_baseline.clear();
            self.last_sync_flow = flow.to_string();
        } else if !self.pending.is_empty() {
            // Freeze pre-rescan disk constraint filenames and port baselines before overwriting
            // `known_disk_files` and `loaded_disk_state` with the new rescan.
            self.pending_disk_files.extend(self.known_disk_files.iter().cloned());
            for port in &self.pending {
                self.pending_baseline
                    .entry(port.clone())
                    .or_insert_with(|| self.loaded_disk_state.get(port).cloned().flatten());
            }
        }

        let all_files = collect_project_files(project_dir, editor);

        let mut site_map: BTreeMap<String, (String, Option<String>)> = BTreeMap::new();
        self.port_owners.clear();
        self.known_disk_files.clear();
        for f in &all_files {
            if let Some(fmt) = constraint_fmt_for(&f.name).filter(|fmt| *fmt == native) {
                if f.path.as_deref().is_some_and(Path::is_file) {
                    self.known_disk_files.insert(f.name.clone());
                }
                for (port, (site, io)) in parse_pin_constraints(fmt, &f.content) {
                    let owners = self.port_owners.entry(port.clone()).or_default();
                    if !owners.iter().any(|o| o.eq_ignore_ascii_case(&f.name)) {
                        owners.push(f.name.clone());
                    }
                    let e = site_map.entry(port).or_insert((String::new(), None));
                    if !site.is_empty() {
                        e.0 = site;
                    }
                    if io.is_some() {
                        e.1 = io;
                    }
                }
            }
        }

        let files: Vec<(&str, &str)> = all_files
            .iter()
            .filter(|f| is_verilog_name(&f.name) || is_vhdl_name(&f.name))
            .map(|f| (f.name.as_str(), f.content.as_str()))
            .collect();
        let preferred = design_cfg_top(project_dir, editor);
        let top = find_top_module(&files, preferred.as_deref());
        let (ports, skipped_vectors) = top.as_ref().map(expand_ports_with_skipped).unwrap_or_default();
        self.skipped_vectors = skipped_vectors;
        self.top_module = top.as_ref().map(|m| m.name.clone()).unwrap_or_default();

        let sel_port = self.selected_row.and_then(|i| self.rows.get(i)).map(|r| r.port.clone());
        let old: HashMap<String, (String, String)> = self
            .rows
            .drain(..)
            .map(|r| (r.port, (r.site, r.iostd)))
            .collect();
        let mut rows: Vec<PinAssignment> = Vec::new();
        let mut seen: HashSet<String> = HashSet::new();
        let mut loaded_values: HashMap<String, (String, String)> = HashMap::new();
        let mut loaded_disk_state: HashMap<String, Option<(String, String)>> = HashMap::new();
        let mk = |port: String,
                  dir: String,
                  old: &HashMap<String, (String, String)>,
                  pending: &HashSet<String>,
                  loaded_values: &mut HashMap<String, (String, String)>,
                  loaded_disk_state: &mut HashMap<String, Option<(String, String)>>| {
            let from_cs = site_map.get(&port).cloned();
            let (disk_site, disk_io_raw) = match from_cs {
                Some((s, io)) => (s, io.unwrap_or_default()),
                None => (String::new(), String::new()),
            };
            let raw_state = disk_state_from_parts(&disk_site, &disk_io_raw);
            loaded_disk_state.insert(port.clone(), raw_state);
            let disk_io = if disk_io_raw.is_empty() {
                "LVCMOS33".to_string()
            } else {
                disk_io_raw
            };
            loaded_values.insert(port.clone(), (disk_site.clone(), disk_io.clone()));
            let (site, iostd) = if pending.contains(&port) {
                old.get(&port).cloned().unwrap_or((disk_site, disk_io))
            } else {
                (disk_site, disk_io)
            };
            PinAssignment {
                port,
                dir,
                site,
                iostd: if iostd.is_empty() { "LVCMOS33".into() } else { iostd },
            }
        };
        for (port, dir) in ports {
            if seen.insert(port.clone()) {
                rows.push(mk(
                    port,
                    dir.label().to_string(),
                    &old,
                    &self.pending,
                    &mut loaded_values,
                    &mut loaded_disk_state,
                ));
            }
        }
        for port in site_map.keys() {
            let has_val = !site_map[port].0.is_empty()
                || site_map[port].1.as_deref().is_some_and(|s| !s.trim().is_empty());
            if !seen.contains(port) && has_val {
                seen.insert(port.clone());
                rows.push(mk(
                    port.clone(),
                    String::new(),
                    &old,
                    &self.pending,
                    &mut loaded_values,
                    &mut loaded_disk_state,
                ));
            }
        }
        // Preserve pending constraint-only ports across intermediate rescans when their owning
        // constraint file (or line) was removed externally so Apply still detects and reports the
        // deletion conflict instead of silently discarding the pending edit.
        let mut preserved_pending: Vec<String> = self
            .pending
            .iter()
            .filter(|port| !seen.contains(*port))
            .filter(|port| {
                !self.pending_disk_files.is_empty()
                    || self.pending_baseline.get(*port).is_some_and(Option::is_some)
            })
            .cloned()
            .collect();
        preserved_pending.sort_by_cached_key(|p| p.to_lowercase());
        for port in preserved_pending {
            seen.insert(port.clone());
            rows.push(mk(
                port,
                String::new(),
                &old,
                &self.pending,
                &mut loaded_values,
                &mut loaded_disk_state,
            ));
        }
        self.pending.retain(|p| seen.contains(p));
        self.pending_baseline.retain(|p, _| self.pending.contains(p));
        if self.pending.is_empty() {
            self.pending_disk_files.clear();
        }
        self.loaded_values = loaded_values;
        self.loaded_disk_state = loaded_disk_state;
        self.rows = rows;
        self.row_keys = self.rows.iter().map(|r| r.port.to_lowercase()).collect();
        self.selected_row = sel_port.and_then(|sp| self.rows.iter().position(|r| r.port == sp));
        if std::mem::take(&mut self.keep_status) {
            return;
        }
        self.status_error = false;
        self.status_msg = if self.top_module.is_empty() {
            if files.is_empty() {
                if project_dir.is_some() {
                    "Add an HDL file to the project to list its ports.".into()
                } else {
                    "Open the design's HDL files to list its ports.".into()
                }
            } else {
                "No top-level module with ports was found in the project's HDL files.".into()
            }
        } else if self.skipped_vectors.is_empty() {
            format!("Top module {}", self.top_module)
        } else {
            let plural = if self.skipped_vectors.len() == 1 { "" } else { "s" };
            format!(
                "Top module {} — Skipped oversized/parameterized vector{plural}: {}",
                self.top_module,
                self.skipped_vectors.join(", ")
            )
        };
    }

    /// Oversized (`> MAX_EXPAND_BITS`) or parameterized vectors skipped during port expansion.
    pub fn skipped_vectors(&self) -> &[String] {
        &self.skipped_vectors
    }

    /// Marks `port` as having an unapplied edit, freezing its pre-edit disk baseline once.
    pub fn mark_pending(&mut self, port: &str) {
        record_pending(
            &mut self.pending,
            &mut self.pending_baseline,
            &mut self.pending_disk_files,
            &self.known_disk_files,
            &self.loaded_disk_state,
            port,
        );
    }

    fn ensure_package(&mut self, device: &str, package: &str) {
        let stale = match &self.package_cache {
            Some((d, p, _)) => d != device || p != package,
            None => true,
        };
        if stale {
            self.package_cache = Some((device.to_string(), package.to_string(), load_package(device, package)));
        }
    }

    fn set_status(&mut self, msg: impl Into<String>, error: bool) {
        self.status_msg = msg.into();
        self.status_error = error;
    }

    fn auto_assign(&mut self) {
        let Some((_, _, Ok(info))) = &self.package_cache else { return };
        let used: HashSet<String> = self
            .rows
            .iter()
            .filter(|r| !r.site.trim().is_empty())
            .map(|r| r.site.trim().to_uppercase())
            .collect();
        // A pin of another package is as good as none.
        let open = |r: &PinAssignment| r.site.trim().is_empty() || !info.has_pin(&r.site);
        let free: Vec<String> = info
            .pins
            .iter()
            .map(|p| p.name.clone())
            .filter(|n| !used.contains(&n.to_uppercase()))
            .collect();
        let mut pool = free.into_iter();
        let mut n = 0;
        // Clocks first so they get the lowest-numbered free pins, then everything else in order.
        let mut order: Vec<usize> = (0..self.rows.len()).collect();
        order.sort_by_key(|&i| !is_clock_name(&self.rows[i].port));
        for i in order {
            if !open(&self.rows[i]) {
                continue;
            }
            let Some(pin) = pool.next() else { break };
            self.rows[i].site = pin;
            let port = self.rows[i].port.clone();
            record_pending(
                &mut self.pending,
                &mut self.pending_baseline,
                &mut self.pending_disk_files,
                &self.known_disk_files,
                &self.loaded_disk_state,
                &port,
            );
            n += 1;
        }
        let left = self.rows.iter().filter(|r| open(r)).count();
        if n == 0 && left > 0 {
            self.set_status("No free user I/O pins are left on this package.", true);
        } else if left > 0 {
            self.set_status(format!("Assigned {}; {left} ports still need a pin (package is full).", pin_count(n)), true);
        } else {
            self.set_status(format!("Assigned {}. Apply them to write the constraints file.", pin_count(n)), false);
        }
    }

    fn apply(&mut self, editor: &mut CodeEditor, project_dir: Option<&Path>, flow: &str) {
        let (ext, fmt, lang) = match flow {
            "ice40" => ("pcf", "pcf", Lang::Pcf),
            "gowin" => ("cst", "cst", Lang::Cst),
            "cyclonev" => ("qsf", "qsf", Lang::Tcl),
            "gatemate" => ("ccf", "ccf", Lang::Plain),
            "artix7" | "spartan7" | "kintex7" | "zynq7" => ("xdc", "xdc", Lang::Xdc),
            "nexus" => ("pdc", "pdc", Lang::Pdc),
            _ => ("lpf", "lpf", Lang::Lpf),
        };
        let suffix = format!(".{ext}");
        // A pin that the package does not have would fail every build. Its port stays as it is in the file.
        let info = match &self.package_cache {
            Some((_, _, Ok(info))) => Some(info),
            _ => None,
        };
        let (wrong, rows): (Vec<_>, Vec<_>) = self.rows.iter().cloned().partition(|r| lacks_pin(info, &r.site));
        let skipped = (!wrong.is_empty()).then(|| {
            let ports = wrong.iter().take(4).map(|r| r.port.as_str()).collect::<Vec<_>>().join(", ");
            let more = if wrong.len() > 4 { format!(" and {} more", wrong.len() - 4) } else { String::new() };
            format!("Not written, because this package does not have the pin: {ports}{more}.")
        });
        let assigned = rows.iter().filter(|r| !r.site.trim().is_empty()).count();

        if let Some(dir) = project_dir.filter(|d| d.is_dir()) {
            let tab_in_dir = |t: &crate::editor::EditorTab| {
                t.name.to_lowercase().ends_with(&suffix)
                    && t.path
                        .as_deref()
                        .and_then(Path::parent)
                        .is_some_and(|parent| paths_match(parent, dir))
            };

            // Detect externally deleted native constraint files BEFORE falling into
            // `default_creating` or merging stale open tab buffers!
            let mut deleted_disk_files: BTreeSet<String> = BTreeSet::new();
            for tab in &editor.tabs {
                if tab_in_dir(tab) && tab.disk_fingerprint.is_some() && !dir.join(&tab.name).is_file() {
                    deleted_disk_files.insert(tab.name.clone());
                }
            }
            for fname in self.pending_disk_files.iter().chain(self.known_disk_files.iter()) {
                if fname.to_lowercase().ends_with(&suffix) && !dir.join(fname).is_file() {
                    deleted_disk_files.insert(fname.clone());
                }
            }
            if !deleted_disk_files.is_empty() {
                let names: Vec<&str> = deleted_disk_files.iter().map(String::as_str).collect();
                let verb = if names.len() == 1 { "was" } else { "were" };
                self.set_status(
                    format!(
                        "{} {verb} deleted on disk. Restore it or rescan before applying pins.",
                        names.join(", ")
                    ),
                    true,
                );
                return;
            }

            let existing_name: Option<String> = editor
                .tabs
                .get(editor.active)
                .filter(|t| tab_in_dir(t))
                .map(|t| t.name.clone())
                .or_else(|| editor.tabs.iter().find(|t| tab_in_dir(t)).map(|t| t.name.clone()))
                .or_else(|| {
                    let mut on_disk: Vec<String> = fs::read_dir(dir)
                        .into_iter()
                        .flatten()
                        .flatten()
                        .filter_map(|e| {
                            let p = e.path();
                            if !p.is_file() {
                                return None;
                            }
                            let n = e.file_name().to_string_lossy().to_string();
                            n.to_lowercase().ends_with(&suffix).then_some(n)
                        })
                        .collect();
                    on_disk.sort_by_cached_key(|n| n.to_lowercase());
                    on_disk.into_iter().next()
                })
                .or_else(|| {
                    editor
                        .tabs
                        .iter()
                        .find(|t| t.path.is_none() && t.name.to_lowercase().ends_with(&suffix))
                        .map(|t| t.name.clone())
                });

            // Re-read immediate project-directory native constraint files immediately before
            // merging (bypassing the 2-second sync throttle) so external disk edits on untouched
            // pins are never overwritten and split-file ownership reflects live disk state.
            let fresh_files = collect_project_files(Some(dir), editor);
            let mut fresh_owners: HashMap<String, Vec<String>> = HashMap::new();
            let mut fresh_sites: BTreeMap<String, (String, Option<String>)> = BTreeMap::new();
            for f in &fresh_files {
                if let Some(c_fmt) = constraint_fmt_for(&f.name).filter(|c_fmt| *c_fmt == fmt) {
                    for (port, (site, io)) in parse_pin_constraints(c_fmt, &f.content) {
                        let owners = fresh_owners.entry(port.clone()).or_default();
                        if !owners.iter().any(|o| o.eq_ignore_ascii_case(&f.name)) {
                            owners.push(f.name.clone());
                        }
                        let e = fresh_sites.entry(port).or_insert((String::new(), None));
                        if !site.is_empty() {
                            e.0 = site;
                        }
                        if io.is_some() {
                            e.1 = io;
                        }
                    }
                }
            }

            let (default_fname, default_creating) = match existing_name {
                Some(name) => (name, false),
                None if assigned == 0 && skipped.is_some() => {
                    self.set_status("", true);
                    self.pending.retain(|port| wrong.iter().any(|r| r.port == *port));
                    self.pending_baseline.retain(|port, _| self.pending.contains(port));
                    if self.pending.is_empty() {
                        self.pending_disk_files.clear();
                    }
                    if let Some(why) = skipped {
                        self.set_status(why, true);
                    }
                    return;
                }
                None => {
                    let stem = crate::workspace::sanitize_ident(&self.top_module);
                    let base = if stem.is_empty() { "pins".to_string() } else { stem };
                    (format!("{base}.{ext}"), true)
                }
            };

            // Merge ONLY rows the user actually edited (or all assigned rows when creating a brand
            // new constraint file). Untouched ports keep whatever is currently on disk.
            let flow_has_iostd = !matches!(flow, "ice40" | "cyclonev" | "gatemate");
            let is_edited = |r: &PinAssignment| {
                self.pending.contains(&r.port)
                    || self
                        .loaded_values
                        .get(&r.port)
                        .is_none_or(|(s, io)| s != &r.site || io != &r.iostd)
            };

            // Guard against entering `default_creating` if any edited port previously had an
            // on-disk baseline (meaning its owning constraint file disappeared on disk).
            if default_creating {
                let vanished: Vec<&str> = rows
                    .iter()
                    .filter(|r| is_edited(r))
                    .filter(|r| {
                        self.pending_baseline
                            .get(&r.port)
                            .cloned()
                            .unwrap_or_else(|| {
                                self.loaded_disk_state.get(&r.port).cloned().flatten()
                            })
                            .is_some()
                    })
                    .map(|r| r.port.as_str())
                    .collect();
                if !vanished.is_empty() {
                    self.set_status(
                        format!(
                            "The constraints file owning {} was deleted on disk. Restore it or rescan before applying pins.",
                            vanished.join(", ")
                        ),
                        true,
                    );
                    return;
                }
            }

            let mut external_conflicts: Vec<String> = Vec::new();
            let rows_to_write: Vec<PinAssignment> = if default_creating {
                rows.iter().filter(|r| !r.site.trim().is_empty()).cloned().collect()
            } else {
                rows.iter()
                    .filter(|r| is_edited(r))
                    .inspect(|r| {
                        let baseline = self
                            .pending_baseline
                            .get(&r.port)
                            .cloned()
                            .unwrap_or_else(|| {
                                self.loaded_disk_state.get(&r.port).cloned().flatten()
                            });
                        let fresh: Option<(String, String)> = fresh_sites
                            .get(&r.port)
                            .and_then(|(s, io)| disk_state_from_parts(s, io.as_deref().unwrap_or("")));
                        let target_site = r.site.trim();
                        let target_io = r.iostd.trim();
                        let matches_target = if target_site.is_empty() {
                            match &fresh {
                                None => true,
                                Some((fs, fio)) => {
                                    fs.is_empty()
                                        && (!flow_has_iostd
                                            || fio.eq_ignore_ascii_case(target_io)
                                            || (fio.is_empty()
                                                && target_io.eq_ignore_ascii_case("LVCMOS33")))
                                }
                            }
                        } else {
                            fresh.as_ref().is_some_and(|(fs, fio)| {
                                fs.eq_ignore_ascii_case(target_site)
                                    && (!flow_has_iostd
                                        || fio.eq_ignore_ascii_case(target_io)
                                        || (fio.is_empty()
                                            && target_io.eq_ignore_ascii_case("LVCMOS33")))
                            })
                        };
                        if !disk_state_eq(&fresh, &baseline, flow_has_iostd) && !matches_target {
                            match &fresh {
                                None => external_conflicts.push(format!("{} (removed on disk)", r.port)),
                                Some((fs, fio)) if fs.is_empty() && flow_has_iostd && !fio.is_empty() => {
                                    external_conflicts.push(format!("{} (disk had {fio})", r.port));
                                }
                                Some((fs, fio)) if flow_has_iostd && !fio.is_empty() => {
                                    external_conflicts.push(format!("{} (disk had {fs} / {fio})", r.port));
                                }
                                Some((fs, _)) => {
                                    external_conflicts.push(format!("{} (disk had {fs})", r.port));
                                }
                            }
                        }
                    })
                    .cloned()
                    .collect()
            };

            // Route each edited port strictly to the immediate project-dir native constraint
            // file(s) that own it; only newly assigned unowned ports go to `default_fname`.
            let mut per_file: BTreeMap<String, Vec<PinAssignment>> = BTreeMap::new();
            for row in &rows_to_write {
                let owners: Vec<String> = fresh_owners
                    .get(&row.port)
                    .into_iter()
                    .flatten()
                    .filter(|o| {
                        o.to_lowercase().ends_with(&suffix)
                            && crate::workspace::safe_file_name(o).is_some()
                            && (dir.join(o).is_file()
                                || editor.tabs.iter().any(|t| {
                                    tab_belongs_to_project(t, Some(dir))
                                        && t.name.eq_ignore_ascii_case(o)
                                }))
                    })
                    .cloned()
                    .collect();
                if !owners.is_empty() {
                    for owner in owners {
                        per_file.entry(owner).or_default().push(row.clone());
                    }
                } else if !row.site.trim().is_empty() || default_creating {
                    per_file
                        .entry(default_fname.clone())
                        .or_default()
                        .push(row.clone());
                }
            }
            if per_file.is_empty() {
                per_file.insert(default_fname.clone(), Vec::new());
            }

            // Prepare every file before persisting so read-only / symlink / decode errors abort cleanly.
            struct PreparedWrite {
                fname: String,
                creating: bool,
                merged: String,
                disk_crlf: Option<bool>,
                disk_bom: Option<bool>,
                changed: bool,
                ports: Vec<String>,
            }
            let mut prepared: Vec<PreparedWrite> = Vec::new();
            for (fname, file_rows) in per_file {
                let path = match crate::core::project_file(dir, &fname) {
                    Ok(p) => p,
                    Err(e) => {
                        self.set_status(e, true);
                        return;
                    }
                };
                let open_idx = editor.find_tab_by_path(&path).or_else(|| {
                    editor
                        .tabs
                        .iter()
                        .position(|t| t.path.is_none() && t.name.eq_ignore_ascii_case(&fname))
                });
                if let Some(i) = open_idx {
                    if editor.tabs[i].read_only || editor.tabs[i].unreadable {
                        let name = editor.tabs[i].name.clone();
                        self.set_status(format!("{name} is read-only, so the pins were not written."), true);
                        return;
                    }
                    if editor.tabs[i].dirty && editor.tabs[i].disk_changed_externally(&path) {
                        let name = editor.tabs[i].name.clone();
                        let msg = if editor.tabs[i].disk_fingerprint.is_none() {
                            format!(
                                "{name} has unsaved editor changes and a path named {name} already exists on disk. Save or reconcile {name} before applying pins."
                            )
                        } else {
                            format!(
                                "{name} has unsaved editor changes and also changed on disk. Save or reload {name} before applying pins."
                            )
                        };
                        self.set_status(msg, true);
                        return;
                    }
                }
                let existed_on_disk = path.is_file();
                let open_dirty = open_idx.is_some_and(|i| editor.tabs[i].dirty);
                let (existing_text, disk_crlf, disk_bom) =
                    if let Some(i) = open_idx.filter(|&i| editor.tabs[i].dirty || !existed_on_disk) {
                        (editor.tabs[i].content.clone(), None, None)
                    } else if existed_on_disk {
                        match crate::editor::read_text_file(&path) {
                            Ok((txt, crlf, bom)) => (txt, Some(crlf), Some(bom)),
                            Err(e) => {
                                self.set_status(format!("Could not read {fname}: {e}"), true);
                                return;
                            }
                        }
                    } else {
                        (String::new(), None, None)
                    };
                let merged = if file_rows.is_empty() && existed_on_disk {
                    existing_text.clone()
                } else {
                    merge_constraints(fmt, &existing_text, &file_rows)
                };
                let changed = !(existed_on_disk && !open_dirty && merged == existing_text);
                let ports = file_rows.iter().map(|r| r.port.clone()).collect();
                prepared.push(PreparedWrite {
                    fname,
                    creating: !existed_on_disk,
                    merged,
                    disk_crlf,
                    disk_bom,
                    changed,
                    ports,
                });
            }

            let mut saved_names: Vec<String> = Vec::new();
            let mut saved_ports: HashSet<String> = HashSet::new();
            let mut any_created = false;
            for (idx, item) in prepared.iter().enumerate() {
                if !item.changed {
                    saved_ports.extend(item.ports.iter().cloned());
                    continue;
                }
                match editor.write_project_file(
                    dir,
                    &item.fname,
                    &item.merged,
                    item.disk_crlf,
                    item.disk_bom,
                ) {
                    Ok(_) => {
                        any_created |= item.creating;
                        saved_names.push(item.fname.clone());
                        saved_ports.extend(item.ports.iter().cloned());
                    }
                    Err(e) => {
                        // A port owned by multiple split files stays pending unless EVERY owning
                        // file succeeded; exclude ports from the failed file and any unattempted files.
                        let incomplete_ports: HashSet<&str> = prepared[idx..]
                            .iter()
                            .flat_map(|p| p.ports.iter().map(String::as_str))
                            .collect();
                        let fully_saved: HashSet<String> = saved_ports
                            .into_iter()
                            .filter(|port| !incomplete_ports.contains(port.as_str()))
                            .collect();
                        if !fully_saved.is_empty() {
                            self.pending.retain(|port| !fully_saved.contains(port));
                            self.pending_baseline.retain(|port, _| self.pending.contains(port));
                            if self.pending.is_empty() {
                                self.pending_disk_files.clear();
                            }
                            for row in &self.rows {
                                if fully_saved.contains(&row.port) {
                                    self.loaded_values
                                        .insert(row.port.clone(), (row.site.clone(), row.iostd.clone()));
                                    let raw = disk_state_from_parts(
                                        &row.site,
                                        if flow_has_iostd { &row.iostd } else { "" },
                                    );
                                    self.loaded_disk_state.insert(row.port.clone(), raw);
                                }
                            }
                        }
                        if !saved_names.is_empty() {
                            self.keep_status = true;
                            self.apply_gen = self.apply_gen.wrapping_add(1);
                            self.last_disk_check = None;
                            self.set_status(
                                format!(
                                    "Saved {}, but could not save {}: {e}",
                                    saved_names.join(", "),
                                    item.fname
                                ),
                                true,
                            );
                        } else {
                            self.set_status(format!("Could not save {}: {e}", item.fname), true);
                        }
                        return;
                    }
                }
            }

            // Reconcile untouched rows with any fresh external disk updates immediately.
            let edited_set: HashSet<&str> = rows_to_write.iter().map(|r| r.port.as_str()).collect();
            for row in &mut self.rows {
                if edited_set.contains(row.port.as_str()) {
                    if !wrong.iter().any(|w| w.port == row.port) {
                        self.loaded_values
                            .insert(row.port.clone(), (row.site.clone(), row.iostd.clone()));
                        let raw = disk_state_from_parts(
                            &row.site,
                            if flow_has_iostd { &row.iostd } else { "" },
                        );
                        self.loaded_disk_state.insert(row.port.clone(), raw);
                    }
                } else if let Some((disk_site, disk_io)) = fresh_sites.get(&row.port) {
                    let raw_io = disk_io.as_deref().unwrap_or("").trim().to_string();
                    let io = if raw_io.is_empty() { "LVCMOS33".into() } else { raw_io.clone() };
                    row.site = disk_site.clone();
                    row.iostd = io.clone();
                    self.loaded_values
                        .insert(row.port.clone(), (disk_site.clone(), io));
                    self.loaded_disk_state
                        .insert(row.port.clone(), disk_state_from_parts(disk_site, &raw_io));
                } else {
                    row.site.clear();
                    row.iostd = "LVCMOS33".into();
                    self.loaded_values
                        .insert(row.port.clone(), (String::new(), "LVCMOS33".into()));
                    self.loaded_disk_state.insert(row.port.clone(), None);
                }
            }
            self.port_owners = fresh_owners;
            for saved in &saved_names {
                self.known_disk_files.insert(saved.clone());
            }

            let total_assigned = self
                .rows
                .iter()
                .filter(|r| !r.site.trim().is_empty() && !lacks_pin(info, &r.site))
                .count();
            if saved_names.is_empty() {
                self.set_status(format!("{default_fname} is already up to date."), false);
            } else {
                self.keep_status = true;
                self.apply_gen = self.apply_gen.wrapping_add(1);
                self.last_disk_check = None;
                let verb = if any_created && saved_names.len() == 1 {
                    "Created and saved"
                } else {
                    "Saved"
                };
                self.set_status(
                    format!("{verb} {} with {}.", saved_names.join(", "), pin_count(total_assigned)),
                    false,
                );
            }
            self.pending.retain(|port| wrong.iter().any(|r| r.port == *port));
            self.pending_baseline.retain(|port, _| self.pending.contains(port));
            if self.pending.is_empty() {
                self.pending_disk_files.clear();
            }
            if !external_conflicts.is_empty() {
                self.set_status(
                    format!(
                        "{} Updated ports that also changed on disk: {}.",
                        self.status_msg,
                        external_conflicts.join(", ")
                    )
                    .trim_start(),
                    false,
                );
            }
            if let Some(why) = skipped {
                self.set_status(format!("{} {why}", self.status_msg).trim_start(), true);
            }
            return;
        }

        let active_match = editor
            .tabs
            .get(editor.active)
            .is_some_and(|t| t.name.to_lowercase().ends_with(&suffix));
        let idx = if active_match {
            Some(editor.active)
        } else {
            editor.tabs.iter().position(|t| t.name.to_lowercase().ends_with(&suffix))
        };
        match idx {
            Some(i) if editor.tabs[i].read_only => {
                let name = editor.tabs[i].name.clone();
                self.set_status(format!("{name} is read-only, so the pins were not written."), true);
                return;
            }
            Some(i) => {
                let merged = merge_constraints(fmt, &editor.tabs[i].content, &rows);
                let name = editor.tabs[i].name.clone();
                if merged != editor.tabs[i].content {
                    editor.tabs[i].content = merged;
                    editor.tabs[i].dirty = true;
                    self.keep_status = true;
                    self.apply_gen = self.apply_gen.wrapping_add(1);
                    self.set_status(format!("Updated {name} with {}. Save the file to keep the changes.", pin_count(assigned)), false);
                } else {
                    self.set_status(format!("{name} is already up to date."), false);
                }
            }
            None if assigned == 0 && skipped.is_some() => self.set_status("", true),
            None => {
                let fname = format!("pins.{ext}");
                let text = merge_constraints(fmt, "", &rows);
                editor.new_tab(&fname, &text, lang);
                self.keep_status = true;
                self.apply_gen = self.apply_gen.wrapping_add(1);
                self.set_status(format!("Created {fname} with {}. Save it into the project folder.", pin_count(assigned)), false);
            }
        }
        self.pending.retain(|port| wrong.iter().any(|r| r.port == *port));
        self.pending_baseline.retain(|port, _| self.pending.contains(port));
        if let Some(why) = skipped {
            self.set_status(format!("{} {why}", self.status_msg).trim_start(), true);
        }
    }

    pub fn ui(
        &mut self,
        ui: &mut egui::Ui,
        editor: &mut CodeEditor,
        project_dir: Option<&Path>,
        flow: &str,
        device: &str,
        package: &str,
    ) -> Option<CrossProbeAction> {
        self.sync_from_editor(editor, project_dir, flow, device, package, false);
        self.ensure_package(device, package);
        let p = pal();
        let mut action = None;
        let pkg_err: Option<String> = match &self.package_cache {
            Some((_, _, Err(e))) => Some(e.clone()),
            _ => None,
        };

        egui::TopBottomPanel::top("pin_toolbar").frame(bar_frame()).show_inside(ui, |ui| {
            ui.horizontal(|ui| {
                ui.spacing_mut().item_spacing.x = 6.0;
                if theme::icon_button(ui, icon::ARROWS_CLOCKWISE, "Rescan HDL and constraints").clicked() {
                    self.sync_from_editor(editor, project_dir, flow, device, package, true);
                }
                let r = ui
                    .add_enabled_ui(pkg_err.is_none() && !self.rows.is_empty() && !matches!(flow, "cyclonev" | "gatemate"), |ui| theme::button(ui, icon::MAGIC_WAND, "Auto-assign"))
                    .inner;
                let r = match &pkg_err {
                    _ if matches!(flow, "cyclonev" | "gatemate") => r.on_disabled_hover_text("This target requires explicit pin assignments."),
                    Some(e) => r.on_disabled_hover_text(format!("Auto-assign needs the package pin list. {e}")),
                    None => r.on_hover_text("Give every unassigned port a free user I/O pin"),
                };
                if r.clicked() {
                    self.auto_assign();
                }
                let apply = ui
                    .add_enabled_ui(!self.rows.is_empty(), |ui| theme::primary_button(ui, icon::FLOPPY_DISK, "Apply to constraints"))
                    .inner
                    .on_hover_text("Merge and save these pins into the project's constraints file (other lines are kept)");
                if apply.clicked() {
                    self.apply(editor, project_dir, flow);
                }
                ui.add_space(8.0);
                // The package is also named on the diagram. Keep the search
                // field usable when zooming leaves room for only one of them.
                if !device.is_empty() && ui.available_width() >= 380.0 {
                    ui.label(theme::muted(format!("{} · {}", device, package.to_uppercase())));
                }
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    theme::search_field(ui, &mut self.filter, "Find port or pin", 150.0);
                });
            });
        });

        let info = match &self.package_cache {
            Some((_, _, Ok(info))) => Some(info),
            _ => None,
        };
        let missing = self.rows.iter().filter(|r| lacks_pin(info, &r.site)).count();
        let assigned = self.rows.iter().filter(|r| !r.site.trim().is_empty()).count() - missing;
        let mut site_count: HashMap<String, usize> = HashMap::new();
        for r in &self.rows {
            if !r.site.trim().is_empty() {
                *site_count.entry(r.site.trim().to_uppercase()).or_default() += 1;
            }
        }
        let conflicts = site_count.values().filter(|&&c| c > 1).count();
        egui::TopBottomPanel::bottom("pin_status").frame(bar_frame()).show_inside(ui, |ui| {
            ui.horizontal(|ui| {
                ui.label(theme::small(format!("{assigned} of {} ports assigned", self.rows.len())));
                if missing > 0 {
                    theme::status_chip(ui, Status::Fail, &format!("{missing} pin{} not on this package", if missing == 1 { "" } else { "s" }));
                }
                if conflicts > 0 {
                    theme::status_chip(ui, Status::Warn, &format!("{conflicts} pin conflict{}", if conflicts == 1 { "" } else { "s" }));
                }
                if !self.pending.is_empty() {
                    theme::status_chip(ui, Status::Info, &format!("{} unapplied change{}", self.pending.len(), if self.pending.len() == 1 { "" } else { "s" }));
                }
                if !self.skipped_vectors.is_empty() {
                    let plural = if self.skipped_vectors.len() == 1 { "" } else { "s" };
                    theme::status_chip(
                        ui,
                        Status::Warn,
                        &format!("{} skipped vector{plural}", self.skipped_vectors.len()),
                    )
                    .on_hover_text(format!(
                        "Skipped oversized/parameterized vector{plural}: {}",
                        self.skipped_vectors.join(", ")
                    ));
                }
                if !self.status_msg.is_empty() {
                    ui.label(theme::faint("·"));
                    let col = if self.status_error { p.danger } else { p.text_muted };
                    ui.label(RichText::new(&self.status_msg).size(11.5).color(col));
                }
            });
        });

        let avail_w = ui.available_width();
        // A saved split from a larger window must leave room for package labels.
        let package_width = (avail_w * 0.43).clamp(260.0, 460.0);
        let max_table = (avail_w - package_width).max(320.0);
        let pins = egui::SidePanel::left("pin_table")
            .resizable(true)
            .default_width((avail_w * 0.5).clamp(320.0, max_table))
            .width_range(320.0..=max_table)
            .frame(egui::Frame::none().fill(p.panel).stroke(theme::stroke(1.0, p.divider)).inner_margin(Margin::same(10.0)))
            .show_inside(ui, |ui| {
                if let Some(a) = self.table(ui, flow, &site_count) {
                    action = Some(a);
                }
            });
        theme::resize_grip(&pins.response, egui::panel::Side::Left, "pin_table");
        egui::CentralPanel::default()
            .frame(egui::Frame::none().fill(p.bg).inner_margin(Margin::same(12.0)))
            .show_inside(ui, |ui| {
                let cache = self.package_cache.take();
                match &cache {
                    Some((_, _, Ok(info))) => {
                        egui::ScrollArea::vertical().id_salt("package_view").auto_shrink([false, false]).show(ui, |ui| {
                            self.package_view(ui, info, device);
                        });
                    }
                    Some((_, _, Err(e))) => {
                        theme::empty_state(ui, icon::CPU, "Package pins unavailable", e, None);
                    }
                    None => {}
                }
                self.package_cache = cache;
            });
        self.confirm_move(ui.ctx());
        action
    }

    fn table(&mut self, ui: &mut egui::Ui, flow: &str, site_count: &HashMap<String, usize>) -> Option<CrossProbeAction> {
        let p = pal();
        let mut action = None;
        if self.rows.is_empty() {
            theme::empty_state(
                ui,
                icon::PLUGS,
                "No ports found",
                "Open the design's top-level HDL file to list its ports here.",
                None,
            );
            return None;
        }
        let vis = self.visible_ports();
        let show_iostd = !matches!(flow, "ice40" | "cyclonev" | "gatemate");
        let pkg = match &self.package_cache {
            Some((_, _, Ok(info))) => Some(info),
            _ => None,
        };
        let row_h = 28.0;
        let dir_w = 48.0;
        let pin_w = 72.0;
        let io_w = if show_iostd { 116.0 } else { 0.0 };
        let btn_w = 28.0;
        let sp = 8.0;
        let port_w = (ui.available_width() - dir_w - pin_w - io_w - btn_w - sp * 4.0).clamp(80.0, 320.0);

        // Header
        ui.horizontal(|ui| {
            ui.spacing_mut().item_spacing.x = sp;
            let hdr = |ui: &mut egui::Ui, w: f32, t: &str| {
                ui.add_sized([w, 18.0], egui::Label::new(RichText::new(t).size(11.5).color(p.text_faint)));
            };
            let (r, _) = ui.allocate_exact_size(Vec2::new(port_w, 18.0), Sense::hover());
            ui.painter().text(r.left_center() + Vec2::new(6.0, 0.0), Align2::LEFT_CENTER, "Port", FontId::proportional(11.5), p.text_faint);
            hdr(ui, dir_w, "Dir");
            hdr(ui, pin_w, "Pin");
            if show_iostd {
                hdr(ui, io_w, "I/O standard");
            }
        });
        theme::hline(ui);

        if vis.is_empty() {
            ui.add_space(12.0);
            ui.label(theme::muted("No ports match the filter."));
            return None;
        }
        let opts = iostd_options(flow);
        let mut scroll = egui::ScrollArea::vertical().id_salt("pin_table_rows").auto_shrink([false, false]);
        if std::mem::take(&mut self.reveal_port) {
            if let Some(pos) = vis.iter().position(|&i| self.selected_row == Some(i)) {
                let y = pos as f32 * (row_h + ui.spacing().item_spacing.y);
                scroll = scroll.vertical_scroll_offset((y - (ui.available_height() - row_h) / 2.0).max(0.0));
            }
        }
        scroll
            .show_rows(ui, row_h, vis.len(), |ui, range| {
                for &i in &vis[range] {
                    ui.horizontal(|ui| {
                        ui.set_height(row_h);
                        ui.spacing_mut().item_spacing.x = sp;
                        let sel = self.selected_row == Some(i);
                        let row = &mut self.rows[i];
                        let (rect, resp) = ui.allocate_exact_size(Vec2::new(port_w, row_h - 4.0), Sense::click());
                        let bg = if sel {
                            p.selected
                        } else if resp.hovered() {
                            p.surface_alt
                        } else {
                            Color32::TRANSPARENT
                        };
                        ui.painter().rect_filled(rect, 5.0, bg);
                        if sel {
                            ui.painter().rect_filled(Rect::from_min_size(rect.min, Vec2::new(3.0, rect.height())), 1.5, p.accent);
                        }
                        theme::interaction_outline(ui, &resp);
                        ui.painter().with_clip_rect(rect.shrink(2.0)).text(
                            rect.left_center() + Vec2::new(6.0, 0.0),
                            Align2::LEFT_CENTER,
                            &row.port,
                            FontId::monospace(12.0),
                            if sel { p.text } else { p.text_muted },
                        );
                        if resp.on_hover_cursor(egui::CursorIcon::PointingHand)
                            .on_hover_text(format!("{}\nSelect this port, then click a pin in the package view.", row.port)).clicked() {
                            self.selected_row = if sel { None } else { Some(i) };
                        }
                        let dir_txt = if row.dir.is_empty() { "—" } else { row.dir.as_str() };
                        ui.add_sized(
                            [dir_w, row_h - 4.0],
                            egui::Label::new(RichText::new(dir_txt).font(theme::semibold(12.0)).color(dir_color(&row.port, &row.dir))),
                        );
                        let site_up = row.site.trim().to_uppercase();
                        let dup = !site_up.is_empty() && site_count.get(&site_up).copied().unwrap_or(0) > 1;
                        let invalid = lacks_pin(pkg, &site_up);
                        let mut te = egui::TextEdit::singleline(&mut row.site)
                            .desired_width(pin_w)
                            .font(FontId::monospace(12.0))
                            .hint_text("—");
                        if invalid {
                            te = te.text_color(p.danger);
                        } else if dup {
                            te = te.text_color(p.warning);
                        }
                        let mut r = ui.add(te);
                        if invalid {
                            ui.painter().rect_stroke(r.rect.expand(1.0), 4.0, theme::stroke(1.5, p.danger));
                            r = r.on_hover_text("Not a user I/O pin on this package");
                        } else if dup {
                            r = r.on_hover_text("This pin is assigned to more than one port");
                        }
                        if r.changed() {
                            record_pending(
                                &mut self.pending,
                                &mut self.pending_baseline,
                                &mut self.pending_disk_files,
                                &self.known_disk_files,
                                &self.loaded_disk_state,
                                &row.port,
                            );
                        }
                        if show_iostd {
                            let before = row.iostd.clone();
                            egui::ComboBox::from_id_salt(("pin_iostd", i))
                                .width(io_w - 8.0)
                                .selected_text(RichText::new(&row.iostd).size(12.0))
                                .show_ui(ui, |ui| {
                                    for s in opts {
                                        ui.selectable_value(&mut row.iostd, s.to_string(), *s);
                                    }
                                });
                            if row.iostd != before {
                                record_pending(
                                    &mut self.pending,
                                    &mut self.pending_baseline,
                                    &mut self.pending_disk_files,
                                    &self.known_disk_files,
                                    &self.loaded_disk_state,
                                    &row.port,
                                );
                            }
                        }
                        if theme::icon_button(ui, icon::CROSSHAIR, "Show on the chip planner").clicked() {
                            action = Some(CrossProbeAction::HighlightChipPin {
                                port: row.port.clone(),
                                site: row.site.trim().to_string(),
                            });
                        }
                    });
                }
            });
        action
    }

    fn matches_filter(&self, i: usize, query: &str) -> bool {
        query.is_empty()
            || self.row_keys.get(i).is_some_and(|k| k.contains(query))
            || self.rows[i].site.to_lowercase().contains(query)
    }

    fn visible_ports(&mut self) -> Vec<usize> {
        let query = self.filter.trim().to_lowercase();
        let visible: Vec<_> = (0..self.rows.len()).filter(|&i| self.matches_filter(i, &query)).collect();
        // Package clicks must never alter a selection hidden by the filter.
        if self.selected_row.is_some_and(|i| !visible.contains(&i)) {
            self.selected_row = None;
            self.move_request = None;
        }
        visible
    }

    fn click_pin(&mut self, pin: &str) {
        let owner = self.rows.iter().position(|r| r.site.trim().eq_ignore_ascii_case(pin));
        match (self.selected_row, owner) {
            (None, Some(i)) => {
                if !self.matches_filter(i, &self.filter.trim().to_lowercase()) {
                    self.filter.clear();
                }
                self.selected_row = Some(i);
                self.reveal_port = true;
            }
            (Some(i), Some(j)) if i == j => self.reveal_port = true,
            (Some(_), Some(_)) => self.move_request = Some(pin.to_owned()),
            (_, None) => self.assign_pin(pin),
        }
    }

    fn confirm_move(&mut self, ctx: &egui::Context) {
        let Some(pin) = self.move_request.take() else { return };
        let Some(row) = self.selected_row.and_then(|i| self.rows.get(i)) else { return };
        let owners = self.rows.iter()
            .filter(|r| r.site.trim().eq_ignore_ascii_case(&pin))
            .map(|r| r.port.as_str()).collect::<Vec<_>>().join(", ");
        if owners.is_empty() { return; }
        let mut open = true;
        let mut confirm = false;
        let mut cancel = false;
        theme::modal(ctx, "pin_move", "Move assigned pin?", 400.0, &mut open, |ui| {
            ui.label(format!("Assign pin {pin} to {}? This will remove it from {owners}.", row.port));
            if !row.site.trim().is_empty() {
                ui.label(theme::muted(format!("{} currently uses pin {}.", row.port, row.site)));
            }
            theme::dialog_footer(ui, |ui| {
                confirm = theme::primary_button(ui, icon::ARROWS_LEFT_RIGHT, "Move pin").clicked();
                cancel = theme::button(ui, "", "Cancel").clicked();
            });
        });
        if confirm {
            self.assign_pin(&pin);
        } else if open && !cancel {
            self.move_request = Some(pin);
        }
    }

    fn assign_pin(&mut self, pin: &str) {
        let Some(sel) = self.selected_row else {
            self.set_status("Select a port in the table first, then click a pin.", false);
            return;
        };
        let up = pin.to_uppercase();
        for (i, r) in self.rows.iter_mut().enumerate() {
            if i != sel && r.site.trim().eq_ignore_ascii_case(&up) {
                r.site.clear();
                record_pending(
                    &mut self.pending,
                    &mut self.pending_baseline,
                    &mut self.pending_disk_files,
                    &self.known_disk_files,
                    &self.loaded_disk_state,
                    &r.port,
                );
            }
        }
        let Some(row) = self.rows.get_mut(sel) else { return };
        row.site = pin.to_string();
        let port = row.port.clone();
        record_pending(
            &mut self.pending,
            &mut self.pending_baseline,
            &mut self.pending_disk_files,
            &self.known_disk_files,
            &self.loaded_disk_state,
            &port,
        );
        self.set_status(format!("{port} → pin {pin}"), false);
        let n = self.rows.len();
        let query = self.filter.trim().to_lowercase();
        self.selected_row = (1..n)
            .map(|k| (sel + k) % n)
            .find(|&k| self.rows[k].site.trim().is_empty() && self.matches_filter(k, &query))
            .or_else(|| self.matches_filter(sel, &query).then_some(sel));
        self.reveal_port = self.selected_row.is_some();
    }

    fn package_view(&mut self, ui: &mut egui::Ui, info: &PackageInfo, device: &str) {
        let p = pal();
        // The shape also identifies reserved pins when the colours are hard to tell apart.
        let items = [
            (p.cat_logic, "Input", false),
            (p.cat_io, "Output", false),
            (p.cat_bram, "Bidirectional", false),
            (p.cat_clock, "Clock", false),
            (p.border_strong, "Free I/O", false),
            (p.divider, "Power / config", true),
        ];
        egui::Grid::new("pkg_legend").num_columns(3).spacing(Vec2::new(14.0, 4.0)).show(ui, |ui| {
            for (k, (c, t, hollow)) in items.iter().enumerate() {
                ui.horizontal(|ui| {
                    ui.spacing_mut().item_spacing.x = 5.0;
                    if *hollow {
                        let (r, _) = ui.allocate_exact_size(Vec2::splat(11.0), Sense::hover());
                        ui.painter().circle_stroke(r.center(), 4.0, theme::stroke(1.2, *c));
                    } else {
                        theme::dot(ui, *c, 4.5);
                    }
                    ui.label(theme::small(*t));
                });
                if k % 3 == 2 {
                    ui.end_row();
                }
            }
        });
        if let Some(row) = self.selected_row.and_then(|i| self.rows.get(i)) {
            ui.horizontal_wrapped(|ui| {
                ui.label(theme::strong(&row.port));
                ui.label(theme::small("Choose a pin on the package"));
                if theme::ghost_button(ui, icon::X, "Deselect").clicked() {
                    self.selected_row = None;
                }
            });
        } else {
            ui.label(theme::small(format!("{} user I/O pins · Click an assigned pin to find its port.", info.pins.len())));
        }
        ui.add_space(6.0);

        let assigned: HashMap<String, (String, String)> = self
            .rows
            .iter()
            .filter(|r| !r.site.trim().is_empty())
            .map(|r| (r.site.trim().to_uppercase(), (r.port.clone(), r.dir.clone())))
            .collect();
        let sel_site = self
            .selected_row
            .and_then(|i| self.rows.get(i))
            .map(|r| r.site.trim().to_uppercase())
            .filter(|s| !s.is_empty());
        let sel_port = self.selected_row.and_then(|i| self.rows.get(i)).map(|r| r.port.clone());

        // Keep the pin labels inside the drawing, including when the console
        // is open. The containing scroll area exposes the rest of the drawing.
        let width = ui.available_width();
        let size = Vec2::new(width, ui.available_height().max(width.min(280.0)));
        let (rect, resp) = ui.allocate_exact_size(size, Sense::click());
        if rect.width() < 60.0 || !ui.is_rect_visible(rect) {
            return;
        }
        let painter = ui.painter_at(rect);
        let hover = resp.hover_pos();
        let mut hovered: Option<String> = None;

        let pin_fill = |name: &str| -> (Color32, bool) {
            let up = name.to_uppercase();
            if let Some((port, dir)) = assigned.get(&up) {
                (dir_color(port, dir), true)
            } else if info.has_pin(name) {
                (p.border_strong, true)
            } else {
                (p.divider, false)
            }
        };

        match &info.layout {
            PackageLayout::Perimeter { total } => {
                let total = *total;
                let per_side = (total / 4).max(1);
                let margin = 46.0;
                let side = (rect.width().min(rect.height()) - margin * 2.0).max(1.0);
                let body = Rect::from_center_size(rect.center(), Vec2::splat(side));
                painter.rect_filled(body, 8.0, p.surface);
                painter.rect_stroke(body, 8.0, theme::stroke(1.0, p.border_strong));
                painter.circle_filled(body.left_top() + Vec2::splat(14.0), 4.0, p.text_faint);
                let label = format!("{}\n{}", device, info.package.to_uppercase());
                let font = theme::medium(if side < 160.0 { 12.0 } else { 14.0 });
                let galley = painter.layout(label, font, p.text_muted, (side - 12.0).max(1.0));
                if galley.size().y + 36.0 <= side {
                    painter.galley(body.center() - galley.size() * 0.5, galley, p.text_muted);
                }
                let step = side / (per_side as f32 + 1.0);
                let plen = 16.0f32;
                let pw = (step * 0.6).clamp(1.5, 9.0);
                let label_every = if step >= 16.0 { 1 } else if step >= 7.0 { 5 } else { 10 };
                for num in 1..=total {
                    let side_idx = (num - 1) / per_side;
                    let k = ((num - 1) % per_side) as f32 + 1.0;
                    let (pr, lpos, align) = match side_idx {
                        0 => (
                            Rect::from_min_size(Pos2::new(body.left() - plen, body.top() + k * step - pw * 0.5), Vec2::new(plen, pw)),
                            Pos2::new(body.left() - plen - 4.0, body.top() + k * step),
                            Align2::RIGHT_CENTER,
                        ),
                        1 => (
                            Rect::from_min_size(Pos2::new(body.left() + k * step - pw * 0.5, body.bottom()), Vec2::new(pw, plen)),
                            Pos2::new(body.left() + k * step, body.bottom() + plen + 3.0),
                            Align2::CENTER_TOP,
                        ),
                        2 => (
                            Rect::from_min_size(Pos2::new(body.right(), body.bottom() - k * step - pw * 0.5), Vec2::new(plen, pw)),
                            Pos2::new(body.right() + plen + 4.0, body.bottom() - k * step),
                            Align2::LEFT_CENTER,
                        ),
                        _ => (
                            Rect::from_min_size(Pos2::new(body.right() - k * step - pw * 0.5, body.top() - plen), Vec2::new(pw, plen)),
                            Pos2::new(body.right() - k * step, body.top() - plen - 3.0),
                            Align2::CENTER_BOTTOM,
                        ),
                    };
                    let name = num.to_string();
                    let (col, io) = pin_fill(&name);
                    if io {
                        painter.rect_filled(pr, 1.5, col);
                    } else {
                        painter.rect_stroke(pr, 1.5, theme::stroke(1.0, col));
                    }
                    if sel_site.as_deref() == Some(name.as_str()) {
                        painter.rect_stroke(pr.expand(1.5), 2.0, theme::stroke(1.5, p.text));
                    }
                    if num == 1 || num % label_every == 0 {
                        painter.text(lpos, align, &name, FontId::monospace(9.0), p.text_faint);
                    }
                    // Do not let one pin's hit target overlap the next pin.
                    let slop = ((step - pw) * 0.5).clamp(0.0, 2.0);
                    if hover.is_some_and(|h| pr.expand(slop).contains(h)) {
                        hovered = Some(if io { name } else { format!("~{name}") });
                    }
                }
            }
            PackageLayout::Grid { rows, cols } => {
                let nr = rows.len().max(1) as f32;
                let nc = *cols as f32;
                let step = ((rect.width() - 40.0) / nc).min((rect.height() - 40.0) / nr).clamp(4.0, 40.0);
                let size = Vec2::new(nc * step, nr * step);
                let origin = rect.center() - size * 0.5 + Vec2::new(10.0, 10.0);
                let body = Rect::from_min_size(origin, size).expand(step * 0.4);
                painter.rect_filled(body, 8.0, p.surface);
                painter.rect_stroke(body, 8.0, theme::stroke(1.0, p.border_strong));
                let rad = (step * 0.34).clamp(1.5, 12.0);
                let label_every: u32 = if step >= 14.0 { 1 } else if step >= 8.0 { 2 } else { 5 };
                for c in 0..*cols {
                    if (c + 1) % label_every == 0 || c == 0 {
                        painter.text(
                            Pos2::new(origin.x + (c as f32 + 0.5) * step, body.top() - 4.0),
                            Align2::CENTER_BOTTOM,
                            format!("{}", c + 1),
                            FontId::monospace(9.0),
                            p.text_faint,
                        );
                    }
                }
                for (ri, rname) in rows.iter().enumerate() {
                    let cy = origin.y + (ri as f32 + 0.5) * step;
                    if (ri as u32).is_multiple_of(label_every) || step >= 8.0 {
                        painter.text(Pos2::new(body.left() - 6.0, cy), Align2::RIGHT_CENTER, rname, FontId::monospace(9.0), p.text_faint);
                    }
                    for c in 0..*cols {
                        let name = format!("{}{}", rname, c + 1);
                        let center = Pos2::new(origin.x + (c as f32 + 0.5) * step, cy);
                        let (col, io) = pin_fill(&name);
                        let r = if io { rad } else { (rad * 0.68).max(1.25) };
                        if io {
                            painter.circle_filled(center, r, col);
                        } else {
                            painter.circle_stroke(center, r, theme::stroke(1.0, col));
                        }
                        if sel_site.as_deref() == Some(name.as_str()) {
                            painter.circle_stroke(center, rad + 2.0, theme::stroke(1.5, p.text));
                        }
                        if hover.is_some_and(|h| h.distance(center) <= (rad + 1.5).min(step * 0.5)) {
                            hovered = Some(if io { name } else { format!("~{name}") });
                        }
                    }
                }
            }
            PackageLayout::Banks { rows, cols } => {
                let nr = rows.len().max(1) as f32;
                let nc = cols.len().max(1) as f32;
                let step = ((rect.width() - 52.0) / nc).min((rect.height() - 44.0) / nr).clamp(6.0, 40.0);
                let size = Vec2::new(nc * step, nr * step);
                let origin = rect.center() - size * 0.5 + Vec2::new(14.0, 12.0);
                let body = Rect::from_min_size(origin, size).expand(step * 0.4);
                painter.rect_filled(body, 8.0, p.surface);
                painter.rect_stroke(body, 8.0, theme::stroke(1.0, p.border_strong));
                let rad = (step * 0.34).clamp(2.0, 12.0);
                let label_every: usize = if step >= 18.0 { 1 } else if step >= 10.0 { 2 } else { 3 };
                for (c, cname) in cols.iter().enumerate() {
                    if c.is_multiple_of(label_every) {
                        painter.text(
                            Pos2::new(origin.x + (c as f32 + 0.5) * step, body.top() - 4.0),
                            Align2::CENTER_BOTTOM,
                            cname,
                            FontId::monospace(9.0),
                            p.text_faint,
                        );
                    }
                }
                for (ri, bank) in rows.iter().enumerate() {
                    let cy = origin.y + (ri as f32 + 0.5) * step;
                    painter.text(Pos2::new(body.left() - 6.0, cy), Align2::RIGHT_CENTER, bank, FontId::monospace(9.5), p.text_faint);
                    for (c, pad) in cols.iter().enumerate() {
                        let name = format!("IO_{bank}_{pad}");
                        let center = Pos2::new(origin.x + (c as f32 + 0.5) * step, cy);
                        let (col, io) = pin_fill(&name);
                        let r = if io { rad } else { (rad * 0.68).max(1.25) };
                        if io {
                            painter.circle_filled(center, r, col);
                        } else {
                            painter.circle_stroke(center, r, theme::stroke(1.0, col));
                        }
                        if sel_site.as_deref() == Some(name.as_str()) {
                            painter.circle_stroke(center, rad + 2.0, theme::stroke(1.5, p.text));
                        }
                        if hover.is_some_and(|h| h.distance(center) <= (rad + 1.5).min(step * 0.5)) {
                            hovered = Some(if io { name } else { format!("~{name}") });
                        }
                    }
                }
            }
        }

        if let Some(h) = hovered {
            let non_io = h.starts_with('~');
            let name = h.trim_start_matches('~').to_string();
            if !non_io {
                ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
            }
            egui::show_tooltip_at_pointer(ui.ctx(), ui.layer_id(), egui::Id::new("pin_tip"), |ui| {
                ui.label(theme::strong(format!("Pin {name}")));
                if non_io {
                    ui.label(theme::small("Power, configuration or not connected"));
                    return;
                }
                if let Some(pp) = info.pin(&name) {
                    let mut meta = Vec::new();
                    if let Some(b) = pp.bank {
                        meta.push(format!("Bank {b}"));
                    }
                    if !pp.function.is_empty() {
                        meta.push(pp.function.clone());
                    }
                    if !meta.is_empty() {
                        ui.label(theme::small(meta.join(" · ")));
                    }
                }
                match assigned.get(&name.to_uppercase()) {
                    Some((port, dir)) => {
                        ui.label(RichText::new(format!("{port}  {dir}")).monospace().color(dir_color(port, dir)));
                        if let Some(target) = sel_port.as_ref().filter(|t| *t != port) {
                            ui.label(theme::small(format!("Click to review moving this pin to {target}")));
                        } else {
                            ui.label(theme::small("Click to show this port in the table"));
                        }
                    }
                    None => match &sel_port {
                        Some(sp) => {
                            ui.label(theme::small(format!("Click to assign {sp}")));
                        }
                        None => {
                            ui.label(theme::small("Free. Select a port to assign it here."));
                        }
                    },
                }
            });
            if resp.clicked() && !non_io {
                self.click_pin(&name);
                ui.ctx().request_repaint();
            }
        }
    }
}

// =============================================================================================
// Tests
// =============================================================================================

#[cfg(test)]
mod tests {
    use super::*;

    fn share() -> Option<PathBuf> {
        let p = Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("toolchain").join("share");
        p.is_dir().then_some(p)
    }

    fn testdata(name: &str) -> String {
        fs::read_to_string(Path::new(env!("CARGO_MANIFEST_DIR")).join("testdata").join(name)).unwrap()
    }

    fn pin(i: u32) -> PlacedCell {
        PlacedCell {
            name: format!("port_{i}"),
            kind: CellKind::Io,
            x: i, y: 1,
            loc_pin: format!("P{i}"),
            search_key: format!("port_{i}\nio\np{i}"),
            bel: String::new(), cell_type: "IO".into(), src: None, nets: vec![],
        }
    }

    #[test]
    fn chip_search_keyboard_visits_each_match_and_clears_stale_selection() {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let mut cp = ChipPlanner::new();
        cp.cells = vec![pin(0), pin(1)];
        cp.nets.push(RoutedNet {
            name: "Port_bus".into(), name_lc: "port_bus".into(), driver: (3, 1),
            sinks: vec![(0, 1)], is_clock: false, is_critical: false, src: None,
            route_pts: vec![], bbox: (0, 1, 3, 1),
        });
        let draw = |cp: &mut ChipPlanner, events, modifiers| {
            let input = egui::RawInput {
                screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(220.0, 180.0))),
                events, modifiers, ..Default::default()
            };
            ctx.run(input, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| cp.search_controls(ui));
            })
        };
        let none = egui::Modifiers::NONE;
        draw(&mut cp, vec![], none);
        cp.request_search();
        draw(&mut cp, vec![], none);
        draw(&mut cp, vec![egui::Event::Text("Port".into())], none);
        let frame = draw(&mut cp, vec![], none);
        assert_eq!(cp.search_cache.len(), 3);
        assert_eq!(frame.shapes.iter().filter(|s| matches!(&s.shape, egui::Shape::Text(t) if t.galley.text() == icon::X)).count(), 1);
        let press = |cp: &mut ChipPlanner, key, modifiers| {
            let event = |pressed| egui::Event::Key { key, physical_key: None, pressed, repeat: false, modifiers };
            draw(cp, vec![event(true), event(false)], modifiers);
        };
        press(&mut cp, egui::Key::Enter, none);
        assert_eq!(cp.selected_net.as_deref(), Some("Port_bus"));
        press(&mut cp, egui::Key::Enter, none);
        assert_eq!(cp.selected_tile, Some((0, 1)));
        assert!(cp.selected_net.is_none());
        press(&mut cp, egui::Key::Enter, egui::Modifiers::SHIFT);
        assert_eq!(cp.selected_net.as_deref(), Some("Port_bus"));
        press(&mut cp, egui::Key::Enter, egui::Modifiers::SHIFT);
        assert_eq!(cp.selected_tile, Some((1, 1)));
        draw(&mut cp, vec![egui::Event::Text("missing".into())], none);
        assert_eq!(cp.search_cache.len(), 0);
        assert!(cp.selected_tile.is_none() && cp.reveal_tile.is_none());
        press(&mut cp, egui::Key::Escape, none);
        assert!(cp.search.is_empty());
    }

    #[test]
    fn zoomed_placement_reveals_offscreen_matches_in_both_device_orientations() {
        let ctx = egui::Context::default();
        let mut cp = ChipPlanner::new();
        cp.grid_w = 100;
        cp.grid_h = 100;
        cp.zoom = 40.0;
        cp.show_coords = true;
        cp.max_tile_density = 1;
        for x in 0..100 {
            for y in 0..100 {
                cp.tile_kinds.insert((x, y), TileKind::Logic);
                let i = cp.cells.len();
                cp.cells.push(PlacedCell { y, ..pin(x) });
                cp.tiles.insert((x, y), vec![i]);
            }
        }
        let draw = |cp: &mut ChipPlanner| {
            let input = egui::RawInput {
                screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(520.0, 420.0))),
                ..Default::default()
            };
            ctx.run(input, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| cp.canvas(ui));
            })
        };
        for y_up in [true, false] {
            cp.y_up = y_up;
            cp.pan = Vec2::ZERO;
            cp.reveal_tile = Some((99, 0));
            let frame = draw(&mut cp);
            assert!(cp.reveal_tile.is_none());
            assert!(frame.shapes.iter().any(|s| matches!(&s.shape,
                egui::Shape::Text(t) if t.galley.text() == "99,0" && t.visual_bounding_rect().contains(Pos2::new(260.0, 210.0))
            )));
            cp.pan = Vec2::splat(-1e5);
            let frame = draw(&mut cp);
            assert!(!frame.shapes.iter().any(|s| matches!(&s.shape, egui::Shape::Text(t) if t.galley.text().contains(','))));
        }
    }

    #[test]
    fn placed_io_scroll_reaches_the_last_pin_without_laying_out_hidden_rows() {
        let ctx = egui::Context::default();
        let mut cp = ChipPlanner::new();
        cp.cells = (0..400).map(pin).collect();
        cp.io_cells = (0..cp.cells.len()).collect();
        let draw = |cp: &mut ChipPlanner, offset| {
            let input = egui::RawInput {
                screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(250.0, 240.0))),
                ..Default::default()
            };
            ctx.run(input, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| {
                    let mut scroll = egui::ScrollArea::vertical();
                    if let Some(y) = offset {
                        scroll = scroll.vertical_scroll_offset(y);
                    }
                    scroll.show(ui, |ui| cp.placed_io(ui));
                });
            })
        };
        for (offset, pin) in [(0.0, "port_0"), (1e5, "port_399")] {
            draw(&mut cp, Some(offset));
            let frame = draw(&mut cp, None);
            let rows: Vec<_> = frame.shapes.iter().filter_map(|s| match &s.shape {
                egui::Shape::Text(t) if t.galley.text().contains("port_") => Some(t.galley.text()),
                _ => None,
            }).collect();
            assert!(rows.len() < 16 && rows.iter().any(|row| row.ends_with(pin)), "{pin} in {rows:?}");
        }
    }

    #[test]
    fn path_markers_distinguish_start_and_end_even_on_the_same_tile() {
        let ctx = egui::Context::default();
        let start = Pos2::new(30.0, 40.0);
        let end = Pos2::new(80.0, 60.0);
        for path in [vec![start], vec![start, end], vec![start, end, start]] {
            let output = ctx.run(egui::RawInput::default(), |ctx| {
                draw_timing_path(&ctx.debug_painter(), &path, 4.0, |pos| pos);
            });
            let circles: Vec<_> = output.shapes.iter().filter_map(|s| match &s.shape {
                egui::Shape::Circle(c) => Some(c),
                _ => None,
            }).collect();
            let ring = circles.iter().find(|c| c.center == start && c.stroke.color == pal().critical_path)
                .expect("path starts with a ring");
            let tip = circles.iter().find(|c| c.center == *path.last().unwrap() && c.fill == pal().critical_path)
                .expect("path ends with a solid marker");
            assert!(tip.center != start || tip.radius < ring.radius - ring.stroke.width / 2.0);
        }
    }

    #[test]
    fn a_pin_that_the_package_lacks_does_not_count_as_assigned() {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let pins = ["1", "2", "3"].map(|name| PackagePin {
            name: name.into(), bank: None, tile: None, site: None, function: String::new(),
        });
        let mut planner = PinPlanner {
            package_cache: Some(("demo".into(), "q3".into(), Ok(PackageInfo::new("q3", pins.to_vec())))),
            ..Default::default()
        };
        let mut editor = CodeEditor::default();
        editor.close_all();
        editor.new_tab("top.v", "module top(input clk, input a, output b, output c);\nendmodule\n", Lang::Verilog);
        editor.new_tab("pins.pcf", "set_io clk 1\nset_io a E3\nset_io b F5\n", Lang::Pcf);
        let mut texts = |editor: &mut CodeEditor| {
            let mut out = Vec::new();
            for _ in 0..3 {
                let input = egui::RawInput {
                    screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(1000.0, 600.0))),
                    ..Default::default()
                };
                out = ctx.run(input, |ctx| {
                    egui::CentralPanel::default().show(ctx, |ui| planner.ui(ui, editor, None, "ice40", "demo", "q3"));
                }).shapes.into_iter().filter_map(|s| match s.shape {
                    egui::Shape::Text(t) => Some(t.galley.text().to_owned()),
                    _ => None,
                }).collect::<Vec<_>>();
            }
            out
        };
        let before = texts(&mut editor);
        assert!(before.iter().any(|s| s == "1 of 4 ports assigned"), "{before:?}");
        assert!(before.iter().any(|s| s == "2 pins not on this package"), "{before:?}");
        editor.tabs.last_mut().unwrap().content = "set_io clk 1\nset_io a 2\nset_io b F5\n".into();
        let after = texts(&mut editor);
        assert!(after.iter().any(|s| s == "2 of 4 ports assigned"), "{after:?}");
        assert!(after.iter().any(|s| s == "1 pin not on this package"), "{after:?}");
    }

    #[test]
    fn critical_paths_split_per_report() {
        let reps = parse_critical_paths(&testdata("ice40_hx1k_best.log"));
        assert_eq!(reps.len(), 3, "clock report + two cross-domain reports");
        let clk = &reps[0];
        assert!(clk.clock_to_clock);
        assert_eq!(clk.short_label(), "clk");
        assert_eq!(clk.hops.len(), 7);
        assert_eq!(clk.hops[0].kind, "clk-to-q");
        assert_eq!(clk.hops[0].source.as_deref(), Some("crc[1]_SB_DFFSS_Q_14_D_SB_LUT4_O_LC.O"));
        assert_eq!(clk.hops[1].net.as_deref(), Some("crc[1][15]"));
        assert_eq!(clk.hops[1].from, Some((2, 4)));
        assert_eq!(clk.hops[1].to, Some((7, 4)));
        assert!(clk.hops[1].sink.as_deref().unwrap().ends_with("_LC.I1"));
        assert_eq!(clk.hops[6].kind, "setup");
        assert!((clk.logic_ns - 1.65).abs() < 1e-9);
        assert!((clk.routing_ns - 3.08).abs() < 1e-9);
        assert!((clk.total_ns() - 4.73).abs() < 1e-6);
        assert!(!reps[1].clock_to_clock);
        assert_eq!(reps[1].short_label(), "<async> → clk");
        assert_eq!(reps[2].hops.len(), 2);
        assert_eq!(clk.nets().count(), 3);
    }

    #[test]
    fn critical_paths_timing_fail_log() {
        let reps = parse_critical_paths(&testdata("ice40_hx1k_timing_fail.log"));
        assert_eq!(reps.len(), 3);
        assert!(reps[0].clock_to_clock);
        assert!((reps[0].logic_ns - 1.57).abs() < 1e-9);
        assert!((reps[0].routing_ns - 3.67).abs() < 1e-9);
    }

    #[test]
    fn critical_paths_old_format_and_garbage() {
        let log = "Info: Critical path report for clock 'clk' (posedge -> posedge):\n\
                   Info: curr total\n\
                   Info:  0.5  0.5  Source a_DFFLC.O\n\
                   Info:  1.2  1.7    Net n1 budget 0.0 ns (1,2) -> (3,4)\n\
                   Info:                Sink b_LC.I0\n\
                   Info: 0.50 ns logic, 1.20 ns routing\n";
        let r = parse_critical_paths(log);
        assert_eq!(r.len(), 1);
        assert_eq!(r[0].hops.len(), 2);
        assert_eq!(r[0].hops[1].net.as_deref(), Some("n1"));
        assert!(parse_critical_paths("Info: Net\nSource\n(1,\n ns logic,").is_empty());
    }

    #[test]
    fn device_grid_from_databases() {
        let Some(s) = share() else { return };
        let d = load_device_info_in(&s, "iCE40HX1K").expect("hx1k");
        assert_eq!((d.width, d.height, d.y_up), (14, 18, true));
        assert_eq!(d.tiles.get(&(0, 1)), Some(&TileKind::Io));
        assert_eq!(d.tiles.get(&(3, 1)), Some(&TileKind::Ram));
        let d = load_device_info_in(&s, "hx8k").expect("hx8k");
        assert_eq!((d.width, d.height), (34, 34));
        let d = load_device_info_in(&s, "iCE40UP5K").expect("up5k");
        assert_eq!((d.width, d.height), (26, 32));
        let d = load_device_info_in(&s, "LFE5U-25F").expect("ecp5");
        assert_eq!((d.width, d.height, d.y_up), (73, 51, false));
        let d = load_device_info_in(&s, "LCMXO3LF-6900").expect("machxo3");
        assert_eq!(d.name, "LCMXO3-6900");
        assert!(load_device_info_in(&s, "nonsense").is_none());
    }

    #[test]
    fn ice40_hx1k_tq144_pins() {
        let Some(s) = share() else { return };
        let pk = load_package_in(&s, "iCE40HX1K", "tq144").expect("tq144");
        assert_eq!(pk.pins.len(), 96);
        assert_eq!(pk.layout, PackageLayout::Perimeter { total: 144 });
        let p1 = pk.pin("1").unwrap();
        assert_eq!(p1.tile, Some((0, 14)));
        assert_eq!(p1.site.as_deref(), Some("1"));
        assert!(!pk.has_pin("5"), "power pins are not user I/O");
        assert_eq!(pk.pins[0].name, "1");
        assert!(load_package_in(&s, "iCE40HX1K", "zz99").is_err());
        let ct = load_package_in(&s, "iCE40HX8K", "ct256").expect("ct256");
        assert!(matches!(ct.layout, PackageLayout::Grid { cols: 16, .. }));
    }

    #[test]
    fn ecp5_cabga381_pins() {
        let Some(s) = share() else { return };
        let pk = load_package_in(&s, "LFE5U-25F", "CABGA381").expect("cabga381");
        assert_eq!(pk.pins.len(), 197);
        assert!(pk.has_pin("a2") && pk.has_pin("B1"));
        let b1 = pk.pin("B1").unwrap();
        assert_eq!(b1.tile, Some((0, 14)));
        assert_eq!(b1.bank, Some(7));
        match &pk.layout {
            PackageLayout::Grid { rows, cols } => {
                assert_eq!(rows.first().map(String::as_str), Some("A"));
                assert!(!rows.iter().any(|r| r == "I" || r == "O"));
                assert!(*cols >= 18);
            }
            other => panic!("expected grid, got {other:?}"),
        }
        let tq = load_package_in(&s, "LFE5U-25F", "TQFP144").expect("tqfp144");
        assert_eq!(tq.pins.len(), 98);
        assert_eq!(tq.layout, PackageLayout::Perimeter { total: 144 });
    }

    #[test]
    fn nexus_qfn72_pins() {
        let Some(s) = share() else { return };
        let pk = load_package_in(&s, "LIFCL-40", "QFN72").expect("qfn72");
        assert_eq!(pk.pins.len(), 50);
    }

    #[test]
    fn verilog_one_line_ansi_header() {
        let src = "// header\nmodule crc8 (input clk, input rst, input [7:0] din, input [2:0] sel, output reg [7:0] dout, output reg [7:0] par);\n\
                   function [31:0] crc_step(input [31:0] c, input [7:0] d);\n integer i;\n begin crc_step = c; end\nendfunction\nendmodule\n";
        let m = &parse_verilog_modules(src)[0];
        assert_eq!(m.name, "crc8");
        let names: Vec<&str> = m.ports.iter().map(|p| p.name.as_str()).collect();
        assert_eq!(names, ["clk", "rst", "din", "sel", "dout", "par"]);
        assert_eq!(m.ports[2].range, Some((7, 0)));
        assert_eq!(m.ports[4].dir, PortDir::Out);
        let bits = expand_ports(m);
        assert_eq!(bits.len(), 29);
        assert_eq!(bits[2].0, "din[0]");
        if let Some(s) = share() {
            // the same design really has 29 I/O cells; the hx1k package has room for them
            assert!(load_package_in(&s, "iCE40HX1K", "tq144").unwrap().pins.len() >= bits.len());
        }
    }

    #[test]
    fn verilog_non_ansi_params_and_lists() {
        let src = "`define W 4\nmodule top #(parameter WIDTH = 8, parameter DEPTH = WIDTH*2) (a, b, c, d, q);\n\
                   input a, b;\n input [WIDTH-1:0] c;\n input [`W-1:0] d;\n output [$clog2(DEPTH)-1:0] q;\n\
                   sub #(.N(2)) u_sub (.x(a), .y(q));\n always @(*) begin end\nendmodule\n\
                   module sub #(parameter N = 1)(input x, output [N:0] y); endmodule\n";
        let mods = parse_verilog_modules(src);
        assert_eq!(mods.len(), 2);
        let t = &mods[0];
        assert_eq!(t.ports.len(), 5);
        assert_eq!(t.ports[1].name, "b");
        assert_eq!(t.ports[1].dir, PortDir::In);
        assert_eq!(t.ports[2].range, Some((7, 0)));
        assert_eq!(t.ports[3].range, Some((3, 0)));
        assert_eq!(t.ports[4].range, Some((3, 0)), "$clog2(16) - 1");
        assert_eq!(t.instances, ["sub"]);
        let top = find_top_module(&[("rtl.v", src)], None).unwrap();
        assert_eq!(top.name, "top");
        assert_eq!(expand_ports(&top).len(), 2 + 8 + 4 + 4);
        let pref = find_top_module(&[("rtl.v", src)], Some("sub")).unwrap();
        assert_eq!(pref.name, "sub");
    }

    #[test]
    fn verilog_ansi_inherits_direction() {
        let src = "module m (input wire [3:0] a, b, output logic y, z = 1'b0, inout [1:0] io);\nendmodule";
        let m = &parse_verilog_modules(src)[0];
        assert_eq!(m.ports.len(), 5);
        assert_eq!(m.ports[1].range, Some((3, 0)));
        assert_eq!(m.ports[1].dir, PortDir::In);
        assert_eq!(m.ports[3].name, "z");
        assert_eq!(m.ports[3].dir, PortDir::Out);
        assert_eq!(m.ports[4].dir, PortDir::InOut);
        let tb = "module tb_m; m dut(.a(1)); endmodule";
        let top = find_top_module(&[("tb_m.v", tb), ("m.v", src)], None).unwrap();
        assert_eq!(top.name, "m");
    }

    #[test]
    fn vhdl_entity_ports() {
        let src = "library ieee;\nentity blinky is\n generic ( WIDTH : integer := 8 );\n port (\n  clk, rst : in std_logic; -- clocks\n  \
                   leds : out std_logic_vector(WIDTH-1 downto 0);\n  bus_io : inout std_logic_vector(0 to 3)\n );\nend entity;\n\
                   architecture rtl of blinky is begin\n u0: entity work.counter port map (clk => clk);\nend architecture;";
        let e = &parse_vhdl_entities(src)[0];
        assert_eq!(e.name, "blinky");
        assert_eq!(e.ports.len(), 4);
        assert_eq!(e.ports[2].range, Some((7, 0)));
        assert_eq!(e.ports[3].dir, PortDir::InOut);
        assert_eq!(e.instances, ["counter"]);
        assert_eq!(expand_ports(e).len(), 2 + 8 + 4);
        // malformed input never panics
        let _ = parse_vhdl_entities("entity x is port ( a : in std_logic_vector(7 downto ; ) end");
        let _ = parse_verilog_modules("module ( input [7: ] a, ; endmodule module");
    }

    fn row(port: &str, site: &str, io: &str) -> PinAssignment {
        PinAssignment { port: port.into(), dir: "IN".into(), site: site.into(), iostd: io.into() }
    }

    #[test]
    fn occupied_pin_click_locates_its_owner_and_requires_an_explicit_move() {
        let mut p = PinPlanner {
            rows: vec![row("red", "A1", ""), row("blue", "B2", "")],
            row_keys: vec!["red".into(), "blue".into()],
            filter: "blue".into(),
            ..Default::default()
        };
        p.click_pin("a1");
        assert_eq!(p.selected_row, Some(0));
        assert!(p.filter.is_empty() && p.reveal_port);
        p.click_pin("A1");
        assert!(p.pending.is_empty() && p.move_request.is_none());
        p.click_pin("B2");
        assert_eq!(p.move_request.as_deref(), Some("B2"));
        assert_eq!(p.rows[0].site, "A1");
        assert_eq!(p.rows[1].site, "B2");
        assert!(p.pending.is_empty());
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let draw = |planner: &mut PinPlanner, events| {
            let input = egui::RawInput {
                screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(900.0, 620.0))),
                events, ..Default::default()
            };
            ctx.run(input, |ctx| planner.confirm_move(ctx))
        };
        for label in ["Cancel", "Move pin"] {
            p.click_pin("B2");
            for _ in 0..3 { draw(&mut p, vec![]); }
            let frame = draw(&mut p, vec![]);
            let pos = frame.shapes.into_iter().find_map(|s| match s.shape {
                egui::Shape::Text(t) if t.galley.text().ends_with(label) => Some(t.visual_bounding_rect().center()),
                _ => None,
            }).unwrap();
            let click = |pressed| egui::Event::PointerButton {
                pos, button: egui::PointerButton::Primary, pressed, modifiers: egui::Modifiers::NONE,
            };
            draw(&mut p, vec![egui::Event::PointerMoved(pos), click(true)]);
            draw(&mut p, vec![click(false)]);
            assert!(p.move_request.is_none());
            if label == "Cancel" {
                assert!(p.pending.is_empty());
                assert_eq!(p.rows[0].site, "A1");
                assert_eq!(p.rows[1].site, "B2");
            }
        }
        assert_eq!(p.rows[0].site, "B2");
        assert_eq!(p.rows[1].site, "");
        assert_eq!(p.pending.len(), 2);
    }

    /// A planner for "clk" and "led", as after a change to a chip with the pins A1 to A3.
    fn retargeted(files: &[(&str, &str, Lang)]) -> (egui::Context, PinPlanner, CodeEditor) {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let mut ed = CodeEditor::default();
        ed.close_all();
        ed.new_tab("top.v", "module top(input wire clk, output wire led);\nendmodule\n", Lang::Verilog);
        for (name, text, lang) in files {
            ed.new_tab(name, text, *lang);
        }
        let pins = ["A1", "A2", "A3"].map(|name| PackagePin { name: name.into(), ..Default::default() });
        let info = PackageInfo::new("CABGA256", pins.into());
        let p = PinPlanner {
            package_cache: Some(("LFE5U-25F".into(), "CABGA256".into(), Ok(info))),
            ..Default::default()
        };
        (ctx, p, ed)
    }

    fn show_ecp5(ctx: &egui::Context, p: &mut PinPlanner, ed: &mut CodeEditor) {
        let input = egui::RawInput {
            screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(1200.0, 700.0))),
            ..Default::default()
        };
        let _ = ctx.run(input, |ctx| {
            egui::CentralPanel::default().show(ctx, |ui| p.ui(ui, ed, None, "ecp5", "LFE5U-25F", "CABGA256"));
        });
    }

    fn sites(p: &PinPlanner) -> Vec<(&str, &str)> {
        p.rows.iter().map(|r| (r.port.as_str(), r.site.as_str())).collect()
    }

    #[test]
    fn pins_of_another_family_are_not_taken_over() {
        let pcf = "set_io clk 21\nset_io led 44\n";
        let (ctx, mut p, mut ed) = retargeted(&[("pins.pcf", pcf, Lang::Pcf)]);
        show_ecp5(&ctx, &mut p, &mut ed);
        assert_eq!(sites(&p), [("clk", ""), ("led", "")]);
        p.auto_assign();
        assert_eq!(sites(&p), [("clk", "A1"), ("led", "A2")]);
        assert!(p.status_msg.starts_with("Assigned 2 pins"), "{}", p.status_msg);
        p.apply(&mut ed, None, "ecp5");
        let written = |ed: &CodeEditor, name: &str| ed.tabs.iter().find(|t| t.name == name).map(|t| t.content.clone());
        let lpf = written(&ed, "pins.lpf").unwrap();
        assert!(lpf.contains(r#"LOCATE COMP "led" SITE "A2";"#), "{lpf}");
        assert_eq!(written(&ed, "pins.pcf").unwrap(), pcf);
        // The old file is still open. The new one counts, in any order.
        show_ecp5(&ctx, &mut p, &mut ed);
        assert_eq!(sites(&p), [("clk", "A1"), ("led", "A2")]);
        let lpf_first = [("pins.lpf", lpf.as_str(), Lang::Lpf), ("old.pcf", pcf, Lang::Pcf)];
        let (ctx, mut p, mut ed) = retargeted(&lpf_first);
        show_ecp5(&ctx, &mut p, &mut ed);
        assert_eq!(sites(&p), [("clk", "A1"), ("led", "A2")]);
    }

    #[test]
    fn auto_assign_replaces_pins_that_the_package_does_not_have() {
        // The same family in another package: the file has the right format and wrong pins.
        let lpf = "LOCATE COMP \"clk\" SITE \"A2\";\nLOCATE COMP \"led\" SITE \"T15\";\n";
        let (ctx, mut p, mut ed) = retargeted(&[("pins.lpf", lpf, Lang::Lpf)]);
        show_ecp5(&ctx, &mut p, &mut ed);
        assert_eq!(sites(&p), [("clk", "A2"), ("led", "T15")]);
        p.auto_assign();
        assert_eq!(sites(&p), [("clk", "A2"), ("led", "A1")]);
        assert!(p.status_msg.starts_with("Assigned 1 pin"), "{}", p.status_msg);
        p.apply(&mut ed, None, "ecp5");
        let text = &ed.tabs[1].content;
        assert!(text.contains(r#"SITE "A1""#) && !text.contains("T15"), "{text}");
    }

    #[test]
    fn pins_that_the_package_does_not_have_are_not_written() {
        let (ctx, mut p, mut ed) = retargeted(&[]);
        show_ecp5(&ctx, &mut p, &mut ed);
        p.rows[1].site = "44".into();
        p.pending.insert("led".into());
        p.apply(&mut ed, None, "ecp5");
        assert_eq!(ed.tabs.len(), 1, "a file without a usable pin");
        assert!(p.status_error && p.status_msg.contains("led"), "{}", p.status_msg);
        assert!(p.pending.contains("led"));
        // A good pin is written, and the port with the wrong one stays open.
        p.rows[0].site = "A3".into();
        p.pending.insert("clk".into());
        p.apply(&mut ed, None, "ecp5");
        let text = &ed.tabs[1].content;
        assert!(text.contains(r#"SITE "A3""#) && !text.contains("44"), "{text}");
        assert!(p.status_error && p.status_msg.contains("led"), "{}", p.status_msg);
        assert!(p.pending.contains("led") && !p.pending.contains("clk"));
        // The rescan of the changed files leaves the message, and one after the next edit does not.
        show_ecp5(&ctx, &mut p, &mut ed);
        assert!(p.status_error && p.status_msg.contains("led"), "{}", p.status_msg);
        ed.tabs[1].content.push('\n');
        show_ecp5(&ctx, &mut p, &mut ed);
        assert!(!p.status_error && !p.status_msg.contains("led"), "{}", p.status_msg);
    }

    #[test]
    fn filtering_ports_cannot_assign_or_advance_to_a_hidden_row() {
        let mut p = PinPlanner {
            rows: vec![row("red", "A1", ""), row("clock", "", ""), row("green", "", "")],
            row_keys: vec!["red".into(), "clock".into(), "green".into()],
            filter: "CloCK".into(), selected_row: Some(0),
            ..Default::default()
        };
        assert_eq!(p.visible_ports(), vec![1]);
        assert_eq!(p.selected_row, None);
        p.click_pin("B2");
        assert_eq!(p.rows[0].site, "A1");
        p.selected_row = Some(1);
        p.click_pin("B2");
        assert_eq!(p.rows[1].site, "B2");
        assert_eq!(p.selected_row, Some(1));
        p.filter = "a1".into();
        assert_eq!(p.visible_ports(), vec![0]);
        assert_eq!(p.selected_row, None);
    }

    #[test]
    fn merge_pcf_keeps_other_lines() {
        let existing = "# board pins\r\nset_io clk 21\r\nset_io -pullup yes btn 10 # button\r\nset_io led 99\r\nset_frequency clk 12\r\n";
        let rows = vec![row("clk", "35", ""), row("btn", "11", ""), row("led", "", ""), row("new", "40", "")];
        let out = merge_constraints("pcf", existing, &rows);
        assert_eq!(
            out,
            "# board pins\r\nset_io clk 35\r\nset_io -pullup yes btn 11 # button\r\nset_frequency clk 12\r\nset_io new 40\r\n"
        );
        let parsed = parse_pin_constraints("pcf", &out);
        assert_eq!(parsed["btn"].0, "11");
        assert_eq!(parsed["new"].0, "40");
    }

    #[test]
    fn preview_pin_edits_preserve_comments_and_protected_pins() {
        let package = load_package("5CEBA4F23C8", "F23").unwrap();
        assert!(package.has_pin("M9") && package.has_pin("AA2"));
        assert!(!package.has_pin("M5") && !package.has_pin("A2"));
        assert!(load_package("5CEBA4F23C8", "U23").is_err());
        let nano = load_package("5CSEBA6U23I7", "U23").unwrap();
        assert!(nano.has_pin("V11") && nano.has_pin("W15") && !nano.has_pin("AH17"));
        let qsf = "set_location_assignment -to clk PIN_M9 # clock\nset_location_assignment PIN_AA2 -to q\n";
        let rows = [row("clk", "V11", ""), row("q", "", ""), row("led[0]", "AA2", "")];
        let merged = merge_constraints("qsf", qsf, &rows);
        assert!(merged.contains("# clock") && !merged.contains("PIN_M9"));
        assert_eq!(merge_constraints("qsf", &merged, &rows), merged);
        let pins = parse_pin_constraints("qsf", &merged);
        assert_eq!(pins.len(), 2);
        assert_eq!(pins["clk"].0, "V11");
        assert_eq!(pins["led[0]"].0, "AA2");
        let rows = [row("clk", "IO_SB_A8", "")];
        let ccf = merge_constraints("ccf", "", &rows);
        assert_eq!(parse_pin_constraints("ccf", &ccf)["clk"].0, "IO_SB_A8");
        assert!(ccf.contains("SCHMITT_TRIGGER=true"));
    }

    #[test]
    fn gowin_planner_keeps_other_ports_comments_and_pin_functions() {
        let input = "IO_LOC \"led[0]\" 3; IO_LOC \"rst\" 7; // reset\nIO_PORT \"led[0]\" IO_TYPE=LVCMOS18;\n";
        let rows = [row("led[0]", "15", "LVCMOS33")];
        let merged = merge_constraints("cst", input, &rows);
        let pins = parse_pin_constraints("cst", &merged);
        assert_eq!(pins["led[0]"], ("15".into(), Some("LVCMOS33".into())));
        assert_eq!(pins["rst"].0,"7");
        assert!(merged.contains("// reset"));
        assert_eq!(merged,merge_constraints("cst",&merged,&rows));
        assert!(load_package("GW1NR-9C","QFN88P").is_ok());
    }

    #[test]
    fn xdc_planner_keeps_drive_slew_and_pull_options() {
        let input = "set_property -dict {PACKAGE_PIN A1 IOSTANDARD LVCMOS33 DRIVE 8 SLEW FAST} [get_ports {led[0]}] # LED\n\
                     set_property -dict {PACKAGE_PIN A2 IOSTANDARD LVCMOS33 PULLUP true} [get_ports rst]\n";
        let rows = [row("led[0]", "U16", "LVCMOS33"), row("rst", "", "LVCMOS33")];
        let merged = merge_constraints("xdc", input, &rows);
        assert_eq!(merged, merge_constraints("xdc", &merged, &rows));
        let c = crate::engine::artix7::parse(&merged);
        assert!(c.notes.is_empty());
        assert_eq!(c.xdc_io, crate::engine::artix7::parse(input).xdc_io);
        assert_eq!(c.pins["led[0]"], "U16");
        assert!(!c.pins.contains_key("rst"));
        assert!(merged.contains("# LED"));
    }

    #[test]
    fn merge_artix7_xdc() {
        let input = "set_property PACKAGE_PIN A1 [get_ports clk] # master\nset_property IOSTANDARD LVCMOS18 [get_ports clk]\ncreate_clock -period 10 [get_ports clk]\nset_property PACKAGE_PIN A2 [get_ports rst]\n";
        let rows = [row("clk", "W5", "LVCMOS33"), row("led[0]", "U16", "LVCMOS33"), row("rst", "", "LVCMOS33")];
        let merged = merge_constraints("xdc", input, &rows);
        assert_eq!(merged, merge_constraints("xdc", &merged, &rows));
        assert!(merged.contains("# master") && merged.contains("create_clock -period 10"));
        let pins = parse_pin_constraints("xdc", &merged);
        assert_eq!(pins["clk"], ("W5".into(), Some("LVCMOS33".into())));
        assert_eq!(pins["led[0]"].0, "U16");
        assert!(!pins.contains_key("rst"));
    }

    #[test]
    fn merge_lpf_and_pdc() {
        let lpf = "FREQUENCY PORT \"clk\" 25 MHZ;\nLOCATE COMP \"clk\" SITE \"G2\";\nIOBUF PORT \"clk\" PULLMODE=NONE IO_TYPE=LVCMOS25;\n";
        let out = merge_constraints("lpf", lpf, &[row("clk", "P3", "LVCMOS33"), row("led[0]", "B2", "LVCMOS33")]);
        assert!(out.contains("FREQUENCY PORT \"clk\" 25 MHZ;"));
        assert!(out.contains("LOCATE COMP \"clk\" SITE \"P3\";"));
        assert!(out.contains("IOBUF PORT \"clk\" PULLMODE=NONE IO_TYPE=LVCMOS33;"));
        assert!(out.contains("LOCATE COMP \"led[0]\" SITE \"B2\";"));
        assert_eq!(parse_pin_constraints("lpf", &out)["clk"], ("P3".into(), Some("LVCMOS33".into())));

        let pdc = "create_clock -name {clk} -period 10 [get_ports {clk}]\nldc_set_location -site {A1} [get_ports {clk}]\n";
        let out = merge_constraints("pdc", pdc, &[row("clk", "B4", "LVCMOS18")]);
        assert!(out.starts_with("create_clock"));
        assert!(out.contains("ldc_set_location -site {B4} [get_ports {clk}]"));
        assert!(out.contains("ldc_set_port -iobuf {IO_TYPE=LVCMOS18} [get_ports {clk}]"));
        assert_eq!(parse_pin_constraints("pdc", &out)["clk"], ("B4".into(), Some("LVCMOS18".into())));
    }

    #[test]
    fn helpers_are_robust() {
        assert_eq!(parse_bel_xy("X7/Y4/lc3"), Some((7, 4)));
        assert_eq!(parse_bel_xy("garbage"), None);
        assert_eq!(io_site_of_bel("X0/Y12/io1").as_deref(), Some("1"));
        assert_eq!(io_site_of_bel("X0/Y14/PIOB").as_deref(), Some("B"));
        assert_eq!(parse_src_attr("D:/My Designs/x/crc8.v:2.48-2.51"), Some(("D:/My Designs/x/crc8.v".into(), 2)));
        assert_eq!(parse_src_attr("nonsense"), None);
        assert!(net_name_rank("crc[1]", false) < net_name_rank("$abc$123", false));
        assert!(net_name_rank("a_long_name", false) < net_name_rank("b", true));
        assert_eq!(base_signal_name("din[7]$SB_IO_IN"), "din");
        assert_eq!(parse_routing_tiles("X4/Y4/a;X4/Y4/0.1.b;1;X5/Y4/c;X5/Y4/d;1").len(), 2);
        assert_eq!(parse_routing_tiles("SITEWIRE/SLICE_X0Y15/Q;X10Y140/SLICE_X0Y0.D5LUT_O5;1"), [(10, 140)]);
        assert_eq!(ice40_die("iCE5LP4K"), Some(("u4k", false)));
        assert_eq!(ice40_die("iCE40HX4K"), Some(("8k", true)));
        assert_eq!(ice40_die("LFE5U-25F"), None);
        assert!(is_top_attr(&Value::String("00000000000000000000000000000001".into())));
        assert!(!is_top_attr(&Value::String("00000000000000000000000000000000".into())));
        let _ = parse_pin_constraints("lpf", "LOCATE COMP \"x\nIOBUF PORT IO_TYPE=\n");
        let _ = parse_pin_constraints("pdc", "ldc_set_location -site [get_ports\nldc_set_port -iobuf {IO_TYPE=");
    }

    #[test]
    fn grid_layout_follows_jedec_rows() {
        let pins: Vec<PackagePin> = ["A1", "C3", "AA2"].iter().map(|n| PackagePin { name: n.to_string(), ..Default::default() }).collect();
        match package_layout("caBGA", &pins) {
            PackageLayout::Grid { rows, cols } => {
                assert_eq!(cols, 3);
                assert_eq!(rows.first().unwrap(), "A");
                assert_eq!(rows.last().unwrap(), "AA");
                assert!(rows.contains(&"B".to_string()));
            }
            _ => panic!(),
        }
    }
    #[test]
    fn load_build_uses_top_module_device_grid_and_reloads() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_chip_test_{}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        let json = r#"{"modules":{
          "helper":{"attributes":{},"cells":{},"netnames":{}},
          "top":{"attributes":{"top":"00000000000000000000000000000001"},
            "cells":{
              "a_LC":{"type":"ICESTORM_LC","attributes":{"NEXTPNR_BEL":"X2/Y4/lc0","src":"rtl/top.v:7.3-7.9"},
                      "port_directions":{"O":"output"},"connections":{"O":[5]}},
              "b_LC":{"type":"ICESTORM_LC","attributes":{"NEXTPNR_BEL":"X7/Y4/lc1"},
                      "port_directions":{"I0":"input"},"connections":{"I0":[5]}}},
            "netnames":{
              "$abc$42":{"hide_name":1,"bits":[5],"attributes":{}},
              "crc[1][15]":{"hide_name":0,"bits":[5],"attributes":{"ROUTING":"X2/Y4/w;X3/Y4/p;1;X7/Y4/w;X7/Y4/p;1"}}}}}}"#;
        fs::write(dir.join("post_pnr.json"), json).unwrap();
        fs::write(dir.join("best.log"), testdata("ice40_hx1k_best.log")).unwrap();
        let mut cp = ChipPlanner::new();
        cp.load_build(&dir, "iCE40HX1K", "");
        assert_eq!(cp.cells.len(), 2);
        assert_eq!(cp.nets.len(), 1);
        assert_eq!(cp.nets[0].name, "crc[1][15]", "user-visible alias preferred over $-names");
        assert_eq!(cp.nets[0].route_pts.len(), 3);
        assert!(cp.nets[0].is_critical, "net from the clock critical path report");
        assert_eq!(cp.reports.len(), 3);
        assert!(cp.reports[cp.report_idx].clock_to_clock);
        assert_eq!(cp.cells.iter().find(|c| c.name == "a_LC").unwrap().src, Some(("rtl/top.v".into(), 7)));
        if share().is_some() {
            assert!(cp.grid_is_device);
            assert_eq!((cp.grid_w, cp.grid_h), (14, 18));
        }
        assert!(!cp.reload_if_changed());
        // Rebuild into the same directory: new content must be picked up.
        let json2 = json.replace("\"b_LC\"", "\"c_LC\"").replace("X7/Y4/lc1", "X9/Y9/lc1");
        std::thread::sleep(std::time::Duration::from_millis(20));
        fs::write(dir.join("post_pnr.json"), json2).unwrap();
        assert!(cp.reload_if_changed());
        assert!(cp.cells.iter().any(|c| c.name == "c_LC" && (c.x, c.y) == (9, 9)));
        cp.focus_net_or_cell("crc[1][15]");
        assert_eq!(cp.selected_net.as_deref(), Some("crc[1][15]"));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn gatemate_package_loading_and_layout() {
        let a1 = load_package("CCGM1A1", "FBGA324").expect("CCGM1A1 FBGA324");
        assert_eq!(a1.pins.len(), 162);
        assert!(a1.has_pin("IO_SB_A8"));
        assert!(a1.has_pin("IO_EB_B1"));
        assert!(a1.has_pin("IO_WA_A0"));
        assert!(!a1.has_pin("IO_SB_A9"));
        assert!(a1.pin("IO_SB_A8").unwrap().function.contains("clock"));
        assert!(a1.pin("IO_EB_B1").unwrap().function.contains("LED"));
        assert!(matches!(
            &a1.layout,
            PackageLayout::Banks { rows, cols } if rows.len() == 9 && cols.len() == 18
        ));

        let a2 = load_package("CCGM1A2", "FBGA324").expect("CCGM1A2 FBGA324");
        assert_eq!(a2.pins.len(), 91);
        assert!(a2.has_pin("IO_SB_A8"));
        assert!(a2.has_pin("IO_WC_A8"));
        assert!(a2.has_pin("IO_EA_B0"));
        assert!(!a2.has_pin("IO_WA_A0"));
        assert!(!a2.has_pin("IO_SB_A1"));
        assert!(!a2.has_pin("IO_NA_A0"));
        assert!(load_package("CCGM1A1", "TQFP144").is_err());

        // Package view draws the GateMate Banks layout without panicking.
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let mut planner = PinPlanner::default();
        let mut ed = CodeEditor::default();
        ed.close_all();
        ed.new_tab("top.v", "module top(input clk, output [7:0] led); endmodule\n", Lang::Verilog);
        ed.new_tab("top.ccf", "Net \"clk\" Loc = \"IO_SB_A8\" | SCHMITT_TRIGGER=true;\n", Lang::Plain);
        let input = egui::RawInput {
            screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(1100.0, 700.0))),
            ..Default::default()
        };
        let _ = ctx.run(input, |ctx| {
            egui::CentralPanel::default().show(ctx, |ui| {
                planner.ui(ui, &mut ed, None, "gatemate", "CCGM1A1", "FBGA324");
            });
        });
        assert_eq!(planner.rows[0].site, "IO_SB_A8");
    }

    #[test]
    fn pin_planner_reads_disk_project_overlays_dirty_tabs_and_saves_directly() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_pin_disk_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        // More than 8 files so a closed top file and constraint file must still be found on disk.
        for i in 0..9 {
            fs::write(
                dir.join(format!("sub_{i}.v")),
                format!("module sub_{i}(input a, output b); assign b = a; endmodule\n"),
            )
            .unwrap();
        }
        fs::write(
            dir.join("design.cfg"),
            "DEVICE=iCE40HX1K\nPACKAGE=tq144\nTOP=my_top\nFREQ=12\n",
        )
        .unwrap();
        let top_path = dir.join("my_top.v");
        fs::write(
            &top_path,
            "module my_top(input clk, output [1:0] led);\n  sub_0 u0(.a(clk), .b(led[0]));\nendmodule\n",
        )
        .unwrap();
        let pcf_path = dir.join("my_top.pcf");
        fs::write(&pcf_path, "# keep comment\nset_io clk 21\n").unwrap();

        let pins = ["21", "98", "99", "100"].map(|name| PackagePin {
            name: name.into(),
            ..Default::default()
        });
        let info = PackageInfo::new("tq144", pins.into());
        let mut planner = PinPlanner {
            package_cache: Some(("iCE40HX1K".into(), "tq144".into(), Ok(info))),
            ..Default::default()
        };

        // Editor has NO open tabs at all: disk files alone must populate top_module, ports, and existing pins.
        let mut ed = CodeEditor::default();
        ed.close_all();
        planner.sync_from_editor(&ed, Some(&dir), "ice40", "iCE40HX1K", "tq144", false);
        assert_eq!(planner.top_module, "my_top");
        assert_eq!(sites(&planner), [("clk", "21"), ("led[0]", ""), ("led[1]", "")]);

        // Dirty open editor buffer overlays disk without saving first.
        ed.open_file(&top_path);
        ed.tabs[0].content =
            "module my_top(input clk, input btn, output [1:0] led);\n  sub_0 u0(.a(clk), .b(led[0]));\nendmodule\n"
                .into();
        ed.tabs[0].dirty = true;
        planner.sync_from_editor(&ed, Some(&dir), "ice40", "iCE40HX1K", "tq144", false);
        assert_eq!(
            sites(&planner),
            [("clk", "21"), ("btn", ""), ("led[0]", ""), ("led[1]", "")]
        );

        // Apply persists directly to my_top.pcf on disk without creating an unsaved pins.pcf tab.
        planner.rows[1].site = "100".into();
        planner.rows[2].site = "99".into();
        planner.rows[3].site = "999".into(); // invalid pin on this package!
        planner.apply(&mut ed, Some(&dir), "ice40");
        assert_eq!(ed.tabs.len(), 1, "must not spawn duplicate pins.pcf tab");
        assert!(!dir.join("pins.pcf").exists(), "must update existing my_top.pcf");
        let saved = fs::read_to_string(&pcf_path).unwrap();
        assert!(saved.contains("# keep comment"), "{saved}");
        assert!(saved.contains("set_io clk 21"), "{saved}");
        assert!(saved.contains("set_io btn 100"), "{saved}");
        assert!(saved.contains("set_io led[0] 99"), "{saved}");
        assert!(!saved.contains("999"), "PR #22 invalid-pin guard must stay intact: {saved}");
        assert!(planner.status_error && planner.status_msg.contains("led[1]"), "{}", planner.status_msg);
        assert!(ed.take_saved_paths().contains(&pcf_path));

        // When my_top.pcf IS open, Apply updates and marks the open tab clean.
        ed.open_file(&pcf_path);
        planner.rows[3].site = "98".into();
        planner.apply(&mut ed, Some(&dir), "ice40");
        let pcf_tab = ed.tabs.iter().find(|t| t.name == "my_top.pcf").unwrap();
        assert!(!pcf_tab.dirty, "open constraint tab should be synced and clean");
        assert!(pcf_tab.content.contains("set_io led[1] 98"));
        assert!(fs::read_to_string(&pcf_path).unwrap().contains("set_io led[1] 98"));

        // When no native constraint file exists yet (e.g. switched to ECP5), Apply creates <top>.lpf on disk.
        let lpf_pins = ["A1", "A2", "A3", "A4"].map(|name| PackagePin {
            name: name.into(),
            ..Default::default()
        });
        planner.package_cache = Some(("LFE5U-25F".into(), "CABGA256".into(), Ok(PackageInfo::new("CABGA256", lpf_pins.into()))));
        planner.sync_from_editor(&ed, Some(&dir), "ecp5", "LFE5U-25F", "CABGA256", true);
        planner.auto_assign();
        planner.apply(&mut ed, Some(&dir), "ecp5");
        let created_lpf = dir.join("my_top.lpf");
        assert!(created_lpf.is_file(), "expected my_top.lpf to be created directly on disk");
        let lpf_text = fs::read_to_string(&created_lpf).unwrap();
        assert!(lpf_text.contains(r#"LOCATE COMP "clk""#), "{lpf_text}");

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn project_top_ports_covers_disk_and_dirty_buffers() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_ports_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        let top_path = dir.join("demo.v");
        fs::write(
            &top_path,
            "module demo(input clk, input rst_n, input [15:8] bus, output [3:0] led); endmodule\n",
        )
        .unwrap();
        fs::write(
            dir.join("alt.v"),
            "module alt(input alt_clk, output [1:0] alt_q); endmodule\n",
        )
        .unwrap();
        let cfg_path = dir.join("design.cfg");
        fs::write(&cfg_path, "DEVICE=iCE40UP5K\nPACKAGE=sg48\nTOP=demo\n").unwrap();
        let mut ed = CodeEditor::default();
        ed.close_all();

        // Disk-only (no open tabs) preserves exact vector bounds ([15:8], [3:0]).
        let ports = project_top_ports(Some(&dir), &ed, Some("demo"));
        assert_eq!(
            ports,
            vec![
                crate::wizards::WizardPort::scalar("clk", true),
                crate::wizards::WizardPort::scalar("rst_n", true),
                crate::wizards::WizardPort::vector("bus", 15, 8, true),
                crate::wizards::WizardPort::vector("led", 3, 0, false),
            ]
        );
        assert_eq!(
            ports[2].bit_names(),
            vec!["bus[15]", "bus[14]", "bus[13]", "bus[12]", "bus[11]", "bus[10]", "bus[9]", "bus[8]"]
        );

        // Dirty open HDL buffer adds uart_tx before saving.
        ed.open_file(&top_path);
        ed.tabs[0].content =
            "module demo(input clk, input rst_n, input [15:8] bus, output [3:0] led, output uart_tx); endmodule\n".into();
        ed.tabs[0].dirty = true;
        let ports2 = project_top_ports(Some(&dir), &ed, Some("demo"));
        assert_eq!(ports2.len(), 5);
        assert_eq!(ports2[4], crate::wizards::WizardPort::scalar("uart_tx", false));

        // Dirty open design.cfg with TOP=alt overrides stale saved `preferred = Some("demo")`.
        ed.open_file(&cfg_path);
        let cfg_idx = ed.find_tab_by_path(&cfg_path).unwrap();
        ed.tabs[cfg_idx].content = "DEVICE=iCE40UP5K\nPACKAGE=sg48\nTOP=alt\n".into();
        ed.tabs[cfg_idx].dirty = true;
        let ports3 = project_top_ports(Some(&dir), &ed, Some("demo"));
        assert_eq!(
            ports3,
            vec![
                crate::wizards::WizardPort::scalar("alt_clk", true),
                crate::wizards::WizardPort::vector("alt_q", 1, 0, false),
            ]
        );

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn gatemate_ccf_round_trip_preserves_electrical_properties_and_clock() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_ccf_rt_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        fs::write(
            dir.join("top.v"),
            "module top(input clk, input btn, output [2:0] led); endmodule\n",
        )
        .unwrap();
        let ccf_path = dir.join("top.ccf");
        fs::write(
            &ccf_path,
            "# GateMate EVB constraints\n\
             // 10 MHz board clock\n\
             Net \"clk\" Loc = \"IO_SB_A8\" | SCHMITT_TRIGGER=true;\n\
             Net \"btn\" Loc = \"IO_EB_B0\" | PULLUP=true;\n\
             # bright LED\n\
             Net \"led[0]\" Loc = \"IO_EB_B1\" | DRIVE=12 | SLEW=fast;\n\
             Net \"led[1]\" Loc = \"IO_EB_B2\" | DRIVE=6 | SLEW=slow;\n",
        )
        .unwrap();

        let mut planner = PinPlanner::default();
        planner.ensure_package("CCGM1A1", "FBGA324");
        let mut ed = CodeEditor::default();
        ed.close_all();
        planner.sync_from_editor(&ed, Some(&dir), "gatemate", "CCGM1A1", "FBGA324", true);
        assert_eq!(
            sites(&planner),
            [
                ("clk", "IO_SB_A8"),
                ("btn", "IO_EB_B0"),
                ("led[0]", "IO_EB_B1"),
                ("led[1]", "IO_EB_B2"),
                ("led[2]", ""),
            ]
        );

        // Leave clk, btn, led[0] unchanged; move led[1] to IO_EB_B3; assign new led[2] to IO_EB_B4.
        planner.rows[3].site = "IO_EB_B3".into();
        planner.rows[4].site = "IO_EB_B4".into();
        planner.apply(&mut ed, Some(&dir), "gatemate");
        assert!(!planner.status_error, "{}", planner.status_msg);

        let saved = fs::read_to_string(&ccf_path).unwrap();
        assert!(saved.contains("# GateMate EVB constraints"), "{saved}");
        assert!(saved.contains("// 10 MHz board clock"), "{saved}");
        assert!(saved.contains("# bright LED"), "{saved}");
        assert!(
            saved.contains("Net \"clk\" Loc = \"IO_SB_A8\" | SCHMITT_TRIGGER=true;"),
            "unchanged clock pin lost: {saved}"
        );
        assert!(
            saved.contains("Net \"btn\" Loc = \"IO_EB_B0\" | PULLUP=true;"),
            "unchanged btn PULLUP lost: {saved}"
        );
        assert!(
            saved.contains("Net \"led[0]\" Loc = \"IO_EB_B1\" | DRIVE=12 | SLEW=fast;"),
            "unchanged led[0] DRIVE/SLEW lost: {saved}"
        );
        assert!(
            saved.contains("Net \"led[1]\" Loc = \"IO_EB_B3\" | DRIVE=6 | SLEW=slow;"),
            "moved led[1] must preserve DRIVE/SLEW electrical properties: {saved}"
        );
        assert!(
            saved.contains("Net \"led[2]\" Loc = \"IO_EB_B4\";"),
            "newly assigned led[2] missing: {saved}"
        );
        let reparsed = crate::engine::parse_constraints_text("ccf", &saved);
        assert!(reparsed.notes.is_empty(), "{:?}\n{saved}", reparsed.notes);
        assert_eq!(reparsed.pins.get("led[1]").map(String::as_str), Some("IO_EB_B3"));
        assert_eq!(
            reparsed.ccf_io.get("led[1]").and_then(|m| m.get("DRIVE")).map(String::as_str),
            Some("6")
        );
        assert_eq!(
            reparsed.ccf_io.get("led[1]").and_then(|m| m.get("SLEW")).map(String::as_str),
            Some("slow")
        );

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn pin_planner_preserves_split_constraints_ignores_external_tabs_and_handles_bom_crlf() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_split_pin_{}", std::process::id()));
        let outside = std::env::temp_dir().join(format!("fpgaflow_ext_pin_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let _ = fs::remove_dir_all(&outside);
        fs::create_dir_all(&dir).unwrap();
        fs::create_dir_all(&outside).unwrap();

        fs::write(
            dir.join("top.v"),
            "module top(input clk, output [1:0] led); endmodule\n",
        )
        .unwrap();
        // clock.pcf starts with a UTF-8 BOM + CRLF on line 1!
        let clock_pcf = dir.join("clock.pcf");
        fs::write(&clock_pcf, [b"\xEF\xBB\xBF".as_slice(), b"set_io clk 35\r\n"].concat()).unwrap();
        let leds_pcf = dir.join("leds.pcf");
        fs::write(&leds_pcf, "set_io led[0] 11\n").unwrap();

        // Unrelated external open constraint & HDL tabs outside `dir`.
        let ext_pcf = outside.join("other.pcf");
        fs::write(&ext_pcf, "set_io led[1] 42\nset_io stray 43\n").unwrap();
        let ext_v = outside.join("stray_top.v");
        fs::write(&ext_v, "module stray_top(input stray); endmodule\n").unwrap();

        let pins = ["35", "11", "37", "39", "42", "43"].map(|name| PackagePin {
            name: name.into(),
            ..Default::default()
        });
        let info = PackageInfo::new("sg48", pins.into());
        let mut planner = PinPlanner {
            package_cache: Some(("iCE40UP5K".into(), "sg48".into(), Ok(info))),
            ..Default::default()
        };

        let mut ed = CodeEditor::default();
        ed.close_all();
        ed.open_file(&ext_pcf);
        ed.open_file(&ext_v);

        planner.sync_from_editor(&ed, Some(&dir), "ice40", "iCE40UP5K", "sg48", true);
        assert_eq!(planner.top_module, "top", "external tab must not hijack top module");
        assert_eq!(
            sites(&planner),
            [("clk", "35"), ("led[0]", "11"), ("led[1]", "")],
            "BOM line 1 must parse and external other.pcf must not contaminate PinPlanner"
        );

        // Edit led[0] (owned by leds.pcf) and assign new led[1] (unowned -> default clock.pcf).
        planner.rows[1].site = "37".into();
        planner.rows[2].site = "39".into();
        planner.apply(&mut ed, Some(&dir), "ice40");
        assert!(!planner.status_error, "{}", planner.status_msg);

        // clock.pcf keeps BOM + CRLF (single BOM!) and gets ONLY clk + new led[1], NEVER led[0]!
        let clock_bytes = fs::read(&clock_pcf).unwrap();
        assert!(clock_bytes.starts_with(b"\xEF\xBB\xBF"), "clock.pcf BOM must be preserved");
        assert!(!clock_bytes[3..].starts_with(b"\xEF\xBB\xBF"), "no double BOM");
        let clock_text = std::str::from_utf8(&clock_bytes[3..]).unwrap();
        assert_eq!(clock_text, "set_io clk 35\r\nset_io led[1] 39\r\n");

        // leds.pcf gets updated led[0] and NEVER duplicates clk or led[1]!
        let leds_text = fs::read_to_string(&leds_pcf).unwrap();
        assert_eq!(leds_text, "set_io led[0] 37\n");

        // External file untouched.
        assert_eq!(fs::read_to_string(&ext_pcf).unwrap(), "set_io led[1] 42\nset_io stray 43\n");

        // Nested subdirectory constraint file (`backup/pins.pcf`) opened in editor must be ignored!
        let backup_dir = dir.join("backup");
        fs::create_dir_all(&backup_dir).unwrap();
        let nested_pcf = backup_dir.join("pins.pcf");
        fs::write(&nested_pcf, "set_io clk 42\nset_io nested_only 43\n").unwrap();
        ed.open_file(&nested_pcf);
        planner.sync_from_editor(&ed, Some(&dir), "ice40", "iCE40UP5K", "sg48", true);
        assert_eq!(
            sites(&planner),
            [("clk", "35"), ("led[0]", "37"), ("led[1]", "39")],
            "nested backup/pins.pcf must never contaminate root PinPlanner"
        );
        assert!(!planner.port_owners.values().flatten().any(|o| o.eq_ignore_ascii_case("pins.pcf")));

        let _ = fs::remove_dir_all(&dir);
        let _ = fs::remove_dir_all(&outside);
    }

    #[test]
    fn pin_planner_apply_preserves_external_disk_edits_and_reports_partial_split_failure() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_ext_edit_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();

        fs::write(
            dir.join("top.v"),
            "module top(input clk, output [1:0] led); endmodule\n",
        )
        .unwrap();
        let pcf = dir.join("top.pcf");
        fs::write(&pcf, "set_io clk 35\n").unwrap();

        let pins = ["35", "36", "11", "37"].map(|name| PackagePin {
            name: name.into(),
            ..Default::default()
        });
        let info = PackageInfo::new("sg48", pins.into());
        let mut planner = PinPlanner {
            package_cache: Some(("iCE40UP5K".into(), "sg48".into(), Ok(info))),
            ..Default::default()
        };
        let mut ed = CodeEditor::default();
        ed.close_all();

        // Sync loads clk=35 and arms the 2-second disk throttle.
        planner.sync_from_editor(&ed, Some(&dir), "ice40", "iCE40UP5K", "sg48", true);
        assert_eq!(sites(&planner), [("clk", "35"), ("led[0]", ""), ("led[1]", "")]);

        // External tool updates clk from 35 -> 36 on disk while user only edits led[0] = 11.
        fs::write(&pcf, "set_io clk 36\n").unwrap();
        planner.rows[1].site = "11".into();
        planner.pending.insert("led[0]".into());

        // Apply must re-read disk immediately, merge ONLY led[0]=11, and preserve clk=36!
        planner.apply(&mut ed, Some(&dir), "ice40");
        assert!(!planner.status_error, "{}", planner.status_msg);
        let saved = fs::read_to_string(&pcf).unwrap();
        assert!(saved.contains("set_io clk 36"), "external disk edit clk=36 was lost: {saved}");
        assert!(!saved.contains("set_io clk 35"), "stale clk=35 overwrote external edit: {saved}");
        assert!(saved.contains("set_io led[0] 11"), "{saved}");
        assert_eq!(planner.rows[0].site, "36", "untouched row should reconcile to fresh disk value");

        // Partial split-file write failure: when a_clock.pcf succeeds and z_leds.pcf fails,
        // status_msg accurately reports which file succeeded and which failed.
        let split_dir = std::env::temp_dir().join(format!("fpgaflow_partial_split_{}", std::process::id()));
        let _ = fs::remove_dir_all(&split_dir);
        fs::create_dir_all(&split_dir).unwrap();
        fs::write(split_dir.join("top.v"), "module top(input clk, output led); endmodule\n").unwrap();
        fs::write(split_dir.join("a_clock.pcf"), "set_io clk 35\n").unwrap();
        fs::create_dir_all(split_dir.join("z_leds.pcf")).unwrap(); // Directory blocks atomic replace!
        let mut ed2 = CodeEditor::default();
        ed2.close_all();
        ed2.new_tab("z_leds.pcf", "set_io led 11\n", Lang::Pcf);
        ed2.tabs[0].dirty = false; // Clean tab so preflight passes and write_project_file fails mid-apply.
        let mut p2 = PinPlanner {
            package_cache: Some(("iCE40UP5K".into(), "sg48".into(), Ok(PackageInfo::new(
                "sg48",
                ["35", "36", "11", "37"].map(|n| PackagePin { name: n.into(), ..Default::default() }).into(),
            )))),
            ..Default::default()
        };
        p2.sync_from_editor(&ed2, Some(&split_dir), "ice40", "iCE40UP5K", "sg48", true);
        p2.rows[0].site = "36".into();
        p2.rows[1].site = "37".into();
        p2.pending.insert("clk".into());
        p2.pending.insert("led".into());
        p2.apply(&mut ed2, Some(&split_dir), "ice40");
        assert!(p2.status_error);
        assert!(
            p2.status_msg.contains("Saved a_clock.pcf, but could not save z_leds.pcf"),
            "partial split failure must report both succeeded and failed files: {}",
            p2.status_msg
        );
        assert!(fs::read_to_string(split_dir.join("a_clock.pcf")).unwrap().contains("set_io clk 36"));
        assert!(!p2.pending.contains("clk"), "succeeded port pending flag should clear");
        assert!(p2.pending.contains("led"), "failed port pending flag should remain");
        let _ = fs::remove_dir_all(&split_dir);

        // Oversized (>1024) and parameterized ranges stay distinct from 1-bit scalars.
        let parsed_v = parse_verilog_modules(
            "module m #(parameter W = 8) (input clk, input [2047:0] huge, input [W-1:0] dyn_bus, input [U-1:0] unknown_bus); endmodule",
        );
        assert_eq!(parsed_v[0].ports[0].width_info(), PortWidth::Scalar);
        assert_eq!(parsed_v[0].ports[1].width_info(), PortWidth::Known(2048));
        assert_eq!(parsed_v[0].ports[2].width_info(), PortWidth::Known(8));
        assert_eq!(parsed_v[0].ports[3].width_info(), PortWidth::Unresolved);
        let parsed_vhdl = parse_vhdl_entities(
            "entity e is port (clk : in std_logic; bus : in std_logic_vector(WIDTH-1 downto 0)); end entity;",
        );
        assert_eq!(parsed_vhdl[0].ports[0].width_info(), PortWidth::Scalar);
        assert_eq!(parsed_vhdl[0].ports[1].width_info(), PortWidth::Unresolved);

        // expand_ports / expand_ports_with_skipped exclude oversized (>1024) and Unresolved vectors
        // instead of emitting bogus bare scalar pins, and surface clear diagnostics.
        let (expanded_v, skipped_v) = expand_ports_with_skipped(&parsed_v[0]);
        assert!(expanded_v.iter().any(|(n, _)| n == "clk"));
        assert!(expanded_v.iter().any(|(n, _)| n == "dyn_bus[0]"));
        assert!(
            !expanded_v.iter().any(|(n, _)| n == "huge" || n.starts_with("huge[")),
            "oversized vector must be excluded from expand_ports: {expanded_v:?}"
        );
        assert!(
            !expanded_v.iter().any(|(n, _)| n == "unknown_bus" || n.starts_with("unknown_bus[")),
            "unresolved vector must be excluded from expand_ports: {expanded_v:?}"
        );
        assert_eq!(skipped_v.len(), 2, "{skipped_v:?}");
        assert!(skipped_v.iter().any(|s| s.contains("huge") && s.contains("2048")));
        assert!(skipped_v.iter().any(|s| s.contains("unknown_bus") && s.contains("parameterized")));

        let (expanded_vhdl, skipped_vhdl) = expand_ports_with_skipped(&parsed_vhdl[0]);
        assert_eq!(expanded_vhdl, vec![("clk".to_string(), PortDir::In)]);
        assert_eq!(skipped_vhdl.len(), 1);
        assert!(skipped_vhdl[0].contains("bus") && skipped_vhdl[0].contains("parameterized"));

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn pin_planner_refuses_dirty_tab_concurrent_external_overwrite() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_dirty_ext_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();

        fs::write(dir.join("top.v"), "module top(input clk, output led); endmodule\n").unwrap();
        let pcf = dir.join("top.pcf");
        fs::write(&pcf, "set_io clk 35\nset_io led 11\n").unwrap();

        let mut ed = CodeEditor::default();
        ed.close_all();
        ed.open_file(&pcf);
        let pcf_i = ed.find_tab_by_path(&pcf).unwrap();
        // User makes an unsaved comment edit in the open editor tab.
        ed.tabs[pcf_i].content = "# user unsaved comment\nset_io clk 35\nset_io led 11\n".into();
        ed.tabs[pcf_i].dirty = true;

        let info = PackageInfo::new(
            "sg48",
            ["35", "36", "11", "37"]
                .map(|n| PackagePin { name: n.into(), ..Default::default() })
                .into(),
        );
        let mut planner = PinPlanner {
            package_cache: Some(("iCE40UP5K".into(), "sg48".into(), Ok(info))),
            ..Default::default()
        };
        planner.sync_from_editor(&ed, Some(&dir), "ice40", "iCE40UP5K", "sg48", true);

        // Concurrently, an external tool changes clk on disk (35 -> 36).
        fs::write(&pcf, "set_io clk 36\nset_io led 11\n").unwrap();

        // User edits led -> 37 in Pin Planner and clicks Apply.
        planner.rows[1].site = "37".into();
        planner.mark_pending("led");
        planner.apply(&mut ed, Some(&dir), "ice40");

        // Must refuse to overwrite, report a clear conflict, preserve external clk=36 on disk,
        // preserve unsaved editor comment, and keep led pending!
        assert!(planner.status_error, "expected conflict error, got: {}", planner.status_msg);
        assert!(
            planner.status_msg.contains("unsaved editor changes")
                && planner.status_msg.contains("changed on disk"),
            "{}",
            planner.status_msg
        );
        let on_disk = fs::read_to_string(&pcf).unwrap();
        assert!(on_disk.contains("set_io clk 36"), "external clk=36 was clobbered: {on_disk}");
        assert!(!on_disk.contains("set_io led 37"), "file should not have been overwritten: {on_disk}");
        assert!(ed.tabs[pcf_i].dirty);
        assert!(ed.tabs[pcf_i].content.contains("# user unsaved comment"));
        assert!(planner.pending.contains("led"), "pending edit must remain for retry after reconcile");

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn pin_planner_preserves_pending_baseline_across_rescans_deletions_and_iostd_changes() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_pending_base_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();

        fs::write(dir.join("top.v"), "module top(input clk, output led); endmodule\n").unwrap();
        let lpf = dir.join("top.lpf");
        fs::write(
            &lpf,
            "LOCATE COMP \"clk\" SITE \"P3\";\nIOBUF PORT \"clk\" IO_TYPE=LVCMOS33;\nLOCATE COMP \"led\" SITE \"A1\";\nIOBUF PORT \"led\" IO_TYPE=LVCMOS33;\n",
        )
        .unwrap();

        let info = PackageInfo::new(
            "CABGA381",
            ["P3", "P4", "P5", "A1", "A2"]
                .map(|n| PackagePin { name: n.into(), ..Default::default() })
                .into(),
        );
        let mut ed = CodeEditor::default();
        ed.close_all();

        // 1. >2s rescan + site change conflict:
        let mut planner = PinPlanner {
            package_cache: Some(("LFE5U-25F".into(), "CABGA381".into(), Ok(info.clone()))),
            ..Default::default()
        };
        planner.sync_from_editor(&ed, Some(&dir), "ecp5", "LFE5U-25F", "CABGA381", true);
        planner.rows[0].site = "P4".into();
        planner.mark_pending("clk");
        // External edit changes clk site to P5 BEFORE an intermediate >2s rescan!
        fs::write(
            &lpf,
            "LOCATE COMP \"clk\" SITE \"P5\";\nIOBUF PORT \"clk\" IO_TYPE=LVCMOS33;\nLOCATE COMP \"led\" SITE \"A1\";\nIOBUF PORT \"led\" IO_TYPE=LVCMOS33;\n",
        )
        .unwrap();
        planner.sync_from_editor(&ed, Some(&dir), "ecp5", "LFE5U-25F", "CABGA381", true);
        planner.apply(&mut ed, Some(&dir), "ecp5");
        assert!(
            planner.status_msg.contains("also changed on disk") && planner.status_msg.contains("P5"),
            "conflict after intermediate rescan must still be reported: {}",
            planner.status_msg
        );

        // 2. >2s rescan + external deletion conflict:
        fs::write(
            &lpf,
            "LOCATE COMP \"clk\" SITE \"P3\";\nIOBUF PORT \"clk\" IO_TYPE=LVCMOS33;\nLOCATE COMP \"led\" SITE \"A1\";\nIOBUF PORT \"led\" IO_TYPE=LVCMOS33;\n",
        )
        .unwrap();
        planner.sync_from_editor(&ed, Some(&dir), "ecp5", "LFE5U-25F", "CABGA381", true);
        planner.rows[0].site = "P4".into();
        planner.mark_pending("clk");
        // External tool deletes clk from top.lpf, then an intermediate rescan runs.
        fs::write(&lpf, "LOCATE COMP \"led\" SITE \"A1\";\nIOBUF PORT \"led\" IO_TYPE=LVCMOS33;\n")
            .unwrap();
        planner.sync_from_editor(&ed, Some(&dir), "ecp5", "LFE5U-25F", "CABGA381", true);
        planner.apply(&mut ed, Some(&dir), "ecp5");
        assert!(
            planner.status_msg.contains("also changed on disk")
                && planner.status_msg.contains("removed on disk"),
            "external deletion conflict after rescan must be reported: {}",
            planner.status_msg
        );

        // 3. >2s rescan + IO-standard-only external change conflict:
        fs::write(
            &lpf,
            "LOCATE COMP \"clk\" SITE \"P3\";\nIOBUF PORT \"clk\" IO_TYPE=LVCMOS33;\nLOCATE COMP \"led\" SITE \"A1\";\nIOBUF PORT \"led\" IO_TYPE=LVCMOS33;\n",
        )
        .unwrap();
        planner.sync_from_editor(&ed, Some(&dir), "ecp5", "LFE5U-25F", "CABGA381", true);
        planner.rows[0].iostd = "LVCMOS25".into();
        planner.mark_pending("clk");
        // External tool changes ONLY clk's IO_TYPE to LVCMOS18 (site stays P3!), then rescan runs.
        fs::write(
            &lpf,
            "LOCATE COMP \"clk\" SITE \"P3\";\nIOBUF PORT \"clk\" IO_TYPE=LVCMOS18;\nLOCATE COMP \"led\" SITE \"A1\";\nIOBUF PORT \"led\" IO_TYPE=LVCMOS33;\n",
        )
        .unwrap();
        planner.sync_from_editor(&ed, Some(&dir), "ecp5", "LFE5U-25F", "CABGA381", true);
        planner.apply(&mut ed, Some(&dir), "ecp5");
        assert!(
            planner.status_msg.contains("also changed on disk")
                && planner.status_msg.contains("LVCMOS18"),
            "IO-standard-only external change after rescan must be reported: {}",
            planner.status_msg
        );

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn pin_planner_multi_owner_port_stays_pending_when_second_file_fails() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_multi_owner_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();

        fs::write(dir.join("top.v"), "module top(input clk, output led); endmodule\n").unwrap();
        // `clk` is owned by BOTH a_first.pcf AND z_second.pcf; `led` is owned ONLY by a_first.pcf.
        fs::write(dir.join("a_first.pcf"), "set_io clk 35\nset_io led 11\n").unwrap();
        fs::create_dir_all(dir.join("z_second.pcf")).unwrap(); // Directory blocks write!

        let mut ed = CodeEditor::default();
        ed.close_all();
        ed.new_tab("z_second.pcf", "set_io clk 35\n", Lang::Pcf);
        ed.tabs[0].dirty = false; // Clean tab so preflight passes and write_project_file fails mid-apply.

        let info = PackageInfo::new(
            "sg48",
            ["35", "36", "11", "37"]
                .map(|n| PackagePin { name: n.into(), ..Default::default() })
                .into(),
        );
        let mut planner = PinPlanner {
            package_cache: Some(("iCE40UP5K".into(), "sg48".into(), Ok(info))),
            ..Default::default()
        };
        planner.sync_from_editor(&ed, Some(&dir), "ice40", "iCE40UP5K", "sg48", true);
        planner.rows[0].site = "36".into();
        planner.rows[1].site = "37".into();
        planner.mark_pending("clk");
        planner.mark_pending("led");

        planner.apply(&mut ed, Some(&dir), "ice40");
        assert!(planner.status_error, "{}", planner.status_msg);
        assert!(
            planner.status_msg.contains("Saved a_first.pcf, but could not save z_second.pcf"),
            "{}",
            planner.status_msg
        );
        assert!(
            !planner.pending.contains("led"),
            "port owned solely by succeeded file should clear pending"
        );
        assert!(
            planner.pending.contains("clk"),
            "port owned by BOTH a_first.pcf and failed z_second.pcf MUST stay pending"
        );

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn pin_planner_detects_externally_deleted_constraint_file_with_open_or_closed_tab() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_del_file_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();

        fs::write(dir.join("top.v"), "module top(input clk, output led); endmodule\n").unwrap();
        let pcf = dir.join("top.pcf");
        let info = PackageInfo::new(
            "sg48",
            ["35", "36", "11", "37"]
                .map(|n| PackagePin { name: n.into(), ..Default::default() })
                .into(),
        );

        // Case A: Open CLEAN tab for top.pcf, then top.pcf is externally deleted on disk!
        fs::write(&pcf, "set_io clk 35\nset_io led 11\n").unwrap();
        let mut ed = CodeEditor::default();
        ed.close_all();
        ed.open_file(&pcf);
        let mut planner = PinPlanner {
            package_cache: Some(("iCE40UP5K".into(), "sg48".into(), Ok(info.clone()))),
            ..Default::default()
        };
        planner.sync_from_editor(&ed, Some(&dir), "ice40", "iCE40UP5K", "sg48", true);
        planner.rows[1].site = "37".into();
        planner.mark_pending("led");

        fs::remove_file(&pcf).unwrap();
        // Even an intermediate rescan must NOT reintroduce the deleted clean tab as live disk state!
        let collected = collect_project_files(Some(&dir), &ed);
        assert!(
            !collected.iter().any(|f| f.name.eq_ignore_ascii_case("top.pcf")),
            "collect_project_files must not reintroduce a clean tab whose disk file was deleted"
        );
        planner.apply(&mut ed, Some(&dir), "ice40");
        assert!(planner.status_error, "expected external deletion error: {}", planner.status_msg);
        assert!(
            planner.status_msg.contains("deleted on disk"),
            "expected deleted-on-disk message: {}",
            planner.status_msg
        );
        assert!(!pcf.exists(), "Apply must NOT silently recreate externally deleted top.pcf");
        assert!(planner.pending.contains("led"), "pending edit must be preserved");

        // Case B: NO constraint tab open, top.pcf is externally deleted on disk (even across rescan)!
        fs::write(&pcf, "set_io clk 35\nset_io led 11\n").unwrap();
        let mut ed2 = CodeEditor::default();
        ed2.close_all();
        let mut planner2 = PinPlanner {
            package_cache: Some(("iCE40UP5K".into(), "sg48".into(), Ok(info))),
            ..Default::default()
        };
        planner2.sync_from_editor(&ed2, Some(&dir), "ice40", "iCE40UP5K", "sg48", true);
        planner2.rows[1].site = "37".into();
        planner2.mark_pending("led");

        fs::remove_file(&pcf).unwrap();
        // Intermediate >2s rescan runs BEFORE Apply:
        planner2.sync_from_editor(&ed2, Some(&dir), "ice40", "iCE40UP5K", "sg48", true);
        planner2.apply(&mut ed2, Some(&dir), "ice40");
        assert!(planner2.status_error, "expected external deletion error: {}", planner2.status_msg);
        assert!(
            planner2.status_msg.contains("deleted on disk"),
            "expected deleted-on-disk message: {}",
            planner2.status_msg
        );
        assert!(!pcf.exists(), "Apply must NOT silently recreate deleted top.pcf when tab is closed");
        assert!(planner2.pending.contains("led"), "pending edit must remain intact");

        // Case C: Constraint-only port (NOT declared in HDL) edited in planner -> external file
        // deletion (tab closed) -> intermediate rescan -> Apply must preserve the pending row and
        // report the deletion conflict instead of dropping the pending port and its baseline!
        fs::write(dir.join("top.v"), "module top(input clk); endmodule\n").unwrap();
        fs::write(&pcf, "set_io clk 35\nset_io extra_pin 11\n").unwrap();
        let mut ed3 = CodeEditor::default();
        ed3.close_all();
        let mut planner3 = PinPlanner {
            package_cache: Some(("iCE40UP5K".into(), "sg48".into(), Ok(PackageInfo::new(
                "sg48",
                ["35", "36", "11", "37"].map(|n| PackagePin { name: n.into(), ..Default::default() }).into(),
            )))),
            ..Default::default()
        };
        planner3.sync_from_editor(&ed3, Some(&dir), "ice40", "iCE40UP5K", "sg48", true);
        let extra_i = planner3.rows.iter().position(|r| r.port == "extra_pin").expect("constraint-only port");
        planner3.rows[extra_i].site = "37".into();
        planner3.mark_pending("extra_pin");

        fs::remove_file(&pcf).unwrap();
        // Intermediate >2s rescan runs while top.pcf is gone:
        planner3.sync_from_editor(&ed3, Some(&dir), "ice40", "iCE40UP5K", "sg48", true);
        assert!(
            planner3.pending.contains("extra_pin"),
            "rescan must preserve pending constraint-only port after external deletion"
        );
        assert!(
            planner3.rows.iter().any(|r| r.port == "extra_pin" && r.site == "37"),
            "rescan must keep pending constraint-only row and its edited site"
        );
        planner3.apply(&mut ed3, Some(&dir), "ice40");
        assert!(planner3.status_error, "expected external deletion error: {}", planner3.status_msg);
        assert!(
            planner3.status_msg.contains("deleted on disk"),
            "expected deleted-on-disk message: {}",
            planner3.status_msg
        );
        assert!(!pcf.exists(), "Apply must NOT silently recreate deleted top.pcf");
        assert!(planner3.pending.contains("extra_pin"));

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn pin_planner_refuses_pathless_dirty_tab_overwriting_externally_created_file() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_pathless_col_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();

        fs::write(dir.join("top.v"), "module top(input clk, output led); endmodule\n").unwrap();
        let pins_pcf = dir.join("pins.pcf");

        let mut ed = CodeEditor::default();
        ed.close_all();
        // Newly created pathless unsaved buffer (`path == None`, `disk_fingerprint == None`).
        ed.new_tab("pins.pcf", "# unsaved buffer\nset_io clk 35\n", Lang::Pcf);
        let tab_i = ed.tabs.iter().position(|t| t.name == "pins.pcf").unwrap();
        ed.tabs[tab_i].dirty = true;
        assert!(ed.tabs[tab_i].path.is_none());
        assert!(ed.tabs[tab_i].disk_fingerprint.is_none());

        let info = PackageInfo::new(
            "sg48",
            ["35", "36", "11", "37"]
                .map(|n| PackagePin { name: n.into(), ..Default::default() })
                .into(),
        );
        let mut planner = PinPlanner {
            package_cache: Some(("iCE40UP5K".into(), "sg48".into(), Ok(info))),
            ..Default::default()
        };
        planner.sync_from_editor(&ed, Some(&dir), "ice40", "iCE40UP5K", "sg48", true);
        planner.rows[1].site = "37".into();
        planner.mark_pending("led");

        // External tool creates `pins.pcf` on disk concurrently!
        let external_disk = "# externally created\nset_io clk 36\n";
        fs::write(&pins_pcf, external_disk).unwrap();

        planner.apply(&mut ed, Some(&dir), "ice40");
        assert!(planner.status_error, "expected collision error: {}", planner.status_msg);
        assert!(
            planner.status_msg.contains("unsaved editor changes")
                && planner.status_msg.contains("already exists on disk"),
            "{}",
            planner.status_msg
        );
        assert_eq!(
            fs::read_to_string(&pins_pcf).unwrap(),
            external_disk,
            "externally created pins.pcf must be preserved untouched"
        );
        assert!(ed.tabs[tab_i].dirty && ed.tabs[tab_i].content.contains("# unsaved buffer"));
        assert!(planner.pending.contains("led"));

        // Non-regular entry collision (existing directory at `z_dir.pcf`) on a dirty pathless tab
        // must abort during preflight BEFORE writing earlier split file `a_first.pcf`!
        let dir2 = std::env::temp_dir().join(format!("fpgaflow_pathless_dir_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir2);
        fs::create_dir_all(&dir2).unwrap();
        fs::write(dir2.join("top.v"), "module top(input clk, output led); endmodule\n").unwrap();
        let a_first = dir2.join("a_first.pcf");
        fs::write(&a_first, "set_io clk 35\n").unwrap();
        fs::create_dir_all(dir2.join("z_dir.pcf")).unwrap();
        let mut ed2 = CodeEditor::default();
        ed2.close_all();
        ed2.new_tab("z_dir.pcf", "set_io led 11\n", Lang::Pcf);
        let z_i = ed2.tabs.iter().position(|t| t.name == "z_dir.pcf").unwrap();
        ed2.tabs[z_i].dirty = true;
        let mut planner2 = PinPlanner {
            package_cache: Some(("iCE40UP5K".into(), "sg48".into(), Ok(PackageInfo::new(
                "sg48",
                ["35", "36", "11", "37"].map(|n| PackagePin { name: n.into(), ..Default::default() }).into(),
            )))),
            ..Default::default()
        };
        planner2.sync_from_editor(&ed2, Some(&dir2), "ice40", "iCE40UP5K", "sg48", true);
        planner2.rows[0].site = "36".into();
        planner2.rows[1].site = "37".into();
        planner2.mark_pending("clk");
        planner2.mark_pending("led");
        planner2.apply(&mut ed2, Some(&dir2), "ice40");
        assert!(planner2.status_error, "expected preflight directory collision error: {}", planner2.status_msg);
        assert!(
            planner2.status_msg.contains("already exists on disk"),
            "{}",
            planner2.status_msg
        );
        assert_eq!(
            fs::read_to_string(&a_first).unwrap(),
            "set_io clk 35\n",
            "earlier split file must NOT be written when later pathless dirty tab collides with a directory"
        );
        assert!(planner2.pending.contains("clk") && planner2.pending.contains("led"));
        let _ = fs::remove_dir_all(&dir2);

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn pin_planner_tracks_standalone_siteless_iostd_baseline_conflicts() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_siteless_io_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();

        fs::write(dir.join("top.v"), "module top(input clk, output led); endmodule\n").unwrap();
        let lpf = dir.join("top.lpf");
        // Standalone site-less IOBUF for clk (no LOCATE COMP for clk!).
        fs::write(
            &lpf,
            "IOBUF PORT \"clk\" IO_TYPE=LVCMOS33;\nLOCATE COMP \"led\" SITE \"A1\";\n",
        )
        .unwrap();

        let info = PackageInfo::new(
            "CABGA381",
            ["P3", "A1"]
                .map(|n| PackagePin { name: n.into(), ..Default::default() })
                .into(),
        );
        let mut ed = CodeEditor::default();
        ed.close_all();
        let mut planner = PinPlanner {
            package_cache: Some(("LFE5U-25F".into(), "CABGA381".into(), Ok(info))),
            ..Default::default()
        };
        planner.sync_from_editor(&ed, Some(&dir), "ecp5", "LFE5U-25F", "CABGA381", true);
        assert_eq!(
            planner.loaded_disk_state.get("clk"),
            Some(&Some((String::new(), "LVCMOS33".to_string()))),
            "standalone site-less IOBUF must be tracked in loaded_disk_state"
        );

        // User edits clk in Pin Planner (assigns site P3, or changes iostd to LVCMOS25).
        planner.rows[0].site = "P3".into();
        planner.rows[0].iostd = "LVCMOS25".into();
        planner.mark_pending("clk");

        // External tool changes standalone IOBUF on disk from LVCMOS33 -> LVCMOS18 (still site-less!),
        // and an intermediate rescan runs before Apply.
        fs::write(
            &lpf,
            "IOBUF PORT \"clk\" IO_TYPE=LVCMOS18;\nLOCATE COMP \"led\" SITE \"A1\";\n",
        )
        .unwrap();
        planner.sync_from_editor(&ed, Some(&dir), "ecp5", "LFE5U-25F", "CABGA381", true);
        planner.apply(&mut ed, Some(&dir), "ecp5");
        assert!(
            planner.status_msg.contains("also changed on disk")
                && planner.status_msg.contains("LVCMOS18"),
            "external change on standalone site-less IOBUF must be reported as conflict: {}",
            planner.status_msg
        );

        let _ = fs::remove_dir_all(&dir);
    }
}
