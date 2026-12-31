// SPDX-License-Identifier: MPL-2.0
use crate::editor::Diagnostic;
use serde::Deserialize;
use std::collections::{HashMap, HashSet};
use std::fs;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{
    atomic::{AtomicBool, Ordering},
    mpsc::Sender,
    Arc, Mutex,
};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[allow(dead_code)]
#[derive(Clone, Debug)]
pub struct DeviceRow {
    pub family: String,
    pub device: String,
    pub aliases: Vec<String>,
    pub flow: String,
    pub nextpnr: String,
    pub yfam: String,
    pub die: String,
    pub packages: Vec<String>,
    pub status: String,
    pub build: String,
    pub check: String,
    pub formal: String,
    pub timer: String,
    pub timing_source: String,
    pub limits: String,
    pub blocked_on: String,
    /// Default speed grade (ECP5), empty when the part number carries it.
    pub speed: String,
    /// Packages this device was actually tried with here ("all" or a list).
    pub tried: String,
    /// Where the claims of this row are documented.
    pub evidence: String,
}

#[derive(Clone, Debug)]
pub struct DesignInfo {
    pub name: String,
    pub path: PathBuf,
    pub family: String,
    pub device: String,
    pub package: String,
    pub top: String,
    pub freq: f64,
    pub is_example: bool,
}

#[derive(Clone, Debug)]
pub struct DoctorItem {
    pub name: String,
    pub detail: String,
    pub ok: bool,
}

#[derive(Clone, Debug, Default)]
pub struct DoctorReport {
    pub ok: bool,
    pub items: Vec<DoctorItem>,
}

#[derive(Clone, Debug, serde::Serialize, serde::Deserialize)]
pub struct UtilItem {
    pub name: String,
    pub used: u64,
    pub total: u64,
    pub pct: u32,
}

impl UtilItem {
    pub fn percentage_label(&self) -> String {
        if self.used > 0 && self.total > 0 && self.pct == 0 {
            "<1%".into()
        } else {
            format!("{}%", self.pct)
        }
    }
}

#[derive(Clone, Debug, serde::Serialize, serde::Deserialize)]
pub struct SeedRow {
    pub seed: u32,
    #[serde(default)]
    pub routing: String,
    pub rc: String,
    pub seconds: f64,
    pub mhz: Option<f64>,
}

#[derive(Clone, Debug, serde::Serialize, serde::Deserialize)]
pub struct ArtifactInfo {
    pub name: String,
    pub size: u64,
}

/// Exit status of a build, shared with the Python CLI (bin/fpgaflow).
pub const EXIT_OK: i32 = 0;
/// A check or formal check failed, or the clock target was missed.
pub const EXIT_FAILED: i32 = 1;
/// Refused before starting: bad arguments, unknown/blocked device or package, bad sources.
pub const EXIT_REFUSED: i32 = 2;
/// Built, but a check, the formal check or timing did not run.
pub const EXIT_NOT_RUN: i32 = 3;
/// Synthesis, place & route, packing or a requested native output export failed.
pub const EXIT_BUILD_FAILED: i32 = 4;
/// Stopped by the user.
pub const EXIT_CANCELLED: i32 = 130;

/// Overall outcome of a build.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Verdict {
    /// Built, timing met (or no clock), simulation check and formal check passed.
    Verified,
    /// Built, nothing failed, but at least one check or the timing verdict did not run.
    Unverified,
    /// The build failed, timing was missed, or a check found a difference.
    Failed,
}

impl Verdict {
    pub fn label(self) -> &'static str {
        match self {
            Verdict::Verified => "Verified",
            Verdict::Unverified => "Not fully verified",
            Verdict::Failed => "Failed",
        }
    }
}

/// One hypothetical table evaluated on the same untimed route.
#[derive(Clone, Debug, serde::Serialize, serde::Deserialize)]
pub struct GowinModel {
    pub model: String,
    /// Possible relationship to this order code, for independent comparison only.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub hypothesis: Option<String>,
    pub model_mhz: f64,
    pub path_ns: f64,
    pub cells_ns: f64,
    pub routing_ns: f64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub critical_path: Option<GowinPath>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub checks: Option<GowinChecks>,
}

/// Per-model checks on a single clock. The setup limit can switch between
/// full and half cycles as the user changes the hypothetical clock.
#[derive(Clone, Debug, serde::Serialize, serde::Deserialize)]
pub struct GowinChecks {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub full_cycle_ns: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub half_cycle_ns: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub hold_slack_ns: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub hold_endpoint: Option<String>,
}

impl GowinChecks {
    pub fn setup_slack_ns(&self, mhz: f64) -> Option<f64> {
        if !mhz.is_finite() || mhz <= 0.0 {
            return None;
        }
        let period = 1000.0 / mhz;
        [self.full_cycle_ns.map(|d| period - d), self.half_cycle_ns.map(|d| period * 0.5 - d)]
            .into_iter()
            .flatten()
            .filter(|v| v.is_finite())
            .min_by(f64::total_cmp)
    }
}

#[derive(Clone, Debug, serde::Serialize, serde::Deserialize)]
pub struct GowinPath {
    pub clock: String,
    pub steps: Vec<GowinStep>,
}

#[derive(Clone, Debug, serde::Serialize, serde::Deserialize)]
pub struct GowinStep {
    pub kind: String,
    pub delay_ns: f64,
    pub from: String,
    pub to: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub net: Option<String>,
}

impl GowinPath {
    pub fn longest_step(&self) -> Option<&GowinStep> {
        self.steps.iter().max_by(|a, b| a.delay_ns.total_cmp(&b.delay_ns))
    }
}

#[allow(dead_code)]
#[derive(Clone, Debug, Default, serde::Serialize, serde::Deserialize)]
pub struct BuildReport {
    /// True only for a restored, fully verified native result.
    pub reused: bool,
    /// Synthesis was restored for a build that ran new placement trials.
    #[serde(default)]
    pub synthesis_reused: bool,
    /// Original measurements carried forward when increasing the seed budget.
    #[serde(default)]
    pub reused_seeds: Vec<u32>,
    /// The original winner and its checks were kept after running additional seeds.
    #[serde(default)]
    pub verification_reused: bool,
    /// Fresh synthesis matched the proven circuit. RTL simulation ran again.
    #[serde(default)]
    pub implementation_reused: bool,
    pub out_dir: PathBuf,
    pub build_ok: bool,
    pub part: String,
    pub device: String,
    pub sha256: String,
    pub fmax: f64,
    pub target_mhz: f64,
    pub timing_state: String,
    pub timing_source: String,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub unverified_gowin_models: Vec<GowinModel>,
    pub check_state: String,
    pub check_line: String,
    /// "pass" (proven equivalent), "fail" (counterexample found), "unproven" (inconclusive:
    /// neither proven nor disproven; the verdict is then Unverified) or "not run".
    pub formal_state: String,
    pub formal_line: String,
    pub utilization: Vec<UtilItem>,
    #[serde(default)]
    pub optimization: Option<Optimization>,
    pub seeds: Vec<SeedRow>,
    /// The actual route saved by the native engine, including tie breaks.
    #[serde(default)]
    pub selected_seed: Option<u32>,
    pub artifacts: Vec<ArtifactInfo>,
    pub prog_sram: String,
    pub prog_flash: String,
    /// Plain-English reasons behind the verdict (skipped or inconclusive steps, warnings).
    pub notes: Vec<String>,
    /// Primary bitstream, when packing succeeded.
    pub bitstream: Option<PathBuf>,
    /// Wall-clock duration of the whole build in seconds.
    pub elapsed_s: f64,
    /// Package the design was placed in.
    pub package: String,
    /// Set for an image with the live analyzer attached.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub scope: Option<ScopeBuild>,
    /// What the bitstream of a system holds.
    #[serde(default)]
    pub system: Option<crate::system::Image>,
    /// The program in the bitstream of a system: `current`, `older source` or `none`.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub program: Option<String>,
}

#[derive(Clone, Debug, Default, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub struct ScopeBuild {
    /// Name of the probe map, as reported by the device.
    pub hash: String,
    pub map: PathBuf,
    /// User ports whose pins the analyzer uses instead.
    pub taken: Vec<String>,
    pub warnings: Vec<String>,
}

impl BuildReport {
    /// For the comparison panel only. Older reports predate hypothesis labels.
    pub fn gowin_model_guidance(&self) -> &'static str {
        if self.unverified_gowin_models.iter().all(|row| row.hypothesis.is_none()) {
            "Each row assumes a different delay table."
        } else if self.part == "GW2A-LV18PG256EES" {
            "The engineering sample and C7/I6 share a speed number. Their delays may differ."
        } else if self.part.ends_with("I2") {
            "Only a typical model is known for speed 2. It cannot establish worst-case timing."
        } else {
            "The slow and typical models for speed 3 still need verification on this part."
        }
    }

    pub fn routing_summary(&self) -> String {
        if self.implementation_reused {
            format!("{} verified routes reused", self.reused_seeds.len())
        } else if self.reused_seeds.is_empty() {
            format!("{} of {} seeds routed", self.routed_seeds(), self.seeds.len())
        } else {
            let reused = self.reused_seeds.len();
            format!("{} new · {reused} reused", self.seeds.len().saturating_sub(reused))
        }
    }

    pub fn routed_seeds(&self) -> usize {
        self.seeds.iter().filter(|s| s.rc == "0").count()
    }

    pub fn frequency_caption(&self) -> String {
        if self.timing_state == "no clock" {
            return "No clocked path".into();
        }
        if self.target_mhz <= 0.0 {
            return String::new();
        }
        let target = format!("Target {:.2} MHz", self.target_mhz);
        if self.fmax > 0.0 && matches!(self.timing_state.as_str(), "met" | "missed") {
            let delta = self.fmax - self.target_mhz;
            if delta.abs() < 0.005 {
                return if delta == 0.0 { format!("{target} · on target") } else { target };
            }
            return format!("{target} · {delta:+.2} MHz");
        }
        target
    }

    pub fn verdict(&self) -> Verdict {
        if !self.build_ok
            || matches!(self.timing_state.as_str(), "missed" | "hold violation")
            || self.check_state == "fail"
            || self.formal_state == "fail"
        {
            return Verdict::Failed;
        }
        let timing_ok = self.timing_state == "met" || self.timing_state == "no clock";
        if timing_ok && self.check_state == "pass" && self.formal_state == "pass" {
            Verdict::Verified
        } else {
            Verdict::Unverified
        }
    }

    /// Process exit status matching the verdict (see the EXIT_* constants).
    pub fn exit_code(&self) -> i32 {
        match self.verdict() {
            Verdict::Verified => EXIT_OK,
            Verdict::Unverified => EXIT_NOT_RUN,
            Verdict::Failed if !self.build_ok => EXIT_BUILD_FAILED,
            Verdict::Failed => EXIT_FAILED,
        }
    }

    /// Short reasons behind the verdict: what failed when it is Failed, what did not run when it
    /// is Unverified, nothing when it is Verified.
    pub fn verdict_reasons(&self) -> Vec<String> {
        if !self.build_ok {
            return vec!["build failed".to_string()];
        }
        let failed = self.verdict() == Verdict::Failed;
        let mut r = Vec::new();
        match self.timing_state.as_str() {
            "hold violation" => r.push("hold time violation reported by nextpnr".into()),
            "missed" => r.push(format!(
                "clock target missed: {:.2} MHz < {:.2} MHz",
                self.fmax, self.target_mhz
            )),
            "met" | "no clock" => {}
            _ if !failed => r.push("no timing verdict".to_string()),
            _ => {}
        }
        for (what, state) in [("simulation check", &self.check_state), ("formal check", &self.formal_state)] {
            match state.as_str() {
                "fail" => r.push(format!("{} failed", what)),
                "pass" => {}
                "unproven" if !failed => r.push(format!("{} inconclusive", what)),
                _ if !failed => r.push(format!("{} not run", what)),
                _ => {}
            }
        }
        r
    }
}

