#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
// SPDX-License-Identifier: MPL-2.0

use fpgaflow_studio::{analysis, chip_planner, chipdb, core, db_panel, editor, engine, packs, scope, theme, waveform, widgets, wizards, workspace};

mod start;
#[cfg(test)]
mod artix_ip;
mod connection;
mod scope_ui;
mod system_ui;
mod synth_ui;
mod vendor_ui;
mod virtual_fpga;
mod commands;
mod search;
mod console;
mod explorer;
mod report;
#[cfg(test)]
mod studio_tests;

use crate::analysis::AnalysisView;
use crate::chip_planner::{ChipPlanner, CrossProbeAction, PinPlanner};
use crate::core::{
    BuildEvent, BuildReport, BuildRequest, DesignInfo, DeviceRow, DoctorReport, SimEvent, SimMode,
    SimRequest, Verdict,
};
use crate::editor::CodeEditor;
use crate::theme::{icon, pal, Pane, Status, ThemeMode};
use crate::waveform::WaveformViewer;
use crate::widgets::LineKind;
use crate::wizards::{GeneratedFile, WizardContext, WizardsHub};
use crate::workspace::{NewProjectWizard, ProgEvent, ProgrammerState, StudioSettings};
use eframe::egui;
use egui::{Align, Align2, Color32, Layout, Margin, RichText, Sense, Vec2};
use console::LogBuf;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Child;
use std::sync::{
    atomic::{AtomicBool, Ordering},
    mpsc::{self, Receiver, TryRecvError},
    Arc, Mutex,
};
use std::time::Instant;

// ===========================================================================================
// Model
// ===========================================================================================

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Page {
    Home,
    Editor,
    Constraints,
    Ip,
    System,
    Simulation,
    Analyzer,
    Reports,
    Timing,
    Chip,
    Program,
}

