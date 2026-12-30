// SPDX-License-Identifier: MPL-2.0
//! Project workspace services: persistent settings, build history, the new-project wizard
//! (board presets + self-checking templates), example projects, project configuration,
//! report export and device programming.

use crate::analysis::AnalysisView;
use crate::core::{BuildReport, DeviceRow};
use crate::theme::{self, icon, pal, ThemeMode};
use eframe::egui;
use egui::{RichText, Vec2};
use serde::{Deserialize, Serialize};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{mpsc::Sender, OnceLock};
use std::time::{SystemTime, UNIX_EPOCH};

#[cfg(windows)]
use std::os::windows::process::CommandExt;
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

pub const APP_VERSION: &str = env!("CARGO_PKG_VERSION");

// =========================================================================
// Settings & build history
// =========================================================================

#[derive(Clone, Debug, Serialize, Deserialize, Default)]
#[serde(default)]
pub struct BuildHistoryEntry {
    pub id: u64,
    pub timestamp: String,
    pub unix_secs: u64,
    pub project: String,
    pub device: String,
    pub package: String,
    pub fmax: f64,
    pub target_mhz: f64,
    pub luts: u64,
    pub ffs: u64,
    pub brams: u64,
    pub dsps: u64,
    pub elapsed_s: f32,
    pub build_ok: bool,
    pub timing_state: String,
    pub check_state: String,
    pub formal_state: String,
    pub sha256: String,
    pub out_dir: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct StudioSettings {
    pub recent_projects: Vec<String>,
    pub last_project: Option<String>,
    pub projects_dir: String,
    pub effort: String,
    pub editor_font_size: f32,
    pub wrap_editor: bool,
    pub theme: ThemeMode,
    pub high_pane_contrast: bool,
    pub ui_scale: f32,
    pub show_files_panel: bool,
    pub show_flow_panel: bool,
    pub show_console: bool,
    pub wrap_console: bool,
    pub build_history: Vec<BuildHistoryEntry>,
    /// The C compiler for systems, instead of the first one found.
    pub riscv_compiler: Option<PathBuf>,
    /// The file these settings came from. Without one nothing is saved, so a test cannot replace the user's settings.
    #[serde(skip)]
    file: Option<PathBuf>,
}

impl Default for StudioSettings {
    fn default() -> Self {
        Self {
            recent_projects: Vec::new(),
            last_project: None,
            projects_dir: default_projects_dir().to_string_lossy().to_string(),
            effort: "default".into(),
            editor_font_size: 13.5,
            wrap_editor: false,
            theme: ThemeMode::Dark,
            high_pane_contrast: true,
            ui_scale: 1.0,
            show_files_panel: true,
            show_flow_panel: true,
            show_console: false,
            wrap_console: true,
            build_history: Vec::new(),
            riscv_compiler: None,
            file: None,
        }
    }
}

fn home_dir() -> PathBuf {
    std::env::var_os("USERPROFILE")
        .or_else(|| std::env::var_os("HOME"))
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."))
}

/// `Documents/FPGAFlow Projects` (or `~/FPGAFlow Projects` when there is no Documents folder).
pub fn default_projects_dir() -> PathBuf {
    let home = home_dir();
    let docs = home.join("Documents");
    if docs.is_dir() {
        docs.join("FPGAFlow Projects")
    } else {
        home.join("FPGAFlow Projects")
    }
}

/// Per-user configuration directory.
pub fn config_dir() -> PathBuf {
    #[cfg(windows)]
    if let Some(app) = std::env::var_os("APPDATA") {
        return PathBuf::from(app).join("FPGAFlow Studio");
    }
    #[cfg(target_os = "macos")]
    {
        return home_dir().join("Library/Application Support/FPGAFlow Studio");
    }
    #[allow(unreachable_code)]
    {
        if let Some(x) = std::env::var_os("XDG_CONFIG_HOME") {
            return PathBuf::from(x).join("fpgaflow-studio");
        }
        home_dir().join(".config").join("fpgaflow-studio")
    }
}

pub fn settings_path() -> PathBuf {
    config_dir().join("settings.json")
}

impl StudioSettings {
    pub fn load() -> Self {
        Self::load_from(&settings_path())
    }

    fn load_from(path: &Path) -> Self {
        Self { file: Some(path.into()), ..Self::read(path) }
    }

    fn read(path: &Path) -> Self {
        if let Ok(txt) = fs::read_to_string(path) {
            if let Ok(s) = serde_json::from_str::<Self>(&txt) {
                return s.sanitized();
            }
        }
        // Migrate recent projects from the legacy settings file, if any.
        let mut s = Self::default();
        if let Ok(txt) = fs::read_to_string(home_dir().join(".fpgaflow_studio.json")) {
            if let Ok(v) = serde_json::from_str::<serde_json::Value>(&txt) {
                if let Some(arr) = v.get("recent_projects").and_then(|a| a.as_array()) {
                    s.recent_projects = arr
                        .iter()
                        .filter_map(|x| x.as_str().map(str::to_string))
                        .collect();
                }
            }
        }
        s
    }

    fn sanitized(mut self) -> Self {
        self.ui_scale = self.ui_scale.clamp(0.8, 1.6);
        self.editor_font_size = self.editor_font_size.clamp(9.0, 24.0);
        if !["fast", "default", "high"].contains(&self.effort.as_str()) {
            self.effort = "default".into();
        }
        if self.projects_dir.trim().is_empty() {
            self.projects_dir = default_projects_dir().to_string_lossy().to_string();
        }
        self
    }

    /// Atomic save (write a temporary file, then rename over the old one).
    pub fn save(&self) {
        let Some(p) = &self.file else { return };
        if let Some(dir) = p.parent() {
            let _ = fs::create_dir_all(dir);
        }
        if let Ok(txt) = serde_json::to_string_pretty(self) {
            let tmp = p.with_extension("json.tmp");
            if fs::write(&tmp, txt).is_ok() && fs::rename(&tmp, p).is_err() {
                let _ = fs::remove_file(p);
                let _ = fs::rename(&tmp, p);
            }
        }
    }

    pub fn push_recent(&mut self, dir: &Path) {
        let s = dir.to_string_lossy().to_string();
        if s.is_empty() {
            return;
        }
        self.recent_projects.retain(|x| !x.eq_ignore_ascii_case(&s));
        self.recent_projects.insert(0, s.clone());
        self.recent_projects.truncate(12);
        self.last_project = Some(s);
        self.save();
    }

    pub fn forget_recent(&mut self, dir: &str) {
        self.recent_projects.retain(|x| x != dir);
        if self.last_project.as_deref() == Some(dir) {
            self.last_project = None;
        }
        self.save();
    }

    pub fn record_build(&mut self, project: &str, rep: &BuildReport, elapsed_s: f32) {
        let r = summarize_resources(rep);
        let secs = now_secs();
        let id = self.build_history.first().map(|h| h.id + 1).unwrap_or(1);
        self.build_history.insert(
            0,
            BuildHistoryEntry {
                id,
                timestamp: format_utc_compact(secs),
                unix_secs: secs,
                project: project.to_string(),
                device: rep.device.clone(),
                package: rep.package.clone(),
                fmax: rep.fmax,
                target_mhz: rep.target_mhz,
                luts: r.luts,
                ffs: r.ffs,
                brams: r.brams,
                dsps: r.dsps,
                elapsed_s,
                build_ok: rep.build_ok,
                timing_state: rep.timing_state.clone(),
                check_state: rep.check_state.clone(),
                formal_state: rep.formal_state.clone(),
                sha256: rep.sha256.clone(),
                out_dir: rep.out_dir.to_string_lossy().to_string(),
            },
        );
        self.build_history.truncate(50);
        self.save();
    }
}

#[derive(Default, Clone, Copy, Debug)]
pub struct ResourceSummary {
    pub luts: u64,
    pub logic_total: u64,
    pub logic_pct: u32,
    pub ffs: u64,
    pub brams: u64,
    pub dsps: u64,
}

/// Map family-specific nextpnr resource names onto LUT / FF / RAM / DSP counts.
pub fn summarize_resources(rep: &BuildReport) -> ResourceSummary {
    let mut s = ResourceSummary::default();
    for u in &rep.utilization {
        let k = u.name.to_uppercase();
        if k.contains("LC") || k.contains("LUT") || (k.contains("SLICE") && !k.contains("FF")) || k.contains("OXIDE_COMB") || k.contains("COMB") {
            // Keep the capacity and percentage with their logic resource.
            // I/O or register counts can coincide with the number of LUTs.
            if u.used > s.luts || (u.used == s.luts && s.logic_total == 0) {
                s.luts = u.used;
                s.logic_total = u.total;
                s.logic_pct = u.pct;
            }
        } else if k.contains("FF") || k.contains("DFF") {
            s.ffs = s.ffs.max(u.used);
        } else if k.contains("RAM") || k.contains("EBR") || k.contains("DP16") {
            s.brams = s.brams.max(u.used);
        } else if k.contains("DSP") || k.contains("MAC") || k.contains("MULT") {
            s.dsps = s.dsps.max(u.used);
        }
    }
    s
}

pub fn now_secs() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

/// Only wake an idle window when the visible age will change.
pub fn relative_time(ctx: &egui::Context, unix_secs: u64) -> String {
    if unix_secs == 0 {
        return String::new();
    }
    let (text, delay) = age_label(now_secs().saturating_sub(unix_secs));
    ctx.request_repaint_after(std::time::Duration::from_secs(delay));
    text
}

fn age_label(age: u64) -> (String, u64) {
    let (label, unit) = match age {
        0..=59 => ("just now".into(), 60),
        60..=3599 => (format!("{} min ago", age / 60), 60),
        3600..=86_399 => (format!("{} h ago", age / 3600), 3600),
        86_400..=172_799 => ("1 day ago".into(), 86_400),
        _ => (format!("{} days ago", age / 86_400), 86_400),
    };
    (label, unit - age % unit)
}

pub fn format_utc_compact(unix_secs: u64) -> String {
    // Civil date from a Unix timestamp (Howard Hinnant's algorithm).
    let days = (unix_secs / 86_400) as i64;
    let rem = unix_secs % 86_400;
    let (hh, mm) = (rem / 3600, (rem % 3600) / 60);
    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = (z - era * 146_097) as u64;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146_096) / 365;
    let y = yoe as i64 + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let yr = if m <= 2 { y + 1 } else { y };
    format!("{:04}-{:02}-{:02} {:02}:{:02} UTC", yr, m, d, hh, mm)
}

// =========================================================================
// Project configuration (design.cfg)
// =========================================================================

/// Update or add KEY=VALUE lines in `design.cfg`, preserving comments and other keys. An empty value removes the
/// line, because the scripts refuse a key without a value.
pub fn write_project_cfg(dir: &Path, updates: &[(&str, String)]) -> Result<(), String> {
    let path = crate::core::project_file(dir, "design.cfg")?;
    let old = fs::read_to_string(&path).unwrap_or_default();
    let mut lines: Vec<String> = old.lines().map(str::to_string).collect();
    for (key, val) in updates {
        if val.is_empty() {
            lines.retain(|l| {
                let t = l.trim_start();
                t.starts_with('#') || t.split_once('=').is_none_or(|(k, _)| !k.trim().eq_ignore_ascii_case(key))
            });
            continue;
        }
        let mut found = false;
        for l in lines.iter_mut() {
            let t = l.trim_start();
            if t.starts_with('#') {
                continue;
            }
            if let Some((k, _)) = t.split_once('=') {
                if k.trim().eq_ignore_ascii_case(key) {
                    *l = format!("{}={}", key, val);
                    found = true;
                }
            }
        }
        if !found {
            lines.push(format!("{}={}", key, val));
        }
    }
    let mut out = lines.join("\n");
    out.push('\n');
    if out.trim() == old.trim() {
        return Ok(());
    }
    fs::write(&path, out).map_err(|e| format!("Cannot save design.cfg: {e}"))
}

/// Constraint file extension used by a family.
pub fn constraints_ext(flow: &str) -> &'static str {
    match flow {
        "ice40" => "pcf",
        "nexus" => "pdc",
        "cyclonev" => "qsf",
        "gatemate" => "ccf",
        "gowin" => "cst",
        "artix7" | "spartan7" | "kintex7" | "zynq7" => "xdc",
        _ => "lpf",
    }
}

/// First constraints file in the project directory, if any.
pub fn find_constraints_file(dir: &Path) -> Option<String> {
    let mut v: Vec<String> = fs::read_dir(dir)
        .ok()?
        .flatten()
        .filter_map(|e| {
            let n = e.file_name().to_string_lossy().to_string();
            let lo = n.to_lowercase();
            lo.rsplit_once('.').is_some_and(|(_, ext)| matches!(ext, "pcf" | "lpf" | "pdc" | "xdc" | "cst" | "qsf" | "ccf")).then_some(n)
        })
        .collect();
    v.sort();
    v.into_iter().next()
}

/// Validate a user-supplied file name: a bare name with no path components.
pub fn safe_file_name(name: &str) -> Option<String> {
    let n = name.trim();
    if n.is_empty()
        || n.contains('/')
        || n.contains('\\')
        || n.contains(':')
        || n == "."
        || n == ".."
        || n.starts_with('.')
    {
        return None;
    }
    Some(n.to_string())
}

// =========================================================================
// Board presets (pinouts checked against the litex-boards platform files)
// =========================================================================

#[derive(Clone, Copy, Debug)]
pub struct BoardPreset {
    pub id: &'static str,
    pub board: &'static str,
    pub source: &'static str,
    pub name: &'static str,
    pub flow: &'static str,
    pub device: &'static str,
    pub package: &'static str,
    pub clk_mhz: f64,
    pub clk_pin: &'static str,
    pub clk_n: Option<&'static str>,
    pub uart_io: &'static str,
    /// I/O standard of the clock input (LVDS on the Versa board).
    pub clk_iostd: &'static str,
    pub leds: &'static str,
    pub led_active_low: bool,
    pub led_iostd: &'static str,
    pub uart_tx: Option<&'static str>,
    /// Known only for boards whose receive pin was checked against the cited source.
    pub uart_rx: Option<&'static str>,
    pub summary: &'static str,
}

/// Shared by the CLI and the New Project wizard. Physical presets require a
/// complete clock and LED mapping. Community survey entries live separately.
pub static BOARD_PRESETS: std::sync::LazyLock<Vec<BoardPreset>> =
    std::sync::LazyLock::new(|| parse_boards(include_str!("../../lib/boards.tsv")));

/// These panels must never enter the hardware project or device list.
static SIMULATION_PRESETS: std::sync::LazyLock<Vec<BoardPreset>> =
    std::sync::LazyLock::new(|| parse_boards(include_str!("../../lib/virtual_boards.tsv")));

pub fn virtual_boards() -> impl Iterator<Item = &'static BoardPreset> {
    BOARD_PRESETS.iter().chain(SIMULATION_PRESETS.iter())
}

fn parse_boards(data: &'static str) -> Vec<BoardPreset> {
    data.lines().skip(1).map(|line| {
        let fields = line.split('\t').collect::<Vec<_>>();
        let [id, board, name, flow, device, package, mhz, clk_pin, clk_iostd, leds,
            low, led_iostd, tx, summary, source, clk_n, uart_io, rx] = fields.as_slice() else {
            panic!("Invalid embedded board definition: {line}");
        };
        BoardPreset {
            id, board, name, flow, device, package, clk_mhz: mhz.parse().expect("board clock"),
            clk_pin, clk_n: (*clk_n != "-").then_some(*clk_n), uart_io,
            clk_iostd, leds, led_active_low: *low == "1", led_iostd,
            uart_tx: (*tx != "-").then_some(*tx), uart_rx: (*rx != "-").then_some(*rx), summary, source,
        }
    }).collect()
}

pub fn popular_boards() -> impl Iterator<Item = (&'static str, &'static str, &'static str)> {
    include_str!("../../lib/board_survey.tsv").lines().skip(1).take(50).map(|row| {
        let mut fields = row.split('\t');
        (fields.next().unwrap(), fields.next().unwrap(), fields.next().unwrap())
    })
}

impl BoardPreset {
    fn matches(&self, query: &str) -> bool {
        let fields = format!("{} {} {} {} {} {} {}", self.id, self.board, self.name,
            self.device, self.package, self.flow, self.summary).to_lowercase();
        query.to_lowercase().split_whitespace().all(|s| fields.contains(s))
    }