/// Native build milestones that overlap the main stage sequence.
#[derive(Clone, Debug)]
pub enum BuildProgress {
    Seeds { finished: usize, total: usize },
    Checking { simulation: bool, formal: bool },
    ProofReady,
    Timing { state: String, mhz: f64, target: f64 },
    Simulation { state: String, line: String },
}

#[allow(clippy::large_enum_variant)]
#[derive(Clone, Debug)]
pub enum BuildEvent {
    Log(String),
    Stage(String),
    Progress(BuildProgress),
    Done(i32, Option<BuildReport>),
}

/// Family-specific build strategy, independent of the placement seed budget.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum Objective {
    #[default]
    Performance,
    Balanced,
    MinimumArea,
    Automatic,
    FastBuild,
}

impl Objective {
    pub fn supported_on(self, flow: &str) -> bool {
        match self {
            Self::Performance => true,
            Self::FastBuild => is_series7(flow) || flow == "gowin",
            Self::MinimumArea if flow == "gowin" => true,
            _ => flow == "ecp5" || is_series7(flow),
        }
    }

    pub fn device_hint(self, flow: &str) -> &'static str {
        if flow == "gowin" {
            return match self {
                Self::FastBuild => "Use a shorter synthesis pass and faster routing on eligible designs. Requires scripts/build_gowin_router.py --area. Check the final clock and LUT count.",
                Self::MinimumArea => "Map logic to four-input LUTs and place registers next to arithmetic cells to save LUTs. Requires scripts/build_gowin_router.py --area. Check timing after routing.",
                _ => "Use standard placement and choose the fastest routed seed.",
            };
        }
        self.hint_for(is_series7(flow))
    }

    pub const ALL: [Self; 5] = [Self::Performance, Self::Balanced, Self::MinimumArea, Self::Automatic, Self::FastBuild];

    pub fn key(self) -> &'static str {
        match self {
            Self::Performance => "performance",
            Self::Balanced => "balanced",
            Self::MinimumArea => "minimum-area",
            Self::Automatic => "automatic",
            Self::FastBuild => "fast-build",
        }
    }

    pub fn parse(key: &str) -> Option<Self> {
        match key.trim().to_ascii_lowercase().as_str() {
            "auto" => Some(Self::Automatic),
            "area" => Some(Self::MinimumArea),
            other => Self::ALL.into_iter().find(|mode| mode.key() == other),
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Self::Performance => "Performance",
            Self::Balanced => "Balanced",
            Self::MinimumArea => "Minimum area",
            Self::Automatic => "Automatic",
            Self::FastBuild => "Fast build",
        }
    }

    pub fn hint_for(self, artix: bool) -> &'static str {
        if artix {
            return match self {
                Self::Performance => "Build one mapping and keep its fastest placement.",
                Self::FastBuild => "Use a shorter synthesis pass and pair compatible LUTs in one mapping. Check the routed clock and area before choosing a final image.",
                Self::Balanced => "Route two mappings and prefer fewer physical LUTs when timing is met.",
                Self::Automatic => "Route three mappings and select the smallest that meets timing.",
                Self::MinimumArea => "Route four mappings, then try pairing LUTs on the best one. Prefer the fewest physical sites that meet timing.",
            };
        }
        match self {
            Self::Performance => "Use the original synthesis and keep the fastest placement.",
            Self::FastBuild => "Fast build requires a Xilinx 7-series or Gowin device.",
            Self::Balanced => "Compare standard and 5-input LUT mappings. Prefer fewer cells when timing is met.",
            Self::MinimumArea => "Search four mappings for the fewest logic cells that meet timing. May take longer.",
            Self::Automatic => "Compare three mappings. Route the smallest first and stop when it meets timing.",
        }
    }
}

#[derive(Clone, Debug, serde::Serialize, serde::Deserialize)]
pub struct MappingResult {
    pub mapping: String,
    pub cells: Option<u64>,
    pub mhz: Option<f64>,
    pub status: String,
}

#[derive(Clone, Debug, serde::Serialize, serde::Deserialize)]
pub struct Optimization {
    #[serde(default)]
    pub physical_luts: bool,
    pub objective: Objective,
    pub selected: String,
    pub trials: Vec<MappingResult>,
}

impl Optimization {
    pub fn summary(&self) -> String {
        let count = |name: &str| self.trials.iter().find(|t| t.mapping == name)?.cells;
        if self.selected.is_empty() {
            return format!("{} · No mapping routed", self.objective.label());
        }
        let mut text = format!("{} · {}", self.objective.label(), self.selected);
        if let Some(best) = count(&self.selected) {
            text.push_str(&format!(" · {best} {}", if self.physical_luts { "physical LUTs" } else { "logic cells" }));
            if let Some(base) = count("Standard").filter(|&base| base > best) {
                text.push_str(&format!(" · {} fewer ({:.1}%)", base - best, 100.0 * (base - best) as f64 / base as f64));
            }
        }
        text
    }
}

#[derive(Clone, Debug, Default)]
pub struct BuildRequest {
    pub force_rebuild: bool,
    pub root: PathBuf,
    pub wsl_distro: Option<String>,
    pub design_dir: Option<PathBuf>,
    pub custom_files: Vec<(String, String)>,
    /// Extra constraint files passed alongside a project directory (`--constraints`).
    pub extra_constraints: Vec<(String, String)>,
    pub device: String,
    pub package: String,
    pub top: String,
    pub freq: f64,
    pub objective: Objective,
    pub effort: String,
    pub seeds: u32,
    pub route_top: Option<u32>,
    pub sim: String,
    pub auto_pins: bool,
    pub allow_unconstrained: bool,
    pub no_check: bool,
    pub no_formal: bool,
    /// Attach the live analyzer. The normal image does not contain it.
    pub scope: Option<crate::scope::settings::Settings>,
    /// Give a system a program that only waits.
    pub no_program: bool,
    /// The C compiler for a system's program, instead of the first one found.
    pub compiler: Option<PathBuf>,
}

/// The nearest folder above `exe` that holds lib/devices.tsv.
fn data_folder(exe: &Path) -> Option<PathBuf> {
    exe.ancestors().skip(1).take(6).find(|dir| dir.join("lib").join("devices.tsv").is_file()).map(Path::to_path_buf)
}

/// The folder with the program's own data and tools (lib/devices.tsv, toolchain): the folder of the
/// program or one of its parents. Never the working folder. That can be a downloaded project, and
/// its device table and tools would run.
pub fn locate_repo_root() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    let found = data_folder(&exe);
    // macOS reports the link that started the program, such as ~/.local/bin/fpgaflow.
    #[cfg(not(windows))]
    let found = found.or_else(|| data_folder(&fs::canonicalize(&exe).ok()?));
    // Cargo can build outside of the checkout. A release must not search the computer that compiled it.
    #[cfg(debug_assertions)]
    let found = found.or_else(|| Path::new(env!("CARGO_MANIFEST_DIR")).parent().map(Path::to_path_buf));
    found
}

/// As `locate_repo_root`, or the folder of a program that was installed without its data.
pub fn find_repo_root() -> PathBuf {
    locate_repo_root()
        .or_else(|| std::env::current_exe().ok()?.parent().map(Path::to_path_buf))
        .unwrap_or_else(|| PathBuf::from("/"))
}

/// Replaces a file in one step, so that a full disk or a crash never leaves half of it. The new
/// file gets a random name: at a fixed one, a project could have a link that sends the text to
/// another file of the user. A link at `path` itself is replaced, not followed.
pub fn replace_file(path: &Path, data: impl AsRef<[u8]>) -> std::io::Result<()> {
    use std::hash::{BuildHasher, Hasher, RandomState};
    use std::io::Write;
    let temporary = path.with_file_name(format!(".{:016x}.new", RandomState::new().build_hasher().finish()));
    let mut file = fs::File::create_new(&temporary)?;
    let written = file.write_all(data.as_ref());
    drop(file);
    written.and_then(|_| fs::rename(&temporary, path)).inspect_err(|_| {
        let _ = fs::remove_file(&temporary);
    })
}

/// The path to write a file of the project in place. Rejects path traversal and any symlink
/// (external or dangling) that does not resolve strictly inside `project`.
pub fn project_file(project: &Path, name: &str) -> Result<PathBuf, String> {
    use std::path::Component;
    let rel = Path::new(name);
    if rel.as_os_str().is_empty()
        || rel.components().any(|c| !matches!(c, Component::Normal(_) | Component::CurDir))
    {
        return Err(format!("{name} was not saved. File paths must stay inside the project folder."));
    }
    let canon_project = fs::canonicalize(project).ok();
    let mut cur = project.to_path_buf();
    for comp in rel.components() {
        let Component::Normal(part) = comp else { continue };
        cur.push(part);
        let is_link = fs::symlink_metadata(&cur).is_ok_and(|m| m.file_type().is_symlink());
        if is_link {
            let inside = canon_project
                .as_ref()
                .and_then(|root| fs::canonicalize(&cur).ok().map(|p| p.starts_with(root)));
            if inside != Some(true) {
                return Err(format!(
                    "{name} was not saved. It is a link that leads out of the project. Replace the link with a copy of the file."
                ));
            }
        }
    }
    Ok(cur)
}

pub fn detect_wsl_distro() -> Option<String> {
    #[cfg(not(windows))]
    {
        return None;
    }
    #[cfg(windows)]
    {
        if let Ok(d) = std::env::var("FPGAFLOW_WSL_DISTRO") {
            if !d.trim().is_empty() {
                return Some(d.trim().to_string());
            }
        }
        let mut cmd = Command::new("wsl");
        cmd.args(["-l", "-q"]).creation_flags(CREATE_NO_WINDOW);
        let out = cmd.output().ok()?;
        let u16s: Vec<u16> = out
            .stdout
            .as_chunks::<2>()
            .0
            .iter()
            .map(|c| u16::from_le_bytes(*c))
            .collect();
        let text = String::from_utf16_lossy(&u16s).replace('\0', "");
        let distros: Vec<String> = text
            .lines()
            .map(|l| l.trim().to_string())
            .filter(|l| !l.is_empty())
            .collect();
        if let Some(u) = distros.iter().find(|d| d.to_lowercase().contains("ubuntu")) {
            return Some(u.clone());
        }
        distros.into_iter().next()
    }
}

pub fn gui_run_root(wsl_distro: Option<&str>) -> PathBuf {
    #[cfg(windows)]
    if let Some(d) = wsl_distro {
        let unc = PathBuf::from(format!(r"\\wsl.localhost\{}\var\tmp\fpgaflow_gui", d));
        if fs::create_dir_all(&unc).is_ok() {
            return unc;
        }
    }
    let _ = wsl_distro;
    #[cfg(windows)]
    let p = std::env::temp_dir().join("fpgaflow_gui");
    // Other users share the temporary folders of Linux and macOS, so there each user has an own one.
    #[cfg(unix)]
    let p = {
        let shared = Path::new("/var/tmp");
        let base = if shared.is_dir() { shared.to_path_buf() } else { std::env::temp_dir() };
        let own = base.join(format!("fpgaflow_gui_{}", crate::engine::user_id()));
        match crate::engine::private_dir(&own) {
            Ok(()) => own,
            Err(_) => std::env::var_os("HOME").map(PathBuf::from).unwrap_or(base).join(".fpgaflow_gui"),
        }
    };
    let _ = fs::create_dir_all(&p);
    p
}

