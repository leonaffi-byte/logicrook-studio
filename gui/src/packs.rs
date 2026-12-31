// SPDX-License-Identifier: MPL-2.0
//! Unified Pack Manager: catalog, storage, validation, linking, offline installation and
//! SHA-256-verified downloads for optional FPGA family & tool packs alongside the core Lattice
//! chip database packs in [`crate::chipdb`].

use crate::chipdb::{self, Family, PackInfo, Phase, DB_VERSION, INDEX_FILE};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::env::consts::EXE_SUFFIX;
use std::ffi::OsString;
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::sync::atomic::AtomicBool;

/// Maximum downloaded archive size for optional tool packs (2 GiB; covers OSS CAD Suite / OpenXC7).
const MAX_TOOL_DOWNLOAD_BYTES: u64 = 2 * 1024 * 1024 * 1024;
/// Optional metadata file inside a tool pack archive identifying its pack ID.
pub const PACK_META_FILE: &str = "fpgaflow-pack.json";
/// Ownership marker written exclusively by LogicRook into managed pack directories.
const INSTALLED_MARKER: &str = ".fpgaflow-pack.json";
const REGISTRY_FILE: &str = "packs.json";
const REGISTRY_VERSION: u32 = 1;

/// The 7 optional FPGA family and tool packs.
#[derive(Clone, Copy, PartialEq, Eq, Debug, Hash, PartialOrd, Ord)]
pub enum ToolPack {
    OpenXc7,
    Gowin,
    CycloneV,
    GateMate,
    Simulators,
    Programmer,
    Riscv,
}

impl ToolPack {
    pub const ALL: [ToolPack; 7] = [
        ToolPack::OpenXc7,
        ToolPack::Gowin,
        ToolPack::CycloneV,
        ToolPack::GateMate,
        ToolPack::Simulators,
        ToolPack::Programmer,
        ToolPack::Riscv,
    ];

    /// Canonical CLI and manifest identifier.
    pub fn id(self) -> &'static str {
        match self {
            ToolPack::OpenXc7 => "openxc7",
            ToolPack::Gowin => "gowin",
            ToolPack::CycloneV => "cyclonev",
            ToolPack::GateMate => "gatemate",
            ToolPack::Simulators => "simulators",
            ToolPack::Programmer => "programmer",
            ToolPack::Riscv => "riscv",
        }
    }

    /// Full human-readable name.
    pub fn label(self) -> &'static str {
        match self {
            ToolPack::OpenXc7 => "AMD/Xilinx 7-Series (OpenXC7)",
            ToolPack::Gowin => "Gowin (OSS CAD Suite)",
            ToolPack::CycloneV => "Intel Cyclone V (Mistral)",
            ToolPack::GateMate => "Cologne Chip GateMate",
            ToolPack::Simulators => "HDL Simulators",
            ToolPack::Programmer => "Hardware Programmers",
            ToolPack::Riscv => "RISC-V Firmware Compiler",
        }
    }

    /// Concise label for compact UI cards.
    pub fn short_label(self) -> &'static str {
        match self {
            ToolPack::OpenXc7 => "Xilinx 7-Series",
            ToolPack::Gowin => "Gowin",
            ToolPack::CycloneV => "Cyclone V",
            ToolPack::GateMate => "GateMate",
            ToolPack::Simulators => "Simulators",
            ToolPack::Programmer => "Programmers",
            ToolPack::Riscv => "RISC-V Compiler",
        }
    }

    /// Subtitle describing the included tools.
    pub fn description(self) -> &'static str {
        match self {
            ToolPack::OpenXc7 => "Artix-7, Spartan-7, Kintex-7, Zynq-7000 PL: nextpnr-xilinx, xc7frames2bit, prjxray-db, bitread",
            ToolPack::Gowin => "Gowin GW1N/GW2A/GW5A: nextpnr-himbaechel, gowin_pack, chipdbs (OSS CAD Suite)",
            ToolPack::CycloneV => "Intel Cyclone V preview: nextpnr-mistral",
            ToolPack::GateMate => "GateMate CCGM1A1/A2: nextpnr-himbaechel, gmpack, chipdbs (OSS CAD Suite)",
            ToolPack::Simulators => "Verilog/SystemVerilog (iverilog, vvp) and VHDL-2008 (ghdl)",
            ToolPack::Programmer => "USB hardware loaders: openFPGALoader, iceprog, ecpprog",
            ToolPack::Riscv => "C compiler for System firmware: clang + ld.lld or riscv-none-elf-gcc",
        }
    }

    /// Short description of expected files when linking a local folder.
    pub fn expected_summary(self) -> &'static str {
        match self {
            ToolPack::OpenXc7 => {
                "bin/nextpnr-xilinx, bin/xc7frames2bit, bin/bitread, libexec/fasm2frames, share/nextpnr/external/prjxray-db, and share/nextpnr/himbaechel/xilinx/chipdb-xc7*.bin"
            }
            ToolPack::Gowin => {
                "bin/nextpnr-himbaechel, bin/gowin_pack, and share/nextpnr/himbaechel/gowin/chipdb-*.bin"
            }
            ToolPack::CycloneV => "nextpnr-mistral (in bin/ or folder root)",
            ToolPack::GateMate => {
                "bin/nextpnr-himbaechel, bin/gmpack, and share/nextpnr/himbaechel/gatemate/chipdb-CCGM1A*.bin"
            }
            ToolPack::Simulators => "iverilog + vvp and/or ghdl",
            ToolPack::Programmer => "openFPGALoader, iceprog, or ecpprog",
            ToolPack::Riscv => "clang + ld.lld, riscv-none-elf-gcc, or riscv64-unknown-elf-gcc",
        }
    }

    /// Highest-priority environment variable override for this pack.
    pub fn env_var(self) -> &'static str {
        match self {
            ToolPack::OpenXc7 => "FPGAFLOW_OPENXC7",
            ToolPack::Gowin => "FPGAFLOW_GOWIN",
            ToolPack::CycloneV => "FPGAFLOW_MISTRAL",
            ToolPack::GateMate => "FPGAFLOW_GATEMATE",
            ToolPack::Simulators => "FPGAFLOW_SIMULATORS",
            ToolPack::Programmer => "FPGAFLOW_PROGRAMMER",
            ToolPack::Riscv => "FPGAFLOW_RISCV",
        }
    }

    /// True for optional FPGA family packs; false for cross-family tool packs.
    pub fn is_family(self) -> bool {
        matches!(
            self,
            ToolPack::OpenXc7 | ToolPack::Gowin | ToolPack::CycloneV | ToolPack::GateMate
        )
    }

    /// Flow key used for themed indicator dot colors.
    pub fn flow_color_key(self) -> &'static str {
        match self {
            ToolPack::OpenXc7 => "artix7",
            ToolPack::Gowin => "gowin",
            ToolPack::CycloneV => "cyclonev",
            ToolPack::GateMate => "gatemate",
            ToolPack::Simulators => "ice40",
            ToolPack::Programmer => "ecp5",
            ToolPack::Riscv => "nexus",
        }
    }

    /// Parses an id or common alias in any case.
    pub fn parse(s: &str) -> Option<ToolPack> {
        match s.trim().to_ascii_lowercase().as_str() {
            "openxc7" | "xc7" | "artix7" | "spartan7" | "kintex7" | "zynq7" | "xilinx" | "7series" => {
                Some(ToolPack::OpenXc7)
            }
            "gowin" | "gw1n" | "apicula" => Some(ToolPack::Gowin),
            "cyclonev" | "cyclone-v" | "mistral" => Some(ToolPack::CycloneV),
            "gatemate" | "peppercorn" | "ccgm" => Some(ToolPack::GateMate),
            "simulators" | "simulator" | "sim" | "ghdl" | "iverilog" => Some(ToolPack::Simulators),
            "programmer" | "programmers" | "prog" | "openfpgaloader" => Some(ToolPack::Programmer),
            "riscv" | "riscv32" | "firmware" | "compiler" => Some(ToolPack::Riscv),
            _ => None,
        }
    }

    /// The optional pack required to build a given device flow (`DeviceRow::flow`).
    pub fn from_flow(flow: &str) -> Option<ToolPack> {
        match flow {
            "artix7" | "spartan7" | "kintex7" | "zynq7" => Some(ToolPack::OpenXc7),
            "gowin" => Some(ToolPack::Gowin),
            "cyclonev" => Some(ToolPack::CycloneV),
            "gatemate" => Some(ToolPack::GateMate),
            _ => None,
        }
    }
}

/// Unified pack identifier covering both Core Lattice Chip Databases (4) and Optional Packs (7).
#[derive(Clone, Copy, PartialEq, Eq, Debug, Hash)]
pub enum PackId {
    Database(Family),
    Tool(ToolPack),
}

impl PackId {
    pub const ALL: [PackId; 11] = [
        PackId::Database(Family::Ice40),
        PackId::Database(Family::Ecp5),
        PackId::Database(Family::MachXo),
        PackId::Database(Family::Nexus),
        PackId::Tool(ToolPack::OpenXc7),
        PackId::Tool(ToolPack::Gowin),
        PackId::Tool(ToolPack::CycloneV),
        PackId::Tool(ToolPack::GateMate),
        PackId::Tool(ToolPack::Simulators),
        PackId::Tool(ToolPack::Programmer),
        PackId::Tool(ToolPack::Riscv),
    ];

    pub fn id(self) -> &'static str {
        match self {
            PackId::Database(f) => f.id(),
            PackId::Tool(p) => p.id(),
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            PackId::Database(f) => f.label(),
            PackId::Tool(p) => p.label(),
        }
    }

    pub fn parse(s: &str) -> Option<PackId> {
        if let Some(f) = Family::parse(s) {
            return Some(PackId::Database(f));
        }
        ToolPack::parse(s).map(PackId::Tool)
    }
}

/// How an optional pack is currently satisfied.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum PackStatus {
    /// Explicitly configured via an environment variable (`FPGAFLOW_*`).
    EnvVar { var: &'static str, path: PathBuf },
    /// Bundled inside the LogicRook Studio toolchain directory.
    Bundled(PathBuf),
    /// Managed installation inside `<data_dir>/packs/<id>/` (or `FPGAFLOW_PACKS_DIR/<id>/`).
    Installed(PathBuf),
    /// Local directory linked in `packs.json`.
    Linked(PathBuf),
    /// Detected on system `PATH` or standard OS install folders.
    OnPath(PathBuf),
    /// Not found anywhere.
    NotInstalled,
}

impl PackStatus {
    pub fn is_available(&self) -> bool {
        !matches!(self, PackStatus::NotInstalled)
    }

    pub fn path(&self) -> Option<&Path> {
        match self {
            PackStatus::EnvVar { path, .. }
            | PackStatus::Bundled(path)
            | PackStatus::Installed(path)
            | PackStatus::Linked(path)
            | PackStatus::OnPath(path) => Some(path.as_path()),
            PackStatus::NotInstalled => None,
        }
    }

    pub fn badge(&self) -> &'static str {
        match self {
            PackStatus::EnvVar { .. } => "Env",
            PackStatus::Bundled(_) => "Bundled",
            PackStatus::Installed(_) => "Installed",
            PackStatus::Linked(_) => "Linked",
            PackStatus::OnPath(_) => "On PATH",
            PackStatus::NotInstalled => "Not installed",
        }
    }

    pub fn detail(&self) -> String {
        match self {
            PackStatus::EnvVar { var, path } => format!("{var}={}", path.display()),
            PackStatus::Bundled(p) => format!("bundled ({})", p.display()),
            PackStatus::Installed(p) => format!("installed ({})", p.display()),
            PackStatus::Linked(p) => format!("linked ({})", p.display()),
            PackStatus::OnPath(p) => format!("on PATH ({})", p.display()),
            PackStatus::NotInstalled => "not installed".to_string(),
        }
    }
}

// ---------------------------------------------------------------------------- storage & registry

/// Checks that `p` has no symlinked or non-directory prefixes and, if `p` already exists on disk,
/// is a real directory (rejecting existing regular files, trailing-separator file paths, and
/// non-`NotFound` metadata errors such as `ENOTDIR`).
pub(crate) fn check_storage_dir_safe(p: &Path, label: &str) -> Result<(), String> {
    check_no_symlinks_on_existing_prefixes(p)?;
    // Walk normalized components (which strips trailing separators) so `/path/to/file/` is also
    // inspected directly as `/path/to/file` on every OS, then inspect `p` verbatim.
    let mut normalized = PathBuf::new();
    for comp in p.components() {
        normalized.push(comp);
    }
    for candidate in [normalized.as_path(), p] {
        match fs::symlink_metadata(candidate) {
            Ok(meta) if meta.file_type().is_symlink() => {
                return Err(format!("refusing to use symbolic link {} for {label}", p.display()));
            }
            Ok(meta) if !meta.is_dir() => {
                return Err(format!("{label} {} exists and is not a directory", p.display()));
            }
            Ok(_) => {}
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
            Err(e) => {
                return Err(format!("cannot inspect {label} {}: {e}", p.display()));
            }
        }
    }
    Ok(())
}

/// Resolves the trusted absolute root for managed optional tool packs.
/// Rejects relative `FPGAFLOW_PACKS_DIR`, `..` traversal, symlinks, non-directory targets, and never falls back to `/tmp`.
pub fn trusted_packs_root() -> Result<PathBuf, String> {
    if let Some(d) = std::env::var_os("FPGAFLOW_PACKS_DIR").filter(|d| !d.is_empty()) {
        let p = PathBuf::from(d);
        if !chipdb::is_trusted_absolute_env_path(&p) {
            return Err("FPGAFLOW_PACKS_DIR must be an absolute path without '..' or control characters".into());
        }
        check_storage_dir_safe(&p, "FPGAFLOW_PACKS_DIR")?;
        return Ok(p);
    }
    let home = chipdb::trusted_data_home().ok_or(
        "cannot determine a trusted per-user data directory for tool packs (HOME / %LOCALAPPDATA% / XDG_DATA_HOME is not set to an absolute path)",
    )?;
    let p = home.join("packs");
    check_storage_dir_safe(&p, "tool packs directory")?;
    Ok(p)
}

/// Resolves the trusted absolute path to `packs.json`.
/// Lives at `<data_dir>/packs.json` by default, or `<FPGAFLOW_PACKS_DIR>/packs.json` when overridden
/// so isolated environments and tests never mutate the user's global registry.
pub fn trusted_registry_path() -> Result<PathBuf, String> {
    if let Some(d) = std::env::var_os("FPGAFLOW_PACKS_DIR").filter(|d| !d.is_empty()) {
        let p = PathBuf::from(d);
        if !chipdb::is_trusted_absolute_env_path(&p) {
            return Err("FPGAFLOW_PACKS_DIR must be an absolute path without '..' or control characters".into());
        }
        check_storage_dir_safe(&p, "FPGAFLOW_PACKS_DIR")?;
        let reg = p.join(REGISTRY_FILE);
        check_registry_path_safe(&reg)?;
        return Ok(reg);
    }
    let home = chipdb::trusted_data_home().ok_or(
        "cannot determine a trusted per-user data directory for pack registry (HOME / %LOCALAPPDATA% / XDG_DATA_HOME is not set to an absolute path)",
    )?;
    check_storage_dir_safe(&home, "data directory")?;
    let reg = home.join(REGISTRY_FILE);
    check_registry_path_safe(&reg)?;
    Ok(reg)
}

/// Managed storage root for optional tool packs (returns empty PathBuf if no trusted root exists).
pub fn packs_root() -> PathBuf {
    trusted_packs_root().unwrap_or_default()
}