    pub fn target(self) -> TargetSpec {
        TargetSpec {
            flow: self.flow.into(), device: self.device.into(), package: self.package.into(),
            clk_mhz: self.clk_mhz, board: Some(self),
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum ProjectTemplate {
    Blinky,
    Counter,
    Pwm,
    UartHello,
    Empty,
}

impl ProjectTemplate {
    pub const ALL: [ProjectTemplate; 5] = [
        ProjectTemplate::Blinky,
        ProjectTemplate::Counter,
        ProjectTemplate::Pwm,
        ProjectTemplate::UartHello,
        ProjectTemplate::Empty,
    ];

    pub fn label(self) -> &'static str {
        match self {
            Self::Blinky => "Blinky",
            Self::Counter => "Binary counter",
            Self::Pwm => "Breathing LED (PWM)",
            Self::UartHello => "UART \"Hello\"",
            Self::Empty => "Empty design",
        }
    }

    pub fn description(self) -> &'static str {
        match self {
            Self::Blinky => "Blinks the LEDs. Self-checking testbench included.",
            Self::Counter => "Shows a binary count on the LEDs. Self-checking testbench included.",
            Self::Pwm => "Fades an LED in and out. Self-checking testbench included.",
            Self::UartHello => "Sends \"Hello\" at 115200 baud. Testbench decodes the line.",
            Self::Empty => "Top-level module with a clock input and LED outputs.",
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum ProjectLang {
    Verilog,
    SystemVerilog,
    Vhdl,
}

/// What the generated project is built for.
#[derive(Clone, Debug)]
pub struct TargetSpec {
    pub flow: String,
    pub device: String,
    pub package: String,
    pub clk_mhz: f64,
    pub board: Option<BoardPreset>,
}

impl TargetSpec {
    pub fn led_count(&self) -> usize {
        self.board.map(|b| b.leds.split(',').count()).unwrap_or(4).clamp(1, 16)
    }
    fn led_active_low(&self) -> bool {
        self.board.map(|b| b.led_active_low).unwrap_or(false)
    }
    pub fn has_uart(&self) -> bool {
        self.board.map(|b| b.uart_tx.is_some()).unwrap_or(true)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Lab {
    Scope,
    RiscV,
    System,
}

/// Writes the files of a new project, with their folders.
pub fn write_files(dir: &Path, files: &[(String, String)]) -> Result<(), String> {
    for (name, text) in files {
        let path = dir.join(name);
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent).map_err(|e| format!("Cannot create {}: {e}", parent.display()))?;
        }
        fs::write(path, text).map_err(|e| format!("Cannot write {name}: {e}"))?;
    }
    Ok(())
}

/// A reproducible processor project, including an already compiled boot ROM.
pub fn processor_project(board: &BoardPreset, name: &str) -> Result<Vec<(String, String)>, String> {
    if board.id != "ice40hx8k" {
        return Err("Select the Lattice HX8K Breakout for the RISC-V lab.".into());
    }
    if matches!(name.to_ascii_lowercase().as_str(),"picorv32"|"boot_image") {
        return Err("The processor example already uses that module name.".into());
    }
    let mut files=generate_project_files(name,&board.target(),ProjectTemplate::UartHello,ProjectLang::Verilog);
    files.retain(|(file,_)|!file.ends_with(".v"));
    for (file,source) in [
        ("boot_image.v",include_str!("../../lib/firmware/rv32/boot_image.v")),
        ("picorv32.v",include_str!("../../designs/rv32i_ecp5/picorv32.v")),
        ("hello.c",include_str!("../../lib/firmware/rv32/hello.c")),
        ("board.h",include_str!("../../lib/firmware/rv32/board.h")),
        ("link.ld",include_str!("../../lib/firmware/rv32/link.ld")),
        ("build_rom.py",include_str!("../../lib/firmware/rv32/build_rom.py")),
    ] {files.push((file.into(), source.to_owned()));}
    files.push((format!("{name}.v"),include_str!("../../lib/firmware/rv32/system.v").replace("FPGAFLOW_TOP",name)));
    files.push((format!("tb_{name}.v"),include_str!("../../lib/firmware/rv32/testbench.v").replace("FPGAFLOW_TOP",name)));
    Ok(files)
}

/// Generated project contents: (file name, content).
pub fn generate_project_files(
    name: &str,
    target: &TargetSpec,
    tpl: ProjectTemplate,
    lang: ProjectLang,
) -> Vec<(String, String)> {
    // The UART template needs a UART pin; fall back to Blinky on boards without one.
    let tpl = if tpl == ProjectTemplate::UartHello && !target.has_uart() {
        ProjectTemplate::Blinky
    } else {
        tpl
    };
    let mut files = Vec::new();
    let mut cfg = format!(
        "# LogicRook project\nDEVICE={}\nPACKAGE={}\nTOP={}\nFREQ={}\n",
        target.device,
        target.package,
        name,
        trim_float(target.clk_mhz)
    );
    if let Some(board) = target.board {
        cfg.push_str(&format!("BOARD={}\n", board.id));
    }
    files.push(("design.cfg".to_string(), cfg));
    files.push((
        format!("{}.{}", name, constraints_ext(&target.flow)),
        board_constraints(target, tpl),
    ));
    let (mut rtl, mut tb) = match lang {
        ProjectLang::Vhdl => (vhdl_rtl(name, target, tpl), vhdl_tb(name, target, tpl)),
        _ => (verilog_rtl(name, target, tpl), verilog_tb(name, target, tpl)),
    };
    let ext = match lang {
        ProjectLang::Verilog => "v",
        ProjectLang::SystemVerilog => "sv",
        ProjectLang::Vhdl => "vhd",
    };
    if target.board.is_some_and(|b| b.clk_n.is_some()) {
        // The application logic always sees one clock. The physical wrapper
        // preserves the differential pair down to the I/O primitive.
        if lang == ProjectLang::Vhdl {
            rtl = rtl.replace("clk : in  std_logic;", "clk, clk_n : in std_logic;")
                .replace("process (clk)", "process (board_clk)")
                .replace("rising_edge(clk)", "rising_edge(board_clk)")
                .replacen("    signal led_i", "    signal board_clk : std_logic;\n    component fpgaflow_ibufds is\n        port (p, n : in std_logic; q : out std_logic);\n    end component;\n    signal led_i", 1)
                .replacen("\nbegin\n", r#"
begin
    -- GHDL simulates the digital pair. Synthesis binds the Verilog wrapper.
    differential : if false
        -- synthesis translate_off
        or true
        -- synthesis translate_on
    generate
        board_clk <= clk and not clk_n;
    else generate
        clock_input : fpgaflow_ibufds port map (clk, clk_n, board_clk);
    end generate;
"#, 1);
            files.push(("fpgaflow_ibufds.v".into(), "module fpgaflow_ibufds(input wire p, n, output wire q);\n    IBUFDS clock_input(.I(p), .IB(n), .O(q));\nendmodule\n".into()));
            tb = tb.map(|s| s.replace("clk => clk, led", "clk => clk, clk_n => not clk, led"));
        } else {
            rtl = rtl.replace("input  wire       clk,", "input  wire       clk, clk_n,")
                .replace("posedge clk", "posedge board_clk")
                .replacen("\n);\n", "\n);\n    wire board_clk;\n    IBUFDS clock_input(.I(clk), .IB(clk_n), .O(board_clk));\n", 1);
            tb = tb.map(|s| s.replace(".clk(clk),", ".clk(clk), .clk_n(~clk),"));
        }
    }
    files.push((format!("{}.{}", name, ext), rtl));
    if let Some(tb) = tb {
        files.push((format!("tb_{}.{}", name, ext), tb));
    }
    files
}

fn trim_float(v: f64) -> String {
    if (v - v.round()).abs() < 1e-9 {
        format!("{:.0}", v)
    } else {
        format!("{}", v)
    }
}

/// Clock divider exponent: the first displayed counter bit toggles a few times per second.
fn div_bits(clk_mhz: f64) -> u32 {
    let hz = (clk_mhz * 1.0e6).max(1.0);
    ((hz.log2().floor() as i64) - 3).clamp(4, 30) as u32
}

fn uses_uart(t: &TargetSpec, tpl: ProjectTemplate) -> bool {
    tpl == ProjectTemplate::UartHello && t.has_uart()
}

fn board_constraints(t: &TargetSpec, tpl: ProjectTemplate) -> String {
    let n = t.led_count();
    let mut out = String::new();
    let Some(b) = t.board else {
        if matches!(t.flow.as_str(), "cyclonev" | "gatemate") {
            let format = if t.flow == "cyclonev" { "QSF" } else { "CCF" };
            return format!("# {} {} requires explicit {format} locations for every port.\n", t.device, t.package);
        }
        out.push_str(&format!(
            "# Pin constraints for {} {}.\n# Assign each top-level port to a package pin (Constraints > Pin planner),\n# or enable \"Auto-assign pins\" for a trial build.\n",
            t.device, t.package
        ));
        match constraints_ext(&t.flow) {
            "cst" => out.push_str("// Choose IO_LOC and IO_PORT settings in the Pin planner. Set the clock frequency in design.cfg.\n"),
            "pcf" => out.push_str(&format!("set_frequency clk {}\n", trim_float(t.clk_mhz))),
            "lpf" => out.push_str(&format!("FREQUENCY PORT \"clk\" {} MHz;\n", trim_float(t.clk_mhz))),
            _ => out.push_str(&format!(
                "create_clock -name clk -period {:.3} [get_ports clk]\n",
                1000.0 / t.clk_mhz.max(1.0)
            )),
        }
        return out;
    };
    out.push_str(&format!("# {} ({} {})\n", b.name, b.device, b.package));
    let uart = uses_uart(t, tpl).then(|| b.uart_tx).flatten();
    match constraints_ext(b.flow) {
        "qsf" => {
            out = format!("set_location_assignment PIN_{} -to clk\n",b.clk_pin);
            for (i,site) in b.leds.split(',').enumerate(){
                out.push_str(&format!("set_location_assignment PIN_{site} -to led[{i}]\n"));
            }
        }
        "ccf" => {
            out = format!("Net \"clk\" Loc = \"{}\" | SCHMITT_TRIGGER=true;\n",b.clk_pin);
            for (i,site) in b.leds.split(',').enumerate(){
                out.push_str(&format!("Net \"led[{i}]\" Loc = \"{site}\";\n"));
            }
        }
        "cst" => {
            out = format!("// {} ({})\n", b.name, b.device);
            let mut pin = |port: &str, site: &str, standard: &str| {
                out.push_str(&format!("IO_LOC \"{port}\" {site};\nIO_PORT \"{port}\" IO_TYPE={standard};\n"));
            };
            pin("clk", b.clk_pin, b.clk_iostd);
            for (i, site) in b.leds.split(',').take(n).enumerate() {
                let port = if n == 1 { "led".to_owned() } else { format!("led[{i}]") };
                pin(&port, site, b.led_iostd);
            }
            if let Some(tx) = uart {
                pin("uart_tx", tx, b.uart_io);
            }
        }
        "xdc" => {
            let mut pin = |port: &str, site: &str, standard: &str| {
                out.push_str(&format!("set_property -dict {{PACKAGE_PIN {site} IOSTANDARD {standard}}} [get_ports {{{port}}}]\n"));
            };
            pin("clk", b.clk_pin, b.clk_iostd);
            if let Some(other) = b.clk_n {
                pin("clk_n", other, b.clk_iostd);
            }
            let standards: Vec<_> = b.led_iostd.split(',').collect();
            for (i, site) in b.leds.split(',').take(n).enumerate() {
                let standard = if standards.len() == 1 { standards[0] } else { standards[i] };
                pin(&format!("led[{i}]"), site, standard);
            }
            if let Some(tx) = uart {
                pin("uart_tx", tx, b.uart_io);
            }
            out.push_str(&format!("create_clock -period {:.9} [get_ports clk]\n", 1000.0 / b.clk_mhz));
        }
        "pcf" => {
            out.push_str(&format!("set_io clk {}\n", b.clk_pin));
            for (i, pin) in b.leds.split(',').take(n).enumerate() {
                out.push_str(&format!("set_io led[{}] {}\n", i, pin));
            }
            if let Some(tx) = uart {
                out.push_str(&format!("set_io uart_tx {}\n", tx));
            }
            out.push_str(&format!("set_frequency clk {}\n", trim_float(b.clk_mhz)));
        }
        "lpf" => {
            out.push_str(&format!("LOCATE COMP \"clk\" SITE \"{}\";\n", b.clk_pin));
            out.push_str(&format!("IOBUF PORT \"clk\" IO_TYPE={};\n", b.clk_iostd));
            out.push_str(&format!("FREQUENCY PORT \"clk\" {} MHz;\n", trim_float(b.clk_mhz)));
            for (i, pin) in b.leds.split(',').take(n).enumerate() {
                out.push_str(&format!("LOCATE COMP \"led[{}]\" SITE \"{}\";\n", i, pin));
                out.push_str(&format!("IOBUF PORT \"led[{}]\" IO_TYPE={};\n", i, b.led_iostd));
            }
            if let Some(tx) = uart {
                out.push_str(&format!("LOCATE COMP \"uart_tx\" SITE \"{}\";\n", tx));
                out.push_str("IOBUF PORT \"uart_tx\" IO_TYPE=LVCMOS33;\n");
            }
        }
        _ => {
            out.push_str(&format!("ldc_set_location -site {{{}}} [get_ports clk]\n", b.clk_pin));
            out.push_str(&format!("ldc_set_port -iobuf {{IO_TYPE={}}} [get_ports clk]\n", b.clk_iostd));
            out.push_str(&format!(
                "create_clock -name clk -period {:.3} [get_ports clk]\n",
                1000.0 / b.clk_mhz.max(1.0)
            ));
            for (i, pin) in b.leds.split(',').take(n).enumerate() {
                out.push_str(&format!("ldc_set_location -site {{{}}} [get_ports {{led[{}]}}]\n", pin, i));
                out.push_str(&format!(
                    "ldc_set_port -iobuf {{IO_TYPE={}}} [get_ports {{led[{}]}}]\n",
                    b.led_iostd, i
                ));
            }
            if let Some(tx) = uart {
                out.push_str(&format!("ldc_set_location -site {{{}}} [get_ports uart_tx]\n", tx));
                out.push_str("ldc_set_port -iobuf {IO_TYPE=LVCMOS33} [get_ports uart_tx]\n");
            }
        }
    }
    out
}

fn verilog_rtl(top: &str, t: &TargetSpec, tpl: ProjectTemplate) -> String {
    let n = t.led_count();
    let hi = n - 1;
    let k = div_bits(t.clk_mhz);
    let inv = if t.led_active_low() { "~" } else { "" };
    let polarity = if t.led_active_low() {
        "// The board's LEDs are active-low, so the outputs are inverted.\n"
    } else {
        ""
    };
    let uart = uses_uart(t, tpl);
    let por = "    // Power-on reset: held for 16 clock cycles after configuration.\n    reg  [3:0] por_cnt = 4'd0;\n    wire       rst = ~&por_cnt;\n    always @(posedge clk)\n        if (rst) por_cnt <= por_cnt + 4'd1;\n";
    let ports = if uart {
        format!("    input  wire       clk,\n    output wire [{hi}:0] led,\n    output wire       uart_tx\n")
    } else {
        format!("    input  wire       clk,\n    output wire [{hi}:0] led\n")
    };
    let (params, body) = match tpl {
        ProjectTemplate::Blinky | ProjectTemplate::Counter => {
            let width = if tpl == ProjectTemplate::Blinky { "DIV_BITS + 3" } else { "DIV_BITS + LEDS" };
            let shown = if tpl == ProjectTemplate::Blinky {
                format!("    // All LEDs blink together.\n    assign led = {inv}{{LEDS{{count[{width} - 1]}}}};\n")
            } else {
                format!("    // The top LEDS bits of the counter are shown on the LEDs.\n    assign led = {inv}count[{width} - 1 -: LEDS];\n")
            };
            (
                format!("    parameter integer DIV_BITS = {k},  // first LED bit toggles every 2^DIV_BITS cycles\n    parameter integer LEDS     = {n}\n"),
                format!("{por}\n    reg [{width} - 1:0] count = 0;\n    always @(posedge clk)\n        if (rst) count <= 0;\n        else     count <= count + 1'b1;\n\n{shown}"),
            )
        }
        ProjectTemplate::Pwm => (
            format!("    parameter integer STEP_BITS = {},  // brightness changes every 2^STEP_BITS cycles\n    parameter integer LEDS      = {n}\n", k.saturating_sub(6).max(2)),
            format!(
                "{por}\n    reg [7:0]  pwm  = 8'd0;   // PWM phase\n    reg [7:0]  duty = 8'd0;   // brightness\n    reg        up   = 1'b1;   // fading in or out\n    reg [STEP_BITS - 1:0] step = 0;\n    always @(posedge clk) begin\n        if (rst) begin\n            pwm <= 8'd0; duty <= 8'd0; up <= 1'b1; step <= 0;\n        end else begin\n            pwm  <= pwm + 8'd1;\n            step <= step + 1'b1;\n            if (&step) begin\n                if (up && duty == 8'hFF)      up <= 1'b0;\n                else if (!up && duty == 8'h00) up <= 1'b1;\n                else duty <= up ? duty + 8'd1 : duty - 8'd1;\n            end\n        end\n    end\n\n    assign led = {inv}{{LEDS{{pwm < duty}}}};\n"
            ),
        ),
        ProjectTemplate::UartHello => {
            let cpb = ((t.clk_mhz * 1.0e6) / 115_200.0).round().max(2.0) as u32;
            let tx_assign = if uart { "    assign uart_tx = tx;\n" } else { "" };
            (
                format!("    parameter integer CLKS_PER_BIT = {cpb},  // {} MHz / 115200 baud\n    parameter integer LEDS         = {n}\n", trim_float(t.clk_mhz)),
                format!(
                    "{por}\n    // \"Hello\\r\\n\", one 8N1 frame per character, repeated with an idle gap.\n    function [7:0] msg(input [2:0] i);\n        case (i)\n            3'd0: msg = \"H\";  3'd1: msg = \"e\";  3'd2: msg = \"l\";\n            3'd3: msg = \"l\";  3'd4: msg = \"o\";  3'd5: msg = 8'h0D;\n            default: msg = 8'h0A;\n        endcase\n    endfunction\n\n    reg [15:0] baud = 0;\n    reg [3:0]  bitn = 0;     // 0 = start, 1..8 = data, 9 = stop\n    reg [2:0]  chr  = 0;\n    reg [9:0]  gap  = 0;     // idle bit-times after each message\n    reg        tx   = 1'b1;\n    reg        sent = 1'b0;  // toggles once per message\n    wire [7:0] cur  = msg(chr);\n\n    always @(posedge clk) begin\n        if (rst) begin\n            baud <= 0; bitn <= 0; chr <= 0; gap <= 0; tx <= 1'b1; sent <= 1'b0;\n        end else if (baud != CLKS_PER_BIT - 1) begin\n            baud <= baud + 1'b1;\n        end else begin\n            baud <= 0;\n            if (gap != 0) begin\n                gap <= gap - 1'b1;\n                tx  <= 1'b1;\n            end else begin\n                case (bitn)\n                    4'd0:    tx <= 1'b0;\n                    4'd9:    tx <= 1'b1;\n                    default: tx <= cur[bitn - 4'd1];\n                endcase\n                if (bitn == 4'd9) begin\n                    bitn <= 0;\n                    if (chr == 3'd6) begin\n                        chr  <= 0;\n                        gap  <= 10'd200;\n                        sent <= ~sent;\n                    end else begin\n                        chr <= chr + 1'b1;\n                    end\n                end else begin\n                    bitn <= bitn + 1'b1;\n                end\n            end\n        end\n    end\n\n{tx_assign}    assign led = {inv}{{LEDS{{sent}}}};\n"
                ),
            )
        }
        ProjectTemplate::Empty => (
            format!("    parameter integer LEDS = {n}\n"),
            format!("    // Your design goes here.\n    assign led = {inv}{{LEDS{{1'b0}}}};\n"),
        ),
    };
    let tx_note = if tpl == ProjectTemplate::UartHello && !uart {
        "// This board has no UART pin in the preset; the serial line is not routed to a pin.\n"
    } else {
        ""
    };
    format!(
        "// {top}: {}\n// Target: {} {} at {} MHz\n{polarity}{tx_note}module {top} #(\n{params}) (\n{ports});\n{body}endmodule\n",
        tpl.label(),
        t.device,
        t.package,
        trim_float(t.clk_mhz)
    )
}

fn verilog_tb(top: &str, t: &TargetSpec, tpl: ProjectTemplate) -> Option<String> {
    let n = t.led_count();
    let hi = n - 1;
    let half = (500.0 / t.clk_mhz.max(1.0)).max(1.0);
    let inv = if t.led_active_low() { "~" } else { "" };
    let uart = uses_uart(t, tpl);
    let head = format!(
        "`timescale 1ns/1ps\n// Self-checking testbench for {top}. Prints PASS or stops with $fatal.\nmodule tb_{top};\n    reg clk = 1'b0;\n    always #{half:.3} clk = ~clk;\n    wire [{hi}:0] led;\n    wire [{hi}:0] lit = {inv}led;   // 1 = LED on\n"
    );
    let body = match tpl {
        ProjectTemplate::Blinky => format!(
            "    {top} #(.DIV_BITS(2)) dut (.clk(clk), .led(led));\n\n    integer i, toggles = 0;\n    reg [{hi}:0] prev;\n    initial begin\n        $dumpfile(\"wave.vcd\");\n        $dumpvars(0, tb_{top});\n        repeat (20) @(posedge clk);\n        prev = lit;\n        for (i = 0; i < 400; i = i + 1) begin\n            @(posedge clk); #1;\n            if (lit !== prev) begin\n                toggles = toggles + 1;\n                prev = lit;\n            end\n        end\n        if (toggles < 4) $fatal(1, \"FAIL: LEDs toggled %0d times, expected at least 4\", toggles);\n        $display(\"PASS: LEDs blinked %0d times\", toggles);\n        $finish;\n    end\n"
        ),
        ProjectTemplate::Counter => format!(
            "    {top} #(.DIV_BITS(2)) dut (.clk(clk), .led(led));\n\n    integer i;\n    reg [{hi}:0] expected;\n    initial begin\n        $dumpfile(\"wave.vcd\");\n        $dumpvars(0, tb_{top});\n        repeat (20) @(posedge clk); #1;\n        if (^lit === 1'bx) $fatal(1, \"FAIL: LED outputs are unknown\");\n        expected = lit;\n        // DIV_BITS=2 advances the visible counter once every four clocks.\n        for (i = 0; i < (1 << {n}); i = i + 1) begin\n            repeat (4) @(posedge clk); #1;\n            expected = expected + 1'b1;\n            if (lit !== expected) $fatal(1, \"FAIL: expected counter value %0d, got %0d\", expected, lit);\n        end\n        $display(\"PASS: counter showed all %0d values\", 1 << {n});\n        $finish;\n    end\n"
        ),
        ProjectTemplate::Pwm => format!(
            "    {top} #(.STEP_BITS(2)) dut (.clk(clk), .led(led));\n\n    integer i, on_early = 0, on_late = 0;\n    initial begin\n        $dumpfile(\"wave.vcd\");\n        $dumpvars(0, tb_{top});\n        repeat (20) @(posedge clk);\n        // Brightness ramps up: the LED is on more often near the top of the ramp.\n        for (i = 0; i < 1024; i = i + 1) begin\n            @(posedge clk); #1;\n            if (lit[0] === 1'b1 && i < 256)              on_early = on_early + 1;\n            if (lit[0] === 1'b1 && i >= 768 && i < 1024) on_late  = on_late + 1;\n        end\n        if (on_late <= on_early) $fatal(1, \"FAIL: brightness did not increase (%0d then %0d)\", on_early, on_late);\n        $display(\"PASS: LED duty rose from %0d to %0d of 256 cycles\", on_early, on_late);\n        $finish;\n    end\n"
        ),
        ProjectTemplate::UartHello => {
            let tx_port = if uart { ", .uart_tx(tx)" } else { "" };
            let tx_src = if uart { "tx" } else { "dut.tx" };
            format!(
                "    wire tx;\n    {top} #(.CLKS_PER_BIT(8)) dut (.clk(clk), .led(led){tx_port});\n\n    // Receive one byte from the serial line, sampling mid-bit.\n    task rx_byte(output [7:0] b);\n        integer k;\n        begin\n            @(negedge {tx_src});\n            repeat (4) @(posedge clk);\n            if ({tx_src} !== 1'b0) $fatal(1, \"FAIL: bad start bit\");\n            for (k = 0; k < 8; k = k + 1) begin\n                repeat (8) @(posedge clk);\n                b[k] = {tx_src};\n            end\n            repeat (8) @(posedge clk);\n            if ({tx_src} !== 1'b1) $fatal(1, \"FAIL: bad stop bit\");\n        end\n    endtask\n\n    reg [7:0] c0, c1, c2, c3, c4;\n    initial begin\n        $dumpfile(\"wave.vcd\");\n        $dumpvars(0, tb_{top});\n        rx_byte(c0); rx_byte(c1); rx_byte(c2); rx_byte(c3); rx_byte(c4);\n        if ({{c0, c1, c2, c3, c4}} !== \"Hello\") $fatal(1, \"FAIL: received %s\", {{c0, c1, c2, c3, c4}});\n        $display(\"PASS: received \\\"%s\\\"\", {{c0, c1, c2, c3, c4}});\n        $finish;\n    end\n"
            )
        }
        ProjectTemplate::Empty => return None,
    };
    Some(format!("{head}\n{body}endmodule\n"))
}

fn vhdl_rtl(top: &str, t: &TargetSpec, tpl: ProjectTemplate) -> String {
    let n = t.led_count();
    let k = div_bits(t.clk_mhz);
    let low = t.led_active_low();
    let uart = uses_uart(t, tpl);
    // Logic drives `led_i` (1 = LED on); the port applies the board's polarity.
    let drive = |expr: &str| expr.to_string();
    let (generics, decls, body) = match tpl {
        ProjectTemplate::Blinky | ProjectTemplate::Counter => {
            let (shown, width) = if tpl == ProjectTemplate::Blinky {
                (drive("(others => count(count'high))"), "DIV_BITS + 2")
            } else {
                (
                    drive("std_logic_vector(count(count'high downto count'high - LEDS + 1))"),
                    "DIV_BITS + LEDS - 1",
                )
            };
            (
                format!("        DIV_BITS : positive := {k};  -- first LED bit toggles every 2**DIV_BITS cycles\n        LEDS     : positive := {n}"),
                format!("    signal count : unsigned({width} downto 0) := (others => '0');\n"),
                format!(
                    "    process (clk)\n    begin\n        if rising_edge(clk) then\n            if rst = '1' then\n                count <= (others => '0');\n            else\n                count <= count + 1;\n            end if;\n        end if;\n    end process;\n\n    led_i <= {shown};\n"
                ),
            )
        }
        ProjectTemplate::Pwm => (
            format!("        STEP_BITS : positive := {};  -- brightness changes every 2**STEP_BITS cycles\n        LEDS      : positive := {n}", k.saturating_sub(6).max(2)),
            "    signal pwm  : unsigned(7 downto 0) := (others => '0');\n    signal duty : unsigned(7 downto 0) := (others => '0');\n    signal up   : std_logic := '1';\n    signal step : unsigned(STEP_BITS - 1 downto 0) := (others => '0');\n    signal on_s : std_logic;\n".to_string(),
            format!(
                "    process (clk)\n    begin\n        if rising_edge(clk) then\n            if rst = '1' then\n                pwm <= (others => '0'); duty <= (others => '0'); up <= '1'; step <= (others => '0');\n            else\n                pwm  <= pwm + 1;\n                step <= step + 1;\n                if (and step) = '1' then\n                    if up = '1' and duty = 255 then\n                        up <= '0';\n                    elsif up = '0' and duty = 0 then\n                        up <= '1';\n                    elsif up = '1' then\n                        duty <= duty + 1;\n                    else\n                        duty <= duty - 1;\n                    end if;\n                end if;\n            end if;\n        end if;\n    end process;\n\n    on_s <= '1' when pwm < duty else '0';\n    led_i <= {};\n",
                drive("(others => on_s)")
            ),
        ),
        ProjectTemplate::UartHello => {
            let cpb = ((t.clk_mhz * 1.0e6) / 115_200.0).round().max(2.0) as u32;
            (
                format!("        CLKS_PER_BIT : positive := {cpb};  -- {} MHz / 115200 baud\n        LEDS         : positive := {n}", trim_float(t.clk_mhz)),
                "    type msg_t is array (0 to 6) of std_logic_vector(7 downto 0);\n    constant MSG : msg_t := (x\"48\", x\"65\", x\"6C\", x\"6C\", x\"6F\", x\"0D\", x\"0A\");  -- \"Hello\\r\\n\"\n    signal baud : natural range 0 to CLKS_PER_BIT - 1 := 0;\n    signal bitn : natural range 0 to 9 := 0;\n    signal chr  : natural range 0 to 6 := 0;\n    signal gap  : natural range 0 to 255 := 0;\n    signal tx   : std_logic := '1';\n    signal sent : std_logic := '0';\n".to_string(),
                format!(
                    "    process (clk)\n    begin\n        if rising_edge(clk) then\n            if rst = '1' then\n                baud <= 0; bitn <= 0; chr <= 0; gap <= 0; tx <= '1'; sent <= '0';\n            elsif baud /= CLKS_PER_BIT - 1 then\n                baud <= baud + 1;\n            else\n                baud <= 0;\n                if gap /= 0 then\n                    gap <= gap - 1;\n                    tx  <= '1';\n                else\n                    if bitn = 0 then\n                        tx <= '0';\n                    elsif bitn = 9 then\n                        tx <= '1';\n                    else\n                        tx <= MSG(chr)(bitn - 1);\n                    end if;\n                    if bitn = 9 then\n                        bitn <= 0;\n                        if chr = 6 then\n                            chr  <= 0;\n                            gap  <= 200;\n                            sent <= not sent;\n                        else\n                            chr <= chr + 1;\n                        end if;\n                    else\n                        bitn <= bitn + 1;\n                    end if;\n                end if;\n            end if;\n        end if;\n    end process;\n\n{}    led_i <= {};\n",
                    if uart { "    uart_tx <= tx;\n" } else { "" },
                    drive("(others => sent)")
                ),
            )
        }
        ProjectTemplate::Empty => (
            format!("        LEDS : positive := {n}"),
            String::new(),
            format!("    -- Your design goes here.\n    led_i <= {};\n", drive("(others => '0')")),
        ),
    };
    let por = if tpl == ProjectTemplate::Empty {
        String::new()
    } else {
        "    -- Power-on reset: held for 16 clock cycles after configuration.\n    signal por_cnt : unsigned(3 downto 0) := (others => '0');\n    signal rst     : std_logic;\n".to_string()
    };
    let por_body = if tpl == ProjectTemplate::Empty {
        String::new()
    } else {
        "    rst <= '0' when por_cnt = 15 else '1';\n    process (clk)\n    begin\n        if rising_edge(clk) then\n            if rst = '1' then\n                por_cnt <= por_cnt + 1;\n            end if;\n        end if;\n    end process;\n\n".to_string()
    };
    let uart_port = if uart { ";\n        uart_tx : out std_logic" } else { "" };
    let polarity = if low { "-- The board's LEDs are active-low, so the outputs are inverted.\n" } else { "" };
    format!(
        "-- {top}: {}\n-- Target: {} {} at {} MHz\n{polarity}library ieee;\nuse ieee.std_logic_1164.all;\nuse ieee.numeric_std.all;\n\nentity {top} is\n    generic (\n{generics}\n    );\n    port (\n        clk : in  std_logic;\n        led : out std_logic_vector(LEDS - 1 downto 0){uart_port}\n    );\nend entity {top};\n\narchitecture rtl of {top} is\n    signal led_i : std_logic_vector(LEDS - 1 downto 0);  -- 1 = LED on\n{por}{decls}begin\n{por_body}{body}    led <= {led_out};\nend architecture rtl;\n",
        tpl.label(),
        t.device,
        t.package,
        trim_float(t.clk_mhz),
        led_out = if low { "not led_i" } else { "led_i" },
    )
}

fn vhdl_tb(top: &str, t: &TargetSpec, tpl: ProjectTemplate) -> Option<String> {
    let n = t.led_count();
    let half_ns = (500.0 / t.clk_mhz.max(1.0)).max(1.0);
    let low = t.led_active_low();
    let uart = uses_uart(t, tpl);
    let lit = if low { "not led" } else { "led" };
    let (generic_map, check) = match tpl {
        ProjectTemplate::Blinky => (
            "DIV_BITS => 2".to_string(),
            "        variable prev    : std_logic_vector(LEDS - 1 downto 0);\n        variable toggles : natural := 0;\n    begin\n        for i in 1 to 20 loop wait until rising_edge(clk); end loop;\n        prev := lit;\n        for i in 1 to 400 loop\n            wait until rising_edge(clk);\n            wait for 1 ns;\n            if lit /= prev then\n                toggles := toggles + 1;\n                prev := lit;\n            end if;\n        end loop;\n        assert toggles >= 4 report \"FAIL: LEDs toggled \" & integer'image(toggles) & \" times\" severity failure;\n        report \"PASS: LEDs blinked \" & integer'image(toggles) & \" times\";\n".to_string(),
        ),
        ProjectTemplate::Counter => (
            "DIV_BITS => 2".to_string(),
            "        type seen_t is array (0 to 2**LEDS - 1) of boolean;\n        variable seen     : seen_t := (others => false);\n        variable distinct : natural := 0;\n        variable v        : natural;\n    begin\n        for i in 1 to 20 loop wait until rising_edge(clk); end loop;\n        for i in 1 to 2**(LEDS + 3) loop\n            wait until rising_edge(clk);\n            wait for 1 ns;\n            v := to_integer(unsigned(lit));\n            if not seen(v) then\n                seen(v) := true;\n                distinct := distinct + 1;\n            end if;\n        end loop;\n        assert distinct = 2**LEDS report \"FAIL: saw \" & integer'image(distinct) & \" counter values\" severity failure;\n        report \"PASS: counter showed all \" & integer'image(distinct) & \" values\";\n".to_string(),
        ),
        ProjectTemplate::Pwm => (
            "STEP_BITS => 2".to_string(),
            "        variable on_early, on_late : natural := 0;\n    begin\n        for i in 1 to 20 loop wait until rising_edge(clk); end loop;\n        for i in 0 to 1023 loop\n            wait until rising_edge(clk);\n            wait for 1 ns;\n            if lit(0) = '1' then\n                if i < 256 then on_early := on_early + 1; elsif i >= 768 then on_late := on_late + 1; end if;\n            end if;\n        end loop;\n        assert on_late > on_early report \"FAIL: brightness did not increase\" severity failure;\n        report \"PASS: LED duty rose from \" & integer'image(on_early) & \" to \" & integer'image(on_late) & \" of 256 cycles\";\n".to_string(),
        ),
        ProjectTemplate::UartHello => (
            "CLKS_PER_BIT => 8".to_string(),
            "        type str_t is array (1 to 5) of std_logic_vector(7 downto 0);\n        constant WANT : str_t := (x\"48\", x\"65\", x\"6C\", x\"6C\", x\"6F\");\n        variable b : std_logic_vector(7 downto 0);\n    begin\n        for c in 1 to 5 loop\n            wait until falling_edge(tx);\n            for i in 1 to 4 loop wait until rising_edge(clk); end loop;\n            assert tx = '0' report \"FAIL: bad start bit\" severity failure;\n            for k in 0 to 7 loop\n                for i in 1 to 8 loop wait until rising_edge(clk); end loop;\n                b(k) := tx;\n            end loop;\n            for i in 1 to 8 loop wait until rising_edge(clk); end loop;\n            assert tx = '1' report \"FAIL: bad stop bit\" severity failure;\n            assert b = WANT(c) report \"FAIL: unexpected character\" severity failure;\n        end loop;\n        report \"PASS: received \"\"Hello\"\"\";\n".to_string(),
        ),
        ProjectTemplate::Empty => return None,
    };
    let tx_sig = if tpl == ProjectTemplate::UartHello {
        "    signal tx  : std_logic;\n"
    } else {
        ""
    };
    let tx_map = if uart {
        ", uart_tx => tx"
    } else {
        ""
    };
    let tx_alias = "";
    Some(format!(
        "-- Self-checking testbench for {top}. Reports PASS or stops with a failure.\nlibrary ieee;\nuse ieee.std_logic_1164.all;\nuse ieee.numeric_std.all;\n\nentity tb_{top} is\nend entity tb_{top};\n\narchitecture sim of tb_{top} is\n    constant LEDS : positive := {n};\n    signal clk : std_logic := '0';\n    signal led : std_logic_vector(LEDS - 1 downto 0);\n    signal lit : std_logic_vector(LEDS - 1 downto 0);\n{tx_sig}begin\n    clk <= not clk after {half_ns:.3} ns;\n    lit <= {lit};\n{tx_alias}    dut : entity work.{top}\n        generic map ({generic_map}, LEDS => LEDS)\n        port map (clk => clk, led => led{tx_map});\n\n    check : process\n{check}        std.env.finish;\n    end process;\nend architecture sim;\n"
    ))
}

// =========================================================================
// New project wizard
// =========================================================================

#[derive(Clone, Copy, PartialEq, Eq)]
enum TargetKind {
    Board,
    Device,
}

pub struct NewProjectWizard {
    pub open: bool,
    name: String,
    parent_dir: PathBuf,
    target_kind: TargetKind,
    board_idx: usize,
    board_query: String,
    device_query: String,
    pub show_survey: bool,
    pub launch_virtual: bool,
    pub virtual_board: Option<BoardPreset>,
    pub ghdl_available: Option<bool>,
    device: String,
    package: String,
    clk_mhz: f64,
    template: ProjectTemplate,
    lab: Option<Lab>,
    lang: ProjectLang,
    error: String,
}

impl NewProjectWizard {
    pub fn new(default_parent: PathBuf) -> Self {
        Self {
            open: false,
            name: "blinky".into(),
            parent_dir: default_parent,
            target_kind: TargetKind::Board,
            board_idx: 0,
            board_query: String::new(),
            device_query: String::new(),
            show_survey: false,
            launch_virtual: false,
            virtual_board: None,
            ghdl_available: None,
            device: "iCE40UP5K".into(),
            package: "sg48".into(),
            clk_mhz: 12.0,
            template: ProjectTemplate::Blinky,
            lab: None,
            lang: ProjectLang::Verilog,
            error: String::new(),
        }
    }

    pub fn show(&mut self, parent: &Path) {
        self.parent_dir = parent.to_path_buf();
        self.error.clear();
        self.open = true;
    }

    fn target(&self, devices: &[DeviceRow]) -> Option<TargetSpec> {
        match self.target_kind {
            TargetKind::Board => {
                let b = BOARD_PRESETS.get(self.board_idx)?;
                if self.show_survey || !b.matches(&self.board_query) { return None; }
                Some(b.target())
            }
            TargetKind::Device => {
                let d = devices.iter().find(|d| d.device == self.device)?;
                Some(TargetSpec {
                    flow: d.flow.clone(),
                    device: d.device.clone(),
                    package: self.package.clone(),
                    clk_mhz: self.clk_mhz,
                    board: None,
                })
            }
        }
    }

    /// Draws the dialog. Returns the new project directory once created.
    pub fn ui(&mut self, ctx: &egui::Context, devices: &[DeviceRow]) -> Option<PathBuf> {
        let mut open = self.open;
        let mut created = None;
        theme::modal(ctx, "new_project", "New project", 720.0, &mut open, |ui| {
            let p = pal();
            // Leave room for the dialog scrollbar at large UI scales.
            ui.set_width(ui.available_width() - 10.0);
            let path_width = (ui.available_width() - 122.0).clamp(140.0, 470.0);
            egui::Grid::new("np_loc").num_columns(2).spacing(Vec2::new(12.0, 8.0)).show(ui, |ui| {
                ui.label(theme::muted("Name"));
                ui.add(egui::TextEdit::singleline(&mut self.name).desired_width(320.0));
                ui.end_row();
                ui.label(theme::muted("Location"));
                ui.horizontal(|ui| {
                    let mut s = self.parent_dir.to_string_lossy().to_string();
                    if ui.add(egui::TextEdit::singleline(&mut s).desired_width(path_width)).changed() {
                        self.parent_dir = PathBuf::from(s);
                    }
                    if theme::button(ui, icon::FOLDER_OPEN, "").on_hover_text("Choose folder").clicked() {
                        if let Some(dir) = rfd::FileDialog::new().set_directory(&self.parent_dir).pick_folder() {
                            self.parent_dir = dir;
                        }
                    }
                });
                ui.end_row();
            });

            ui.add_space(14.0);
            ui.horizontal(|ui| {
                theme::section_label(ui, "Target");
                ui.add_space(8.0);
                theme::segmented(ui, &mut self.target_kind, &[(TargetKind::Board, "Development board"), (TargetKind::Device, "Device only")]);
                if theme::button(ui, icon::WAVEFORM, "Virtual FPGA")
                    .on_hover_text("Open the interactive Verilog simulator without creating a hardware project").clicked() {
                    self.virtual_board = BOARD_PRESETS.get(self.board_idx).copied()
                        .filter(|b| self.target_kind == TargetKind::Board && !self.show_survey && b.matches(&self.board_query));
                    self.launch_virtual = true;
                    self.open = false;
                }
            });
            ui.add_space(8.0);
            match self.target_kind {
                TargetKind::Board => {
                    ui.horizontal(|ui| {
                        ui.add(egui::TextEdit::singleline(&mut self.board_query)
                            .hint_text("Find board, chip or package").desired_width((ui.available_width() - 250.).max(120.)));
                        if !self.board_query.is_empty() && ui.small_button("Clear").clicked() {
                            self.board_query.clear();
                        }
                        if ui.selectable_label(!self.show_survey, "Presets").clicked() { self.show_survey = false; }
                        if ui.selectable_label(self.show_survey, "Top 50").clicked() { self.show_survey = true; }
                    });
                    if self.show_survey {
                        self.survey_ui(ui);
                        return;
                    }
                    let cell_w = ((ui.available_width() - 20.0) / 2.0 - 24.0).max(200.0);
                    let board_height = (ctx.screen_rect().height() - 570.0).clamp(90.0, 264.0);
                    egui::ScrollArea::vertical().id_salt("np_boards").max_height(board_height).show(ui, |ui| {
                        egui::Grid::new("np_board_grid").num_columns(2).spacing(Vec2::new(8.0, 8.0)).show(ui, |ui| {
                            let mut shown = 0;
                            for (i, b) in BOARD_PRESETS.iter().enumerate() {
                                if !b.matches(&self.board_query) { continue; }
                                shown += 1;
                                let sel = self.board_idx == i;
                                let r = egui::Frame::none()
                                    .fill(if sel { p.accent_soft } else { p.surface })
                                    .stroke(theme::stroke(1.0, if sel { p.accent } else { p.border }))
                                    .rounding(8.0)
                                    .inner_margin(egui::Margin::symmetric(12.0, 8.0))
                                    .show(ui, |ui| {
                                        ui.set_width(cell_w);
                                        ui.vertical(|ui| {
                                            ui.spacing_mut().item_spacing.y = 2.0;
                                            ui.horizontal(|ui| {
                                                theme::dot(ui, theme::family_color(b.flow), 4.0);
                                                ui.add(egui::Label::new(theme::strong(b.name)).truncate()).on_hover_text(b.name);
                                            });
                                            ui.add(egui::Label::new(theme::small(b.summary)).truncate());
                                        });
                                    })
                                    .response
                                    .interact(egui::Sense::click());
                                if r.clicked() {
                                    self.board_idx = i;
                                }
                                if shown % 2 == 0 {
                                    ui.end_row();
                                }
                            }
                            if shown == 0 { ui.label(theme::muted("No matching presets. Try Top 50.")); }
                        });
                    });
                    if let Some(b) = BOARD_PRESETS.get(self.board_idx).filter(|b| b.matches(&self.board_query)) {
                        ui.horizontal_wrapped(|ui| {
                            ui.label(theme::strong(b.name));
                            ui.label(theme::small(format!("{} / {}", b.device, b.package)));
                            ui.hyperlink_to("Pin source", b.source);
                        });
                        ui.label(theme::small("Software checks only. Confirm revision, jumpers and bank voltages before programming."));
                    } else {
                        ui.label(theme::muted("Select a matching preset to create a project."));
                    }
                }
                TargetKind::Device => {
                    let supported: Vec<&DeviceRow> = devices.iter().filter(|d| d.status != "blocked" && !matches!(d.flow.as_str(), "synth" | "open")).collect();
                    egui::Grid::new("np_dev").num_columns(2).spacing(Vec2::new(12.0, 8.0)).show(ui, |ui| {
                        ui.label(theme::muted("Device"));
                        let (size, selected) = (Vec2::new(260.0, 200.0), self.device.clone());
                        theme::search_combo(ui, "np_dev_combo", size, &selected, &mut self.device_query, "Filter by part or family", |ui, query| {
                            let query = query.trim().to_ascii_lowercase();
                            for d in &supported {
                                if !query.is_empty() && !d.device.to_ascii_lowercase().contains(&query)
                                    && !d.family.to_ascii_lowercase().contains(&query)
                                    && !d.aliases.iter().any(|a| a.to_ascii_lowercase().contains(&query)) {
                                    continue;
                                }
                                if ui.selectable_label(self.device == d.device, format!("{}   {}", d.device, d.family)).clicked() {
                                    self.device = d.device.clone();
                                    self.package = d.packages.first().cloned().unwrap_or_default();
                                }
                            }
                        });
                        ui.end_row();
                        ui.label(theme::muted("Package"));
                        let pkgs = supported.iter().find(|d| d.device == self.device).map(|d| d.packages.clone()).unwrap_or_default();
                        egui::ComboBox::from_id_salt("np_pkg_combo").width(260.0).selected_text(&self.package).show_ui(ui, |ui| {
                            for pk in &pkgs {
                                ui.selectable_value(&mut self.package, pk.clone(), pk);
                            }
                        });
                        ui.end_row();
                        ui.label(theme::muted("Clock"));
                        ui.add(egui::DragValue::new(&mut self.clk_mhz).range(1.0..=500.0).speed(0.5).suffix(" MHz"));
                        ui.end_row();
                    });
                    ui.label(theme::small("Without a board, assign pins later in the pin planner."));
                }
            }

            ui.add_space(14.0);
            theme::section_label(ui, "Template");
            ui.add_space(6.0);
            let target = self.target(devices);
            let has_uart = target.as_ref().map(|t| t.has_uart()).unwrap_or(true);
            ui.horizontal_wrapped(|ui| {
                for t in ProjectTemplate::ALL {
                    let enabled = t != ProjectTemplate::UartHello || has_uart;
                    let sel = self.lab.is_none() && self.template == t;
                    let resp = ui.add_enabled(
                        enabled,
                        egui::Button::new(RichText::new(t.label()).color(if sel { p.accent } else { p.text }))
                            .fill(if sel { p.accent_soft } else { p.surface_alt })
                            .stroke(theme::stroke(1.0, if sel { p.accent } else { p.border }))
                            .rounding(6.0)
                            .min_size(Vec2::new(0.0, 28.0)),
                    );
                    let resp = if enabled { resp } else { resp.on_disabled_hover_text("This board has no UART pin") };
                    if resp.clicked() {
                        self.template = t;
                        self.lab = None;
                    }
                }
                let available = target.as_ref().is_some_and(|t| t.board.is_some() && t.has_uart());
                let cpu = target.as_ref().and_then(|t|t.board).is_some_and(|b|b.id=="ice40hx8k");
                let system = target.as_ref().and_then(|t| t.board).is_some_and(|b| !crate::system::System::memory_sizes(b.id).is_empty());
                if !available || (!cpu && self.lab==Some(Lab::RiscV)) || (!system && self.lab==Some(Lab::System)) { self.lab = None; }
                if ui.add_enabled(system, egui::Button::new("System").selected(self.lab==Some(Lab::System)))
                    .on_disabled_hover_text("Select the HX8K Breakout or the ULX3S preset").clicked() {
                    self.lab = Some(Lab::System);
                    self.lang = ProjectLang::Verilog;
                }
                if ui.add_enabled(available,egui::Button::new("Logic analyzer").selected(self.lab==Some(Lab::Scope)))
                    .on_disabled_hover_text("Choose a preset with a UART TX pin").clicked() {
                    self.lab = Some(Lab::Scope);
                    self.lang = ProjectLang::Verilog;
                }
                if ui.add_enabled(cpu,egui::Button::new("RISC-V").selected(self.lab==Some(Lab::RiscV)))
                    .on_disabled_hover_text("Select the Lattice HX8K Breakout preset").clicked() {
                    self.lab = Some(Lab::RiscV);
                    self.lang = ProjectLang::Verilog;
                }
            });
            if !has_uart && self.template == ProjectTemplate::UartHello {
                self.template = ProjectTemplate::Blinky;
            }
            ui.label(theme::small(if self.lab==Some(Lab::System) {
                "A small RISC-V computer to extend with your own Verilog block and C program. Not tested on a physical board."
            } else if self.lab==Some(Lab::RiscV) {
                "Boot a PicoRV32 processor from ROM. The bundled C example drives LEDs and UART."
            } else if self.lab==Some(Lab::Scope) {
                "Capture 256 samples of eight probes and send them over UART. Verilog only."
            } else {self.template.description()}));

            ui.add_space(12.0);
            ui.horizontal(|ui| {
                theme::section_label(ui, "Language");
                ui.add_space(8.0);
                ui.add_enabled_ui(self.lab.is_none(), |ui| {
                    theme::segmented(
                        ui,
                        &mut self.lang,
                        &[
                            (ProjectLang::Verilog, "Verilog"),
                            (ProjectLang::SystemVerilog, "SystemVerilog"),
                            (ProjectLang::Vhdl, "VHDL-2008"),
                        ],
                    );
                });
            });
            if self.lab.is_none() && self.lang == ProjectLang::Vhdl && self.ghdl_available == Some(false) {
                ui.add_space(4.0);
                ui.horizontal_wrapped(|ui| {
                    ui.label(RichText::new(icon::WARNING).color(p.warning));
                    ui.label(
                        RichText::new(
                            "GHDL was not detected on this system. You can still create and edit VHDL-2008 projects, but simulation and synthesis require GHDL.",
                        )
                        .size(12.0)
                        .color(p.warning),
                    );
                });
            }

            if !self.error.is_empty() {
                ui.add_space(10.0);
                ui.label(RichText::new(&self.error).color(p.danger));
            }
            let name = sanitize_ident(&self.name);
            theme::dialog_footer(ui, |ui| {
                if theme::primary_button(ui, "", "Create project").clicked() {
                    match target.as_ref() {
                        None => self.error = "Choose a target device.".into(),
                        Some(t) => match self.create(&name, t) {
                            Ok(dir) => created = Some(dir),
                            Err(e) => self.error = e,
                        },
                    }
                }
                if theme::button(ui, "", "Cancel").clicked() {
                    self.open = false;
                }
                ui.with_layout(egui::Layout::left_to_right(egui::Align::Center), |ui| {
                    if !name.is_empty() {
                        ui.add(egui::Label::new(theme::faint(self.parent_dir.join(&name).display().to_string())).truncate());
                    }
                });
            });
        });
        if created.is_some() {
            open = false;
        }
        self.open = open && self.open;
        created
    }

    fn survey_ui(&mut self, ui: &mut egui::Ui) {
        ui.label(theme::small("GitHub repository matches, December 2026. Every board has a simulation."));
        let query = self.board_query.to_lowercase();
        egui::ScrollArea::vertical().id_salt("board_survey").max_height(348.).show(ui, |ui| {
            egui::Grid::new("ranked_boards").striped(true).spacing(Vec2::new(14., 6.)).show(ui, |ui| {
                let mut visible = 0;
                for heading in ["Rank", "Board", "Repositories", "Hardware", "Virtual FPGA"] {
                    ui.label(theme::muted(heading));
                }
                ui.end_row();
                for (rank, (key, name, count)) in popular_boards().enumerate() {
                    let full = format!("{name} {key}").to_lowercase();
                    let panel = virtual_boards().find(|b| b.board == key
                        && (query.split_whitespace().all(|q| full.contains(q)) || b.matches(&query)));
                    let Some(panel) = panel else { continue; };
                    visible += 1;
                    ui.label(theme::muted((rank + 1).to_string()));
                    ui.allocate_ui_with_layout(Vec2::new(260., 24.),
                        egui::Layout::left_to_right(egui::Align::Center), |ui| {
                            ui.label(theme::strong(name));
                        });
                    ui.label(theme::muted(count));
                    if let Some(i) = BOARD_PRESETS.iter().position(|b| b.id == panel.id) {
                        if ui.small_button("Show presets").clicked() {
                            self.board_query = key.into();
                            self.board_idx = i;
                            self.show_survey = false;
                        }
                    } else {
                        ui.label(theme::muted("Simulation only"));
                    }
                    if ui.small_button("Simulate").on_hover_text(panel.summary).clicked() {
                        self.virtual_board = Some(*panel);
                        self.launch_virtual = true;
                        self.open = false;
                    }
                    ui.end_row();
                }
                if visible == 0 { ui.label(theme::muted("No matches")); }
            });
        });
    }

    fn create(&self, name: &str, target: &TargetSpec) -> Result<PathBuf, String> {
        if name.is_empty() {
            return Err("Enter a project name (letters, digits and underscores).".into());
        }
        let dir = self.parent_dir.join(name);
        if dir.exists() && fs::read_dir(&dir).map(|mut r| r.next().is_some()).unwrap_or(true) {
            return Err(format!("A folder named \"{name}\" already exists here and is not empty."));
        }
        let files=if self.lab==Some(Lab::RiscV) {
            processor_project(target.board.as_ref().ok_or("Choose the HX8K Breakout.")?,name)?
        } else if self.lab==Some(Lab::Scope) {
            crate::scope::project(target.board.as_ref().ok_or("Choose a board for capture.")?, name)?
        } else if self.lab==Some(Lab::System) {
            crate::system::new_project(target.board.as_ref().ok_or("Choose the HX8K Breakout or the ULX3S.")?, name, true)?
        } else {
            generate_project_files(name,target,self.template,self.lang)
        };
        fs::create_dir_all(&dir).map_err(|e| format!("Cannot create the project folder: {e}"))?;
        write_files(&dir, &files)?;
        Ok(dir)
    }
}

pub fn sanitize_ident(raw: &str) -> String {
    let mut out = String::new();
    for c in raw.trim().chars() {
        if c.is_ascii_alphanumeric() || c == '_' {
            out.push(c);
        } else if c == '-' || c == ' ' {
            out.push('_');
        }
    }
    if out.chars().next().map(|c| c.is_ascii_digit()).unwrap_or(false) {
        out.insert(0, 'p');
    }
    out
}

// =========================================================================
// Example projects
// =========================================================================

/// Copy an example design folder (files only) into `dest_parent/<name>`, choosing a free name.
pub fn copy_example(src: &Path, dest_parent: &Path) -> Result<PathBuf, String> {
    let base = src
        .file_name()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_else(|| "example".into());
    let dest = create_example_dir(dest_parent, &base)?;
    for e in fs::read_dir(src).map_err(|e| e.to_string())? {
        let e = e.map_err(|e| e.to_string())?;
        let p = e.path();
        if p.is_file() && p.file_name().is_some_and(|n| n != "synplify.vm") {
            fs::copy(&p, dest.join(e.file_name())).map_err(|e| format!("Copy failed: {e}"))?;
        }
    }
    Ok(dest)
}

/// Reserve a fresh project directory even if another instance creates the same example.
pub fn create_example_dir(dest_parent: &Path, base: &str) -> Result<PathBuf, String> {
    fs::create_dir_all(dest_parent).map_err(|e| format!("Cannot create {}: {e}", dest_parent.display()))?;
    let mut dest = dest_parent.join(base);
    let mut n = 2;
    loop {
        match fs::create_dir(&dest) {
            Ok(()) => return Ok(dest),
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
                dest = dest_parent.join(format!("{base}_{n}"));
                n += 1;
            }
            Err(e) => return Err(format!("Cannot create {}: {e}", dest.display())),
        }
    }
}

// =========================================================================
// Bitstream export & OS integration
// =========================================================================

pub fn find_primary_bitstream(rep: &BuildReport) -> Option<PathBuf> {
    if let Some(b) = rep.bitstream.as_ref() {
        if b.is_file() {
            return Some(b.clone());
        }
    }
    ["design.bin", "design.bit", "design.fs", "design.jed"]
        .iter()
        .map(|c| rep.out_dir.join(c))
        .find(|p| p.is_file())
}

pub fn export_bitstream_dialog(rep: &BuildReport, default_stem: &str) -> Result<Option<PathBuf>, String> {
    let src = find_primary_bitstream(rep).ok_or_else(|| "The build produced no bitstream.".to_string())?;
    let ext = src.extension().map(|e| e.to_string_lossy().to_string()).unwrap_or_else(|| "bin".into());
    let Some(dst) = rfd::FileDialog::new()
        .set_file_name(format!("{default_stem}.{ext}"))
        .add_filter("FPGA bitstream", &[ext.as_str()])
        .save_file()
    else {
        return Ok(None);
    };
    fs::copy(&src, &dst).map_err(|e| format!("Could not save the bitstream: {e}"))?;
    Ok(Some(dst))
}

/// Open a folder in the system file manager.
pub fn open_folder_in_os(dir: &Path) {
    let dir = dir.to_path_buf();
    std::thread::spawn(move || {
        #[cfg(windows)]
        let child = Command::new("explorer").arg(&dir).spawn();
        #[cfg(target_os = "macos")]
        let child = Command::new("open").arg(&dir).spawn();
        #[cfg(all(unix, not(target_os = "macos")))]
        let child = Command::new("xdg-open").arg(&dir).spawn();
        if let Ok(mut c) = child {
            let _ = c.wait();
        }
    });
}

// =========================================================================
// Reports
// =========================================================================

fn state_word(s: &str) -> &'static str {
    match s {
        "pass" => "Passed",
        "fail" => "Failed",
        "met" => "Met",
        "missed" => "Missed",
        "hold violation" => "Hold violation",
        "no clock" => "No clock constraint",
        _ => "Not run",
    }
}

fn seed_label(rep: &BuildReport, seed: u32) -> String {
    if rep.reused_seeds.contains(&seed) { format!("{seed} (reused)") } else { seed.to_string() }
}

fn seed_summary(rep: &BuildReport) -> String {
    let mut summary = format!("{} of {} seeds routed.", rep.routed_seeds(), rep.seeds.len());
    if let Some(seed) = rep.selected_seed {
        summary.push_str(&format!(" Seed {seed} selected."));
    }
    if rep.reused {
        summary.push_str(" Times are from the original build.");
    } else if !rep.reused_seeds.is_empty() {
        summary.push_str(&format!(" {}. Reused seeds show their original run times.", rep.routing_summary()));
        if rep.implementation_reused {
            summary.push_str(" The bitstream and proof match the synthesized circuit. Simulation uses the current RTL.");
        } else if rep.verification_reused {
            summary.push_str(" The winning route and its checks came from the previous verified build.");
        }
    }
    summary
}

pub fn build_markdown_report(project: &str, rep: &BuildReport, analysis: &AnalysisView) -> String {
    let mut md = String::new();
    md.push_str(&format!("# Build report: {project}\n\n"));
    md.push_str(&format!("Generated by LogicRook Studio {APP_VERSION} on {}.\n\n", format_utc_compact(now_secs())));
    md.push_str("| | |\n|---|---|\n");
    md.push_str(&format!("| Result | **{}** |\n", rep.verdict().label()));
    md.push_str(&format!("| Device | {} ({}) |\n", rep.device, rep.part));
    md.push_str(&format!(
        "| Fmax | {:.2} MHz · {} ({}) |\n",
        rep.fmax,
        rep.frequency_caption(),
        state_word(&rep.timing_state).to_lowercase()
    ));
    md.push_str(&format!("| Post-route simulation | {} — {} |\n", state_word(&rep.check_state), rep.check_line));
    md.push_str(&format!("| Formal equivalence | {} — {} |\n", state_word(&rep.formal_state), rep.formal_line));
    if !rep.sha256.is_empty() {
        md.push_str(&format!("| Bitstream SHA-256 | `{}` |\n", rep.sha256));
    }
    if let Some(program) = &rep.program {
        md.push_str(&format!("| Program in the bitstream | {program} |\n"));
    }
    if rep.elapsed_s > 0.0 {
        md.push_str(&format!("| Build time | {:.1} s |\n", rep.elapsed_s));
    }
    if let Some(search) = &rep.optimization {
        md.push_str(&format!("| Objective | {} |\n", search.summary()));
    }
    if !rep.notes.is_empty() {
        md.push_str("\n## Notes\n\n");
        for n in &rep.notes {
            md.push_str(&format!("- {n}\n"));
        }
    }
    md.push_str("\n## Resource utilization\n\n| Resource | Used | Available | % |\n|---|---:|---:|---:|\n");
    for u in &rep.utilization {
        md.push_str(&format!("| {} | {} | {} | {} |\n", u.name, u.used, u.total, u.percentage_label()));
    }
    if !rep.seeds.is_empty() {
        md.push_str("\n## Place-and-route seeds\n\n");
        md.push_str(&seed_summary(rep));
        md.push_str("\n\n| Seed | Fmax (MHz) | Time (s) | Routing |\n|---:|---:|---:|---|\n");
        for s in &rep.seeds {
            let mhz = s.mhz.map(|v| format!("{v:.2}")).unwrap_or_else(|| "—".into());
            md.push_str(&format!("| {} | {} | {:.1} | {} |\n", seed_label(rep, s.seed), mhz, s.seconds, s.routing));
        }
    }
    if !analysis.hops.is_empty() {
        md.push_str(&format!(
            "\n## Critical path ({:.2} ns: {:.2} ns logic, {:.2} ns routing)\n\n| Step | Incr (ns) | Total (ns) | Element |\n|---|---:|---:|---|\n",
            analysis.total_ns, analysis.logic_ns, analysis.route_ns
        ));
        for h in analysis.hops.iter().take(40) {
            md.push_str(&format!("| {} | {:.2} | {:.2} | `{}` |\n", h.kind_tag, h.delta_ns, h.total_ns, h.detail));
        }
    }
    md
}

pub fn build_html_report(project: &str, rep: &BuildReport, analysis: &AnalysisView) -> String {
    let mut util_rows = String::new();
    for u in &rep.utilization {
        util_rows.push_str(&format!(
            "<tr><td>{}</td><td class=n>{}</td><td class=n>{}</td><td><span class=bar><span style='width:{}%'></span></span>{}</td></tr>\n",
            esc_html(&u.name), u.used, u.total, u.pct.min(100), esc_html(&u.percentage_label())
        ));
    }
    let mut seed_rows = String::new();
    for s in &rep.seeds {
        let mhz = match (s.rc.as_str(), s.mhz) {
            ("0", Some(v)) => format!("{v:.2}"),
            ("0", None) => "No estimate".into(),
            _ => "Failed".into(),
        };
        seed_rows.push_str(&format!(
            "<tr><td>{}</td><td>{mhz}</td><td>{:.2}</td><td>{}</td></tr>",
            seed_label(rep, s.seed), s.seconds, esc_html(&s.routing)
        ));
    }
    let mut hop_rows = String::new();
    for h in analysis.hops.iter().take(40) {
        hop_rows.push_str(&format!(
            "<tr><td>{}</td><td class=n>{:.2}</td><td class=n>{:.2}</td><td><code>{}</code></td></tr>\n",
            esc_html(&h.kind_tag), h.delta_ns, h.total_ns, esc_html(&h.detail)
        ));
    }
    let objective = rep.optimization.as_ref().map(|search| {
        format!("<p>Objective · {}</p>", esc_html(&search.summary()))
    }).unwrap_or_default();
    let notes: String = rep.notes.iter().map(|n| format!("<li>{}</li>", esc_html(n))).collect();
    let verdict = rep.verdict();
    let vclass = match verdict {
        crate::core::Verdict::Verified => "ok",
        crate::core::Verdict::Unverified => "warn",
        crate::core::Verdict::Failed => "bad",
    };
    format!(
        r#"<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Build report: {proj}</title>
<style>
:root{{--fg:#1d2126;--muted:#57606a;--line:#dee2e7;--bg:#fff;--alt:#f6f7f9;--ok:#1a7f37;--warn:#9a6700;--bad:#cf222e;--acc:#2366e6}}
@media (prefers-color-scheme:dark){{:root{{--fg:#f1f6fd;--muted:#acbcd1;--line:#50637b;--bg:#0f151f;--alt:#202c3c;--ok:#6be1af;--warn:#ffce74;--bad:#ff9da5;--acc:#84bbff}}}}
body{{font:14px/1.5 Inter,system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--fg);background:var(--bg);max-width:980px;margin:32px auto;padding:0 20px}}
h1{{font-size:22px;margin:0 0 4px}} h2{{font-size:16px;margin:28px 0 8px}} .muted{{color:var(--muted)}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin:18px 0}}
.card{{border:1px solid var(--line);border-radius:10px;padding:12px 14px;background:var(--alt)}}
.k{{font-size:12px;color:var(--muted)}} .v{{font-size:22px;font-weight:600}}
.ok{{color:var(--ok)}} .warn{{color:var(--warn)}} .bad{{color:var(--bad)}}
table{{width:100%;border-collapse:collapse}} th,td{{padding:7px 10px;border-bottom:1px solid var(--line);text-align:left}}
th{{font-size:12px;color:var(--muted);font-weight:600}} td.n{{text-align:right;font-variant-numeric:tabular-nums}}
.bar{{display:inline-block;width:120px;height:6px;border-radius:3px;background:var(--line);margin-right:8px;vertical-align:middle;overflow:hidden}}
.bar>span{{display:block;height:100%;background:var(--acc)}} code{{font:12px "JetBrains Mono",ui-monospace,monospace}}
</style></head><body>
<h1>Build report: {proj}</h1>
<div class="muted">{dev} ({part}) · generated by LogicRook Studio {ver} on {when}</div>
<div class="grid">
  <div class="card"><div class="k">Result</div><div class="v {vclass}">{verdict}</div></div>
  <div class="card"><div class="k">Fmax</div><div class="v">{fmax:.2} MHz</div><div class="k">{caption} · {tstat}</div></div>
  <div class="card"><div class="k">Post-route simulation</div><div class="v">{chk}</div><div class="k">{chk_l}</div></div>
  <div class="card"><div class="k">Formal equivalence</div><div class="v">{frm}</div><div class="k">{frm_l}</div></div>
</div>
{objective}
{notes_block}
<h2>Resource utilization</h2>
<table><tr><th>Resource</th><th>Used</th><th>Available</th><th>Utilization</th></tr>{util_rows}</table>
{seeds_block}
{crit_block}
<p class="muted">Bitstream SHA-256: <code>{sha}</code></p>
</body></html>"#,
        proj = esc_html(project),
        dev = esc_html(&rep.device),
        part = esc_html(&rep.part),
        ver = APP_VERSION,
        when = format_utc_compact(now_secs()),
        vclass = vclass,
        verdict = verdict.label(),
        fmax = rep.fmax,
        caption = esc_html(&rep.frequency_caption()),
        tstat = state_word(&rep.timing_state).to_lowercase(),
        chk = state_word(&rep.check_state),
        chk_l = esc_html(&rep.check_line),
        frm = state_word(&rep.formal_state),
        frm_l = esc_html(&rep.formal_line),
        notes_block = if notes.is_empty() { String::new() } else { format!("<h2>Notes</h2><ul>{notes}</ul>") },
        util_rows = util_rows,
        seeds_block = if seed_rows.is_empty() {
            String::new()
        } else {
            format!("<h2>Place-and-route seeds</h2><p>{}</p><table><tr><th>Seed</th><th>Fmax (MHz)</th><th>Time (s)</th><th>Routing</th></tr>{seed_rows}</table>", seed_summary(rep))
        },
        crit_block = if hop_rows.is_empty() {
            String::new()
        } else {
            format!(
                "<h2>Critical path</h2><p class=muted>{:.2} ns total: {:.2} ns logic, {:.2} ns routing</p><table><tr><th>Step</th><th>Incr (ns)</th><th>Total (ns)</th><th>Element</th></tr>{hop_rows}</table>",
                analysis.total_ns, analysis.logic_ns, analysis.route_ns
            )
        },
        sha = esc_html(&rep.sha256),
    )
}

fn esc_html(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

// =========================================================================
// ZIP archive (store method, no dependencies)
// =========================================================================

fn dos_datetime(unix_secs: u64) -> (u16, u16) {
    let s = format_utc_compact(unix_secs); // "YYYY-MM-DD HH:MM UTC"
    let num = |a: usize, b: usize| s.get(a..b).and_then(|x| x.parse::<u16>().ok()).unwrap_or(0);
    let (y, mo, d, h, mi) = (num(0, 4), num(5, 7), num(8, 10), num(11, 13), num(14, 16));
    let date = ((y.saturating_sub(1980)) << 9) | (mo << 5) | d.max(1);
    let time = (h << 11) | (mi << 5);
    (time, date)
}

pub fn write_store_zip(out_path: &Path, entries: &[(String, Vec<u8>)]) -> Result<(), String> {
    if entries.len() > u16::MAX as usize {
        return Err("Too many files for a ZIP archive.".into());
    }
    let (mtime, mdate) = dos_datetime(now_secs());
    let mut out = Vec::new();
    let mut central = Vec::new();
    for (name, data) in entries {
        let name_b = name.as_bytes();
        if name_b.len() > u16::MAX as usize {
            return Err("Archive entry file name is too long.".into());
        }
        let next_end = (out.len() as u64)
            .checked_add(30)
            .and_then(|n| n.checked_add(name_b.len() as u64))
            .and_then(|n| n.checked_add(data.len() as u64));
        if data.len() as u64 >= u32::MAX as u64 || next_end.is_none_or(|n| n >= u32::MAX as u64) {
            return Err("Archive too large (over 4 GB).".into());
        }
        let crc = crc32_ieee(data);
        let size = data.len() as u32;
        let offset = out.len() as u32;
        let flags: u16 = 1 << 11; // UTF-8 file names
        out.extend_from_slice(&0x0403_4b50u32.to_le_bytes());
        out.extend_from_slice(&20u16.to_le_bytes());
        out.extend_from_slice(&flags.to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes());
        out.extend_from_slice(&mtime.to_le_bytes());
        out.extend_from_slice(&mdate.to_le_bytes());
        out.extend_from_slice(&crc.to_le_bytes());
        out.extend_from_slice(&size.to_le_bytes());
        out.extend_from_slice(&size.to_le_bytes());
        out.extend_from_slice(&(name_b.len() as u16).to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes());
        out.extend_from_slice(name_b);
        out.extend_from_slice(data);

        central.extend_from_slice(&0x0201_4b50u32.to_le_bytes());
        central.extend_from_slice(&20u16.to_le_bytes());
        central.extend_from_slice(&20u16.to_le_bytes());
        central.extend_from_slice(&flags.to_le_bytes());
        central.extend_from_slice(&0u16.to_le_bytes());
        central.extend_from_slice(&mtime.to_le_bytes());
        central.extend_from_slice(&mdate.to_le_bytes());
        central.extend_from_slice(&crc.to_le_bytes());
        central.extend_from_slice(&size.to_le_bytes());
        central.extend_from_slice(&size.to_le_bytes());
        central.extend_from_slice(&(name_b.len() as u16).to_le_bytes());
        central.extend_from_slice(&[0u8; 12]);
        central.extend_from_slice(&offset.to_le_bytes());
        central.extend_from_slice(name_b);
    }
    if central.len() as u64 >= u32::MAX as u64
        || (out.len() as u64)
            .checked_add(central.len() as u64)
            .and_then(|n| n.checked_add(22))
            .is_none_or(|n| n >= u32::MAX as u64)
    {
        return Err("Archive too large (over 4 GB).".into());
    }
    let cd_offset = out.len() as u32;
    let cd_size = central.len() as u32;
    let count = entries.len() as u16;
    out.extend_from_slice(&central);
    out.extend_from_slice(&0x0605_4b50u32.to_le_bytes());
    out.extend_from_slice(&[0u8; 4]);
    out.extend_from_slice(&count.to_le_bytes());
    out.extend_from_slice(&count.to_le_bytes());
    out.extend_from_slice(&cd_size.to_le_bytes());
    out.extend_from_slice(&cd_offset.to_le_bytes());
    out.extend_from_slice(&0u16.to_le_bytes());
    crate::core::replace_file(out_path, out).map_err(|e| format!("Cannot write the archive: {e}"))
}

fn crc32_ieee(data: &[u8]) -> u32 {
    static TABLE: OnceLock<[u32; 256]> = OnceLock::new();
    let table = TABLE.get_or_init(|| {
        let mut t = [0u32; 256];
        for i in 0..256 {
            let mut c = i as u32;
            for _ in 0..8 {
                c = if c & 1 != 0 { (c >> 1) ^ 0xEDB8_8320 } else { c >> 1 };
            }
            t[i] = c;
        }
        t
    });
    let mut crc = 0xFFFF_FFFFu32;
    for &b in data {
        crc = (crc >> 8) ^ table[((crc ^ b as u32) & 0xFF) as usize];
    }
    !crc
}

/// Asks for a file name and exports the project. Returns the file, and what the user should know about it.
pub fn export_project_zip_dialog(
    project: &str,
    project_dir: Option<&Path>,
    report: Option<&BuildReport>,
    analysis: &AnalysisView,
) -> Result<Option<(PathBuf, Option<String>)>, String> {
    let Some(dst) = rfd::FileDialog::new()
        .set_file_name(format!("{}.zip", sanitize_ident(project)))
        .add_filter("ZIP archive", &["zip"])
        .save_file()
    else {
        return Ok(None);
    };
    let note = export_project_zip(&dst, project, project_dir, report, analysis)?;
    Ok(Some((dst, note)))
}

/// Collect project sources (recursively, skipping build output), the report and the bitstream.
fn export_project_zip(
    dst: &Path,
    project: &str,
    project_dir: Option<&Path>,
    report: Option<&BuildReport>,
    analysis: &AnalysisView,
) -> Result<Option<String>, String> {
    let mut zip = Export::default();
    if let Some(dir) = project_dir {
        zip.add_folder(dir, "", 0, &fs::canonicalize(dir).map_err(|e| e.to_string())?)?;
    }
    if let Some(rep) = report {
        zip.entries.push(("report/build_report.md".into(), build_markdown_report(project, rep, analysis).into_bytes()));
        zip.entries.push(("report/build_report.html".into(), build_html_report(project, rep, analysis).into_bytes()));
        if let Some(bit) = find_primary_bitstream(rep) {
            let bn = bit.file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_else(|| "design.bin".into());
            match fs::read(&bit) {
                Ok(bytes) => zip.entries.push((format!("bitstream/{bn}"), bytes)),
                Err(e) => zip.left_out.push(format!("{bn} ({e})")),
            }
        }
    }
    write_store_zip(dst, &zip.entries)?;
    let list = |names: &[String]| match names.len() {
        n @ 0..=5 => (n > 0).then(|| names.join(", ")),
        n => Some(format!("{} and {} more", names[..5].join(", "), n - 5)),
    };
    let notes = [
        list(&zip.outside).map(|names| format!("It has files from outside of the project, through these links: {names}. Check them before you share it.")),
        list(&zip.left_out).map(|names| format!("Left out: {names}.")),
    ];
    let notes = notes.into_iter().flatten().collect::<Vec<_>>().join(" ");
    Ok((!notes.is_empty()).then_some(notes))
}

#[derive(Default)]
struct Export {
    entries: Vec<(String, Vec<u8>)>,
    bytes: u64,
    /// Links of the project to other places. Their files are in the archive.
    outside: Vec<String>,
    left_out: Vec<String>,
}

impl Export {
    /// `within` is the name of `dir` in the project, with a slash, and `project` the real path of the project.
    fn add_folder(&mut self, dir: &Path, within: &str, depth: usize, project: &Path) -> Result<(), String> {
        const MAX_BYTES: u64 = 64 * 1024 * 1024;
        // The archive is put together in memory.
        const MAX_TOTAL: u64 = 1024 * 1024 * 1024;
        let mut items: Vec<_> = fs::read_dir(dir).map_err(|e| e.to_string())?.flatten().collect();
        items.sort_by_key(|e| e.file_name());
        for e in items {
            let name = e.file_name().to_string_lossy().to_string();
            if name.starts_with('.') || ["build", "target", "__pycache__"].contains(&name.as_str()) {
                continue;
            }
            let (path, rel) = (e.path(), format!("{within}{name}"));
            if depth > 6 || self.entries.len() > 5000 {
                let why = if depth > 6 { "too many folders deep" } else { "more than 5000 files" };
                self.left_out.push(format!("{rel} ({why})"));
                continue;
            }
            // Of a link, this is the file or folder that it leads to.
            let meta = match fs::metadata(&path) {
                Ok(meta) => meta,
                Err(e) => {
                    self.left_out.push(format!("{rel} ({e})"));
                    continue;
                }
            };
            if e.file_type().is_ok_and(|t| t.is_symlink()) && !fs::canonicalize(&path).is_ok_and(|to| to.starts_with(project)) {
                self.outside.push(rel.clone());
            }
            if meta.is_dir() {
                self.add_folder(&path, &format!("{rel}/"), depth + 1, project)?;
            } else if meta.len() > MAX_BYTES {
                self.left_out.push(format!("{rel} (over 64 MB)"));
            } else if meta.is_file() && self.bytes + meta.len() > MAX_TOTAL {
                self.left_out.push(format!("{rel} (the archive would be over 1 GB)"));
            } else if meta.is_file() {
                self.bytes += meta.len();
                match fs::read(&path) {
                    Ok(bytes) => self.entries.push((format!("src/{rel}"), bytes)),
                    Err(e) => self.left_out.push(format!("{rel} ({e})")),
                }
            }
        }
        Ok(())
    }
}

// =========================================================================
// Device programming
// =========================================================================

#[derive(Clone, Debug, Default)]
pub struct ProgrammerState {
    /// Programmer tools found on PATH, with their version line.
    pub tools: Vec<(String, String)>,
    pub detected: bool,
    pub cables: Vec<String>,
    pub log_lines: Vec<String>,
    pub busy: bool,
    pub flash_mode: bool,
    pub extra_args: String,
    pub confirm_open: bool,
    pub pending_cmd: Vec<String>,
    pub pending_bitstream: String,
    pub pending_sha256: String,
    pub pending_flash: bool,
    pub pending_dfu: bool,
    pub last_result: Option<bool>,
}

#[derive(Clone, Debug)]
pub enum ProgEvent {
    /// (tools, cable/device lines, log)
    DetectDone(Vec<(String, String)>, Vec<String>, Vec<String>),
    Log(String),
    Done(i32),
}

fn hidden(cmd: &mut Command) -> &mut Command {
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);
    cmd
}

fn resolved_toolchain_bin(root: &Path) -> PathBuf {
    if let Some(tc) = crate::engine::NativeToolchain::detect(root) {
        return tc.bin_dir;
    }
    if let Some(p) = crate::packs::trusted_env_dir_os(std::env::var_os("FPGAFLOW_TOOLCHAIN")) {
        return p.join("bin");
    }
    root.join("toolchain").join("bin")
}

/// Resolves a programmer executable via FPGAFLOW_PROGRAMMER, managed/linked programmer pack, the
/// resolved toolchain bin directory, or absolute `PATH` entries. Never returns a bare executable name.
pub fn tool_path(root: &Path, name: &str) -> Option<PathBuf> {
    let bundled_bin = resolved_toolchain_bin(root);
    tool_path_with(
        &bundled_bin,
        name,
        crate::packs::env_dir(crate::packs::ToolPack::Programmer),
        crate::packs::resolve_pack_dir(crate::packs::ToolPack::Programmer),
        &crate::packs::system_path_dirs(),
    )
}

pub(crate) fn tool_path_with(
    bundled_bin: &Path,
    name: &str,
    env_dir: Option<PathBuf>,
    pack_dir: Option<PathBuf>,
    path_dirs: &[PathBuf],
) -> Option<PathBuf> {
    if let Some(dir) = env_dir.and_then(|d| crate::packs::trusted_env_dir_path(&d)) {
        if let Some(found) = crate::packs::find_tool_in_dir(&dir, name) {
            return Some(found);
        }
    }
    if let Some(dir) = pack_dir.and_then(|d| crate::packs::trusted_env_dir_path(&d)) {
        if let Some(found) = crate::packs::find_tool_in_dir(&dir, name) {
            return Some(found);
        }
    }
    if let Some(bin) = crate::packs::trusted_env_dir_path(bundled_bin) {
        let exe = if cfg!(windows) { format!("{name}.exe") } else { name.to_string() };
        let local = bin.join(&exe);
        if crate::packs::is_real_executable(&local) {
            return Some(local);
        }
    }
    crate::packs::find_in_path_dirs(name, path_dirs)
}

fn prepend_exe_parent_to_path(cmd: &mut Command, exe: &Path) {
    if let Some(parent) = exe.parent().filter(|p| !p.as_os_str().is_empty()) {
        let cur = std::env::var_os("PATH").unwrap_or_default();
        if let Ok(joined) = std::env::join_paths(
            std::iter::once(parent.to_path_buf()).chain(std::env::split_paths(&cur)),
        ) {
            cmd.env("PATH", joined);
        }
    }
}

pub fn spawn_detect_programmers(root: PathBuf, tx: Sender<ProgEvent>, wake: impl Fn() + Send + 'static) {
    std::thread::spawn(move || {
        let mut tools = Vec::new();
        let mut cables = Vec::new();
        let mut logs = Vec::new();
        for (tool, ver_args) in [("openFPGALoader", "--Version"), ("iceprog", "--help"), ("ecpprog", "--help")] {
            let Some(path) = tool_path(&root, tool) else {
                continue;
            };
            let mut c = Command::new(&path);
            prepend_exe_parent_to_path(&mut c, &path);
            c.arg(ver_args).stdout(Stdio::piped()).stderr(Stdio::piped());
            if let Ok(o) = hidden(&mut c).output() {
                let txt = format!("{}{}", String::from_utf8_lossy(&o.stdout), String::from_utf8_lossy(&o.stderr));
                let ver = txt.lines().map(str::trim).find(|l| !l.is_empty()).unwrap_or("").chars().take(80).collect();
                tools.push((tool.to_string(), ver));
            }
        }
        if tools.iter().any(|(t, _)| t == "openFPGALoader") {
            if let Some(path) = tool_path(&root, "openFPGALoader") {
                let mut c = Command::new(&path);
                prepend_exe_parent_to_path(&mut c, &path);
                c.arg("--detect").stdout(Stdio::piped()).stderr(Stdio::piped());
                if let Ok(o) = hidden(&mut c).output() {
                    let txt = format!("{}{}", String::from_utf8_lossy(&o.stdout), String::from_utf8_lossy(&o.stderr));
                    for l in txt.lines().map(str::trim).filter(|l| !l.is_empty()) {
                        logs.push(l.to_string());
                        let lo = l.to_lowercase();
                        if lo.contains("model") || lo.contains("idcode") || lo.contains("manufacturer") || lo.contains("family") {
                            cables.push(l.to_string());
                        }
                    }
                }
            }
        }
        let _ = tx.send(ProgEvent::DetectDone(tools, cables, logs));
        wake();
    });
}

/// Whether hardware programming is enabled for `flow` in Studio.
pub fn programming_supported(flow: &str) -> bool {
    !matches!(flow, "cyclonev" | "gatemate" | "synth" | "open" | "gowin")
        && !crate::core::is_series7(flow)
}

/// Strict allowlist pairing every supported `BOARD=` preset ID or alias from `design.cfg`
/// with `(expected_flow, openFPGALoader_board_profile)`. Unknown or untrusted values return
/// `None` and are never forwarded to the programmer.
pub fn openfpgaloader_board_spec(board_id: &str) -> Option<(&'static str, &'static str)> {
    match board_id.trim().to_ascii_lowercase().as_str() {
        // Lattice iCE40
        "icestick" | "icebreaker" | "ice40hx8k" | "up5k-breakout" | "upduino" | "nandland" | "blinkevn" => {
            Some(("ice40", "ice40_generic"))
        }
        "fomu" => Some(("ice40", "fomu")),
        // Lattice ECP5
        "ulx3s" => Some(("ecp5", "ulx3s")),
        "orangecrab" | "orangecrab02" => Some(("ecp5", "orangeCrab")),
        "ecp5evn" => Some(("ecp5", "ecp5_evn")),
        "colorlight5a" | "colorlight" => Some(("ecp5", "colorlight")),
        "ecpix545f" | "ecpix585f" => Some(("ecp5", "ecpix5")),
        // Lattice MachXO2 / MachXO3
        "iceminer" => Some(("machxo2", "machXO3SK")),
        // Lattice Nexus
        "lifcl" => Some(("nexus", "crosslinknx_evn")),
        _ => None,
    }
}

/// Verified `openFPGALoader -b <name>` board profile for `board_id`, regardless of flow.
pub fn openfpgaloader_board(board_id: &str) -> Option<&'static str> {
    openfpgaloader_board_spec(board_id).map(|(_, profile)| profile)
}

/// Verified `openFPGALoader -b <name>` board profile only when `board_id` belongs to `flow`.
pub fn openfpgaloader_board_for_flow(flow: &str, board_id: &str) -> Option<&'static str> {
    let (expected_flow, profile) = openfpgaloader_board_spec(board_id)?;
    (expected_flow == flow).then_some(profile)
}

/// Default `openFPGALoader` option string (`-b <profile>`) for a Lattice flow + `BOARD=` preset.
pub fn default_openfpgaloader_args(flow: &str, board_id: Option<&str>) -> String {
    if !matches!(flow, "ice40" | "ecp5" | "machxo2" | "nexus") {
        return String::new();
    }
    let Some(id) = board_id.map(str::trim).filter(|s| !s.is_empty()) else {
        return String::new();
    };
    let Some(profile) = openfpgaloader_board_for_flow(flow, id) else {
        return String::new();
    };
    format!("-b {profile}")
}

/// Whether an `openFPGALoader` board profile programs via USB DFU (which writes flash directly
/// and cannot perform volatile SRAM-only loads).
pub fn is_dfu_board_profile(profile: &str) -> bool {
    matches!(
        profile.trim().to_ascii_lowercase().as_str(),
        "fomu"
            | "orangecrab"
            | "orangecrab02"
            | "icebreaker-bitsy"
            | "icebreaker_bitsy"
            | "tinyfpga"
            | "tinyfpga_bx"
            | "tinybx"
    )
}

fn parsed_openfpgaloader_flags(extra_args: &str) -> (Vec<String>, Option<String>, Option<String>, bool, bool) {
    let words = split_shell_words(extra_args)
        .unwrap_or_else(|_| extra_args.split_whitespace().map(str::to_string).collect());
    let mut board = None;
    let mut cable = None;
    let mut has_flash = false;
    let mut has_sram = false;
    let mut i = 0;
    while i < words.len() {
        let w = words[i].as_str();
        if w == "-b" || w == "--board" {
            if let Some(val) = words.get(i + 1) {
                board = Some(val.clone());
                i += 2;
                continue;
            }
        } else if let Some(val) = w.strip_prefix("--board=") {
            board = Some(val.to_string());
        } else if w == "-c" || w == "--cable" {
            if let Some(val) = words.get(i + 1) {
                cable = Some(val.clone());
                i += 2;
                continue;
            }
        } else if let Some(val) = w.strip_prefix("--cable=") {
            cable = Some(val.to_string());
        } else if w == "-f" || w == "--write-flash" || w == "--flash" {
            has_flash = true;
        } else if w == "-m" || w == "--write-sram" || w == "--sram" {
            has_sram = true;
        }
        i += 1;
    }
    (words, board, cable, has_flash, has_sram)
}

/// Whether the configured `(flow, board_id)` is a USB DFU board whose built-in bootloader writes
/// flash directly instead of volatile SRAM.
pub fn is_dfu_board(flow: &str, board_id: Option<&str>) -> bool {
    let Some(id) = board_id.map(str::trim).filter(|s| !s.is_empty()) else {
        return false;
    };
    if let Some(profile) = openfpgaloader_board_for_flow(flow, id) {
        return is_dfu_board_profile(profile);
    }
    flow == "ice40" && is_dfu_board_profile(id)
}

/// Whether `openFPGALoader` will use a USB DFU target for this `(flow, board_id, extra_args)`.
/// Honors the configured `board_id` whenever `extra_args` does not explicitly override `-b` or
/// select a non-DFU `-c` cable (so options like `-v` on Fomu/OrangeCrab still enforce DFU rules).
pub fn is_dfu_openfpgaloader(flow: &str, board_id: Option<&str>, extra_args: &str) -> bool {
    let (_words, board_flag, cable_flag, _, _) = parsed_openfpgaloader_flags(extra_args);
    if cable_flag.as_deref().is_some_and(|c| c.eq_ignore_ascii_case("dfu")) {
        return true;
    }
    if let Some(b) = board_flag.as_deref() {
        return is_dfu_board_profile(b);
    }
    if cable_flag.is_some() {
        return false;
    }
    is_dfu_board(flow, board_id)
}

/// Whether volatile SRAM-only loading is supported for this `(tool, flow, board_id, extra_args)`.
pub fn sram_supported(tool: &str, flow: &str, board_id: Option<&str>, extra_args: &str) -> Result<(), &'static str> {
    if !programming_supported(flow) {
        return Err("Programming is unavailable for this target.");
    }
    if tool == "openFPGALoader" {
        let (_, _, _, has_flash, has_sram) = parsed_openfpgaloader_flags(extra_args);
        if has_flash && has_sram {
            return Err("Programmer options cannot combine flash (-f) and SRAM (-m) flags.");
        }
        if is_dfu_openfpgaloader(flow, board_id, extra_args) {
            return Err("This board uses a USB DFU bootloader, which writes flash directly and does not support volatile SRAM loading. Use Flash instead.");
        }
        if has_flash {
            return Err("Programmer options request flash writing (-f / --write-flash), so SRAM loading is unavailable.");
        }
    }
    Ok(())
}

/// Whether flash programming is supported for this `(tool, flow, extra_args)` combination,
/// rejecting contradictory SRAM-only flags (such as `-m` / `--sram`) in programmer options.
pub fn flash_supported_with_args(tool: &str, flow: &str, extra_args: &str) -> Result<(), &'static str> {
    flash_supported(flow)?;
    if tool == "openFPGALoader" {
        let (_, _, _, has_flash, has_sram) = parsed_openfpgaloader_flags(extra_args);
        if has_flash && has_sram {
            return Err("Programmer options cannot combine flash (-f) and SRAM (-m) flags.");
        }
        if has_sram {
            return Err("Programmer options request SRAM loading (-m / --sram), which conflicts with Flash programming.");
        }
    }
    Ok(())
}

/// Matches a project's `BOARD=` ID (or device/package fallback) to a Virtual FPGA board preset.
/// Returns `None` to use the Generic FPGA panel when no specific board matches.
pub fn match_virtual_board(board_id: Option<&str>, device: &str, package: &str) -> Option<BoardPreset> {
    if let Some(id) = board_id.map(str::trim).filter(|s| !s.is_empty()) {
        if let Some(b) = virtual_boards().find(|b| b.id.eq_ignore_ascii_case(id)) {
            return Some(*b);
        }
        if let Some(b) = virtual_boards().find(|b| b.board.eq_ignore_ascii_case(id)) {
            return Some(*b);
        }
    }
    let dev = device.trim();
    if dev.is_empty() {
        return None;
    }
    let base_dev = dev.split(':').next().unwrap_or(dev);
    let dev_match = |b: &BoardPreset| {
        let b_base = b.device.split(':').next().unwrap_or(b.device);
        b.device.eq_ignore_ascii_case(dev) || b_base.eq_ignore_ascii_case(base_dev)
    };
    let pkg = package.trim();
    if !pkg.is_empty() {
        if let Some(b) = virtual_boards().find(|b| dev_match(b) && b.package.eq_ignore_ascii_case(pkg)) {
            return Some(*b);
        }
    }
    virtual_boards().find(|b| dev_match(b)).copied()
}

/// Programmer tools that can program a family, in order of preference.
pub fn tools_for_flow(flow: &str) -> &'static [&'static str] {
    match flow {
        "cyclonev" | "gatemate" | "synth" => &[],
        "ice40" => &["iceprog", "openFPGALoader"],
        "ecp5" => &["ecpprog", "openFPGALoader"],
        _ => &["openFPGALoader"],
    }
}

/// Programmer tools in preference order for `(flow, board_id)`. On USB DFU boards (Fomu,
/// OrangeCrab), `openFPGALoader` is preferred first so DFU transport rules apply by default even
/// when `iceprog` or `ecpprog` is also installed.
pub fn preferred_tools_for_target(flow: &str, board_id: Option<&str>) -> &'static [&'static str] {
    if is_dfu_board(flow, board_id) {
        match flow {
            "ice40" => &["openFPGALoader", "iceprog"],
            "ecp5" => &["openFPGALoader", "ecpprog"],
            _ => tools_for_flow(flow),
        }
    } else {
        tools_for_flow(flow)
    }
}

/// Whether flash programming is possible for this family with the files the flow produces.
pub fn flash_supported(flow: &str) -> Result<(), &'static str> {
    match flow {
        "cyclonev" | "gatemate" | "synth" => Err("Programming is unavailable for this target."),
        "gowin" => Err("Gowin programming has not been validated.".into()),
        "artix7" | "spartan7" | "kintex7" | "zynq7" => Err("Xilinx 7-series flash programming has not been validated."),
        "machxo2" => Err("Writing MachXO flash needs a JEDEC file, which this flow does not produce. Load to SRAM instead."),
        _ => Ok(()),
    }
}