pub fn to_tool_path(p: &Path) -> String {
    let s = p.to_string_lossy().to_string();
    #[cfg(not(windows))]
    {
        return s;
    }
    #[cfg(windows)]
    {
        if s.starts_with('/') {
            return s;
        }
        let lower = s.to_lowercase();
        if lower.starts_with(r"\\wsl.localhost\") || lower.starts_with(r"\\wsl$\") {
            let trimmed = s.trim_start_matches('\\');
            let mut parts = trimmed.splitn(3, '\\');
            let _host = parts.next();
            let _distro = parts.next();
            if let Some(rest) = parts.next() {
                return format!("/{}", rest.replace('\\', "/"));
            }
        }
        let bytes = s.as_bytes();
        if bytes.len() >= 3 && bytes[1] == b':' && (bytes[2] == b'\\' || bytes[2] == b'/') {
            let drive = (bytes[0] as char).to_ascii_lowercase();
            let rest = s[3..].replace('\\', "/");
            return format!("/mnt/{}/{}", drive, rest);
        }
        s.replace('\\', "/")
    }
}

pub fn build_tool_command(wsl_distro: Option<&str>, argv: &[String]) -> Command {
    build_tool_command_in(wsl_distro, None, argv)
}

pub fn build_tool_command_in(wsl_distro: Option<&str>, cwd: Option<&Path>, argv: &[String]) -> Command {
    #[cfg(windows)]
    {
        let mut cmd = Command::new("wsl");
        if let Some(d) = wsl_distro {
            cmd.args(["-d", d]);
        }
        if let Some(dir) = cwd {
            cmd.args(["--cd", &to_tool_path(dir)]);
        }
        // `wsl --` gives the line to a shell, which acts on characters such as $ & ( ) in a file name.
        cmd.arg("--exec").args(argv);
        cmd.creation_flags(CREATE_NO_WINDOW);
        cmd
    }
    #[cfg(not(windows))]
    {
        let _ = wsl_distro;
        let mut cmd = Command::new(&argv[0]);
        cmd.args(&argv[1..]);
        if let Some(dir) = cwd {
            cmd.current_dir(dir);
        }
        cmd
    }
}

/// Validates a VHDL entity/architecture identifier (`^[A-Za-z][A-Za-z0-9_]*$`).
pub fn valid_vhdl_identifier(s: &str) -> bool {
    let mut ch = s.chars();
    match ch.next() {
        Some(c) if c.is_ascii_alphabetic() => {}
        _ => return false,
    }
    ch.all(|c| c.is_ascii_alphanumeric() || c == '_')
}

/// Whether GHDL takes this as `--stop-time`: a number and a unit, in upper or lower case.
pub fn valid_ghdl_stop_time(s: &str) -> bool {
    let s = s.trim();
    let digits = s.bytes().take_while(|b| b.is_ascii_digit()).count();
    let unit = s[digits..].to_ascii_lowercase();
    (1..=20).contains(&digits) && matches!(unit.as_str(), "fs" | "ps" | "ns" | "us" | "ms" | "sec" | "min" | "hr")
}

/// Escapes a path string for embedding inside a Verilog `"..."` string literal.
fn verilog_escape_str(s: &str) -> String {
    s.replace('\\', "\\\\").replace('"', "\\\"")
}

/// Builds direct `argv` invocations for WSL/Linux GHDL VHDL simulation (no generated shell script).
pub fn plan_wsl_vhdl_steps(
    sim_dir: &Path,
    vhdl_files: &[PathBuf],
    tb_ent: &str,
    vcd_path: &Path,
    stop_time: &str,
) -> Result<Vec<Vec<String>>, String> {
    if !valid_vhdl_identifier(tb_ent) {
        return Err(format!("Invalid VHDL entity name '{tb_ent}'."));
    }
    let stop = stop_time.trim();
    if !valid_ghdl_stop_time(stop) {
        return Err(format!(
            "Invalid VHDL stop time '{stop}'. Use a whole number and fs, ps, ns, us, ms, sec, min or hr, such as 10us."
        ));
    }
    let sim_tool = to_tool_path(sim_dir);
    let workdir = format!("--workdir={sim_tool}");
    let mut steps = Vec::with_capacity(vhdl_files.len() + 2);
    for fp in vhdl_files {
        steps.push(vec![
            "ghdl".into(),
            "-a".into(),
            "--std=08".into(),
            workdir.clone(),
            to_tool_path(fp),
        ]);
    }
    steps.push(vec![
        "ghdl".into(),
        "-e".into(),
        "--std=08".into(),
        workdir.clone(),
        tb_ent.to_string(),
    ]);
    steps.push(vec![
        "ghdl".into(),
        "-r".into(),
        "--std=08".into(),
        workdir,
        tb_ent.to_string(),
        format!("--vcd={}", to_tool_path(vcd_path)),
        format!("--stop-time={stop}"),
    ]);
    Ok(steps)
}

/// Builds direct `argv` invocations for WSL/Linux Icarus Verilog RTL simulation (no generated shell script).
pub fn plan_wsl_rtl_steps(
    sim_dir: &Path,
    root: &Path,
    v_files: &[PathBuf],
    exe_path: &Path,
) -> Vec<Vec<String>> {
    let mut compile = vec![
        "iverilog".into(),
        "-g2012".into(),
        format!("-I{}", to_tool_path(sim_dir)),
        format!("-I{}", to_tool_path(&root.join("lib").join("fw"))),
        "-o".into(),
        to_tool_path(exe_path),
    ];
    for fp in v_files {
        compile.push(to_tool_path(fp));
    }
    let run = vec!["vvp".into(), "-n".into(), to_tool_path(exe_path)];
    vec![compile, run]
}

pub fn fpgaflow_argv(root: &Path, args: &[String]) -> Vec<String> {
    let fp = to_tool_path(&root.join("bin").join("fpgaflow"));
    let mut v = vec!["python3".to_string(), "-u".to_string(), fp];
    v.extend(args.iter().cloned());
    v
}

pub fn run_raw_capture(wsl_distro: Option<&str>, argv: &[String]) -> (i32, String) {
    let mut cmd = build_tool_command(wsl_distro, argv);
    match cmd.output() {
        Ok(o) => {
            let rc = o.status.code().unwrap_or(-1);
            let mut s = String::from_utf8_lossy(&o.stdout).to_string();
            let e = String::from_utf8_lossy(&o.stderr);
            if !e.trim().is_empty() {
                if !s.is_empty() {
                    s.push('\n');
                }
                s.push_str(&e);
            }
            (rc, s)
        }
        Err(e) => (-1, format!("Failed to invoke tool: {}", e)),
    }
}

pub fn run_capture(root: &Path, wsl_distro: Option<&str>, args: &[String]) -> (i32, String) {
    let argv = fpgaflow_argv(root, args);
    run_raw_capture(wsl_distro, &argv)
}

/// Path of the device table: $FPGAFLOW_TABLE when set (as the Python CLI), else lib/devices.tsv.
pub fn device_table_path(root: &Path) -> PathBuf {
    match std::env::var("FPGAFLOW_TABLE") {
        Ok(p) if !p.trim().is_empty() => PathBuf::from(p.trim()),
        _ => root.join("lib").join("devices.tsv"),
    }
}

/// Reads and validates the device table. Errors name the file and line.
pub fn read_devices_checked(root: &Path) -> Result<Vec<DeviceRow>, String> {
    let p = device_table_path(root);
    let own = p == root.join("lib").join("devices.tsv");
    let txt = match fs::read_to_string(&p) {
        // A program without its files, such as a macOS app moved to Applications.
        Err(e) if own && e.kind() == std::io::ErrorKind::NotFound => include_str!("../../lib/devices.tsv").into(),
        other => other.map_err(|e| format!("cannot read the device table {}: {}", p.display(), e))?,
    };
    let mut rows = parse_device_table(&txt).map_err(|e| format!("{}: {}", p.display(), e))?;
    // The Linux script has a separate family dispatcher. Do not advertise
    // native-only backends there, or augment an explicit user-supplied table.
    if own {
        rows.extend(parse_device_table(include_str!("../../lib/artix7.tsv"))?);
        rows.extend(parse_device_table(include_str!("../../lib/series7.tsv"))?);
        rows.extend(parse_device_table(include_str!("../../lib/gowin.tsv"))?);
        rows.extend(parse_device_table(include_str!("../../lib/gatemate.tsv"))?);
        rows.extend(parse_device_table(include_str!("../../lib/cyclonev.tsv"))?);
        crate::engine::lattice_parts::extend(&mut rows);
        crate::engine::synthesis::extend(&mut rows)?;
        crate::engine::vendor::extend_native(&mut rows)?;
    }
    Ok(rows)
}

/// Series-7 families use the same XDC, synthesis, placement and verification backend.
pub fn is_series7(flow: &str) -> bool {
    matches!(flow, "artix7" | "spartan7" | "kintex7" | "zynq7")
}

/// Qualified models share a checked commercial die and bond map. The two
/// grade columns are parallel lists, never an open-ended suffix substitution.
pub fn qualified_series7() -> impl Iterator<Item = [&'static str; 7]> {
    include_str!("../../lib/open_xc7_qualified.tsv").lines().skip(2).filter_map(|line| {
        let mut fields = line.split('\t');
        Some([fields.next()?, fields.next()?, fields.next()?, fields.next()?,
              fields.next()?, fields.next()?, fields.next()?])
    })
}

/// Returns routable grades and unavailable pins. Missing pins remain visible for
/// package inspection but cannot be selected in an implementation.
pub fn series7_package(device: &str, package: &str) -> Option<(&'static str, &'static str)> {
    let normalize = |grades, missing| {
        (if grades == "-" { "" } else { grades }, if missing == "-" { "" } else { missing })
    };
    if let Some(row) = qualified_series7()
        .find(|row| row[0].eq_ignore_ascii_case(device) && row[1].eq_ignore_ascii_case(package))
    {
        return Some(normalize(row[2], row[3]));
    }
    include_str!("../../lib/series7_packages.tsv").lines().find_map(|line| {
        let mut fields = line.split('\t');
        if !fields.next()?.eq_ignore_ascii_case(device) || !fields.next()?.eq_ignore_ascii_case(package) {
            return None;
        }
        Some(normalize(fields.next()?, fields.next()?))
    })
}

/// Read-only package reference. Implementation still uses the selected
/// backend's package file and electrical rules, never this index.
pub fn artix_io_banks(device: &str, package: &str) -> Vec<(&'static str, &'static str)> {
    let (device, package) = qualified_series7()
        .find(|row| row[0].eq_ignore_ascii_case(device) && row[1].eq_ignore_ascii_case(package))
        .map(|row| (row[4], row[5])).unwrap_or((device, package));
    include_str!("../../lib/artix7_io.tsv")
        .lines()
        .chain(include_str!("../../lib/series7_io.tsv").lines())
        .filter_map(|line| {
            let mut fields = line.split('\t');
            if !fields.next()?.eq_ignore_ascii_case(device) || !fields.next()?.eq_ignore_ascii_case(package) {
                return None;
            }
            Some((fields.next()?, fields.next()?))
        })
        .collect()
}