/// Managed directory for one optional pack: `<packs_root>/<id>`.
pub fn managed_dir(pack: ToolPack) -> PathBuf {
    trusted_packs_root()
        .ok()
        .map(|r| r.join(pack.id()))
        .unwrap_or_default()
}

/// Path to `packs.json` holding linked local folders (empty PathBuf if no trusted root exists).
pub fn registry_path() -> PathBuf {
    trusted_registry_path().unwrap_or_default()
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Registry {
    #[serde(default = "default_registry_version")]
    pub version: u32,
    #[serde(default)]
    pub links: BTreeMap<String, String>,
}

fn default_registry_version() -> u32 {
    REGISTRY_VERSION
}

impl Default for Registry {
    fn default() -> Self {
        Self {
            version: REGISTRY_VERSION,
            links: BTreeMap::new(),
        }
    }
}

pub fn load_registry() -> Registry {
    trusted_registry_path()
        .map(|p| load_registry_from(&p))
        .unwrap_or_default()
}

/// Reads `packs.json` after verifying neither the file nor any existing parent is a symlink.
pub fn load_registry_checked(path: &Path) -> Result<Registry, String> {
    check_registry_path_safe(path)?;
    match fs::read_to_string(path) {
        Ok(txt) => serde_json::from_str::<Registry>(&txt)
            .map_err(|e| format!("invalid pack registry {}: {e}", path.display())),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Registry::default()),
        Err(e) => Err(format!("cannot read {}: {e}", path.display())),
    }
}

pub fn load_registry_from(path: &Path) -> Registry {
    load_registry_checked(path).unwrap_or_default()
}

pub fn save_registry_to(path: &Path, reg: &Registry) -> Result<(), String> {
    check_registry_path_safe(path)?;
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .map_err(|e| format!("cannot create {}: {e}", parent.display()))?;
    }
    // Re-check after creating missing parent directories to guard against symlinks.
    check_registry_path_safe(path)?;
    let json = serde_json::to_string_pretty(reg)
        .map_err(|e| format!("cannot serialize packs.json: {e}"))?;
    crate::core::replace_file(path, json + "\n")
        .map_err(|e| format!("cannot save {}: {e}", path.display()))
}

// ---------------------------------------------------------------------------- path safety & validation

fn is_macos_system_root_symlink(prefix: &Path) -> bool {
    #[cfg(target_os = "macos")]
    {
        matches!(
            prefix.to_str(),
            Some("/var" | "/tmp" | "/etc")
        )
    }
    #[cfg(not(target_os = "macos"))]
    {
        let _ = prefix;
        false
    }
}

/// Walks every existing prefix of `path` and rejects any symbolic link (except macOS root `/var`,
/// `/tmp`, `/etc`) as well as any non-directory ancestor prefix before the final component.
/// Runs BEFORE `fs::canonicalize` so symlinks are refused instead of followed.
pub(crate) fn check_no_symlinks_on_existing_prefixes(path: &Path) -> Result<(), String> {
    let comps: Vec<Component<'_>> = path.components().collect();
    let last_idx = comps.len().saturating_sub(1);
    let mut prefix = PathBuf::new();
    for (i, comp) in comps.into_iter().enumerate() {
        if matches!(comp, Component::ParentDir) {
            return Err(format!("path {} contains parent traversal ('..')", path.display()));
        }
        prefix.push(comp);
        if matches!(comp, Component::Prefix(_) | Component::RootDir) {
            continue;
        }
        if is_macos_system_root_symlink(&prefix) {
            continue;
        }
        match fs::symlink_metadata(&prefix) {
            Ok(meta) if meta.file_type().is_symlink() => {
                return Err(format!(
                    "refusing to use symbolic link {} in path {}",
                    prefix.display(),
                    path.display()
                ));
            }
            Ok(meta) if i < last_idx && !meta.is_dir() => {
                return Err(format!(
                    "ancestor {} in path {} is not a directory",
                    prefix.display(),
                    path.display()
                ));
            }
            Ok(_) => {}
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => break,
            Err(e) => return Err(format!("cannot inspect {}: {e}", prefix.display())),
        }
    }
    Ok(())
}