/// Tokenizes shell-style arguments, preserving single- and double-quoted strings with spaces.
/// Inside double quotes `\"` and `\\` unescape; other backslashes stay literal (preserving Windows paths).
pub fn split_shell_words(input: &str) -> Result<Vec<String>, String> {
    let mut words = Vec::new();
    let mut cur = String::new();
    let mut in_token = false;
    let mut quote: Option<char> = None;
    let mut chars = input.chars().peekable();
    while let Some(ch) = chars.next() {
        match quote {
            Some('\'') => {
                if ch == '\'' {
                    quote = None;
                } else {
                    cur.push(ch);
                }
            }
            Some('"') => {
                if ch == '"' {
                    quote = None;
                } else if ch == '\\' {
                    if let Some(&next) = chars.peek() {
                        if next == '"' || next == '\\' {
                            cur.push(chars.next().unwrap());
                        } else {
                            cur.push('\\');
                        }
                    } else {
                        cur.push('\\');
                    }
                } else {
                    cur.push(ch);
                }
            }
            None => {
                if ch.is_whitespace() {
                    if in_token {
                        words.push(std::mem::take(&mut cur));
                        in_token = false;
                    }
                } else if ch == '\'' || ch == '"' {
                    quote = Some(ch);
                    in_token = true;
                } else {
                    cur.push(ch);
                    in_token = true;
                }
            }
            Some(_) => unreachable!(),
        }
    }
    if quote.is_some() {
        return Err("Unclosed quote in programmer options.".into());
    }
    if in_token {
        words.push(cur);
    }
    Ok(words)
}