impl Page {
    fn title(self) -> &'static str {
        match self {
            Page::Home => "Start",
            Page::Editor => "Editor",
            Page::Constraints => "Constraints",
            Page::Ip => "IP catalog",
            Page::System => "System",
            Page::Simulation => "Simulation",
            Page::Analyzer => "Analyzer",
            Page::Reports => "Reports",
            Page::Timing => "Timing",
            Page::Chip => "Chip view",
            Page::Program => "Program",
        }
    }
    fn icon(self) -> &'static str {
        match self {
            Page::Home => icon::HOUSE,
            Page::Editor => icon::FILE_CODE,
            Page::Constraints => icon::PUSH_PIN,
            Page::Ip => icon::PUZZLE_PIECE,
            Page::System => icon::CPU,
            Page::Simulation => icon::WAVEFORM,
            Page::Analyzer => icon::PULSE,
            Page::Reports => icon::CHART_BAR,
            Page::Timing => icon::TIMER,
            Page::Chip => icon::GRID_FOUR,
            Page::Program => icon::LIGHTNING,
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum EditorPane {
    Files,
    Build,
}

const TWO_PANE_WIDTH: f32 = 1160.0;

#[derive(Clone, Copy, PartialEq, Eq)]
enum ConsoleTab {
    Output,
    Simulation,
    Problems,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum ConstraintsTab {
    PinPlanner,
    Converter,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum ReportsTab {
    Summary,
    History,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum SettingsTab {
    Appearance,
    Toolchain,
    Databases,
    About,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Effort {
    Fast,
    Default,
    High,
}

impl Effort {
    /// Offer the next automatic preset from the completed report. A one-off
    /// search can be larger than the user's saved default.
    fn next_search(flow: &str, tried: usize, manual: u32) -> Option<(Self, &'static str, u32)> {
        if manual != 0 || tried == 0 {
            return None;
        }
        [(Effort::Default, "Normal"), (Effort::High, "High")].into_iter()
            .map(|(effort, name)| (effort, name, engine::seed_count(flow, effort.key(), 0)))
            .find(|(_, _, count)| *count as usize > tried)
    }

    fn key(self) -> &'static str {
        match self {
            Effort::Fast => "fast",
            Effort::Default => "default",
            Effort::High => "high",
        }
    }
    fn from_key(k: &str) -> Self {
        match k {
            "fast" => Effort::Fast,
            "high" => Effort::High,
            _ => Effort::Default,
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum FamilyFilter {
    All,
    Ice40,
    Ecp5,
    MachXo,
    Nexus,
    Artix7,
    Spartan7,
    Kintex7,
    Zynq7,
    Gowin,
    GateMate,
    CycloneV,
}

impl FamilyFilter {
    fn matches(self, flow: &str) -> bool {
        match self {
            FamilyFilter::All => true,
            FamilyFilter::Ice40 => flow == "ice40",
            FamilyFilter::Ecp5 => flow == "ecp5",
            FamilyFilter::MachXo => flow == "machxo2" || flow == "machxo",
            FamilyFilter::Nexus => flow == "nexus",
            FamilyFilter::Artix7 => flow == "artix7",
            FamilyFilter::Spartan7 => flow == "spartan7",
            FamilyFilter::Kintex7 => flow == "kintex7",
            FamilyFilter::Zynq7 => flow == "zynq7",
            FamilyFilter::Gowin => flow == "gowin",
            FamilyFilter::GateMate => flow == "gatemate",
            FamilyFilter::CycloneV => flow == "cyclonev",
        }
    }

    fn selector(&mut self, ui: &mut egui::Ui, id: &'static str) {
        const CHOICES: &[(FamilyFilter, &str)] = &[
            (FamilyFilter::All, "All families"),
            (FamilyFilter::Ice40, "iCE40"),
            (FamilyFilter::Ecp5, "ECP5"),
            (FamilyFilter::MachXo, "MachXO"),
            (FamilyFilter::Nexus, "Nexus"),
            (FamilyFilter::Artix7, "Artix-7"),
            (FamilyFilter::Spartan7, "Spartan-7"),
            (FamilyFilter::Kintex7, "Kintex-7"),
            (FamilyFilter::Zynq7, "Zynq-7000 PL"),
            (FamilyFilter::Gowin, "Gowin"),
            (FamilyFilter::GateMate, "GateMate"),
            (FamilyFilter::CycloneV, "Cyclone V"),
        ];
        let label = CHOICES.iter().find(|(choice, _)| choice == self).map_or("All families", |c| c.1);
        egui::ComboBox::from_id_salt(id).selected_text(label).width(142.0).show_ui(ui, |ui| {
            for &(choice, label) in CHOICES {
                ui.selectable_value(self, choice, label);
            }
        });
    }
}

// A full part number or exact alias should still explain why the device
// cannot be selected, even when unavailable parts are hidden by default.
fn picker_match(d: &DeviceRow, query: &str, exact: Option<&str>, show_unsupported: bool) -> bool {
    if matches!(d.flow.as_str(), "synth" | "open") {
        return false;
    }
    let named = exact == Some(d.device.as_str());
    if d.status == "blocked" && !show_unsupported && !named {
        return false;
    }
    named || query.is_empty()
        || (d.flow == "gowin" && engine::gowin::parts().any(|p| p.model == d.device && p.code.to_lowercase().contains(query)))
        || format!("{} {} {} {}", d.device, d.family, d.aliases.join(" "), d.packages.join(" "))
            .to_lowercase()
            .contains(query)
}

/// An exact search must never fall through to the package's default speed grade.
/// A shared Gowin order code is disambiguated by the revision row the user picks.
fn picker_target(
    d: &DeviceRow, query: &str, resolved: Option<(&DeviceRow, &str)>,
) -> Result<Option<engine::CatalogPart>, String> {
    if let Some((row, suffix)) = resolved {
        if d.device == row.device {
            return engine::catalog_part(d, suffix);
        }
    } else if d.flow == "gowin" && !query.is_empty()
        && engine::gowin::parts().any(|p| p.model == d.device && p.code.eq_ignore_ascii_case(query))
    {
        return engine::catalog_part(d, query);
    }
    Ok(None)
}

fn picker_untimed(code: &str) -> bool {
    code.split_once(':').is_some_and(|(model, part)| engine::gowin::untimed(model, part))
}

/// Keep the order code in DEVICE so reopening a project preserves the
/// selected silicon revision, voltage variant, package and speed grade.
fn picker_parts(d: &DeviceRow, package: &str) -> Vec<String> {
    if engine::lattice_parts::supports(&d.flow) {
        return engine::lattice_parts::codes(d, package);
    }
    if d.flow == "gowin" {
        let mut parts: Vec<_> = engine::gowin::parts().filter(|p|
            p.model == d.device && p.package == package && p.supported()
        ).collect();
        parts.sort_by_key(engine::gowin::Part::preference);
        return parts.into_iter().map(|p| format!("{}:{}", d.device, p.code)).collect();
    }
    if core::is_series7(&d.flow) {
        let grades = core::series7_package(&d.device, package).map(|p| p.0)
            .unwrap_or_else(|| if d.flow == "artix7" && d.device.starts_with("XC") && d.device.ends_with('T') {
                "1,2,2L,3"
            } else { "" });
        return grades.split(',').filter(|s|!s.is_empty())
            .map(|grade|format!("{}{package}-{grade}",d.device)).collect();
    }
    Vec::new()
}

/// An action that must wait for the user to decide what to do with unsaved edits.
#[derive(Clone)]
enum Pending {
    OpenProject(PathBuf),
    CopyExample(usize),
    CloseProject,
    Quit,
}

struct Project {
    dir: PathBuf,
    name: String,
    files: Vec<PathBuf>,
    explorer: explorer::FileList,
}

/// Curated example designs shown in the Examples dialog.
struct Example {
    info: DesignInfo,
    embedded: Option<&'static [(&'static str, &'static str)]>,
    title: &'static str,
}

fn example_title(name: &str) -> Option<&'static str> {
    let table: [(&str, &str); 8] = [
        ("counter_artix7", "Basys 3 LED counter"),
        ("crc8_", "CRC engine"),
        ("acc8_", "Accumulator"),
        ("fir_", "FIR filter"),
        ("uart_", "UART transceiver"),
        ("rv32i_", "RISC-V RV32I CPU"),
        ("rv1_", "Small RISC-V core"),
        ("multi_rv2", "Dual RISC-V system"),
    ];
    table.iter().find(|(p, _)| name.starts_with(p)).map(|(_, t)| *t)
}

#[derive(Default)]
struct WizardPortsCache {
    project_dir: Option<PathBuf>,
    top_module: String,
    fs_rev: u64,
    editor_sig: u64,
    disk_sig: u64,
    last_fs_check: Option<Instant>,
    tab_filter: chip_planner::ProjectTabFilter,
    ports: Vec<wizards::WizardPort>,
    constraints_file: Option<String>,
    #[cfg(test)]
    fs_scans: usize,
}

struct StudioApp {
    root: PathBuf,
    wsl_distro: Option<String>,
    devices: Vec<DeviceRow>,
    examples: Vec<Example>,
    page: Page,
    project: Option<Project>,
    editor: CodeEditor,
    settings: StudioSettings,
    toasts: theme::Toasts,
    nav_collapsed: bool,
    commands: commands::Palette,
    focus_editor: bool,
    focus_console: bool,
    compact_build: bool,
    console_expanded: bool,
    home_filter: FamilyFilter,

    // Target & implementation options (stored in design.cfg where applicable)
    device: String,
    package: String,
    top_module: String,
    board_id: String,
    freq_mhz: f64,
    effort: Effort,
    objective: core::Objective,
    seeds: u32,
    built_with_auto_pins: bool,
    run_check: bool,
    run_formal: bool,
    auto_pins: bool,
    allow_unconstrained: bool,

    // Build
    synth_ui: synth_ui::Panel,
    building: bool,
    /// Set while a build without a program is started.
    no_program: bool,
    active_stage: String,
    live_build: widgets::LiveBuild,
    failed_stage: Option<String>,
    build_started: Option<Instant>,
    build_elapsed: f32,
    build_rx: Option<Receiver<BuildEvent>>,
    cancel_flag: Arc<AtomicBool>,
    child_slot: Arc<Mutex<Option<Child>>>,
    last_report: Option<BuildReport>,
    report_time: u64,

    // Console
    console_tab: ConsoleTab,
    out_log: LogBuf,
    sim_log: LogBuf,

    // Simulation
    sim_mode: SimMode,
    sim_tb: Option<PathBuf>,
    sim_vhdl_top: String,
    sim_stop: String,
    sim_running: bool,
    sim_rx: Option<Receiver<SimEvent>>,
    sim_cancel: Arc<AtomicBool>,
    sim_selfcheck: Option<bool>,
    sim_result: Option<i32>,
    waveform: WaveformViewer,

    // Lint
    lint_running: bool,
    lint_rx: Option<Receiver<core::LintReport>>,
    lint_summary: Option<(bool, String)>,

    // Toolchain
    doctor: DoctorReport,
    doctor_rx: Option<Receiver<DoctorReport>>,
    native_ghdl: Option<bool>,
    /// Unified Databases & Tool Packs manager: Settings tab, installs, and missing-pack prompts.
    db: db_panel::DbManager,
    /// Lattice families installed during this frame (a waiting build starts when its family arrives).
    db_installed_now: Vec<chipdb::Family>,
    /// Optional tool packs installed or linked during this frame.
    pack_ready_now: Vec<packs::ToolPack>,
    smoke_family: &'static str,
    smoke_running: bool,
    smoke_rx: Option<Receiver<BuildEvent>>,
    smoke_cancel: Arc<AtomicBool>,
    smoke_child: Arc<Mutex<Option<Child>>>,
    smoke_log: LogBuf,
    smoke_result: Option<bool>,

    // Views
    chip_planner: ChipPlanner,
    pin_planner: PinPlanner,
    presses: widgets::PressQueue,
    analysis: AnalysisView,
    wizards: WizardsHub,
    wizard_ports_cache: WizardPortsCache,
    fs_rev: u64,
    constraints_tab: ConstraintsTab,
    reports_tab: ReportsTab,
    conv_from: &'static str,
    conv_to: &'static str,
    conv_in: String,
    conv_out: String,
    conv_msg: String,

    // Programmer
    programmer: ProgrammerState,
    prog_rx: Option<Receiver<ProgEvent>>,
    prog_tool: String,

    // Dialogs
    virtual_fpga: virtual_fpga::VirtualFpga,
    connection: connection::Connection,
    analyzer: scope_ui::Analyzer,
    system: system_ui::SystemPage,
    new_project: NewProjectWizard,
    show_settings: bool,
    settings_tab: SettingsTab,
    show_help: bool,
    show_devices: bool,
    picker_search: String,
    picker_family: FamilyFilter,
    picker_unsupported: bool,
    picker_device: String,
    picker_package: String,
    picker_part: String,
    show_examples: bool,
    examples_search: String,
    examples_family: FamilyFilter,
    examples_sel: Option<usize>,
    search: search::ProjectSearch,
    show_new_file: bool,
    new_file_name: String,
    pending: Option<Pending>,
    show_unsaved: bool,
    overwrite_queue: Vec<GeneratedFile>,
    show_overwrite: bool,
    quit_ok: bool,
    ui_scale_draft: f32,
    last_title: String,
}

// ===========================================================================================
// Construction & project management
// ===========================================================================================

impl StudioApp {
    fn new(cc: &eframe::CreationContext<'_>) -> Self {
        let mut app = Self::with_settings(&cc.egui_ctx, StudioSettings::load());
        if let Some(last) = app.settings.last_project.clone() {
            let p = PathBuf::from(&last);
            if p.join("design.cfg").is_file() || p.is_dir() {
                app.do_open_project(&p, &cc.egui_ctx);
            }
        }
        app.refresh_doctor(&cc.egui_ctx);
        app
    }

    fn with_settings(ctx: &egui::Context, settings: StudioSettings) -> Self {
        theme::install_fonts(ctx);
        theme::apply_with_contrast(ctx, settings.theme, settings.ui_scale, settings.high_pane_contrast);
        let root = core::find_repo_root();
        let native_tc = engine::NativeToolchain::detect(&root);
        let bundled_share = native_tc.as_ref().map(|t| t.share_dir.clone());
        let native_ghdl = native_tc.as_ref().map(|t| t.ghdl.is_some());
        let wsl_distro = if bundled_share.is_some() {
            None
        } else {
            core::detect_wsl_distro()
        };
        let devices = core::read_devices(&root);
        let examples = start::examples(&root);

        let mut editor = CodeEditor::default();
        editor.font_size = settings.editor_font_size;
        editor.wrap_lines = settings.wrap_editor;
        editor.show_status_bar = false;
        let effort = Effort::from_key(&settings.effort);
        let ui_scale = settings.ui_scale;
        let new_project = NewProjectWizard::new(PathBuf::from(&settings.projects_dir));

        Self {
            root,
            wsl_distro,
            devices,
            synth_ui: Default::default(),
            examples,
            page: Page::Home,
            project: None,
            editor,
            settings,
            toasts: theme::Toasts::default(),
            nav_collapsed: false,
            commands: Default::default(),
            focus_editor: false,
            focus_console: false,
            compact_build: false,
            console_expanded: false,
            home_filter: FamilyFilter::All,
            device: "iCE40UP5K".into(),
            package: "sg48".into(),
            top_module: String::new(),
            board_id: String::new(),
            freq_mhz: 12.0,
            effort,
            objective: core::Objective::Performance,
            seeds: 0,
            built_with_auto_pins: false,
            run_check: true,
            run_formal: true,
            auto_pins: false,
            allow_unconstrained: false,
            building: false,
            no_program: false,
            active_stage: String::new(),
            live_build: widgets::LiveBuild::default(),
            failed_stage: None,
            build_started: None,
            build_elapsed: 0.0,
            build_rx: None,
            cancel_flag: Arc::new(AtomicBool::new(false)),
            child_slot: Arc::new(Mutex::new(None)),
            last_report: None,
            report_time: 0,
            console_tab: ConsoleTab::Output,
            out_log: LogBuf::new(40_000),
            sim_log: LogBuf::new(20_000),
            sim_mode: SimMode::Rtl,
            sim_tb: None,
            sim_vhdl_top: String::new(),
            sim_stop: "100us".into(),
            sim_running: false,
            sim_rx: None,
            sim_cancel: Arc::new(AtomicBool::new(false)),
            sim_selfcheck: None,
            sim_result: None,
            waveform: WaveformViewer::default(),
            lint_running: false,
            lint_rx: None,
            lint_summary: None,
            doctor: DoctorReport::default(),
            doctor_rx: None,
            native_ghdl,
            db: db_panel::DbManager::new(bundled_share),
            db_installed_now: Vec::new(),
            pack_ready_now: Vec::new(),
            smoke_family: "ice40",
            smoke_running: false,
            smoke_rx: None,
            smoke_cancel: Arc::new(AtomicBool::new(false)),
            smoke_child: Arc::new(Mutex::new(None)),
            smoke_log: LogBuf::new(5_000),
            smoke_result: None,
            chip_planner: ChipPlanner::new(),
            pin_planner: PinPlanner::default(),
            presses: Default::default(),
            analysis: AnalysisView::new(),
            wizards: WizardsHub::default(),
            wizard_ports_cache: WizardPortsCache::default(),
            fs_rev: 0,
            constraints_tab: ConstraintsTab::PinPlanner,
            reports_tab: ReportsTab::Summary,
            conv_from: "pcf",
            conv_to: "lpf",
            conv_in: String::new(),
            conv_out: String::new(),
            conv_msg: String::new(),
            programmer: ProgrammerState::default(),
            prog_rx: None,
            prog_tool: String::new(),
            virtual_fpga: Default::default(),
            connection: Default::default(),
            analyzer: Default::default(),
            system: Default::default(),
            new_project,
            show_settings: false,
            settings_tab: SettingsTab::Appearance,
            show_help: false,
            show_devices: false,
            picker_search: String::new(),
            picker_family: FamilyFilter::All,
            picker_unsupported: false,
            picker_device: String::new(),
            picker_package: String::new(),
            picker_part: String::new(),
            show_examples: false,
            examples_search: String::new(),
            examples_family: FamilyFilter::All,
            examples_sel: None,
            search: Default::default(),
            show_new_file: false,
            new_file_name: String::new(),
            pending: None,
            show_unsaved: false,
            overwrite_queue: Vec::new(),
            show_overwrite: false,
            quit_ok: false,
            ui_scale_draft: ui_scale,
            last_title: String::new(),
        }
    }

    fn open_pack_manager(&mut self, focus: Option<packs::ToolPack>) {
        self.db.focus_pack(focus);
        self.settings_tab = SettingsTab::Databases;
        self.show_settings = true;
    }

    fn current_device_row(&self) -> Option<&DeviceRow> {
        self.resolve_device(&self.device)
    }

    fn flow(&self) -> String {
        self.current_device_row()
            .map(|d| d.flow.clone())
            .unwrap_or_else(|| "ice40".into())
    }

    fn project_dir(&self) -> Option<PathBuf> {
        self.project.as_ref().map(|p| p.dir.clone())
    }

    fn project_name(&self) -> String {
        self.project.as_ref().map(|p| p.name.clone()).unwrap_or_default()
    }

    /// Names the last build, and tells a debug image from a normal one.
    fn build_name(&self) -> String {
        let debug = self.last_report.as_ref().is_some_and(|r| r.scope.is_some());
        self.project_name() + if debug { " with live analyzer" } else { "" }
    }

    fn resolve_device(&self, name: &str) -> Option<&DeviceRow> {
        engine::resolve_device(&self.devices, name).ok().map(|(row, _)| row)
    }

    fn can_switch_project(&mut self) -> bool {
        if self.programmer.busy || self.building || self.sim_running {
            self.toasts.info("Finish or stop the current job before switching projects.");
            return false;
        }
        true
    }

    /// Ask before discarding unsaved edits; otherwise run the action immediately.
    fn request(&mut self, action: Pending, ctx: &egui::Context) {
        if !matches!(&action, Pending::Quit) && !self.can_switch_project() {
            return;
        }
        if self.editor.any_dirty() {
            self.pending = Some(action);
            self.show_unsaved = true;
        } else {
            self.run_pending(action, ctx);
        }
    }

    fn run_pending(&mut self, action: Pending, ctx: &egui::Context) {
        match action {
            Pending::OpenProject(dir) => self.do_open_project(&dir, ctx),
            Pending::CopyExample(i) => {
                match self.examples[i].create(Path::new(&self.settings.projects_dir)) {
                    Ok(dir) => self.do_open_project(&dir, ctx),
                    Err(e) => self.toasts.error(e),
                }
            }
            Pending::CloseProject => self.close_project(),
            Pending::Quit => {
                self.quit_ok = true;
                ctx.send_viewport_cmd(egui::ViewportCommand::Close);
            }
        }
    }

    fn do_open_project(&mut self, dir: &Path, _ctx: &egui::Context) {
        if !dir.is_dir() {
            self.toasts.error(format!("Folder not found: {}", dir.display()));
            let s = dir.to_string_lossy().to_string();
            self.settings.forget_recent(&s);
            return;
        }
        self.reset_project_views();
        self.load_target(dir);
        let name = dir
            .file_name()
            .map(|s| s.to_string_lossy().to_string())
            .unwrap_or_else(|| "project".into());
        self.project = Some(Project {
            dir: dir.to_path_buf(),
            name: name.clone(),
            files: Vec::new(),
            explorer: explorer::FileList::default(),
        });
        self.rescan_files();
        self.auto_pins = !matches!(self.flow().as_str(), "cyclonev" | "gatemate") && workspace::find_constraints_file(dir).is_none();
        self.editor.load_project(dir);
        self.waveform.set_preset_dir(Some(dir.to_path_buf()));
        self.analyzer.open(dir);
        self.open_system(dir);
        self.settings.push_recent(dir);
        // The top module of a system is generated, so its own page is the place to start.
        self.page = if fpgaflow_studio::system::System::exists(dir) { Page::System } else { Page::Editor };
        self.toasts.info(format!("Opened {name}"));
    }

    fn load_target(&mut self, dir: &Path) {
        let prev_flow = self.flow();
        let prev_board = self.board_id.clone();
        let cfg = core::parse_cfg(&dir.join("design.cfg"));
        let given = cfg.get("DEVICE").map(String::as_str).unwrap_or("iCE40UP5K");
        let package = cfg.get("PACKAGE").map(String::as_str).unwrap_or("");
        match engine::resolve_device(&self.devices, given) {
            Ok((row, suffix)) => {
                self.device = row.device.clone();
                self.package = engine::resolve_part(row, &suffix, given, package, "", None)
                    .map(|choice| choice.package)
                    .unwrap_or_else(|_| {
                        if !package.is_empty() {
                            package.to_string()
                        } else if !cfg.contains_key("DEVICE") {
                            "sg48".into()
                        } else {
                            row.packages.first().cloned().unwrap_or_default()
                        }
                    });
                if !suffix.is_empty() {
                    // Preserve an explicit speed grade and part suffix when building or saving.
                    self.device = given.to_string();
                }
            }
            Err(_) => {
                self.device = given.to_string();
                self.package = package.to_string();
                self.toasts.error(format!("Unknown device “{given}”. Choose a target in the toolbar."));
            }
        }
        self.freq_mhz = cfg.get("FREQ").and_then(|v| v.parse::<f64>().ok())
            .filter(|v| v.is_finite() && *v > 0.0).unwrap_or(12.0);
        self.top_module = cfg.get("TOP").cloned().unwrap_or_default();
        self.board_id = cfg.get("BOARD").cloned().unwrap_or_default();
        let new_flow = self.flow();
        let prev_default = workspace::default_openfpgaloader_args(
            &prev_flow,
            (!prev_board.is_empty()).then_some(prev_board.as_str()),
        );
        if self.programmer.extra_args.trim().is_empty() || self.programmer.extra_args.trim() == prev_default {
            self.programmer.extra_args = workspace::default_openfpgaloader_args(
                &new_flow,
                (!self.board_id.is_empty()).then_some(self.board_id.as_str()),
            );
        }
        if workspace::is_dfu_board(
            &new_flow,
            (!self.board_id.is_empty()).then_some(self.board_id.as_str()),
        ) && self.programmer.tools.iter().any(|(t, _)| t == "openFPGALoader")
        {
            self.prog_tool = "openFPGALoader".into();
        }
        if workspace::is_dfu_openfpgaloader(
            &new_flow,
            (!self.board_id.is_empty()).then_some(self.board_id.as_str()),
            &self.programmer.extra_args,
        ) && workspace::flash_supported(&new_flow).is_ok()
        {
            self.programmer.flash_mode = true;
        }
        self.objective = if self.db.bundled_share.is_some() {
            cfg.get("OBJECTIVE").and_then(|v| core::Objective::parse(v))
                .filter(|mode| mode.supported_on(&new_flow)).unwrap_or_default()
        } else {
            core::Objective::Performance
        };
    }

    fn sync_saved_files(&mut self) {
        let saved = self.editor.take_saved_paths();
        if saved.is_empty() { return; }
        let Some(dir) = self.project_dir() else { return };
        if saved.contains(&dir.join("design.cfg")) {
            self.load_target(&dir);
        }
        self.analyzer.sources_changed();
        self.system.changed_on_disk();
        self.rescan_files();
    }

    fn reset_project_views(&mut self) {
        self.synth_ui = Default::default();
        self.focus_editor = false;
        self.compact_build = false;
        self.console_expanded = false;
        self.editor.close_all();
        self.editor.diagnostics.clear();
        self.lint_rx = None;
        self.lint_running = false;
        self.lint_summary = None;
        self.waveform = WaveformViewer::default();
        self.sim_mode = SimMode::Rtl;
        self.sim_tb = None;
        self.sim_vhdl_top.clear();
        self.sim_result = None;
        self.sim_selfcheck = None;
        self.last_report = None;
        self.failed_stage = None;
        self.report_time = 0;
        self.chip_planner = ChipPlanner::new();
        self.pin_planner = PinPlanner::default();
        self.analysis = AnalysisView::new();
        self.connection = Default::default();
        self.analyzer = Default::default();
        self.system = Default::default();
        self.wizards = WizardsHub::default();
        self.wizard_ports_cache = WizardPortsCache::default();
        self.fs_rev = self.fs_rev.wrapping_add(1);
        self.board_id.clear();
        self.programmer = ProgrammerState::default();
        self.prog_tool.clear();
        self.reports_tab = ReportsTab::Summary;
        self.constraints_tab = ConstraintsTab::PinPlanner;
        self.console_tab = ConsoleTab::Output;
        self.search = Default::default();
        self.out_log.clear();
        self.sim_log.clear();
    }

    fn close_project(&mut self) {
        self.reset_project_views();
        self.editor.project_dir = None;
        self.project = None;
        self.settings.last_project = None;
        self.settings.save();
        self.page = Page::Home;
    }

    fn rescan_files(&mut self) {
        let Some(p) = self.project.as_mut() else { return };
        let mut list: Vec<PathBuf> = fs::read_dir(&p.dir)
            .map(|rd| {
                rd.flatten()
                    .map(|e| e.path())
                    .filter(|p| {
                        p.is_file()
                            && p.file_name()
                                .map(|n| {
                                    let n = n.to_string_lossy();
                                    editor::is_supported_filename(&n) || n.eq_ignore_ascii_case("design.cfg")
                                })
                                .unwrap_or(false)
                    })
                    .collect()
            })
            .unwrap_or_default();
        if fpgaflow_studio::system::System::exists(&p.dir) {
            list.extend(fs::read_dir(p.dir.join("firmware")).into_iter().flatten().flatten().map(|e| e.path())
                .filter(|p| p.is_file() && p.extension().is_some_and(|e| ["c", "h", "S"].iter().any(|known| e == *known))));
        }
        list.sort_by_cached_key(|p| p.file_name().map(|n| n.to_string_lossy().to_lowercase()));
        p.explorer = explorer::FileList::new(&list);
        p.files = list;
        self.fs_rev = self.fs_rev.wrapping_add(1);
        self.commands.invalidate();
    }

    fn save_project_cfg(&mut self) -> bool {
        let Some(dir) = self.project_dir() else { return false };
        if self.editor.tabs.iter().any(|t| t.dirty && t.path.as_ref() == Some(&dir.join("design.cfg"))) {
            self.load_target(&dir);
            self.toasts.push(Status::Warn, "Save your design.cfg edits before updating the target settings.");
            return false;
        }
        let mut updates = vec![
            ("DEVICE", self.device.clone()),
            ("PACKAGE", self.package.clone()),
            ("FREQ", trim_num(self.freq_mhz)),
            ("TOP", self.top_module.trim().to_string()),
        ];
        updates.extend(self.part_updates(&core::parse_cfg(&dir.join("design.cfg"))));
        if core::Objective::MinimumArea.supported_on(&self.flow()) || self.objective != core::Objective::Performance {
            if !self.objective.supported_on(&self.flow()) {
                self.objective = core::Objective::Performance;
            }
            updates.push(("OBJECTIVE", self.objective.key().into()));
        }
        if matches!(self.flow().as_str(), "cyclonev" | "gatemate") ||
            ((core::is_series7(&self.flow()) || self.flow()=="gowin" || engine::lattice_parts::supports(&self.flow()))
            && engine::resolve_device(&self.devices, &self.device).is_ok_and(|(_,rest)|!rest.is_empty())) {
            // A full DEVICE already includes the grade. Do not retain a
            // conflicting SPEED entry from the previously selected device.
            updates.push(("SPEED", String::new()));
        }
        let cleared_board = updates.iter().any(|(k, v)| *k == "BOARD" && v.is_empty());
        if let Err(e) = workspace::write_project_cfg(&dir, &updates) {
            self.toasts.error(e);
            self.load_target(&dir);
            false
        } else {
            if cleared_board {
                let prev_default = workspace::openfpgaloader_board(&self.board_id)
                    .map(|p| format!("-b {p}"))
                    .unwrap_or_default();
                if !prev_default.is_empty() && self.programmer.extra_args.trim() == prev_default {
                    self.programmer.extra_args.clear();
                }
                self.board_id.clear();
            }
            self.editor.reload_file(&dir.join("design.cfg"));
            self.rescan_files();
            true
        }
    }

    /// Keys of design.cfg that describe the chip in another way. After a change of the chip, the scripts and the
    /// command line would still build for the old one. An empty value removes the key.
    fn part_updates(&self, cfg: &std::collections::HashMap<String, String>) -> Vec<(&'static str, String)> {
        let target = |device: &str, package: &str| {
            let (row, rest) = engine::resolve_device(&self.devices, device).ok()?;
            let package = engine::normalize_package(row, package).unwrap_or_else(|| package.to_string());
            Some((row, rest, package))
        };
        let get = |key: &str| cfg.get(key).map_or("", String::as_str);
        let Some((new, rest, package)) = target(&self.device, &self.package) else { return Vec::new() };
        let old = target(get("DEVICE"), get("PACKAGE"));
        if old.as_ref().is_some_and(|(row, r, p)| row.device == new.device && *r == rest && *p == package) {
            return Vec::new();
        }
        let mut updates: Vec<_> = ["DIA_PART", "FLOW_PART", "ICE_PART", "ICE_DEV", "ICE_LIB", "ICE_PKG", "ICE_TECH"]
            .map(|key| (key, String::new())).into();
        for (key, value) in [("FAMILY", &new.flow), ("YFAM", &new.yfam)] {
            if cfg.contains_key(key) {
                updates.push((key, value.clone()));
            }
        }
        let same_family = old.is_some_and(|(row, ..)| row.flow == new.flow);
        if !same_family || engine::resolve_part(new, &rest, &self.device, &self.package, get("SPEED"), None).is_err() {
            updates.push(("SPEED", String::new()));
        }
        if let Some(board) = cfg.get("BOARD") {
            if !same_family || !board.eq_ignore_ascii_case("custom") {
                updates.push(("BOARD", String::new()));
            }
        }
        updates
    }

    fn set_device(&mut self, device: &str, package: &str) {
        let old_flow = self.flow();
        self.device = device.to_string();
        self.package = package.to_string();
        if !self.save_project_cfg() { return; }
        let new_flow = self.flow();
        if matches!(new_flow.as_str(), "cyclonev" | "gatemate") {
            self.auto_pins = false;
            self.allow_unconstrained = false;
        }
        if old_flow != new_flow {
            if let Some(dir) = self.project_dir() {
                if let Some(c) = workspace::find_constraints_file(&dir) {
                    if !c.to_lowercase().ends_with(workspace::constraints_ext(&new_flow)) {
                        self.toasts.push(
                            Status::Warn,
                            format!(
                                "{c} is for another device family. {} devices use .{} constraints.",
                                theme::family_label(&new_flow),
                                workspace::constraints_ext(&new_flow)
                            ),
                        );
                    }
                }
            }
        }
        self.toasts.info(format!("Target: {} · {}", self.device, self.package));
    }

    fn testbenches(&self) -> Vec<PathBuf> {
        self.project
            .as_ref()
            .map(|p| {
                p.files
                    .iter()
                    .filter(|f| {
                        let n = f.file_name().map(|n| n.to_string_lossy().to_lowercase()).unwrap_or_default();
                        is_hdl(&n) && engine::is_tb_name(&n)
                    })
                    .cloned()
                    .collect()
            })
            .unwrap_or_default()
    }

    // ---------------------------------------------------------------------------------------
    // Jobs
    // ---------------------------------------------------------------------------------------

    fn save_dirty(&mut self) -> bool {
        let result = self.editor.save_all_interactive();
        self.sync_saved_files();
        match result {
            Ok(()) => true,
            Err(e) => {
                self.editor.take_message();
                self.toasts.error(e);
                false
            }
        }
    }

    fn start_build(&mut self, ctx: &egui::Context) {
        self.build_project(ctx, ctx.input(|i| i.modifiers.shift));
    }

    /// Builds a system. The bitstream can also hold a program that only waits.
    fn build_system(&mut self, no_program: bool, ctx: &egui::Context) {
        self.no_program = no_program;
        self.build_at_effort(ctx, false, self.effort, None);
        self.no_program = false;
    }

    fn build_project(&mut self, ctx: &egui::Context, force_rebuild: bool) {
        self.build_at_effort(ctx, force_rebuild, self.effort, None);
    }

    /// `scope` attaches the live analyzer.
    fn build_at_effort(&mut self, ctx: &egui::Context, force_rebuild: bool, effort: Effort, scope: Option<scope::settings::Settings>) {
        if self.building {
            return;
        }
        let Some(dir) = self.project_dir() else {
            self.toasts.info("Open or create a project first.");
            return;
        };
        if !self.save_dirty() {
            return;
        }
        if self.current_device_row().is_some_and(|d| matches!(d.flow.as_str(), "synth" | "open")) {
            self.open_synthesis();
            return;
        }
        if self.current_device_row().is_none_or(|d| d.status == "blocked" || engine::normalize_package(d, &self.package).is_none()) {
            self.toasts.error("Choose a supported device and package before building.");
            self.open_device_picker();
            return;
        }
        if self.db.bundled_share.is_some() {
            if !self.db.check_for_build(&self.flow(), &self.device) {
                return;
            }
            if engine::project_needs_vhdl_synth(&dir) && !self.db.has_simulator("ghdl") {
                self.db.prompt_tool_pack(
                    packs::ToolPack::Simulators,
                    "Building VHDL sources requires GHDL (part of the HDL Simulators pack).",
                    db_panel::ResumeAction::Build,
                );
                return;
            }
        }
        self.out_log.clear();
        self.out_log.push(format!(
            "Building {}{} for {} · {} at {} MHz",
            self.project_name(),
            if scope.is_some() { " with the live analyzer" } else { "" },
            self.device,
            self.package,
            trim_num(self.freq_mhz)
        ));
        self.last_report = None;
        self.failed_stage = None;
        self.chip_planner = ChipPlanner::new();
        self.analysis = AnalysisView::new();
        self.built_with_auto_pins = self.auto_pins;
        self.programmer.last_result = None;
        if self.page == Page::Home {
            self.page = Page::Editor;
        }
        if scope.is_some() {
            self.analyzer.start_build();
        }
        self.building = true;
        self.active_stage = "synth".into();
        self.live_build = widgets::LiveBuild::new(self.run_check, self.run_formal);
        self.build_started = Some(Instant::now());
        self.build_elapsed = 0.0;
        self.cancel_flag.store(false, Ordering::Relaxed);
        self.console_tab = ConsoleTab::Output;
        self.reveal_console();
        let req = BuildRequest {
            force_rebuild,
            root: self.root.clone(),
            wsl_distro: self.wsl_distro.clone(),
            design_dir: Some(dir),
            custom_files: Vec::new(),
            device: self.device.clone(),
            package: self.package.clone(),
            top: self.top_module.trim().to_string(),
            freq: self.freq_mhz,
            objective: self.objective,
            effort: effort.key().to_string(),
            seeds: self.seeds,
            route_top: None,
            sim: "auto".into(),
            auto_pins: self.auto_pins,
            allow_unconstrained: self.allow_unconstrained,
            no_check: !self.run_check,
            no_formal: !self.run_formal,
            scope,
            no_program: self.no_program,
            compiler: self.settings.riscv_compiler.clone(),
            ..Default::default()
        };
        let (tx, rx) = mpsc::channel();
        self.build_rx = Some(rx);
        let c = ctx.clone();
        core::spawn_build(req, tx, move || c.request_repaint(), self.cancel_flag.clone(), self.child_slot.clone());
    }

    fn cancel_build(&mut self) {
        self.cancel_flag.store(true, Ordering::Relaxed);
        if let Ok(mut g) = self.child_slot.lock() {
            if let Some(c) = g.as_mut() {
                let _ = c.kill();
            }
        }
        self.out_log.push("Stopping…");
    }

    fn start_sim(&mut self, ctx: &egui::Context) {
        if self.sim_running {
            return;
        }
        let Some(dir) = self.project_dir() else {
            self.toasts.info("Open or create a project first.");
            return;
        };
        if self.sim_mode == SimMode::PostPnr && !self.post_route_available() {
            self.toasts.info("Build the design first to simulate the post-route netlist.");
            return;
        }
        if !self.save_dirty() {
            return;
        }
        // VHDL projects simulate with GHDL (ignoring generated Verilog clock wrappers).
        self.sim_mode = {
            let paths = self.project.as_ref().map_or(&[][..], |p| p.files.as_slice());
            auto_sim_mode(paths, &self.top_module, self.sim_tb.as_deref(), self.sim_mode)
        };
        if self.db.bundled_share.is_some() {
            if self.sim_mode == SimMode::Vhdl && !self.db.has_simulator("ghdl") {
                self.db.prompt_tool_pack(
                    packs::ToolPack::Simulators,
                    "VHDL-2008 simulation requires GHDL (part of the HDL Simulators pack).",
                    db_panel::ResumeAction::Sim,
                );
                return;
            }
            if matches!(self.sim_mode, SimMode::Rtl | SimMode::PostPnr | SimMode::Both)
                && (!self.db.has_simulator("iverilog") || !self.db.has_simulator("vvp"))
            {
                self.db.prompt_tool_pack(
                    packs::ToolPack::Simulators,
                    "Verilog simulation requires Icarus Verilog (iverilog and vvp, part of the HDL Simulators pack).",
                    db_panel::ResumeAction::Sim,
                );
                return;
            }
        }
        self.page = Page::Simulation;
        self.waveform.begin_simulation();
        self.sim_running = true;
        self.sim_result = None;
        self.sim_selfcheck = None;
        self.sim_log.clear();
        self.sim_cancel.store(false, Ordering::Relaxed);
        self.console_tab = ConsoleTab::Simulation;
        self.reveal_console();
        let (tx, rx) = mpsc::channel();
        self.sim_rx = Some(rx);
        let tb = self.sim_tb.clone().or_else(|| {
            let tbs = self.testbenches();
            let want_vhdl = self.sim_mode == SimMode::Vhdl;
            tbs.into_iter().find(|t| {
                let e = t.extension().map(|e| e.to_string_lossy().to_lowercase()).unwrap_or_default();
                (e == "vhd" || e == "vhdl") == want_vhdl
            })
        });
        // The testbench's top entity: the entity declared in the testbench file.
        let vhdl_top = if !self.sim_vhdl_top.trim().is_empty() {
            self.sim_vhdl_top.trim().to_string()
        } else {
            tb.as_ref()
                .and_then(|p| fs::read_to_string(p).ok())
                .and_then(|txt| editor::parse_vhdl_entities(&txt).into_iter().last().map(|e| e.name))
                .or_else(|| tb.as_ref().and_then(|p| p.file_stem()).map(|s| s.to_string_lossy().to_string()))
                .unwrap_or_default()
        };
        let paths = self.project.as_ref().map_or(&[][..], |p| p.files.as_slice());
        let (files, custom_tb) = match simulation_inputs(paths, tb.as_deref(), self.sim_mode) {
            Ok(inputs) => inputs,
            Err(e) => {
                self.sim_running = false;
                self.sim_result = Some(core::EXIT_REFUSED);
                self.sim_rx = None;
                self.sim_log.push(format!("Error: {e}"));
                self.toasts.error(e);
                return;
            }
        };
        let req = SimRequest {
            compiler: self.settings.riscv_compiler.clone(),
            root: self.root.clone(),
            wsl_distro: self.wsl_distro.clone(),
            mode: self.sim_mode,
            design_dir: Some(dir),
            build_dir: self.last_report.as_ref().map(|r| r.out_dir.clone()),
            files,
            custom_tb,
            vhdl_top_tb: vhdl_top,
            vhdl_stop_time: self.sim_stop.clone(),
            cancel: self.sim_cancel.clone(),
            max_seconds: 300,
        };
        let c = ctx.clone();
        core::spawn_sim(req, tx, move || c.request_repaint());
    }

    fn start_lint(&mut self, ctx: &egui::Context) {
        if self.lint_running || self.project.is_none() {
            return;
        }
        if !self.save_dirty() {
            return;
        }
        if self.page == Page::Home {
            self.page = Page::Editor;
        }
        self.lint_running = true;
        self.lint_summary = None;
        self.editor.diagnostics.clear();
        self.console_tab = ConsoleTab::Problems;
        self.reveal_console();
        let (tx, rx) = mpsc::channel();
        self.lint_rx = Some(rx);
        let c = ctx.clone();
        let mut files = Vec::new();
        for path in self.project.iter().flat_map(|p| &p.files).filter(|f| is_hdl(&f.to_string_lossy())) {
            let name = path.file_name().unwrap_or_default().to_string_lossy().into_owned();
            match fs::read_to_string(path) {
                Ok(text) => files.push((name, text)),
                Err(e) => {
                    let _ = tx.send(core::LintReport::incomplete(format!("Cannot read {name}: {e}")));
                    ctx.request_repaint();
                    return;
                }
            }
        }
        core::spawn_lint(
            self.root.clone(),
            self.wsl_distro.clone(),
            files,
            tx,
            move || c.request_repaint(),
        );
    }

    fn refresh_doctor(&mut self, ctx: &egui::Context) {
        let (tx, rx) = mpsc::channel();
        self.doctor_rx = Some(rx);
        let (root, wsl, c) = (self.root.clone(), self.wsl_distro.clone(), ctx.clone());
        std::thread::spawn(move || {
            let _ = tx.send(core::parse_doctor(&root, wsl.as_deref()));
            c.request_repaint();
        });
    }

    fn start_smoke(&mut self, ctx: &egui::Context) {
        if self.smoke_running {
            return;
        }
        self.smoke_running = true;
        self.smoke_result = None;
        self.smoke_log.clear();
        self.smoke_cancel.store(false, Ordering::Relaxed);
        let (tx, rx) = mpsc::channel();
        self.smoke_rx = Some(rx);
        let c = ctx.clone();
        core::spawn_smoke(
            self.root.clone(),
            self.wsl_distro.clone(),
            self.smoke_family.to_string(),
            tx,
            move || c.request_repaint(),
            Arc::clone(&self.smoke_cancel),
            Arc::clone(&self.smoke_child),
        );
    }

    fn start_detect(&mut self, ctx: &egui::Context) {
        if self.programmer.busy {
            return;
        }
        self.programmer.busy = true;
        let (tx, rx) = mpsc::channel();
        self.prog_rx = Some(rx);
        let c = ctx.clone();
        workspace::spawn_detect_programmers(self.root.clone(), tx, move || c.request_repaint());
    }

    fn start_program(&mut self, ctx: &egui::Context) {
        if self.programmer.busy {
            return;
        }
        self.programmer.busy = true;
        self.programmer.confirm_open = false;
        self.programmer.last_result = None;
        let (tx, rx) = mpsc::channel();
        self.prog_rx = Some(rx);
        let c = ctx.clone();
        workspace::spawn_program_hardware(self.programmer.pending_cmd.clone(), tx, move || c.request_repaint());
    }

    /// Drain every worker channel. A worker that disappears without reporting is treated as failed.
    fn poll(&mut self, ctx: &egui::Context) {
        let mut db_changed = false;
        for ev in self.db.poll(ctx) {
            db_changed = true;
            match ev {
                db_panel::DbEvent::Installed(f) => {
                    self.toasts.success(format!("{} chip database installed", f.label()));
                    self.db_installed_now.push(f);
                }
                db_panel::DbEvent::Removed(f) => self.toasts.info(format!("{} chip database removed", f.label())),
                db_panel::DbEvent::Failed(_, e) => self.toasts.error(format!("Chip database: {e}")),
                db_panel::DbEvent::PackInstalled(pack) => {
                    self.toasts.success(format!("{} pack installed", pack.label()));
                    self.pack_ready_now.push(pack);
                    self.on_tool_pack_changed(pack);
                }
                db_panel::DbEvent::PackLinked(pack, _) => {
                    self.toasts.success(format!("{} pack linked", pack.label()));
                    self.pack_ready_now.push(pack);
                    self.on_tool_pack_changed(pack);
                }
                db_panel::DbEvent::PackUnlinked(pack) => {
                    self.toasts.info(format!("{} pack unlinked", pack.label()));
                    self.on_tool_pack_changed(pack);
                }
                db_panel::DbEvent::PackRemoved(pack) => {
                    self.toasts.info(format!("{} pack removed", pack.label()));
                    self.on_tool_pack_changed(pack);
                }
                db_panel::DbEvent::PackFailed(pack, e) => {
                    self.toasts.error(format!("{}: {e}", pack.short_label()));
                }
            }
        }
        if db_changed && self.doctor_rx.is_none() {
            self.refresh_doctor(ctx);
        }
        if let Some(rx) = &self.doctor_rx {
            match rx.try_recv() {
                Ok(rep) => {
                    self.doctor = rep;
                    self.doctor_rx = None;
                }
                Err(TryRecvError::Disconnected) => self.doctor_rx = None,
                Err(TryRecvError::Empty) => {}
            }
        }

        if let Some(rx) = self.build_rx.take() {
            let mut keep = true;
            loop {
                match rx.try_recv() {
                    Ok(BuildEvent::Log(l)) => {
                        self.analyzer.build_log(&l);
                        self.out_log.push(l);
                    }
                    Ok(BuildEvent::Stage(s)) => self.active_stage = s,
                    Ok(BuildEvent::Progress(update)) => self.live_build.update(update),
                    Ok(BuildEvent::Done(rc, rep)) => {
                        self.finish_build(rc, rep);
                        keep = false;
                        break;
                    }
                    Err(TryRecvError::Empty) => break,
                    Err(TryRecvError::Disconnected) => {
                        self.out_log.push("Error: the build stopped unexpectedly.");
                        self.finish_build(-1, None);
                        keep = false;
                        break;
                    }
                }
            }
            if keep {
                self.build_rx = Some(rx);
            }
        }
        if self.building {
            if let Some(st) = self.build_started {
                self.build_elapsed = st.elapsed().as_secs_f32();
            }
        }

        if let Some(rx) = self.sim_rx.take() {
            let mut keep = true;
            loop {
                match rx.try_recv() {
                    Ok(SimEvent::Log(l)) => self.sim_log.push(l),
                    Ok(SimEvent::SelfCheck(b)) => self.sim_selfcheck = Some(b),
                    Ok(SimEvent::Done(rc, vcd)) => {
                        self.sim_running = false;
                        self.sim_result = Some(rc);
                        if let Some(v) = vcd {
                            self.waveform.load_simulation(&v);
                        }
                        if rc == 0 {
                            if self.sim_selfcheck == Some(true) {
                                self.toasts.success("Testbench finished");
                            }
                        } else if rc != 130 {
                            self.reveal_console();
                            self.console_tab = ConsoleTab::Simulation;
                            self.toasts.error("Simulation failed. See the simulation log.");
                        }
                        keep = false;
                        break;
                    }
                    Err(TryRecvError::Empty) => break,
                    Err(TryRecvError::Disconnected) => {
                        self.sim_running = false;
                        self.sim_result = Some(-1);
                        keep = false;
                        break;
                    }
                }
            }
            if keep {
                self.sim_rx = Some(rx);
            }
        }

        if let Some(rx) = &self.lint_rx {
            match rx.try_recv() {
                Ok(report) => {
                    let failed = !report.passed;
                    let count = report.diagnostics.len();
                    if failed || count > 0 {
                        let status = if report.diagnostics.iter().any(|d| d.is_error) { Status::Fail } else { Status::Warn };
                        self.toasts.push(status, report.summary.clone());
                        self.console_tab = ConsoleTab::Problems;
                        self.reveal_console();
                    } else {
                        self.toasts.success("No problems found");
                    }
                    self.editor.diagnostics = report.diagnostics;
                    self.lint_summary = Some((report.passed, report.summary));
                    self.lint_running = false;
                    self.lint_rx = None;
                }
                Err(TryRecvError::Disconnected) => {
                    self.lint_summary = Some((false, "Lint stopped unexpectedly. Run the check again.".into()));
                    self.lint_running = false;
                    self.lint_rx = None;
                }
                Err(TryRecvError::Empty) => {}
            }
        }

        if let Some(rx) = self.smoke_rx.take() {
            let mut keep = true;
            loop {
                match rx.try_recv() {
                    Ok(BuildEvent::Log(l)) => self.smoke_log.push(l),
                    Ok(BuildEvent::Stage(_) | BuildEvent::Progress(_)) => {}
                    Ok(BuildEvent::Done(rc, _)) => {
                        self.smoke_running = false;
                        self.smoke_result = Some(rc == 0);
                        keep = false;
                        break;
                    }
                    Err(TryRecvError::Empty) => break,
                    Err(TryRecvError::Disconnected) => {
                        self.smoke_running = false;
                        self.smoke_result = Some(false);
                        keep = false;
                        break;
                    }
                }
            }
            if keep {
                self.smoke_rx = Some(rx);
            }
        }

        if let Some(rx) = self.prog_rx.take() {
            let mut keep = true;
            loop {
                match rx.try_recv() {
                    Ok(ProgEvent::DetectDone(tools, cables, logs)) => {
                        self.programmer.tools = tools;
                        self.programmer.cables = cables;
                        self.programmer.detected = true;
                        self.programmer.log_lines.extend(logs);
                        self.programmer.busy = false;
                        let flow = self.flow();
                        let board_opt = (!self.board_id.is_empty()).then_some(self.board_id.as_str());
                        let preferred = workspace::preferred_tools_for_target(&flow, board_opt);
                        let prefer_dfu_ofl = workspace::is_dfu_board(&flow, board_opt)
                            && self.programmer.tools.iter().any(|(x, _)| x == "openFPGALoader");
                        if prefer_dfu_ofl
                            || !self.programmer.tools.iter().any(|(t, _)| *t == self.prog_tool)
                        {
                            self.prog_tool = preferred
                                .iter()
                                .find(|t| self.programmer.tools.iter().any(|(x, _)| x == *t))
                                .map(|t| t.to_string())
                                .unwrap_or_default();
                        }
                        keep = false;
                        break;
                    }
                    Ok(ProgEvent::Log(l)) => self.programmer.log_lines.push(l),
                    Ok(ProgEvent::Done(rc)) => {
                        self.programmer.busy = false;
                        self.programmer.last_result = Some(rc == 0);
                        if rc == 0 {
                            self.toasts.success("Device programmed");
                        } else {
                            self.toasts.error("Programming failed. See the programmer log.");
                        }
                        keep = false;
                        break;
                    }
                    Err(TryRecvError::Empty) => break,
                    Err(TryRecvError::Disconnected) => {
                        self.programmer.busy = false;
                        keep = false;
                        break;
                    }
                }
            }
            if keep {
                self.prog_rx = Some(rx);
            }
        }
        if self.programmer.log_lines.len() > 5000 {
            let n = self.programmer.log_lines.len() - 5000;
            self.programmer.log_lines.drain(0..n);
        }

        if self.building || self.sim_running || self.smoke_running || self.programmer.busy || self.lint_running {
            ctx.request_repaint_after(std::time::Duration::from_millis(100));
        }
    }

    fn on_tool_pack_changed(&mut self, pack: packs::ToolPack) {
        match pack {
            packs::ToolPack::Programmer => {
                self.programmer.detected = false;
            }
            packs::ToolPack::Riscv => {
                self.system.reset_compiler_cache();
            }
            packs::ToolPack::Simulators => {
                if self.db.bundled_share.is_some() {
                    let has = self.db.has_simulator("ghdl");
                    self.native_ghdl = Some(has);
                    for item in &mut self.doctor.items {
                        if item.name.to_ascii_lowercase().contains("ghdl") {
                            item.ok = has;
                        }
                    }
                }
            }
            _ => {}
        }
    }

    fn finish_build(&mut self, rc: i32, rep: Option<BuildReport>) {
        self.building = false;
        self.analyzer.finish_build(rc, rep.as_ref());
        if let Some(started) = self.build_started.take() {
            self.build_elapsed = started.elapsed().as_secs_f32();
        }
        self.build_rx = None;
        if let Ok(mut g) = self.child_slot.lock() {
            *g = None;
        }
        if rc == 130 {
            self.failed_stage = None;
            self.active_stage.clear();
            self.toasts.info("Build stopped");
            return;
        }
        match rep {
            Some(r) => {
                // Leave large post-route netlists on disk until a view needs them.
                // A new build has already cleared both views and their selection state.
                self.last_report = Some(r.clone());
                self.settings.record_build(&self.build_name(), &r, self.build_elapsed);
                self.report_time = workspace::now_secs();
                self.toasts.push(report::result_status(&r).0, report::completion_message(&r));
                if !r.build_ok {
                    self.failed_stage = Some(self.active_stage.clone());
                    self.reveal_console();
                    self.console_tab = ConsoleTab::Output;
                }
            }
            None => {
                let stage = if self.active_stage.is_empty() { "synth".to_string() } else { self.active_stage.clone() };
                self.failed_stage = Some(stage);
                self.toasts.error("Build failed. See the output log.");
                self.reveal_console();
                self.console_tab = ConsoleTab::Output;
            }
        }
        self.active_stage.clear();
    }

    /// Stops everything but a programmer, which may be writing flash.
    fn kill_everything(&mut self) {
        self.cancel_flag.store(true, Ordering::Relaxed);
        self.sim_cancel.store(true, Ordering::Relaxed);
        self.smoke_cancel.store(true, Ordering::Relaxed);
        self.db.cancel_all();
        self.virtual_fpga.shutdown();
        for slot in [&self.child_slot, &self.smoke_child] {
            if let Ok(mut g) = slot.lock() {
                if let Some(c) = g.as_mut() {
                    engine::kill_process_tree(c);
                }
            }
        }
    }

    fn goto_location(&mut self, file: &str, line: usize) {
        let dir = self.project_dir();
        if self.editor.goto(file, line, dir.as_deref()) {
            self.page = Page::Editor;
        } else {
            self.toasts.info(format!("{file} is not part of this project"));
        }
    }

    fn ensure_chip_loaded(&mut self) {
        if let Some(r) = &self.last_report {
            let pkg = if r.package.is_empty() { &self.package } else { &r.package };
            self.chip_planner.ensure_loaded(&r.out_dir, &r.device, pkg);
        }
    }

    fn handle_cross_probe(&mut self, action: CrossProbeAction) {
        match action {
            CrossProbeAction::HighlightChipNet(net) => {
                self.ensure_chip_loaded();
                self.chip_planner.focus_net_or_cell(&net);
                self.page = Page::Chip;
            }
            CrossProbeAction::HighlightChipPin { port, site } => {
                self.ensure_chip_loaded();
                self.chip_planner.focus_pin(&port, &site);
                self.page = Page::Chip;
            }
            CrossProbeAction::JumpToCodeSymbol(sym) => {
                let files = self.project.as_ref().map_or(&[][..], |p| p.files.as_slice());
                if self.editor.jump_to_symbol_definition(&sym, files) {
                    self.page = Page::Editor;
                } else {
                    self.toasts.info(format!("\"{sym}\" was not found in the project sources"));
                }
            }
            CrossProbeAction::JumpToSource { file, line } => self.goto_location(&file, line),
        }
    }

    fn apply_generated(&mut self, files: Vec<GeneratedFile>, force: bool) {
        let Some(dir) = self.project_dir() else {
            self.toasts.info("Open a project to add generated files.");
            return;
        };
        let mut need_confirm = Vec::new();
        for f in files {
            let Some(name) = workspace::safe_file_name(&f.name) else {
                self.toasts.error(format!("Invalid file name: {}", f.name));
                continue;
            };
            let path = match core::project_file(&dir, &name) {
                Ok(path) => path,
                Err(e) => {
                    self.toasts.error(e);
                    continue;
                }
            };
            if f.append {
                let mut old = fs::read_to_string(&path).unwrap_or_default();
                if !old.is_empty() && !old.ends_with('\n') {
                    old.push('\n');
                }
                old.push_str(&f.content);
                if let Err(e) = fs::write(&path, old) {
                    self.toasts.error(format!("Could not update {name}: {e}"));
                    continue;
                }
                if !self.editor.reload_file(&path) {
                    self.toasts.push(Status::Warn, format!("{name} has unsaved edits; the generated lines were appended on disk"));
                }
                self.toasts.success(format!("Updated {name}"));
            } else {
                if path.exists() && !force {
                    need_confirm.push(GeneratedFile { name: name.clone(), content: f.content, append: false });
                    continue;
                }
                if let Err(e) = fs::write(&path, &f.content) {
                    self.toasts.error(format!("Could not write {name}: {e}"));
                    continue;
                }
                self.editor.reload_file(&path);
                self.toasts.success(format!("Added {name}"));
            }
            self.editor.open_file(&path);
        }
        self.rescan_files();
        if !need_confirm.is_empty() {
            self.overwrite_queue = need_confirm;
            self.show_overwrite = true;
        }
    }
}

fn trim_num(v: f64) -> String {
    let s = format!("{:.3}", v);
    s.trim_end_matches('0').trim_end_matches('.').to_string()
}

type SimInputs = (Vec<(String, String)>, Option<PathBuf>);

/// The native simulator expects the design files even for generated stimulus.
/// Keep a selected Verilog bench separate so arbitrary names work without compiling it twice.
fn simulation_inputs(paths: &[PathBuf], tb: Option<&Path>, mode: SimMode) -> Result<SimInputs, String> {
    let mut files = Vec::new();
    for path in paths {
        let name = path.file_name().unwrap_or_default().to_string_lossy();
        let lower = name.to_lowercase();
        if Some(path.as_path()) == tb || (is_hdl(&lower) && engine::is_tb_name(&lower)) {
            continue;
        }
        if is_hdl(&lower) || lower.ends_with(".hex") || lower.ends_with(".mem") {
            let text = fs::read_to_string(path).map_err(|e| format!("Cannot read {name}: {e}"))?;
            files.push((name.into_owned(), text));
        }
    }
    if let Some(tb) = tb {
        if !tb.is_file() {
            return Err(format!("Testbench not found: {}", tb.display()));
        }
        if mode == SimMode::Vhdl {
            let name = tb.file_name().unwrap_or_default().to_string_lossy().into_owned();
            let text = fs::read_to_string(tb).map_err(|e| format!("Cannot read {name}: {e}"))?;
            files.push((name, text));
        } else {
            return Ok((files, Some(tb.to_path_buf())));
        }
    }
    Ok((files, None))
}

fn is_hdl(name: &str) -> bool {
    name.rsplit_once('.').is_some_and(|(_, ext)| {
        ["v", "sv", "vh", "svh", "vhd", "vhdl"].iter().any(|e| ext.eq_ignore_ascii_case(e))
    })
}

fn is_vhdl_path(path: &Path) -> bool {
    path.extension()
        .is_some_and(|e| e.eq_ignore_ascii_case("vhd") || e.eq_ignore_ascii_case("vhdl"))
}

fn is_user_verilog_path(path: &Path) -> bool {
    let is_v = path
        .extension()
        .is_some_and(|e| e.eq_ignore_ascii_case("v") || e.eq_ignore_ascii_case("sv"));
    let is_helper = path
        .file_name()
        .is_some_and(|n| n.to_string_lossy().eq_ignore_ascii_case("fpgaflow_ibufds.v"));
    is_v && !is_helper
}

/// Resolves the effective simulation mode before launching a run.
/// - Preserves explicit `SimMode::PostPnr`.
/// - When an explicit testbench is selected, switches between `SimMode::Rtl` and `SimMode::Vhdl`
///   in BOTH directions to match the testbench's language.
/// - Otherwise, when starting from `SimMode::Rtl`, excludes generated `fpgaflow_ibufds.v` clock
///   wrappers and checks `TOP` / project files so VHDL differential-clock boards run under GHDL.
fn auto_sim_mode(files: &[PathBuf], top: &str, selected_tb: Option<&Path>, current: SimMode) -> SimMode {
    if current == SimMode::PostPnr {
        return SimMode::PostPnr;
    }
    if let Some(tb) = selected_tb {
        if is_vhdl_path(tb) {
            return SimMode::Vhdl;
        }
        if is_user_verilog_path(tb) {
            return SimMode::Rtl;
        }
    }
    if current == SimMode::Vhdl {
        return SimMode::Vhdl;
    }
    let top = top.trim();
    if !top.is_empty() {
        let top_vhdl = files
            .iter()
            .any(|f| is_vhdl_path(f) && f.file_stem().is_some_and(|s| s.to_string_lossy().eq_ignore_ascii_case(top)));
        let top_verilog = files
            .iter()
            .any(|f| is_user_verilog_path(f) && f.file_stem().is_some_and(|s| s.to_string_lossy().eq_ignore_ascii_case(top)));
        if top_vhdl && !top_verilog {
            return SimMode::Vhdl;
        }
        if top_verilog && !top_vhdl {
            return SimMode::Rtl;
        }
    }
    let has_vhdl = files.iter().any(|f| is_vhdl_path(f));
    let has_verilog = files.iter().any(|f| is_user_verilog_path(f));
    if has_vhdl && !has_verilog {
        SimMode::Vhdl
    } else {
        SimMode::Rtl
    }
}

// ===========================================================================================
// Frame
// ===========================================================================================

impl eframe::App for StudioApp {
    fn raw_input_hook(&mut self, ctx: &egui::Context, input: &mut egui::RawInput) {
        if self.presses.feed(&mut input.events) {
            ctx.request_repaint();
        }
    }

    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        self.poll(ctx);
        self.poll_analyzer(ctx);
        self.poll_system(ctx);
        self.handle_close_request(ctx);
        self.handle_editor_requests(ctx);
        if !self.dialog_open() {
            self.handle_shortcuts(ctx);
            self.handle_drop(ctx);
        }
        self.update_title(ctx);

        self.top_bar(ctx);
        self.status_bar(ctx);
        if self.project.is_some() {
            self.nav(ctx);
        }
        if self.page == Page::Editor && self.project.is_some() && !self.focus_editor {
            self.editor_side_panels(ctx);
        }
        if self.console_visible() {
            self.console(ctx);
        }
        egui::CentralPanel::default()
            .frame(egui::Frame::none().fill(pal().bg))
            .show(ctx, |ui| match self.page {
                Page::Home => self.page_home(ui, ctx),
                Page::Editor => self.page_editor(ui, ctx),
                Page::Constraints => self.page_constraints(ui, ctx),
                Page::Ip => self.page_ip(ui),
                Page::System => self.page_system(ui, ctx),
                Page::Simulation => self.page_simulation(ui, ctx),
                Page::Analyzer => self.page_analyzer(ui, ctx),
                Page::Reports => self.page_reports(ui),
                Page::Timing => self.page_timing(ui, ctx),
                Page::Chip => self.page_chip(ui, ctx),
                Page::Program => self.page_program(ui, ctx),
            });

        self.dialogs(ctx);
        if self.settings.wrap_editor != self.editor.wrap_lines {
            self.settings.wrap_editor = self.editor.wrap_lines;
            self.settings.save();
        }
        self.toasts.show(ctx);
    }

    fn on_exit(&mut self, _gl: Option<&eframe::glow::Context>) {
        self.kill_everything();
        self.settings.editor_font_size = self.editor.font_size;
        self.settings.save();
    }
}

impl Drop for StudioApp {
    fn drop(&mut self) {
        self.kill_everything();
    }
}

impl StudioApp {
    fn handle_close_request(&mut self, ctx: &egui::Context) {
        if ctx.input(|i| i.viewport().close_requested()) && !self.quit_ok && self.editor.any_dirty() {
            ctx.send_viewport_cmd(egui::ViewportCommand::CancelClose);
            self.pending = Some(Pending::Quit);
            self.show_unsaved = true;
        }
    }

    fn handle_editor_requests(&mut self, ctx: &egui::Context) {
        self.sync_saved_files();
        if let Some(m) = self.editor.take_message() {
            self.toasts.info(m);
        }
        if self.editor.request_lint {
            self.editor.request_lint = false;
            self.start_lint(ctx);
        }
        if self.editor.request_sim {
            self.editor.request_sim = false;
            self.start_sim(ctx);
        }
        if self.editor.request_goto_def {
            self.editor.request_goto_def = false;
            if let Some(w) = self.editor.word_under_cursor() {
                let files = self.project.as_ref().map_or(&[][..], |p| p.files.as_slice());
                if !self.editor.jump_from_caret_to_definition(files) {
                    self.toasts.info(format!("No definition found for \"{w}\""));
                }
            }
        }
        if self.editor.request_project_search {
            self.editor.request_project_search = false;
            self.search.show(self.editor.word_under_cursor());
        }
        if let Some(tb_path) = self.editor.generated_tb.take() {
            let is_vhdl = is_vhdl_path(&tb_path);
            self.sim_tb = Some(tb_path);
            self.sim_mode = if is_vhdl { SimMode::Vhdl } else { SimMode::Rtl };
        }
        if self.editor.request_virtual_fpga {
            self.editor.request_virtual_fpga = false;
            self.open_project_in_virtual_fpga();
        }
    }

    fn select_sim_tb(&mut self, tb: Option<PathBuf>) {
        if let Some(path) = tb.as_deref() {
            if self.sim_mode != SimMode::PostPnr {
                if is_vhdl_path(path) {
                    self.sim_mode = SimMode::Vhdl;
                } else if is_user_verilog_path(path) {
                    self.sim_mode = SimMode::Rtl;
                }
            }
        }
        self.sim_tb = tb;
    }

    fn ghdl_available(&self) -> Option<bool> {
        if self.doctor_rx.is_none() && !self.doctor.items.is_empty() {
            if let Some(item) = self
                .doctor
                .items
                .iter()
                .find(|i| i.name.to_ascii_lowercase().contains("ghdl"))
            {
                return Some(item.ok);
            }
        }
        self.native_ghdl
    }

    fn active_wizard_project_info(&mut self) -> (Vec<wizards::WizardPort>, Option<String>) {
        const DISK_CHECK_INTERVAL: std::time::Duration = std::time::Duration::from_secs(2);
        let dir = self.project_dir();
        let need_fs_scan = self.wizard_ports_cache.project_dir != dir
            || self.wizard_ports_cache.fs_rev != self.fs_rev
            || self
                .wizard_ports_cache
                .last_fs_check
                .is_none_or(|t| t.elapsed() >= DISK_CHECK_INTERVAL);
        let disk_sig = if need_fs_scan {
            #[cfg(test)]
            {
                self.wizard_ports_cache.fs_scans += 1;
            }
            self.wizard_ports_cache
                .tab_filter
                .sync_dir(dir.as_deref(), true);
            self.wizard_ports_cache.last_fs_check = Some(Instant::now());
            self.wizard_ports_cache.constraints_file = dir
                .as_deref()
                .and_then(workspace::find_constraints_file);
            chip_planner::project_disk_hash(dir.as_deref())
        } else {
            self.wizard_ports_cache.disk_sig
        };
        let editor_sig = chip_planner::editor_sources_hash_cached(
            &mut self.wizard_ports_cache.tab_filter,
            dir.as_deref(),
            &self.editor,
        );
        let changed = self.wizard_ports_cache.project_dir != dir
            || self.wizard_ports_cache.top_module != self.top_module
            || self.wizard_ports_cache.editor_sig != editor_sig
            || self.wizard_ports_cache.disk_sig != disk_sig;
        if changed {
            let pref = (!self.top_module.trim().is_empty()).then_some(self.top_module.trim());
            let ports = chip_planner::project_top_ports(dir.as_deref(), &self.editor, pref);
            self.wizard_ports_cache.project_dir = dir;
            self.wizard_ports_cache.top_module = self.top_module.clone();
            self.wizard_ports_cache.fs_rev = self.fs_rev;
            self.wizard_ports_cache.editor_sig = editor_sig;
            self.wizard_ports_cache.disk_sig = disk_sig;
            self.wizard_ports_cache.ports = ports;
        } else {
            self.wizard_ports_cache.fs_rev = self.fs_rev;
        }
        (
            self.wizard_ports_cache.ports.clone(),
            self.wizard_ports_cache.constraints_file.clone(),
        )
    }

    #[cfg(test)]
    fn active_top_ports(&mut self) -> Vec<wizards::WizardPort> {
        self.active_wizard_project_info().0
    }

    fn open_project_in_virtual_fpga(&mut self) {
        let Some(dir) = self.project_dir() else {
            let board_id = (!self.board_id.is_empty()).then_some(self.board_id.as_str());
            let board = workspace::match_virtual_board(board_id, &self.device, &self.package);
            self.virtual_fpga.open_demo(board);
            return;
        };

        let canonical_identity = |path: &Path| -> Option<PathBuf> {
            fs::canonicalize(path).ok().or_else(|| {
                let parent = path.parent()?;
                let name = path.file_name()?;
                Some(fs::canonicalize(parent).ok()?.join(name))
            })
        };
        let canon_dir = fs::canonicalize(&dir).unwrap_or_else(|_| dir.clone());
        let rel_inside_project = |path: &Path| -> Option<PathBuf> {
            let canon_path = canonical_identity(path)?;
            let rel = canon_path.strip_prefix(&canon_dir).ok()?;
            if rel.as_os_str().is_empty()
                || rel
                    .components()
                    .any(|c| !matches!(c, std::path::Component::Normal(_)))
            {
                return None;
            }
            Some(rel.to_path_buf())
        };

        let is_data_ext = |path: &Path| {
            path.extension()
                .and_then(|s| s.to_str())
                .is_some_and(|ext| {
                    matches!(
                        ext.to_ascii_lowercase().as_str(),
                        "hex" | "mem" | "bin" | "mif" | "dat" | "init" | "coe"
                    )
                })
        };
        let is_header_ext = |path: &Path| {
            path.extension()
                .and_then(|s| s.to_str())
                .is_some_and(|ext| matches!(ext.to_ascii_lowercase().as_str(), "vh" | "svh" | "inc"))
        };
        let is_overlay_ext = |name: &str| {
            let lower = name.to_ascii_lowercase();
            is_hdl(&lower)
                || lower.rsplit_once('.').is_some_and(|(_, ext)| {
                    matches!(
                        ext,
                        "inc" | "hex" | "mem" | "bin" | "mif" | "dat" | "init" | "coe"
                    )
                })
        };

        // 1. Capture ALL dirty readable open editor buffers by canonical identity (so shared
        // `../common/shared.v` never collides with `project/common/shared.v`), plus project-local
        // overlays and dirty `design.cfg` FIRST.
        let mut dirty_by_canon: std::collections::HashMap<PathBuf, String> =
            std::collections::HashMap::new();
        let mut overlays: std::collections::BTreeMap<PathBuf, String> =
            std::collections::BTreeMap::new();
        let mut dirty_cfg_text: Option<String> = None;
        for tab in &self.editor.tabs {
            if tab.unreadable || !tab.dirty {
                continue;
            }
            if let Some(canon) = tab.path.as_deref().and_then(canonical_identity) {
                dirty_by_canon.insert(canon, tab.content.clone());
            }
            if tab.name.eq_ignore_ascii_case("design.cfg") {
                if tab
                    .path
                    .as_deref()
                    .is_none_or(|p| rel_inside_project(p).as_deref() == Some(Path::new("design.cfg")))
                {
                    dirty_cfg_text = Some(tab.content.clone());
                }
                continue;
            }
            if !is_overlay_ext(&tab.name) {
                continue;
            }
            let rel = match tab.path.as_deref() {
                Some(tp) => rel_inside_project(tp),
                None => workspace::safe_file_name(&tab.name).map(PathBuf::from),
            };
            if let Some(rel) = rel {
                overlays.insert(rel, tab.content.clone());
            }
        }

        // 2. Read effective design.cfg (preferring dirty editor buffer) BEFORE selecting the board.
        let cfg_map = if let Some(ref txt) = dirty_cfg_text {
            core::parse_cfg_text(txt.strip_prefix('\u{FEFF}').unwrap_or(txt))
        } else {
            editor::read_text_file(&dir.join("design.cfg"))
                .map(|(txt, _, _)| core::parse_cfg_text(&txt))
                .unwrap_or_default()
        };
        let effective_board_id: Option<String> = if dirty_cfg_text.is_some() {
            cfg_map
                .get("BOARD")
                .map(|v| v.trim().to_string())
                .filter(|v| !v.is_empty())
        } else {
            (!self.board_id.trim().is_empty())
                .then(|| self.board_id.trim().to_string())
                .or_else(|| {
                    cfg_map
                        .get("BOARD")
                        .map(|v| v.trim().to_string())
                        .filter(|v| !v.is_empty())
                })
        };
        let effective_device: String = if dirty_cfg_text.is_some() {
            cfg_map
                .get("DEVICE")
                .map(|v| v.trim().to_string())
                .filter(|v| !v.is_empty())
                .unwrap_or_else(|| self.device.clone())
        } else {
            self.device.clone()
        };
        let effective_package: String = if dirty_cfg_text.is_some() {
            cfg_map
                .get("PACKAGE")
                .map(|v| v.trim().to_string())
                .filter(|v| !v.is_empty())
                .unwrap_or_else(|| self.package.clone())
        } else {
            self.package.clone()
        };
        let board = workspace::match_virtual_board(
            effective_board_id.as_deref(),
            &effective_device,
            &effective_package,
        );
        let effective_freq = cfg_map
            .get("FREQ")
            .and_then(|v| v.parse::<f64>().ok())
            .filter(|v| v.is_finite() && *v > 0.0)
            .unwrap_or(self.freq_mhz);
        let effective_top: Option<String> = if dirty_cfg_text.is_some() {
            cfg_map
                .get("TOP")
                .map(|v| v.trim().to_string())
                .filter(|v| !v.is_empty())
        } else {
            (!self.top_module.trim().is_empty())
                .then(|| self.top_module.trim().to_string())
                .or_else(|| {
                    cfg_map
                        .get("TOP")
                        .map(|v| v.trim().to_string())
                        .filter(|v| !v.is_empty())
                })
        };

        let srcs: Vec<String> = cfg_map
            .get("SRCS")
            .map(|v| v.split_whitespace().map(str::to_string).collect())
            .unwrap_or_default();

        // 3. Assemble candidate HDL sources, honoring read-only `SRCS` via `engine::resolve_source_path`
        // (supporting shared sources such as `../common/acc.v` while refusing unsafe names/UNC/ADS).
        let mut hdl_candidates: Vec<(String, PathBuf, String)> = Vec::new();
        if !srcs.is_empty() {
            for src in &srcs {
                let full = match engine::resolve_source_path(&dir, src) {
                    Ok(p) => p,
                    Err(why) => {
                        self.toasts.error(format!("design.cfg SRCS ({src}): {why}"));
                        return;
                    }
                };
                if !is_hdl(src) && !src.to_ascii_lowercase().ends_with(".inc") {
                    self.toasts.error(format!(
                        "design.cfg lists {src:?}, which is not a supported HDL file."
                    ));
                    return;
                }
                let content = if let Some(dirty) =
                    canonical_identity(&full).and_then(|c| dirty_by_canon.get(&c)).cloned()
                {
                    dirty
                } else if let Some(ov) = rel_inside_project(&full).and_then(|rel| overlays.get(&rel).cloned()) {
                    ov
                } else {
                    match editor::read_text_file(&full) {
                        Ok((txt, _, _)) => txt,
                        Err(e) => {
                            self.toasts.error(format!(
                                "design.cfg lists {src}, which could not be read: {e}"
                            ));
                            return;
                        }
                    }
                };
                let name = full
                    .file_name()
                    .map(|n| n.to_string_lossy().to_string())
                    .unwrap_or_else(|| src.clone());
                hdl_candidates.push((name, full, content));
            }
        } else {
            let collected = chip_planner::collect_project_files(Some(&dir), &self.editor);
            for f in collected {
                let lower = f.name.to_ascii_lowercase();
                if !is_hdl(&lower) || engine::is_tb_name(&lower) {
                    continue;
                }
                let full = f.path.unwrap_or_else(|| dir.join(&f.name));
                hdl_candidates.push((f.name, full, f.content));
            }
        }

        // 4. Resolve top module. If `TOP=` is explicitly set in design.cfg and cannot be found,
        // surface a clear error instead of silently opening an unrelated module.
        let (top_mod, top_idx) = if let Some(ref explicit_top) = effective_top {
            let found = hdl_candidates.iter().enumerate().find_map(|(idx, (name, _, content))| {
                let lo = name.to_ascii_lowercase();
                if engine::is_tb_name(&lo) {
                    return None;
                }
                if lo.ends_with(".v") || lo.ends_with(".sv") {
                    chip_planner::parse_verilog_modules(content)
                        .into_iter()
                        .find(|m| m.name.eq_ignore_ascii_case(explicit_top))
                        .map(|m| (m, idx))
                } else if lo.ends_with(".vhd") || lo.ends_with(".vhdl") {
                    chip_planner::parse_vhdl_entities(content)
                        .into_iter()
                        .find(|m| m.name.eq_ignore_ascii_case(explicit_top))
                        .map(|m| (m, idx))
                } else {
                    None
                }
            });
            match found {
                Some(pair) => pair,
                None => {
                    self.toasts.error(format!(
                        "Top module \"{explicit_top}\" (from design.cfg) was not found in the project HDL sources."
                    ));
                    return;
                }
            }
        } else {
            let pairs: Vec<(&str, &str)> = hdl_candidates
                .iter()
                .map(|(n, _, c)| (n.as_str(), c.as_str()))
                .collect();
            let Some(top_mod) = chip_planner::find_top_module(&pairs, None) else {
                self.virtual_fpga.open_demo(board);
                self.toasts
                    .info("No HDL top module found in this project. Opened Virtual FPGA demo.");
                return;
            };
            let Some(top_idx) = hdl_candidates.iter().position(|(name, _, content)| {
                let lo = name.to_ascii_lowercase();
                if engine::is_tb_name(&lo) {
                    return false;
                }
                if lo.ends_with(".v") || lo.ends_with(".sv") {
                    chip_planner::parse_verilog_modules(content)
                        .iter()
                        .any(|m| m.name.eq_ignore_ascii_case(&top_mod.name))
                } else if lo.ends_with(".vhd") || lo.ends_with(".vhdl") {
                    chip_planner::parse_vhdl_entities(content)
                        .iter()
                        .any(|m| m.name.eq_ignore_ascii_case(&top_mod.name))
                } else {
                    false
                }
            }) else {
                self.virtual_fpga.open_demo(board);
                self.toasts
                    .info("No HDL top module found in this project. Opened Virtual FPGA demo.");
                return;
            };
            (top_mod, top_idx)
        };

        let (_, top_path, top_text) = hdl_candidates[top_idx].clone();
        let top_is_vhdl = is_vhdl_path(&top_path);
        let top_canon = canonical_identity(&top_path);
        let mut dep_files = Vec::new();
        let mut dep_snapshots = std::collections::BTreeMap::new();
        let mut extra_header_sources: Vec<(PathBuf, String)> = Vec::new();
        for (i, (name, path, content)) in hdl_candidates.into_iter().enumerate() {
            if i == top_idx || path == top_path {
                continue;
            }
            if let (Some(a), Some(b)) = (&top_canon, canonical_identity(&path)) {
                if *a == b {
                    continue;
                }
            }
            let lower = name.to_ascii_lowercase();
            if is_header_ext(&path) {
                extra_header_sources.push((path, content));
                continue;
            }
            if !top_is_vhdl && (lower.ends_with(".vhd") || lower.ends_with(".vhdl")) {
                continue;
            }
            dep_snapshots.insert(path.clone(), content);
            dep_files.push(path);
        }

        // 5. Snapshot clean + dirty project memory/data files AND included headers (including
        // nested subdirectories and parent directories of external `SRCS` files) into memory so
        // Virtual FPGA compiles in a 100% isolated temp run dir without mid-session disk drift.
        const MAX_DATA_SNAPSHOT_BYTES: u64 = 64 * 1024 * 1024;
        let mut data_snapshots: std::collections::BTreeMap<PathBuf, Vec<u8>> =
            std::collections::BTreeMap::new();
        let mut header_snapshots: std::collections::BTreeMap<PathBuf, String> =
            std::collections::BTreeMap::new();
        let mut header_include_dirs: Vec<PathBuf> = vec![PathBuf::from("proj")];
        let push_inc_dir = |dirs: &mut Vec<PathBuf>, d: PathBuf| {
            if !dirs.iter().any(|existing| existing == &d) {
                dirs.push(d);
            }
        };

        // Walk project_dir up to depth 3 for clean/dirty memory files & nested headers.
        let mut data_budget_used: u64 = 0;
        let mut stack: Vec<(PathBuf, PathBuf, usize)> = vec![(dir.clone(), PathBuf::new(), 0)];
        while let Some((cur_dir, rel_dir, depth)) = stack.pop() {
            let Ok(rd) = fs::read_dir(&cur_dir) else { continue };
            let mut entries: Vec<_> = rd.flatten().collect();
            entries.sort_by_cached_key(|e| e.file_name().to_string_lossy().to_lowercase());
            for e in entries {
                let p = e.path();
                let name = e.file_name().to_string_lossy().to_string();
                let rel = if rel_dir.as_os_str().is_empty() {
                    PathBuf::from(&name)
                } else {
                    rel_dir.join(&name)
                };
                if p.is_dir() {
                    let lo = name.to_ascii_lowercase();
                    if depth < 3
                        && !name.starts_with('.')
                        && !matches!(lo.as_str(), "build" | "target" | "node_modules")
                    {
                        stack.push((p, rel, depth + 1));
                    }
                    continue;
                }
                if !p.is_file() {
                    continue;
                }
                if is_data_ext(&p) {
                    if let Some(dirty) = canonical_identity(&p)
                        .and_then(|c| dirty_by_canon.get(&c))
                        .or_else(|| overlays.get(&rel))
                    {
                        let bytes = dirty.replace("\r\n", "\n").into_bytes();
                        if data_budget_used.saturating_add(bytes.len() as u64) <= MAX_DATA_SNAPSHOT_BYTES {
                            data_budget_used += bytes.len() as u64;
                            data_snapshots.insert(rel, bytes);
                        }
                    } else if let Ok(meta) = fs::metadata(&p) {
                        if meta.len() <= MAX_DATA_SNAPSHOT_BYTES
                            && data_budget_used.saturating_add(meta.len()) <= MAX_DATA_SNAPSHOT_BYTES
                        {
                            if let Ok(bytes) = fs::read(&p) {
                                data_budget_used += bytes.len() as u64;
                                data_snapshots.insert(rel, bytes);
                            }
                        }
                    }
                } else if is_header_ext(&p) {
                    let text = canonical_identity(&p)
                        .and_then(|c| dirty_by_canon.get(&c))
                        .cloned()
                        .or_else(|| overlays.get(&rel).cloned())
                        .or_else(|| editor::read_text_file(&p).ok().map(|(t, _, _)| t));
                    if let Some(txt) = text {
                        let snap_rel = PathBuf::from("proj").join(&rel);
                        if let Some(parent) = snap_rel.parent() {
                            push_inc_dir(&mut header_include_dirs, parent.to_path_buf());
                        }
                        header_snapshots.insert(snap_rel, txt);
                    }
                }
            }
        }
        // Include any dirty unsaved data/header overlays not yet present on disk.
        for (rel, text) in &overlays {
            if is_data_ext(rel) {
                data_snapshots
                    .entry(rel.clone())
                    .or_insert_with(|| text.replace("\r\n", "\n").into_bytes());
            } else if is_header_ext(rel) {
                let snap_rel = PathBuf::from("proj").join(rel);
                if let Some(parent) = snap_rel.parent() {
                    push_inc_dir(&mut header_include_dirs, parent.to_path_buf());
                }
                header_snapshots.insert(snap_rel, text.clone());
            }
        }

        // Snapshot headers next to external `SRCS` files (e.g. `../common/defs.vh`) and ensure
        // nested source parent dirs under `proj/` are also on the isolated `-I` list.
        let mut ext_slots: std::collections::HashMap<PathBuf, String> =
            std::collections::HashMap::new();
        let mut snapshot_source_parent = |src_path: &Path| {
            if let Some(rel) = rel_inside_project(src_path) {
                if let Some(parent) = rel.parent().filter(|p| !p.as_os_str().is_empty()) {
                    push_inc_dir(&mut header_include_dirs, PathBuf::from("proj").join(parent));
                }
                return;
            }
            let Some(parent) = src_path.parent().filter(|p| p.is_dir()) else {
                return;
            };
            let canon_parent = fs::canonicalize(parent).unwrap_or_else(|_| parent.to_path_buf());
            if ext_slots.contains_key(&canon_parent) {
                return;
            }
            let slot = format!("ext_{}", ext_slots.len());
            ext_slots.insert(canon_parent.clone(), slot.clone());
            push_inc_dir(&mut header_include_dirs, PathBuf::from(&slot));
            let mut ext_stack: Vec<(PathBuf, PathBuf, usize)> =
                vec![(canon_parent, PathBuf::new(), 0)];
            while let Some((cur, rel_sub, depth)) = ext_stack.pop() {
                let Ok(rd) = fs::read_dir(&cur) else { continue };
                for e in rd.flatten() {
                    let p = e.path();
                    let name = e.file_name().to_string_lossy().to_string();
                    let rel = if rel_sub.as_os_str().is_empty() {
                        PathBuf::from(&name)
                    } else {
                        rel_sub.join(&name)
                    };
                    if p.is_dir() {
                        let lo = name.to_ascii_lowercase();
                        if depth < 2
                            && !name.starts_with('.')
                            && !matches!(lo.as_str(), "build" | "target" | "node_modules")
                        {
                            ext_stack.push((p, rel, depth + 1));
                        }
                        continue;
                    }
                    if p.is_file() && is_header_ext(&p) {
                        let text = canonical_identity(&p)
                            .and_then(|c| dirty_by_canon.get(&c))
                            .cloned()
                            .or_else(|| editor::read_text_file(&p).ok().map(|(t, _, _)| t));
                        if let Some(txt) = text {
                            let snap_rel = PathBuf::from(&slot).join(&rel);
                            if let Some(par) = snap_rel.parent() {
                                push_inc_dir(&mut header_include_dirs, par.to_path_buf());
                            }
                            header_snapshots.insert(snap_rel, txt);
                        }
                    }
                }
            }
        };
        snapshot_source_parent(&top_path);
        for dep in &dep_files {
            snapshot_source_parent(dep);
        }
        for (hdr_path, _) in &extra_header_sources {
            snapshot_source_parent(hdr_path);
        }
        drop(snapshot_source_parent);
        for (hdr_path, hdr_content) in extra_header_sources {
            if let Some(rel) = rel_inside_project(&hdr_path) {
                let snap_rel = PathBuf::from("proj").join(&rel);
                if let Some(par) = snap_rel.parent() {
                    push_inc_dir(&mut header_include_dirs, par.to_path_buf());
                }
                header_snapshots.insert(snap_rel, hdr_content);
            } else if let Some(parent) = hdr_path.parent() {
                let canon_parent = fs::canonicalize(parent).unwrap_or_else(|_| parent.to_path_buf());
                if let Some(slot) = ext_slots.get(&canon_parent) {
                    if let Some(name) = hdr_path.file_name() {
                        header_snapshots.insert(PathBuf::from(slot).join(name), hdr_content);
                    }
                }
            }
        }

        self.virtual_fpga.load_project_design(
            &dir,
            &top_path,
            top_text,
            &top_mod,
            dep_files,
            dep_snapshots,
            overlays,
            data_snapshots,
            header_snapshots,
            header_include_dirs,
            board,
            effective_freq,
        );
    }

    fn dialog_open(&self) -> bool {
        self.commands.open || self.new_project.open || self.show_devices || self.show_examples || self.synth_ui.open
            || self.show_settings || self.show_help || self.search.open || self.show_new_file
            || self.system_dialog_open() || self.show_unsaved || self.show_overwrite || self.programmer.confirm_open || self.db.prompt_open()
    }

    fn handle_drop(&mut self, ctx: &egui::Context) {
        let path = ctx.input(|i| i.raw.dropped_files.first().and_then(|f| f.path.clone()));
        let Some(path) = path else { return };
        if path.is_dir() {
            self.open_recent(path, ctx);
        } else if path.file_name().is_some_and(|n| n.eq_ignore_ascii_case("design.cfg")) {
            if let Some(dir) = path.parent() {
                self.open_recent(dir.to_path_buf(), ctx);
            }
        } else if path.extension().is_some_and(|x| x.eq_ignore_ascii_case("vcd") || x.eq_ignore_ascii_case("ffs")) {
            self.page = Page::Simulation;
            self.waveform.load_file(&path);
        } else {
            self.toasts.info("Drop a project folder, design.cfg, VCD or FFS capture.");
        }
    }

    fn handle_shortcuts(&mut self, ctx: &egui::Context) {
        use widgets::pressed_with;
        if ctx.input(|i| pressed_with(i, egui::Key::K, |m| m.command)) {
            self.commands.show();
            return;
        }
        if ctx.input(|i| i.key_pressed(egui::Key::F1)) {
            self.show_help = true;
            return;
        }
        if ctx.input(|i| i.key_pressed(egui::Key::F11)) {
            self.toggle_focus();
        }
        if self.project.is_some() {
            let width = ctx.screen_rect().width();
            for (key, pane) in [(egui::Key::Num1, EditorPane::Files), (egui::Key::Num2, EditorPane::Build)] {
                if ctx.input_mut(|i| pressed_with(i, key, |m| m.command && !m.alt && !m.shift)
                    && i.consume_key(egui::Modifiers::COMMAND, key)) {
                    if let Some(show) = self.pane_action(pane, width) {
                        self.set_pane(pane, show, width);
                    }
                    return;
                }
            }
        }
        let lint = ctx.input(|i| i.key_pressed(egui::Key::F7));
        if lint {
            self.start_lint(ctx);
        }
        let ((build, rebuild), sim, newp, open, search, console, settings) = ctx.input(|i| {
            let ctrl = |key| pressed_with(i, key, |m| m.command);
            let ctrl_shift = |key| pressed_with(i, key, |m| m.command && m.shift);
            (
                (ctrl(egui::Key::Enter) || ctrl(egui::Key::B), ctrl_shift(egui::Key::Enter) || ctrl_shift(egui::Key::B)),
                i.key_pressed(egui::Key::F5),
                pressed_with(i, egui::Key::N, |m| m.command && !m.shift),
                ctrl(egui::Key::O),
                ctrl_shift(egui::Key::F),
                ctrl(egui::Key::J),
                ctrl(egui::Key::Comma),
            )
        });
        if build {
            self.build_project(ctx, rebuild);
        }
        if sim {
            self.start_sim(ctx);
        }
        if newp {
            self.begin_new_project();
        }
        if open {
            self.open_project_dialog(ctx);
        }
        // In the editor, Ctrl+Shift+F is handled by the editor (it pre-fills the word under the caret).
        if self.page == Page::Chip && ctx.input(|i| pressed_with(i, egui::Key::F, |m| m.command && !m.shift)) {
            self.chip_planner.request_search();
        }
        if search && self.project.is_some() && self.page != Page::Editor {
            self.search.show(None);
        }
        if console {
            self.toggle_console();
        }
        if settings {
            self.show_settings = true;
        }
    }

    fn update_title(&mut self, ctx: &egui::Context) {
        let t = match &self.project {
            Some(p) => format!("{}{} — LogicRook Studio", if self.editor.any_dirty() { "* " } else { "" }, p.name),
            None => "LogicRook Studio".to_string(),
        };
        if t != self.last_title {
            ctx.send_viewport_cmd(egui::ViewportCommand::Title(t.clone()));
            self.last_title = t;
        }
    }

    fn begin_new_project(&mut self) {
        if self.can_switch_project() {
            self.new_project.ghdl_available = self.ghdl_available();
            self.new_project.show(Path::new(&self.settings.projects_dir));
        }
    }

    fn open_project_dialog(&mut self, ctx: &egui::Context) {
        let start = self
            .project_dir()
            .and_then(|d| d.parent().map(Path::to_path_buf))
            .unwrap_or_else(|| PathBuf::from(&self.settings.projects_dir));
        if let Some(dir) = rfd::FileDialog::new().set_title("Open project folder").set_directory(start).pick_folder() {
            self.request(Pending::OpenProject(dir), ctx);
        }
    }

    // ---------------------------------------------------------------------------------------
    // Chrome: top bar, navigation, status bar, console
    // ---------------------------------------------------------------------------------------

    fn set_theme(&mut self, ctx: &egui::Context, mode: ThemeMode) {
        self.settings.theme = mode;
        self.apply_appearance(ctx);
    }

    fn apply_appearance(&mut self, ctx: &egui::Context) {
        let s = &self.settings;
        theme::apply_with_contrast(ctx, s.theme, s.ui_scale, s.high_pane_contrast);
        self.commands.invalidate();
        self.settings.save();
    }

    fn top_bar(&mut self, ctx: &egui::Context) {
        let p = pal();
        egui::TopBottomPanel::top("top_bar")
            .exact_height(48.0)
            .frame(
                egui::Frame::none()
                    .fill(p.chrome)
                    .inner_margin(Margin::symmetric(12.0, 0.0))
                    .stroke(theme::stroke(1.0, p.divider)),
            )
            .show(ctx, |ui| {
                ui.horizontal_centered(|ui| {
                    let w = ui.available_width();
                    let compact = w < TWO_PANE_WIDTH;
                    let tiny = w < 880.0;
                    if compact { ui.spacing_mut().item_spacing.x = 4.0; }
                    if tiny { ui.spacing_mut().button_padding.x = 5.0; }
                    draw_logo(ui, 22.0);
                    if !compact || self.project.is_none() {
                        ui.label(RichText::new("LogicRook Studio").font(theme::semibold(14.0)).color(p.text));
                        ui.add_space(10.0);
                        vsep(ui);
                    }

                    // Project menu
                    let proj_label = match &self.project {
                        Some(pr) => {
                            let max = if w < 740.0 { 7 } else if tiny { 9 } else if w < 1020.0 { 12 } else { 19 };
                            let mut name: String = pr.name.chars().take(max).collect();
                            if name.len() < pr.name.len() { name.push('…'); }
                            format!("{}  {}  {}", icon::FOLDER, name, icon::CARET_DOWN)
                        }
                        None => format!("File  {}", icon::CARET_DOWN),
                    };
                    ui.menu_button(RichText::new(proj_label).font(theme::medium(13.0)), |ui| {
                        ui.set_min_width(240.0);
                        if ui.button(format!("{}  New project…", icon::FILE_PLUS)).clicked() {
                            self.begin_new_project();
                            ui.close_menu();
                        }
                        if ui.button(format!("{}  Open project…", icon::FOLDER_OPEN)).clicked() {
                            ui.close_menu();
                            self.open_project_dialog(ctx);
                        }
                        if ui.button(format!("{}  Example projects…", icon::BOOK_OPEN)).clicked() {
                            self.show_examples = true;
                            ui.close_menu();
                        }
                        if ui.button(format!("{}  Open VCD or FFS capture…", icon::WAVEFORM)).clicked() {
                            ui.close_menu();
                            self.open_waveform();
                        }
                        if !self.settings.recent_projects.is_empty() {
                            ui.menu_button(format!("{}  Recent", icon::CLOCK_COUNTER_CLOCKWISE), |ui| {
                                ui.set_min_width(280.0);
                                for r in self.settings.recent_projects.clone() {
                                    let name = Path::new(&r).file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_else(|| r.clone());
                                    if ui.button(name).on_hover_text(&r).clicked() {
                                        ui.close_menu();
                                        self.open_recent(PathBuf::from(&r), ctx);
                                    }
                                }
                            });
                        }
                        if self.project.is_some() {
                            ui.separator();
                            if ui.button(format!("{}  Save all", icon::FLOPPY_DISK)).clicked() {
                                if self.save_dirty() {
                                    self.toasts.success("All files saved");
                                }
                                ui.close_menu();
                            }
                            if ui.button(format!("{}  Show in file manager", icon::ARROW_SQUARE_OUT)).clicked() {
                                if let Some(d) = self.project_dir() {
                                    workspace::open_folder_in_os(&d);
                                }
                                ui.close_menu();
                            }
                            if ui.button(format!("{}  Export archive…", icon::EXPORT)).clicked() {
                                ui.close_menu();
                                self.export_zip();
                            }
                            if ui.button(format!("{}  Synthesis and bitstreams…", icon::CPU)).clicked() {
                                ui.close_menu();
                                self.open_synthesis();
                            }
                            ui.separator();
                            if ui.button(format!("{}  Close project", icon::X)).clicked() {
                                ui.close_menu();
                                self.request(Pending::CloseProject, ctx);
                            }
                        }
                    }).response.on_hover_text(self.project.as_ref().map_or("File", |p| &p.name));

                    if self.project.is_some() {
                        // Device
                        let fam = self.flow();
                        let device = self.current_device_row().map_or(self.device.as_str(), |d| d.device.as_str());
                        let label = if tiny { format!("{}  {}", icon::CPU, icon::CARET_DOWN) }
                            else { format!("{}  {} · {}  {}", icon::CPU, device, self.package, icon::CARET_DOWN) };
                        let dev_btn = egui::Button::new(
                            RichText::new(label)
                                .font(theme::medium(13.0))
                                .color(p.text),
                        )
                        .fill(Color32::TRANSPARENT)
                        .stroke(theme::stroke(1.0, p.divider))
                        .rounding(6.0)
                        .min_size(Vec2::new(0.0, 28.0));
                        let r = ui.add(dev_btn).on_hover_text(format!("{} target · {} · {} — click to change", theme::family_label(&fam), self.device, self.package));
                        if r.clicked() {
                            self.open_device_picker();
                        }
                        // Clock target
                        ui.add_space(4.0);
                        ui.label(RichText::new(icon::TIMER).size(15.0).color(p.text_muted)).on_hover_text("Target clock frequency");
                        let r = ui.add(
                            egui::DragValue::new(&mut self.freq_mhz)
                                .range(0.1..=1000.0)
                                .speed(0.5)
                                .max_decimals(3)
                                .suffix(" MHz"),
                        );
                        if r.drag_stopped() || r.lost_focus() {
                            self.save_project_cfg();
                        }
                    }

                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if theme::icon_button(ui, icon::QUESTION, "Help and keyboard shortcuts").clicked() {
                            self.show_help = true;
                        }
                        if theme::icon_button(ui, icon::GEAR_SIX, "Settings (Ctrl+,)").clicked() {
                            self.show_settings = true;
                        }
                        // Keep room for the project controls at large UI scales.
                        let room_for_theme = ui.available_width() > if w >= 1350.0 { 620.0 } else { 460.0 };
                        if room_for_theme || self.project.is_none() {
                            let (mode, symbol, tip) = self.settings.theme.switch_action();
                            if theme::icon_button(ui, symbol, tip).clicked() {
                                self.set_theme(ctx, mode);
                            }
                        }
                        let quick = if w >= 1350.0 || self.project.is_none() {
                            theme::button(ui,icon::MAGNIFYING_GLASS,"Quick open    Ctrl+K")
                        } else {
                            theme::icon_button(ui,icon::MAGNIFYING_GLASS,"Quick open commands and files (Ctrl+K)")
                        };
                        if quick.clicked() {self.commands.show();}
                        if self.project.is_none() {return;}
                        if self.page == Page::Editor {
                            let tip = if self.focus_editor { "Restore panels (F11)" } else { "Focus editor (F11)" };
                            let ic = if self.focus_editor { icon::ARROWS_IN_SIMPLE } else { icon::ARROWS_OUT_SIMPLE };
                            if theme::icon_button(ui, ic, tip).clicked() {self.toggle_focus();}
                            if !self.focus_editor {
                                self.pane_controls(ui, ctx.screen_rect().width());
                            }
                        }
                        vsep(ui);
                        if self.building {
                            if theme::danger_button(ui, icon::STOP, "Stop").on_hover_text("Stop the build").clicked() {
                                self.cancel_build();
                            }
                            let stage = widgets::FLOW_STEPS
                                .iter()
                                .find(|(k, _)| *k == self.active_stage)
                                .map(|(_, l)| *l)
                                .unwrap_or("Starting");
                            if w > 1370.0 && ui.available_width() > 330.0 {
                                ui.label(theme::muted(format!("{stage} · {:.0} s", self.build_elapsed)));
                            }
                            theme::spinner(ui, 14.0);
                        } else {
                            let r = theme::primary_button(ui, icon::HAMMER, "Build");
                            if r.on_hover_text("Build and verify (Ctrl+B). Use Ctrl+Shift+B to rebuild all stages.").clicked() {
                                self.start_build(ctx);
                            }
                        }
                        if self.sim_running {
                            let label = if ui.available_width() >= 145.0 { "Stop simulation" } else { "Stop sim" };
                            if theme::button(ui, icon::STOP, label).on_hover_text("Stop simulation").clicked() {
                                self.sim_cancel.store(true, Ordering::Relaxed);
                            }
                        } else {
                            let label = if ui.available_width() >= 104.0 { "Simulate" } else { "" };
                            let r = theme::button(ui, icon::PLAY, label);
                            if r.on_hover_text("Run the testbench and show waveforms (F5)").clicked() {
                                self.start_sim(ctx);
                            }
                        }
                    });
                });
            });
    }

    fn nav(&mut self, ctx: &egui::Context) {
        let p = pal();
        let forced = ctx.screen_rect().width() < 1050.0
            || (self.page == Page::Editor && (self.focus_editor || ctx.screen_rect().width() < 1300.0))
            || ctx.screen_rect().height() < 670.0;
        let collapsed = forced || self.nav_collapsed;
        let width = if collapsed { 52.0 } else { 178.0 };
        let problems = self.editor.diagnostics.len();
        let errors = self.editor.diagnostics.iter().filter(|d| d.is_error).count();
        let verdict = self.last_report.as_ref().map(|r| r.verdict());
        let timing = self.last_report.as_ref().map(|r| r.timing_state.as_str());
        egui::SidePanel::left("nav")
            .exact_width(width)
            .resizable(false)
            .frame(egui::Frame::none().fill(p.rail).inner_margin(Margin::symmetric(8.0, 10.0)).stroke(theme::stroke(1.0, p.divider)))
            .show(ctx, |ui| {
                ui.spacing_mut().item_spacing.y = match ctx.screen_rect().height() {
                    h if h < 540.0 => 1.0,
                    h if h < 740.0 => 2.0,
                    _ => 5.0,
                };
                let groups: [(&str, &[Page]); 5] = [
                    ("", &[Page::Home]),
                    ("Design", &[Page::Editor, Page::Constraints, Page::Ip, Page::System]),
                    ("Verify", &[Page::Simulation, Page::Analyzer]),
                    ("Implement", &[Page::Reports, Page::Timing, Page::Chip]),
                    ("Deploy", &[Page::Program]),
                ];
                for (g, pages) in groups {
                    if !g.is_empty() {
                        ui.add_space(if collapsed { 4.0 } else { 10.0 });
                        if !collapsed {
                            ui.horizontal(|ui| {
                                ui.add_space(8.0);
                                theme::section_label(ui, g);
                            });
                            ui.add_space(2.0);
                        } else {
                            theme::hline(ui);
                            ui.add_space(4.0);
                        }
                    }
                    for &pg in pages {
                        let badge = match pg {
                            Page::Editor if problems > 0 => Some(NavBadge::Problems { problems, errors }),
                            Page::Reports => verdict.map(|v| match v {
                                Verdict::Verified => NavBadge::State(Status::Pass, "Build verified"),
                                Verdict::Unverified => NavBadge::State(Status::Warn, "Build unverified"),
                                Verdict::Failed => NavBadge::State(Status::Fail, "Build failed"),
                            }),
                            Page::Timing => match timing.as_deref() {
                                Some("met") => Some(NavBadge::State(Status::Pass, "Timing met")),
                                Some("hold violation") => Some(NavBadge::State(Status::Fail, "Hold violation")),
                                Some("missed") => Some(NavBadge::State(Status::Fail, "Timing missed")),
                                _ => None,
                            },
                            Page::Simulation => match (self.sim_running, self.sim_result) {
                                (true, _) => Some(NavBadge::State(Status::Running, "Simulation running")),
                                (false, Some(0)) if self.sim_selfcheck == Some(true) => Some(NavBadge::State(Status::Pass, "Simulation passed")),
                                (false, Some(rc)) if rc != 0 && rc != 130 => Some(NavBadge::State(Status::Fail, "Simulation failed")),
                                _ => None,
                            },
                            _ => None,
                        };
                        if nav_item(ui, pg, self.page == pg, collapsed, badge) {
                            self.page = pg;
                        }
                    }
                }
                if forced { return; }
                ui.with_layout(Layout::bottom_up(Align::Min), |ui| {
                    let tip = if self.nav_collapsed { "Expand sidebar" } else { "Collapse sidebar" };
                    if theme::icon_button(ui, icon::SIDEBAR, tip).clicked() {
                        self.nav_collapsed = !self.nav_collapsed;
                    }
                });
            });
    }

    fn status_bar(&mut self, ctx: &egui::Context) {
        let p = pal();
        egui::TopBottomPanel::bottom("status_bar")
            .exact_height(26.0)
            .frame(egui::Frame::none().fill(p.rail).inner_margin(Margin::symmetric(12.0, 0.0)).stroke(theme::stroke(1.0, p.divider)))
            .show(ctx, |ui| {
                ui.horizontal_centered(|ui| {
                    ui.spacing_mut().item_spacing.x = 14.0;
                    let (col, txt) = if self.doctor_rx.is_some() {
                        (p.text_faint, "Checking toolchain…")
                    } else if self.doctor.ok {
                        (p.success, "Toolchain ready")
                    } else {
                        (p.warning, "Toolchain incomplete")
                    };
                    let r = ui
                        .horizontal(|ui| {
                            ui.spacing_mut().item_spacing.x = 6.0;
                            theme::dot(ui, col, 3.5);
                            ui.label(RichText::new(txt).size(12.0).color(p.text_muted));
                        })
                        .response
                        .interact(Sense::click())
                        .on_hover_text("Toolchain details");
                    if r.clicked() {
                        self.settings_tab = SettingsTab::Toolchain;
                        self.show_settings = true;
                    }
                    if let Some(r) = &self.last_report {
                        let (st, label) = report::result_status(r);
                        let r2 = ui
                            .horizontal(|ui| {
                                ui.spacing_mut().item_spacing.x = 5.0;
                                ui.label(RichText::new(st.icon()).size(13.0).color(st.color()));
                                let result = report::result_line(r, label);
                                ui.label(RichText::new(result).size(12.0).color(p.text_muted));
                                if self.report_time > 0 {
                                    ui.label(RichText::new(workspace::relative_time(ui.ctx(), self.report_time)).size(12.0).color(p.text_faint));
                                }
                            })
                            .response
                            .interact(Sense::click())
                            .on_hover_text_at_pointer(if self.report_time > 0 {
                                format!("Open the build report\nCompleted {}", workspace::format_utc_compact(self.report_time))
                            } else {
                                "Open the build report".into()
                            });
                        if r2.clicked() {
                            self.reports_tab = ReportsTab::Summary;
                            self.page = Page::Reports;
                        }
                    }
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        ui.label(RichText::new(format!("v{}", workspace::APP_VERSION)).size(11.5).color(p.text_faint));
                        if self.project.is_some() && self.page != Page::Home {
                            let on = self.console_visible();
                            let r = ui.add(
                                egui::Button::new(RichText::new(format!("{}  Console", icon::TERMINAL_WINDOW)).size(12.0).color(if on { p.text } else { p.text_muted }))
                                    .fill(if on { p.accent_soft } else { Color32::TRANSPARENT })
                                    .stroke(egui::Stroke::NONE),
                            );
                            theme::interaction_outline(ui, &r);
                            if r.on_hover_text("Show or hide the console (Ctrl+J)").clicked() {
                                self.toggle_console();
                            }
                        }
                        if self.page == Page::Editor {
                            if let Some((l, c)) = self.editor.cursor_line_col() {
                                ui.label(RichText::new(format!("Ln {l}, Col {c}")).size(12.0).color(p.text_muted));
                                ui.label(RichText::new(self.editor.active_lang_label()).size(12.0).color(p.text_muted));
                            }
                        }
                    });
                });
            });
    }

    fn console(&mut self, ctx: &egui::Context) {
        let p = pal();
        let problems = self.editor.diagnostics.len();
        let mut jump: Option<(String, usize)> = None;
        let available = ctx.available_rect().height();
        // A separate panel ID preserves the user's dragged height on restore.
        let panel = if self.console_expanded {
            egui::TopBottomPanel::bottom("expanded_console")
                .exact_height((available * 0.75).min(available - 150.0).max(120.0))
        } else {
            egui::TopBottomPanel::bottom("console")
                .resizable(true)
                .default_height((available * 0.26).clamp(150.0, 210.0))
                .height_range(144.0..=(available * 0.55).clamp(144.0, 640.0))
        };
        let resizable = !self.console_expanded;
        let console = panel
            .frame(egui::Frame::none().fill(p.console).stroke(theme::stroke(1.0, p.divider)).inner_margin(Margin { left: 14.0, right: 8.0, top: 5.0, bottom: 4.0 }))
            .show(ctx, |ui| {
                // Keep the user's height even when a tab is empty or waiting for output.
                ui.set_min_height(ui.available_height());
                let header = ui.painter().add(egui::Shape::Noop);
                let row = ui.horizontal(|ui| {
                    let prob_label = if problems > 0 { format!("Problems ({problems})") } else { "Problems".to_string() };
                    let opts = [
                        (ConsoleTab::Output, "Output"),
                        (ConsoleTab::Simulation, "Simulation"),
                        (ConsoleTab::Problems, prob_label.as_str()),
                    ];
                    if ui.available_width() < 470.0 {
                        let label = opts.iter().find(|(tab, _)| *tab == self.console_tab).unwrap().1;
                        egui::ComboBox::from_id_salt("console_tab").selected_text(label).width(112.0).show_ui(ui, |ui| {
                            for (tab, label) in opts {
                                ui.selectable_value(&mut self.console_tab, tab, label);
                            }
                        });
                    } else {
                        theme::tabs_with_fill(ui, &mut self.console_tab, &opts, p.selected);
                    }
                    ui.spacing_mut().button_padding.x = 5.0;
                    ui.spacing_mut().item_spacing.x = 2.0;
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if theme::icon_button(ui, icon::CARET_DOWN, "Hide console (Ctrl+J)").clicked() {
                            self.toggle_console();
                        }
                        let (ic, tip) = if self.console_expanded {
                            (icon::ARROWS_IN_SIMPLE, "Restore console height")
                        } else {
                            (icon::ARROWS_OUT_SIMPLE, "Expand console")
                        };
                        if theme::icon_button(ui, ic, tip).clicked() {
                            self.console_expanded = !self.console_expanded;
                        }
                        if theme::icon_button(ui, icon::TRASH, "Clear").clicked() {
                            match self.console_tab {
                                ConsoleTab::Output => self.out_log.clear(),
                                ConsoleTab::Simulation => self.sim_log.clear(),
                                ConsoleTab::Problems => {
                                    self.editor.diagnostics.clear();
                                    self.lint_summary = None;
                                }
                            }
                        }
                        if theme::icon_button(ui, icon::COPY, "Copy visible results to clipboard").clicked() {
                            let t = match self.console_tab {
                                ConsoleTab::Output => self.out_log.text(),
                                ConsoleTab::Simulation => self.sim_log.text(),
                                ConsoleTab::Problems => self.lint_summary.iter().map(|(_, text)| text.clone())
                                    .chain(self.editor.diagnostics.iter().map(|d| format!("{}:{}:{}: {}", d.file, d.line, d.col, d.message)))
                                    .collect::<Vec<_>>()
                                    .join("\n"),
                            };
                            ui.output_mut(|o| o.copied_text = t);
                            self.toasts.info("Copied to clipboard");
                        }
                        let log = match self.console_tab {
                            ConsoleTab::Output => Some(&mut self.out_log),
                            ConsoleTab::Simulation => Some(&mut self.sim_log),
                            ConsoleTab::Problems => None,
                        };
                        if let Some(log) = log.filter(|log| !log.is_empty()) {
                            log.tail_button(ui);
                            log.filter_button(ui);
                            theme::icon_toggle(ui, &mut self.settings.wrap_console, icon::ARROW_BEND_DOWN_LEFT, "Wrap long lines");
                        }
                    });
                });
                let mut band = row.response.rect.expand2(Vec2::new(16.0, 2.0));
                band.min.y -= 3.0;
                band.max.y += 4.0;
                ui.painter().set(header, egui::Shape::rect_filled(band, 0.0, Pane::Console.header(p)));
                ui.painter().hline(band.x_range(), band.bottom(), Pane::Console.rule(p));
                ui.add_space(4.0);
                match self.console_tab {
                    ConsoleTab::Output => {
                        if self.out_log.is_empty() {
                            ui.add_space(8.0);
                            if self.building {
                                ui.label(theme::muted("Waiting for build output…"));
                            } else if theme::button(ui, icon::HAMMER, "Build project  (Ctrl+B)").clicked() {
                                self.start_build(ctx);
                            }
                        } else {
                            jump = self.out_log.show(ui, "out_log", self.settings.wrap_console);
                        }
                    }
                    ConsoleTab::Simulation => {
                        if self.sim_log.is_empty() {
                            ui.add_space(8.0);
                            if self.sim_running {
                                ui.label(theme::muted("Waiting for simulation output…"));
                            } else if theme::button(ui, icon::PLAY, "Run simulation  (F5)").clicked() {
                                self.start_sim(ctx);
                            }
                        } else {
                            jump = self.sim_log.show(ui, "sim_log", self.settings.wrap_console);
                        }
                    }
                    ConsoleTab::Problems => {
                        ui.horizontal_wrapped(|ui| {
                            if self.lint_running {
                                theme::spinner(ui, 14.0);
                                ui.label(theme::muted("Checking sources…"));
                            } else {
                                if theme::button(ui, icon::SEAL_CHECK, "Lint (F7)").clicked() {
                                    self.start_lint(ctx);
                                }
                                if let Some((passed, summary)) = &self.lint_summary {
                                    let st = if !passed && self.editor.diagnostics.iter().any(|d| d.is_error) {
                                        Status::Fail
                                    } else if !passed || problems > 0 { Status::Warn } else { Status::Pass };
                                    ui.label(RichText::new(st.icon()).color(st.color()));
                                    ui.label(theme::muted(summary));
                                } else {
                                    ui.label(theme::muted("Check project sources for errors and warnings."));
                                }
                            }
                        });
                        if !self.editor.diagnostics.is_empty() {
                            egui::ScrollArea::vertical().id_salt("problems").auto_shrink([false, false]).show(ui, |ui| {
                                for d in &self.editor.diagnostics {
                                    let st = if d.is_error { Status::Fail } else { Status::Warn };
                                    let r = ui
                                        .horizontal(|ui| {
                                            ui.label(RichText::new(st.icon()).color(st.color()));
                                            ui.label(RichText::new(&d.message).color(p.text));
                                            ui.label(theme::faint(format!("{}:{}", d.file, d.line)));
                                        })
                                        .response
                                        .interact(Sense::click());
                                    if r.hovered() {
                                        ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
                                    }
                                    if r.clicked() {
                                        jump = Some((d.file.clone(), d.line));
                                    }
                                }
                            });
                        }
                    }
                }
            });
        if resizable {
            theme::console_grip(&console.response, "console");
        }
        if let Some((f, l)) = jump {
            self.goto_location(&f, l);
        }
    }

    // ---------------------------------------------------------------------------------------
    // Pages
    // ---------------------------------------------------------------------------------------

    fn reset_editor_layout(&mut self, ctx: &egui::Context) {
        for pane in ["explorer", "flow_panel", "console"] {
            theme::reset_pane_size(ctx, pane);
        }
        self.nav_collapsed = false;
        self.focus_editor = false;
        self.compact_build = false;
        self.console_expanded = false;
        self.settings.show_files_panel = true;
        self.settings.show_flow_panel = true;
        self.settings.save();
        self.commands.invalidate();
        self.toasts.success("Editor layout restored");
    }

    // Compact layouts share one side slot. Switching it must never overwrite
    // the independent pane preferences used when the window widens again.
    fn visible_panes(&self, width: f32) -> (bool, bool) {
        if self.focus_editor {
            (false, false)
        } else if width < TWO_PANE_WIDTH {
            (!self.compact_build, self.compact_build)
        } else {
            (self.settings.show_files_panel, self.settings.show_flow_panel)
        }
    }

    /// Shortcuts and Quick open share the same action. In a narrow window
    /// there is always one side pane, so selecting it again is a no-op.
    fn pane_action(&self, pane: EditorPane, width: f32) -> Option<bool> {
        let (files, results) = self.visible_panes(width);
        let visible = self.page == Page::Editor && match pane {
            EditorPane::Files => files,
            EditorPane::Build => results,
        };
        (width >= TWO_PANE_WIDTH || !visible).then_some(!visible)
    }

    fn set_pane(&mut self, pane: EditorPane, visible: bool, width: f32) {
        self.focus_editor = false;
        self.page = Page::Editor;
        if width < TWO_PANE_WIDTH {
            self.compact_build = match pane {
                EditorPane::Build => visible,
                EditorPane::Files => !visible,
            };
        } else {
            let setting = match pane {
                EditorPane::Files => &mut self.settings.show_files_panel,
                EditorPane::Build => &mut self.settings.show_flow_panel,
            };
            if *setting != visible {
                *setting = visible;
                self.settings.save();
            }
        }
    }

    fn pane_controls(&mut self, ui: &mut egui::Ui, width: f32) {
        let (mut files, mut build) = self.visible_panes(width);
        if width < TWO_PANE_WIDTH {
            // Both choices stay in the same place when the panes trade sides.
            if ui.available_width() >= if self.building { 470.0 } else { 355.0 } {
                let mut pane = if build { EditorPane::Build } else { EditorPane::Files };
                // The top bar lays out its controls from right to left.
                if theme::segmented(ui, &mut pane, &[(EditorPane::Build, "Results"), (EditorPane::Files, "Files")]) {
                    self.set_pane(pane, true, width);
                }
            } else {
                let (pane, symbol, tip) = if build {
                    (EditorPane::Files, icon::FOLDER_OPEN, "Show project files and build settings (Ctrl+1)")
                } else {
                    (EditorPane::Build, icon::LIST_CHECKS, "Show build progress and results (Ctrl+2)")
                };
                if theme::icon_button(ui, symbol, tip).clicked() {
                    self.set_pane(pane, true, width);
                }
            }
        } else {
            let labels = ui.available_width() >= if self.building { 570.0 } else { 410.0 };
            let tip = if build { "Hide build results (Ctrl+2)" } else { "Show build progress and results (Ctrl+2)" };
            if theme::toggle_button(ui, &mut build, icon::LIST_CHECKS, if labels { "Results" } else { "" }, tip).changed() {
                self.set_pane(EditorPane::Build, build, width);
            }
            let tip = if files { "Hide project files (Ctrl+1)" } else { "Show project files and build settings (Ctrl+1)" };
            if theme::toggle_button(ui, &mut files, icon::FOLDER_OPEN, if labels { "Files" } else { "" }, tip).changed() {
                self.set_pane(EditorPane::Files, files, width);
            }
        }
    }

    fn editor_side_panels(&mut self, ctx: &egui::Context) {
        let p = pal();
        let (show_files, show_build) = self.visible_panes(ctx.screen_rect().width());
        let extra = (ctx.available_rect().width() - 500.0).max(0.0);
        let frame = theme::panel_frame().stroke(theme::stroke(1.0, p.divider));
        if show_files {
            let files = egui::SidePanel::left("explorer")
                .default_width(250.0)
                .width_range(230.0..=(extra - if show_build { 280.0 } else { 0.0 }).clamp(250.0, 420.0))
                .frame(frame)
                .show(ctx, |ui| self.explorer(ui));
            theme::resize_grip(&files.response, egui::panel::Side::Left, "explorer");
        }

        if show_build {
            let build = egui::SidePanel::right("flow_panel")
                .default_width(300.0)
                .width_range(260.0..=(ctx.available_rect().width() - 480.0).clamp(268.0, 440.0))
                .frame(frame.fill(p.inspector))
                .show(ctx, |ui| self.flow_panel(ui, ctx));
            theme::resize_grip(&build.response, egui::panel::Side::Right, "flow_panel");
        }
    }

    fn pane_header_action(&mut self, ui: &mut egui::Ui, pane: EditorPane) {
        let width = ui.ctx().screen_rect().width();
        let (symbol, tip) = match (pane, width < TWO_PANE_WIDTH) {
            (EditorPane::Files, false) => (icon::CARET_DOUBLE_LEFT, "Hide project files (Ctrl+1)"),
            (EditorPane::Build, false) => (icon::CARET_DOUBLE_RIGHT, "Hide build results (Ctrl+2)"),
            (EditorPane::Files, true) => (icon::ARROWS_LEFT_RIGHT, "Switch to build results (Ctrl+2)"),
            (EditorPane::Build, true) => (icon::ARROWS_LEFT_RIGHT, "Switch to project files (Ctrl+1)"),
        };
        if theme::icon_button(ui, symbol, tip).clicked() {
            self.set_pane(pane, false, width);
        }
    }

    fn explorer(&mut self, ui: &mut egui::Ui) {
        let p = pal();
        let Some(pr) = &self.project else { return };
        let name = pr.name.clone();
        theme::pane_header(ui, Pane::Files, |ui| {
            ui.label(RichText::new(icon::FOLDER_OPEN).size(18.0).color(Pane::Files.ink(p)));
            ui.label(theme::title("Files")).on_hover_text(name);
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                ui.spacing_mut().item_spacing.x = 2.0;
                self.pane_header_action(ui, EditorPane::Files);
                if theme::icon_button(ui, icon::ARROWS_CLOCKWISE, "Refresh").clicked() {
                    self.rescan_files();
                }
                if theme::icon_button(ui, icon::FILE_PLUS, "New file").clicked() {
                    self.new_file_name.clear();
                    self.show_new_file = true;
                }
            });
        });
        egui::Frame::none().inner_margin(Margin::symmetric(10.0, 4.0)).show(ui, |ui| {
            egui::ScrollArea::vertical().id_salt("explorer_panel").show(ui, |ui| self.explorer_body(ui));
        });
    }

    fn explorer_body(&mut self, ui: &mut egui::Ui) {
        let id = ui.make_persistent_id("collapse_build_settings");
        // On short displays there isn't space for both the options and a
        // useful file list. An explicit choice always wins after a resize.
        let collapsed_by_default = ui.available_height() < 400.0;
        let mut collapsed = ui.data(|data| data.get_temp::<bool>(id).unwrap_or(collapsed_by_default));
        if let Some(project) = &mut self.project {
            project.explorer.show(ui, &project.files, &mut self.editor, &mut self.sim_tb, collapsed);
        }

        ui.add_space(6.0);
        let p = pal();
        let caret = if collapsed { icon::CARET_RIGHT } else { icon::CARET_DOWN };
        let label = if collapsed && self.auto_pins { "Build settings · Trial pins" } else { "Build settings" };
        let button = egui::Button::new(RichText::new(format!("{caret}  {label}")).font(theme::medium(13.0)).color(p.text))
            .fill(if p.dark { p.chrome } else { p.surface_alt })
            .stroke(theme::stroke(1.0, p.divider));
        let toggle = ui.add_sized([ui.available_width(), 30.0], button)
            .on_hover_text(if collapsed { "Show build settings" } else { "Hide settings to make room for files" });
        theme::interaction_outline(ui, &toggle);
        if toggle.clicked() {
            collapsed = !collapsed;
            ui.data_mut(|data| data.insert_temp(id, collapsed));
        }
        if collapsed { return; }
        egui::Frame::none()
            .fill(if p.dark { p.chrome } else { p.surface_alt })
            .rounding(6.0)
            .inner_margin(Margin::same(8.0))
            .show(ui, |ui| {
                ui.set_width(ui.available_width());
                self.build_options(ui);
            });
    }

    fn build_options(&mut self, ui: &mut egui::Ui) {
        ui.spacing_mut().button_padding.x = 7.0;
        egui::Grid::new("impl_opts").num_columns(2).spacing(Vec2::new(8.0, 8.0)).show(ui, |ui| {
            ui.label(theme::muted("Top")).on_hover_text("Top-level module or entity");
            let r = ui.add(egui::TextEdit::singleline(&mut self.top_module).hint_text("Automatic").desired_width(140.0));
            if r.lost_focus() {
                self.save_project_cfg();
            }
            ui.end_row();
            let flow = self.flow();
            let supported = core::Objective::MinimumArea.supported_on(&flow) && self.db.bundled_share.is_some();
            let help = "Optimization objectives require ECP5, Xilinx 7-series or Gowin and the native toolchain.";
            ui.label(theme::muted("Objective"))
                .on_hover_text(if supported { self.objective.device_hint(&flow) } else { help });
            let previous = self.objective;
            ui.add_enabled_ui(supported && !self.building, |ui| {
                egui::ComboBox::from_id_salt("build_objective")
                    .width(140.0)
                    .selected_text(self.objective.label())
                    .show_ui(ui, |ui| {
                        for mode in core::Objective::ALL.into_iter().filter(|m| m.supported_on(&flow)) {
                            ui.selectable_value(&mut self.objective, mode, mode.label())
                                .on_hover_text(mode.device_hint(&flow));
                        }
                    })
                    .response
                    .on_hover_text(self.objective.device_hint(&flow))
                    .on_disabled_hover_text(if supported { "Build in progress" } else { help });
            });
            if previous != self.objective && !self.save_project_cfg() {
                self.objective = previous;
            }
            ui.end_row();
            ui.label(theme::muted("Effort"))
                .on_hover_text("Higher effort tries more placements with Automatic seeds. A larger search can reuse compatible routes from a verified build.");
            let mut e = self.effort;
            if theme::segmented(ui, &mut e, &[(Effort::Fast, "Fast"), (Effort::Default, "Normal"), (Effort::High, "High")]) {
                self.effort = e;
                self.settings.effort = e.key().into();
                self.settings.save();
            }
            ui.end_row();
            ui.label(theme::muted("Seeds"));
            let count = engine::seed_count(&self.flow(), self.effort.key(), 0);
            let automatic = format!("Automatic ({count})");
            egui::ComboBox::from_id_salt("seeds")
                .width(130.0)
                .selected_text(if self.seeds == 0 { automatic.clone() } else { self.seeds.to_string() })
                .show_ui(ui, |ui| {
                    ui.selectable_value(&mut self.seeds, 0, automatic);
                    for n in [1u32, 2, 4, 8, 16] {
                        ui.selectable_value(&mut self.seeds, n, n.to_string());
                    }
                })
                .response
                .on_hover_text("Each seed tries another placement per mapping. The fastest route for each mapping is compared against the clock target. Automatic follows the effort setting.");
            ui.end_row();
        });
        ui.add_space(6.0);
        ui.checkbox(&mut self.run_check, "Post-route simulation check")
            .on_hover_text("Simulate the routed netlist against your RTL and compare outputs.");
        let mut formal = self.run_check && self.run_formal;
        if ui.add_enabled(self.run_check, egui::Checkbox::new(&mut formal, "Formal equivalence check"))
            .on_disabled_hover_text("Enable the post-route check to run formal verification.")
            .on_hover_text("Prove the routed netlist equivalent to the synthesized netlist.").changed() {
            self.run_formal = formal;
        }
        if matches!(self.flow().as_str(), "cyclonev" | "gatemate") {
            ui.label(theme::small("Assign every pin explicitly in Constraints."));
        } else {
            ui.checkbox(&mut self.auto_pins, "Auto-assign pins (trial build)")
                .on_hover_text("Place unconstrained ports on free pins. Use only to evaluate timing and size; the bitstream will not match your board.");
        }
        if theme::ghost_button(ui, icon::CPU, "Synthesis and bitstreams…")
            .on_hover_text("Map a design to a netlist or run a separate vendor implementation.").clicked() {
            self.open_synthesis();
        }
    }

    fn flow_panel(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        let p = pal();
        theme::pane_header(ui, Pane::Results, |ui| {
            ui.label(RichText::new(icon::LIST_CHECKS).size(18.0).color(Pane::Results.ink(p)));
            ui.label(theme::title("Results")).on_hover_text("Build progress and verification results");
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                self.pane_header_action(ui, EditorPane::Build);
                if self.building {
                    ui.label(theme::muted(widgets::fmt_duration(self.build_elapsed as f64)));
                } else if let Some(r) = &self.last_report {
                    let (st, t) = report::result_status(r);
                    theme::status_chip(ui, st, t);
                } else if self.failed_stage.is_some() {
                    theme::status_chip(ui, Status::Fail, "Failed");
                }
            });
        });
        egui::Frame::none().inner_margin(Margin::symmetric(12.0, 8.0)).show(ui, |ui| {
            self.flow_body(ui, ctx);
        });
    }

    fn flow_body(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        let p = pal();
        let compact = ui.available_height() < 690.0;
        egui::ScrollArea::vertical().id_salt("flow_scroll").auto_shrink([false, false]).show(ui, |ui| {
            if compact { ui.spacing_mut().item_spacing.y = 3.0; }
            if self.auto_pins && !self.building {
                egui::Frame::none().fill(p.warning_soft).rounding(6.0).inner_margin(Margin::symmetric(10.0, 8.0)).show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    ui.horizontal_wrapped(|ui| {
                        ui.label(RichText::new(icon::WARNING).color(p.warning));
                        ui.label(RichText::new("Pins are auto-assigned. Add a constraints file before programming a board.").size(12.0).color(p.text));
                    });
                });
                ui.add_space(8.0);
            }
            let mut steps = widgets::flow_steps(self.building, &self.active_stage, self.failed_stage.as_deref(), self.last_report.as_ref());
            if self.building {
                self.live_build.apply(&mut steps, &self.active_stage);
            } else if self.last_report.is_none() && self.failed_stage.is_none() {
                widgets::LiveBuild::new(self.run_check, self.run_formal).apply(&mut steps, "");
            }
            if let Some(action) = widgets::draw_flow_steps(ui, &steps) {
                use widgets::StepAction;
                match action {
                    StepAction::Timing => self.show_timing_summary(),
                    StepAction::Chip if self.last_report.as_ref().is_some_and(|r| r.out_dir.join("post_pnr.json").is_file()) => self.page = Page::Chip,
                    StepAction::Program => self.page = Page::Program,
                    StepAction::Verification => {
                        self.reports_tab = ReportsTab::Summary;
                        self.page = Page::Reports;
                    }
                    _ => {
                        self.reveal_console();
                        self.console_tab = ConsoleTab::Output;
                    }
                }
            }

            if self.building { return; }
            ui.add_space(if compact { 5.0 } else { 14.0 });
            theme::hline(ui);
            ui.add_space(if compact { 5.0 } else { 12.0 });
            if self.failed_stage.is_some() {
                ui.label(theme::muted("Check the build output for errors before trying again."));
                if theme::button(ui, icon::TERMINAL_WINDOW, "Show build output").clicked() {
                    self.console_tab = ConsoleTab::Output;
                    self.reveal_console();
                }
                if theme::ghost_button(ui, icon::ARROWS_CLOCKWISE, "Retry build").clicked() {
                    self.start_build(ctx);
                }
                return;
            }
            let Some(r) = self.last_report.as_ref() else {
                theme::section_label(ui, "Before building");
                ui.add_space(4.0);
                if theme::ghost_button(ui, icon::SEAL_CHECK, "Check sources    F7").clicked() {
                    self.start_lint(ctx);
                }
                if theme::ghost_button(ui, icon::PUSH_PIN, "Review pin assignments").clicked() {
                    self.constraints_tab = ConstraintsTab::PinPlanner;
                    self.page = Page::Constraints;
                }
                if theme::ghost_button(ui, icon::WAVEFORM, "Simulate    F5").clicked() {
                    self.start_sim(ctx);
                }
                return;
            };
            let metrics = egui::Frame::none()
                .fill(if p.dark { p.chrome } else { p.surface_alt })
                .inner_margin(Margin::symmetric(10.0, 8.0))
                .rounding(6.0);
            metrics.show(ui, |ui| {
                ui.set_width(ui.available_width());
                report::frequency_metric(ui, r);
                ui.add_space(if compact { 4.0 } else { 12.0 });
                if let Some(search) = &r.optimization {
                    ui.add(egui::Label::new(theme::muted(search.summary())).wrap());
                    ui.add_space(5.0);
                }
                widgets::draw_utilization(ui, &r.utilization, 4);
            });
            if matches!(r.timing_state.as_str(), "missed" | "hold violation") && theme::button(ui, icon::TIMER, "Inspect timing").clicked() {
                self.show_timing_summary();
                return;
            }
            if !r.notes.is_empty() {
                ui.add_space(6.0);
                for n in &r.notes {
                    ui.horizontal_wrapped(|ui| {
                        ui.label(RichText::new(icon::INFO).color(p.warning));
                        ui.label(RichText::new(n).size(12.0).color(p.text_muted));
                    });
                }
            }
            ui.add_space(if compact { 4.0 } else { 12.0 });
            ui.horizontal_wrapped(|ui| {
                if theme::button(ui, icon::LIGHTNING, "Program").clicked() {
                    self.page = Page::Program;
                }
                if theme::button(ui, icon::DOWNLOAD_SIMPLE, "Save bitstream").clicked() {
                    self.save_bitstream();
                }
            });
            if theme::ghost_button(ui, icon::CHART_BAR, "View full report").clicked() {
                self.reports_tab = ReportsTab::Summary;
                self.page = Page::Reports;
            }
        });
    }

    fn page_editor(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        if self.project.is_none() {
            self.no_project(ui, ctx);
            return;
        }
        egui::Frame::none().fill(pal().bg).inner_margin(Margin::same(0.0)).show(ui, |ui| {
            self.editor.ui_with_shortcuts(ui, !self.dialog_open());
        });
    }

    fn no_project(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        if theme::empty_state(ui, icon::FOLDER_OPEN, "No project open", "Create a project or open an existing folder to get started.", Some((icon::FILE_PLUS, "New project"))) {
            self.begin_new_project();
        }
        ui.vertical_centered(|ui| {
            ui.add_space(6.0);
            if theme::ghost_button(ui, icon::FOLDER_OPEN, "Open project…").clicked() {
                self.open_project_dialog(ctx);
            }
        });
    }

    fn page_header(ui: &mut egui::Ui, title: &str, subtitle: &str) {
        ui.label(theme::page_title(title));
        if !subtitle.is_empty() {
            ui.label(theme::muted(subtitle));
        }
        ui.add_space(14.0);
    }

    fn page_constraints(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        let p = pal();
        egui::Frame::none().fill(p.panel).inner_margin(Margin { left: 16.0, right: 16.0, top: 6.0, bottom: 0.0 }).show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.horizontal(|ui| {
                theme::tabs(ui, &mut self.constraints_tab, &[(ConstraintsTab::PinPlanner, "Pin planner"), (ConstraintsTab::Converter, "Format converter")]);
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if theme::icon_button(ui, icon::QUESTION, "Open Constraints chapter in handbook").clicked() {
                        self.open_handbook_topic(ctx, "design");
                    }
                });
            });
        });
        theme::hline(ui);
        match self.constraints_tab {
            ConstraintsTab::PinPlanner => {
                let proj_dir = self.project_dir();
                let (flow, dev, pkg) = (self.flow(), self.current_device_row().map(|d| d.device.clone()).unwrap_or_else(|| self.device.clone()), self.package.clone());
                let mut probe = None;
                egui::Frame::none().inner_margin(Margin::same(12.0)).show(ui, |ui| {
                    probe = self.pin_planner.ui(ui, &mut self.editor, proj_dir.as_deref(), &flow, &dev, &pkg);
                });
                self.sync_saved_files();
                if let Some(a) = probe {
                    self.handle_cross_probe(a);
                }
            }
            ConstraintsTab::Converter => self.converter(ui),
        }
    }

    fn converter(&mut self, ui: &mut egui::Ui) {
        let p = pal();
        theme::page_frame().show(ui, |ui| {
            Self::page_header(ui, "Constraint format converter", "Translate pin and clock constraints between iCE40 (PCF), ECP5/MachXO (LPF), Nexus (PDC), Xilinx 7-series (XDC), Gowin (CST), GateMate (CCF), Cyclone V (QSF) and SDC input.");
            ui.horizontal(|ui| {
                ui.label(theme::muted("From"));
                for f in ["pcf", "lpf", "pdc", "sdc", "xdc", "cst", "ccf", "qsf"] {
                    if ui.selectable_label(self.conv_from == f, f.to_uppercase()).clicked() {
                        self.conv_from = f;
                    }
                }
                ui.add_space(12.0);
                ui.label(RichText::new(icon::ARROW_RIGHT).color(p.text_faint));
                ui.add_space(12.0);
                ui.label(theme::muted("To"));
                for f in ["pcf", "lpf", "pdc", "xdc", "cst", "ccf", "qsf"] {
                    if ui.selectable_label(self.conv_to == f, f.to_uppercase()).clicked() {
                        self.conv_to = f;
                    }
                }
                ui.add_space(16.0);
                if theme::primary_button(ui, icon::ARROWS_LEFT_RIGHT, "Convert").clicked() {
                    let (_rc, out, log) = core::translate_constraints(&self.root, self.wsl_distro.as_deref(), self.conv_from, self.conv_to, &self.conv_in, &self.device);
                    self.conv_out = out;
                    self.conv_msg = log;
                }
                if let Some(dir) = self.project_dir() {
                    if let Some(c) = workspace::find_constraints_file(&dir) {
                        if theme::button(ui, icon::DOWNLOAD_SIMPLE, &format!("Load {c}")).clicked() {
                            self.conv_in = fs::read_to_string(dir.join(&c)).unwrap_or_default();
                            self.conv_from = match c.rsplit('.').next().unwrap_or("") {
                                "lpf" => "lpf",
                                "pdc" => "pdc",
                                "xdc" => "xdc",
                    "qsf" => "qsf",
            "ccf" => "ccf",
            "cst" => "cst",
                                _ => "pcf",
                            };
                        }
                    }
                }
            });
            ui.add_space(12.0);
            let h = (ui.available_height() - 96.0).max(200.0);
            ui.columns(2, |cols| {
                theme::section_label(&mut cols[0], "Input");
                theme::code_frame().show(&mut cols[0], |ui| {
                    egui::ScrollArea::vertical().id_salt("conv_in").min_scrolled_height(h).max_height(h).show(ui, |ui| {
                        ui.add(egui::TextEdit::multiline(&mut self.conv_in).code_editor().frame(false).desired_width(f32::INFINITY).desired_rows(24).hint_text("Paste constraints here"));
                    });
                });
                cols[1].horizontal(|ui| {
                    theme::section_label(ui, "Output");
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if !self.conv_out.is_empty() && theme::icon_button(ui, icon::COPY, "Copy").clicked() {
                            ui.output_mut(|o| o.copied_text = self.conv_out.clone());
                            self.toasts.info("Copied to clipboard");
                        }
                    });
                });
                theme::code_frame().show(&mut cols[1], |ui| {
                    egui::ScrollArea::vertical().id_salt("conv_out").min_scrolled_height(h).max_height(h).show(ui, |ui| {
                        let mut s = self.conv_out.clone();
                        ui.add(egui::TextEdit::multiline(&mut s).code_editor().frame(false).interactive(true).desired_width(f32::INFINITY).desired_rows(24));
                    });
                });
            });
            if !self.conv_msg.trim().is_empty() {
                ui.add_space(8.0);
                ui.label(theme::muted(self.conv_msg.trim()));
            }
        });
    }

    fn page_ip(&mut self, ui: &mut egui::Ui) {
        let (top_ports, constraints_file) = self.active_wizard_project_info();
        let ctx = WizardContext {
            flow: self.flow(),
            device: self.current_device_row().map_or_else(|| self.device.clone(), |row| row.device.clone()),
            package: self.package.clone(),
            project_dir: self.project_dir(),
            constraints_file,
            top_ports,
            fs_rev: self.fs_rev,
        };
        self.wizards.set_context(ctx);
        let mut out = Vec::new();
        egui::Frame::none().inner_margin(Margin::same(0.0)).show(ui, |ui| {
            out = self.wizards.ui(ui);
        });
        if !out.is_empty() {
            self.apply_generated(out, false);
        }
    }

    fn post_route_available(&self) -> bool {
        self.last_report.as_ref().is_some_and(|r| r.build_ok && (self.db.bundled_share.is_none() || r.out_dir.join("post_pnr.v").is_file()))
    }

    fn open_waveform(&mut self) {
        if let Some(path) = rfd::FileDialog::new().add_filter("VCD waveform or LogicRook capture", &["vcd","ffs"]).pick_file() {
            self.page = Page::Simulation;
            self.waveform.load_file(&path);
        }
    }

    fn page_simulation(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        let p = pal();
        if self.project.is_none() {
            egui::Frame::none().fill(p.panel).inner_margin(Margin::symmetric(12.0, 6.0)).show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.horizontal(|ui| {
                    if theme::button(ui, icon::HOUSE, "Projects").clicked() {
                        self.waveform = WaveformViewer::default();
                        self.page = Page::Home;
                    }
                    vsep(ui);
                    ui.label(theme::title("Waveform"));
                    if let Some(path) = self.waveform.data.as_ref().and_then(|d| d.path.as_ref()) {
                        ui.add(egui::Label::new(theme::muted(path.display().to_string())).truncate());
                    }
                });
            });
            if self.page == Page::Simulation {
                self.waveform.ui(ui);
            }
            return;
        }
        let has_build = self.post_route_available();
        egui::Frame::none().fill(p.panel).inner_margin(Margin::symmetric(14.0, 8.0)).show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.horizontal_wrapped(|ui| {
                let compact = ui.available_width() < 700.0;
                let vfpga_label = if compact { "Virtual FPGA" } else { "Open in Virtual FPGA" };
                if theme::button(ui, icon::WAVEFORM, vfpga_label)
                    .on_hover_text("Open the active project in Virtual FPGA with auto-matched ports")
                    .clicked()
                {
                    self.open_project_in_virtual_fpga();
                }
                let mut m = self.sim_mode;
                ui.add_enabled_ui(!self.sim_running, |ui| {
                    theme::segmented(ui, &mut m, &[(SimMode::Rtl, "RTL"), (SimMode::PostPnr, "Post-route"), (SimMode::Vhdl, "VHDL")]);
                });
                if m != self.sim_mode && m == SimMode::PostPnr && !has_build {
                    self.toasts.info("Build the design first to simulate the post-route netlist.");
                } else {
                    if (m == SimMode::Vhdl) != (self.sim_mode == SimMode::Vhdl) {
                        self.sim_tb = None;
                    }
                    self.sim_mode = m;
                }
                ui.add_space(8.0);
                if !compact { ui.label(theme::muted("Testbench")); }
                let tbs = self.testbenches();
                let sel_label = self
                    .sim_tb
                    .as_ref()
                    .and_then(|p| p.file_name())
                    .map(|s| s.to_string_lossy().to_string())
                    .unwrap_or_else(|| "Automatic".into());
                egui::ComboBox::from_id_salt("sim_tb")
                    .width(if compact { 130.0 } else { 180.0 })
                    .truncate()
                    .selected_text(&sel_label)
                    .show_ui(ui, |ui| {
                        if ui.selectable_label(self.sim_tb.is_none(), "Automatic").on_hover_text("Use the project's testbench, or generate stimulus if there is none").clicked() {
                            self.select_sim_tb(None);
                        }
                        for t in &tbs {
                            let n = t.file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
                            if ui.selectable_label(self.sim_tb.as_ref() == Some(t), n).clicked() {
                                self.select_sim_tb(Some(t.clone()));
                            }
                        }
                        ui.separator();
                        if ui.button("Browse…").clicked() {
                            if let Some(f) = rfd::FileDialog::new().add_filter("HDL testbench", &["v", "sv", "vhd", "vhdl"]).pick_file() {
                                self.select_sim_tb(Some(f));
                            }
                        }
                    }).response.on_hover_text(format!("Testbench · {sel_label}"));
                if self.sim_mode == SimMode::Vhdl {
                    ui.label(theme::muted("Run for"));
                    egui::ComboBox::from_id_salt("sim_stop").width(90.0).selected_text(&self.sim_stop).show_ui(ui, |ui| {
                        for s in ["10us", "100us", "1ms", "10ms"] {
                            ui.selectable_value(&mut self.sim_stop, s.to_string(), s);
                        }
                    });
                }
                match (self.sim_running, self.sim_result) {
                    (true, _) => {
                        theme::status_chip(ui, Status::Running, "Running");
                    }
                    (false, Some(0)) => {
                        if self.sim_selfcheck == Some(true) {
                            theme::status_chip(ui, Status::Pass, "Testbench finished");
                        } else {
                            theme::status_chip(ui, Status::Warn, if compact { "Stimulus only" } else { "Stimulus only — no checks" })
                                .on_hover_text("No self-checking testbench was found, so the run only shows waveforms. Add a testbench that reports PASS/FAIL to check results.");
                        }
                    }
                    (false, Some(130)) => {
                        theme::status_chip(ui, Status::Skipped, "Stopped");
                    }
                    (false, Some(_)) => {
                        theme::status_chip(ui, Status::Fail, "Failed");
                    }
                    _ => {}
                }
                if let Some(label) = self.waveform.trace_label() {
                    ui.add(egui::Label::new(theme::muted(&label)).truncate()).on_hover_text(label);
                }
            });
        });
        theme::hline(ui);
        if self.waveform.data.is_none() && !self.waveform.is_loading() && self.waveform.status.is_empty() {
            let (ic, title, body) = match (self.sim_running, self.sim_result) {
                (true, _) => (icon::WAVEFORM, "Simulating…", "Follow the run in the simulation log."),
                (_, Some(0)) => (icon::WAVEFORM, "No waveform recorded", "Check the simulation log or open an existing VCD file."),
                (_, Some(130)) => (icon::STOP, "Simulation stopped", "Run the simulation again or open a VCD file."),
                (_, Some(_)) => (icon::WARNING, "Simulation failed", "Check the simulation log for details, then retry."),
                _ => (icon::WAVEFORM, "No waveforms yet", "Run the selected testbench or drop a VCD file here."),
            };
            let show_log = self.sim_result.is_some() || self.sim_running;
            let action = if show_log {
                (icon::TERMINAL_WINDOW, "Show simulation log")
            } else {
                (icon::PLAY, "Run simulation  (F5)")
            };
            if theme::empty_state(ui, ic, title, body, Some(action)) {
                if show_log {
                    self.console_tab = ConsoleTab::Simulation;
                    self.reveal_console();
                } else {
                    self.start_sim(ctx);
                }
            }
            if !self.sim_running {
                ui.vertical_centered(|ui| {
                    if theme::button(ui, icon::FOLDER_OPEN, "Open VCD or FFS capture…").clicked() {
                        self.open_waveform();
                    }
                });
            }
        } else {
            self.waveform.ui(ui);
        }
    }

    fn page_reports(&mut self, ui: &mut egui::Ui) {
        let p = pal();
        egui::Frame::none().fill(p.panel).inner_margin(Margin { left: 16.0, right: 16.0, top: 6.0, bottom: 0.0 }).show(ui, |ui| {
            ui.set_width(ui.available_width());
            theme::tabs(ui, &mut self.reports_tab, &[(ReportsTab::Summary, "Summary"), (ReportsTab::History, "History")]);
        });
        theme::hline(ui);
        match self.reports_tab {
            ReportsTab::Summary => self.report_summary(ui),
            ReportsTab::History => self.report_history(ui),
        }
    }

    /// Keep report, timing and placement pages actionable while data is unavailable.
    fn build_notice(&mut self, ui: &mut egui::Ui) -> bool {
        let stage = if self.building { Some(&self.active_stage) } else { self.failed_stage.as_ref() };
        let Some(stage) = stage else { return false };
        let name = widgets::FLOW_STEPS.iter().find(|(k, _)| k == stage).map_or("Build", |(_, name)| *name);
        let (ic, title, detail) = if self.building {
            (icon::HAMMER, format!("{name} in progress"), format!("Building {} · {:.0} s elapsed", self.project_name(), self.build_elapsed))
        } else {
            let message = self.out_log.messages().find(|(_, k)| *k == LineKind::Error)
                .map(|(text,_)| text.trim()).unwrap_or("Review the build output, then try again.");
            (icon::WARNING, format!("{name} failed"), message.chars().take(160).collect())
        };
        if theme::empty_state(ui, ic, &title, &detail, Some((icon::TERMINAL_WINDOW, "Show build output"))) {
            self.console_tab = ConsoleTab::Output;
            self.reveal_console();
        }
        if !self.building {
            ui.vertical_centered(|ui| {
                if theme::ghost_button(ui, icon::ARROWS_CLOCKWISE, "Retry build").clicked() {
                    self.start_build(ui.ctx());
                }
            });
        }
        true
    }

    fn report_summary(&mut self, ui: &mut egui::Ui) {
        if self.build_notice(ui) { return; }
        let Some(r) = self.last_report.as_ref() else {
            if theme::empty_state(ui, icon::CHART_BAR, "No build yet", "Build the design to see timing, utilization and verification results.", self.project.as_ref().map(|_| (icon::HAMMER, "Build"))) {
                let ctx = ui.ctx().clone();
                self.start_build(&ctx);
            }
            return;
        };
        use report::Action;
        match report::summary(ui, self, r) {
            Some(Action::ExportHtml) => self.export_report(true),
            Some(Action::ExportMarkdown) => self.export_report(false),
            Some(Action::ExportArchive) => self.export_zip(),
            Some(Action::SaveBitstream) => self.save_bitstream(),
            Some(Action::Timing) => self.show_timing_summary(),
            Some(Action::Search(effort)) => self.build_at_effort(ui.ctx(), false, effort, None),
            Some(Action::Copied) => self.toasts.info("Copied to clipboard"),
            None => {}
        }
    }

    fn report_history(&mut self, ui: &mut egui::Ui) {
        let p = pal();
        if self.settings.build_history.is_empty() {
            theme::empty_state(ui, icon::CLOCK_COUNTER_CLOCKWISE, "No builds recorded", "Each build is recorded here so you can compare results over time.", None);
            return;
        }
        theme::page_frame().show(ui, |ui| {
            ui.horizontal(|ui| {
                ui.label(theme::page_title("Build history"));
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if theme::button(ui, icon::TRASH, "Clear history").clicked() {
                        self.settings.build_history.clear();
                        self.settings.save();
                    }
                });
            });
            ui.add_space(12.0);
            let history = self.settings.build_history.clone();
            theme::card().show(ui, |ui| {
                ui.set_width(ui.available_width());
                let width = ui.available_width();
                let cols = [(width * 0.14).min(150.0), (width * 0.17).min(165.0),
                    (width * 0.17).min(170.0), (width * 0.14).min(130.0),
                    (width * 0.11).min(115.0), (width * 0.09).min(90.0), 92.0];
                ui.horizontal(|ui| {
                    for (h, w) in ["When", "Project", "Device", "MHz", "LUTs", "Time", "Result"].iter().zip(cols) {
                        cell(ui, w, 20.0, RichText::new(*h).font(theme::medium(12.0)).color(p.text_muted));
                    }
                });
                theme::hline(ui);
                let row_h = 28.0;
                egui::ScrollArea::vertical().auto_shrink([false, false]).show_rows(ui, row_h, history.len(), |ui, range| {
                    for i in range {
                        let e = &history[i];
                        let prev = history[i+1..].iter().find(|x| e.build_ok && x.build_ok && x.project == e.project
                            && x.device == e.device && x.package == e.package);
                        ui.horizontal(|ui| {
                            ui.set_height(row_h);
                            let when = if e.unix_secs > 0 { workspace::relative_time(ui.ctx(), e.unix_secs) } else { e.timestamp.clone() };
                            cell(ui, cols[0], row_h, theme::muted(when));
                            cell(ui, cols[1], row_h, theme::strong(&e.project));
                            cell(ui, cols[2], row_h, theme::muted(&e.device));
                            let df = prev.map(|x| e.fmax - x.fmax).unwrap_or(0.0);
                            let ftxt = if e.fmax <= 0.0 { "—".into() } else if prev.is_some() && df.abs() >= 0.005 { format!("{:.2} ({:+.2})", e.fmax, df) } else { format!("{:.2}", e.fmax) };
                            let fcol = if prev.is_some() && df >= 0.05 { p.success } else if prev.is_some() && df <= -0.05 { p.danger } else { p.text };
                            cell(ui, cols[3], row_h, RichText::new(ftxt).color(fcol));
                            let dl = prev.map(|x| e.luts as i64 - x.luts as i64).unwrap_or(0);
                            let ltxt = if dl != 0 { format!("{} ({:+})", e.luts, dl) } else { e.luts.to_string() };
                            cell(ui, cols[4], row_h, theme::muted(ltxt));
                            cell(ui, cols[5], row_h, theme::muted(widgets::fmt_duration(e.elapsed_s as f64)));
                            let ok = e.build_ok && !matches!(e.timing_state.as_str(), "missed" | "hold violation") && e.check_state != "fail" && e.formal_state != "fail";
                            let full = ok && matches!(e.timing_state.as_str(), "met" | "no clock") && e.check_state == "pass" && e.formal_state == "pass";
                            let st = if !ok { Status::Fail } else if full { Status::Pass } else { Status::Warn };
                            let label = if full { "Verified" } else if ok { "Unverified" } else { "Failed" };
                            ui.label(RichText::new(format!("{} {label}", st.icon())).color(st.color()));
                        });
                    }
                });
            });
        });
    }

    fn show_timing_summary(&mut self) {
        self.analysis.focus_timing_summary();
        self.page = Page::Timing;
    }

    fn page_timing(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        if self.build_notice(ui) { return; }
        if self.last_report.is_none() {
            egui::Frame::none().fill(pal().panel).inner_margin(Margin::symmetric(10.0, 5.0)).show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.horizontal(|ui| {
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if theme::icon_button(ui, icon::QUESTION, "Open Timing chapter in handbook").clicked() {
                            self.open_handbook_topic(ctx, "analysis");
                        }
                    });
                });
            });
            theme::hline(ui);
            if theme::empty_state(ui, icon::TIMER, "No timing data", "Build the design to analyse clock frequencies and critical paths.", self.project.as_ref().map(|_| (icon::HAMMER, "Build"))) {
                self.start_build(ctx);
            }
            return;
        }
        let mut trigger = false;
        let mut probe = None;
        egui::Frame::none().inner_margin(Margin::same(0.0)).show(ui, |ui| {
            probe = self.analysis.ui(ui, self.last_report.as_ref(), &mut trigger);
        });
        if self.analysis.take_help_request() {
            self.open_handbook_topic(ctx, "analysis");
        }
        if let Some(a) = probe {
            self.handle_cross_probe(a);
        }
        if trigger {
            self.start_build(ctx);
        }
    }

    fn page_chip(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        if self.build_notice(ui) { return; }
        self.ensure_chip_loaded();
        if self.last_report.is_none() && self.chip_planner.cells.is_empty() {
            if theme::empty_state(ui, icon::GRID_FOUR, "Nothing placed yet", "Build the design to see where its logic sits on the chip.", self.project.as_ref().map(|_| (icon::HAMMER, "Build"))) {
                self.start_build(ctx);
            }
            return;
        }
        let mut trigger = false;
        let mut probe = None;
        egui::Frame::none().inner_margin(Margin::same(0.0)).show(ui, |ui| {
            probe = self.chip_planner.ui(ui, &mut trigger);
        });
        if let Some(a) = probe {
            self.handle_cross_probe(a);
        }
        if trigger {
            self.start_build(ctx);
        }
    }

    fn page_program(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        let p = pal();
        let flow = self.flow();
        let rep = self.last_report.clone();
        let bit = rep.as_ref().and_then(workspace::find_primary_bitstream);
        let target_changed = rep.as_ref().is_some_and(|r| {
            let device = self.current_device_row().map_or(self.device.as_str(), |d| d.device.as_str());
            !(r.device.eq_ignore_ascii_case(device) || r.device.eq_ignore_ascii_case(&self.device))
                || (!r.package.is_empty() && !r.package.eq_ignore_ascii_case(&self.package))
        });
        egui::ScrollArea::vertical().auto_shrink([false, false]).show(ui, |ui| {
            theme::page_frame().show(ui, |ui| {
                ui.set_max_width(ui.available_width().min(980.0));
                ui.horizontal(|ui| {
                    ui.label(theme::page_title("Program device"));
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if theme::icon_button(ui, icon::QUESTION, "Open Program chapter in handbook").clicked() {
                            self.open_handbook_topic(ctx, "delivery");
                        }
                    });
                });
                ui.label(theme::muted("Load the bitstream into the FPGA over USB."));
                ui.add_space(14.0);

                let result = rep.as_ref().filter(|_| bit.is_some());
                let chip = |ui: &mut egui::Ui| if let Some(r) = result {
                    let (status, label) = report::result_status(r);
                    theme::status_chip(ui, status, label);
                };
                theme::card_with_header(ui, "Bitstream", chip, |ui| match (&rep, &bit) {
                    (Some(r), Some(b)) => {
                        let fname = b.file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
                        let size = fs::metadata(b).map(|m| m.len()).unwrap_or(0);
                        egui::Grid::new("bit_info").num_columns(2).spacing(Vec2::new(18.0, 6.0)).show(ui, |ui| {
                            theme::kv_row(ui, "Design", self.build_name());
                            theme::kv_row(ui, "File", theme::mono(fname));
                            theme::kv_row(ui, "Size", theme::muted(theme::human_bytes(size)));
                            theme::kv_row(ui, "Built for", theme::muted(format!("{} · {}", r.device, if r.package.is_empty() { self.package.as_str() } else { r.package.as_str() })));
                            if !r.sha256.is_empty() {
                                theme::kv_row(ui, "SHA-256", theme::faint(r.sha256.clone()));
                            }
                        });
                        let reasons = r.verdict_reasons();
                        if !reasons.is_empty() {
                            ui.add_space(8.0);
                            ui.horizontal_wrapped(|ui| {
                                ui.label(RichText::new(icon::WARNING).color(p.warning));
                                ui.label(RichText::new(format!("Build result: {}.", reasons.join(", "))).color(p.warning));
                            });
                        }
                        if target_changed {
                            ui.add_space(8.0);
                            ui.horizontal_wrapped(|ui| {
                                ui.label(RichText::new(icon::WARNING).color(p.warning));
                                ui.label(RichText::new(format!("The target changed to {} · {}. Rebuild before programming.", self.device, self.package)).color(p.warning));
                            });
                        }
                        if self.built_with_auto_pins {
                            ui.add_space(6.0);
                            ui.horizontal_wrapped(|ui| {
                                ui.label(RichText::new(icon::WARNING).color(p.warning));
                                ui.label(RichText::new("Pins were auto-assigned. Programming a board with this bitstream may drive the wrong pins.").color(p.warning));
                            });
                        }
                    }
                    _ => {
                        ui.horizontal(|ui| {
                            ui.label(theme::muted(if self.building { "Building bitstream…" } else { "No bitstream yet." }));
                            if !self.building && self.project.is_some() && theme::button(ui, icon::HAMMER, "Build").clicked() {
                                self.start_build(ctx);
                            }
                        });
                    }
                });
                ui.add_space(12.0);

                let (busy, detected) = (self.programmer.busy, self.programmer.detected);
                let prog_enabled = workspace::programming_supported(&flow);
                let mut detect_clicked = false;
                theme::card_with_header(
                    ui,
                    "Programmer",
                    |ui| {
                        if !prog_enabled {
                            return;
                        }
                        if busy {
                            theme::spinner(ui, 14.0);
                        } else if theme::button(ui, icon::ARROWS_CLOCKWISE, if detected { "Detect again" } else { "Detect" }).clicked() {
                            detect_clicked = true;
                        }
                    },
                    |ui| {
                        let board_opt = (!self.board_id.is_empty()).then_some(self.board_id.as_str());
                        let usable: Vec<String> = workspace::preferred_tools_for_target(&flow, board_opt)
                            .iter()
                            .filter(|t| self.programmer.tools.iter().any(|(x, _)| x == *t))
                            .map(|t| t.to_string())
                            .collect();
                        if matches!(flow.as_str(), "cyclonev" | "gatemate" | "synth" | "open") {
                            ui.label(theme::muted("Programming is unavailable for this target. Hardware operation has not been validated."));
                        } else if flow == "gowin" {
                            ui.label(theme::muted("Gowin programming has not been validated. Export the .fs file for independent review. Never load an image with trial pins."));
                        } else if core::is_series7(&flow) {
                            ui.label(theme::muted("Xilinx 7-series builds are experimental. Hardware programming has not been validated. Export the bitstream for independent review. Never load an image with trial pins."));
                        } else if !self.programmer.detected {
                            ui.label(theme::muted("Connect the board over USB, then click Detect."));
                        } else if usable.is_empty() {
                            ui.horizontal_wrapped(|ui| {
                                ui.label(RichText::new(icon::INFO).color(p.info));
                                ui.label(theme::muted(format!(
                                    "No programmer for {} devices was found. Install or link openFPGALoader{} in the Pack Manager.",
                                    theme::family_label(&flow),
                                    match flow.as_str() {
                                        "ice40" => " or iceprog",
                                        "ecp5" => " or ecpprog",
                                        _ => "",
                                    }
                                )));
                            });
                            ui.add_space(6.0);
                            if theme::primary_button(ui, icon::DATABASE, "Install / Locate Programmer Pack…").clicked() {
                                self.open_pack_manager(Some(packs::ToolPack::Programmer));
                            }
                        } else {
                            if !usable.contains(&self.prog_tool) {
                                self.prog_tool = usable[0].clone();
                            }
                            egui::Grid::new("prog_opts").num_columns(2).spacing(Vec2::new(18.0, 10.0)).show(ui, |ui| {
                                ui.label(theme::muted("Tool"));
                                egui::ComboBox::from_id_salt("prog_tool").width(200.0).selected_text(&self.prog_tool).show_ui(ui, |ui| {
                                    for t in &usable {
                                        let ver = self.programmer.tools.iter().find(|(x, _)| x == t).map(|(_, v)| v.clone()).unwrap_or_default();
                                        ui.selectable_value(&mut self.prog_tool, t.clone(), t).on_hover_text(ver);
                                    }
                                });
                                ui.end_row();
                                ui.label(theme::muted("Destination"));
                                let board_opt = (!self.board_id.is_empty()).then_some(self.board_id.as_str());
                                let extra_for_check = if self.prog_tool == "openFPGALoader" {
                                    self.programmer.extra_args.as_str()
                                } else {
                                    ""
                                };
                                let flash_ok = workspace::flash_supported_with_args(&self.prog_tool, &flow, extra_for_check);
                                let sram_ok = workspace::sram_supported(&self.prog_tool, &flow, board_opt, extra_for_check);
                                let mut flash = self.programmer.flash_mode;
                                if sram_ok.is_err() && flash_ok.is_ok() {
                                    flash = true;
                                } else if flash_ok.is_err() && sram_ok.is_ok() {
                                    flash = false;
                                }
                                ui.vertical(|ui| {
                                    egui::Frame::none()
                                        .fill(p.input)
                                        .stroke(theme::stroke(1.0, p.border))
                                        .rounding(egui::Rounding::same(7.0))
                                        .inner_margin(Margin::same(2.0))
                                        .show(ui, |ui| {
                                            ui.spacing_mut().item_spacing.x = 2.0;
                                            ui.horizontal(|ui| {
                                                for (is_flash, label, ok) in [
                                                    (false, "SRAM (until power-off)", sram_ok),
                                                    (true, "Flash (permanent)", flash_ok),
                                                ] {
                                                    let sel = flash == is_flash && ok.is_ok();
                                                    let b = egui::Button::new(RichText::new(label).size(12.5).color(if sel {
                                                        p.on_accent
                                                    } else if ok.is_ok() {
                                                        p.text_muted
                                                    } else {
                                                        p.text_faint
                                                    }))
                                                    .fill(if sel { p.accent } else { Color32::TRANSPARENT })
                                                    .stroke(if sel {
                                                        theme::stroke(1.0, p.accent)
                                                    } else {
                                                        egui::Stroke::NONE
                                                    })
                                                    .rounding(egui::Rounding::same(5.0))
                                                    .min_size(Vec2::new(0.0, 24.0));
                                                    let resp = ui.add_enabled(ok.is_ok(), b);
                                                    let resp = match ok {
                                                        Err(why) => resp.on_disabled_hover_text(why),
                                                        Ok(()) => resp,
                                                    };
                                                    if resp.clicked() {
                                                        flash = is_flash;
                                                    }
                                                }
                                            });
                                        });
                                    if let Err(why) = sram_ok {
                                        ui.label(theme::small(why));
                                    }
                                    if let Err(why) = flash_ok {
                                        ui.label(theme::small(why));
                                    }
                                });
                                self.programmer.flash_mode = flash;
                                ui.end_row();
                                if self.prog_tool == "openFPGALoader" {
                                    ui.label(theme::muted("Options"));
                                    let default_hint = workspace::default_openfpgaloader_args(
                                        &flow,
                                        (!self.board_id.is_empty()).then_some(self.board_id.as_str()),
                                    );
                                    let hint = if default_hint.is_empty() {
                                        "e.g. -b ulx3s  or  -c ft2232"
                                    } else {
                                        default_hint.as_str()
                                    };
                                    ui.add(egui::TextEdit::singleline(&mut self.programmer.extra_args).hint_text(hint).desired_width(260.0))
                                        .on_hover_text("Extra openFPGALoader arguments: board (-b) or cable (-c).");
                                    ui.end_row();
                                }
                            });
                            if !self.programmer.cables.is_empty() {
                                ui.add_space(6.0);
                                for c in &self.programmer.cables {
                                    ui.label(theme::faint(c));
                                }
                            }
                            ui.add_space(10.0);
                            let board_opt = (!self.board_id.is_empty()).then_some(self.board_id.as_str());
                            let extra_now = if self.prog_tool == "openFPGALoader" {
                                self.programmer.extra_args.as_str()
                            } else {
                                ""
                            };
                            let flash_ok_now = workspace::flash_supported_with_args(&self.prog_tool, &flow, extra_now);
                            let sram_ok_now = workspace::sram_supported(&self.prog_tool, &flow, board_opt, extra_now);
                            if sram_ok_now.is_err() && flash_ok_now.is_ok() {
                                self.programmer.flash_mode = true;
                            } else if flash_ok_now.is_err() && sram_ok_now.is_ok() {
                                self.programmer.flash_mode = false;
                            }
                            let dest_ok = if self.programmer.flash_mode {
                                flash_ok_now.is_ok()
                            } else {
                                sram_ok_now.is_ok()
                            };
                            let can = bit.is_some() && !self.programmer.busy && !target_changed && dest_ok;
                            let label = if self.programmer.flash_mode { "Write flash" } else { "Load SRAM" };
                            let r = ui.add_enabled_ui(can, |ui| theme::primary_button(ui, icon::LIGHTNING, label)).inner;
                            if r.on_disabled_hover_text("Build for the current target first").clicked() {
                                if let Some(b) = &bit {
                                    if workspace::tool_path(&self.root, &self.prog_tool).is_none() {
                                        self.db.prompt_tool_pack(
                                            packs::ToolPack::Programmer,
                                            format!("Programming requires {} (or another hardware programmer).", self.prog_tool),
                                            db_panel::ResumeAction::Program,
                                        );
                                    } else {
                                        match workspace::build_prog_command_with_board(
                                            &self.root,
                                            &self.prog_tool,
                                            &flow,
                                            board_opt,
                                            b,
                                            self.programmer.flash_mode,
                                            extra_now,
                                        ) {
                                            Ok(cmd) => {
                                                self.programmer.pending_cmd = cmd;
                                                self.programmer.pending_bitstream = b.to_string_lossy().to_string();
                                                self.programmer.pending_sha256 = rep.as_ref().map(|r| r.sha256.clone()).unwrap_or_default();
                                                self.programmer.pending_flash = self.programmer.flash_mode;
                                                self.programmer.pending_dfu = self.prog_tool == "openFPGALoader"
                                                    && workspace::is_dfu_openfpgaloader(&flow, board_opt, extra_now);
                                                self.programmer.confirm_open = true;
                                            }
                                            Err(e) => {
                                                self.toasts.error(e);
                                            }
                                        }
                                    }
                                }
                            }
                            if let Some(ok) = self.programmer.last_result {
                                ui.add_space(6.0);
                                if ok {
                                    theme::status_chip(ui, Status::Pass, "Programmed successfully");
                                } else {
                                    theme::status_chip(ui, Status::Fail, "Programming failed");
                                }
                            }
                        }
                    },
                );
                if detect_clicked {
                    self.start_detect(ctx);
                }
                ui.add_space(12.0);
                if !self.programmer.log_lines.is_empty() {
                    let mut clear_log = false;
                    theme::card_with_header(ui, "Log", |ui| {
                        if theme::icon_button(ui, icon::TRASH, "Clear").clicked() {
                            clear_log = true;
                        }
                    }, |ui| {
                        theme::code_frame().show(ui, |ui| {
                            ui.set_width(ui.available_width());
                            egui::ScrollArea::vertical().id_salt("prog_log").max_height(220.0).stick_to_bottom(true).show(ui, |ui| {
                                for l in &self.programmer.log_lines {
                                    ui.label(RichText::new(l).monospace().size(12.0).color(LineKind::classify(l).color()));
                                }
                            });
                        });
                    });
                    if clear_log {
                        self.programmer.log_lines.clear();
                    }
                }
            });
        });
    }

    // ---------------------------------------------------------------------------------------
    // Actions
    // ---------------------------------------------------------------------------------------

    fn save_bitstream(&mut self) {
        let Some(r) = &self.last_report else { return };
        let stem = self.build_name();
        match workspace::export_bitstream_dialog(r, if stem.is_empty() { "design" } else { &stem }) {
            Ok(Some(p)) => self.toasts.success(format!("Saved {}", p.display())),
            Ok(None) => {}
            Err(e) => self.toasts.error(e),
        }
    }

    fn export_report(&mut self, html: bool) {
        let Some(r) = &self.last_report else { return };
        let name = self.build_name();
        let (content, ext, filter) = if html {
            (workspace::build_html_report(&name, r, &self.analysis), "html", "HTML report")
        } else {
            (workspace::build_markdown_report(&name, r, &self.analysis), "md", "Markdown report")
        };
        if let Some(path) = rfd::FileDialog::new().set_file_name(format!("{name}_report.{ext}")).add_filter(filter, &[ext]).save_file() {
            match fs::write(&path, content) {
                Ok(_) => self.toasts.success(format!("Saved {}", path.display())),
                Err(e) => self.toasts.error(format!("Could not save the report: {e}")),
            }
        }
    }

    fn export_zip(&mut self) {
        let name = self.project_name();
        let dir = self.project_dir();
        match workspace::export_project_zip_dialog(&name, dir.as_deref(), self.last_report.as_ref(), &self.analysis) {
            Ok(Some((p, None))) => self.toasts.success(format!("Saved {}", p.display())),
            Ok(Some((p, Some(note)))) => self.toasts.push(Status::Warn, format!("Saved {}. {note}", p.display())),
            Ok(None) => {}
            Err(e) => self.toasts.error(e),
        }
    }

    // ---------------------------------------------------------------------------------------
    // Dialogs
    // ---------------------------------------------------------------------------------------

    fn dialogs(&mut self, ctx: &egui::Context) {
        self.command_dialog(ctx);
        self.new_project.ghdl_available = self.ghdl_available();
        if let Some(dir) = self.new_project.ui(ctx, &self.devices) {
            self.request(Pending::OpenProject(dir), ctx);
        }
        if std::mem::take(&mut self.new_project.launch_virtual) {
            self.virtual_fpga.open_demo(self.new_project.virtual_board);
        }
        self.virtual_fpga.show(ctx, &self.root);
        if let Some(path) = self.virtual_fpga.trace.take() {
            self.page = Page::Simulation;
            self.waveform.load_file(&path);
        }
        self.device_dialog(ctx);
        self.synthesis_dialog(ctx);
        self.examples_dialog(ctx);
        self.settings_dialog(ctx);
        self.help_dialog(ctx);
        self.search_dialog(ctx);
        self.new_file_dialog(ctx);
        self.unsaved_dialog(ctx);
        self.overwrite_dialog(ctx);
        self.system_dialogs(ctx);
        self.program_confirm_dialog(ctx);
        let arrived = std::mem::take(&mut self.db_installed_now);
        let ready_packs = std::mem::take(&mut self.pack_ready_now);
        match self.db.prompt_dialog(ctx, &arrived, &ready_packs) {
            db_panel::PromptOutcome::None => {}
            db_panel::PromptOutcome::Resume(db_panel::ResumeAction::Build) => self.start_build(ctx),
            db_panel::PromptOutcome::Resume(db_panel::ResumeAction::Sim) => self.start_sim(ctx),
            db_panel::PromptOutcome::Resume(db_panel::ResumeAction::Program) => self.start_detect(ctx),
            db_panel::PromptOutcome::Resume(db_panel::ResumeAction::SystemCompile) => self.resume_system_program(false, ctx),
            db_panel::PromptOutcome::Resume(db_panel::ResumeAction::SystemLoad) => self.resume_system_program(true, ctx),
            db_panel::PromptOutcome::OpenPackManager(focus) => self.open_pack_manager(focus),
        }
    }

    fn open_device_picker(&mut self) {
        self.picker_device = self.current_device_row().map(|d| d.device.clone()).unwrap_or_default();
        self.picker_package = self.package.clone();
        self.picker_part = self.device.clone();
        if let Ok((row, rest)) = engine::resolve_device(&self.devices, &self.device) {
            let cfg = self.project_dir().map(|dir| core::parse_cfg(&dir.join("design.cfg"))).unwrap_or_default();
            let grade = cfg.get("SPEED").map_or("",String::as_str);
            if let Ok(choice) = engine::resolve_part(row, &rest, &self.device, &self.package, grade, None) {
                if row.flow == "gowin" { self.picker_part = format!("{}:{}",row.device,choice.part); }
                if core::is_series7(&row.flow) || engine::lattice_parts::supports(&row.flow) {
                    self.picker_part = choice.part.to_ascii_uppercase();
                }
            }
        }
        self.picker_search.clear();
        self.picker_family = FamilyFilter::All;
        self.show_devices = true;
    }

    fn device_dialog(&mut self, ctx: &egui::Context) {
        let mut open = self.show_devices;
        let mut apply: Option<(String, String)> = None;
        theme::modal(ctx, "device_picker", "Target device", 780.0, &mut open, |ui| {
            let p = pal();
            ui.horizontal(|ui| {
                theme::search_field(ui, &mut self.picker_search, "Search devices", 220.0);
                ui.add_space(8.0);
                self.picker_family.selector(ui, "picker_family");
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    ui.checkbox(&mut self.picker_unsupported, "Show unsupported");
                });
            });
            ui.add_space(10.0);
            let q = self.picker_search.trim().to_lowercase();
            let resolved = engine::resolve_device(&self.devices, &q).ok();
            let exact = resolved.as_ref().map(|(d, _)| d.device.as_str());
            if let Some((row, suffix)) = &resolved {
                if !suffix.is_empty() && (row.flow == "gowin" || core::is_series7(&row.flow)
                    || engine::lattice_parts::supports(&row.flow))
                    && self.picker_family.matches(&row.flow)
                {
                    self.picker_device = row.device.clone();
                }
            }
            let rows: Vec<DeviceRow> = self
                .devices
                .iter()
                .filter(|d| self.picker_family.matches(&d.flow))
                .filter(|d| picker_match(d, &q, exact, self.picker_unsupported))
                .cloned()
                .collect();
            if rows.is_empty() {
                if self.devices.iter().any(|d| matches!(d.flow.as_str(), "synth" | "open") && (d.family.to_lowercase().contains(&q)
                    || d.device.to_lowercase().contains(&q) || d.aliases.iter().any(|a| a.to_lowercase().contains(&q)))) {
                    ui.horizontal_wrapped(|ui| {
                        ui.label(theme::muted("See matching targets and their available tools."));
                        if theme::button(ui, icon::CPU, "Synthesis and bitstreams").clicked() {
                            self.show_devices = false;
                            self.synth_ui.query.clone_from(&self.picker_search);
                            self.synth_ui.family.clear();
                            self.synth_ui.external_only = false;
                            self.synth_ui.native_only = false;
                            self.synth_ui.open = true;
                        }
                    });
                } else {
                    ui.label(theme::muted("No matching devices. Try a shorter name or another family."));
                }
            }
            // families whose chip database is not installed yet (installed on the first build for them)
            let no_db: Vec<&str> = ["ice40", "ecp5", "machxo2", "nexus"]
                .into_iter()
                .filter(|f| chipdb::Family::from_flow(f).is_some_and(|fam| self.db.location(fam).is_none()))
                .collect();
            egui::Frame::none().stroke(theme::stroke(1.0, p.border)).rounding(8.0).show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.horizontal(|ui| {
                    let (rect, _) = ui.allocate_exact_size(Vec2::new(ui.available_width(), 28.0), Sense::hover());
                    for (x, h) in [(12.0, "Device"), (214.0, "Family"), (332.0, "Packages")] {
                        ui.painter().text(rect.left_center() + Vec2::new(x, 0.0), Align2::LEFT_CENTER, h, theme::medium(12.0), p.text_muted);
                    }
                });
                theme::hline(ui);
                egui::ScrollArea::vertical().id_salt(("dev_rows", &q, self.picker_family as u8)).max_height((ctx.screen_rect().height()-390.0).clamp(92.0,330.0)).auto_shrink([false, false]).show_rows(ui, 32.0, rows.len(), |ui, range| {
                    for d in &rows[range] {
                        let blocked = d.status == "blocked";
                        let sel = self.picker_device == d.device;
                        let (rect, resp) = ui.allocate_exact_size(Vec2::new(ui.available_width(), 32.0), if blocked { Sense::hover() } else { Sense::click() });
                        if sel {
                            ui.painter().rect_filled(rect, 0.0, p.accent_soft);
                        } else if resp.hovered() && !blocked {
                            ui.painter().rect_filled(rect, 0.0, p.surface_alt);
                        }
                        let tcol = if blocked { p.text_faint } else { p.text };
                        ui.painter().text(rect.left_center() + Vec2::new(12.0, 0.0), Align2::LEFT_CENTER, &d.device, theme::medium(13.0), tcol);
                        ui.painter().circle_filled(rect.left_center() + Vec2::new(214.0, 0.0), 4.0, theme::family_color(&d.flow));
                        ui.painter().text(rect.left_center() + Vec2::new(224.0, 0.0), Align2::LEFT_CENTER, &d.family, egui::FontId::proportional(12.5), p.text_muted);
                        let pk = if blocked {
                            if d.blocked_on.is_empty() { "Not supported".to_string() } else { format!("Not supported: {}", d.blocked_on) }
                        } else {
                            let mut s = d.packages.iter().take(6).cloned().collect::<Vec<_>>().join(", ");
                            if d.packages.len() > 6 {
                                s.push_str(&format!(" +{}", d.packages.len() - 6));
                            }
                            s
                        };
                        let needs_db = !blocked && no_db.contains(&d.flow.as_str());
                        let max_chars = ((rect.width() - if needs_db { 370.0 } else { 340.0 }) / 7.0).max(10.0) as usize;
                        let pk: String = if pk.chars().count() > max_chars { pk.chars().take(max_chars).collect::<String>() + "…" } else { pk };
                        ui.painter().text(rect.left_center() + Vec2::new(332.0, 0.0), Align2::LEFT_CENTER, pk, egui::FontId::proportional(12.5), p.text_faint);
                        let resp = if d.flow == "gowin" {
                            resp.on_hover_ui(|ui| {
                                ui.strong(format!("{}  ·  {}", d.device, d.die));
                                if blocked { ui.label(&d.blocked_on); }
                                for pkg in &d.packages {
                                    let pads = engine::gowin::pins(&d.device, pkg);
                                    let count = pads.iter().filter(|p| !p.reserved()).count();
                                    let grades = engine::gowin::parts().filter(|p| p.model == d.device && p.package == pkg && p.supported())
                                        .map(|p| if p.untimed() { format!("{} (untimed)", p.speed) } else { p.speed.to_string() })
                                        .collect::<std::collections::BTreeSet<_>>();
                                    ui.label(format!("{pkg}  ·  {count} selectable pins  ·  {}",
                                        grades.into_iter().collect::<Vec<_>>().join(", ")));
                                }
                            })
                        } else if core::is_series7(&d.flow) {
                            resp.on_hover_ui(|ui| {
                                ui.strong(format!("{} user I/O pins", d.device));
                                if blocked {
                                    ui.label(format!("Pin lookup only. {}", d.blocked_on));
                                }
                                for pkg in &d.packages {
                                    let banks = core::artix_io_banks(&d.device, pkg);
                                    if banks.is_empty() {
                                        continue;
                                    }
                                    let mut total = 0;
                                    let counts = banks.iter().map(|(bank, pins)| {
                                        let count = pins.split(',').count();
                                        total += count;
                                        format!("{bank} ({count})")
                                    }).collect::<Vec<_>>();
                                    ui.label(format!("{pkg} · {total} pins · Banks {}", counts.join(", ")));
                                    if let Some((grades, missing)) = core::series7_package(&d.device, pkg) {
                                        if !grades.is_empty() {
                                            ui.label(format!("Speed grades  {}", grades.replace(',', ", ")));
                                        }
                                        if !missing.is_empty() {
                                            ui.label(format!("{} pins require the --extended-pins database", missing.split(',').count()));
                                        }
                                    }
                                }
                            })
                        } else if needs_db {
                            ui.painter().text(rect.right_center() - Vec2::new(14.0, 0.0), Align2::RIGHT_CENTER, icon::DOWNLOAD_SIMPLE, egui::FontId::proportional(14.0), p.text_faint);
                            resp.on_hover_text(format!("The {} chip database is not installed yet: it is installed on the first build", d.family))
                        } else {
                            resp
                        };
                        if resp.clicked() {
                            self.picker_device = d.device.clone();
                            if !d.packages.iter().any(|x| x == &self.picker_package) {
                                self.picker_package = d.packages.first().cloned().unwrap_or_default();
                            }
                        }
                        if resp.double_clicked() && !blocked {
                            apply = Some((self.picker_device.clone(), self.picker_package.clone()));
                        }
                    }
                });
            });
            ui.add_space(12.0);
            let sel_row = rows.iter().find(|d| d.device == self.picker_device && d.status != "blocked").cloned();
            let target = sel_row.as_ref().map_or(Ok(None), |d| {
                picker_target(d, &q, resolved.as_ref().map(|(row, suffix)| (*row, suffix.as_str())))
            });
            let pin_list = sel_row.as_ref().is_some_and(|d|core::is_series7(&d.flow) || d.flow == "gowin");
            let exact_part = pin_list || sel_row.as_ref().is_some_and(|d| engine::lattice_parts::supports(&d.flow));
            let mut ok = sel_row.is_some() && !self.picker_package.is_empty();
            if let Ok(Some(part)) = &target {
                self.picker_package = part.package.clone();
                self.picker_part = part.code.clone();
                ok = part.buildable;
                ui.horizontal(|ui| {
                    ui.strong(&part.code);
                    ui.label(theme::muted(format!("{}  ·  {}", part.package, part.speed)));
                    if !ok {
                        theme::status_chip(ui, Status::Warn, "Pin lookup only");
                    } else if sel_row.as_ref().is_some_and(|d| d.flow == "zynq7") {
                        ui.label(theme::muted("Programmable logic only"));
                    }
                    if theme::button(ui, "", "Change").clicked() {
                        self.picker_search.clear();
                    }
                });
                if !ok {
                    ui.label(theme::muted("The router lacks verified timing for this grade. You can still copy its package pin list."));
                }
            } else if let Err(reason) = &target {
                ok = false;
                ui.label(theme::muted(reason));
            } else {
                ui.horizontal(|ui| {
                    ui.label(theme::muted("Package"));
                    let pkgs = sel_row.as_ref().map(|d| d.packages.clone()).unwrap_or_default();
                    egui::ComboBox::from_id_salt("picker_pkg").width(180.0).selected_text(&self.picker_package).show_ui(ui, |ui| {
                        for pk in &pkgs {
                            ui.selectable_value(&mut self.picker_package, pk.clone(), pk);
                        }
                    });
                    if let Some(d) = &sel_row {
                        ui.add_space(8.0);
                        let (st, txt, tip) = match d.status.as_str() {
                            "checked" if d.check == "same" => (Status::Info, "Related part checked", "Simulation and formal checks ran on a related part with the same image ID and package."),
                            "checked" => (Status::Pass, "Software checked", "A sample build on this model passed simulation and formal checks. Hardware has not been tested."),
                            "check-only" => (Status::Pass, "Simulation-checked", "Builds and the post-route simulation check have been run on this device; the formal check is not available."),
                            "build-only" => (Status::Warn, "Builds only", "Bitstreams build for this device, but results are not checked automatically."),
                            "blocked" => (Status::Fail, "Not supported", "The open-source tools cannot target this device."),
                            _ => (Status::Info, "Not yet tested", "The tools know this device, but it has not been tested."),
                        };
                        theme::status_chip(ui, st, txt).on_hover_text(tip);
                    }
                });
                if let Some(d) = sel_row.as_ref().filter(|_|exact_part) {
                    let options = picker_parts(d, &self.picker_package);
                    if !options.contains(&self.picker_part) {
                        self.picker_part = options.first().cloned().unwrap_or_default();
                    }
                    if options.is_empty() && d.flow == "ice40" {
                        // Some engineering packages have no published order code.
                        self.picker_part = d.device.clone();
                    } else if options.is_empty() {
                        ui.label(theme::muted("Pin lookup only. Choose a package with a supported speed grade."));
                        ok = false;
                    } else {
                        ui.horizontal(|ui| {
                            ui.label(theme::muted("Order code"));
                            egui::ComboBox::from_id_salt("picker_order_code").width(310.0)
                                .selected_text(&self.picker_part).show_ui(ui, |ui| {
                                    for part in options {
                                        let label = if picker_untimed(&part) { format!("{part}  (untimed)") } else { part.clone() };
                                        ui.selectable_value(&mut self.picker_part, part, label);
                                    }
                                });
                            if d.flow == "zynq7" { ui.label(theme::muted("Programmable logic only")); }
                        });
                    }
                }
            }
            if ok && picker_untimed(&self.picker_part) {
                ui.horizontal_wrapped(|ui| {
                    theme::status_chip(ui, Status::Warn, "Untimed build");
                    ui.label("Simulation and formal checks are available. No Fmax or timing verdict for this grade.");
                });
            }
            theme::dialog_footer(ui, |ui| {
                if let Some(d) = sel_row.as_ref().filter(|d| (pin_list || d.flow == "cyclonev") && target.is_ok()) {
                    if theme::button(ui, "", "Copy pin list").on_hover_text("Copy package pins and banks as tab-separated text").clicked() {
                        match engine::catalog_pins(d, &self.picker_package) {
                            Ok(pins) => {
                                ui.output_mut(|out| out.copied_text = pins);
                                self.toasts.info(format!("Copied {} {} pins", d.device, self.picker_package));
                            }
                            Err(reason) => self.toasts.push(Status::Warn, reason),
                        }
                    }
                }
                if ui.add_enabled_ui(ok, |ui| theme::primary_button(ui, "", "Use device")).inner.clicked() {
                    apply = Some((self.picker_device.clone(), self.picker_package.clone()));
                }
                if !ok {
                    apply = None;
                } else if exact_part && apply.is_some() {
                    apply = Some((self.picker_part.clone(), self.picker_package.clone()));
                }
                if theme::button(ui, "", "Cancel").clicked() {
                    self.show_devices = false;
                }
            });
        });
        if let Some((d, pk)) = apply {
            self.set_device(&d, &pk);
            open = false;
        }
        self.show_devices = open && self.show_devices;
    }

    fn examples_dialog(&mut self, ctx: &egui::Context) {
        let mut open = self.show_examples;
        let mut create: Option<usize> = None;
        theme::modal(ctx, "examples", "Example projects", 720.0, &mut open, |ui| {
            let p = pal();
            ui.label(theme::muted("Each example is copied into your projects folder so you can change it freely."));
            ui.add_space(10.0);
            ui.horizontal(|ui| {
                theme::search_field(ui, &mut self.examples_search, "Search examples", 200.0);
                ui.add_space(8.0);
                self.examples_family.selector(ui, "examples_family");
            });
            ui.add_space(10.0);
            let q = self.examples_search.to_lowercase();
            let idx: Vec<usize> = (0..self.examples.len())
                .filter(|&i| {
                    let e = &self.examples[i];
                    let flow = self.resolve_device(&e.info.device).map(|d| d.flow.as_str()).unwrap_or("");
                    self.examples_family.matches(flow)
                        && (q.is_empty() || format!("{} {} {}", e.title, e.info.name, e.info.device).to_lowercase().contains(&q))
                })
                .collect();
            self.examples_sel = self.examples_sel.filter(|i| idx.contains(i));
            if idx.is_empty() {
                ui.label(theme::muted("No examples match. Try another name or family."));
            }
            egui::Frame::none().stroke(theme::stroke(1.0, p.border)).rounding(8.0).show(ui, |ui| {
                ui.set_width(ui.available_width());
                egui::ScrollArea::vertical().id_salt(("ex_rows", &q, self.examples_family as u8)).max_height((ctx.screen_rect().height()-290.0).clamp(100.0,340.0)).auto_shrink([false, false]).show_rows(ui, 44.0, idx.len(), |ui, range| {
                    for &i in &idx[range] {
                        let e = &self.examples[i];
                        let sel = self.examples_sel == Some(i);
                        let (rect, resp) = ui.allocate_exact_size(Vec2::new(ui.available_width(), 44.0), Sense::click());
                        if sel {
                            ui.painter().rect_filled(rect, 0.0, p.accent_soft);
                        } else if resp.hovered() {
                            ui.painter().rect_filled(rect, 0.0, p.surface_alt);
                        }
                        let (flow, dev_name) = self.resolve_device(&e.info.device).map(|d| (d.flow.clone(), d.device.clone())).unwrap_or_else(|| (String::new(), e.info.device.clone()));
                        ui.painter().circle_filled(rect.left_center() + Vec2::new(16.0, 0.0), 4.0, theme::family_color(&flow));
                        ui.painter().text(rect.left_top() + Vec2::new(30.0, 8.0), Align2::LEFT_TOP, e.title, theme::medium(13.5), p.text);
                        ui.painter().text(
                            rect.left_top() + Vec2::new(30.0, 25.0),
                            Align2::LEFT_TOP,
                            format!("{} · {} · {}", e.info.name, dev_name, e.info.package.to_uppercase()),
                            egui::FontId::proportional(12.0),
                            p.text_faint,
                        );
                        if resp.clicked() {
                            self.examples_sel = Some(i);
                        }
                        if resp.double_clicked() {
                            create = Some(i);
                        }
                    }
                });
            });
            theme::dialog_footer(ui, |ui| {
                if ui.add_enabled_ui(self.examples_sel.is_some(), |ui| theme::primary_button(ui, "", "Create project")).inner.clicked() {
                    create = self.examples_sel;
                }
                if theme::button(ui, "", "Cancel").clicked() {
                    self.show_examples = false;
                }
                ui.with_layout(Layout::left_to_right(Align::Center), |ui| {
                    ui.add(egui::Label::new(theme::faint(format!("Location: {}", self.settings.projects_dir))).truncate());
                });
            });
        });
        if let Some(i) = create {
            open = false;
            self.request(Pending::CopyExample(i), ctx);
        }
        self.show_examples = open && self.show_examples;
    }

    fn settings_dialog(&mut self, ctx: &egui::Context) {
        let mut open = self.show_settings;
        theme::modal(ctx, "settings", "Settings", 720.0, &mut open, |ui| {
            let p = pal();
            theme::tabs(ui, &mut self.settings_tab, &[(SettingsTab::Appearance, "Appearance"), (SettingsTab::Toolchain, "Toolchain"), (SettingsTab::Databases, "Databases & Packs"), (SettingsTab::About, "About")]);
            theme::hline(ui);
            ui.add_space(8.0);
            ui.set_min_height(330.0);
            match self.settings_tab {
                SettingsTab::Appearance => {
                    ui.horizontal_wrapped(|ui| {
                        ui.label(theme::strong("Theme"));
                        let mut t = self.settings.theme;
                        if theme::segmented(ui, &mut t, &[(ThemeMode::Dark, &format!("{}  Dark", icon::MOON)), (ThemeMode::Light, &format!("{}  Light", icon::SUN))]) {
                            self.set_theme(ctx, t);
                        }
                        if self.settings.theme == ThemeMode::Dark {
                            ui.add_space(20.0);
                            ui.label(theme::strong("Pane contrast"));
                            if theme::segmented(ui, &mut self.settings.high_pane_contrast, &[(false, "Standard"), (true, "High")]) {
                                self.apply_appearance(ctx);
                            }
                        }
                    });
                    ui.add_space(8.0);
                    ui.horizontal(|ui| {
                        theme::section_label(ui, "Workspace preview");
                        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                            if theme::button(ui, icon::ARROW_COUNTER_CLOCKWISE, "Reset editor layout")
                                .on_hover_text("Restore navigation, Files, Results and console size. Keep open files and output.")
                                .clicked()
                            {
                                self.reset_editor_layout(ctx);
                            }
                        });
                    });
                    editor::appearance_preview(ui, self.editor.font_size);
                    ui.add_space(12.0);
                    egui::Grid::new("appearance").num_columns(2).spacing(Vec2::new(24.0, 9.0)).show(ui, |ui| {
                        ui.label(theme::strong("Interface size"));
                        ui.horizontal(|ui| {
                            let r = ui.add(egui::Slider::new(&mut self.ui_scale_draft, 0.8..=1.6).step_by(0.05).custom_formatter(|v, _| format!("{:.0}%", v * 100.0)));
                            if r.drag_stopped() || (r.changed() && !r.dragged()) {
                                self.settings.ui_scale = self.ui_scale_draft;
                                self.apply_appearance(ctx);
                            }
                            if theme::ghost_button(ui, "", "Reset").clicked() {
                                self.ui_scale_draft = 1.0;
                                self.settings.ui_scale = 1.0;
                                self.apply_appearance(ctx);
                            }
                        });
                        ui.end_row();
                        ui.label(theme::strong("Editor font size"));
                        ui.horizontal(|ui| {
                            let r = ui.add(egui::Slider::new(&mut self.editor.font_size, 9.0..=24.0).step_by(0.5).suffix(" pt"));
                            let reset = theme::ghost_button(ui, "", "Reset").clicked();
                            if reset { self.editor.font_size = StudioSettings::default().editor_font_size; }
                            if reset || r.drag_stopped() || (r.changed() && !r.dragged()) {
                                self.settings.editor_font_size = self.editor.font_size;
                                self.settings.save();
                            }
                            ui.add_space(12.0);
                            ui.checkbox(&mut self.editor.wrap_lines, "Wrap long lines (Alt+Z)")
                                .on_hover_text("Keep long lines in view without changing the file.");
                        });
                        ui.end_row();
                        ui.label(theme::strong("Projects folder"));
                        ui.horizontal(|ui| {
                            let width = (ui.available_width() - 52.0).clamp(120.0, 435.0);
                            ui.allocate_ui(Vec2::new(width, 26.0), |ui| {
                                ui.add(egui::Label::new(theme::muted(&self.settings.projects_dir)).truncate())
                                    .on_hover_text(&self.settings.projects_dir);
                            });
                            if theme::icon_button(ui, icon::FOLDER_OPEN, "Choose folder").clicked() {
                                if let Some(d) = rfd::FileDialog::new().set_directory(&self.settings.projects_dir).pick_folder() {
                                    self.settings.projects_dir = d.to_string_lossy().to_string();
                                    self.settings.save();
                                }
                            }
                        });
                        ui.end_row();
                    });
                }
                SettingsTab::Toolchain => {
                    ui.horizontal(|ui| {
                        if self.doctor_rx.is_some() {
                            theme::spinner(ui, 14.0);
                            ui.label(theme::muted("Checking…"));
                        } else if self.doctor.ok {
                            theme::status_chip(ui, Status::Pass, "All tools found");
                        } else {
                            theme::status_chip(ui, Status::Warn, "Some tools are missing");
                        }
                        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                            if theme::button(ui, icon::ARROWS_CLOCKWISE, "Check again").clicked() {
                                self.refresh_doctor(ctx);
                            }
                        });
                    });
                    ui.add_space(10.0);
                    egui::Frame::none().stroke(theme::stroke(1.0, p.border)).rounding(8.0).inner_margin(Margin::symmetric(12.0, 6.0)).show(ui, |ui| {
                        ui.set_width(ui.available_width());
                        egui::ScrollArea::vertical().id_salt("doctor").max_height(190.0).show(ui, |ui| {
                            for it in &self.doctor.items {
                                ui.horizontal(|ui| {
                                    let optional = engine::is_db_item(&it.name)
                                        || it.name.starts_with("GHDL")
                                        || it.name == engine::artix7::KIT_NAME
                                        || it.name.contains("(optional)");
                                    let st = if it.ok {
                                        Status::Pass
                                    } else if optional {
                                        Status::Pending
                                    } else {
                                        Status::Fail
                                    };
                                    ui.label(RichText::new(st.icon()).color(st.color()));
                                    cell(ui, 170.0, 22.0, theme::strong(&it.name));
                                    ui.add(egui::Label::new(theme::faint(&it.detail)).truncate()).on_hover_text(&it.detail);
                                });
                            }
                        });
                    });
                    ui.add_space(14.0);
                    ui.label(theme::strong("Self-test"));
                    ui.label(theme::small("Builds and verifies a small design end to end with the installed tools."));
                    ui.add_space(6.0);
                    ui.horizontal(|ui| {
                        let mut fam = self.smoke_family;
                        ui.add_enabled_ui(!self.smoke_running, |ui| {
                            egui::ComboBox::from_id_salt("smoke_family").selected_text(theme::family_label(fam))
                                .show_ui(ui, |ui| {
                                    for choice in ["ice40", "ecp5", "machxo2", "nexus", "artix7", "spartan7", "kintex7", "zynq7", "gowin"] {
                                        ui.selectable_value(&mut fam, choice, theme::family_label(choice));
                                    }
                                });
                        });
                        self.smoke_family = fam;
                        if self.smoke_running {
                            theme::spinner(ui, 14.0);
                        } else if theme::button(ui, icon::PLAY, "Run").clicked() {
                            self.start_smoke(ctx);
                        }
                        match self.smoke_result {
                            Some(true) => {
                                theme::status_chip(ui, Status::Pass, "Passed");
                            }
                            Some(false) => {
                                theme::status_chip(ui, Status::Fail, "Failed");
                            }
                            None => {}
                        }
                    });
                    if !self.smoke_log.is_empty() {
                        ui.add_space(6.0);
                        theme::code_frame().show(ui, |ui| {
                            ui.set_width(ui.available_width());
                            egui::ScrollArea::vertical().id_salt("smoke").max_height(110.0).stick_to_bottom(true).show(ui, |ui| {
                                for (l, k) in self.smoke_log.messages() {
                                    ui.label(RichText::new(l).monospace().size(11.5).color(k.color()));
                                }
                            });
                        });
                    }
                }
                SettingsTab::Databases => {
                    self.db.panel(ui, ctx);
                }
                SettingsTab::About => {
                    ui.horizontal(|ui| {
                        draw_logo(ui, 36.0);
                        ui.vertical(|ui| {
                            ui.label(RichText::new("LogicRook Studio").font(theme::semibold(18.0)).color(p.text));
                            ui.label(theme::muted(format!("Version {}", workspace::APP_VERSION)));
                        });
                    });
                    ui.add_space(12.0);
                    ui.label(theme::muted("One workspace for FPGA design, simulation, implementation and verification. Built for hobbyists and professionals with Yosys, nextpnr, Icarus Verilog, GHDL and the open FPGA community."));
                    ui.add_space(12.0);
                    egui::Grid::new("about").num_columns(2).spacing(Vec2::new(18.0, 6.0)).show(ui, |ui| {
                        let toolchain = self
                            .db
                            .bundled_share
                            .as_deref()
                            .and_then(Path::parent)
                            .map(|p| p.display().to_string())
                            .unwrap_or_else(|| "Not detected (check Settings › Toolchain)".into());
                        theme::kv_row(ui, "Toolchain", theme::muted(toolchain));
                        theme::kv_row(ui, "Settings", theme::muted(workspace::settings_path().display().to_string()));
                        theme::kv_row(ui, "Fonts", theme::muted("Inter and JetBrains Mono (SIL Open Font License 1.1)"));
                        theme::kv_row(ui, "Icons", theme::muted("Phosphor Icons (MIT)"));
                    });
                    ui.add_space(10.0);
                    ui.horizontal_wrapped(|ui| {
                        if let Some(guide) = offline_handbook_path(&self.root) {
                            if theme::button(ui, icon::BOOK_OPEN, "Open offline handbook")
                                .on_hover_text(guide.display().to_string())
                                .clicked()
                            {
                                self.open_handbook_topic(ctx, "");
                            }
                        }
                        ui.hyperlink_to("logicrook.dev", "https://logicrook.dev/");
                        ui.label(theme::faint("·"));
                        ui.hyperlink_to("Online handbook", "https://logicrook.dev/guide/");
                        ui.label(theme::faint("·"));
                        ui.hyperlink_to("Video lessons", "https://logicrook.dev/videos/");
                    });
                    ui.add_space(10.0);
                    ui.label(theme::faint("Studio uses MPL 2.0. The IP library uses ISC. See LICENSE and THIRD_PARTY_LICENSES.md for details."));
                }
            }
        });
        self.show_settings = open;
    }

    fn help_dialog(&mut self, ctx: &egui::Context) {
        let mut open = self.show_help;
        theme::modal(ctx, "help", "Getting started", 640.0, &mut open, |ui| {
            let p = pal();
            ui.horizontal_wrapped(|ui| {
                if let Some(guide) = offline_handbook_path(&self.root) {
                    if theme::button(ui, icon::BOOK_OPEN, "Open offline handbook")
                        .on_hover_text(guide.display().to_string())
                        .clicked()
                    {
                        self.open_handbook_topic(ctx, "");
                    }
                }
                ui.hyperlink_to("Online handbook", "https://logicrook.dev/guide/");
                ui.label(theme::faint("·"));
                ui.hyperlink_to("Video lessons", "https://logicrook.dev/videos/");
            });
            ui.add_space(10.0);
            for (n, (t, d)) in [
                ("Create, open, or try a virtual board", "Start from a board preset, a device, one of the five examples, or Virtual FPGA (no hardware needed)."),
                ("Write your design", "Edit Verilog, SystemVerilog or VHDL. Lint with F7 to catch errors early."),
                ("Assign pins", "Use Constraints › Pin planner, or edit the .pcf/.lpf/.pdc/.xdc/.cst/.qsf/.ccf file directly."),
                ("Simulate", "Press F5 to run your testbench and inspect the waveforms."),
                ("Build", "Press Ctrl+B to synthesize, place and route, generate the bitstream and verify it."),
                ("Export or program", "Save reports and the bitstream from Reports, or load Lattice boards from Program with an external programmer on PATH (hardware untested; disabled for experimental families)."),
            ]
            .iter()
            .enumerate()
            {
                ui.horizontal(|ui| {
                    let (r, _) = ui.allocate_exact_size(Vec2::splat(22.0), Sense::hover());
                    ui.painter().circle_filled(r.center(), 11.0, p.accent_soft);
                    ui.painter().text(r.center(), Align2::CENTER_CENTER, format!("{}", n + 1), theme::semibold(12.0), p.accent);
                    ui.vertical(|ui| {
                        ui.spacing_mut().item_spacing.y = 0.0;
                        ui.label(theme::strong(*t));
                        ui.label(theme::small(*d));
                    });
                });
                ui.add_space(6.0);
            }
            ui.add_space(8.0);
            ui.label(theme::title("Keyboard shortcuts"));
            ui.add_space(6.0);
            egui::Grid::new("keys").num_columns(2).spacing(Vec2::new(28.0, 6.0)).show(ui, |ui| {
                for (k, d) in [
                    ("Ctrl+K", "Quick open commands, views and files"),
                    ("Ctrl+,", "Open Settings"),
                    ("Ctrl+1 / Ctrl+2", "Toggle Files / Results, or switch panes in a narrow window"),
                    ("F11", "Focus editor or restore panes"),
                    ("Alt+Z", "Toggle line wrapping in the editor"),
                    ("Double-click divider", "Reset a pane to its original size"),
                    ("F1", "Getting started and shortcuts"),
                    ("Ctrl+B", "Build"),
                    ("Ctrl+Shift+B", "Rebuild all stages"),
                    ("F5", "Simulate"),
                    ("F7", "Lint"),
                    ("Ctrl+N / Ctrl+O", "New project / Open project"),
                    ("Ctrl+S / Ctrl+Shift+S", "Save / Save all"),
                    ("Ctrl+Tab / Ctrl+Shift+Tab", "Next / previous editor tab"),
                    ("Ctrl+F / Ctrl+Shift+F", "Find in file or chip / Find in project"),
                    ("Ctrl+H", "Find and replace in this file"),
                    ("F3 / Shift+F3", "Next match / Previous match"),
                    ("Ctrl+Z / Ctrl+Y", "Undo / Redo"),
                    ("Ctrl+G", "Go to line"),
                    ("F12", "Go to definition"),
                    ("Ctrl+Space", "Autocomplete"),
                    ("Ctrl+/", "Toggle comment"),
                    ("Ctrl+D", "Duplicate current line"),
                    ("Ctrl+J", "Show or hide the console"),
                ] {
                    ui.label(RichText::new(k).font(theme::medium(12.5)).color(p.text));
                    ui.label(theme::muted(d));
                    ui.end_row();
                }
            });
            ui.add_space(10.0);
            ui.label(theme::title("Waveform & Chip view"));
            ui.add_space(6.0);
            egui::Grid::new("view_keys").num_columns(2).spacing(Vec2::new(28.0, 6.0)).show(ui, |ui| {
                for (k, d) in [
                    ("F  ·  + / −", "Fit all / Zoom in or out (Waveform and Chip view)"),
                    ("← / →  ·  Ctrl+← / Ctrl+→", "Pan waveform / Jump to previous or next signal change"),
                    ("Right-click or Shift+click  ·  Esc", "Place cursor B / Clear cursor B in waveform"),
                    ("Ctrl+F  ·  Enter / Shift+Enter", "Find cell or net in Chip view / Next or previous match"),
                ] {
                    ui.label(RichText::new(k).font(theme::medium(12.5)).color(p.text));
                    ui.label(theme::muted(d));
                    ui.end_row();
                }
            });
        });
        self.show_help = open;
    }

    fn new_file_dialog(&mut self, ctx: &egui::Context) {
        let mut open = self.show_new_file;
        let mut create = false;
        theme::modal(ctx, "new_file", "New file", 460.0, &mut open, |ui| {
            ui.label(theme::muted("File name, including the extension (.v, .sv, .vhd, .pcf, .lpf, .pdc, .sdc, .xdc, .cst, .qsf, .ccf, .hex)"));
            ui.add_space(6.0);
            let r = ui.add(egui::TextEdit::singleline(&mut self.new_file_name).hint_text("uart_tx.v").desired_width(f32::INFINITY));
            r.request_focus();
            if r.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter)) {
                create = true;
            }
            theme::dialog_footer(ui, |ui| {
                if theme::primary_button(ui, "", "Create").clicked() {
                    create = true;
                }
                if theme::button(ui, "", "Cancel").clicked() {
                    self.show_new_file = false;
                }
            });
        });
        if create {
            match (self.project_dir(), workspace::safe_file_name(&self.new_file_name)) {
                (Some(dir), Some(name)) => {
                    let path = dir.join(&name);
                    if path.exists() {
                        self.toasts.error(format!("{name} already exists"));
                    } else {
                        let stem = Path::new(&name).file_stem().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
                        let ident = workspace::sanitize_ident(&stem);
                        let lo = name.to_lowercase();
                        let content = if lo.ends_with(".v") || lo.ends_with(".sv") {
                            format!("module {ident} (\n    input  wire clk\n);\n\nendmodule\n")
                        } else if lo.ends_with(".vhd") || lo.ends_with(".vhdl") {
                            format!("library ieee;\nuse ieee.std_logic_1164.all;\nuse ieee.numeric_std.all;\n\nentity {ident} is\n    port (\n        clk : in std_logic\n    );\nend entity {ident};\n\narchitecture rtl of {ident} is\nbegin\nend architecture rtl;\n")
                        } else {
                            String::new()
                        };
                        match core::project_file(&dir, &name).and_then(|path| fs::write(path, content).map_err(|e| e.to_string())) {
                            Ok(_) => {
                                self.rescan_files();
                                self.editor.open_file(&path);
                                open = false;
                            }
                            Err(e) => self.toasts.error(format!("Could not create {name}: {e}")),
                        }
                    }
                }
                (_, None) => self.toasts.error("Enter a file name without folders, for example top.v"),
                _ => {}
            }
        }
        self.show_new_file = open && self.show_new_file;
    }

    fn unsaved_dialog(&mut self, ctx: &egui::Context) {
        let mut open = self.show_unsaved;
        let mut choice: Option<bool> = None; // Some(true) = save, Some(false) = discard
        theme::modal(ctx, "unsaved", "Unsaved changes", 480.0, &mut open, |ui| {
            let names = self.editor.dirty_names();
            ui.label(theme::muted(format!("Save changes to {} before continuing?", if names.len() == 1 { names[0].clone() } else { format!("{} files", names.len()) })));
            if names.len() > 1 {
                ui.add_space(6.0);
                for n in names.iter().take(8) {
                    ui.label(theme::faint(format!("•  {n}")));
                }
            }
            theme::dialog_footer(ui, |ui| {
                if theme::primary_button(ui, "", "Save").clicked() {
                    choice = Some(true);
                }
                if theme::button(ui, "", "Don't save").clicked() {
                    choice = Some(false);
                }
                if theme::button(ui, "", "Cancel").clicked() {
                    self.show_unsaved = false;
                    self.pending = None;
                }
            });
        });
        if !open {
            self.pending = None;
        }
        self.show_unsaved = open && self.show_unsaved;
        if let Some(save) = choice {
            self.show_unsaved = false;
            if save && !self.save_dirty() {
                self.pending = None;
                return;
            }
            if let Some(a) = self.pending.take() {
                self.run_pending(a, ctx);
            }
        }
    }

    fn overwrite_dialog(&mut self, ctx: &egui::Context) {
        let mut open = self.show_overwrite;
        let mut go = false;
        theme::modal(ctx, "overwrite", "Replace files?", 480.0, &mut open, |ui| {
            ui.label(theme::muted("These files already exist in the project and will be replaced:"));
            ui.add_space(6.0);
            for f in &self.overwrite_queue {
                ui.label(theme::mono(format!("•  {}", f.name)));
            }
            theme::dialog_footer(ui, |ui| {
                if theme::danger_button(ui, "", "Replace").clicked() {
                    go = true;
                }
                if theme::button(ui, "", "Cancel").clicked() {
                    self.show_overwrite = false;
                    self.overwrite_queue.clear();
                }
            });
        });
        self.show_overwrite = open && self.show_overwrite;
        if go {
            let q = std::mem::take(&mut self.overwrite_queue);
            self.show_overwrite = false;
            self.apply_generated(q, true);
        }
        if !self.show_overwrite {
            self.overwrite_queue.clear();
        }
    }

    fn program_confirm_dialog(&mut self, ctx: &egui::Context) {
        let mut open = self.programmer.confirm_open;
        let mut go = false;
        let writes_flash = self.programmer.pending_flash
            || self.programmer.pending_dfu
            || self
                .programmer
                .pending_cmd
                .iter()
                .any(|a| a == "-f" || a == "--write-flash");
        let title = if writes_flash { "Write flash?" } else { "Load SRAM?" };
        theme::modal(ctx, "prog_confirm", title, 560.0, &mut open, |ui| {
            let p = pal();
            if self.programmer.pending_dfu {
                ui.label(RichText::new("This board uses a USB DFU bootloader. The bitstream will be written permanently to configuration flash and will replace what is stored there.").color(p.text));
            } else if writes_flash {
                ui.label(RichText::new("The bitstream will be written to the board's configuration flash and will replace what is stored there.").color(p.text));
            } else {
                ui.label(RichText::new("The bitstream will be loaded into the FPGA's configuration memory. It is lost when the board is powered off.").color(p.text));
            }
            ui.add_space(10.0);
            egui::Grid::new("prog_conf").num_columns(2).spacing(Vec2::new(16.0, 6.0)).show(ui, |ui| {
                let fname = Path::new(&self.programmer.pending_bitstream).file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
                theme::kv_row(ui, "Bitstream", theme::mono(fname));
                if !self.programmer.pending_sha256.is_empty() {
                    let s: String = self.programmer.pending_sha256.chars().take(16).collect();
                    theme::kv_row(ui, "SHA-256", theme::faint(format!("{s}…")));
                }
                theme::kv_row(ui, "Tool", theme::muted(self.prog_tool.clone()));
            });
            ui.add_space(8.0);
            let cmd: Vec<String> = self
                .programmer
                .pending_cmd
                .iter()
                .enumerate()
                .map(|(i, a)| if i == 0 { Path::new(a).file_stem().map(|s| s.to_string_lossy().to_string()).unwrap_or_else(|| a.clone()) } else if a.contains(' ') { format!("\"{a}\"") } else { a.clone() })
                .collect();
            theme::code_frame().show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.add(egui::Label::new(theme::mono(cmd.join(" "))).wrap());
            });
            theme::dialog_footer(ui, |ui| {
                let label = if writes_flash { "Write flash" } else { "Load SRAM" };
                if theme::primary_button(ui, icon::LIGHTNING, label).clicked() {
                    go = true;
                }
                if theme::button(ui, "", "Cancel").clicked() {
                    self.programmer.confirm_open = false;
                }
            });
        });
        self.programmer.confirm_open = open && self.programmer.confirm_open;
        if go {
            self.start_program(ctx);
        }
    }

    pub(crate) fn open_handbook_topic(&self, ctx: &egui::Context, topic: &str) {
        let topic = Some(topic).filter(|t| !t.trim().is_empty());
        let target = handbook_open_target(&self.root, std::env::current_exe().ok().as_deref(), topic, cfg!(windows));
        #[cfg(windows)]
        let launch_unc = open_windows_unc_browser_url;
        #[cfg(not(windows))]
        let launch_unc = |_: &str| false;
        dispatch_handbook_open(ctx, &target, launch_unc);
    }
}

