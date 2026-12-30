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
/// Optional metadata file inside a tool pack archive or managed install.
pub const PACK_META_FILE: &str = "fpgaflow-pack.json";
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
            ToolPack::OpenXc7 => "Artix-7, Spartan-7, Kintex-7, Zynq-7000 PL: nextpnr-xilinx, prjxray-db, bitread",
            ToolPack::Gowin => "Gowin GW1N/GW2A/GW5A: nextpnr-himbaechel, gowin_pack (OSS CAD Suite)",
            ToolPack::CycloneV => "Intel Cyclone V preview: nextpnr-mistral",
            ToolPack::GateMate => "GateMate CCGM1A1/A2: nextpnr-himbaechel, gmpack (OSS CAD Suite)",
            ToolPack::Simulators => "Verilog/SystemVerilog (iverilog, vvp) and VHDL-2008 (ghdl)",
            ToolPack::Programmer => "USB hardware loaders: openFPGALoader, iceprog, ecpprog",
            ToolPack::Riscv => "C compiler for System firmware: clang + ld.lld or riscv-none-elf-gcc",
        }
    }

    /// Short description of expected files when linking a local folder.
    pub fn expected_summary(self) -> &'static str {
        match self {
            ToolPack::OpenXc7 => "bin/nextpnr-xilinx, bin/bitread, and share/nextpnr/external/prjxray-db",
            ToolPack::Gowin => "nextpnr-himbaechel and gowin_pack (e.g. OSS CAD Suite root)",
            ToolPack::CycloneV => "nextpnr-mistral (in bin/ or folder root)",
            ToolPack::GateMate => "nextpnr-himbaechel and gmpack (e.g. OSS CAD Suite root)",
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

/// Managed storage root for optional tool packs: `FPGAFLOW_PACKS_DIR` if set, else `<data_dir>/packs`.
pub fn packs_root() -> PathBuf {
    if let Some(d) = std::env::var_os("FPGAFLOW_PACKS_DIR").filter(|d| !d.is_empty()) {
        return PathBuf::from(d);
    }
    chipdb::data_home().join("packs")
}

/// Managed directory for one optional pack: `<packs_root>/<id>`.
pub fn managed_dir(pack: ToolPack) -> PathBuf {
    packs_root().join(pack.id())
}

/// Path to `packs.json` holding linked local folders.
/// Lives at `<data_dir>/packs.json` by default, or `<FPGAFLOW_PACKS_DIR>/packs.json` when overridden
/// so isolated environments and tests never mutate the user's global registry.
pub fn registry_path() -> PathBuf {
    if let Some(d) = std::env::var_os("FPGAFLOW_PACKS_DIR").filter(|d| !d.is_empty()) {
        return PathBuf::from(d).join(REGISTRY_FILE);
    }
    chipdb::data_home().join(REGISTRY_FILE)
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
    load_registry_from(&registry_path())
}

pub fn load_registry_from(path: &Path) -> Registry {
    fs::read_to_string(path)
        .ok()
        .and_then(|txt| serde_json::from_str::<Registry>(&txt).ok())
        .unwrap_or_default()
}

pub fn save_registry_to(path: &Path, reg: &Registry) -> Result<(), String> {
    if let Ok(meta) = fs::symlink_metadata(path) {
        if meta.file_type().is_symlink() {
            return Err(format!(
                "refusing to write pack registry through symbolic link {}",
                path.display()
            ));
        }
    }
    let json = serde_json::to_string_pretty(reg).map_err(|e| format!("cannot serialize packs.json: {e}"))?;
    crate::core::replace_file(path, json + "\n")
        .map_err(|e| format!("cannot save {}: {e}", path.display()))
}

// ---------------------------------------------------------------------------- path safety & validation

/// Validates that `dir` is an existing, safe, non-root directory and returns its normalized
/// canonical absolute path.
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
    let meta = fs::metadata(dir)
        .map_err(|e| format!("cannot access folder {}: {e}", dir.display()))?;
    if !meta.is_dir() {
        return Err(format!("{} is not a directory", dir.display()));
    }
    let canonical = fs::canonicalize(dir)
        .map_err(|e| format!("cannot resolve canonical path for {}: {e}", dir.display()))?;
    normalize_canonical(canonical)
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

/// Validates a path string loaded from `packs.json` before trusting it.
fn validate_stored_link_path(raw: &str) -> Result<PathBuf, String> {
    if raw.trim().is_empty() || raw.contains('\0') || raw.chars().any(|c| c.is_control()) {
        return Err("invalid stored pack path".into());
    }
    let p = Path::new(raw);
    if !p.is_absolute() || p.components().any(|c| matches!(c, Component::ParentDir)) {
        return Err("stored pack path must be an absolute canonical path".into());
    }
    validate_safe_dir(p)
}

/// Looks for executable `name` inside `dir/bin/` first, then directly in `dir/`.
pub fn find_tool_in_dir(dir: &Path, name: &str) -> Option<PathBuf> {
    let exe_name = format!("{name}{EXE_SUFFIX}");
    let in_bin = dir.join("bin").join(&exe_name);
    if in_bin.is_file() {
        return Some(in_bin);
    }
    let direct = dir.join(&exe_name);
    if direct.is_file() {
        return Some(direct);
    }
    None
}

/// Candidate binary subdirectories for a RISC-V toolchain root (handles LLVM, GCC, and xPack layouts).
pub fn riscv_bin_dirs(root: &Path) -> Vec<PathBuf> {
    [
        root.join("bin"),
        root.join(".content").join("bin"),
        root.to_path_buf(),
    ]
    .into_iter()
    .filter(|d| d.is_dir())
    .collect()
}

fn find_clang_and_lld_in(dirs: &[PathBuf]) -> Option<(String, String)> {
    let mut clang_names: Vec<String> = vec!["clang".into()];
    clang_names.extend((12..=40).rev().map(|n| format!("clang-{n}")));
    for cname in &clang_names {
        let suffix = cname.strip_prefix("clang").unwrap_or("");
        for dir in dirs {
            if dir.join(format!("{cname}{EXE_SUFFIX}")).is_file() {
                for lld_name in [format!("ld.lld{suffix}"), "ld.lld".to_string()] {
                    if dirs.iter().any(|d| d.join(format!("{lld_name}{EXE_SUFFIX}")).is_file()) {
                        return Some((cname.clone(), lld_name));
                    }
                }
            }
        }
    }
    None
}

/// Validates that `dir` actually contains the expected tool(s) for `pack`.
/// Returns the names of detected components on success, or an actionable error on failure.
pub fn validate_pack_dir(pack: ToolPack, dir: &Path) -> Result<Vec<String>, String> {
    if !dir.is_dir() {
        return Err(format!("{} is not a directory", dir.display()));
    }
    match pack {
        ToolPack::OpenXc7 => {
            let mut missing = Vec::new();
            if find_tool_in_dir(dir, "nextpnr-xilinx").is_none() {
                missing.push("bin/nextpnr-xilinx");
            }
            if find_tool_in_dir(dir, "bitread").is_none() {
                missing.push("bin/bitread");
            }
            if !dir.join("share/nextpnr/external/prjxray-db").is_dir() {
                missing.push("share/nextpnr/external/prjxray-db");
            }
            if !missing.is_empty() {
                return Err(format!(
                    "{} is not a valid OpenXC7 folder (missing: {}). Expected {}.",
                    dir.display(),
                    missing.join(", "),
                    pack.expected_summary()
                ));
            }
            Ok(vec!["nextpnr-xilinx".into(), "bitread".into(), "prjxray-db".into()])
        }
        ToolPack::Gowin => {
            let has_pnr = find_tool_in_dir(dir, "nextpnr-himbaechel").is_some();
            let has_pack = find_tool_in_dir(dir, "gowin_pack").is_some()
                || dir.join("bin/gowin_pack-script.py").is_file()
                || dir.join("gowin-pack/apycula/gowin_pack.py").is_file();
            if !has_pnr || !has_pack {
                let mut missing = Vec::new();
                if !has_pnr {
                    missing.push("nextpnr-himbaechel");
                }
                if !has_pack {
                    missing.push("gowin_pack");
                }
                return Err(format!(
                    "{} is not a valid Gowin folder (missing: {}). Expected {}.",
                    dir.display(),
                    missing.join(", "),
                    pack.expected_summary()
                ));
            }
            Ok(vec!["nextpnr-himbaechel".into(), "gowin_pack".into()])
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
            let has_pnr = find_tool_in_dir(dir, "nextpnr-himbaechel").is_some();
            let has_pack = find_tool_in_dir(dir, "gmpack").is_some();
            if !has_pnr || !has_pack {
                let mut missing = Vec::new();
                if !has_pnr {
                    missing.push("nextpnr-himbaechel");
                }
                if !has_pack {
                    missing.push("gmpack");
                }
                return Err(format!(
                    "{} is not a valid GateMate folder (missing: {}). Expected {}.",
                    dir.display(),
                    missing.join(", "),
                    pack.expected_summary()
                ));
            }
            Ok(vec!["nextpnr-himbaechel".into(), "gmpack".into()])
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
            if let Some((c, l)) = find_clang_and_lld_in(&dirs) {
                found.push(c);
                found.push(l);
            }
            for gcc in ["riscv-none-elf-gcc", "riscv64-unknown-elf-gcc"] {
                if dirs.iter().any(|d| d.join(format!("{gcc}{EXE_SUFFIX}")).is_file()) {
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

// ---------------------------------------------------------------------------- link / unlink / remove

/// Validates `dir` and links it as the local folder for `pack` in `packs.json`.
pub fn link(pack: ToolPack, dir: &Path) -> Result<PathBuf, String> {
    link_in(pack, dir, &registry_path())
}

pub fn link_in(pack: ToolPack, dir: &Path, reg_path: &Path) -> Result<PathBuf, String> {
    let canonical = validate_safe_dir(dir)?;
    validate_pack_dir(pack, &canonical)?;
    let mut reg = load_registry_from(reg_path);
    reg.links.insert(pack.id().to_string(), canonical.to_string_lossy().into_owned());
    save_registry_to(reg_path, &reg)?;
    Ok(canonical)
}

/// Removes a linked folder entry from `packs.json` without touching the user's files on disk.
/// Returns `Ok(true)` if a link existed and was removed, `Ok(false)` if none was linked.
pub fn unlink(pack: ToolPack) -> Result<bool, String> {
    unlink_in(pack, &registry_path())
}

pub fn unlink_in(pack: ToolPack, reg_path: &Path) -> Result<bool, String> {
    let mut reg = load_registry_from(reg_path);
    let existed = reg.links.remove(pack.id()).is_some();
    if existed {
        save_registry_to(reg_path, &reg)?;
    }
    Ok(existed)
}

/// Deletes a managed pack installation under `<packs_root>/<id>`. Never deletes linked folders.
/// Returns `Ok(true)` if a managed installation existed and was removed.
pub fn remove(pack: ToolPack) -> Result<bool, String> {
    remove_in(pack, &packs_root())
}

pub fn remove_in(pack: ToolPack, root: &Path) -> Result<bool, String> {
    let dest = root.join(pack.id());
    if fs::symlink_metadata(&dest).is_err() {
        return Ok(false);
    }
    chipdb::delete(&dest).map_err(|e| format!("cannot remove {}: {e}", dest.display()))?;
    Ok(true)
}

// ---------------------------------------------------------------------------- archive install

/// Installs a local `.tar.gz` (or `.tar`) archive as a managed pack for `pack`.
pub fn install_archive(pack: ToolPack, archive: &Path) -> Result<PathBuf, String> {
    install_archive_verified_in(pack, archive, None, &packs_root(), &registry_path())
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
    if let Some(expected) = expected_sha256 {
        let want = expected.trim().to_ascii_lowercase();
        let got = chipdb::sha256_file(archive).map_err(|e| format!("cannot hash {}: {e}", archive.display()))?;
        if got != want {
            return Err(format!(
                "{} is damaged (SHA-256 mismatch: expected {want}, got {got})",
                archive.display()
            ));
        }
    }
    fs::create_dir_all(root).map_err(|e| format!("cannot create {}: {e}", root.display()))?;
    chipdb::remove_leftovers(root);
    let tmp = chipdb::unique_tmp(root, "unpack");
    fs::create_dir_all(&tmp).map_err(|e| format!("cannot create {}: {e}", tmp.display()))?;
    let res = install_unpacked(pack, archive, &tmp, root, reg_path);
    let _ = fs::remove_dir_all(&tmp);
    res
}

fn read_pack_meta_id(dir: &Path) -> Option<String> {
    let txt = fs::read_to_string(dir.join(PACK_META_FILE)).ok()?;
    let v: serde_json::Value = serde_json::from_str(&txt).ok()?;
    v.get("id")
        .or_else(|| v.get("pack"))
        .and_then(|x| x.as_str())
        .map(|s| s.to_string())
}

fn check_pack_meta_match(pack: ToolPack, dir: &Path) -> Result<(), String> {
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

fn install_unpacked(
    pack: ToolPack,
    archive: &Path,
    tmp: &Path,
    root: &Path,
    reg_path: &Path,
) -> Result<PathBuf, String> {
    chipdb::extract_tar_gz(archive, tmp, chipdb::MAX_UNPACKED_BYTES)
        .map_err(|e| format!("{} could not be unpacked: {e}", archive.display()))?;

    // Determine pack content root: either archive root or its sole top-level folder.
    let single_subdir = || -> Option<PathBuf> {
        let dirs: Vec<PathBuf> = fs::read_dir(tmp)
            .ok()?
            .flatten()
            .map(|e| e.path())
            .filter(|p| p.is_dir())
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

    let dest = root.join(pack.id());
    let backup = chipdb::unique_tmp(root, "backup");
    let had_old = fs::symlink_metadata(&dest).is_ok();
    if had_old {
        fs::rename(&dest, &backup)
            .map_err(|e| format!("cannot replace existing installation {}: {e}", dest.display()))?;
    }
    let install_res = chipdb::move_merge(&candidate_root, &dest)
        .map_err(|e| format!("cannot install {} pack: {e}", pack.label()));
    if let Err(e) = install_res {
        let _ = chipdb::delete(&dest);
        if had_old {
            let _ = fs::rename(&backup, &dest);
        }
        return Err(e);
    }
    if had_old {
        let _ = chipdb::delete(&backup);
    }
    let marker = serde_json::json!({
        "id": pack.id(),
        "version": DB_VERSION,
    });
    let _ = fs::write(dest.join(INSTALLED_MARKER), format!("{marker}\n"));
    // Clear any prior linked path so the newly installed managed pack becomes active immediately.
    let _ = unlink_in(pack, reg_path);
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

fn platform_matches(os_field: Option<&str>, arch_field: Option<&str>, platform_field: Option<&str>) -> bool {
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
        let packs = packs_val.as_array().ok_or("the pack list 'packs' field is not an array")?;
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
        let list = tp_val.as_array().ok_or("the pack list 'tool_packs' field is not an array")?;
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
    install_download_from(pack, &base, &packs_root(), &registry_path(), cancel, progress)
}

pub fn install_download_from(
    pack: ToolPack,
    base: &str,
    root: &Path,
    reg_path: &Path,
    cancel: &AtomicBool,
    progress: &mut dyn FnMut(Phase),
) -> Result<PathBuf, String> {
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
    chipdb::remove_leftovers(root);
    let part = chipdb::unique_tmp(root, "download");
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
    let _ = fs::remove_file(&part);
    res
}

// ---------------------------------------------------------------------------- discovery & status

/// Reads the environment variable override for `pack`, if set and non-empty.
pub fn env_dir(pack: ToolPack) -> Option<PathBuf> {
    std::env::var_os(pack.env_var())
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
}

/// Resolves a linked or managed directory for `pack` (never env vars or system PATH).
/// Linked folders in `packs.json` are checked first, then managed installs in `<packs_root>/<id>`.
pub fn resolve_pack_dir(pack: ToolPack) -> Option<PathBuf> {
    resolve_pack_dir_in(pack, &packs_root(), &registry_path())
}

pub fn resolve_pack_dir_in(pack: ToolPack, root: &Path, reg_path: &Path) -> Option<PathBuf> {
    resolve_pack_source_in(pack, root, reg_path).and_then(|s| s.path().map(Path::to_path_buf))
}

pub fn resolve_pack_source_in(pack: ToolPack, root: &Path, reg_path: &Path) -> Option<PackStatus> {
    let reg = load_registry_from(reg_path);
    if let Some(raw) = reg.links.get(pack.id()) {
        if let Ok(canon) = validate_stored_link_path(raw) {
            if validate_pack_dir(pack, &canon).is_ok() {
                return Some(PackStatus::Linked(canon));
            }
        }
    }
    let managed = root.join(pack.id());
    if managed.is_dir() && validate_pack_dir(pack, &managed).is_ok() {
        return Some(PackStatus::Installed(managed));
    }
    None
}

/// Resolves a specific executable inside a managed or linked pack.
pub fn resolve_tool(pack: ToolPack, name: &str) -> Option<PathBuf> {
    resolve_tool_in(pack, name, &packs_root(), &registry_path())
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

/// Finds an executable in a list of directories.
pub fn find_in_path_dirs(name: &str, dirs: &[PathBuf]) -> Option<PathBuf> {
    let exe_name = format!("{name}{EXE_SUFFIX}");
    for dir in dirs {
        let cand = dir.join(&exe_name);
        if cand.is_file() {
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
    for dir in dirs {
        if dir.join(&exe_name).is_file() {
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
    let st = detect_status_in(
        pack,
        std::env::var_os(pack.env_var()),
        &packs_root(),
        &registry_path(),
        tc_root,
        &dirs,
    );
    if matches!(st, PackStatus::NotInstalled) && pack == ToolPack::OpenXc7 {
        let legacy = crate::workspace::config_dir().join("openxc7");
        if validate_pack_dir(ToolPack::OpenXc7, &legacy).is_ok() {
            return PackStatus::Installed(legacy);
        }
    }
    st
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
        if p.is_dir() && validate_pack_dir(pack, &p).is_ok() {
            return PackStatus::EnvVar {
                var: pack.env_var(),
                path: p,
            };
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
    match pack {
        ToolPack::OpenXc7 => {
            if let Some(tc) = tc_root {
                if let Ok(cfg) = fs::read_to_string(tc.join("openxc7.path")) {
                    let p = PathBuf::from(cfg.trim());
                    if p.is_absolute() && validate_pack_dir(pack, &p).is_ok() {
                        return PackStatus::Linked(p);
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
                    if p.is_dir() && validate_pack_dir(pack, &p).is_ok() {
                        return PackStatus::Linked(p);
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
            if let Some((c, _)) = find_clang_and_lld_in(path_dirs) {
                if let Some(exe) = find_in_path_dirs(&c, path_dirs) {
                    return PackStatus::OnPath(exe);
                }
            }
            for gcc in ["riscv-none-elf-gcc", "riscv64-unknown-elf-gcc"] {
                if let Some(exe) = find_in_path_dirs(gcc, path_dirs) {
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
            if native_router.is_file() && native_pack.is_file() {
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
            let has_iv = bin.join(format!("iverilog{EXE_SUFFIX}")).is_file()
                && bin.join(format!("vvp{EXE_SUFFIX}")).is_file();
            let has_ghdl = bin.join(format!("ghdl{EXE_SUFFIX}")).is_file();
            (has_iv || has_ghdl).then_some(bin)
        }
        ToolPack::Programmer => {
            let bin = tc.join("bin");
            ["openFPGALoader", "iceprog", "ecpprog"]
                .iter()
                .any(|t| bin.join(format!("{t}{EXE_SUFFIX}")).is_file())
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
    if let Some(env) = env_val.filter(|v| !v.is_empty()) {
        if let Some(exe) = find_tool_in_dir(&PathBuf::from(env), name) {
            return Some(exe);
        }
    }
    if let Some(pack) = pack_dir {
        if let Some(exe) = find_tool_in_dir(&pack, name) {
            return Some(exe);
        }
    }
    if let Some(bin) = tc_bin {
        let cand = bin.join(format!("{name}{EXE_SUFFIX}"));
        if cand.is_file() {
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

    fn exe(name: &str) -> String {
        format!("{name}{EXE_SUFFIX}")
    }

    fn make_valid_dir(root: &Path, pack: ToolPack) {
        match pack {
            ToolPack::OpenXc7 => {
                touch(&root.join("bin").join(exe("nextpnr-xilinx")));
                touch(&root.join("bin").join(exe("bitread")));
                fs::create_dir_all(root.join("share/nextpnr/external/prjxray-db/artix7")).unwrap();
            }
            ToolPack::Gowin => {
                touch(&root.join("bin").join(exe("nextpnr-himbaechel")));
                touch(&root.join("bin").join(exe("gowin_pack")));
            }
            ToolPack::CycloneV => {
                touch(&root.join("bin").join(exe("nextpnr-mistral")));
            }
            ToolPack::GateMate => {
                touch(&root.join("bin").join(exe("nextpnr-himbaechel")));
                touch(&root.join("bin").join(exe("gmpack")));
            }
            ToolPack::Simulators => {
                touch(&root.join("bin").join(exe("iverilog")));
                touch(&root.join("bin").join(exe("vvp")));
                touch(&root.join("bin").join(exe("ghdl")));
            }
            ToolPack::Programmer => {
                touch(&root.join("bin").join(exe("openFPGALoader")));
            }
            ToolPack::Riscv => {
                touch(&root.join("bin").join(exe("riscv-none-elf-gcc")));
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
            unified.tool_pack(ToolPack::Gowin).unwrap().resolve_url("https://unused").unwrap(),
            "https://example.com/gowin.tar.gz"
        );
        assert!(unified.tool_pack(ToolPack::CycloneV).is_none(), "insecure http URL must be rejected");
        assert!(unified.tool_pack(ToolPack::GateMate).is_none(), "traversal filename must be rejected");
        assert!(unified.tool_pack(ToolPack::Riscv).is_none(), "non-matching OS entry must be skipped");
        assert_eq!(unified.tool_pack(ToolPack::Programmer).unwrap().size, 42);

        // 4. Version mismatch still rejected
        assert!(parse_catalog_index(r#"{"version":"0.0.0","packs":[]}"#).is_err());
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

        // Matching SHA-256 installs cleanly and becomes discoverable.
        let installed =
            install_archive_verified_in(ToolPack::CycloneV, &archive, Some(&good_sha), &packs, &reg)
                .unwrap();
        assert_eq!(installed, packs.join("cyclonev"));
        assert!(find_tool_in_dir(&installed, "nextpnr-mistral").is_some());
        assert_eq!(
            resolve_pack_source_in(ToolPack::CycloneV, &packs, &reg),
            Some(PackStatus::Installed(installed.clone()))
        );

        // Wrong pack type must be rejected (Cyclone V archive cannot install as GateMate).
        assert!(install_archive_in(ToolPack::GateMate, &archive, &packs, &reg).is_err());

        // Malicious traversal and symlink archives must be rejected by hardened extractor.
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
        link_in(ToolPack::CycloneV, &local_cv, &reg).unwrap();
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
            touch(&f);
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
            assert!(link_in(p, &empty, &reg).is_err(), "{:?} accepted empty dir", p);
        }
        assert!(!reg.exists());

        // Linking filesystem root must be refused.
        let root_path = if cfg!(windows) { Path::new(r"C:\") } else { Path::new("/") };
        assert!(validate_safe_dir(root_path).is_err());

        // Linking a valid directory for each pack persists canonical paths in packs.json.
        for p in ToolPack::ALL {
            let folder = base.join(format!("local_{}", p.id()));
            make_valid_dir(&folder, p);
            let linked = link_in(p, &folder, &reg).unwrap();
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
            link_in(p, &link_d, &reg).unwrap();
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