pub fn build_prog_command(
    root: &Path,
    tool: &str,
    flow: &str,
    bitstream: &Path,
    flash: bool,
    extra_args: &str,
) -> Vec<String> {
    build_prog_command_with_board(root, tool, flow, None, bitstream, flash, extra_args)
        .unwrap_or_default()
}

pub fn build_prog_command_with_board(
    root: &Path,
    tool: &str,
    flow: &str,
    board_id: Option<&str>,
    bitstream: &Path,
    flash: bool,
    extra_args: &str,
) -> Result<Vec<String>, String> {
    if flash {
        flash_supported_with_args(tool, flow, extra_args).map_err(str::to_string)?;
    } else {
        sram_supported(tool, flow, board_id, extra_args).map_err(str::to_string)?;
    }
    let bit = bitstream.to_string_lossy().to_string();
    let exe = tool_path(root, tool)
        .unwrap_or_else(|| PathBuf::from(tool))
        .to_string_lossy()
        .to_string();
    let mut v = vec![exe];
    match tool {
        "iceprog" | "ecpprog" => {
            if !flash {
                v.push("-S".into());
            }
            // Extra options are strictly scoped to openFPGALoader; never forward them
            // to iceprog/ecpprog (e.g. `iceprog -b` bulk-erases the SPI flash chip!).
        }
        "openFPGALoader" => {
            let extra = split_shell_words(extra_args)?;
            let (_, board_flag, cable_flag, has_flash_flag, has_sram_flag) =
                parsed_openfpgaloader_flags(extra_args);
            if board_flag.is_none() && cable_flag.is_none() {
                let default_args = default_openfpgaloader_args(flow, board_id);
                if !default_args.is_empty() {
                    v.extend(default_args.split_whitespace().map(str::to_string));
                } else if extra.is_empty() && flow == "ice40" {
                    v.push("-b".into());
                    v.push("ice40_generic".into());
                }
            }
            if flash {
                if !has_flash_flag {
                    v.push("-f".into());
                }
            } else if !has_sram_flag {
                v.push("-m".into());
            }
            v.extend(extra);
        }
        _ => {
            if flash {
                v.push("-f".into());
            } else {
                v.push("-m".into());
            }
        }
    }
    v.push(bit);
    Ok(v)
}