// ===========================================================================================
// Small drawing helpers
// ===========================================================================================

/// Return `<bundle>.app/Contents/Resources` only when `exe` sits inside `<bundle>.app/Contents/MacOS/`.
fn macos_app_resources_dir(exe: &Path) -> Option<PathBuf> {
    let macos = exe.parent()?;
    if macos.file_name() != Some(std::ffi::OsStr::new("MacOS")) {
        return None;
    }
    let contents = macos.parent()?;
    if contents.file_name() != Some(std::ffi::OsStr::new("Contents")) {
        return None;
    }
    let bundle = contents.parent()?;
    let is_app = bundle
        .extension()
        .and_then(|e| e.to_str())
        .is_some_and(|e| e.eq_ignore_ascii_case("app"));
    is_app.then(|| contents.join("Resources"))
}

/// Locate the offline handbook inside the installation, macOS `.app` bundle or source checkout.
pub(crate) fn offline_handbook_path(root: &Path) -> Option<PathBuf> {
    offline_handbook_path_with_exe(root, std::env::current_exe().ok().as_deref())
}

fn offline_handbook_path_with_exe(root: &Path, exe: Option<&Path>) -> Option<PathBuf> {
    let mut candidates = vec![
        root.join("Guide.html"),
        root.join("handbook").join("docs").join("guide").join("index.html"),
    ];
    if let Some(resources) = exe.and_then(macos_app_resources_dir) {
        candidates.push(resources.join("Guide.html"));
        candidates.push(resources.join("handbook").join("docs").join("guide").join("index.html"));
    }
    candidates.push(root.join("docs").join("guide").join("index.html"));
    candidates.into_iter().find(|p| p.is_file())
}