fn check_registry_path_safe(path: &Path) -> Result<(), String> {
    if !chipdb::is_trusted_absolute_env_path(path) {
        return Err(format!(
            "pack registry path {} must be an absolute path without '..'",
            path.display()
        ));
    }
    check_no_symlinks_on_existing_prefixes(path)?;
    match fs::symlink_metadata(path) {
        Ok(meta) if meta.file_type().is_symlink() => Err(format!(
            "refusing to access pack registry through symbolic link {}",
            path.display()
        )),
        Ok(meta) if !meta.is_file() => {
            Err(format!("pack registry {} is not a regular file", path.display()))
        }
        Ok(_) => Ok(()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(e) => Err(format!("cannot inspect pack registry {}: {e}", path.display())),
    }
}

fn normalize_canonical(canonical: PathBuf) -> Result<PathBuf, String> {
    #[cfg(windows)]
    let canonical = {
        let s = canonical.to_string_lossy();
        if let Some(rest) = s.strip_prefix(r"\\?\") {
            let b = rest.as_bytes();
            if b.len() >= 2 && b[0].is_ascii_alphabetic() && b[1] == b':' {
                PathBuf::from(rest)
            } else if let Some(unc) = rest.strip_prefix(r"UNC\") {
                PathBuf::from(format!(r"\\{unc}"))
            } else {
                canonical
            }
        } else {
            canonical
        }
    };
    if !canonical.is_absolute() {
        return Err(format!("resolved path {} is not absolute", canonical.display()));
    }
    if canonical.components().any(|c| matches!(c, Component::ParentDir)) {
        return Err(format!("resolved path {} contains parent traversal", canonical.display()));
    }
    if canonical.parent().is_none() {
        return Err(format!(
            "refusing to link filesystem root {} as a tool pack",
            canonical.display()
        ));
    }
    Ok(canonical)
}

/// Validates that `dir` is an existing, safe, non-root, non-symlink directory without raw `..`
/// traversal, and returns its normalized canonical absolute path.
pub fn validate_safe_dir(dir: &Path) -> Result<PathBuf, String> {
    let raw = dir.to_string_lossy();
    if raw.trim().is_empty() {
        return Err("folder path is empty".into());
    }
    if raw.contains('\0') || raw.chars().any(|c| c.is_control()) {
        return Err("folder path contains invalid control characters".into());
    }
    #[cfg(windows)]
    if raw.starts_with(r"\\.\") {
        return Err("Windows device paths cannot be linked as tool packs".into());
    }
    // Reject raw '..' traversal BEFORE canonicalizing.
    if dir.components().any(|c| matches!(c, Component::ParentDir)) {
        return Err(format!(
            "folder path {} must not contain parent traversal ('..')",
            dir.display()
        ));
    }
    let abs = if dir.is_absolute() {
        dir.to_path_buf()
    } else {
        std::env::current_dir()
            .map_err(|e| format!("cannot determine current directory: {e}"))?
            .join(dir)
    };
    // Reject symlinks anywhere along the path BEFORE canonicalizing.
    check_no_symlinks_on_existing_prefixes(&abs)?;
    let meta = fs::symlink_metadata(&abs)
        .map_err(|e| format!("cannot access folder {}: {e}", abs.display()))?;
    if meta.file_type().is_symlink() {
        return Err(format!(
            "refusing to link symbolic link {} as a tool pack",
            abs.display()
        ));
    }
    if !meta.is_dir() {
        return Err(format!("{} is not a directory", abs.display()));
    }
    let canonical = fs::canonicalize(&abs)
        .map_err(|e| format!("cannot resolve canonical path for {}: {e}", abs.display()))?;
    normalize_canonical(canonical)
}

/// Resolves a possibly-nonexistent path (such as `packs_root` before first install) to a physical
/// path by canonicalizing its deepest existing ancestor and re-appending remaining components.
fn resolve_physical_path(path: &Path) -> Result<PathBuf, String> {
    if !path.is_absolute() || path.components().any(|c| matches!(c, Component::ParentDir)) {
        return Err(format!("path {} must be absolute without '..'", path.display()));
    }
    let mut existing = path.to_path_buf();
    let mut tail = Vec::new();
    while !existing.exists() {
        let Some(name) = existing.file_name().map(|n| n.to_os_string()) else {
            break;
        };
        tail.push(name);
        let Some(parent) = existing.parent() else {
            break;
        };
        existing = parent.to_path_buf();
    }
    let mut resolved = if existing.exists() {
        let c = fs::canonicalize(&existing)
            .map_err(|e| format!("cannot resolve {}: {e}", existing.display()))?;
        #[cfg(windows)]
        let c = {
            let s = c.to_string_lossy();
            if let Some(rest) = s.strip_prefix(r"\\?\") {
                let b = rest.as_bytes();
                if b.len() >= 2 && b[0].is_ascii_alphabetic() && b[1] == b':' {
                    PathBuf::from(rest)
                } else if let Some(unc) = rest.strip_prefix(r"UNC\") {
                    PathBuf::from(format!(r"\\{unc}"))
                } else {
                    c
                }
            } else {
                c
            }
        };
        c
    } else {
        existing
    };
    for part in tail.into_iter().rev() {
        resolved.push(part);
    }
    Ok(resolved)
}

fn comparable_path(p: &Path) -> PathBuf {
    #[cfg(windows)]
    {
        PathBuf::from(p.to_string_lossy().to_ascii_lowercase())
    }
    #[cfg(not(windows))]
    {
        p.to_path_buf()
    }
}

/// True when two physical paths are equal or either contains the other.
fn paths_overlap(a: &Path, b: &Path) -> bool {
    let a = comparable_path(a);
    let b = comparable_path(b);
    a == b || a.starts_with(&b) || b.starts_with(&a)
}

/// Validates a path string loaded from `packs.json` before trusting it.
fn validate_stored_link_path_against(raw: &str, managed_root: &Path) -> Result<PathBuf, String> {
    if raw.trim().is_empty() || raw.contains('\0') || raw.chars().any(|c| c.is_control()) {
        return Err("invalid stored pack path".into());
    }
    let p = Path::new(raw);
    if !p.is_absolute() || p.components().any(|c| matches!(c, Component::ParentDir)) {
        return Err("stored pack path must be an absolute canonical path".into());
    }
    let canon = validate_safe_dir(p)?;
    if let Ok(root_phys) = resolve_physical_path(managed_root) {
        if paths_overlap(&canon, &root_phys) {
            return Err("stored pack link overlaps managed packs directory".into());
        }
    }
    Ok(canon)
}

/// Checks that `path` is a real regular file (not a symbolic link).
fn is_real_file(path: &Path) -> bool {
    fs::symlink_metadata(path).is_ok_and(|m| m.is_file() && !m.file_type().is_symlink())
}

/// Checks that `path` is a real regular executable file (not a symbolic link; on Unix, also
/// requires at least one execute permission bit `mode & 0o111 != 0`).
pub(crate) fn is_real_executable(path: &Path) -> bool {
    let Ok(meta) = fs::symlink_metadata(path) else {
        return false;
    };
    if !meta.is_file() || meta.file_type().is_symlink() {
        return false;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if meta.permissions().mode() & 0o111 == 0 {
            return false;
        }
    }
    true
}

/// Checks that `path` resolves to an executable regular file (following OS symlinks such as
/// `/usr/bin/clang` or Homebrew shims; on Unix, requires `mode & 0o111 != 0`).
pub(crate) fn is_executable_following_links(path: &Path) -> bool {
    let Ok(meta) = fs::metadata(path) else {
        return false;
    };
    if !meta.is_file() {
        return false;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if meta.permissions().mode() & 0o111 == 0 {
            return false;
        }
    }
    true
}

/// Checks that `path` is a real directory (not a symbolic link).
fn is_real_dir(path: &Path) -> bool {
    fs::symlink_metadata(path).is_ok_and(|m| m.is_dir() && !m.file_type().is_symlink())
}

/// Validates a directory path from an environment variable or pointer file:
/// must be an absolute path without `..` or control chars, with no symbolic links on any existing
/// prefix, and must refer to an existing real (non-symlink) directory.
pub(crate) fn trusted_env_dir_path(p: &Path) -> Option<PathBuf> {
    if !chipdb::is_trusted_absolute_env_path(p) {
        return None;
    }
    if check_no_symlinks_on_existing_prefixes(p).is_err() {
        return None;
    }
    is_real_dir(p).then(|| p.to_path_buf())
}

/// Same as [`trusted_env_dir_path`], accepting an optional `OsString` environment variable value.
pub(crate) fn trusted_env_dir_os(val: Option<OsString>) -> Option<PathBuf> {
    let v = val.filter(|s| !s.is_empty())?;
    trusted_env_dir_path(&PathBuf::from(v))
}

/// Checks that every directory segment of `rel` beneath `root` is a real non-symlink directory.
fn is_real_dir_chain(root: &Path, rel: &str) -> bool {
    let mut cur = root.to_path_buf();
    for seg in rel.split('/').filter(|s| !s.is_empty()) {
        cur.push(seg);
        if !is_real_dir(&cur) {
            return false;
        }
    }
    true
}

/// Checks that a relative file `rel` beneath `root` has non-symlink parent dirs and is a non-symlink file.
fn is_real_rel_file(root: &Path, rel: &str) -> bool {
    let parts: Vec<&str> = rel.split('/').filter(|s| !s.is_empty()).collect();
    let Some((file, dirs)) = parts.split_last() else {
        return false;
    };
    let mut cur = root.to_path_buf();
    for d in dirs {
        cur.push(d);
        if !is_real_dir(&cur) {
            return false;
        }
    }
    cur.push(file);
    is_real_file(&cur)
}

/// Looks for a real (non-symlink, executable) binary strictly inside `dir/bin/`.
pub fn find_bin_exe_in_dir(dir: &Path, name: &str) -> Option<PathBuf> {
    if !is_real_dir(dir) {
        return None;
    }
    let bin = dir.join("bin");
    if !is_real_dir(&bin) {
        return None;
    }
    let cand = bin.join(format!("{name}{EXE_SUFFIX}"));
    is_real_executable(&cand).then_some(cand)
}

/// Looks for a real (non-symlink, executable) binary inside `dir/bin/` first, then directly in `dir/`.
pub fn find_tool_in_dir(dir: &Path, name: &str) -> Option<PathBuf> {
    if !is_real_dir(dir) {
        return None;
    }
    if let Some(in_bin) = find_bin_exe_in_dir(dir, name) {
        return Some(in_bin);
    }
    let direct = dir.join(format!("{name}{EXE_SUFFIX}"));
    is_real_executable(&direct).then_some(direct)
}

/// Candidate non-symlink binary subdirectories for a RISC-V toolchain root (handles LLVM, GCC, and xPack layouts).
pub fn riscv_bin_dirs(root: &Path) -> Vec<PathBuf> {
    if !is_real_dir(root) {
        return Vec::new();
    }
    let mut out = Vec::new();
    if is_real_dir_chain(root, "bin") {
        out.push(root.join("bin"));
    }
    if is_real_dir_chain(root, ".content/bin") {
        out.push(root.join(".content").join("bin"));
    }
    out.push(root.to_path_buf());
    out
}

fn find_clang_and_lld_in(dirs: &[PathBuf], reject_symlinks: bool) -> Option<(String, String)> {
    let check_file = |p: &Path| {
        if reject_symlinks {
            is_real_executable(p)
        } else {
            is_executable_following_links(p)
        }
    };
    let mut clang_names: Vec<String> = vec!["clang".into()];
    clang_names.extend((12..=40).rev().map(|n| format!("clang-{n}")));
    for cname in &clang_names {
        let suffix = cname.strip_prefix("clang").unwrap_or("");
        for dir in dirs {
            if check_file(&dir.join(format!("{cname}{EXE_SUFFIX}"))) {
                for lld_name in [format!("ld.lld{suffix}"), "ld.lld".to_string()] {
                    if dirs
                        .iter()
                        .any(|d| check_file(&d.join(format!("{lld_name}{EXE_SUFFIX}"))))
                    {
                        return Some((cname.clone(), lld_name));
                    }
                }
            }
        }
    }
    None
}

fn dir_has_real_chipdb(dir: &Path, prefix: &str) -> bool {
    let Ok(rd) = fs::read_dir(dir) else {
        return false;
    };
    rd.flatten().any(|e| {
        let name = e.file_name();
        let name = name.to_string_lossy();
        name.starts_with(prefix) && name.ends_with(".bin") && is_real_file(&e.path())
    })
}

/// Checks that a Project X-Ray family directory (e.g. `prjxray-db/artix7`) contains at least one
/// non-empty real part/die subdirectory with `part.yaml` or `tilegrid.json`.
fn dir_has_real_prjxray_data(fam_dir: &Path) -> bool {
    let Ok(rd) = fs::read_dir(fam_dir) else {
        return false;
    };
    rd.flatten().any(|e| {
        let p = e.path();
        is_real_dir(&p)
            && (is_real_file(&p.join("part.yaml")) || is_real_file(&p.join("tilegrid.json")))
    })
}

/// Validates that `dir` matches the EXACT runtime layout and required files for `pack` (and that
/// none of the validated directory/executable entries is a symlink).
pub fn validate_pack_dir(pack: ToolPack, dir: &Path) -> Result<Vec<String>, String> {
    if !is_real_dir(dir) {
        return Err(format!("{} is not a real directory", dir.display()));
    }
    match pack {
        ToolPack::OpenXc7 => {
            let mut missing = Vec::new();
            if find_bin_exe_in_dir(dir, "nextpnr-xilinx").is_none() {
                missing.push("bin/nextpnr-xilinx");
            }
            if find_bin_exe_in_dir(dir, "xc7frames2bit").is_none() {
                missing.push("bin/xc7frames2bit");
            }
            if find_bin_exe_in_dir(dir, "bitread").is_none() {
                missing.push("bin/bitread");
            }
            if !is_real_rel_file(dir, "libexec/fasm2frames") {
                missing.push("libexec/fasm2frames");
            }
            let has_db = is_real_dir_chain(dir, "share/nextpnr/external/prjxray-db")
                && ["artix7", "spartan7", "kintex7", "zynq7"].iter().any(|fam| {
                    let fam_dir = dir.join("share/nextpnr/external/prjxray-db").join(fam);
                    is_real_dir(&fam_dir) && dir_has_real_prjxray_data(&fam_dir)
                });
            if !has_db {
                missing.push(
                    "share/nextpnr/external/prjxray-db/{artix7,spartan7,kintex7,zynq7}/<part>/{part.yaml,tilegrid.json}",
                );
            }
            let has_chipdb = is_real_dir_chain(dir, "share/nextpnr/himbaechel/xilinx")
                && dir_has_real_chipdb(&dir.join("share/nextpnr/himbaechel/xilinx"), "chipdb-xc7");
            if !has_chipdb {
                missing.push("share/nextpnr/himbaechel/xilinx/chipdb-xc7*.bin");
            }
            if !missing.is_empty() {
                return Err(format!(
                    "{} is not a valid OpenXC7 folder (missing: {}). Expected {}.",
                    dir.display(),
                    missing.join(", "),
                    pack.expected_summary()
                ));
            }
            Ok(vec![
                "nextpnr-xilinx".into(),
                "xc7frames2bit".into(),
                "bitread".into(),
                "fasm2frames".into(),
                "prjxray-db".into(),
                "xc7 chipdb".into(),
            ])
        }
        ToolPack::Gowin => {
            let mut missing = Vec::new();
            if find_bin_exe_in_dir(dir, "nextpnr-himbaechel").is_none() {
                missing.push("bin/nextpnr-himbaechel");
            }
            if find_bin_exe_in_dir(dir, "gowin_pack").is_none() {
                missing.push("bin/gowin_pack");
            }
            let has_chipdb = is_real_dir_chain(dir, "share/nextpnr/himbaechel/gowin")
                && dir_has_real_chipdb(&dir.join("share/nextpnr/himbaechel/gowin"), "chipdb-");
            if !has_chipdb {
                missing.push("share/nextpnr/himbaechel/gowin/chipdb-*.bin");
            }
            if !missing.is_empty() {
                return Err(format!(
                    "{} is not a valid Gowin folder (missing: {}). Expected {}.",
                    dir.display(),
                    missing.join(", "),
                    pack.expected_summary()
                ));
            }
            Ok(vec![
                "nextpnr-himbaechel".into(),
                "gowin_pack".into(),
                "gowin chipdb".into(),
            ])
        }
        ToolPack::CycloneV => {
            if find_tool_in_dir(dir, "nextpnr-mistral").is_none() {
                return Err(format!(
                    "{} is not a valid Cyclone V folder (missing nextpnr-mistral). Expected {}.",
                    dir.display(),
                    pack.expected_summary()
                ));
            }
            Ok(vec!["nextpnr-mistral".into()])
        }
        ToolPack::GateMate => {
            let mut missing = Vec::new();
            if find_bin_exe_in_dir(dir, "nextpnr-himbaechel").is_none() {
                missing.push("bin/nextpnr-himbaechel");
            }
            if find_bin_exe_in_dir(dir, "gmpack").is_none() {
                missing.push("bin/gmpack");
            }
            let has_chipdb = is_real_dir_chain(dir, "share/nextpnr/himbaechel/gatemate")
                && ["chipdb-CCGM1A1.bin", "chipdb-CCGM1A2.bin"].iter().any(|f| {
                    is_real_file(&dir.join("share/nextpnr/himbaechel/gatemate").join(f))
                });
            if !has_chipdb {
                missing.push("share/nextpnr/himbaechel/gatemate/chipdb-CCGM1A{1,2}.bin");
            }
            if !missing.is_empty() {
                return Err(format!(
                    "{} is not a valid GateMate folder (missing: {}). Expected {}.",
                    dir.display(),
                    missing.join(", "),
                    pack.expected_summary()
                ));
            }
            Ok(vec![
                "nextpnr-himbaechel".into(),
                "gmpack".into(),
                "gatemate chipdb".into(),
            ])
        }
        ToolPack::Simulators => {
            let mut found = Vec::new();
            let has_iv = find_tool_in_dir(dir, "iverilog").is_some();
            let has_vvp = find_tool_in_dir(dir, "vvp").is_some();
            if has_iv && has_vvp {
                found.push("iverilog".into());
                found.push("vvp".into());
            }
            if find_tool_in_dir(dir, "ghdl").is_some() {
                found.push("ghdl".into());
            }
            if found.is_empty() {
                return Err(format!(
                    "{} does not contain usable HDL simulators (expected {}).",
                    dir.display(),
                    pack.expected_summary()
                ));
            }
            Ok(found)
        }
        ToolPack::Programmer => {
            let mut found = Vec::new();
            for tool in ["openFPGALoader", "iceprog", "ecpprog"] {
                if find_tool_in_dir(dir, tool).is_some() {
                    found.push(tool.into());
                }
            }
            if found.is_empty() {
                return Err(format!(
                    "{} does not contain a supported programmer (expected {}).",
                    dir.display(),
                    pack.expected_summary()
                ));
            }
            Ok(found)
        }
        ToolPack::Riscv => {
            let dirs = riscv_bin_dirs(dir);
            let mut found = Vec::new();
            if let Some((c, l)) = find_clang_and_lld_in(&dirs, true) {
                found.push(c);
                found.push(l);
            }
            for gcc in ["riscv-none-elf-gcc", "riscv64-unknown-elf-gcc"] {
                if dirs
                    .iter()
                    .any(|d| is_real_executable(&d.join(format!("{gcc}{EXE_SUFFIX}"))))
                {
                    found.push(gcc.into());
                }
            }
            if found.is_empty() {
                return Err(format!(
                    "{} does not contain a RISC-V C compiler (expected {}).",
                    dir.display(),
                    pack.expected_summary()
                ));
            }
            Ok(found)
        }
    }
}

// ---------------------------------------------------------------------------- ownership, link / unlink / remove

/// Verifies that `dest` is a real non-symlink directory carrying LogicRook's managed ownership
/// marker for `pack` (never a symlink or unowned user folder).
fn is_managed_install_dir(dest: &Path, pack: ToolPack) -> bool {
    if !is_real_dir(dest) {
        return false;
    }
    let marker = dest.join(INSTALLED_MARKER);
    if !is_real_file(&marker) {
        return false;
    }
    let Ok(txt) = fs::read_to_string(&marker) else {
        return false;
    };
    let Ok(v) = serde_json::from_str::<serde_json::Value>(&txt) else {
        return false;
    };
    v.get("id").and_then(|x| x.as_str()) == Some(pack.id())
        && v.get("managed").and_then(|x| x.as_bool()) == Some(true)
}

/// Validates `dir` and links it as the local folder for `pack` in `packs.json`.
pub fn link(pack: ToolPack, dir: &Path) -> Result<PathBuf, String> {
    let root = trusted_packs_root()?;
    let reg = trusted_registry_path()?;
    link_in(pack, dir, &root, &reg)
}

pub fn link_in(
    pack: ToolPack,
    dir: &Path,
    managed_root: &Path,
    reg_path: &Path,
) -> Result<PathBuf, String> {
    let canonical = validate_safe_dir(dir)?;
    let managed_phys = resolve_physical_path(managed_root)?;
    if paths_overlap(&canonical, &managed_phys) {
        return Err(format!(
            "refusing to link {}: linked folders cannot equal, contain, or lie inside the managed packs folder {}",
            canonical.display(),
            managed_phys.display()
        ));
    }
    validate_pack_dir(pack, &canonical)?;
    let mut reg = load_registry_checked(reg_path)?;
    reg.links
        .insert(pack.id().to_string(), canonical.to_string_lossy().into_owned());
    save_registry_to(reg_path, &reg)?;
    Ok(canonical)
}

/// Removes a linked folder entry from `packs.json` without touching the user's files on disk.
/// Returns `Ok(true)` if a link existed and was removed, `Ok(false)` if none was linked.
pub fn unlink(pack: ToolPack) -> Result<bool, String> {
    let reg = trusted_registry_path()?;
    unlink_in(pack, &reg)
}

pub fn unlink_in(pack: ToolPack, reg_path: &Path) -> Result<bool, String> {
    let mut reg = load_registry_checked(reg_path)?;
    let existed = reg.links.remove(pack.id()).is_some();
    if existed {
        save_registry_to(reg_path, &reg)?;
    }
    Ok(existed)
}

/// Exclusive per-pack lockfile serializing concurrent install/remove mutations in `root`.
struct PackLock {
    path: PathBuf,
    file: Option<fs::File>,
}

impl PackLock {
    fn acquire(root: &Path, pack_id: &str) -> Result<Self, String> {
        check_no_symlinks_on_existing_prefixes(root)?;
        let lock_path = root.join(format!(".{pack_id}.lock"));
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(15);
        loop {
            match fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&lock_path)
            {
                Ok(mut file) => {
                    use std::io::Write;
                    let _ = writeln!(file, "pid={}", std::process::id());
                    return Ok(Self {
                        path: lock_path,
                        file: Some(file),
                    });
                }
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
                    if let Ok(meta) = fs::symlink_metadata(&lock_path) {
                        if meta.file_type().is_symlink() {
                            return Err(format!(
                                "refusing to use symbolic link lockfile {}",
                                lock_path.display()
                            ));
                        }
                    }
                    if std::time::Instant::now() >= deadline {
                        return Err(format!(
                            "timed out waiting for pack lock {} (another pack operation may be in progress)",
                            lock_path.display()
                        ));
                    }
                    std::thread::sleep(std::time::Duration::from_millis(15));
                }
                Err(e) => {
                    return Err(format!(
                        "cannot acquire pack lock {}: {e}",
                        lock_path.display()
                    ));
                }
            }
        }
    }
}

impl Drop for PackLock {
    fn drop(&mut self) {
        // Close handle before removing the file so Windows permits deletion.
        self.file.take();
        let _ = fs::remove_file(&self.path);
    }
}

/// Deletes a managed pack installation under `<packs_root>/<id>` ONLY if it carries a valid
/// LogicRook managed ownership marker. Never deletes unowned or linked folders.
pub fn remove(pack: ToolPack) -> Result<bool, String> {
    let root = trusted_packs_root()?;
    remove_in(pack, &root)
}

pub fn remove_in(pack: ToolPack, root: &Path) -> Result<bool, String> {
    check_no_symlinks_on_existing_prefixes(root)?;
    let dest = root.join(pack.id());
    if fs::symlink_metadata(&dest).is_err() {
        return Ok(false);
    }
    let _lock = PackLock::acquire(root, pack.id())?;
    if fs::symlink_metadata(&dest).is_err() {
        return Ok(false);
    }
    if !is_managed_install_dir(&dest, pack) {
        return Err(format!(
            "refusing to remove {}: it is not a managed LogicRook {} pack installation (missing ownership marker)",
            dest.display(),
            pack.id()
        ));
    }
    chipdb::delete(&dest).map_err(|e| format!("cannot remove {}: {e}", dest.display()))?;
    Ok(true)
}

// ---------------------------------------------------------------------------- archive install

/// Installs a local `.tar.gz` (or `.tar`) archive as a managed pack for `pack`.
pub fn install_archive(pack: ToolPack, archive: &Path) -> Result<PathBuf, String> {
    let root = trusted_packs_root()?;
    let reg = trusted_registry_path()?;
    install_archive_verified_in(pack, archive, None, &root, &reg)
}

pub fn install_archive_in(
    pack: ToolPack,
    archive: &Path,
    root: &Path,
    reg_path: &Path,
) -> Result<PathBuf, String> {
    install_archive_verified_in(pack, archive, None, root, reg_path)
}

pub fn install_archive_verified_in(
    pack: ToolPack,
    archive: &Path,
    expected_sha256: Option<&str>,
    root: &Path,
    reg_path: &Path,
) -> Result<PathBuf, String> {
    if !archive.is_file() {
        return Err(format!("{} was not found", archive.display()));
    }
    check_no_symlinks_on_existing_prefixes(root)?;
    check_registry_path_safe(reg_path)?;
    if let Some(expected) = expected_sha256 {
        let want = expected.trim().to_ascii_lowercase();
        let got = chipdb::sha256_file(archive)
            .map_err(|e| format!("cannot hash {}: {e}", archive.display()))?;
        if got != want {
            return Err(format!(
                "{} is damaged (SHA-256 mismatch: expected {want}, got {got})",
                archive.display()
            ));
        }
    }
    fs::create_dir_all(root).map_err(|e| format!("cannot create {}: {e}", root.display()))?;
    check_no_symlinks_on_existing_prefixes(root)?;
    let _lock = PackLock::acquire(root, pack.id())?;
    chipdb::remove_leftovers(root);
    let stage = chipdb::create_staging_dir(root, "unpack")
        .map_err(|e| format!("cannot create staging directory in {}: {e}", root.display()))?;
    let extract_dir = stage.join("content");
    let res = fs::create_dir(&extract_dir)
        .map_err(|e| format!("cannot create {}: {e}", extract_dir.display()))
        .and_then(|()| install_unpacked(pack, archive, &extract_dir, root, reg_path));
    let _ = fs::remove_dir_all(&stage);
    res
}