pub fn parse_device_table(txt: &str) -> Result<Vec<DeviceRow>, String> {
    let mut cols: Option<Vec<&str>> = None;
    let mut out = Vec::new();
    for (i, line) in txt.lines().enumerate() {
        let line = line.trim_end_matches('\r');
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let vals: Vec<&str> = line.split('\t').collect();
        let Some(c) = cols.as_ref() else {
            cols = Some(vals);
            continue;
        };
        if vals.len() != c.len() {
            return Err(format!("line {}: {} columns, expected {}", i + 1, vals.len(), c.len()));
        }
        let get = |name: &str| -> String {
            c.iter()
                .position(|&k| k == name)
                .and_then(|i| vals.get(i))
                .map(|&v| if v == "-" { String::new() } else { v.to_string() })
                .unwrap_or_default()
        };
        let split_csv = |s: String| -> Vec<String> {
            s.split(',')
                .map(|x| x.trim().to_string())
                .filter(|x| !x.is_empty())
                .collect()
        };
        let row = DeviceRow {
            family: get("family"),
            device: get("device"),
            aliases: split_csv(get("aliases")),
            flow: get("flow"),
            nextpnr: get("nextpnr"),
            yfam: get("yfam"),
            die: get("die"),
            packages: split_csv(get("packages")),
            status: get("status"),
            build: get("build"),
            check: get("check"),
            formal: get("formal"),
            timer: get("timer"),
            timing_source: get("timing_source"),
            limits: get("limits"),
            blocked_on: get("blocked_on"),
            speed: get("speed"),
            tried: get("tried"),
            evidence: get("evidence"),
        };
        if !matches!(row.status.as_str(), "checked" | "check-only" | "build-only" | "untried" | "blocked") {
            return Err(format!("line {}: unknown status '{}'", i + 1, row.status));
        }
        for (col, v) in [("build", &row.build), ("check", &row.check), ("formal", &row.formal), ("timer", &row.timer)] {
            if !matches!(v.as_str(), "yes" | "same" | "no") {
                return Err(format!("line {}: {} must be yes, same or no, got '{}'", i + 1, col, v));
            }
        }
        // These end up in Yosys scripts, tool options and file names.
        let names = [&row.device, &row.flow, &row.nextpnr, &row.yfam, &row.die, &row.speed];
        for v in names.into_iter().chain(&row.aliases).chain(&row.packages) {
            if v.starts_with(['-', '.']) || !v.chars().all(|c| c.is_ascii_alphanumeric() || "+-._".contains(c)) {
                return Err(format!("line {}: '{}' is not a plain name (letters, digits, + - . _)", i + 1, v));
            }
        }
        if row.status == "blocked" && row.blocked_on.is_empty() {
            return Err(format!("line {}: {} is blocked without a reason", i + 1, row.device));
        }
        out.push(row);
    }
    if out.is_empty() {
        return Err("no devices".into());
    }
    Ok(out)
}

/// The device table, or an empty list when it cannot be read (see `read_devices_checked`).
pub fn read_devices(root: &Path) -> Vec<DeviceRow> {
    read_devices_checked(root).unwrap_or_default()
}

pub fn parse_cfg(path: &Path) -> HashMap<String, String> {
    parse_cfg_text(&fs::read_to_string(path).unwrap_or_default())
}

pub fn parse_cfg_text(txt: &str) -> HashMap<String, String> {
    let mut m = HashMap::new();
    for raw in txt.lines() {
        let line = raw.split('#').next().unwrap_or("").trim();
        if let Some((k, v)) = line.split_once('=') {
            let k = k.trim();
            let v = v.trim().trim_matches('"').trim_matches('\'');
            if !k.is_empty() {
                m.insert(k.to_string(), v.to_string());
            }
        }
    }
    m
}

pub fn list_designs(root: &Path) -> Vec<DesignInfo> {
    let dir = root.join("designs");
    let Ok(rd) = fs::read_dir(dir) else {
        return Vec::new();
    };
    let mut out = Vec::new();
    for entry in rd.flatten() {
        let p = entry.path();
        if !p.is_dir() {
            continue;
        }
        let cfg_p = p.join("design.cfg");
        if !cfg_p.is_file() {
            continue;
        }
        let cfg = parse_cfg(&cfg_p);
        let name = entry.file_name().to_string_lossy().to_string();
        let low = name.to_lowercase();
        let is_example = !(low.starts_with("cov_")
            || low.starts_with("hip_")
            || low.starts_with("lm_")
            || low.starts_with("xp_")
            || low.starts_with("ebrw_")
            || low.starts_with("t_")
            || low.starts_with("p0")
            || low.starts_with("probe_"));
        let family = cfg.get("FAMILY").cloned().unwrap_or_else(|| "ice40".to_string());
        let freq = cfg
            .get("FREQ")
            .and_then(|v| v.parse::<f64>().ok())
            .unwrap_or(50.0);
        out.push(DesignInfo {
            name,
            path: p,
            family,
            device: cfg.get("DEVICE").cloned().unwrap_or_default(),
            package: cfg.get("PACKAGE").cloned().unwrap_or_default(),
            top: cfg.get("TOP").cloned().unwrap_or_default(),
            freq,
            is_example,
        });
    }
    let fam_ord = |f: &str| match f {
        "ice40" => 0,
        "ecp5" => 1,
        "machxo2" => 2,
        "nexus" => 3,
        _ => 9,
    };
    out.sort_by(|a, b| fam_ord(&a.family).cmp(&fam_ord(&b.family)).then(a.name.cmp(&b.name)));
    out
}

pub fn parse_doctor(root: &Path, wsl_distro: Option<&str>) -> DoctorReport {
    if let Some(tc) = crate::engine::NativeToolchain::detect(root) {
        return tc.doctor();
    }
    let (rc, out) = run_capture(root, wsl_distro, &["doctor".to_string()]);
    let mut items = Vec::new();
    for line in out.lines() {
        if let Some(rest) = line.strip_prefix("  ") {
            let mut parts = rest.splitn(2, char::is_whitespace);
            if let (Some(k), Some(v)) = (parts.next(), parts.next()) {
                let detail = v.trim().to_string();
                if k.is_empty() || detail.is_empty() {
                    continue;
                }
                let ok = detail == "OK"
                    || detail.contains("(ok)")
                    || (detail.starts_with('/') && !detail.contains("not installed"));
                items.push(DoctorItem {
                    name: k.to_string(),
                    detail,
                    ok,
                });
            }
        }
    }
    let fams_ok = rc == 0
        && ["ice40", "ecp5", "machxo2", "nexus"]
            .iter()
            .all(|f| items.iter().any(|i| i.name == *f && i.ok));
    DoctorReport { ok: fams_ok, items }
}

pub fn translate_constraints(
    root: &Path,
    wsl_distro: Option<&str>,
    from_fmt: &str,
    to_fmt: &str,
    text: &str,
    device: &str,
) -> (i32, String, String) {
    if crate::engine::NativeToolchain::detect(root).is_some() {
        let (ok, out, log) = crate::engine::native_translate_constraints(from_fmt, to_fmt, text);
        return (if ok { 0 } else { 2 }, out, log);
    }
    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    let tmp = gui_run_root(wsl_distro).join(format!("cons_{}", stamp));
    if fs::create_dir_all(&tmp).is_err() {
        return (-1, String::new(), "Could not create temp dir".to_string());
    }
    let in_f = tmp.join(format!("input.{}", from_fmt));
    let out_f = tmp.join(format!("output.{}", to_fmt));
    let _ = fs::write(&in_f, text.replace("\r\n", "\n"));
    let mut args = vec![
        "constraints".to_string(),
        to_tool_path(&in_f),
        "--to".to_string(),
        to_fmt.to_string(),
        "-o".to_string(),
        to_tool_path(&out_f),
    ];
    if !device.is_empty() {
        args.push("--device".to_string());
        args.push(device.to_string());
    }
    let (rc, log) = run_capture(root, wsl_distro, &args);
    let translated = fs::read_to_string(&out_f).unwrap_or_default();
    let _ = fs::remove_dir_all(&tmp);
    (rc, translated, log.trim().to_string())
}

#[derive(Deserialize, Default)]
struct FlowJson {
    #[serde(default)]
    utilization: serde_json::Value,
    #[serde(default)]
    optimization: serde_json::Value,
    #[serde(default)]
    notes: serde_json::Value,
    #[serde(default)]
    unverified_gowin_models: Vec<GowinModel>,
    #[serde(default)]
    build: String,
    #[serde(default)]
    part: String,
    #[serde(default)]
    device: String,
    #[serde(default)]
    sha256: String,
    #[serde(default)]
    timing: FlowTiming,
    #[serde(default)]
    check: FlowStep,
    #[serde(default)]
    formal: FlowStep,
}

#[derive(Deserialize, Default)]
struct FlowTiming {
    #[serde(default)]
    fmax: Option<f64>,
    #[serde(default)]
    state: String,
    #[serde(default)]
    source: String,
    #[serde(default)]
    targets: HashMap<String, f64>,
}

#[derive(Deserialize, Default)]
struct FlowStep {
    #[serde(default)]
    state: String,
    #[serde(default)]
    line: String,
    #[serde(default)]
    why: String,
}

/// The Gowin text log is emitted before the final LUT/ALU packing changes.
/// Use the selected seed's physical resource report for new and reopened runs.
pub(crate) fn gowin_utilization(bytes: &[u8]) -> Result<Vec<UtilItem>, String> {
    let data: serde_json::Value = serde_json::from_slice(bytes).map_err(|e| e.to_string())?;
    let items = data["utilization"].as_object().ok_or("Missing Gowin utilization")?;
    let mut rows = Vec::new();
    for (name, counts) in items {
        let used = counts["used"].as_u64().ok_or("Invalid Gowin used count")?;
        let total = counts["available"].as_u64().ok_or("Invalid Gowin capacity")?;
        // nextpnr also reports routing markers and DSP placeholders (e.g.
        // SPINE_SELECT, DUMMY_CELL) with no physical capacity. Preserve them
        // in the raw report only. The display needs a meaningful denominator.
        if total == 0 || (used == 0 && !matches!(name.as_str(), "DFF" | "LUT4")) {
            continue;
        }
        rows.push(UtilItem {
            name: name.clone(),
            used,
            total,
            pct: u32::try_from(u128::from(used) * 100 / u128::from(total)).unwrap_or(u32::MAX),
        });
    }
    if !rows.iter().any(|r| r.name == "LUT4") {
        return Err("Missing Gowin LUT4 capacity".to_owned());
    }
    rows.sort_by_key(|r| match r.name.as_str() {
        "LUT4" => 0,
        "DFF" => 1,
        "ALU" => 2,
        "BSRAM" => 3,
        name if name.starts_with("MULT") => 4,
        "IOB" => 5,
        _ => 6,
    });
    Ok(rows)
}

pub fn parse_utilization(best_log: &Path) -> Vec<UtilItem> {
    fs::read_to_string(best_log)
        .map(|t| parse_utilization_text(&t))
        .unwrap_or_default()
}

/// Parses one nextpnr utilisation line body, e.g. `ICESTORM_LC:     730/   1280    57%`.
fn parse_util_line(body: &str) -> Option<UtilItem> {
    let (name, stats) = body.split_once(':')?;
    let name = name.trim();
    if name.is_empty() || name.contains(char::is_whitespace) {
        return None;
    }
    let (used_s, rest) = stats.split_once('/')?;
    let used = used_s.trim().parse::<u64>().ok()?;
    let mut rest_toks = rest.split_whitespace();
    let total = rest_toks.next()?.parse::<u64>().ok()?;
    let pct = rest_toks
        .next()
        .and_then(|p| p.trim_end_matches('%').parse::<u32>().ok())
        .unwrap_or_else(|| (used * 100).checked_div(total).unwrap_or(0) as u32);
    Some(UtilItem {
        name: name.to_string(),
        used,
        total,
        pct,
    })
}

/// Resource use from a nextpnr log: the last "Device utilisation:" block (the final placement),
/// rows in log order. Rows with nothing used are dropped.
pub fn parse_utilization_text(log: &str) -> Vec<UtilItem> {
    let mut last: Vec<UtilItem> = Vec::new();
    let mut cur: Option<Vec<UtilItem>> = None;
    for line in log.lines() {
        if line.contains("Device utilisation") {
            cur = Some(Vec::new());
            continue;
        }
        let Some(list) = cur.as_mut() else { continue };
        let body = line.trim_start().strip_prefix("Info:").map(str::trim);
        match body.and_then(parse_util_line) {
            Some(item) => list.push(item),
            None => {
                // A blank "Info:" line may separate the header; anything else ends the block.
                if body == Some("") && list.is_empty() {
                    continue;
                }
                last = cur.take().unwrap_or_default();
            }
        }
    }
    if let Some(list) = cur {
        last = list;
    }
    if last.iter().all(|it| it.used == 0) {
        return last.into_iter().take(1).collect();
    }
    last.into_iter().filter(|it| it.used > 0).collect()
}