#[derive(Debug, PartialEq, Eq)]
enum HandbookOpen {
    Url(String),
    WindowsUnc {
        unc_url: String,
        fallback_url: String,
    },
}

fn online_handbook_url(topic: Option<&str>) -> String {
    match topic.map(str::trim).map(|t| t.trim_start_matches('#')).filter(|t| !t.is_empty()) {
        Some(t) => format!("https://logicrook.dev/guide/#{t}"),
        None => "https://logicrook.dev/guide/".into(),
    }
}

/// Rewrite a UNC `file://host/share/...` URL to Windows' five-slash `file://///host/share/...`
/// form while preserving any `#fragment` (`webbrowser 1.2.8` drops fragments on UNC file URLs).
fn windows_unc_browser_url(url: &str) -> Option<String> {
    let rest = url.strip_prefix("file://")?;
    if rest.starts_with('/') || rest.is_empty() {
        return None;
    }
    Some(format!("file://///{rest}"))
}

fn open_target_for_url(url: String, topic: Option<&str>, windows_target: bool) -> HandbookOpen {
    if windows_target {
        if let Some(unc_url) = windows_unc_browser_url(&url) {
            return HandbookOpen::WindowsUnc {
                unc_url,
                fallback_url: online_handbook_url(topic),
            };
        }
    }
    HandbookOpen::Url(url)
}