fn read_pack_meta_id(dir: &Path) -> Option<String> {
    let p = dir.join(PACK_META_FILE);
    if !is_real_file(&p) {
        return None;
    }
    let txt = fs::read_to_string(&p).ok()?;
    let v: serde_json::Value = serde_json::from_str(&txt).ok()?;
    v.get("id")
        .or_else(|| v.get("pack"))
        .and_then(|x| x.as_str())
        .map(|s| s.to_string())
}

/// Recursively rejects any entry named `.fpgaflow-pack.json` at ANY depth inside an unpacked archive.
fn reject_reserved_marker_anywhere(dir: &Path) -> Result<(), String> {
    let rd = fs::read_dir(dir).map_err(|e| format!("cannot inspect {}: {e}", dir.display()))?;
    for entry in rd {
        let entry = entry.map_err(|e| format!("cannot read {}: {e}", dir.display()))?;
        if entry.file_name() == INSTALLED_MARKER {
            return Err(format!(
                "archive must not contain reserved ownership marker {INSTALLED_MARKER}"
            ));
        }
        let path = entry.path();
        let meta = fs::symlink_metadata(&path)
            .map_err(|e| format!("cannot inspect {}: {e}", path.display()))?;
        if meta.file_type().is_symlink() {
            return Err(format!(
                "archive must not contain symbolic link {}",
                path.display()
            ));
        }
        if meta.is_dir() {
            reject_reserved_marker_anywhere(&path)?;
        }
    }
    Ok(())
}

fn check_pack_meta_match(pack: ToolPack, dir: &Path) -> Result<(), String> {
    if fs::symlink_metadata(dir.join(INSTALLED_MARKER)).is_ok() {
        return Err(format!(
            "archive must not contain reserved ownership marker {INSTALLED_MARKER}"
        ));
    }
    if let Some(meta_id) = read_pack_meta_id(dir) {
        if ToolPack::parse(&meta_id) != Some(pack) {
            return Err(format!(
                "this archive declares pack '{meta_id}', not {} ({})",
                pack.label(),
                pack.id()
            ));
        }
    }
    Ok(())
}

/// Attempts to restore `backup_dest` back to `dest` during rollback.
/// On success, removes `backup_stage` and returns `None`.
/// On failure, strips any staging marker and promotes `backup_stage` to a `.recovery-*` directory
/// so 24-hour leftover cleanup can never delete the user's recoverable installation, returning a
/// diagnostic with both the restoration error and the preserved path.
fn rollback_managed_backup(
    dest: &Path,
    backup_stage: Option<&Path>,
    backup_dest: Option<&Path>,
) -> Option<String> {
    if let Some(bdest) = backup_dest {
        match fs::rename(bdest, dest) {
            Ok(()) => {
                if let Some(bstage) = backup_stage {
                    let _ = fs::remove_dir_all(bstage);
                }
                None
            }
            Err(restore_err) => {
                let mut preserved = bdest.to_path_buf();
                if let Some(bstage) = backup_stage {
                    let _ = fs::remove_file(bstage.join(chipdb::STAGING_MARKER));
                    if let (Some(parent), Some(child_name)) = (bstage.parent(), bdest.file_name()) {
                        let recovery = chipdb::unique_tmp(parent, "recovery");
                        if fs::rename(bstage, &recovery).is_ok() {
                            preserved = recovery.join(child_name);
                        }
                    }
                }
                Some(format!(
                    "rollback failed ({restore_err}); previous installation preserved at {}",
                    preserved.display()
                ))
            }
        }
    } else {
        if let Some(bstage) = backup_stage {
            let _ = fs::remove_dir_all(bstage);
        }
        None
    }
}

/// Atomically swaps a fully staged, marker-stamped `candidate_root` into `dest`, runs `after_swap`
/// (typically clearing any prior link in `packs.json`), and rolls back cleanly on any failure
/// without ever deleting an unowned destination or discarding an unrestorable backup.
fn swap_managed_dir(
    pack: ToolPack,
    candidate_root: &Path,
    root: &Path,
    dest: &Path,
    after_swap: impl FnOnce() -> Result<(), String>,
) -> Result<(), String> {
    let mut backup_stage: Option<PathBuf> = None;
    let mut backup_dest: Option<PathBuf> = None;
    if fs::symlink_metadata(dest).is_ok() {
        if !is_managed_install_dir(dest, pack) {
            return Err(format!(
                "refusing to overwrite {}: existing path is not a managed LogicRook {} pack installation",
                dest.display(),
                pack.id()
            ));
        }
        let bstage = chipdb::create_staging_dir(root, "backup")
            .map_err(|e| format!("cannot create backup staging directory in {}: {e}", root.display()))?;
        let bdest = bstage.join(pack.id());
        if let Err(e) = fs::rename(dest, &bdest) {
            let _ = fs::remove_dir_all(&bstage);
            return Err(format!("cannot replace existing installation {}: {e}", dest.display()));
        }
        backup_stage = Some(bstage);
        backup_dest = Some(bdest);
    }

    // Atomic same-filesystem directory replacement (never merges into or deletes unowned targets).
    if let Err(e) = fs::rename(candidate_root, dest) {
        let rollback_note = rollback_managed_backup(
            dest,
            backup_stage.as_deref(),
            backup_dest.as_deref(),
        );
        return Err(match rollback_note {
            Some(note) => format!("cannot install {} pack: {e}; {note}", pack.label()),
            None => format!("cannot install {} pack: {e}", pack.label()),
        });
    }

    // Finalize (e.g. clear any prior linked path in packs.json), rolling back cleanly on error.
    if let Err(e) = after_swap() {
        let delete_note = if is_managed_install_dir(dest, pack) {
            chipdb::delete(dest)
                .err()
                .map(|de| format!("cleanup of newly installed directory failed ({de})"))
        } else {
            None
        };
        let rollback_note = rollback_managed_backup(
            dest,
            backup_stage.as_deref(),
            backup_dest.as_deref(),
        );
        let mut msg = format!("cannot finalize {} pack installation: {e}", pack.id());
        if let Some(dn) = delete_note {
            msg.push_str(&format!("; {dn}"));
        }
        if let Some(rn) = rollback_note {
            msg.push_str(&format!("; {rn}"));
        }
        return Err(msg);
    }

    if let Some(bstage) = &backup_stage {
        let _ = fs::remove_dir_all(bstage);
    }
    Ok(())
}

fn install_unpacked(
    pack: ToolPack,
    archive: &Path,
    tmp: &Path,
    root: &Path,
    reg_path: &Path,
) -> Result<PathBuf, String> {
    chipdb::extract_tar_gz(archive, tmp, chipdb::MAX_UNPACKED_BYTES)
        .map_err(|e| format!("{} could not be unpacked: {e}", archive.display()))?;

    // Reject reserved ownership marker anywhere in the unpacked archive tree.
    reject_reserved_marker_anywhere(tmp)?;

    // Determine pack content root: either archive root or its sole top-level folder.
    let single_subdir = || -> Option<PathBuf> {
        let dirs: Vec<PathBuf> = fs::read_dir(tmp)
            .ok()?
            .flatten()
            .map(|e| e.path())
            .filter(|p| is_real_dir(p))
            .collect();
        (dirs.len() == 1).then(|| dirs[0].clone())
    };

    check_pack_meta_match(pack, tmp)?;
    let candidate_root = if validate_pack_dir(pack, tmp).is_ok() {
        tmp.to_path_buf()
    } else if let Some(sub) = single_subdir() {
        check_pack_meta_match(pack, &sub)?;
        validate_pack_dir(pack, &sub)?;
        sub
    } else {
        validate_pack_dir(pack, tmp)?;
        tmp.to_path_buf()
    };
    check_pack_meta_match(pack, &candidate_root)?;

    // Validate the registry before mutating destination directories so corrupt/unreadable registries
    // fail before touching any installed pack.
    let _ = load_registry_checked(reg_path)?;

    // Stamp LogicRook's managed ownership marker into the staged tree BEFORE the atomic swap.
    let marker = serde_json::json!({
        "id": pack.id(),
        "managed": true,
        "version": DB_VERSION,
    });
    crate::core::replace_file(
        &candidate_root.join(INSTALLED_MARKER),
        format!("{marker}\n"),
    )
    .map_err(|e| format!("cannot write managed pack ownership marker: {e}"))?;

    let dest = root.join(pack.id());
    swap_managed_dir(pack, &candidate_root, root, &dest, || {
        unlink_in(pack, reg_path)
            .map(|_| ())
            .map_err(|e| format!("cannot clear previous link in {}: {e}", reg_path.display()))
    })?;
    Ok(dest)
}

// ---------------------------------------------------------------------------- unified manifest & download

/// Optional tool pack entry in `fpgaflow-db.json`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ToolPackInfo {
    pub pack: ToolPack,
    pub file: Option<String>,
    pub url: Option<String>,
    pub size: u64,
    pub sha256: String,
    pub platform: Option<String>,
}

impl ToolPackInfo {
    /// Resolves the download URL against `base`, enforcing protocol safety (`https://`, `file://`,
    /// or loopback `http://`).
    pub fn resolve_url(&self, base: &str) -> Result<String, String> {
        let url = if let Some(u) = &self.url {
            u.clone()
        } else if let Some(f) = &self.file {
            if !chipdb::safe_filename(f) {
                return Err(format!("unsafe pack filename '{f}'"));
            }
            format!("{}/{f}", base.trim_end_matches('/'))
        } else {
            return Err(format!("manifest entry for {} has no file or url", self.pack.id()));
        };
        chipdb::protocol(&url)?;
        Ok(url)
    }

    pub fn display_name(&self) -> String {
        if let Some(f) = &self.file {
            return f.clone();
        }
        if let Some(u) = &self.url {
            if let Some(last) = u.rsplit('/').next().filter(|s| !s.is_empty()) {
                return last.to_string();
            }
        }
        format!("{}.tar.gz", self.pack.id())
    }
}

/// Unified parsed `fpgaflow-db.json` index (100% backward-compatible with Lattice-only manifests).
#[derive(Clone, Debug, Default, PartialEq)]
pub struct CatalogIndex {
    pub databases: Vec<PackInfo>,
    pub tool_packs: Vec<ToolPackInfo>,
}

impl CatalogIndex {
    pub fn database(&self, fam: Family) -> Option<&PackInfo> {
        self.databases.iter().find(|p| p.family == fam)
    }

    pub fn tool_pack(&self, pack: ToolPack) -> Option<&ToolPackInfo> {
        self.tool_packs.iter().find(|p| p.pack == pack)
    }
}

fn platform_matches(
    os_field: Option<&str>,
    arch_field: Option<&str>,
    platform_field: Option<&str>,
) -> bool {
    let cur_os = std::env::consts::OS;
    let cur_arch = std::env::consts::ARCH;
    let arch_eq = |a: &str| {
        let al = a.to_ascii_lowercase();
        al == "any"
            || al == cur_arch
            || (cur_arch == "x86_64" && matches!(al.as_str(), "x64" | "amd64"))
            || (cur_arch == "aarch64" && al == "arm64")
    };
    let os_eq = |o: &str| {
        let ol = o.to_ascii_lowercase();
        ol == "any" || ol == cur_os || (cur_os == "macos" && ol == "darwin")
    };
    if let Some(o) = os_field {
        if !os_eq(o) {
            return false;
        }
    }
    if let Some(a) = arch_field {
        if !arch_eq(a) {
            return false;
        }
    }
    if let Some(plat) = platform_field {
        let pl = plat.trim().to_ascii_lowercase();
        if pl == "any" || pl.is_empty() {
            return true;
        }
        if let Some((o, a)) = pl.split_once('-') {
            if !os_eq(o) || !arch_eq(a) {
                return false;
            }
        } else if !os_eq(&pl) {
            return false;
        }
    }
    true
}

fn parse_tool_pack_entry(p: &serde_json::Value) -> Option<ToolPackInfo> {
    let id_str = p
        .get("id")
        .or_else(|| p.get("pack"))
        .or_else(|| p.get("family"))
        .and_then(|x| x.as_str())?;
    let pack = ToolPack::parse(id_str)?;
    let os_field = p.get("os").and_then(|x| x.as_str());
    let arch_field = p.get("arch").and_then(|x| x.as_str());
    let platform_field = p.get("platform").and_then(|x| x.as_str());
    if !platform_matches(os_field, arch_field, platform_field) {
        return None;
    }
    let sha = p.get("sha256").and_then(|x| x.as_str())?.trim();
    if sha.is_empty() || !sha.bytes().all(|b| b.is_ascii_hexdigit()) {
        return None;
    }
    let file = match p.get("file") {
        None | Some(serde_json::Value::Null) => None,
        Some(v) => {
            let f = v.as_str()?;
            if !chipdb::safe_filename(f) {
                return None;
            }
            Some(f.to_string())
        }
    };
    let url = match p.get("url") {
        None | Some(serde_json::Value::Null) => None,
        Some(v) => {
            let u = v.as_str()?;
            if chipdb::protocol(u).is_err() {
                return None;
            }
            Some(u.to_string())
        }
    };
    if file.is_none() && url.is_none() {
        return None;
    }
    Some(ToolPackInfo {
        pack,
        file,
        url,
        size: p.get("size").and_then(|x| x.as_u64()).unwrap_or(0),
        sha256: sha.to_ascii_lowercase(),
        platform: platform_field.map(str::to_string),
    })
}

/// Parses `fpgaflow-db.json`, returning both Lattice chip database entries and optional tool pack
/// entries. Backward-compatible with legacy manifests (both with and without `packs` / `tool_packs`).
pub fn parse_catalog_index(text: &str) -> Result<CatalogIndex, String> {
    let v: serde_json::Value =
        serde_json::from_str(text).map_err(|e| format!("the pack list is not valid: {e}"))?;
    let ver = v.get("version").and_then(|x| x.as_str()).unwrap_or("");
    if ver != DB_VERSION {
        return Err(format!("the pack list is for version {ver}, not {DB_VERSION}"));
    }
    let mut index = CatalogIndex::default();

    if let Some(packs_val) = v.get("packs") {
        let packs = packs_val
            .as_array()
            .ok_or("the pack list 'packs' field is not an array")?;
        for p in packs {
            if let Some(fam) = p.get("family").and_then(|x| x.as_str()).and_then(Family::parse) {
                let (Some(file), Some(sha)) = (
                    p.get("file").and_then(|x| x.as_str()),
                    p.get("sha256").and_then(|x| x.as_str()),
                ) else {
                    continue;
                };
                if !chipdb::safe_filename(file) {
                    continue;
                }
                index.databases.push(PackInfo {
                    family: fam,
                    file: file.to_string(),
                    size: p.get("size").and_then(|x| x.as_u64()).unwrap_or(0),
                    sha256: sha.to_ascii_lowercase(),
                });
            } else if let Some(tp) = parse_tool_pack_entry(p) {
                index.tool_packs.push(tp);
            }
        }
    }

    if let Some(tp_val) = v.get("tool_packs") {
        let list = tp_val
            .as_array()
            .ok_or("the pack list 'tool_packs' field is not an array")?;
        for p in list {
            if let Some(tp) = parse_tool_pack_entry(p) {
                if !index.tool_packs.iter().any(|existing| existing.pack == tp.pack) {
                    index.tool_packs.push(tp);
                }
            }
        }
    }

    Ok(index)
}