pub fn parse_seeds(seeds_txt: &Path) -> Vec<SeedRow> {
    let Ok(txt) = fs::read_to_string(seeds_txt) else {
        return Vec::new();
    };
    let mut out = Vec::new();
    for line in txt.lines() {
        let toks: Vec<&str> = line.split_whitespace().collect();
        if let Some(pos) = toks.iter().position(|&t| t == "seed") {
            if pos + 5 < toks.len() {
                let seed = toks[pos + 1].parse::<u32>().unwrap_or(0);
                let rc = toks[pos + 2].strip_prefix("rc=").unwrap_or("").to_string();
                let secs = toks[pos + 3].trim_end_matches('s').parse::<f64>().unwrap_or(0.0);
                let np = toks[pos + 4].strip_prefix("nextpnr=").and_then(|s| s.parse::<f64>().ok());
                let it = toks[pos + 5].strip_prefix("icetime=").and_then(|s| s.parse::<f64>().ok());
                out.push(SeedRow {
                    seed,
                    rc,
                    seconds: secs,
                    mhz: it.or(np),
                    routing: String::new(),
                });
            }
        }
    }
    out
}

pub fn collect_report(root: &Path, wsl_distro: Option<&str>, out_dir: &Path) -> BuildReport {
    let mut rep = BuildReport {
        out_dir: out_dir.to_path_buf(),
        ..Default::default()
    };
    if let Ok(txt) = fs::read_to_string(out_dir.join("flow.json")) {
        if let Ok(fj) = serde_json::from_str::<FlowJson>(&txt) {
            // The XC7 router log lists LUT outputs. The native summary also
            // accounts for shared physical LUTs in the winning placement.
            if fj.part.to_ascii_lowercase().starts_with("xc7") {
                rep.utilization = serde_json::from_value(fj.utilization).unwrap_or_default();
                rep.notes = serde_json::from_value(fj.notes).unwrap_or_default();
                rep.optimization = serde_json::from_value(fj.optimization).ok();
            } else if fj.device.starts_with("GW") {
                rep.utilization = fs::read(out_dir.join("route.report.json"))
                    .ok()
                    .and_then(|bytes| gowin_utilization(&bytes).ok())
                    .or_else(|| serde_json::from_value(fj.utilization).ok())
                    .unwrap_or_default();
                rep.notes = serde_json::from_value(fj.notes).unwrap_or_default();
                if fj.timing.state == "not run" && fj.timing.fmax.is_none() {
                    rep.unverified_gowin_models = fj.unverified_gowin_models;
                }
            }
            rep.build_ok = fj.build == "ok";
            rep.part = fj.part;
            rep.device = fj.device;
            rep.sha256 = fj.sha256;
            rep.fmax = fj.timing.fmax.unwrap_or(0.0);
            rep.target_mhz = fj.timing.targets.values().copied().fold(0.0, f64::max);
            rep.timing_state = fj.timing.state;
            rep.timing_source = fj.timing.source;
            rep.check_state = fj.check.state;
            rep.check_line = if !fj.check.line.is_empty() { fj.check.line } else { fj.check.why };
            rep.formal_state = fj.formal.state;
            rep.formal_line = if !fj.formal.line.is_empty() { fj.formal.line } else { fj.formal.why };
        }
    }
    if rep.utilization.is_empty() {
        rep.utilization = parse_utilization(&out_dir.join("best.log"));
    }
    rep.seeds = parse_seeds(&out_dir.join("seeds.txt"));
    if rep.fmax <= 0.0 {
        rep.fmax = rep
            .seeds
            .iter()
            .filter_map(|s| s.mhz)
            .fold(0.0, f64::max);
    }
    for name in ["design.bin", "design.asc", "design.bit", "design.fs", "design.jed", "design.config", "design.fasm"] {
        let fp = out_dir.join(name);
        if let Ok(md) = fs::metadata(&fp) {
            rep.artifacts.push(ArtifactInfo {
                name: name.to_string(),
                size: md.len(),
            });
        }
    }
    if rep.build_ok && !rep.part.to_ascii_lowercase().starts_with("xc7") {
        let tp = to_tool_path(out_dir);
        let (_, s_out) = run_capture(root, wsl_distro, &["program".to_string(), tp.clone()]);
        rep.prog_sram = s_out
            .lines()
            .find(|l| l.starts_with("  "))
            .map(|l| l.trim().to_string())
            .unwrap_or_else(|| s_out.lines().next().unwrap_or("").to_string());
        let (_, f_out) = run_capture(
            root,
            wsl_distro,
            &["program".to_string(), tp, "--flash".to_string()],
        );
        rep.prog_flash = f_out
            .lines()
            .find(|l| l.starts_with("  "))
            .map(|l| l.trim().to_string())
            .unwrap_or_else(|| f_out.lines().next().unwrap_or("").to_string());
    }
    rep
}

pub fn infer_stage(line: &str) -> Option<&'static str> {
    let lo = line.to_lowercase();
    if lo.contains("building ...") {
        Some("pnr")
    } else if lo.starts_with("bitstream:") {
        Some("timing")
    } else if lo.starts_with("timing:") {
        Some("check")
    } else if lo.starts_with("check:") {
        Some("formal")
    } else if lo.starts_with("formal:") || lo.starts_with("result:") {
        Some("done")
    } else {
        None
    }
}

pub fn spawn_build(
    req: BuildRequest,
    tx: Sender<BuildEvent>,
    repaint: impl Fn() + Send + 'static,
    cancel_flag: Arc<AtomicBool>,
    child_slot: Arc<Mutex<Option<Child>>>,
) {
    std::thread::spawn(move || {
        if let Some(tc) = crate::engine::NativeToolchain::detect(&req.root) {
            let devices = read_devices(&req.root);
            crate::engine::run_native_build(&tc, &devices, req, tx, repaint, cancel_flag, child_slot);
            return;
        }
        if req.objective != Objective::Performance {
            let _ = tx.send(BuildEvent::Log("Optimization requires the native ECP5 toolchain. Choose Performance or install the native tools.".into()));
            let _ = tx.send(BuildEvent::Done(EXIT_REFUSED, None));
            repaint();
            return;
        }
        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_millis())
            .unwrap_or(0);
        let out_dir = gui_run_root(req.wsl_distro.as_deref()).join(format!("run_{}", stamp));
        if let Err(e) = fs::create_dir_all(&out_dir) {
            let _ = tx.send(BuildEvent::Log(format!("Failed to create run dir: {}", e)));
            let _ = tx.send(BuildEvent::Done(-1, None));
            repaint();
            return;
        }

        let mut args = vec!["build".to_string()];
        if !req.custom_files.is_empty() {
            let src_dir = out_dir.join("src");
            let _ = fs::create_dir_all(&src_dir);
            for (name, content) in &req.custom_files {
                let Some(rel) = crate::engine::safe_rel_path(name) else {
                    let _ = tx.send(BuildEvent::Log(format!("Refused unsafe file name: {}", name)));
                    let _ = tx.send(BuildEvent::Done(EXIT_REFUSED, None));
                    repaint();
                    return;
                };
                let fp = src_dir.join(&rel);
                if let Some(parent) = fp.parent() {
                    let _ = fs::create_dir_all(parent);
                }
                let _ = fs::write(&fp, content.replace("\r\n", "\n"));
                let low = name.to_lowercase();
                let is_tb = low.starts_with("tb_")
                    || low.ends_with("_tb.v")
                    || low.ends_with("_tb.sv")
                    || low.ends_with("_tb.vhd")
                    || low.ends_with("_tb.vhdl");
                let is_build_input = low.ends_with(".v")
                    || low.ends_with(".sv")
                    || low.ends_with(".vhd")
                    || low.ends_with(".vhdl")
                    || low.ends_with(".pcf")
                    || low.ends_with(".lpf")
                    || low.ends_with(".pdc")
                    || low.ends_with(".sdc");
                if is_build_input && !is_tb {
                    args.push(to_tool_path(&fp));
                }
            }
        } else if let Some(ref d) = req.design_dir {
            args.push(to_tool_path(d));
        }
        if !req.extra_constraints.is_empty() {
            let cons_dir = out_dir.join("extra_cons");
            let _ = fs::create_dir_all(&cons_dir);
            for (idx, (name, content)) in req.extra_constraints.iter().enumerate() {
                let Some(rel) = crate::engine::safe_rel_path(name) else {
                    let _ = tx.send(BuildEvent::Log(format!("Refused unsafe constraint file name: {}", name)));
                    let _ = tx.send(BuildEvent::Done(EXIT_REFUSED, None));
                    repaint();
                    return;
                };
                let base = rel.file_name().unwrap_or_default().to_string_lossy();
                let fp = cons_dir.join(format!("{idx}_{base}"));
                let _ = fs::write(&fp, content.replace("\r\n", "\n"));
                args.push("--constraints".into());
                args.push(to_tool_path(&fp));
            }
        }

        if !req.device.is_empty() {
            args.push("--device".into());
            args.push(req.device.clone());
        }
        if !req.package.is_empty() {
            args.push("--package".into());
            args.push(req.package.clone());
        }
        if !req.top.trim().is_empty() {
            args.push("--top".into());
            args.push(req.top.trim().to_string());
        }
        args.push("--freq".into());
        args.push(format!("{}", req.freq));
        args.push("--effort".into());
        args.push(req.effort.clone());
        if req.seeds > 0 {
            args.push("--seeds".into());
            args.push(req.seeds.to_string());
        }
        if let Some(rt) = req.route_top {
            args.push("--route-top".into());
            args.push(rt.to_string());
        }
        args.push("--sim".into());
        args.push(req.sim.clone());
        if req.auto_pins {
            args.push("--auto-pins".into());
        }
        if req.allow_unconstrained {
            args.push("--allow-unconstrained".into());
        }
        if req.no_check {
            args.push("--no-check".into());
        } else if req.no_formal {
            args.push("--no-formal".into());
        }
        args.push("-o".into());
        args.push(to_tool_path(&out_dir));

        let argv = fpgaflow_argv(&req.root, &args);
        let mut cmd = build_tool_command(req.wsl_distro.as_deref(), &argv);
        cmd.stdout(Stdio::piped()).stderr(Stdio::piped());

        let _ = tx.send(BuildEvent::Stage("synth".into()));
        repaint();

        let child = match crate::engine::spawn_tool(&mut cmd) {
            Ok(c) => c,
            Err(e) => {
                let _ = tx.send(BuildEvent::Log(format!("Failed to start fpgaflow: {}", e)));
                let _ = tx.send(BuildEvent::Done(-1, None));
                repaint();
                return;
            }
        };

        let mut cur_stage = "synth";
        let end = pump_child(child, Some(&child_slot), Some(&cancel_flag), None, |line| {
            if let Some(st) = infer_stage(&line) {
                if st != cur_stage {
                    cur_stage = st;
                    let _ = tx.send(BuildEvent::Stage(st.to_string()));
                }
            }
            let _ = tx.send(BuildEvent::Log(line));
            repaint();
        });
        if end.cancelled {
            let _ = tx.send(BuildEvent::Log("Build cancelled.".into()));
            let _ = tx.send(BuildEvent::Done(EXIT_CANCELLED, None));
            repaint();
            return;
        }

        let rep = collect_report(&req.root, req.wsl_distro.as_deref(), &out_dir);
        let _ = tx.send(BuildEvent::Done(end.code, Some(rep)));
        repaint();
    });
}

/// How a child process ended (see `pump_child`).
struct PumpEnd {
    code: i32,
    cancelled: bool,
    timed_out: bool,
}