fn programmer(args: &[String]) -> Command {
    // On Linux and macOS its next message after Studio was closed would end it (SIGPIPE).
    #[cfg(unix)]
    let mut cmd = Command::new("sh");
    #[cfg(unix)]
    cmd.args(["-c", "trap '' PIPE; exec \"$0\" \"$@\""]).args(args);
    #[cfg(not(unix))]
    let mut cmd = Command::new(&args[0]);
    #[cfg(not(unix))]
    cmd.args(&args[1..]);
    if let Some(first) = args.first() {
        prepend_exe_parent_to_path(&mut cmd, Path::new(first));
    }
    hidden(&mut cmd).stdout(Stdio::piped()).stderr(Stdio::piped());
    cmd
}

/// Starts a programmer and sends its output. Nothing stops it, not even closing Studio: a half
/// written flash can leave the board without a design.
pub fn spawn_program_hardware(mut cmd_args: Vec<String>, tx: Sender<ProgEvent>, wake: impl Fn() + Send + Sync + 'static) {
    std::thread::spawn(move || {
        if cmd_args.is_empty() {
            let _ = tx.send(ProgEvent::Done(1));
            wake();
            return;
        }
        // Never pass a bare/relative executable name to Command::new (prevents CWD hijacking).
        if !Path::new(&cmd_args[0]).is_absolute() {
            match crate::packs::find_in_path(&cmd_args[0]) {
                Some(resolved) => cmd_args[0] = resolved.to_string_lossy().into_owned(),
                None => {
                    let _ = tx.send(ProgEvent::Log(format!(
                        "Could not find {} on PATH or in a configured programmer pack.",
                        cmd_args[0]
                    )));
                    let _ = tx.send(ProgEvent::Done(127));
                    wake();
                    return;
                }
            }
        }
        let shown: Vec<String> = cmd_args
            .iter()
            .enumerate()
            .map(|(i, a)| {
                if i == 0 {
                    Path::new(a).file_stem().map(|s| s.to_string_lossy().to_string()).unwrap_or_else(|| a.clone())
                } else if a.contains(' ') {
                    format!("\"{a}\"")
                } else {
                    a.clone()
                }
            })
            .collect();
        let log = |line: String| {
            let _ = tx.send(ProgEvent::Log(line));
            wake();
        };
        log(format!("> {}", shown.join(" ")));
        let rc = match programmer(&cmd_args).spawn() {
            Ok(mut child) => {
                fn forward(pipe: Option<impl std::io::Read>, log: impl Fn(String)) {
                    use std::io::BufRead;
                    if let Some(pipe) = pipe {
                        std::io::BufReader::new(pipe).lines().map_while(Result::ok).for_each(log);
                    }
                }
                let (out, err) = (child.stdout.take(), child.stderr.take());
                std::thread::scope(|s| {
                    s.spawn(|| forward(err, log));
                    forward(out, log);
                });
                child.wait().ok().and_then(|s| s.code()).unwrap_or(-1)
            }
            Err(e) => {
                log(format!("Could not start {}: {e}", shown[0]));
                127
            }
        };
        let _ = tx.send(ProgEvent::Done(rc));
        wake();
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn settings_are_saved_only_where_they_were_read() {
        let dir = std::env::temp_dir().join(format!("studio_settings_{}", std::process::id()));
        let path = dir.join("settings.json");
        let mut settings = StudioSettings::load_from(&path);
        settings.push_recent(Path::new("a"));
        assert_eq!(StudioSettings::load_from(&path).recent_projects, ["a"]);
        assert!(!fs::read_to_string(&path).unwrap().contains("\"file\""));
        fs::remove_dir_all(&dir).unwrap();

        // The defaults that tests use have no file.
        let real = || fs::metadata(settings_path()).and_then(|m| m.modified()).ok();
        let before = real();
        StudioSettings::default().save();
        assert_eq!(real(), before);
    }

    #[test]
    fn receive_pins() {
        let known = [("icestick", "9"), ("icebreaker", "6"), ("ulx3s", "M1"), ("ice40hx8k", "B10"), ("ecp5evn", "P2")];
        for b in virtual_boards() {
            assert_eq!(b.uart_rx, known.iter().find(|(id, _)| *id == b.id).map(|(_, pin)| *pin), "{}", b.id);
        }
        assert!(known.iter().all(|(id, _)| BOARD_PRESETS.iter().any(|b| b.id == *id)));
    }

    #[test]
    fn visible_build_ages_refresh_at_the_next_boundary() {
        for (age, text, delay) in [
            (0, "just now", 60), (59, "just now", 1), (60, "1 min ago", 60),
            (3599, "59 min ago", 1), (3600, "1 h ago", 3600),
            (86_399, "23 h ago", 1), (86_400, "1 day ago", 86_400),
            (172_801, "2 days ago", 86_399),
        ] {
            assert_eq!(age_label(age), (text.into(), delay));
        }
    }

    #[test]
    fn exported_reports_identify_the_saved_route_and_original_times() {
        let r = BuildReport {
            selected_seed: Some(3), timing_state: "met".into(), fmax: 40.52, target_mhz: 40.0, reused: true,
            seeds: vec![crate::core::SeedRow { seed: 3, routing: "A < B".into(), rc: "0".into(), mhz: Some(40.52), seconds: 1.0 }],
            ..Default::default()
        };
        let view = AnalysisView::default();
        let html = build_html_report("Example", &r, &view);
        assert!(html.contains("A &lt; B"));
        for text in [html, build_markdown_report("Example", &r, &view)] {
            assert!(text.contains("Seed 3 selected."));
            assert!(text.contains("Times are from the original build."));
            assert!(text.contains("+0.52 MHz"));
        }
    }

    #[test]
    fn exports_mark_only_the_retained_trials() {
        let r = BuildReport {
            reused_seeds: vec![1], selected_seed: Some(1), verification_reused: true,
            seeds: (1..=2).map(|seed| crate::core::SeedRow {
                seed, rc: "0".into(), seconds: 1.0, mhz: Some(45.0), routing: "Standard".into(),
            }).collect(),
            ..Default::default()
        };
        let view = AnalysisView::default();
        for text in [build_html_report("Example", &r, &view), build_markdown_report("Example", &r, &view)] {
            assert!(text.contains("1 (reused)"));
            assert!(!text.contains("2 (reused)"));
            assert!(text.contains("1 new · 1 reused"));
            assert!(text.contains("winning route and its checks"));
        }
    }

    #[test]
    fn utc_format() {
        assert_eq!(format_utc_compact(0), "1970-01-01 00:00 UTC");
        assert_eq!(format_utc_compact(1_700_000_000), "2023-11-14 22:13 UTC");
    }

    #[test]
    fn safe_names() {
        assert_eq!(safe_file_name("top.v").as_deref(), Some("top.v"));
        assert!(safe_file_name("../x.v").is_none());
        assert!(safe_file_name("a/b.v").is_none());
        assert!(safe_file_name("C:x").is_none());
        assert!(safe_file_name("").is_none());
    }

    #[test]
    fn ident_sanitizer() {
        assert_eq!(sanitize_ident("my project-1"), "my_project_1");
        assert_eq!(sanitize_ident("9lives"), "p9lives");
    }

    #[test]
    fn cfg_roundtrip_preserves_comments() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_cfg_test_{}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        fs::write(dir.join("design.cfg"), "# keep me\nDEVICE=iCE40HX1K\nFREQ=12\n").unwrap();
        write_project_cfg(&dir, &[("DEVICE", "iCE40UP5K".into()), ("PACKAGE", "sg48".into())]).unwrap();
        let s = fs::read_to_string(dir.join("design.cfg")).unwrap();
        assert!(s.contains("# keep me"));
        assert!(s.contains("DEVICE=iCE40UP5K"));
        assert!(s.contains("PACKAGE=sg48"));
        assert!(s.contains("FREQ=12"));
        write_project_cfg(&dir, &[("FREQ", String::new()), ("SPEED", String::new())]).unwrap();
        let s = fs::read_to_string(dir.join("design.cfg")).unwrap();
        assert_eq!(s, "# keep me\nDEVICE=iCE40UP5K\nPACKAGE=sg48\n");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn zip_is_readable_structure() {
        let p = std::env::temp_dir().join(format!("fpgaflow_zip_test_{}.zip", std::process::id()));
        write_store_zip(&p, &[("a.txt".into(), b"hello".to_vec())]).unwrap();
        let b = fs::read(&p).unwrap();
        assert_eq!(&b[0..4], &[0x50, 0x4b, 0x03, 0x04]);
        assert_eq!(crc32_ieee(b"hello"), 0x3610a686);
        let _ = fs::remove_file(&p);
    }

    #[test]
    fn prog_command_by_family() {
        let root = Path::new("/nonexistent");
        let c = build_prog_command(root, "iceprog", "ice40", Path::new("d.bin"), false, "");
        assert_eq!(Path::new(&c[0]).file_stem().and_then(|s| s.to_str()), Some("iceprog"));
        assert_eq!(&c[1..], &["-S", "d.bin"]);
        let c = build_prog_command(root, "openFPGALoader", "ecp5", Path::new("d.bit"), true, "-c ft2232");
        assert_eq!(Path::new(&c[0]).file_stem().and_then(|s| s.to_str()), Some("openFPGALoader"));
        assert_eq!(&c[1..], &["-f", "-c", "ft2232", "d.bit"]);
        assert!(flash_supported("machxo2").is_err());
        assert_eq!(tools_for_flow("nexus"), &["openFPGALoader"]);
    }

    #[test]
    fn programmer_discovery_precedence_env_over_pack_over_bundled_over_path() {
        let base = std::env::temp_dir().join(format!("fpgaflow_prog_prec_{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let exe = if cfg!(windows) { "openFPGALoader.exe" } else { "openFPGALoader" };
        let write_exe = |p: &Path| {
            fs::create_dir_all(p.parent().unwrap()).unwrap();
            fs::write(p, b"").unwrap();
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                fs::set_permissions(p, fs::Permissions::from_mode(0o755)).unwrap();
            }
        };
        let make = |rel: &str| {
            let d = base.join(rel);
            let f = d.join("bin").join(exe);
            write_exe(&f);
            (d, f)
        };
        let (env_d, env_f) = make("env");
        let (pack_d, pack_f) = make("pack");
        let (path_d, path_f) = make("path");
        let custom_tc_bin = base.join("custom_toolchain/bin");
        // Missing tool or relative PATH entries never return a bare executable name!
        assert_eq!(tool_path_with(&custom_tc_bin, "openFPGALoader", None, None, &[]), None);
        assert_eq!(
            tool_path_with(&custom_tc_bin, "openFPGALoader", None, None, &[PathBuf::from("."), PathBuf::from("bin")]),
            None
        );
        // Absolute PATH entry resolves to an absolute executable path.
        let path_dirs = vec![PathBuf::from("."), path_d.join("bin")];
        assert_eq!(
            tool_path_with(&custom_tc_bin, "openFPGALoader", None, None, &path_dirs),
            Some(path_f)
        );
        // Resolved toolchain bin dir (e.g. from FPGAFLOW_TOOLCHAIN / bundle layout) beats PATH
        let bundled_f = custom_tc_bin.join(exe);
        write_exe(&bundled_f);
        assert_eq!(
            tool_path_with(&custom_tc_bin, "openFPGALoader", None, None, &path_dirs),
            Some(bundled_f)
        );
        // Managed/linked pack beats bundled and PATH
        assert_eq!(
            tool_path_with(&custom_tc_bin, "openFPGALoader", None, Some(pack_d.clone()), &path_dirs),
            Some(pack_f)
        );
        // Env var beats pack, bundled and PATH
        assert_eq!(
            tool_path_with(&custom_tc_bin, "openFPGALoader", Some(env_d), Some(pack_d), &path_dirs),
            Some(env_f)
        );
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn extra_args_never_carry_over_to_iceprog_or_ecpprog_and_respect_quotes() {
        let root = Path::new("/nonexistent");
        // BUG-01: `-b ulx3s` from openFPGALoader MUST NOT forward `-b` (bulk-erase!) to iceprog or ecpprog.
        for flash in [false, true] {
            let ice = build_prog_command(root, "iceprog", "ice40", Path::new("d.bin"), flash, "-b ulx3s -c ft2232");
            assert!(!ice.iter().any(|a| a == "-b" || a == "ulx3s" || a == "-c"), "{ice:?}");
            let ecp = build_prog_command(root, "ecpprog", "ecp5", Path::new("d.bit"), flash, "-b ulx3s");
            assert!(!ecp.iter().any(|a| a == "-b" || a == "ulx3s"), "{ecp:?}");
        }
        // Quoted arguments with spaces stay intact for openFPGALoader.
        let ofl = build_prog_command(
            root,
            "openFPGALoader",
            "ecp5",
            Path::new("d.bit"),
            false,
            r#"-c "ft2232 cable" --file-type 'raw bin' -b "C:\My Boards\cfg""#,
        );
        assert_eq!(Path::new(&ofl[0]).file_stem().and_then(|s| s.to_str()), Some("openFPGALoader"));
        assert_eq!(
            &ofl[1..],
            &[
                "-m",
                "-c",
                "ft2232 cable",
                "--file-type",
                "raw bin",
                "-b",
                r"C:\My Boards\cfg",
                "d.bit",
            ]
        );
        assert!(split_shell_words("-c \"unterminated").is_err());
    }

    #[test]
    fn board_preset_persists_board_id_and_populates_openfpgaloader_args() {
        let root = Path::new("/nonexistent");
        let ulx3s = BOARD_PRESETS.iter().find(|b| b.id == "ulx3s").unwrap();
        let files = generate_project_files("demo", &ulx3s.target(), ProjectTemplate::Blinky, ProjectLang::Verilog);
        let cfg = &files.iter().find(|(n, _)| n == "design.cfg").unwrap().1;
        assert!(cfg.lines().any(|l| l == "BOARD=ulx3s"), "{cfg}");

        // Device-only projects must not write BOARD=.
        let dev_only = TargetSpec {
            flow: "ice40".into(),
            device: "iCE40UP5K".into(),
            package: "sg48".into(),
            clk_mhz: 12.0,
            board: None,
        };
        let dev_files = generate_project_files("demo", &dev_only, ProjectTemplate::Blinky, ProjectLang::Verilog);
        let dev_cfg = &dev_files.iter().find(|(n, _)| n == "design.cfg").unwrap().1;
        assert!(!dev_cfg.contains("BOARD="), "{dev_cfg}");

        // Verified Lattice board mappings.
        for (flow, board, expected) in [
            ("ecp5", "ulx3s", "-b ulx3s"),
            ("ecp5", "orangecrab", "-b orangeCrab"),
            ("ecp5", "ecp5evn", "-b ecp5_evn"),
            ("ecp5", "colorlight5a", "-b colorlight"),
            ("ecp5", "ecpix545f", "-b ecpix5"),
            ("ice40", "icestick", "-b ice40_generic"),
            ("ice40", "icebreaker", "-b ice40_generic"),
            ("ice40", "ice40hx8k", "-b ice40_generic"),
            ("ice40", "fomu", "-b fomu"),
            ("machxo2", "iceminer", "-b machXO3SK"),
            ("nexus", "lifcl", "-b crosslinknx_evn"),
        ] {
            assert_eq!(default_openfpgaloader_args(flow, Some(board)), expected, "{flow} {board}");
        }

        // Unsafe characters, unknown boards, and mismatched families (including aliases) are rejected cleanly.
        for bad in ["$(touch pwn)", "ulx3s; id", "-f --evil", "unknown_board", "basys3"] {
            assert_eq!(default_openfpgaloader_args("ecp5", Some(bad)), "", "{bad}");
        }
        assert_eq!(default_openfpgaloader_args("ice40", Some("ulx3s")), "");
        assert_eq!(default_openfpgaloader_args("ice40", Some("colorlight")), "");
        assert_eq!(default_openfpgaloader_args("ice40", Some("colorlight5a")), "");
        assert_eq!(default_openfpgaloader_args("ecp5", Some("colorlight")), "-b colorlight");
        assert_eq!(default_openfpgaloader_args("ecp5", Some("fomu")), "");
        assert_eq!(default_openfpgaloader_args("ice40", Some("orangecrab")), "");
        assert_eq!(default_openfpgaloader_args("ice40", Some("orangecrab02")), "");
        assert_eq!(default_openfpgaloader_args("ecp5", Some("orangecrab02")), "-b orangeCrab");
        assert_eq!(default_openfpgaloader_args("artix7", Some("basys3")), "");
        // Every mapped BOARD_PRESETS entry agrees with openfpgaloader_board_spec's flow.
        for b in BOARD_PRESETS.iter() {
            if let Some((expected_flow, _)) = openfpgaloader_board_spec(b.id) {
                assert_eq!(expected_flow, b.flow, "flow mismatch for preset {}", b.id);
            }
        }

        // openFPGALoader auto-populates -b when Options are empty, and respects user Options when set.
        let auto = build_prog_command_with_board(root, "openFPGALoader", "ecp5", Some("ulx3s"), Path::new("d.bit"), false, "").unwrap();
        assert_eq!(auto, vec!["openFPGALoader", "-b", "ulx3s", "-m", "d.bit"]);
        let manual = build_prog_command_with_board(root, "openFPGALoader", "ecp5", Some("ulx3s"), Path::new("d.bit"), true, "-c ft2232").unwrap();
        assert_eq!(manual, vec!["openFPGALoader", "-f", "-c", "ft2232", "d.bit"]);
        let unsafe_board = build_prog_command_with_board(root, "openFPGALoader", "ecp5", Some("$(id)"), Path::new("d.bit"), false, "").unwrap();
        assert_eq!(unsafe_board, vec!["openFPGALoader", "-m", "d.bit"]);
        // Never leak -b to iceprog or ecpprog.
        let ice = build_prog_command_with_board(root, "iceprog", "ice40", Some("icestick"), Path::new("d.bin"), false, "").unwrap();
        assert_eq!(ice, vec!["iceprog", "-S", "d.bin"]);

        // DFU boards (Fomu & OrangeCrab) refuse volatile SRAM loading and require Flash.
        for (flow, board, bit, profile) in [
            ("ice40", "fomu", "d.bin", "fomu"),
            ("ecp5", "orangecrab", "d.bit", "orangeCrab"),
            ("ecp5", "orangecrab02", "d.bit", "orangeCrab"),
        ] {
            assert!(is_dfu_openfpgaloader(flow, Some(board), ""), "{board}");
            assert!(sram_supported("openFPGALoader", flow, Some(board), "").is_err(), "{board} must disable SRAM");
            assert!(
                build_prog_command_with_board(root, "openFPGALoader", flow, Some(board), Path::new(bit), false, "").is_err(),
                "{board} must refuse SRAM command"
            );
            let flash_cmd = build_prog_command_with_board(root, "openFPGALoader", flow, Some(board), Path::new(bit), true, "").unwrap();
            assert_eq!(flash_cmd, vec!["openFPGALoader", "-b", profile, "-f", bit]);
        }
        // Explicit DFU options in extra_args also disable SRAM even without BOARD=.
        for opts in ["-b fomu", "-b orangeCrab", "--board=orangecrab", "-c dfu", "--cable=dfu", "-f -b ulx3s", "--flash"] {
            assert!(sram_supported("openFPGALoader", "ecp5", None, opts).is_err(), "{opts}");
            assert!(build_prog_command_with_board(root, "openFPGALoader", "ecp5", None, Path::new("d.bit"), false, opts).is_err(), "{opts}");
        }
        // Non-transport options like `-v` on Fomu/OrangeCrab STILL enforce DFU flash-only and preserve `-b <profile>`.
        assert!(is_dfu_openfpgaloader("ice40", Some("fomu"), "-v"));
        assert!(sram_supported("openFPGALoader", "ice40", Some("fomu"), "-v").is_err());
        assert!(build_prog_command_with_board(root, "openFPGALoader", "ice40", Some("fomu"), Path::new("d.bin"), false, "-v").is_err());
        assert_eq!(
            build_prog_command_with_board(root, "openFPGALoader", "ice40", Some("fomu"), Path::new("d.bin"), true, "-v").unwrap(),
            vec!["openFPGALoader", "-b", "fomu", "-f", "-v", "d.bin"]
        );
        // Contradictory destination flags (e.g. `-b fomu -m` or `--sram` under Flash) are rejected cleanly.
        for bad_flash in ["-b fomu -m", "--sram", "--write-sram", "-f -m"] {
            assert!(flash_supported_with_args("openFPGALoader", "ice40", bad_flash).is_err(), "{bad_flash}");
            assert!(build_prog_command_with_board(root, "openFPGALoader", "ice40", Some("fomu"), Path::new("d.bin"), true, bad_flash).is_err(), "{bad_flash}");
        }
        // DFU boards prefer openFPGALoader ahead of iceprog/ecpprog when both are installed.
        assert_eq!(preferred_tools_for_target("ice40", Some("fomu")), &["openFPGALoader", "iceprog"]);
        assert_eq!(preferred_tools_for_target("ecp5", Some("orangecrab")), &["openFPGALoader", "ecpprog"]);
        assert_eq!(preferred_tools_for_target("ice40", Some("icestick")), &["iceprog", "openFPGALoader"]);
        // External JTAG cable override on OrangeCrab allows volatile SRAM loading.
        assert!(sram_supported("openFPGALoader", "ecp5", Some("orangecrab"), "-c ft2232").is_ok());
        // MachXO2 refuses flash (no JEDEC) while allowing SRAM.
        assert!(build_prog_command_with_board(root, "openFPGALoader", "machxo2", Some("iceminer"), Path::new("d.bit"), true, "").is_err());
        assert_eq!(
            build_prog_command_with_board(root, "openFPGALoader", "machxo2", Some("iceminer"), Path::new("d.bit"), false, "").unwrap(),
            vec!["openFPGALoader", "-b", "machXO3SK", "-m", "d.bit"]
        );

        // Programming availability by flow.
        for enabled in ["ice40", "ecp5", "machxo2", "nexus"] {
            assert!(programming_supported(enabled), "{enabled}");
        }
        for disabled in ["artix7", "spartan7", "kintex7", "zynq7", "gowin", "cyclonev", "gatemate", "synth", "open"] {
            assert!(!programming_supported(disabled), "{disabled}");
        }
    }

    #[test]
    fn match_virtual_board_uses_board_id_and_device_fallback() {
        assert_eq!(match_virtual_board(Some("ulx3s"), "LFE5U-85F", "CABGA381").map(|b| b.id), Some("ulx3s"));
        assert_eq!(match_virtual_board(None, "XC7A35T", "CPG236").map(|b| b.id), Some("basys3"));
        assert_eq!(match_virtual_board(None, "GW1NR-9C", "QFN88P").map(|b| b.id), Some("tang9"));
        assert!(match_virtual_board(None, "UNKNOWN_FPGA", "BGA999").is_none());
    }

    #[test]
    fn new_project_dialog_warns_non_blocking_when_vhdl_selected_without_ghdl() {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let mut wizard = NewProjectWizard::new(PathBuf::new());
        wizard.open = true;
        wizard.lang = ProjectLang::Vhdl;
        wizard.ghdl_available = Some(false);
        let draw = |w: &mut NewProjectWizard| {
            fn collect(shape: &egui::Shape, out: &mut Vec<String>) {
                match shape {
                    egui::Shape::Vec(v) => v.iter().for_each(|s| collect(s, out)),
                    egui::Shape::Text(t) => out.push(t.galley.text().to_owned()),
                    _ => {}
                }
            }
            let mut out = Vec::new();
            for _ in 0..3 {
                out.clear();
                let input = egui::RawInput {
                    screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(1100.0, 950.0))),
                    ..Default::default()
                };
                for s in ctx.run(input, |ctx| { let _ = w.ui(ctx, &[]); }).shapes {
                    collect(&s.shape, &mut out);
                }
            }
            out
        };
        let without_ghdl = draw(&mut wizard);
        assert!(
            without_ghdl.iter().any(|s| s.contains("GHDL was not detected")),
            "{without_ghdl:?}"
        );
        wizard.ghdl_available = Some(true);
        let with_ghdl = draw(&mut wizard);
        assert!(
            !with_ghdl.iter().any(|s| s.contains("GHDL was not detected")),
            "{with_ghdl:?}"
        );
        wizard.ghdl_available = Some(false);
        wizard.lang = ProjectLang::Verilog;
        let verilog = draw(&mut wizard);
        assert!(
            !verilog.iter().any(|s| s.contains("GHDL was not detected")),
            "{verilog:?}"
        );
    }

    #[cfg(unix)]
    #[test]
    fn a_programmer_survives_the_end_of_studio() {
        let args = ["sh", "-c", "sleep 0.3; echo 50%; echo 99% >&2; exit 7"].map(String::from);
        let mut child = programmer(&args).spawn().unwrap();
        // As when Studio ends: nobody reads its messages any more.
        drop((child.stdout.take(), child.stderr.take()));
        assert_eq!(child.wait().unwrap().code(), Some(7));
    }

    /// A link to a folder: a junction on Windows, which needs no special rights.
    fn link_folder(to: &Path, link: &Path) {
        #[cfg(windows)]
        assert!(hidden(Command::new("cmd").args(["/c", "mklink", "/J"]).arg(link).arg(to)).output().unwrap().status.success());
        #[cfg(unix)]
        std::os::unix::fs::symlink(to, link).unwrap();
    }

    /// A link to a file. False if Windows does not allow it (it needs developer mode).
    fn link_file(to: &Path, link: &Path) -> bool {
        #[cfg(windows)]
        return std::os::windows::fs::symlink_file(to, link).is_ok();
        #[cfg(unix)]
        std::os::unix::fs::symlink(to, link).is_ok()
    }

    #[test]
    fn export_follows_links_and_says_what_is_foreign_or_missing() {
        let base = std::env::temp_dir().join(format!("fpgaflow_export_{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let project = base.join("project");
        fs::create_dir_all(base.join("common")).unwrap();
        fs::create_dir_all(project.join("rom_v2")).unwrap();
        fs::write(base.join("common/uart.v"), "module uart; endmodule\n").unwrap();
        fs::write(project.join("top.v"), "module top; endmodule\n").unwrap();
        fs::write(project.join("rom_v2/a.hex"), "00\n").unwrap();
        let export = || {
            let zip = base.join("out.zip");
            let note = export_project_zip(&zip, "demo", Some(&project), None, &AnalysisView::default()).unwrap();
            (String::from_utf8_lossy(&fs::read(&zip).unwrap()).into_owned(), note)
        };
        assert_eq!(export().1, None);

        link_folder(&project.join("rom_v2"), &project.join("rom"));
        assert_eq!(export().1, None, "a link inside the project is nothing special");
        link_folder(&base.join("common"), &project.join("rtl"));
        let (zip, note) = export();
        for name in ["src/top.v", "src/rom/a.hex", "src/rom_v2/a.hex", "src/rtl/uart.v"] {
            assert!(zip.contains(name), "{name}");
        }
        assert!(note.unwrap().contains("through these links: rtl."));

        fs::File::create(project.join("capture.bin")).unwrap().set_len(64 * 1024 * 1024 + 1).unwrap();
        let (zip, note) = export();
        assert!(zip.contains("src/top.v") && !zip.contains("capture.bin"));
        assert!(note.unwrap().ends_with("Left out: capture.bin (over 64 MB)."));
        fs::remove_dir_all(&base).unwrap();
    }

    #[test]
    fn settings_are_not_saved_through_a_link_out_of_the_project() {
        let base = std::env::temp_dir().join(format!("fpgaflow_cfg_link_{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let project = base.join("project");
        fs::create_dir_all(project.join("shared")).unwrap();
        fs::write(base.join("mine"), "important\n").unwrap();
        fs::write(project.join("shared/base.cfg"), "TOP=top\n").unwrap();
        let cfg = project.join("design.cfg");
        let save = || write_project_cfg(&project, &[("DEVICE", "iCE40UP5K".into())]);
        if link_file(&base.join("mine"), &cfg) {
            assert!(save().unwrap_err().contains("design.cfg was not saved. It is a link that leads out of the project."));
            assert_eq!(fs::read_to_string(base.join("mine")).unwrap(), "important\n");
            fs::remove_file(&cfg).unwrap();
            // A link to a file that does not exist yet would create it.
            assert!(link_file(&base.join("new"), &cfg) && save().is_err() && !base.join("new").exists());
            fs::remove_file(&cfg).unwrap();
            // A link to another file of the project keeps working.
            assert!(link_file(&project.join("shared/base.cfg"), &cfg));
            save().unwrap();
            assert_eq!(fs::read_to_string(project.join("shared/base.cfg")).unwrap(), "TOP=top\nDEVICE=iCE40UP5K\n");
            assert!(fs::symlink_metadata(&cfg).unwrap().file_type().is_symlink());
        }
        fs::remove_dir_all(&base).unwrap();
    }

    /// Generate every template for every board and language; lint/simulate them with the
    /// bundled simulators when they are present (tests are skipped otherwise).
    #[test]
    fn templates_simulate_and_pass() {
        let tb = Path::new(env!("CARGO_MANIFEST_DIR")).join("../toolchain/bin");
        let exe = |n: &str| tb.join(if cfg!(windows) { format!("{n}.exe") } else { n.to_string() });
        let have_iverilog = exe("iverilog").is_file() && exe("vvp").is_file();
        let have_ghdl = exe("ghdl").is_file();
        let base = std::env::temp_dir().join(format!("fpgaflow_tpl_{}", std::process::id()));
        for (bi, b) in BOARD_PRESETS.iter().enumerate() {
            let target = TargetSpec {
                flow: b.flow.into(),
                device: b.device.into(),
                package: b.package.into(),
                clk_mhz: b.clk_mhz,
                board: Some(*b),
            };
            for tpl in ProjectTemplate::ALL {
                for lang in [ProjectLang::Verilog, ProjectLang::Vhdl] {
                    let files = generate_project_files("demo", &target, tpl, lang);
                    assert!(files.iter().any(|(n, _)| n == "design.cfg"));
                    let dir = base.join(format!("{bi}_{tpl:?}_{lang:?}"));
                    fs::create_dir_all(&dir).unwrap();
                    for (n, c) in &files {
                        fs::write(dir.join(n), c).unwrap();
                    }
                    let has_tb = files.iter().any(|(n, _)| n.starts_with("tb_"));
                    if lang == ProjectLang::Verilog && have_iverilog {
                        let mut args = vec!["-g2012".to_string(), "-o".into(), "sim.vvp".into(), "demo.v".into()];
                        if b.clk_n.is_some() {
                            fs::write(dir.join("clock.v"), include_str!("engine/artix7/ibufds.v")).unwrap();
                            args.push("clock.v".into());
                        }
                        if has_tb {
                            args.push("tb_demo.v".into());
                        }
                        let o = Command::new(exe("iverilog")).current_dir(&dir).args(&args).output().unwrap();
                        assert!(o.status.success(), "{} {:?}: {}", b.name, tpl, String::from_utf8_lossy(&o.stderr));
                        if has_tb {
                            let o = Command::new(exe("vvp")).current_dir(&dir).args(["-n", "sim.vvp"]).output().unwrap();
                            let out = String::from_utf8_lossy(&o.stdout);
                            assert!(out.contains("PASS"), "{} {:?} verilog: {}{}", b.name, tpl, out, String::from_utf8_lossy(&o.stderr));
                        }
                    }
                    if lang == ProjectLang::Vhdl && have_ghdl && (bi == 0 || bi == 3 || b.clk_n.is_some()) {
                        let g = |args: &[&str]| Command::new(exe("ghdl")).current_dir(&dir).args(args).output().unwrap();
                        let o = g(&["-a", "--std=08", "demo.vhd"]);
                        assert!(o.status.success(), "{} {:?}: {}", b.name, tpl, String::from_utf8_lossy(&o.stderr));
                        if has_tb {
                            let o = g(&["-a", "--std=08", "tb_demo.vhd"]);
                            assert!(o.status.success(), "{} {:?} tb: {}", b.name, tpl, String::from_utf8_lossy(&o.stderr));
                            let o = g(&["--elab-run", "--std=08", "tb_demo", "--stop-time=5ms"]);
                            let out = format!("{}{}", String::from_utf8_lossy(&o.stdout), String::from_utf8_lossy(&o.stderr));
                            assert!(out.contains("PASS"), "{} {:?} vhdl: {}", b.name, tpl, out);
                        }
                    }
                }
            }
        }
        let _ = fs::remove_dir_all(&base);
    }
}