/// Fetches the unified release catalog (`fpgaflow-db.json`) from `base`.
pub fn fetch_catalog_index(base: &str) -> Result<CatalogIndex, String> {
    let out = chipdb::curl(base)?
        .arg("--")
        .arg(format!("{}/{INDEX_FILE}", base.trim_end_matches('/')))
        .output()
        .map_err(chipdb::curl_missing)?;
    if !out.status.success() {
        return Err(format!(
            "could not get the pack list from {base}: {}",
            chipdb::short_err(&String::from_utf8_lossy(&out.stderr), out.status)
        ));
    }
    parse_catalog_index(&String::from_utf8_lossy(&out.stdout))
}

/// Downloads, SHA-256-verifies, and installs an optional tool pack from `FPGAFLOW_DB_URL`.
pub fn install_download(
    pack: ToolPack,
    cancel: &AtomicBool,
    progress: &mut dyn FnMut(Phase),
) -> Result<PathBuf, String> {
    let base = chipdb::download_base().ok_or(
        "this build has no download address for packs; use Install from file or Locate folder",
    )?;
    let root = trusted_packs_root()?;
    let reg = trusted_registry_path()?;
    install_download_from(pack, &base, &root, &reg, cancel, progress)
}

pub fn install_download_from(
    pack: ToolPack,
    base: &str,
    root: &Path,
    reg_path: &Path,
    cancel: &AtomicBool,
    progress: &mut dyn FnMut(Phase),
) -> Result<PathBuf, String> {
    check_no_symlinks_on_existing_prefixes(root)?;
    check_registry_path_safe(reg_path)?;
    let index = fetch_catalog_index(base)?;
    let info = index.tool_pack(pack).ok_or_else(|| {
        format!(
            "the release manifest has no {} ({}) pack for this platform; use --file or link a local folder",
            pack.label(),
            pack.id()
        )
    })?;
    let url = info.resolve_url(base)?;
    fs::create_dir_all(root).map_err(|e| format!("cannot create {}: {e}", root.display()))?;
    check_no_symlinks_on_existing_prefixes(root)?;
    chipdb::remove_leftovers(root);
    let dl_stage = chipdb::create_staging_dir(root, "download")
        .map_err(|e| format!("cannot create download staging directory in {}: {e}", root.display()))?;
    let part = dl_stage.join("archive.part");
    let display = info.display_name();
    let res = chipdb::download_url_verified(
        &url,
        &display,
        info.size,
        &info.sha256,
        MAX_TOOL_DOWNLOAD_BYTES,
        &part,
        cancel,
        progress,
    )
    .and_then(|_| {
        progress(Phase::Installing);
        install_archive_in(pack, &part, root, reg_path)
    });
    let _ = fs::remove_dir_all(&dl_stage);
    res
}

// ---------------------------------------------------------------------------- discovery & status

/// Reads the environment variable override for `pack`, accepting only safe absolute non-symlink directories.
pub fn env_dir(pack: ToolPack) -> Option<PathBuf> {
    trusted_env_dir_os(std::env::var_os(pack.env_var()))
}

/// Resolves a linked or managed directory for `pack` (never env vars or system PATH).
/// Linked folders in `packs.json` are checked first, then managed installs in `<packs_root>/<id>`.
pub fn resolve_pack_dir(pack: ToolPack) -> Option<PathBuf> {
    let root = trusted_packs_root().ok()?;
    let reg = trusted_registry_path().ok()?;
    resolve_pack_dir_in(pack, &root, &reg)
}

pub fn resolve_pack_dir_in(pack: ToolPack, root: &Path, reg_path: &Path) -> Option<PathBuf> {
    resolve_pack_source_in(pack, root, reg_path).and_then(|s| s.path().map(Path::to_path_buf))
}

pub fn resolve_pack_source_in(pack: ToolPack, root: &Path, reg_path: &Path) -> Option<PackStatus> {
    if check_no_symlinks_on_existing_prefixes(root).is_err() {
        return None;
    }
    if let Ok(reg) = load_registry_checked(reg_path) {
        if let Some(raw) = reg.links.get(pack.id()) {
            if let Ok(canon) = validate_stored_link_path_against(raw, root) {
                if validate_pack_dir(pack, &canon).is_ok() {
                    return Some(PackStatus::Linked(canon));
                }
            }
        }
    }
    let managed = root.join(pack.id());
    if is_managed_install_dir(&managed, pack) && validate_pack_dir(pack, &managed).is_ok() {
        return Some(PackStatus::Installed(managed));
    }
    None
}

/// Resolves a specific executable inside a managed or linked pack.
pub fn resolve_tool(pack: ToolPack, name: &str) -> Option<PathBuf> {
    let root = trusted_packs_root().ok()?;
    let reg = trusted_registry_path().ok()?;
    resolve_tool_in(pack, name, &root, &reg)
}

pub fn resolve_tool_in(
    pack: ToolPack,
    name: &str,
    root: &Path,
    reg_path: &Path,
) -> Option<PathBuf> {
    let dir = resolve_pack_dir_in(pack, root, reg_path)?;
    find_tool_in_dir(&dir, name)
}

/// Returns absolute directories from `PATH` plus standard Unix tool folders.
pub fn system_path_dirs() -> Vec<PathBuf> {
    #[allow(unused_mut)]
    let mut dirs: Vec<PathBuf> = std::env::var_os("PATH")
        .map(|p| std::env::split_paths(&p).filter(|d| d.is_absolute()).collect())
        .unwrap_or_default();
    #[cfg(not(windows))]
    for extra in ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"] {
        let p = PathBuf::from(extra);
        if !dirs.contains(&p) {
            dirs.push(p);
        }
    }
    dirs
}

/// Finds an executable in a list of directories (absolute directories only; checks execute bit on Unix).
pub fn find_in_path_dirs(name: &str, dirs: &[PathBuf]) -> Option<PathBuf> {
    let exe_name = format!("{name}{EXE_SUFFIX}");
    for dir in dirs.iter().filter(|d| d.is_absolute()) {
        let cand = dir.join(&exe_name);
        if is_executable_following_links(&cand) {
            return Some(cand);
        }
    }
    None
}

/// Finds an executable on the current system `PATH`.
pub fn find_in_path(name: &str) -> Option<PathBuf> {
    find_in_path_dirs(name, &system_path_dirs())
}

/// Finds a suite prefix `<prefix>` where `<prefix>/bin/<primary_exe>` is on `dirs` and `extra_check`
/// succeeds on `<prefix>`.
pub fn find_prefix_in_path_dirs(
    primary_exe: &str,
    dirs: &[PathBuf],
    extra_check: impl Fn(&Path) -> bool,
) -> Option<PathBuf> {
    let exe_name = format!("{primary_exe}{EXE_SUFFIX}");
    for dir in dirs.iter().filter(|d| d.is_absolute()) {
        if is_executable_following_links(&dir.join(&exe_name)) {
            if let Some(prefix) = dir.parent() {
                if extra_check(prefix) {
                    return Some(prefix.to_path_buf());
                }
            }
            if extra_check(dir) {
                return Some(dir.clone());
            }
        }
    }
    None
}

/// Detects the live status of an optional pack following strict discovery precedence:
/// env var > managed/linked pack > bundled toolchain > system PATH.
pub fn detect_status(pack: ToolPack, tc_root: Option<&Path>) -> PackStatus {
    let mut dirs = system_path_dirs();
    if pack == ToolPack::Riscv {
        dirs.extend(crate::system::firmware::extra_search_folders());
    }
    let env_val = std::env::var_os(pack.env_var());
    let has_env = env_val.as_ref().is_some_and(|v| !v.is_empty());
    let st = match (trusted_packs_root(), trusted_registry_path()) {
        (Ok(root), Ok(reg)) => detect_status_in(pack, env_val, &root, &reg, tc_root, &dirs),
        _ => detect_status_without_storage(pack, env_val, tc_root, &dirs),
    };
    if matches!(st, PackStatus::NotInstalled) && pack == ToolPack::OpenXc7 && !has_env {
        let legacy = crate::workspace::config_dir().join("openxc7");
        if let Some(valid) = trusted_env_dir_path(&legacy) {
            if validate_pack_dir(ToolPack::OpenXc7, &valid).is_ok() {
                return PackStatus::Installed(valid);
            }
        }
    }
    st
}

fn detect_status_without_storage(
    pack: ToolPack,
    env_val: Option<OsString>,
    tc_root: Option<&Path>,
    path_dirs: &[PathBuf],
) -> PackStatus {
    if let Some(val) = env_val.filter(|v| !v.is_empty()) {
        let p = PathBuf::from(val);
        if let Some(valid) = trusted_env_dir_path(&p) {
            if validate_pack_dir(pack, &valid).is_ok() {
                return PackStatus::EnvVar {
                    var: pack.env_var(),
                    path: valid,
                };
            }
        }
        if pack.is_family() {
            return PackStatus::NotInstalled;
        }
    }
    if let Some(bundled) = detect_bundled(pack, tc_root) {
        return PackStatus::Bundled(bundled);
    }
    detect_on_path_or_legacy(pack, tc_root, path_dirs)
}

pub fn detect_status_in(
    pack: ToolPack,
    env_val: Option<OsString>,
    root: &Path,
    reg_path: &Path,
    tc_root: Option<&Path>,
    path_dirs: &[PathBuf],
) -> PackStatus {
    // 1. Explicit environment variable override (highest priority)
    if let Some(val) = env_val.filter(|v| !v.is_empty()) {
        let p = PathBuf::from(val);
        if let Some(valid) = trusted_env_dir_path(&p) {
            if validate_pack_dir(pack, &valid).is_ok() {
                return PackStatus::EnvVar {
                    var: pack.env_var(),
                    path: valid,
                };
            }
        }
        // For optional FPGA family packs, the env var exclusively selects the toolchain root.
        if pack.is_family() {
            return PackStatus::NotInstalled;
        }
    }

    // 2. Managed or linked pack
    if let Some(status) = resolve_pack_source_in(pack, root, reg_path) {
        return status;
    }

    // 3. Bundled inside the Studio toolchain directory
    if let Some(bundled) = detect_bundled(pack, tc_root) {
        return PackStatus::Bundled(bundled);
    }

    // 4. Legacy user-local locations & system PATH
    detect_on_path_or_legacy(pack, tc_root, path_dirs)
}

fn detect_on_path_or_legacy(
    pack: ToolPack,
    tc_root: Option<&Path>,
    path_dirs: &[PathBuf],
) -> PackStatus {
    match pack {
        ToolPack::OpenXc7 => {
            if let Some(tc) = tc_root {
                if let Ok(cfg) = fs::read_to_string(tc.join("openxc7.path")) {
                    let p = PathBuf::from(cfg.trim());
                    if let Some(valid) = trusted_env_dir_path(&p) {
                        if validate_pack_dir(pack, &valid).is_ok() {
                            return PackStatus::Linked(valid);
                        }
                    }
                }
            }
            if let Some(prefix) = find_prefix_in_path_dirs("nextpnr-xilinx", path_dirs, |p| {
                validate_pack_dir(ToolPack::OpenXc7, p).is_ok()
            }) {
                return PackStatus::OnPath(prefix);
            }
            PackStatus::NotInstalled
        }
        ToolPack::Gowin => {
            if let Some(tc) = tc_root {
                if let Ok(cfg) = fs::read_to_string(tc.join("gowin.path")) {
                    let p = PathBuf::from(cfg.trim());
                    if let Some(valid) = trusted_env_dir_path(&p) {
                        if validate_pack_dir(pack, &valid).is_ok() {
                            return PackStatus::Linked(valid);
                        }
                    }
                }
            }
            if let Some(prefix) = find_prefix_in_path_dirs("nextpnr-himbaechel", path_dirs, |p| {
                validate_pack_dir(ToolPack::Gowin, p).is_ok()
            }) {
                return PackStatus::OnPath(prefix);
            }
            PackStatus::NotInstalled
        }
        ToolPack::CycloneV => {
            if let Some(exe) = find_in_path_dirs("nextpnr-mistral", path_dirs) {
                return PackStatus::OnPath(exe);
            }
            PackStatus::NotInstalled
        }
        ToolPack::GateMate => {
            if let Some(prefix) = find_prefix_in_path_dirs("nextpnr-himbaechel", path_dirs, |p| {
                validate_pack_dir(ToolPack::GateMate, p).is_ok()
            }) {
                return PackStatus::OnPath(prefix);
            }
            PackStatus::NotInstalled
        }
        ToolPack::Simulators => {
            if let (Some(iv), Some(_)) = (
                find_in_path_dirs("iverilog", path_dirs),
                find_in_path_dirs("vvp", path_dirs),
            ) {
                return PackStatus::OnPath(iv);
            }
            if let Some(ghdl) = find_in_path_dirs("ghdl", path_dirs) {
                return PackStatus::OnPath(ghdl);
            }
            PackStatus::NotInstalled
        }
        ToolPack::Programmer => {
            for tool in ["openFPGALoader", "iceprog", "ecpprog"] {
                if let Some(exe) = find_in_path_dirs(tool, path_dirs) {
                    return PackStatus::OnPath(exe);
                }
            }
            PackStatus::NotInstalled
        }
        ToolPack::Riscv => {
            let abs_dirs: Vec<PathBuf> = path_dirs.iter().filter(|d| d.is_absolute()).cloned().collect();
            if let Some((c, _)) = find_clang_and_lld_in(&abs_dirs, false) {
                if let Some(exe) = find_in_path_dirs(&c, &abs_dirs) {
                    return PackStatus::OnPath(exe);
                }
            }
            for gcc in ["riscv-none-elf-gcc", "riscv64-unknown-elf-gcc"] {
                if let Some(exe) = find_in_path_dirs(gcc, &abs_dirs) {
                    return PackStatus::OnPath(exe);
                }
            }
            PackStatus::NotInstalled
        }
    }
}

fn detect_bundled(pack: ToolPack, tc_root: Option<&Path>) -> Option<PathBuf> {
    let tc = tc_root?;
    match pack {
        ToolPack::OpenXc7 => {
            let local = tc.join("openxc7");
            validate_pack_dir(pack, &local).ok().map(|_| local)
        }
        ToolPack::Gowin => {
            let native_router = tc
                .join("gowin-router")
                .join(format!("fpgaflow-gowin{EXE_SUFFIX}"));
            let native_pack = tc.join("gowin-pack/apycula/gowin_pack.py");
            if is_real_executable(&native_router) && is_real_file(&native_pack) {
                return Some(tc.to_path_buf());
            }
            let local = tc.join("oss-cad-suite");
            validate_pack_dir(pack, &local).ok().map(|_| local)
        }
        ToolPack::CycloneV => {
            let local = tc.join("mistral");
            validate_pack_dir(pack, &local).ok().map(|_| local)
        }
        ToolPack::GateMate => {
            if validate_pack_dir(pack, tc).is_ok() {
                return Some(tc.to_path_buf());
            }
            let local = tc.join("oss-cad-suite");
            validate_pack_dir(pack, &local).ok().map(|_| local)
        }
        ToolPack::Simulators => {
            let bin = tc.join("bin");
            let has_iv = is_real_dir(&bin)
                && is_real_executable(&bin.join(format!("iverilog{EXE_SUFFIX}")))
                && is_real_executable(&bin.join(format!("vvp{EXE_SUFFIX}")));
            let has_ghdl = is_real_dir(&bin)
                && is_real_executable(&bin.join(format!("ghdl{EXE_SUFFIX}")));
            (has_iv || has_ghdl).then_some(bin)
        }
        ToolPack::Programmer => {
            let bin = tc.join("bin");
            (is_real_dir(&bin)
                && ["openFPGALoader", "iceprog", "ecpprog"]
                    .iter()
                    .any(|t| is_real_executable(&bin.join(format!("{t}{EXE_SUFFIX}")))))
            .then_some(bin)
        }
        ToolPack::Riscv => validate_pack_dir(pack, tc).ok().map(|_| tc.to_path_buf()),
    }
}