/// Streams the stdout and stderr lines of `child` to `on_line` until it exits. When `slot` is
/// given the child is parked there while it runs (so the GUI can kill it); the mutex is only held
/// for non-blocking calls. On cancel or timeout the child (and its process tree) is killed first,
/// then waited for.
fn pump_child(
    mut child: Child,
    slot: Option<&Arc<Mutex<Option<Child>>>>,
    cancel: Option<&Arc<AtomicBool>>,
    deadline: Option<Instant>,
    mut on_line: impl FnMut(String),
) -> PumpEnd {
    let (ltx, lrx) = std::sync::mpsc::channel::<String>();
    let mut readers = Vec::new();
    if let Some(so) = child.stdout.take() {
        let t = ltx.clone();
        readers.push(std::thread::spawn(move || {
            for l in BufReader::new(so).lines().map_while(Result::ok) {
                if t.send(l).is_err() {
                    break;
                }
            }
        }));
    }
    if let Some(se) = child.stderr.take() {
        let t = ltx.clone();
        readers.push(std::thread::spawn(move || {
            for l in BufReader::new(se).lines().map_while(Result::ok) {
                if t.send(l).is_err() {
                    break;
                }
            }
        }));
    }
    drop(ltx);

    let mut local = Some(child);
    if let Some(sl) = slot {
        if let Ok(mut g) = sl.lock() {
            *g = local.take();
        }
    }
    // Runs `f` on the child wherever it is parked; None when the GUI already took it away.
    let mut with_child = |f: &mut dyn FnMut(&mut Child) -> Option<i32>| -> Option<Option<i32>> {
        if let Some(c) = local.as_mut() {
            return Some(f(c));
        }
        let sl = slot?;
        let mut g = sl.lock().ok()?;
        g.as_mut().map(&mut *f)
    };

    let mut code: Option<i32> = None;
    let mut cancelled = false;
    let mut timed_out = false;
    let mut readers_done = false;
    let mut ended_at: Option<Instant> = None;
    loop {
        if !readers_done {
            match lrx.recv_timeout(Duration::from_millis(30)) {
                Ok(l) => on_line(l),
                Err(std::sync::mpsc::RecvTimeoutError::Timeout) => {}
                Err(std::sync::mpsc::RecvTimeoutError::Disconnected) => readers_done = true,
            }
        } else if code.is_none() {
            std::thread::sleep(Duration::from_millis(30));
        }
        if code.is_none() {
            let stop = cancel.map(|c| c.load(Ordering::Relaxed)).unwrap_or(false);
            let late = deadline.map(|d| Instant::now() >= d).unwrap_or(false);
            if stop || late {
                cancelled = stop;
                timed_out = !stop;
                let _ = with_child(&mut |c| {
                    crate::engine::kill_process_tree(c);
                    None
                });
                code = Some(if stop { EXIT_CANCELLED } else { -1 });
            } else {
                match with_child(&mut |c| match c.try_wait() {
                    Ok(Some(st)) => Some(st.code().unwrap_or(-1)),
                    Ok(None) => None,
                    Err(_) => Some(-1),
                }) {
                    Some(Some(rc)) => code = Some(rc),
                    Some(None) => {}
                    // The GUI took the child out of the slot: it was stopped from outside.
                    None => {
                        cancelled = true;
                        code = Some(EXIT_CANCELLED);
                    }
                }
            }
            if code.is_some() {
                ended_at = Some(Instant::now());
            }
        }
        if let (Some(_), Some(t)) = (code, ended_at) {
            // A grandchild may keep a pipe open: do not wait for the readers forever.
            if readers_done || t.elapsed() > Duration::from_secs(2) {
                break;
            }
        }
    }
    drop(with_child);
    // Reap the child without holding the slot's mutex while waiting.
    let parked = local
        .take()
        .or_else(|| slot.and_then(|sl| sl.lock().ok().and_then(|mut g| g.take())));
    if let Some(mut c) = parked {
        let _ = c.wait();
    }
    if readers_done {
        for r in readers {
            let _ = r.join();
        }
    }
    PumpEnd {
        code: code.unwrap_or(-1),
        cancelled,
        timed_out,
    }
}

pub fn spawn_smoke(
    root: PathBuf,
    wsl_distro: Option<String>,
    family: String,
    tx: Sender<BuildEvent>,
    repaint: impl Fn() + Send + 'static,
    cancel_flag: Arc<AtomicBool>,
    child_slot: Arc<Mutex<Option<Child>>>,
) {
    std::thread::spawn(move || {
        if let Some(tc) = crate::engine::NativeToolchain::detect(&root) {
            let (dev, pkg) = match family.as_str() {
                "ecp5" => ("LFE5U-25F", "CABGA381"),
                "machxo2" => ("LCMXO2-1200", "TQFP144"),
                "nexus" => ("LIFCL-40", "CABGA400"),
                "artix7" => ("XC7A35T", "CPG236"),
                "spartan7" => ("XC7S25", "CSGA324"),
                "kintex7" => ("XC7K70T", "FBG484"),
                "zynq7" => ("XC7Z020", "CLG400"),
                _ => ("iCE40HX1K", "tq144"),
            };
            let req = BuildRequest {
                force_rebuild: true,
                root: root.clone(),
                wsl_distro: None,
                design_dir: None,
                custom_files: vec![("counter.v".into(), crate::editor::STARTER_VERILOG.into())],
                device: dev.into(),
                package: pkg.into(),
                top: "counter".into(),
                freq: 50.0,
                objective: Objective::Performance,
                effort: "fast".into(),
                seeds: 2,
                route_top: None,
                sim: "auto".into(),
                auto_pins: true,
                allow_unconstrained: false,
                no_check: false,
                no_formal: false,
                scope: None, ..Default::default()
            };
            let devices = read_devices(&root);
            crate::engine::run_native_build(&tc, &devices, req, tx, repaint, cancel_flag, child_slot);
            return;
        }
        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_millis())
            .unwrap_or(0);
        let out_dir = gui_run_root(wsl_distro.as_deref()).join(format!("smoke_{}_{}", family, stamp));
        let smoke_sh = to_tool_path(&root.join("tests").join("smoke").join("run.sh"));
        let argv = vec![
            "bash".to_string(),
            smoke_sh,
            family,
            to_tool_path(&out_dir),
        ];
        let mut cmd = build_tool_command(wsl_distro.as_deref(), &argv);
        cmd.stdout(Stdio::piped()).stderr(Stdio::piped());
        let child = match crate::engine::spawn_tool(&mut cmd) {
            Ok(c) => c,
            Err(e) => {
                let _ = tx.send(BuildEvent::Log(format!("Failed to launch smoke: {}", e)));
                let _ = tx.send(BuildEvent::Done(-1, None));
                repaint();
                return;
            }
        };
        let end = pump_child(child, Some(&child_slot), Some(&cancel_flag), None, |line| {
            let _ = tx.send(BuildEvent::Log(line));
            repaint();
        });
        let _ = tx.send(BuildEvent::Done(end.code, None));
        repaint();
    });
}

// =========================================================================
// Live HDL Linter (iverilog -g2012 -t null  +  ghdl -s --std=08)
// =========================================================================

/// Missing tools and failed checks may produce no source diagnostics.
pub struct LintReport {
    pub diagnostics: Vec<Diagnostic>,
    pub summary: String,
    pub passed: bool,
}

impl LintReport {
    pub fn incomplete(summary: impl Into<String>) -> Self {
        Self { diagnostics: Vec::new(), summary: summary.into(), passed: false }
    }

    pub fn finish(diagnostics: Vec<Diagnostic>, checks: Vec<String>, tools_ok: bool) -> Self {
        if checks.is_empty() {
            return Self::incomplete("No Verilog or VHDL source files to check.");
        }
        let errors = diagnostics.iter().filter(|d| d.is_error).count();
        let warnings = diagnostics.len() - errors;
        let summary = format!("Lint: {} ({errors} errors, {warnings} warnings)", checks.join(", "));
        Self { diagnostics, summary, passed: tools_ok && errors == 0 }
    }
}

/// The order in which GHDL must read VHDL sources: a file comes after the files that declare the
/// packages and entities it uses. Files that do not depend on each other keep their order.
pub fn vhdl_order(sources: &[&str]) -> Vec<usize> {
    let units: Vec<_> = sources.iter().map(|text| vhdl_units(text)).collect();
    let needs: Vec<Vec<usize>> = units
        .iter()
        .map(|(declared, used)| {
            used.iter()
                .filter(|name| !declared.contains(*name))
                .filter_map(|name| units.iter().position(|(d, _)| d.contains(name)))
                .collect()
        })
        .collect();
    let mut order = Vec::with_capacity(sources.len());
    let mut placed = vec![false; sources.len()];
    while order.len() < sources.len() {
        let left = || (0..sources.len()).filter(|&i| !placed[i]);
        // Files that need each other have no valid order. GHDL then reports the missing unit.
        let next = left().find(|&i| needs[i].iter().all(|&n| placed[n])).or_else(|| left().next());
        let Some(next) = next else { break };
        placed[next] = true;
        order.push(next);
    }
    order
}

/// The library units that a VHDL source declares and those it needs from other files, in lower case.
fn vhdl_units(text: &str) -> (HashSet<String>, HashSet<String>) {
    let words = vhdl_words(text);
    let (mut declared, mut used) = (HashSet::new(), HashSet::new());
    for i in 0..words.len() {
        let word = |n: usize| words.get(i + n).map_or("", String::as_str);
        match (word(0), word(2)) {
            ("package", _) if word(1) == "body" => {
                used.insert(word(2).to_owned());
            }
            ("entity" | "package" | "context", "is") => {
                declared.insert(word(1).to_owned());
            }
            ("architecture", "of") => {
                used.insert(word(3).to_owned());
            }
            ("configuration", "of") if word(4) == "is" => {
                declared.insert(word(1).to_owned());
                used.insert(word(3).to_owned());
            }
            ("work", _) if word(1) == "." => {
                used.insert(word(2).to_owned());
            }
            _ => {}
        }
    }
    (declared, used)
}

/// Names and single punctuation characters, without comments, strings and character literals.
fn vhdl_words(text: &str) -> Vec<String> {
    let mut words = Vec::new();
    let mut rest = text;
    while let Some(c) = rest.chars().next() {
        let len = if rest.starts_with("--") {
            rest.find('\n').unwrap_or(rest.len())
        } else if rest.starts_with("/*") {
            rest.find("*/").map_or(rest.len(), |i| i + 2)
        } else if c == '"' {
            rest[1..].find(['"', '\n']).map_or(rest.len(), |i| i + 2)
        } else if c == '\'' && rest.chars().nth(2) == Some('\'') {
            rest.char_indices().nth(3).map_or(rest.len(), |(i, _)| i)
        } else if c.is_alphanumeric() || c == '_' {
            let len = rest.find(|c: char| !c.is_alphanumeric() && c != '_').unwrap_or(rest.len());
            words.push(rest[..len].to_lowercase());
            len
        } else {
            if !c.is_whitespace() {
                words.push(c.to_string());
            }
            c.len_utf8()
        };
        rest = &rest[len..];
    }
    words
}