fn handbook_open_target(root: &Path, exe: Option<&Path>, topic: Option<&str>, windows_target: bool) -> HandbookOpen {
    open_target_for_url(handbook_url_with_exe(root, exe, topic), topic, windows_target)
}

fn dispatch_handbook_open(ctx: &egui::Context, target: &HandbookOpen, launch_unc: impl FnOnce(&str) -> bool) {
    match target {
        HandbookOpen::WindowsUnc { unc_url, fallback_url } => {
            if launch_unc(unc_url) {
                return;
            }
            // Never pass `file://///...` into egui/webbrowser (`url` collapses the slashes and drops the UNC host).
            ctx.open_url(egui::OpenUrl::new_tab(fallback_url.clone()));
        }
        HandbookOpen::Url(url) => {
            ctx.open_url(egui::OpenUrl::new_tab(url.clone()));
        }
    }
}

#[cfg(windows)]
fn open_windows_unc_browser_url(url: &str) -> bool {
    use std::os::windows::ffi::OsStringExt;
    const ASSOCF_IS_PROTOCOL: u32 = 0x0000_1000;
    const ASSOCSTR_EXECUTABLE: i32 = 2;
    #[link(name = "shlwapi", kind = "raw-dylib")]
    extern "system" {
        fn AssocQueryStringW(
            flags: u32,
            string: i32,
            association: *const u16,
            extra: *const u16,
            out: *mut u16,
            out_len: *mut u32,
        ) -> i32;
    }
    let query_exe = |proto: &[u16]| -> Option<std::ffi::OsString> {
        let mut len: u32 = 0;
        let rc = unsafe {
            AssocQueryStringW(
                ASSOCF_IS_PROTOCOL,
                ASSOCSTR_EXECUTABLE,
                proto.as_ptr(),
                std::ptr::null(),
                std::ptr::null_mut(),
                &mut len,
            )
        };
        if (rc != 0 && rc != 1) || len <= 1 || len > 32_768 {
            return None;
        }
        let mut buf = vec![0u16; len as usize];
        let rc = unsafe {
            AssocQueryStringW(
                ASSOCF_IS_PROTOCOL,
                ASSOCSTR_EXECUTABLE,
                proto.as_ptr(),
                std::ptr::null(),
                buf.as_mut_ptr(),
                &mut len,
            )
        };
        if rc != 0 {
            return None;
        }
        let end = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
        let exe = std::ffi::OsString::from_wide(&buf[..end]);
        (!exe.is_empty()).then_some(exe)
    };
    const HTTPS: [u16; 6] = [b'h' as u16, b't' as u16, b't' as u16, b'p' as u16, b's' as u16, 0];
    const HTTP: [u16; 5] = [b'h' as u16, b't' as u16, b't' as u16, b'p' as u16, 0];
    let Some(exe) = query_exe(&HTTPS).or_else(|| query_exe(&HTTP)) else {
        return false;
    };
    std::process::Command::new(exe).arg(url).spawn().is_ok()
}