/// Checks whether a specific simulator executable (`iverilog`, `vvp`, or `ghdl`) is available via
/// env var, managed/linked `simulators` pack, bundled toolchain, or `PATH`.
pub fn resolve_simulator(name: &str, tc_bin: Option<&Path>) -> Option<PathBuf> {
    resolve_simulator_with(
        name,
        std::env::var_os(ToolPack::Simulators.env_var()),
        resolve_pack_dir(ToolPack::Simulators),
        tc_bin,
        &system_path_dirs(),
    )
}

pub fn resolve_simulator_with(
    name: &str,
    env_val: Option<OsString>,
    pack_dir: Option<PathBuf>,
    tc_bin: Option<&Path>,
    path_dirs: &[PathBuf],
) -> Option<PathBuf> {
    if let Some(p) = trusted_env_dir_os(env_val) {
        if let Some(exe) = find_tool_in_dir(&p, name) {
            return Some(exe);
        }
    }
    if let Some(pack) = pack_dir.and_then(|p| trusted_env_dir_path(&p)) {
        if let Some(exe) = find_tool_in_dir(&pack, name) {
            return Some(exe);
        }
    }
    if let Some(bin) = tc_bin.and_then(trusted_env_dir_path) {
        let cand = bin.join(format!("{name}{EXE_SUFFIX}"));
        if is_real_executable(&cand) {
            return Some(cand);
        }
    }
    find_in_path_dirs(name, path_dirs)
}