pub fn spawn_lint(
    root: PathBuf,
    wsl_distro: Option<String>,
    files: Vec<(String, String)>,
    tx: Sender<LintReport>,
    repaint: impl Fn() + Send + 'static,
) {
    std::thread::spawn(move || {
        if let Some(tc) = crate::engine::NativeToolchain::detect(&root) {
            let res = crate::engine::run_native_lint(&tc, &root, files);
            let _ = tx.send(res);
            repaint();
            return;
        }
        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_millis())
            .unwrap_or(0);
        let work = gui_run_root(wsl_distro.as_deref()).join(format!("lint_{}", stamp));
        let _ = fs::create_dir_all(&work);

        let mut vlog_paths = Vec::new();
        let mut vhdl_paths = Vec::new();
        let sources: Vec<&str> = files.iter().map(|(_, content)| content.as_str()).collect();
        for (name, content) in vhdl_order(&sources).into_iter().map(|i| &files[i]) {
            let Some(rel) = crate::engine::safe_rel_path(name) else {
                let _ = fs::remove_dir_all(&work);
                let _ = tx.send(LintReport::incomplete(format!("Refused unsafe file name: {}", name)));
                repaint();
                return;
            };
            let fp = work.join(&rel);
            if let Some(parent) = fp.parent() {
                let _ = fs::create_dir_all(parent);
            }
            let _ = fs::write(&fp, content.replace("\r\n", "\n"));
            let low = name.to_lowercase();
            if low.ends_with(".v") || low.ends_with(".sv") {
                vlog_paths.push(to_tool_path(&fp));
            } else if low.ends_with(".vhd") || low.ends_with(".vhdl") {
                vhdl_paths.push(to_tool_path(&fp));
            }
        }

        let mut diags = Vec::new();
        let mut summary_parts = Vec::new();
        let mut tools_ok = true;

        if !vlog_paths.is_empty() {
            let mut argv = vec![
                "iverilog".to_string(),
                "-g2012".into(),
                "-Wall".into(),
                "-t".into(),
                "null".into(),
                format!("-I{}", to_tool_path(&work)),
                format!("-I{}", to_tool_path(&root.join("lib").join("fw"))),
            ];
            argv.extend(vlog_paths);
            let (rc, out) = run_raw_capture(wsl_distro.as_deref(), &argv);
            for line in out.lines() {
                if let Some(d) = parse_hdl_diag_line(line) {
                    diags.push(d);
                }
            }
            tools_ok &= rc == 0;
            summary_parts.push(if rc == 0 {
                "Verilog OK".to_string()
            } else {
                format!("Verilog rc={}", rc)
            });
        }

        if !vhdl_paths.is_empty() {
            let mut argv = vec![
                "ghdl".to_string(),
                "-s".into(),
                "--std=08".into(),
                format!("--workdir={}", to_tool_path(&work)),
            ];
            argv.extend(vhdl_paths);
            let (rc, out) = run_raw_capture(wsl_distro.as_deref(), &argv);
            for line in out.lines() {
                if let Some(d) = parse_hdl_diag_line(line) {
                    diags.push(d);
                }
            }
            tools_ok &= rc == 0;
            summary_parts.push(if rc == 0 {
                "VHDL OK".to_string()
            } else {
                format!("VHDL rc={}", rc)
            });
        }

        let _ = fs::remove_dir_all(&work);
        let _ = tx.send(LintReport::finish(diags, summary_parts, tools_ok));
        repaint();
    });
}

fn parse_hdl_diag_line(line: &str) -> Option<Diagnostic> {
    let trimmed = line.trim();
    if trimmed.is_empty() {
        return None;
    }
    // Format: /path/foo.v:12: syntax error  OR  /path/foo.vhd:14:5: error: ...
    let parts: Vec<&str> = trimmed.splitn(4, ':').collect();
    if parts.len() < 3 {
        return None;
    }
    let file_part = parts[0].trim();
    let base = Path::new(file_part)
        .file_name()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_else(|| file_part.to_string());
    let low_b = base.to_lowercase();
    if !(low_b.ends_with(".v")
        || low_b.ends_with(".sv")
        || low_b.ends_with(".vh")
        || low_b.ends_with(".vhd")
        || low_b.ends_with(".vhdl"))
    {
        return None;
    }
    let ln = parts[1].trim().parse::<usize>().ok()?;
    let (col, msg) = if parts.len() >= 4 {
        if let Ok(c) = parts[2].trim().parse::<usize>() {
            (c, parts[3].trim().to_string())
        } else {
            (1, format!("{}: {}", parts[2].trim(), parts[3].trim()))
        }
    } else {
        (1, parts[2].trim().to_string())
    };
    let ml = msg.to_lowercase();
    let is_warn = ml.contains("warning") || ml.contains("note:");
    Some(Diagnostic {
        file: base,
        line: ln,
        col,
        is_error: !is_warn,
        message: msg,
    })
}

// =========================================================================
// Full Simulation Runner (RTL / Post-PnR / Dual / Native VHDL-2008 + VCD)
// =========================================================================

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum SimMode {
    Rtl,
    PostPnr,
    Both,
    Vhdl,
}

impl SimMode {
    pub fn label(self) -> &'static str {
        match self {
            SimMode::Rtl => "RTL (iverilog)",
            SimMode::PostPnr => "Post-PnR Gate",
            SimMode::Both => "RTL + Post-PnR",
            SimMode::Vhdl => "VHDL-2008 (GHDL)",
        }
    }
}

#[derive(Clone, Debug)]
pub struct SimRequest {
    /// The C compiler for a system's program, instead of the first one found.
    pub compiler: Option<PathBuf>,
    pub root: PathBuf,
    pub wsl_distro: Option<String>,
    pub mode: SimMode,
    pub design_dir: Option<PathBuf>,
    pub build_dir: Option<PathBuf>,
    pub files: Vec<(String, String)>,
    pub custom_tb: Option<PathBuf>,
    pub vhdl_top_tb: String,
    pub vhdl_stop_time: String,
    /// Set to stop the simulation: the simulator is killed and Done carries a nonzero code.
    pub cancel: Arc<AtomicBool>,
    /// Wall-clock limit for the simulation run in seconds (0 = no limit).
    pub max_seconds: u64,
}

pub enum SimEvent {
    Log(String),
    /// Sent once before Done: true when the testbench is the user's (it may check results), false
    /// for an automatically generated stimulus-only testbench.
    SelfCheck(bool),
    Done(i32, Option<PathBuf>),
}