/// Build the URL to open a handbook chapter (`file://` for offline copies, or `https://logicrook.dev/guide/`).
fn handbook_url_with_exe(root: &Path, exe: Option<&Path>, topic: Option<&str>) -> String {
    let topic = topic.map(str::trim).map(|t| t.trim_start_matches('#')).filter(|t| !t.is_empty());
    if let Some(found) = offline_handbook_path_with_exe(root, exe) {
        let target = if found.file_name().is_some_and(|n| n == "Guide.html") {
            found
                .parent()
                .and_then(|dir| {
                    [
                        dir.join("handbook").join("docs").join("guide").join("index.html"),
                        dir.join("LogicRook Studio.app")
                            .join("Contents")
                            .join("Resources")
                            .join("handbook")
                            .join("docs")
                            .join("guide")
                            .join("index.html"),
                    ]
                    .into_iter()
                    .find(|p| p.is_file())
                })
                .unwrap_or(found)
        } else {
            found
        };
        return path_to_file_url(&target, topic);
    }
    online_handbook_url(topic)
}

fn normalize_slash_path(path: &str) -> String {
    let leading_slash = path.starts_with('/');
    let mut parts: Vec<&str> = Vec::new();
    for seg in path.split('/') {
        match seg {
            "" | "." => {}
            ".." => {
                let can_pop = matches!(
                    parts.last(),
                    Some(&last)
                        if last != ".."
                            && !(parts.len() == 1 && last.len() == 2 && last.as_bytes()[1] == b':')
                );
                if can_pop {
                    parts.pop();
                } else if !leading_slash {
                    parts.push("..");
                }
            }
            _ => parts.push(seg),
        }
    }
    if leading_slash {
        format!("/{}", parts.join("/"))
    } else {
        parts.join("/")
    }
}