/// Describes which simulator tools are currently available (for UI tooltips/details).
pub fn simulators_detail(tc_bin: Option<&Path>) -> String {
    let has_iv = resolve_simulator("iverilog", tc_bin).is_some()
        && resolve_simulator("vvp", tc_bin).is_some();
    let has_ghdl = resolve_simulator("ghdl", tc_bin).is_some();
    match (has_iv, has_ghdl) {
        (true, true) => "Icarus Verilog + GHDL ready".into(),
        (true, false) => "Icarus Verilog ready (GHDL optional for VHDL)".into(),
        (false, true) => "GHDL ready (Icarus Verilog missing)".into(),
        (false, false) => "Not installed".into(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::process::{Command, Stdio};
    use std::sync::atomic::AtomicUsize;

    fn temp_dir(label: &str) -> PathBuf {
        static SEQ: AtomicUsize = AtomicUsize::new(0);
        let n = SEQ.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let d = std::env::temp_dir().join(format!(
            "fpgaflow_packs_{label}_{}_{}",
            std::process::id(),
            n
        ));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    fn touch(p: &Path) {
        fs::create_dir_all(p.parent().unwrap()).unwrap();
        fs::write(p, b"bin").unwrap();
    }

    fn touch_exe(p: &Path) {
        touch(p);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(p, fs::Permissions::from_mode(0o755)).unwrap();
        }
    }

    fn exe(name: &str) -> String {
        format!("{name}{EXE_SUFFIX}")
    }

    /// Creates a folder link (junction on Windows so no admin privileges are required, symlink on Unix).
    fn link_folder(target: &Path, link: &Path) {
        #[cfg(windows)]
        assert!(Command::new("cmd")
            .args(["/c", "mklink", "/J"])
            .arg(link)
            .arg(target)
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .unwrap()
            .success());
        #[cfg(unix)]
        std::os::unix::fs::symlink(target, link).unwrap();
    }

    fn make_valid_dir(root: &Path, pack: ToolPack) {
        match pack {
            ToolPack::OpenXc7 => {
                touch_exe(&root.join("bin").join(exe("nextpnr-xilinx")));
                touch_exe(&root.join("bin").join(exe("xc7frames2bit")));
                touch_exe(&root.join("bin").join(exe("bitread")));
                touch(&root.join("libexec/fasm2frames"));
                touch(&root.join("share/nextpnr/external/prjxray-db/artix7/xc7a35tcpg236-1/part.yaml"));
                touch(&root.join("share/nextpnr/himbaechel/xilinx/chipdb-xc7a50t.bin"));
            }
            ToolPack::Gowin => {
                touch_exe(&root.join("bin").join(exe("nextpnr-himbaechel")));
                touch_exe(&root.join("bin").join(exe("gowin_pack")));
                touch(&root.join("share/nextpnr/himbaechel/gowin/chipdb-GW1N-9C.bin"));
            }
            ToolPack::CycloneV => {
                touch_exe(&root.join("bin").join(exe("nextpnr-mistral")));
            }
            ToolPack::GateMate => {
                touch_exe(&root.join("bin").join(exe("nextpnr-himbaechel")));
                touch_exe(&root.join("bin").join(exe("gmpack")));
                touch(&root.join("share/nextpnr/himbaechel/gatemate/chipdb-CCGM1A1.bin"));
            }
            ToolPack::Simulators => {
                touch_exe(&root.join("bin").join(exe("iverilog")));
                touch_exe(&root.join("bin").join(exe("vvp")));
                touch_exe(&root.join("bin").join(exe("ghdl")));
            }
            ToolPack::Programmer => {
                touch_exe(&root.join("bin").join(exe("openFPGALoader")));
            }
            ToolPack::Riscv => {
                touch_exe(&root.join("bin").join(exe("riscv-none-elf-gcc")));
            }
        }
    }

    fn make_tar_entry(name: &str, typeflag: u8, linkname: &str, payload: &[u8]) -> Vec<u8> {
        let mut hdr = [0u8; 512];
        let nb = name.as_bytes();
        hdr[..nb.len().min(100)].copy_from_slice(&nb[..nb.len().min(100)]);
        hdr[100..107].copy_from_slice(b"0000755");
        hdr[108..115].copy_from_slice(b"0000000");
        hdr[116..123].copy_from_slice(b"0000000");
        let sz = format!("{:011o}", payload.len());
        hdr[124..135].copy_from_slice(sz.as_bytes());
        hdr[136..147].copy_from_slice(b"00000000000");
        hdr[148..156].fill(b' ');
        hdr[156] = typeflag;
        let lb = linkname.as_bytes();
        hdr[157..157 + lb.len().min(100)].copy_from_slice(&lb[..lb.len().min(100)]);
        hdr[257..263].copy_from_slice(b"ustar\0");
        hdr[263..265].copy_from_slice(b"00");
        let sum: u32 = hdr.iter().map(|&b| b as u32).sum();
        let chk = format!("{sum:06o}\0 ");
        hdr[148..156].copy_from_slice(chk.as_bytes());

        let mut out = hdr.to_vec();
        out.extend_from_slice(payload);
        let pad = (512 - (payload.len() % 512)) % 512;
        out.resize(out.len() + pad, 0);
        out
    }

    fn write_tar(dest: &Path, entries: &[Vec<u8>]) {
        let mut raw = Vec::new();
        for e in entries {
            raw.extend_from_slice(e);
        }
        raw.resize(raw.len() + 1024, 0);
        fs::write(dest, raw).unwrap();
    }

    #[test]
    fn catalog_ids_and_flows_are_complete() {
        assert_eq!(PackId::ALL.len(), 11);
        assert_eq!(ToolPack::ALL.len(), 7);
        for p in PackId::ALL {
            assert_eq!(PackId::parse(p.id()), Some(p));
        }
        assert_eq!(ToolPack::from_flow("artix7"), Some(ToolPack::OpenXc7));
        assert_eq!(ToolPack::from_flow("spartan7"), Some(ToolPack::OpenXc7));
        assert_eq!(ToolPack::from_flow("kintex7"), Some(ToolPack::OpenXc7));
        assert_eq!(ToolPack::from_flow("zynq7"), Some(ToolPack::OpenXc7));
        assert_eq!(ToolPack::from_flow("gowin"), Some(ToolPack::Gowin));
        assert_eq!(ToolPack::from_flow("cyclonev"), Some(ToolPack::CycloneV));
        assert_eq!(ToolPack::from_flow("gatemate"), Some(ToolPack::GateMate));
        assert_eq!(ToolPack::from_flow("ice40"), None);
    }

    #[test]
    fn backward_compatible_manifest_parsing_with_and_without_packs() {
        // 1. Minimal manifest without a `packs` section at all
        let minimal = format!(r#"{{"version":"{DB_VERSION}"}}"#);
        let idx = parse_catalog_index(&minimal).unwrap();
        assert!(idx.databases.is_empty());
        assert!(idx.tool_packs.is_empty());

        // 2. Legacy Lattice-only manifest (100% compatible with chipdb::parse_index)
        let legacy = format!(
            r#"{{"version":"{DB_VERSION}","packs":[{{"family":"ice40","file":"fpgaflow-db-ice40.tar.gz","size":100,"sha256":"aabb"}}]}}"#
        );
        let db_only = chipdb::parse_index(&legacy).unwrap();
        assert_eq!(db_only.len(), 1);
        let idx = parse_catalog_index(&legacy).unwrap();
        assert_eq!(idx.databases.len(), 1);
        assert_eq!(idx.databases[0].family, Family::Ice40);
        assert!(idx.tool_packs.is_empty());

        // 3. Mixed manifest: Lattice DBs + optional tool packs in `packs` and `tool_packs`
        let cur_os = std::env::consts::OS;
        let cur_arch = std::env::consts::ARCH;
        let mixed = format!(
            r#"{{
                "version": "{DB_VERSION}",
                "packs": [
                    {{"family": "nexus", "file": "fpgaflow-db-nexus.tar.gz", "size": 50, "sha256": "1122"}},
                    {{"id": "openxc7", "file": "openxc7.tar.gz", "size": 999, "sha256": "ABCD", "platform": "{cur_os}-{cur_arch}"}},
                    {{"id": "gowin", "url": "https://example.com/gowin.tar.gz", "size": 888, "sha256": "ef01"}},
                    {{"id": "cyclonev", "url": "http://evil.example.com/bad.tar.gz", "file": "fallback.tar.gz", "sha256": "dead"}},
                    {{"id": "gatemate", "file": "../escape.tar.gz", "sha256": "beef"}},
                    {{"id": "riscv", "file": "other-os.tar.gz", "sha256": "cafe", "os": "plan9"}}
                ],
                "tool_packs": [
                    {{"id": "programmer", "file": "prog.tar.gz", "size": 42, "sha256": "0123"}}
                ]
            }}"#
        );
        // Existing chipdb::parse_index still parses ONLY Lattice entries cleanly!
        let legacy_parse = chipdb::parse_index(&mixed).unwrap();
        assert_eq!(legacy_parse.len(), 1);
        assert_eq!(legacy_parse[0].family, Family::Nexus);

        let unified = parse_catalog_index(&mixed).unwrap();
        assert_eq!(unified.databases.len(), 1);
        assert_eq!(unified.tool_packs.len(), 3);
        assert_eq!(unified.tool_pack(ToolPack::OpenXc7).unwrap().sha256, "abcd");
        assert_eq!(
            unified
                .tool_pack(ToolPack::Gowin)
                .unwrap()
                .resolve_url("https://unused")
                .unwrap(),
            "https://example.com/gowin.tar.gz"
        );
        assert!(unified.tool_pack(ToolPack::CycloneV).is_none());
        assert!(unified.tool_pack(ToolPack::GateMate).is_none());
        assert!(unified.tool_pack(ToolPack::Riscv).is_none());
        assert_eq!(unified.tool_pack(ToolPack::Programmer).unwrap().size, 42);

        // 4. Version mismatch still rejected
        assert!(parse_catalog_index(r#"{"version":"0.0.0","packs":[]}"#).is_err());
    }

    #[test]
    fn runtime_layout_validation_rejects_incomplete_or_wrong_layouts() {
        let base = temp_dir("runtime_layout");

        // OpenXC7: missing xc7frames2bit, libexec/fasm2frames, empty prjxray-db, or missing routing chipdb must fail.
        let xc7_missing = base.join("xc7_missing");
        touch_exe(&xc7_missing.join("bin").join(exe("nextpnr-xilinx")));
        touch_exe(&xc7_missing.join("bin").join(exe("bitread")));
        fs::create_dir_all(xc7_missing.join("share/nextpnr/external/prjxray-db/artix7")).unwrap();
        assert!(validate_pack_dir(ToolPack::OpenXc7, &xc7_missing).is_err());
        touch_exe(&xc7_missing.join("bin").join(exe("xc7frames2bit")));
        assert!(validate_pack_dir(ToolPack::OpenXc7, &xc7_missing).is_err());
        touch(&xc7_missing.join("libexec/fasm2frames"));
        // Still empty prjxray-db/artix7 and no routing chipdb -> must fail!
        assert!(validate_pack_dir(ToolPack::OpenXc7, &xc7_missing).is_err());
        // Add prjxray-db part.yaml, still missing routing chipdb -> must fail!
        touch(&xc7_missing.join("share/nextpnr/external/prjxray-db/artix7/xc7a35tcpg236-1/part.yaml"));
        assert!(validate_pack_dir(ToolPack::OpenXc7, &xc7_missing).is_err());
        // Add routing chipdb -> now complete!
        touch(&xc7_missing.join("share/nextpnr/himbaechel/xilinx/chipdb-xc7a50t.bin"));
        assert!(validate_pack_dir(ToolPack::OpenXc7, &xc7_missing).is_ok());

        // OpenXC7 with routing chipdb present but EMPTY prjxray-db/artix7 -> must fail!
        let xc7_empty_xray = base.join("xc7_empty_xray");
        touch_exe(&xc7_empty_xray.join("bin").join(exe("nextpnr-xilinx")));
        touch_exe(&xc7_empty_xray.join("bin").join(exe("xc7frames2bit")));
        touch_exe(&xc7_empty_xray.join("bin").join(exe("bitread")));
        touch(&xc7_empty_xray.join("libexec/fasm2frames"));
        fs::create_dir_all(xc7_empty_xray.join("share/nextpnr/external/prjxray-db/artix7")).unwrap();
        touch(&xc7_empty_xray.join("share/nextpnr/himbaechel/xilinx/chipdb-xc7a50t.bin"));
        assert!(validate_pack_dir(ToolPack::OpenXc7, &xc7_empty_xray).is_err());

        // Gowin: script-only packer or missing chipdb or root-level binaries must fail.
        let gw_script_only = base.join("gw_script_only");
        touch_exe(&gw_script_only.join("bin").join(exe("nextpnr-himbaechel")));
        touch(&gw_script_only.join("bin/gowin_pack-script.py"));
        touch(&gw_script_only.join("share/nextpnr/himbaechel/gowin/chipdb-GW1N-9C.bin"));
        assert!(validate_pack_dir(ToolPack::Gowin, &gw_script_only).is_err());

        let gw_no_db = base.join("gw_no_db");
        touch_exe(&gw_no_db.join("bin").join(exe("nextpnr-himbaechel")));
        touch_exe(&gw_no_db.join("bin").join(exe("gowin_pack")));
        assert!(validate_pack_dir(ToolPack::Gowin, &gw_no_db).is_err());

        let gw_root_exes = base.join("gw_root");
        touch_exe(&gw_root_exes.join(exe("nextpnr-himbaechel")));
        touch_exe(&gw_root_exes.join(exe("gowin_pack")));
        touch(&gw_root_exes.join("share/nextpnr/himbaechel/gowin/chipdb-GW1N-9C.bin"));
        assert!(validate_pack_dir(ToolPack::Gowin, &gw_root_exes).is_err());

        // GateMate: missing chipdb or root-level binaries must fail.
        let gm_no_db = base.join("gm_no_db");
        touch_exe(&gm_no_db.join("bin").join(exe("nextpnr-himbaechel")));
        touch_exe(&gm_no_db.join("bin").join(exe("gmpack")));
        assert!(validate_pack_dir(ToolPack::GateMate, &gm_no_db).is_err());
        touch(&gm_no_db.join("share/nextpnr/himbaechel/gatemate/chipdb-CCGM1A1.bin"));
        assert!(validate_pack_dir(ToolPack::GateMate, &gm_no_db).is_ok());

        let _ = fs::remove_dir_all(&base);
    }

    #[cfg(unix)]
    #[test]
    fn unix_executable_validation_rejects_non_executable_tool_files() {
        use std::os::unix::fs::PermissionsExt;
        let base = temp_dir("unix_exec_bit");

        // Cyclone V binary without +x bit must be rejected until +x is set.
        let cv = base.join("cv");
        let bin = cv.join("bin").join(exe("nextpnr-mistral"));
        touch(&bin);
        fs::set_permissions(&bin, fs::Permissions::from_mode(0o644)).unwrap();
        assert!(validate_pack_dir(ToolPack::CycloneV, &cv).is_err());
        assert!(find_tool_in_dir(&cv, "nextpnr-mistral").is_none());
        fs::set_permissions(&bin, fs::Permissions::from_mode(0o755)).unwrap();
        assert!(validate_pack_dir(ToolPack::CycloneV, &cv).is_ok());
        assert_eq!(find_tool_in_dir(&cv, "nextpnr-mistral"), Some(bin));

        // OpenXC7 with non-executable bitread must be rejected.
        let xc7 = base.join("xc7");
        make_valid_dir(&xc7, ToolPack::OpenXc7);
        let bitread = xc7.join("bin").join(exe("bitread"));
        fs::set_permissions(&bitread, fs::Permissions::from_mode(0o644)).unwrap();
        assert!(validate_pack_dir(ToolPack::OpenXc7, &xc7).is_err());
        fs::set_permissions(&bitread, fs::Permissions::from_mode(0o755)).unwrap();
        assert!(validate_pack_dir(ToolPack::OpenXc7, &xc7).is_ok());

        // RISC-V with non-executable clang or ld.lld must be rejected.
        let rv = base.join("rv");
        let clang = rv.join("bin").join(exe("clang"));
        let lld = rv.join("bin").join(exe("ld.lld"));
        touch_exe(&clang);
        touch(&lld);
        fs::set_permissions(&lld, fs::Permissions::from_mode(0o644)).unwrap();
        assert!(validate_pack_dir(ToolPack::Riscv, &rv).is_err());
        fs::set_permissions(&lld, fs::Permissions::from_mode(0o755)).unwrap();
        assert!(validate_pack_dir(ToolPack::Riscv, &rv).is_ok());

        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn managed_ownership_and_overlap_guards_protect_user_folders() {
        let base = temp_dir("ownership_overlap");
        let packs = base.join("packs");
        let reg = base.join("packs.json");
        fs::create_dir_all(&packs).unwrap();

        // 1. Linking inside managed packs/ (both same-pack and cross-pack) or containing packs/ is refused.
        let inside_same = packs.join("cyclonev");
        make_valid_dir(&inside_same, ToolPack::CycloneV);
        assert!(link_in(ToolPack::CycloneV, &inside_same, &packs, &reg)
            .unwrap_err()
            .contains("managed packs"));

        let inside_other = packs.join("gowin");
        make_valid_dir(&inside_other, ToolPack::Gowin);
        // Cross-pack overlap: linking packs/gowin as gatemate (after adding gmpack+db) must be refused!
        touch_exe(&inside_other.join("bin").join(exe("gmpack")));
        touch(&inside_other.join("share/nextpnr/himbaechel/gatemate/chipdb-CCGM1A1.bin"));
        assert!(link_in(ToolPack::GateMate, &inside_other, &packs, &reg)
            .unwrap_err()
            .contains("managed packs"));

        // Linking parent containing packs/ must be refused!
        touch_exe(&base.join("bin").join(exe("nextpnr-mistral")));
        assert!(link_in(ToolPack::CycloneV, &base, &packs, &reg)
            .unwrap_err()
            .contains("managed packs"));

        // 2. Unowned directory at packs/<id> (missing .fpgaflow-pack.json marker) cannot be removed or overwritten.
        let keep_file = inside_same.join("user_data.txt");
        fs::write(&keep_file, b"precious").unwrap();
        assert!(remove_in(ToolPack::CycloneV, &packs)
            .unwrap_err()
            .contains("ownership marker"));
        assert!(keep_file.is_file(), "unowned directory must not be deleted");

        // Archive install must also refuse to overwrite an unowned directory.
        let src = base.join("src").join("cv");
        make_valid_dir(&src, ToolPack::CycloneV);
        let archive = base.join("cv.tar.gz");
        assert!(chipdb::system_tool("tar")
            .arg("-czf")
            .arg(&archive)
            .arg("-C")
            .arg(base.join("src"))
            .arg("cv")
            .status()
            .unwrap()
            .success());
        assert!(install_archive_in(ToolPack::CycloneV, &archive, &packs, &reg)
            .unwrap_err()
            .contains("refusing to overwrite"));
        assert!(keep_file.is_file(), "unowned directory must survive refused install");

        // 3. Archive attempting to forge .fpgaflow-pack.json at top level OR ANY nested depth is refused.
        for marker_path in [
            "pkg/.fpgaflow-pack.json",
            "pkg/bin/.fpgaflow-pack.json",
            "pkg/sub/deep/.fpgaflow-pack.json",
        ] {
            let forged = base.join(format!("forged_{}.tar", marker_path.replace('/', "_")));
            write_tar(
                &forged,
                &[
                    make_tar_entry(marker_path, b'0', "", br#"{"id":"cyclonev","managed":true}"#),
                    make_tar_entry(&format!("pkg/bin/{}", exe("nextpnr-mistral")), b'0', "", b"bin"),
                ],
            );
            let clean_packs = base.join("clean_packs");
            assert!(
                install_archive_in(ToolPack::CycloneV, &forged, &clean_packs, &reg)
                    .unwrap_err()
                    .contains("ownership marker"),
                "nested marker {marker_path} must be rejected"
            );
        }

        // 4. Atomic directory replacement removes stale files from prior managed install, serializes
        //    concurrent installs via lockfile, and propagates unlink_in errors with clean rollback.
        let atomic_packs = base.join("atomic_packs");
        let atomic_reg = base.join("atomic_packs.json");
        let v1 = base.join("v1.tar");
        write_tar(
            &v1,
            &[
                make_tar_entry(&format!("pkg/bin/{}", exe("nextpnr-mistral")), b'0', "", b"v1"),
                make_tar_entry("pkg/stale_v1_only.txt", b'0', "", b"old"),
            ],
        );
        let v2 = base.join("v2.tar");
        write_tar(
            &v2,
            &[
                make_tar_entry(&format!("pkg/bin/{}", exe("nextpnr-mistral")), b'0', "", b"v2"),
                make_tar_entry("pkg/fresh_v2_only.txt", b'0', "", b"new"),
            ],
        );
        let installed_v1 = install_archive_in(ToolPack::CycloneV, &v1, &atomic_packs, &atomic_reg).unwrap();
        assert!(installed_v1.join("stale_v1_only.txt").is_file());
        // Reinstall with v2: atomic swap must replace directory cleanly (stale v1 file gone!).
        let installed_v2 = install_archive_in(ToolPack::CycloneV, &v2, &atomic_packs, &atomic_reg).unwrap();
        assert!(!installed_v2.join("stale_v1_only.txt").exists(), "atomic swap must not leave stale files");
        assert!(installed_v2.join("fresh_v2_only.txt").is_file());
        assert_eq!(fs::read(installed_v2.join("bin").join(exe("nextpnr-mistral"))).unwrap(), b"v2");

        // Propagate unlink_in error (e.g. corrupt packs.json) and preserve prior managed installation!
        fs::write(&atomic_reg, "{ corrupt json").unwrap();
        assert!(install_archive_in(ToolPack::CycloneV, &v1, &atomic_packs, &atomic_reg).is_err());
        assert!(installed_v2.join("fresh_v2_only.txt").is_file(), "prior managed install must remain intact after registry error");
        fs::remove_file(&atomic_reg).unwrap();

        // Concurrent installs serialize via PackLock without failing or leaving a corrupt directory.
        let p1 = atomic_packs.clone();
        let r1 = atomic_reg.clone();
        let a1 = v1.clone();
        let p2 = atomic_packs.clone();
        let r2 = atomic_reg.clone();
        let a2 = v2.clone();
        let t1 = std::thread::spawn(move || install_archive_in(ToolPack::CycloneV, &a1, &p1, &r1));
        let t2 = std::thread::spawn(move || install_archive_in(ToolPack::CycloneV, &a2, &p2, &r2));
        t1.join().unwrap().unwrap();
        t2.join().unwrap().unwrap();
        assert!(is_managed_install_dir(&atomic_packs.join("cyclonev"), ToolPack::CycloneV));
        let has_v1 = atomic_packs.join("cyclonev/stale_v1_only.txt").is_file();
        let has_v2 = atomic_packs.join("cyclonev/fresh_v2_only.txt").is_file();
        assert_ne!(has_v1, has_v2, "serialized swap must end cleanly in either v1 or v2, never merged");

        // 5. Real post-swap rollback: failure AFTER swap restores prior installation cleanly, and if
        //    restoration itself fails, the backup staging directory is preserved and reported.
        let rb_packs = base.join("rb_packs");
        let rb_reg = base.join("rb_packs.json");
        let dest = install_archive_in(ToolPack::CycloneV, &v1, &rb_packs, &rb_reg).unwrap();
        assert!(dest.join("stale_v1_only.txt").is_file());

        // Case A: Post-swap failure with successful rollback restores v1 and cleans up backup staging.
        let stage_ok_rb = rb_packs.join("staged_v2_a");
        make_valid_dir(&stage_ok_rb, ToolPack::CycloneV);
        fs::write(stage_ok_rb.join("fresh_v2_only.txt"), b"v2").unwrap();
        fs::write(
            stage_ok_rb.join(INSTALLED_MARKER),
            format!(r#"{{"id":"cyclonev","managed":true,"version":"{DB_VERSION}"}}"#),
        )
        .unwrap();
        let err = swap_managed_dir(ToolPack::CycloneV, &stage_ok_rb, &rb_packs, &dest, || {
            // Confirm swap has ALREADY happened before this failure triggers!
            assert!(dest.join("fresh_v2_only.txt").is_file());
            assert!(!dest.join("stale_v1_only.txt").exists());
            Err("simulated post-swap unlink failure".into())
        })
        .unwrap_err();
        assert!(err.contains("simulated post-swap unlink failure"), "{err}");
        assert!(!err.contains("rollback failed"), "{err}");
        assert!(dest.join("stale_v1_only.txt").is_file(), "v1 must be restored after post-swap rollback");
        assert!(!dest.join("fresh_v2_only.txt").exists(), "rolled-back v2 must be removed");
        let leftover_backups: Vec<_> = fs::read_dir(&rb_packs)
            .unwrap()
            .flatten()
            .filter(|e| e.file_name().to_string_lossy().starts_with(".backup-"))
            .collect();
        assert!(leftover_backups.is_empty(), "clean rollback should remove backup staging dir");

        // Case B: Post-swap failure where rollback rename FAILS must PRESERVE the backup on disk
        // and include both the restoration error and the preserved backup path in the error message.
        let stage_fail_rb = rb_packs.join("staged_v2_b");
        make_valid_dir(&stage_fail_rb, ToolPack::CycloneV);
        fs::write(stage_fail_rb.join("fresh_v2_only.txt"), b"v2").unwrap();
        fs::write(
            stage_fail_rb.join(INSTALLED_MARKER),
            format!(r#"{{"id":"cyclonev","managed":true,"version":"{DB_VERSION}"}}"#),
        )
        .unwrap();
        let err = swap_managed_dir(ToolPack::CycloneV, &stage_fail_rb, &rb_packs, &dest, || {
            // Confirm swap already occurred, then place an unowned non-empty blocker at `dest` so
            // rollback refuses to delete `dest` and `fs::rename(backup, dest)` fails!
            assert!(dest.join("fresh_v2_only.txt").is_file());
            fs::remove_dir_all(&dest).unwrap();
            fs::create_dir_all(&dest).unwrap();
            fs::write(dest.join("unowned_blocker.txt"), b"keep").unwrap();
            Err("simulated post-swap registry failure".into())
        })
        .unwrap_err();
        assert!(err.contains("simulated post-swap registry failure"), "{err}");
        assert!(err.contains("rollback failed"), "must report restoration failure: {err}");
        assert!(err.contains("previous installation preserved at "), "must report preserved backup path: {err}");
        let preserved_str = err
            .split("previous installation preserved at ")
            .nth(1)
            .unwrap()
            .trim();
        let preserved_path = PathBuf::from(preserved_str);
        assert!(
            preserved_path.join("stale_v1_only.txt").is_file(),
            "preserved backup at {} must retain previous v1 files",
            preserved_path.display()
        );
        assert!(
            dest.join("unowned_blocker.txt").is_file(),
            "unowned destination must never be deleted during failed rollback"
        );
        // Preserved recovery directory must have no staging marker and survive 24h remove_leftovers().
        let recovery_parent = preserved_path.parent().unwrap();
        assert!(
            !recovery_parent.join(chipdb::STAGING_MARKER).exists(),
            "preserved recovery dir must not carry disposable staging marker"
        );
        let old_time = std::time::SystemTime::now() - std::time::Duration::from_secs(48 * 3600);
        #[cfg(unix)]
        {
            fs::File::open(recovery_parent)
                .and_then(|f| f.set_modified(old_time))
                .expect("backdating recovery dir mtime should succeed");
        }
        #[cfg(windows)]
        {
            use std::os::windows::fs::OpenOptionsExt;
            const FILE_FLAG_BACKUP_SEMANTICS: u32 = 0x0200_0000;
            fs::OpenOptions::new()
                .write(true)
                .custom_flags(FILE_FLAG_BACKUP_SEMANTICS)
                .open(recovery_parent)
                .and_then(|f| f.set_modified(old_time))
                .expect("backdating recovery dir mtime should succeed");
        }
        chipdb::remove_leftovers(&rb_packs);
        assert!(
            preserved_path.join("stale_v1_only.txt").is_file(),
            "preserved recovery backup must survive 24h remove_leftovers() cleanup"
        );

        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn raw_traversal_and_symlinks_rejected_before_canonicalizing_and_on_registry() {
        let base = temp_dir("symlink_traversal");
        let packs = base.join("packs");
        let reg = base.join("packs.json");
        let real_cv = base.join("real_cv");
        make_valid_dir(&real_cv, ToolPack::CycloneV);

        // 1. Raw '..' path pointing back to a valid dir must be rejected BEFORE canonicalizing.
        let with_dotdot = real_cv.join("bin").join("..").join("..").join("real_cv");
        assert!(link_in(ToolPack::CycloneV, &with_dotdot, &packs, &reg)
            .unwrap_err()
            .contains("parent traversal"));

        // 2. Symlinked/junction folder must be rejected BEFORE canonicalizing.
        let linked_dir = base.join("sym_cv");
        link_folder(&real_cv, &linked_dir);
        assert!(link_in(ToolPack::CycloneV, &linked_dir, &packs, &reg)
            .unwrap_err()
            .contains("symbolic link"));

        // 3. Folder containing a symlinked/junction bin/ subdirectory must be rejected.
        let sneaky = base.join("sneaky_cv");
        fs::create_dir_all(&sneaky).unwrap();
        link_folder(&real_cv.join("bin"), &sneaky.join("bin"));
        assert!(link_in(ToolPack::CycloneV, &sneaky, &packs, &reg).is_err());

        // 4. Symlinked parent directory for packs.json must be refused on BOTH read and write.
        let real_reg_parent = base.join("real_reg_dir");
        fs::create_dir_all(&real_reg_parent).unwrap();
        fs::write(
            real_reg_parent.join("packs.json"),
            format!(
                r#"{{"version":1,"links":{{"cyclonev":{}}}}}"#,
                serde_json::to_string(&real_cv.to_string_lossy()).unwrap()
            ),
        )
        .unwrap();
        let sym_reg_parent = base.join("sym_reg_dir");
        link_folder(&real_reg_parent, &sym_reg_parent);
        let sym_reg_path = sym_reg_parent.join("packs.json");
        assert!(load_registry_checked(&sym_reg_path).is_err());
        assert!(load_registry_from(&sym_reg_path).links.is_empty());
        assert!(save_registry_to(&sym_reg_path, &Registry::default()).is_err());
        assert_eq!(
            resolve_pack_source_in(ToolPack::CycloneV, &packs, &sym_reg_path),
            None
        );

        let _ = chipdb::delete(&linked_dir);
        let _ = chipdb::delete(&sneaky.join("bin"));
        let _ = chipdb::delete(&sym_reg_parent);
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn link_creates_missing_parent_directory_for_fresh_packs_json() {
        let base = temp_dir("fresh_link");
        let fresh_parent = base.join("brand_new_data_dir");
        let fresh_packs = fresh_parent.join("packs");
        let fresh_reg = fresh_parent.join("packs.json");
        assert!(!fresh_parent.exists());

        let local_cv = base.join("local_cv");
        make_valid_dir(&local_cv, ToolPack::CycloneV);
        let linked = link_in(ToolPack::CycloneV, &local_cv, &fresh_packs, &fresh_reg).unwrap();
        assert!(fresh_reg.is_file());
        assert_eq!(
            resolve_pack_source_in(ToolPack::CycloneV, &fresh_packs, &fresh_reg),
            Some(PackStatus::Linked(linked))
        );
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn offline_tar_gz_install_sha256_and_security_rejections() {
        let base = temp_dir("offline_install");
        let packs = base.join("packs");
        let reg = base.join("packs.json");

        // Build a valid Cyclone V archive using system tar -czf (real gzip + tar).
        let src = base.join("src").join("mistral-pkg");
        make_valid_dir(&src, ToolPack::CycloneV);
        let archive = base.join("cyclonev.tar.gz");
        let st = chipdb::system_tool("tar")
            .arg("-czf")
            .arg(&archive)
            .arg("-C")
            .arg(base.join("src"))
            .arg("mistral-pkg")
            .status()
            .unwrap();
        assert!(st.success());
        let good_sha = chipdb::sha256_file(&archive).unwrap();

        // Wrong SHA-256 must fail before unpacking.
        let err = install_archive_verified_in(
            ToolPack::CycloneV,
            &archive,
            Some("0000000000000000000000000000000000000000000000000000000000000000"),
            &packs,
            &reg,
        )
        .unwrap_err();
        assert!(err.contains("SHA-256"), "{err}");
        assert!(!packs.join("cyclonev").exists());

        // Matching SHA-256 installs cleanly, writes ownership marker, and becomes discoverable.
        let installed =
            install_archive_verified_in(ToolPack::CycloneV, &archive, Some(&good_sha), &packs, &reg)
                .unwrap();
        assert_eq!(installed, packs.join("cyclonev"));
        assert!(is_managed_install_dir(&installed, ToolPack::CycloneV));
        assert!(find_tool_in_dir(&installed, "nextpnr-mistral").is_some());
        assert_eq!(
            resolve_pack_source_in(ToolPack::CycloneV, &packs, &reg),
            Some(PackStatus::Installed(installed.clone()))
        );

        // Wrong pack type must be rejected (Cyclone V archive cannot install as GateMate).
        assert!(install_archive_in(ToolPack::GateMate, &archive, &packs, &reg).is_err());

        // Malicious traversal, symlink, hardlink, and absolute-path archives must be rejected.
        let bad_trav = base.join("trav.tar");
        write_tar(
            &bad_trav,
            &[make_tar_entry("../escape.txt", b'0', "", b"pwn")],
        );
        let err = install_archive_in(ToolPack::CycloneV, &bad_trav, &packs, &reg).unwrap_err();
        assert!(err.contains("escapes"), "{err}");
        assert!(!base.join("escape.txt").exists());

        let bad_sym = base.join("sym.tar");
        write_tar(
            &bad_sym,
            &[make_tar_entry("bin/nextpnr-mistral", b'2', "/etc/passwd", b"")],
        );
        let err = install_archive_in(ToolPack::CycloneV, &bad_sym, &packs, &reg).unwrap_err();
        assert!(err.contains("symbolic link"), "{err}");

        let bad_hard = base.join("hard.tar");
        write_tar(
            &bad_hard,
            &[make_tar_entry("bin/nextpnr-mistral", b'1', "other", b"")],
        );
        assert!(install_archive_in(ToolPack::CycloneV, &bad_hard, &packs, &reg)
            .unwrap_err()
            .contains("hard link"));

        let bad_abs = base.join("abs.tar");
        write_tar(&bad_abs, &[make_tar_entry("/tmp/pwn.bin", b'0', "", b"pwn")]);
        assert!(install_archive_in(ToolPack::CycloneV, &bad_abs, &packs, &reg)
            .unwrap_err()
            .contains("absolute"));

        // Metadata mismatch inside archive must be rejected.
        let mismatch = base.join("mismatch.tar");
        write_tar(
            &mismatch,
            &[
                make_tar_entry("pkg/fpgaflow-pack.json", b'0', "", br#"{"id":"gowin"}"#),
                make_tar_entry(
                    &format!("pkg/bin/{}", exe("nextpnr-mistral")),
                    b'0',
                    "",
                    b"bin",
                ),
            ],
        );
        let err = install_archive_in(ToolPack::CycloneV, &mismatch, &packs, &reg).unwrap_err();
        assert!(err.contains("gowin"), "{err}");

        // Installing a managed archive clears any earlier linked folder so the managed install wins.
        let local_cv = base.join("local_cv");
        make_valid_dir(&local_cv, ToolPack::CycloneV);
        link_in(ToolPack::CycloneV, &local_cv, &packs, &reg).unwrap();
        assert!(matches!(
            resolve_pack_source_in(ToolPack::CycloneV, &packs, &reg),
            Some(PackStatus::Linked(_))
        ));
        let reinstalled = install_archive_in(ToolPack::CycloneV, &archive, &packs, &reg).unwrap();
        assert_eq!(
            resolve_pack_source_in(ToolPack::CycloneV, &packs, &reg),
            Some(PackStatus::Installed(reinstalled))
        );
        assert!(!load_registry_from(&reg).links.contains_key("cyclonev"));

        // Remove cleans up the managed directory.
        assert!(remove_in(ToolPack::CycloneV, &packs).unwrap());
        assert!(!packs.join("cyclonev").exists());
        assert!(!remove_in(ToolPack::CycloneV, &packs).unwrap());

        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn simulator_resolution_precedence_env_over_pack_over_bundled_over_path() {
        let base = temp_dir("sim_prec");
        let make = |name: &str| {
            let d = base.join(name);
            let bin = d.join("bin");
            let f = bin.join(exe("ghdl"));
            touch_exe(&f);
            (d, bin, f)
        };
        let (env_d, _, env_f) = make("env");
        let (pack_d, _, pack_f) = make("pack");
        let (_, tc_bin, tc_f) = make("tc");
        let (_, path_bin, path_f) = make("path");
        let path_dirs = vec![path_bin];

        assert_eq!(resolve_simulator_with("ghdl", None, None, None, &path_dirs), Some(path_f));
        assert_eq!(resolve_simulator_with("ghdl", None, None, Some(&tc_bin), &path_dirs), Some(tc_f));
        assert_eq!(
            resolve_simulator_with("ghdl", None, Some(pack_d.clone()), Some(&tc_bin), &path_dirs),
            Some(pack_f)
        );
        assert_eq!(
            resolve_simulator_with(
                "ghdl",
                Some(env_d.as_os_str().to_os_string()),
                Some(pack_d),
                Some(&tc_bin),
                &path_dirs
            ),
            Some(env_f)
        );
        // Relative env path must be ignored.
        assert_eq!(
            resolve_simulator_with("ghdl", Some(OsString::from("relative_sim")), None, None, &[]),
            None
        );
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn tool_pack_url_resolution_enforces_allowed_schemes() {
        let ok_https = ToolPackInfo {
            pack: ToolPack::OpenXc7,
            file: None,
            url: Some("https://releases.example.com/openxc7.tar.gz".into()),
            size: 10,
            sha256: "ab".into(),
            platform: None,
        };
        assert!(ok_https.resolve_url("https://unused").is_ok());

        let ok_loopback = ToolPackInfo {
            url: Some("http://127.0.0.1:8080/openxc7.tar.gz".into()),
            ..ok_https.clone()
        };
        assert!(ok_loopback.resolve_url("https://unused").is_ok());

        for bad in [
            "http://example.com/openxc7.tar.gz",
            "ftp://example.com/openxc7.tar.gz",
            "https://example.com/open xc7.tar.gz",
        ] {
            let entry = ToolPackInfo {
                url: Some(bad.into()),
                ..ok_https.clone()
            };
            assert!(entry.resolve_url("https://unused").is_err(), "{bad}");
        }
    }

    #[test]
    fn download_from_file_url_verifies_sha256_and_installs() {
        let base = temp_dir("file_download");
        let server = base.join("repo");
        let packs = base.join("packs");
        let reg = base.join("packs.json");
        fs::create_dir_all(&server).unwrap();

        let src = base.join("src").join("prog-pack");
        make_valid_dir(&src, ToolPack::Programmer);
        let archive = server.join("programmer-pack.tar.gz");
        assert!(chipdb::system_tool("tar")
            .arg("-czf")
            .arg(&archive)
            .arg("-C")
            .arg(base.join("src"))
            .arg("prog-pack")
            .status()
            .unwrap()
            .success());
        let sha = chipdb::sha256_file(&archive).unwrap();
        let size = fs::metadata(&archive).unwrap().len();
        fs::write(
            server.join(INDEX_FILE),
            format!(
                r#"{{"version":"{DB_VERSION}","packs":[{{"id":"programmer","file":"programmer-pack.tar.gz","size":{size},"sha256":"{sha}"}}]}}"#
            ),
        )
        .unwrap();

        let path_str = server.to_str().unwrap().replace('\\', "/").replace(' ', "%20");
        let base_url = format!("file:///{}", path_str.trim_start_matches('/'));
        let cancel = AtomicBool::new(false);
        let installed =
            install_download_from(ToolPack::Programmer, &base_url, &packs, &reg, &cancel, &mut |_| {})
                .unwrap();
        assert_eq!(installed, packs.join("programmer"));
        assert!(find_tool_in_dir(&installed, "openFPGALoader").is_some());

        // Corrupting the file on the server must fail SHA-256 verification.
        fs::write(&archive, b"corrupted").unwrap();
        let err = install_download_from(
            ToolPack::Programmer,
            &base_url,
            &packs,
            &reg,
            &cancel,
            &mut |_| {},
        )
        .unwrap_err();
        assert!(err.contains("SHA-256"), "{err}");

        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn link_validation_persistence_unlink_and_safety() {
        let base = temp_dir("link_persist");
        let reg = base.join("packs.json");
        let packs = base.join("packs");

        // Linking an empty directory fails validation for every optional pack.
        let empty = base.join("empty");
        fs::create_dir_all(&empty).unwrap();
        for p in ToolPack::ALL {
            assert!(link_in(p, &empty, &packs, &reg).is_err(), "{:?} accepted empty dir", p);
        }
        assert!(!reg.exists());

        // Linking filesystem root must be refused.
        let root_path = std::env::temp_dir()
            .ancestors()
            .last()
            .expect("temp dir should have a filesystem root")
            .to_path_buf();
        let root_err = validate_safe_dir(&root_path).unwrap_err();
        assert!(root_err.contains("filesystem root"), "{root_err}");

        // Linking a valid directory for each pack persists canonical paths in packs.json.
        for p in ToolPack::ALL {
            let folder = base.join(format!("local_{}", p.id()));
            make_valid_dir(&folder, p);
            let linked = link_in(p, &folder, &packs, &reg).unwrap();
            assert!(linked.is_absolute());
            assert_eq!(
                resolve_pack_source_in(p, &packs, &reg),
                Some(PackStatus::Linked(linked.clone()))
            );
        }

        // Unlinking removes the entry from packs.json without deleting the user's folder.
        let xc7_dir = base.join("local_openxc7");
        assert!(unlink_in(ToolPack::OpenXc7, &reg).unwrap());
        assert!(!unlink_in(ToolPack::OpenXc7, &reg).unwrap());
        assert!(xc7_dir.is_dir(), "unlink must never delete user files");
        assert_eq!(resolve_pack_source_in(ToolPack::OpenXc7, &packs, &reg), None);

        // Tampered relative/traversal path in packs.json is ignored safely.
        let mut tampered = load_registry_from(&reg);
        tampered.links.insert("openxc7".into(), "../local_openxc7".into());
        save_registry_to(&reg, &tampered).unwrap();
        assert_eq!(resolve_pack_source_in(ToolPack::OpenXc7, &packs, &reg), None);

        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn discovery_precedence_env_over_pack_over_bundled_over_path() {
        let base = temp_dir("precedence");
        let packs = base.join("packs");
        let reg = base.join("packs.json");
        let tc = base.join("toolchain");
        fs::create_dir_all(&tc).unwrap();

        for p in ToolPack::ALL {
            let env_d = base.join(format!("env_{}", p.id()));
            let link_d = base.join(format!("link_{}", p.id()));
            let path_prefix = base.join(format!("path_{}", p.id()));
            make_valid_dir(&env_d, p);
            make_valid_dir(&link_d, p);
            make_valid_dir(&path_prefix, p);
            let path_dirs = vec![path_prefix.join("bin")];

            // Only PATH -> OnPath
            let st_path = detect_status_in(p, None, &packs, &reg, Some(&tc), &path_dirs);
            assert!(matches!(st_path, PackStatus::OnPath(_)), "{p:?}: {st_path:?}");

            // Link pack -> Linked beats PATH
            link_in(p, &link_d, &packs, &reg).unwrap();
            let st_link = detect_status_in(p, None, &packs, &reg, Some(&tc), &path_dirs);
            assert!(matches!(st_link, PackStatus::Linked(_)), "{p:?}: {st_link:?}");

            // Set env var -> EnvVar beats Linked and PATH
            let st_env = detect_status_in(
                p,
                Some(env_d.as_os_str().to_os_string()),
                &packs,
                &reg,
                Some(&tc),
                &path_dirs,
            );
            assert!(
                matches!(st_env, PackStatus::EnvVar { ref path, .. } if path == &env_d),
                "{p:?}: {st_env:?}"
            );

            // For family packs, an explicit invalid env var must not falsely report Linked/OnPath.
            if p.is_family() {
                let st_bad_env = detect_status_in(
                    p,
                    Some(base.join("nonexistent_env").as_os_str().to_os_string()),
                    &packs,
                    &reg,
                    Some(&tc),
                    &path_dirs,
                );
                assert_eq!(st_bad_env, PackStatus::NotInstalled, "{p:?}");
            }
        }

        let _ = fs::remove_dir_all(&base);
    }
}