pub fn spawn_sim(
    req: SimRequest,
    tx: Sender<SimEvent>,
    repaint: impl Fn() + Send + 'static,
) {
    std::thread::spawn(move || {
        if let Some(tc) = crate::engine::NativeToolchain::detect(&req.root) {
            crate::engine::run_native_sim(&tc, req, tx, repaint);
            return;
        }
        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_millis())
            .unwrap_or(0);
        let sim_dir = gui_run_root(req.wsl_distro.as_deref()).join(format!("sim_{}", stamp));
        if let Err(e) = fs::create_dir_all(&sim_dir) {
            let _ = tx.send(SimEvent::Log(format!("Cannot create sim dir: {}", e)));
            let _ = tx.send(SimEvent::Done(-1, None));
            repaint();
            return;
        }
        let vcd_host = sim_dir.join("wave.vcd");
        let vcd_tool = to_tool_path(&vcd_host);

        let steps: Vec<Vec<String>> = match req.mode {
            SimMode::Vhdl => {
                let mut vhdl_files = Vec::new();
                for (name, content) in &req.files {
                    let Some(rel) = crate::engine::safe_rel_path(name) else {
                        let _ = tx.send(SimEvent::Log(format!("Refused unsafe file name: {}", name)));
                        let _ = tx.send(SimEvent::Done(EXIT_REFUSED, None));
                        repaint();
                        return;
                    };
                    let fp = sim_dir.join(&rel);
                    if let Some(parent) = fp.parent() {
                        let _ = fs::create_dir_all(parent);
                    }
                    let _ = fs::write(&fp, content.replace("\r\n", "\n"));
                    let low = name.to_lowercase();
                    if low.ends_with(".vhd") || low.ends_with(".vhdl") {
                        vhdl_files.push((name.clone(), fp));
                    }
                }
                if vhdl_files.is_empty() {
                    let _ = tx.send(SimEvent::Log(
                        "No .vhd / .vhdl files open. Open or create a VHDL entity + testbench tab first.".into(),
                    ));
                    let _ = tx.send(SimEvent::Done(EXIT_REFUSED, None));
                    repaint();
                    return;
                }
                // Detect top TB entity if not explicitly specified
                let mut tb_ent = req.vhdl_top_tb.trim().to_string();
                if tb_ent.is_empty() {
                    for (name, fp) in &vhdl_files {
                        if let Ok(txt) = fs::read_to_string(fp) {
                            let is_tb = name.to_lowercase().contains("tb");
                            for line in txt.lines() {
                                let tl = line.trim().to_lowercase();
                                if let Some(rest) = tl.strip_prefix("entity ") {
                                    if let Some(ent) = rest.split_whitespace().next() {
                                        if is_tb || tb_ent.is_empty() {
                                            tb_ent = ent.to_string();
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                if !valid_vhdl_identifier(&tb_ent) {
                    let _ = tx.send(SimEvent::Log(
                        "Could not detect a valid VHDL entity name for simulation.".into(),
                    ));
                    let _ = tx.send(SimEvent::Done(EXIT_REFUSED, None));
                    repaint();
                    return;
                }
                let stop = if req.vhdl_stop_time.trim().is_empty() {
                    "10us"
                } else {
                    req.vhdl_stop_time.trim()
                };
                // Order non-TB files first, TB files last
                vhdl_files.sort_by_key(|(n, _)| if n.to_lowercase().contains("tb") { 1 } else { 0 });
                let paths: Vec<PathBuf> = vhdl_files.into_iter().map(|(_, p)| p).collect();
                let planned = match plan_wsl_vhdl_steps(&sim_dir, &paths, &tb_ent, &vcd_host, stop) {
                    Ok(s) => s,
                    Err(e) => {
                        let _ = tx.send(SimEvent::Log(e));
                        let _ = tx.send(SimEvent::Done(EXIT_REFUSED, None));
                        repaint();
                        return;
                    }
                };
                let _ = tx.send(SimEvent::Log(format!(
                    "Simulation (GHDL, VHDL-2008): entity {}, stop time {}",
                    tb_ent, stop
                )));
                planned
            }
            SimMode::PostPnr | SimMode::Both => {
                let target_dir = req
                    .build_dir
                    .as_ref()
                    .filter(|p| p.join("flow.json").is_file())
                    .or(req.design_dir.as_ref());
                let Some(td) = target_dir else {
                    let _ = tx.send(SimEvent::Log(
                        "Post-PnR simulation requires a built project first. Run Build & Verify, then simulate Post-PnR.".into(),
                    ));
                    let _ = tx.send(SimEvent::Done(EXIT_REFUSED, None));
                    repaint();
                    return;
                };
                let mut args = vec!["sim".to_string(), to_tool_path(td)];
                if req.mode == SimMode::PostPnr {
                    args.push("--post".into());
                } else {
                    args.push("--both".into());
                }
                if let Some(ref tb) = req.custom_tb {
                    args.push("--tb".into());
                    args.push(to_tool_path(tb));
                }
                args.push("--vcd".into());
                args.push(vcd_tool.clone());
                let _ = tx.send(SimEvent::Log(format!("Running: fpgaflow {}", args.join(" "))));
                vec![fpgaflow_argv(&req.root, &args)]
            }
            SimMode::Rtl => {
                // If user has a TB tab open OR custom mode (no design_dir), run direct iverilog + vvp via argv!
                let has_tb_tab = req.custom_tb.is_some() || req.files.iter().any(|(n, _)| {
                    let l = n.to_lowercase();
                    (l.ends_with(".v") || l.ends_with(".sv")) && crate::engine::is_tb_name(&l)
                });
                if has_tb_tab || req.design_dir.is_none() {
                    let mut v_files = Vec::new();
                    for (name, content) in &req.files {
                        let Some(rel) = crate::engine::safe_rel_path(name) else {
                            let _ = tx.send(SimEvent::Log(format!("Refused unsafe file name: {}", name)));
                            let _ = tx.send(SimEvent::Done(EXIT_REFUSED, None));
                            repaint();
                            return;
                        };
                        let fp = sim_dir.join(&rel);
                        if let Some(parent) = fp.parent() {
                            let _ = fs::create_dir_all(parent);
                        }
                        let _ = fs::write(&fp, content.replace("\r\n", "\n"));
                        let l = name.to_lowercase();
                        if l.ends_with(".v") || l.ends_with(".sv") {
                            v_files.push(fp);
                        }
                    }
                    if let Some(ref tb) = req.custom_tb {
                        v_files.push(tb.clone());
                    }
                    if v_files.is_empty() {
                        let _ = tx.send(SimEvent::Log("No Verilog/SystemVerilog tabs open to simulate.".into()));
                        let _ = tx.send(SimEvent::Done(EXIT_REFUSED, None));
                        repaint();
                        return;
                    }
                    // Inject auto-VCD dumper unless user testbench already specifies $dumpfile
                    let has_dump = req.files.iter().any(|(_, c)| c.contains("$dumpfile"))
                        || req.custom_tb.as_ref().and_then(|p| fs::read_to_string(p).ok()).is_some_and(|c| c.contains("$dumpfile"));
                    if !has_dump {
                        let dumper = sim_dir.join("__vcd_dump.v");
                        let _ = fs::write(
                            &dumper,
                            format!(
                                "module __fpgaflow_vcd_dump;\n  initial begin\n    $dumpfile(\"{}\");\n    $dumpvars(0);\n  end\nendmodule\n",
                                verilog_escape_str(&vcd_tool)
                            ),
                        );
                        v_files.push(dumper);
                    }
                    let exe_path = sim_dir.join("sim.vvp");
                    let _ = tx.send(SimEvent::Log("Simulation (Icarus Verilog): RTL".into()));
                    plan_wsl_rtl_steps(&sim_dir, &req.root, &v_files, &exe_path)
                } else {
                    // Project directory with design.cfg: use fpgaflow sim (auto-generates stimulus TB + VCD!)
                    let td = req
                        .build_dir
                        .as_ref()
                        .filter(|p| p.join("flow.json").is_file())
                        .unwrap_or_else(|| req.design_dir.as_ref().unwrap());
                    let mut args = vec!["sim".to_string(), to_tool_path(td)];
                    if let Some(ref tb) = req.custom_tb {
                        args.push("--tb".into());
                        args.push(to_tool_path(tb));
                    }
                    args.push("--vcd".into());
                    args.push(vcd_tool.clone());
                    let _ = tx.send(SimEvent::Log(format!("Running: fpgaflow {}", args.join(" "))));
                    vec![fpgaflow_argv(&req.root, &args)]
                }
            }
        };

        let user_tb = req.custom_tb.is_some()
            || req.mode == SimMode::Vhdl
            || req.files.iter().any(|(n, _)| {
                let l = n.to_lowercase();
                l.starts_with("tb_") || l.contains("_tb.")
            });
        let deadline = (req.max_seconds > 0).then(|| Instant::now() + Duration::from_secs(req.max_seconds));
        let mut rc = 0;
        for step_argv in &steps {
            let mut cmd = build_tool_command_in(req.wsl_distro.as_deref(), Some(&sim_dir), step_argv);
            cmd.stdout(Stdio::piped()).stderr(Stdio::piped());
            let child = match crate::engine::spawn_tool(&mut cmd) {
                Ok(c) => c,
                Err(e) => {
                    let _ = tx.send(SimEvent::Log(format!("Failed to start simulator: {}", e)));
                    let _ = tx.send(SimEvent::SelfCheck(user_tb));
                    let _ = tx.send(SimEvent::Done(-1, None));
                    repaint();
                    return;
                }
            };
            let end = pump_child(child, None, Some(&req.cancel), deadline, |line| {
                let _ = tx.send(SimEvent::Log(line));
                repaint();
            });
            rc = if end.cancelled {
                let _ = tx.send(SimEvent::Log("Simulation cancelled.".into()));
                EXIT_CANCELLED
            } else if end.timed_out {
                let _ = tx.send(SimEvent::Log(format!(
                    "Simulation stopped: no $finish within {} s.",
                    req.max_seconds
                )));
                124
            } else {
                end.code
            };
            if rc != 0 {
                break;
            }
        }
        let _ = tx.send(SimEvent::SelfCheck(user_tb));

        // Locate generated VCD file (wave.vcd or any *.vcd in sim_dir)
        let mut found_vcd = if vcd_host.is_file() {
            Some(vcd_host)
        } else {
            None
        };
        if found_vcd.is_none() {
            if let Ok(rd) = fs::read_dir(&sim_dir) {
                for e in rd.flatten() {
                    let p = e.path();
                    if p.extension()
                        .map(|x| x.to_string_lossy().eq_ignore_ascii_case("vcd"))
                        .unwrap_or(false)
                    {
                        found_vcd = Some(p);
                        break;
                    }
                }
            }
        }
        let _ = tx.send(SimEvent::Done(rc, found_vcd));
        repaint();
    });
}

#[cfg(test)]
mod security_tests {
    use super::*;

    #[test]
    fn vhdl_identifier_and_stop_time_validation_blocks_injection() {
        assert!(valid_vhdl_identifier("tb_counter"));
        assert!(valid_vhdl_identifier("Top1"));
        for bad in [
            "",
            "1bad",
            "_lead",
            "x';touch${IFS}/tmp/rce;#",
            "tb;id",
            "tb$(whoami)",
            "tb`id`",
            "tb name",
        ] {
            assert!(!valid_vhdl_identifier(bad), "accepted invalid VHDL identifier: {bad}");
        }

        for good in ["10us", "500ns", "1ms", "2sec", "100ps", "1fs", "5min", "1hr", "10US", "100NS", " 1Sec "] {
            assert!(valid_ghdl_stop_time(good), "rejected valid stop time: {good}");
        }
        for bad in [
            "",
            "10",
            "us",
            "10us; calc.exe",
            "10us --vcd=/tmp/pwn",
            "10us\nid",
            "-5ns",
            "10ks",
            // GHDL calls it sec.
            "1s",
        ] {
            assert!(!valid_ghdl_stop_time(bad), "accepted invalid stop time: {bad}");
        }
    }

    #[test]
    fn wsl_sim_plans_invoke_tools_directly_without_bash() {
        let dir = Path::new("C:/O'Brien's_lab/sim_1");
        let vhd = dir.join("my'design.vhd");
        let vcd = dir.join("wave.vcd");
        let steps = plan_wsl_vhdl_steps(dir, &[vhd], "tb_demo", &vcd, "25us").unwrap();
        assert_eq!(steps.len(), 3);
        assert!(steps.iter().all(|s| s[0] == "ghdl"));
        assert!(steps.iter().all(|s| s[0] != "bash"));
        assert!(steps[2].contains(&"--stop-time=25us".to_string()));

        assert!(plan_wsl_vhdl_steps(dir, &[], "x';touch /tmp/pwn;#", &vcd, "10us").is_err());
        assert!(plan_wsl_vhdl_steps(dir, &[], "tb_demo", &vcd, "10us; id").is_err());

        let rtl = plan_wsl_rtl_steps(dir, Path::new("C:/O'Brien's_lab"), &[dir.join("a'b.v")], &dir.join("sim.vvp"));
        assert_eq!(rtl.len(), 2);
        assert_eq!(rtl[0][0], "iverilog");
        assert_eq!(rtl[1][0], "vvp");
        assert_eq!(verilog_escape_str("a\"b\\c"), "a\\\"b\\\\c");
        // Without --exec a shell reads the names: uart(1).v is a syntax error and $(..) runs.
        #[cfg(windows)]
        {
            let cmd = build_tool_command_in(Some("Ubuntu"), Some(dir), &rtl[1]);
            let args = cmd.get_args().map(|a| a.to_string_lossy().into_owned()).collect::<Vec<_>>();
            assert_eq!(args[..4], ["-d", "Ubuntu", "--cd", "/mnt/c/O'Brien's_lab/sim_1"]);
            assert_eq!(args[4..], ["--exec", "vvp", "-n", "/mnt/c/O'Brien's_lab/sim_1/sim.vvp"]);
        }
    }

    #[test]
    fn device_table_names_cannot_carry_commands() {
        let table = include_str!("../../lib/devices.tsv");
        let header: Vec<&str> = table.lines().find(|l| !l.starts_with('#')).unwrap().split('\t').collect();
        let row: Vec<&str> = table.lines().find(|l| l.contains("\tLCMXO2-1200\t")).unwrap().split('\t').collect();
        let parse = |column: &str, value: &str| {
            let mut row = row.clone();
            row[header.iter().position(|h| *h == column).unwrap()] = value;
            parse_device_table(&format!("{}\n{}\n", header.join("\t"), row.join("\t")))
        };
        assert_eq!(parse("yfam", "xo2").unwrap()[0].yfam, "xo2");
        for column in ["device", "aliases", "flow", "nextpnr", "yfam", "die", "packages", "speed"] {
            for bad in ["xo2; exec -- calc", "--run=x.py", "../../x", "a\"b", "a`b", "x y", "$(id)", "a\\b"] {
                assert!(parse(column, bad).unwrap_err().contains("plain name"), "{column}: {bad}");
            }
        }
    }

    #[test]
    fn the_data_folder_belongs_to_the_program() {
        let base = std::env::temp_dir().join(format!("fpgaflow_data_folder_{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let table = |dir: &str| {
            fs::create_dir_all(base.join(dir).join("lib")).unwrap();
            fs::write(base.join(dir).join("lib/devices.tsv"), "").unwrap();
        };
        let find = |exe: &str| data_folder(&base.join(exe)).map(|p| p.strip_prefix(&base).unwrap().to_string_lossy().replace('\\', "/"));
        table("repo");
        table("repo/dist/app");
        for (exe, folder) in [
            ("repo/dist/app/fpgaflow", "repo/dist/app"),
            ("repo/dist/app/toolchain/bin/fpgaflow", "repo/dist/app"),
            ("repo/gui/target/x86_64-pc-windows-gnu/release/fpgaflow", "repo"),
            // macOS: the command line program is a link into the app.
            ("repo/dist/app/LogicRook Studio.app/Contents/Resources/toolchain/bin/fpgaflow", "repo/dist/app"),
        ] {
            assert_eq!(find(exe).as_deref(), Some(folder), "{exe}");
        }
        assert_eq!(find("bin/fpgaflow"), None);
        assert!(read_devices_checked(&base.join("bin")).unwrap().iter().any(|d| d.device == "LCMXO2-1200"), "the built-in table");
        fs::remove_dir_all(&base).unwrap();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn vhdl_files_follow_the_units_they_use() {
        let bench = "entity a_tb is end;\narchitecture sim of a_tb is begin\n  dut : Entity WORK.top port map (q); -- work.unused\nend;";
        let top = "use work.sizes.all;\nentity top is end entity top;\narchitecture rtl of top is\n  component leaf is port (a : in bit); end component;\n\
            begin u : leaf port map ('1'); assert false report \"use work.bench -- \" & bit'image('0'); end;";
        let body = "package body sizes is end;";
        let sizes = "/* work.a_tb */ package sizes is constant w : natural := 8; end package;";
        let leaf = "entity leaf is port (a : in bit); end;";
        let rtl = "architecture rtl of leaf is begin end;";
        let order = |sources: &[&str]| vhdl_order(sources);
        assert_eq!(order(&[bench, top, body, sizes]), [3, 1, 0, 2]);
        assert_eq!(order(&[rtl, leaf]), [1, 0]);
        // A valid order stays as it is, also if the files do not depend on each other.
        assert_eq!(order(&[leaf, sizes, rtl, body, top, bench]), [0, 1, 2, 3, 4, 5]);
        // No order suits files that need each other.
        assert_eq!(order(&["entity a is end; use work.b.all;", "package b is end; use work.a;", leaf]), [2, 0, 1]);
        assert_eq!(order(&[]), [0usize; 0]);
        assert_eq!(order(&["\"open string", "/* open comment", "'"]), [0, 1, 2]);
    }
}