fn path_to_file_url(path: &Path, topic: Option<&str>) -> String {
    let raw_in = path.to_string_lossy();
    let abs = if path.is_absolute() || raw_in.starts_with('/') || raw_in.starts_with('\\') {
        path.to_path_buf()
    } else {
        std::env::current_dir().map(|cwd| cwd.join(path)).unwrap_or_else(|_| path.to_path_buf())
    };
    let raw = abs.to_string_lossy();
    let (unc, stripped) = if let Some(rest) = raw.strip_prefix(r"\\?\UNC\") {
        (true, rest)
    } else if let Some(rest) = raw.strip_prefix(r"\\?\") {
        (false, rest)
    } else if let Some(rest) = raw.strip_prefix(r"\\") {
        (true, rest)
    } else {
        (false, raw.as_ref())
    };
    let normalized = normalize_slash_path(&stripped.replace('\\', "/"));
    let bytes = normalized.as_bytes();
    let drive_colon = bytes.len() >= 2 && bytes[0].is_ascii_alphabetic() && bytes[1] == b':';
    let mut encoded = String::with_capacity(normalized.len() + 16);
    for (i, &b) in bytes.iter().enumerate() {
        let keep = matches!(
            b,
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'.' | b'_' | b'~' | b'/'
        ) || (drive_colon && i == 1);
        if keep {
            encoded.push(b as char);
        } else {
            encoded.push_str(&format!("%{b:02X}"));
        }
    }
    let mut url = if unc {
        format!("file://{encoded}")
    } else if encoded.starts_with('/') {
        format!("file://{encoded}")
    } else {
        format!("file:///{encoded}")
    };
    if let Some(t) = topic.map(str::trim).map(|t| t.trim_start_matches('#')).filter(|t| !t.is_empty()) {
        url.push('#');
        url.push_str(t);
    }
    url
}

/// A fixed-width, left-aligned table cell; text that does not fit is cut with an ellipsis.
fn cell(ui: &mut egui::Ui, w: f32, h: f32, text: impl Into<egui::WidgetText>) -> egui::Response {
    ui.allocate_ui_with_layout(Vec2::new(w, h), Layout::left_to_right(Align::Center), |ui| {
        ui.set_min_size(Vec2::new(w, h));
        ui.set_max_width(w);
        ui.add(egui::Label::new(text).truncate())
    })
    .inner
}

fn vsep(ui: &mut egui::Ui) {
    let (r, _) = ui.allocate_exact_size(Vec2::new(1.0, 22.0), Sense::hover());
    ui.painter().vline(r.center().x, r.y_range(), theme::stroke(1.0, pal().border));
}

/// The transparent Clock Edge mark sits directly on the active theme.
fn draw_logo(ui: &mut egui::Ui, size: f32) {
    let (key, png) = if pal().dark {
        ("clock-edge-dark", include_bytes!("../assets/brand/mark-dark.png").as_slice())
    } else {
        ("clock-edge-light", include_bytes!("../assets/brand/mark-light.png").as_slice())
    };
    let id = egui::Id::new(key);
    let cached = ui.ctx().data(|data| data.get_temp::<egui::TextureHandle>(id));
    let texture = cached.unwrap_or_else(|| {
        let icon = eframe::icon_data::from_png_bytes(png).expect("Clock Edge mark");
        let pixels = egui::ColorImage::from_rgba_unmultiplied(
            [icon.width as usize, icon.height as usize],
            &icon.rgba,
        );
        let handle = ui.ctx().load_texture(key, pixels, egui::TextureOptions::LINEAR);
        ui.ctx().data_mut(|data| data.insert_temp(id, handle.clone()));
        handle
    });
    let (rect, _) = ui.allocate_exact_size(Vec2::splat(size), Sense::hover());
    ui.painter().image(texture.id(), rect, egui::Rect::from_min_max(egui::Pos2::ZERO, egui::pos2(1.0, 1.0)), egui::Color32::WHITE);
}

#[derive(Clone, Copy)]
enum NavBadge {
    Problems { problems: usize, errors: usize },
    State(Status, &'static str),
}

fn nav_item(ui: &mut egui::Ui, page: Page, active: bool, collapsed: bool, badge: Option<NavBadge>) -> bool {
    let p = pal();
    let h = 34.0;
    let (rect, resp) = ui.allocate_exact_size(Vec2::new(ui.available_width(), h), Sense::click());
    let label = match badge {
        Some(NavBadge::State(_, detail)) => format!("{} · {detail}", page.title()),
        Some(NavBadge::Problems { problems, errors }) => format!("Editor · {errors} errors · {} warnings", problems - errors),
        None => page.title().to_owned(),
    };
    resp.widget_info(|| egui::WidgetInfo::selected(egui::WidgetType::SelectableLabel, ui.is_enabled(), active, &label));
    let resp = if collapsed || badge.is_some() { resp.on_hover_text(label) } else { resp };
    if active {
        ui.painter().rect_filled(rect, 6.0, p.selected);
        let bar = egui::Rect::from_min_size(rect.left_top() + Vec2::new(0.0, 8.0), Vec2::new(3.0, h - 16.0));
        ui.painter().rect_filled(bar, 2.0, p.accent);
    } else if resp.hovered() || resp.has_focus() {
        ui.painter().rect_filled(rect, 6.0, p.surface_alt);
        ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
    }
    if resp.has_focus() { theme::interaction_outline(ui, &resp); }
    let col = if active {
        p.accent
    } else {
        p.text_muted
    };
    let ix = if collapsed { rect.center().x } else { rect.left() + 18.0 };
    ui.painter().text(egui::pos2(ix, rect.center().y), Align2::CENTER_CENTER, page.icon(), egui::FontId::proportional(17.0), col);
    if !collapsed {
        ui.painter().text(
            egui::pos2(rect.left() + 36.0, rect.center().y),
            Align2::LEFT_CENTER,
            page.title(),
            if active { theme::medium(13.5) } else { egui::FontId::proportional(13.5) },
            if active { p.text } else { p.text_muted },
        );
    }
    if let Some(badge) = badge {
        let pos = if collapsed { rect.right_top() + Vec2::new(-5.0, 5.0) } else { rect.right_center() - Vec2::new(13.0, 0.0) };
        let status = match badge {
            NavBadge::State(status, _) => status,
            NavBadge::Problems { errors, .. } if errors > 0 => Status::Fail,
            NavBadge::Problems { .. } => Status::Warn,
        };
        let ink = status.color();
        if let NavBadge::Problems { problems, .. } = badge {
            if !collapsed {
                let g = ui.painter().layout_no_wrap(problems.to_string(), theme::medium(11.5), ink);
                let br = egui::Rect::from_center_size(pos - Vec2::new(g.size().x / 2.0 - 4.0, 0.0), g.size() + Vec2::new(10.0, 2.0));
                ui.painter().rect_filled(br, 8.0, status.soft());
                ui.painter().galley(br.center() - g.size() / 2.0, g, ink);
                return resp.clicked();
            }
        }
        if collapsed { ui.painter().circle_filled(pos, 7.5, p.rail); }
        let font = egui::FontId::proportional(if collapsed { 13.0 } else { 16.0 });
        ui.painter().text(pos, Align2::CENTER_CENTER, status.icon(), font, ink);
    }
    resp.clicked()
}

fn make_icon_data() -> egui::IconData {
    eframe::icon_data::from_png_bytes(include_bytes!("../assets/brand/app.png")).expect("Clock Edge app icon")
}

const MIN_WINDOW_SIZE: [f32; 2] = [880.0, 560.0];

fn main() -> eframe::Result<()> {
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_title("LogicRook Studio")
            .with_app_id("fpgaflow-studio")
            .with_inner_size([1440.0, 900.0])
            .with_min_inner_size(MIN_WINDOW_SIZE)
            .with_icon(Arc::new(make_icon_data())),
        ..Default::default()
    };
    eframe::run_native("LogicRook Studio", options, Box::new(|cc| Ok(Box::new(StudioApp::new(cc)))))
}

#[cfg(test)]
mod close_tests {
    use super::*;
    use std::time::Duration;

    #[test]
    fn closing_studio_lets_a_programmer_finish() {
        let dir = std::env::temp_dir().join(format!("studio close {}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        let (script, text) = if cfg!(windows) {
            ("flash.cmd", "@ping -n 3 127.0.0.1 >nul\r\n@echo ok> \"%~dp0done\"\r\n")
        } else {
            ("flash.sh", "sleep 2\necho ok > \"$(dirname \"$0\")/done\"\n")
        };
        fs::write(dir.join(script), text).unwrap();
        let ctx = egui::Context::default();
        let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
        app.programmer.pending_cmd = vec![dir.join(script).to_string_lossy().into_owned()];
        if cfg!(unix) {
            app.programmer.pending_cmd.insert(0, "sh".into());
        }
        app.start_program(&ctx);
        std::thread::sleep(Duration::from_millis(700));
        assert!(app.programmer.busy && !dir.join("done").exists());
        drop(app);
        let end = Instant::now() + Duration::from_secs(15);
        while !dir.join("done").exists() {
            assert!(Instant::now() < end, "the programmer was stopped");
            std::thread::sleep(Duration::from_millis(50));
        }
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn offline_handbook_finds_bundle_and_checkout_layouts() {
        let dir = std::env::temp_dir().join(format!("studio_handbook_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(dir.join("docs/guide")).unwrap();
        assert_eq!(offline_handbook_path_with_exe(&dir, None), None);
        let checkout = dir.join("docs/guide/index.html");
        fs::write(&checkout, "<html></html>").unwrap();
        assert_eq!(offline_handbook_path_with_exe(&dir, None), Some(checkout.clone()));

        // Non-macOS executable layouts must NOT pick up an unrelated ../Resources/Guide.html.
        let other_exe = dir.join("install/bin/fpgaflow-studio");
        fs::create_dir_all(other_exe.parent().unwrap()).unwrap();
        fs::create_dir_all(dir.join("install/Resources")).unwrap();
        fs::write(dir.join("install/Resources/Guide.html"), "<html></html>").unwrap();
        assert_eq!(offline_handbook_path_with_exe(&dir, Some(&other_exe)), Some(checkout));

        // macOS .app bundle layout: Contents/MacOS/fpgaflow-studio -> ../Resources/Guide.html
        let app = dir.join("LogicRook Studio.app");
        let exe = app.join("Contents/MacOS/fpgaflow-studio");
        fs::create_dir_all(exe.parent().unwrap()).unwrap();
        fs::create_dir_all(app.join("Contents/Resources/handbook/docs/guide")).unwrap();
        let res_index = app.join("Contents/Resources/handbook/docs/guide/index.html");
        fs::write(&res_index, "<html></html>").unwrap();
        assert_eq!(offline_handbook_path_with_exe(&dir, Some(&exe)), Some(res_index));
        let res_guide = app.join("Contents/Resources/Guide.html");
        fs::write(&res_guide, "<html></html>").unwrap();
        assert_eq!(offline_handbook_path_with_exe(&dir, Some(&exe)), Some(res_guide));

        let bundle = dir.join("Guide.html");
        fs::write(&bundle, "<html></html>").unwrap();
        assert_eq!(offline_handbook_path_with_exe(&dir, Some(&exe)), Some(bundle));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn handbook_url_handles_offline_macos_and_online_topics() {
        let dir = std::env::temp_dir().join(format!("studio_handbook_url_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();

        // Online fallback when no offline handbook exists.
        assert_eq!(handbook_url_with_exe(&dir, None, None), "https://logicrook.dev/guide/");
        assert_eq!(handbook_url_with_exe(&dir, None, Some("design")), "https://logicrook.dev/guide/#design");
        assert_eq!(handbook_url_with_exe(&dir, None, Some("#delivery")), "https://logicrook.dev/guide/#delivery");

        // macOS .app bundle: resolves Guide.html to sibling handbook index and percent-encodes spaces.
        let app = dir.join("LogicRook Studio.app");
        let exe = app.join("Contents/MacOS/fpgaflow-studio");
        fs::create_dir_all(exe.parent().unwrap()).unwrap();
        fs::create_dir_all(app.join("Contents/Resources/handbook/docs/guide")).unwrap();
        fs::write(app.join("Contents/Resources/Guide.html"), "<html></html>").unwrap();
        fs::write(app.join("Contents/Resources/handbook/docs/guide/index.html"), "<html></html>").unwrap();
        let url = handbook_url_with_exe(&dir, Some(&exe), Some("analysis"));
        assert!(url.starts_with("file:///"), "expected file URL, got {url}");
        assert!(url.contains("LogicRook%20Studio.app/Contents/Resources/handbook/docs/guide/index.html#analysis"), "got {url}");

        // Direct path formatting edge cases (Windows verbatim prefix, Unix path with spaces, dot segments).
        assert_eq!(
            path_to_file_url(Path::new(r"\\?\D:\App Dir\LogicRook\Guide.html"), Some("#system")),
            "file:///D:/App%20Dir/LogicRook/Guide.html#system"
        );
        assert_eq!(
            path_to_file_url(Path::new("/Applications/LogicRook Studio.app/Contents/MacOS/../Resources/Guide.html"), Some("simulation")),
            "file:///Applications/LogicRook%20Studio.app/Contents/Resources/Guide.html#simulation"
        );
        assert_eq!(
            path_to_file_url(Path::new(r"\\?\UNC\server\share\Guide.html"), None),
            "file://server/share/Guide.html"
        );
        // Windows UNC path with chapter fragment must preserve #topic and rewrite to five-slash form
        // so webbrowser 1.2.8 does not drop #fragment.
        let unc_url = path_to_file_url(Path::new(r"\\?\UNC\server\share\handbook\docs\guide\index.html"), Some("analysis"));
        assert_eq!(unc_url, "file://server/share/handbook/docs/guide/index.html#analysis");
        assert_eq!(
            windows_unc_browser_url(&unc_url),
            Some("file://///server/share/handbook/docs/guide/index.html#analysis".into())
        );
        let unc_target = open_target_for_url(unc_url.clone(), Some("analysis"), true);
        assert_eq!(
            unc_target,
            HandbookOpen::WindowsUnc {
                unc_url: "file://///server/share/handbook/docs/guide/index.html#analysis".into(),
                fallback_url: "https://logicrook.dev/guide/#analysis".into(),
            }
        );
        assert_eq!(
            open_target_for_url(unc_url, Some("analysis"), false),
            HandbookOpen::Url("file://server/share/handbook/docs/guide/index.html#analysis".into())
        );
        assert_eq!(
            open_target_for_url("file:///D:/App%20Dir/Guide.html#system".into(), Some("system"), true),
            HandbookOpen::Url("file:///D:/App%20Dir/Guide.html#system".into())
        );
        assert_eq!(windows_unc_browser_url("https://logicrook.dev/guide/#design"), None);
        assert_eq!(
            handbook_open_target(&dir.join("missing_root"), None, Some("delivery"), true),
            HandbookOpen::Url("https://logicrook.dev/guide/#delivery".into())
        );

        // End-to-end dispatch: failed direct Windows UNC launch falls back to online chapter URL (never file://///).
        let ctx = egui::Context::default();
        let mut launched = String::new();
        let out_fallback = ctx.run(egui::RawInput::default(), |ctx| {
            dispatch_handbook_open(ctx, &unc_target, |u| {
                launched = u.to_string();
                false
            });
        });
        assert_eq!(launched, "file://///server/share/handbook/docs/guide/index.html#analysis");
        assert_eq!(
            out_fallback.platform_output.open_url.as_ref().map(|u| u.url.as_str()),
            Some("https://logicrook.dev/guide/#analysis")
        );

        let unc_ok = open_target_for_url(
            "file://server/share/Guide.html".into(),
            None,
            true,
        );
        let out_ok = ctx.run(egui::RawInput::default(), |ctx| {
            dispatch_handbook_open(ctx, &unc_ok, |_| true);
        });
        assert!(out_ok.platform_output.open_url.is_none());

        // End-to-end StudioApp::open_handbook_topic emits the expected egui OpenUrl.
        let mut app_online = StudioApp::with_settings(&ctx, StudioSettings::default());
        app_online.root = dir.join("missing_root");
        let out = ctx.run(egui::RawInput::default(), |ctx| {
            app_online.open_handbook_topic(ctx, "design");
        });
        assert_eq!(
            out.platform_output.open_url.as_ref().map(|u| u.url.as_str()),
            Some("https://logicrook.dev/guide/#design")
        );

        let checkout_dir = dir.join("checkout");
        fs::create_dir_all(checkout_dir.join("docs/guide")).unwrap();
        fs::write(checkout_dir.join("docs/guide/index.html"), "<html></html>").unwrap();
        app_online.root = checkout_dir;
        let out = ctx.run(egui::RawInput::default(), |ctx| {
            app_online.open_handbook_topic(ctx, "system");
        });
        let opened = out.platform_output.open_url.as_ref().map(|u| u.url.as_str()).unwrap_or("");
        assert!(opened.starts_with("file:///") && opened.ends_with("/docs/guide/index.html#system"), "got {opened}");

        // Timing empty state keeps both the ? handbook button and "No timing data" visible in bounds.
        let size = Vec2::new(900.0, 600.0);
        let input = egui::RawInput {
            screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, size)),
            ..Default::default()
        };
        let mut app_timing = StudioApp::with_settings(&ctx, StudioSettings::default());
        let frame = ctx.run(input, |ctx| {
            egui::CentralPanel::default().show(ctx, |ui| app_timing.page_timing(ui, ctx));
        });
        let mut labels = Vec::new();
        fn walk(shape: &egui::Shape, labels: &mut Vec<(String, egui::Rect)>) {
            match shape {
                egui::Shape::Text(t) if !t.galley.text().is_empty() => {
                    labels.push((t.galley.text().to_owned(), t.visual_bounding_rect()));
                }
                egui::Shape::Vec(v) => v.iter().for_each(|s| walk(s, labels)),
                _ => {}
            }
        }
        for s in &frame.shapes {
            walk(&s.shape, &mut labels);
        }
        let help_rect = labels
            .iter()
            .find(|(text, _)| text == icon::QUESTION)
            .map(|(_, r)| *r)
            .expect("Timing empty state must render the ? handbook button");
        let empty_rect = labels
            .iter()
            .find(|(text, _)| text.contains("No timing data"))
            .map(|(_, r)| *r)
            .expect("Timing empty state text must remain visible below the ? header bar");
        assert!(
            help_rect.left() >= 0.0 && help_rect.right() <= size.x + 1.0 && help_rect.top() >= 0.0 && help_rect.bottom() <= size.y + 1.0,
            "? button out of 900x600 viewport: {help_rect:?}"
        );
        assert!(
            empty_rect.left() >= 0.0 && empty_rect.right() <= size.x + 1.0 && empty_rect.top() >= 0.0 && empty_rect.bottom() <= size.y + 1.0,
            "Empty state text out of 900x600 viewport: {empty_rect:?}"
        );
        assert!(help_rect.bottom() < empty_rect.top(), "expected ? header above empty state: {help_rect:?} vs {empty_rect:?}");

        let _ = fs::remove_dir_all(&dir);
    }
}
