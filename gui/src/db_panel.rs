// SPDX-License-Identifier: MPL-2.0
//! Unified Databases & Tool Packs manager in Studio: the Settings tab that lists, installs, links,
//! unlinks and removes both the core Lattice chip database packs and the optional family & tool
//! packs, plus the guided prompt shown when a build, simulation, program or compile action needs a
//! pack that is not yet available.
//! Downloads and archive installs run on worker threads; the app calls [`DbManager::poll`] every frame.

use crate::chipdb::{self, Family, Location, PackInfo, Phase};
use crate::packs::{self, CatalogIndex, PackStatus, ToolPack, ToolPackInfo};
use crate::theme::{self, icon, pal, Status};
use eframe::egui;
use egui::{Align, Layout, Margin, RichText};
use std::cell::RefCell;
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::Arc;
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

/// Re-scan chipdb and optional pack directories at most once every 5 seconds unless invalidated.
const LOCATION_CACHE_TTL: Duration = Duration::from_secs(5);

/// How long closing the app waits for cancelled downloads to stop curl and delete their files.
const CLOSE_WAIT: Duration = Duration::from_secs(2);

struct LocationCache {
    bundled: Option<PathBuf>,
    db_packs: Option<PathBuf>,
    tool_packs: Option<PathBuf>,
    entries: [Option<Location>; 4],
    tool_entries: [PackStatus; 7],
    at: Instant,
}

fn family_index(fam: Family) -> usize {
    match fam {
        Family::Ice40 => 0,
        Family::Ecp5 => 1,
        Family::MachXo => 2,
        Family::Nexus => 3,
    }
}

fn tool_index(pack: ToolPack) -> usize {
    match pack {
        ToolPack::OpenXc7 => 0,
        ToolPack::Gowin => 1,
        ToolPack::CycloneV => 2,
        ToolPack::GateMate => 3,
        ToolPack::Simulators => 4,
        ToolPack::Programmer => 5,
        ToolPack::Riscv => 6,
    }
}

enum Msg {
    Phase(Family, Phase),
    Done(Option<Family>, Result<Family, String>),
    ToolPhase(ToolPack, Phase),
    ToolDone(ToolPack, Result<PathBuf, String>),
    Index(Result<CatalogIndex, String>),
}

struct Job {
    phase: Phase,
    cancel: Arc<AtomicBool>,
}

/// Action to resume automatically once a prompted missing pack becomes available.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum ResumeAction {
    Build,
    Sim,
    Program,
    SystemCompile,
    SystemLoad,
}

/// Result returned by [`DbManager::prompt_dialog`].
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum PromptOutcome {
    None,
    Resume(ResumeAction),
    OpenPackManager(Option<ToolPack>),
}

#[derive(Clone, Debug)]
enum Prompt {
    Database { family: Family, device: String },
    Tool { pack: ToolPack, reason: String, resume: ResumeAction },
}

/// What happened since the last [`DbManager::poll`], for the app to surface as toasts/refreshes.
pub enum DbEvent {
    Installed(Family),
    Removed(Family),
    Failed(Option<Family>, String),
    PackInstalled(ToolPack),
    PackLinked(ToolPack, PathBuf),
    PackUnlinked(ToolPack),
    PackRemoved(ToolPack),
    PackFailed(ToolPack, String),
}

pub struct DbManager {
    /// The toolchain's own share folder (a full bundle has every Lattice family there).
    pub bundled_share: Option<PathBuf>,
    jobs: HashMap<Family, Job>,
    tool_jobs: HashMap<ToolPack, Job>,
    /// An install from a Lattice db file, which names its family only once unpacked.
    file_job: bool,
    /// The threads of active installs, to wait for when the app closes.
    workers: Vec<JoinHandle<()>>,
    errors: HashMap<Family, String>,
    tool_errors: HashMap<ToolPack, String>,
    index: Option<Result<CatalogIndex, String>>,
    index_loading: bool,
    tx: Sender<Msg>,
    rx: Receiver<Msg>,
    events: Vec<DbEvent>,
    /// Active missing-pack prompt shown to unblock a build/sim/program/compile.
    prompt: Option<Prompt>,
    /// Optional pack to highlight and scroll to in the unified Pack Manager panel.
    focused_pack: Option<ToolPack>,
    scroll_to_focused: bool,
    /// Cached per-family and per-pack location scan to avoid hitting the filesystem every frame.
    loc_cache: RefCell<Option<LocationCache>>,
}

fn family_devices(f: Family) -> &'static str {
    match f {
        Family::Ice40 => "iCE40 LP, HX, LM, iCE5LP, UltraLite and UltraPlus",
        Family::Ecp5 => "ECP5 and ECP5-5G",
        Family::MachXo => "MachXO2, MachXO3 and MachXO3D",
        Family::Nexus => "CrossLink-NX (LIFCL) and Certus-NX (LFD2NX)",
    }
}

fn family_flow(f: Family) -> &'static str {
    match f {
        Family::Ice40 => "ice40",
        Family::Ecp5 => "ecp5",
        Family::MachXo => "machxo2",
        Family::Nexus => "nexus",
    }
}

fn capitalize(s: &str) -> String {
    let mut c = s.chars();
    match c.next() {
        Some(f) => f.to_uppercase().collect::<String>() + c.as_str(),
        None => String::new(),
    }
}

/// Opens a folder in the system's file manager off the UI thread.
pub fn open_folder(path: &Path) {
    crate::workspace::open_folder_in_os(path);
}

impl Drop for DbManager {
    fn drop(&mut self) {
        self.cancel_all();
    }
}

impl DbManager {
    pub fn new(bundled_share: Option<PathBuf>) -> Self {
        let (tx, rx) = mpsc::channel();
        DbManager {
            bundled_share,
            jobs: HashMap::new(),
            tool_jobs: HashMap::new(),
            file_job: false,
            workers: Vec::new(),
            errors: HashMap::new(),
            tool_errors: HashMap::new(),
            index: None,
            index_loading: false,
            tx,
            rx,
            events: Vec::new(),
            prompt: None,
            focused_pack: None,
            scroll_to_focused: false,
            loc_cache: RefCell::new(None),
        }
    }

    fn toolchain_root(&self) -> Option<&Path> {
        self.bundled_share.as_deref().and_then(Path::parent)
    }

    fn toolchain_bin(&self) -> Option<PathBuf> {
        self.toolchain_root().map(|r| r.join("bin"))
    }

    /// Cancels every active download on application exit. A worker needs a moment to stop curl
    /// and delete its partial file, which would otherwise go on without the app.
    pub fn cancel_all(&mut self) {
        for job in self.jobs.values() {
            job.cancel.store(true, Ordering::Relaxed);
        }
        for job in self.tool_jobs.values() {
            job.cancel.store(true, Ordering::Relaxed);
        }
        let workers = std::mem::take(&mut self.workers);
        let end = Instant::now() + CLOSE_WAIT;
        while workers.iter().any(|w| !w.is_finished()) && Instant::now() < end {
            std::thread::sleep(Duration::from_millis(20));
        }
    }

    fn start_worker(&mut self, work: impl FnOnce() + Send + 'static) {
        self.workers.retain(|w| !w.is_finished());
        self.workers.push(std::thread::spawn(work));
    }

    /// Invalidates the cached directory scan so the next lookup re-checks disk.
    pub fn invalidate_cache(&self) {
        *self.loc_cache.borrow_mut() = None;
    }

    /// Pre-focuses the Pack Manager on a specific optional pack when opened.
    pub fn focus_pack(&mut self, pack: Option<ToolPack>) {
        self.focused_pack = pack;
        self.scroll_to_focused = pack.is_some();
        self.invalidate_cache();
    }

    fn ensure_cache(&self) {
        let db_packs = chipdb::packs_dir().ok();
        let tool_packs = packs::trusted_packs_root().ok();
        let mut cache = self.loc_cache.borrow_mut();
        let fresh = cache.as_ref().is_some_and(|c| {
            c.at.elapsed() < LOCATION_CACHE_TTL
                && c.bundled == self.bundled_share
                && c.db_packs == db_packs
                && c.tool_packs == tool_packs
        });
        if !fresh {
            let b = self.bundled_share.as_deref();
            let tc_root = self.toolchain_root();
            let loc_for = |fam| match &db_packs {
                Some(p) => chipdb::locate_in(b, p, fam),
                None => b
                    .filter(|bs| chipdb::present_in(bs, fam, true))
                    .map(|bs| Location::Bundled(bs.to_path_buf())),
            };
            let entries = [
                loc_for(Family::Ice40),
                loc_for(Family::Ecp5),
                loc_for(Family::MachXo),
                loc_for(Family::Nexus),
            ];
            let tool_entries = [
                packs::detect_status(ToolPack::OpenXc7, tc_root),
                packs::detect_status(ToolPack::Gowin, tc_root),
                packs::detect_status(ToolPack::CycloneV, tc_root),
                packs::detect_status(ToolPack::GateMate, tc_root),
                packs::detect_status(ToolPack::Simulators, tc_root),
                packs::detect_status(ToolPack::Programmer, tc_root),
                packs::detect_status(ToolPack::Riscv, tc_root),
            ];
            *cache = Some(LocationCache {
                bundled: self.bundled_share.clone(),
                db_packs,
                tool_packs,
                entries,
                tool_entries,
                at: Instant::now(),
            });
        }
    }

    pub fn location(&self, fam: Family) -> Option<Location> {
        self.ensure_cache();
        self.loc_cache.borrow().as_ref().unwrap().entries[family_index(fam)].clone()
    }

    pub fn pack_status(&self, pack: ToolPack) -> PackStatus {
        self.ensure_cache();
        self.loc_cache.borrow().as_ref().unwrap().tool_entries[tool_index(pack)].clone()
    }

    pub fn has_simulator(&self, name: &str) -> bool {
        let bin = self.toolchain_bin();
        packs::resolve_simulator(name, bin.as_deref()).is_some()
    }

    pub fn installed(&self) -> Vec<Family> {
        Family::ALL.into_iter().filter(|f| self.location(*f).is_some()).collect()
    }

    pub fn prompt_open(&self) -> bool {
        self.prompt.is_some()
    }

    pub fn busy(&self) -> bool {
        !self.jobs.is_empty() || !self.tool_jobs.is_empty() || self.file_job
    }

    /// Checks whether the required Lattice chip database or optional family pack is available for
    /// building `flow` (`device`). When missing, opens the guided missing-pack prompt and returns false.
    pub fn check_for_build(&mut self, flow: &str, device: &str) -> bool {
        if let Some(fam) = Family::from_flow(flow) {
            self.invalidate_cache();
            if self.location(fam).is_some() {
                return true;
            }
            self.prompt = Some(Prompt::Database {
                family: fam,
                device: device.to_string(),
            });
            return false;
        }
        if let Some(pack) = ToolPack::from_flow(flow) {
            self.invalidate_cache();
            let mut ready = self.pack_status(pack).is_available();
            // GateMate can also share a linked/installed Gowin OSS CAD Suite when gmpack is present.
            if !ready && pack == ToolPack::GateMate {
                if let Some(gowin_path) = self.pack_status(ToolPack::Gowin).path() {
                    if packs::validate_pack_dir(ToolPack::GateMate, gowin_path).is_ok() {
                        ready = true;
                    }
                }
            }
            if ready {
                return true;
            }
            self.prompt_tool_pack(
                pack,
                format!("Building for {device} requires the {} pack.", pack.label()),
                ResumeAction::Build,
            );
            return false;
        }
        true
    }

    /// Opens the guided prompt for a missing optional pack.
    pub fn prompt_tool_pack(&mut self, pack: ToolPack, reason: impl Into<String>, resume: ResumeAction) {
        self.tool_errors.remove(&pack);
        self.prompt = Some(Prompt::Tool {
            pack,
            reason: reason.into(),
            resume,
        });
    }

    /// Collects worker results. Returns what happened since the last call.
    pub fn poll(&mut self, ctx: &egui::Context) -> Vec<DbEvent> {
        while let Ok(m) = self.rx.try_recv() {
            match m {
                Msg::Phase(f, ph) => {
                    if let Some(j) = self.jobs.get_mut(&f) {
                        j.phase = ph;
                    }
                }
                Msg::Done(asked, res) => {
                    match asked {
                        Some(f) => {
                            self.jobs.remove(&f);
                        }
                        None => self.file_job = false,
                    }
                    match res {
                        Ok(f) => {
                            self.invalidate_cache();
                            self.errors.remove(&f);
                            self.events.push(DbEvent::Installed(f));
                        }
                        Err(e) => {
                            if let Some(f) = asked {
                                if e != "cancelled" {
                                    self.errors.insert(f, e.clone());
                                }
                            }
                            if e != "cancelled" {
                                self.events.push(DbEvent::Failed(asked, e));
                            }
                        }
                    }
                }
                Msg::ToolPhase(pack, ph) => {
                    if let Some(j) = self.tool_jobs.get_mut(&pack) {
                        j.phase = ph;
                    }
                }
                Msg::ToolDone(pack, res) => {
                    self.tool_jobs.remove(&pack);
                    match res {
                        Ok(_) => {
                            self.invalidate_cache();
                            self.tool_errors.remove(&pack);
                            self.events.push(DbEvent::PackInstalled(pack));
                        }
                        Err(e) => {
                            if e != "cancelled" {
                                self.tool_errors.insert(pack, e.clone());
                                self.events.push(DbEvent::PackFailed(pack, e));
                            }
                        }
                    }
                }
                Msg::Index(r) => {
                    self.index_loading = false;
                    self.index = Some(r);
                }
            }
        }
        if self.busy() {
            ctx.request_repaint_after(std::time::Duration::from_millis(200));
        }
        std::mem::take(&mut self.events)
    }

    fn ensure_index(&mut self, ctx: &egui::Context) {
        if self.index.is_some() || self.index_loading {
            return;
        }
        let Some(base) = chipdb::download_base() else {
            return;
        };
        self.index_loading = true;
        let (tx, c) = (self.tx.clone(), ctx.clone());
        std::thread::spawn(move || {
            let _ = tx.send(Msg::Index(packs::fetch_catalog_index(&base)));
            c.request_repaint();
        });
    }

    fn pack_info(&self, fam: Family) -> Option<&PackInfo> {
        self.index.as_ref()?.as_ref().ok()?.database(fam)
    }

    fn tool_pack_info(&self, pack: ToolPack) -> Option<&ToolPackInfo> {
        self.index.as_ref()?.as_ref().ok()?.tool_pack(pack)
    }

    pub fn start_download(&mut self, fam: Family, ctx: &egui::Context) {
        if self.jobs.contains_key(&fam) {
            return;
        }
        self.errors.remove(&fam);
        let cancel = Arc::new(AtomicBool::new(false));
        self.jobs.insert(
            fam,
            Job {
                phase: Phase::Downloading(0, self.pack_info(fam).map(|p| p.size).unwrap_or(0)),
                cancel: cancel.clone(),
            },
        );
        let (tx, c) = (self.tx.clone(), ctx.clone());
        self.start_worker(move || {
            let mut last = Instant::now();
            let mut progress = |ph: Phase| {
                let urgent = !matches!(ph, Phase::Downloading(..));
                if urgent || last.elapsed().as_millis() > 150 {
                    last = Instant::now();
                    let _ = tx.send(Msg::Phase(fam, ph));
                    c.request_repaint();
                }
            };
            let res = chipdb::packs_dir()
                .and_then(|dest| chipdb::install_download(fam, &dest, &cancel, &mut progress))
                .map(|_| fam);
            let _ = tx.send(Msg::Done(Some(fam), res));
            c.request_repaint();
        });
    }

    /// Downloads and installs an optional tool pack when the release manifest provides it.
    pub fn start_tool_download(&mut self, pack: ToolPack, ctx: &egui::Context) {
        if self.tool_jobs.contains_key(&pack) {
            return;
        }
        self.tool_errors.remove(&pack);
        let cancel = Arc::new(AtomicBool::new(false));
        self.tool_jobs.insert(
            pack,
            Job {
                phase: Phase::Downloading(0, self.tool_pack_info(pack).map(|p| p.size).unwrap_or(0)),
                cancel: cancel.clone(),
            },
        );
        let (tx, c) = (self.tx.clone(), ctx.clone());
        self.start_worker(move || {
            let mut last = Instant::now();
            let mut progress = |ph: Phase| {
                let urgent = !matches!(ph, Phase::Downloading(..));
                if urgent || last.elapsed().as_millis() > 150 {
                    last = Instant::now();
                    let _ = tx.send(Msg::ToolPhase(pack, ph));
                    c.request_repaint();
                }
            };
            let res = packs::install_download(pack, &cancel, &mut progress);
            let _ = tx.send(Msg::ToolDone(pack, res));
            c.request_repaint();
        });
    }

    /// Asks for a Lattice chip database pack file and installs it.
    pub fn start_from_file(&mut self, expect: Option<Family>, ctx: &egui::Context) {
        if self.file_job {
            return;
        }
        let Some(file) = rfd::FileDialog::new()
            .set_title("Install a chip database pack")
            .add_filter("Chip database pack", &["gz", "tgz", "tar"])
            .pick_file()
        else {
            return;
        };
        self.file_job = true;
        let (tx, c) = (self.tx.clone(), ctx.clone());
        self.start_worker(move || {
            let res = chipdb::packs_dir()
                .and_then(|dest| chipdb::install_archive(&file, &dest, expect));
            let _ = tx.send(Msg::Done(None, res));
            c.request_repaint();
        });
    }

    /// Asks for an offline `.tar.gz` / `.tar` archive for an optional tool pack and installs it.
    pub fn start_tool_from_file(&mut self, pack: ToolPack, ctx: &egui::Context) {
        if self.tool_jobs.contains_key(&pack) {
            return;
        }
        let Some(file) = rfd::FileDialog::new()
            .set_title(format!("Install {} archive", pack.label()))
            .add_filter("Tool pack archive", &["gz", "tgz", "tar"])
            .pick_file()
        else {
            return;
        };
        self.tool_errors.remove(&pack);
        let cancel = Arc::new(AtomicBool::new(false));
        self.tool_jobs.insert(
            pack,
            Job {
                phase: Phase::Installing,
                cancel,
            },
        );
        let (tx, c) = (self.tx.clone(), ctx.clone());
        self.start_worker(move || {
            let res = packs::install_archive(pack, &file);
            let _ = tx.send(Msg::ToolDone(pack, res));
            c.request_repaint();
        });
    }

    /// Opens a folder picker to link an existing local installation for `pack`.
    /// Returns true if linked successfully.
    pub fn locate_tool_folder(&mut self, pack: ToolPack) -> bool {
        let Some(dir) = rfd::FileDialog::new()
            .set_title(format!("Locate {} folder ({})", pack.label(), pack.expected_summary()))
            .pick_folder()
        else {
            return false;
        };
        match packs::link(pack, &dir) {
            Ok(canonical) => {
                self.invalidate_cache();
                self.tool_errors.remove(&pack);
                self.events.push(DbEvent::PackLinked(pack, canonical));
                true
            }
            Err(e) => {
                self.tool_errors.insert(pack, e.clone());
                self.events.push(DbEvent::PackFailed(pack, e));
                false
            }
        }
    }

    fn unlink_tool(&mut self, pack: ToolPack) {
        match packs::unlink(pack) {
            Ok(_) => {
                self.invalidate_cache();
                self.tool_errors.remove(&pack);
                self.events.push(DbEvent::PackUnlinked(pack));
            }
            Err(e) => {
                self.tool_errors.insert(pack, e.clone());
                self.events.push(DbEvent::PackFailed(pack, e));
            }
        }
    }

    fn remove_tool(&mut self, pack: ToolPack) {
        match packs::remove(pack) {
            Ok(_) => {
                self.invalidate_cache();
                self.tool_errors.remove(&pack);
                self.events.push(DbEvent::PackRemoved(pack));
            }
            Err(e) => {
                self.tool_errors.insert(pack, e.clone());
                self.events.push(DbEvent::PackFailed(pack, e));
            }
        }
    }

    fn remove(&mut self, fam: Family) {
        match chipdb::packs_dir().and_then(|dest| chipdb::remove(&dest, fam)) {
            Ok(()) => {
                self.invalidate_cache();
                self.events.push(DbEvent::Removed(fam));
            }
            Err(e) => self.events.push(DbEvent::Failed(Some(fam), e)),
        }
    }

    fn progress_row(ui: &mut egui::Ui, job: &Job) -> bool {
        let p = pal();
        let mut cancel = false;
        ui.horizontal(|ui| {
            let (frac, text) = match job.phase {
                Phase::Downloading(done, total) if total > 0 => {
                    let f = done as f32 / total as f32;
                    (
                        Some(f),
                        format!(
                            "Downloading {}% of {}",
                            (f * 100.0).min(100.0) as u32,
                            chipdb::fmt_size(total)
                        ),
                    )
                }
                Phase::Downloading(done, _) => (None, format!("Downloading {}", chipdb::fmt_size(done))),
                Phase::Verifying => (None, "Checking download".to_string()),
                Phase::Installing => (None, "Installing".to_string()),
            };
            match frac {
                Some(f) => {
                    theme::bar(ui, f, p.accent, 130.0, 6.0);
                }
                None => theme::spinner(ui, 13.0),
            }
            ui.label(theme::small(text));
            if matches!(job.phase, Phase::Downloading(..))
                && theme::icon_button(ui, icon::X, "Cancel download").clicked()
            {
                cancel = true;
            }
        });
        cancel
    }

    fn pack_status_chip(ui: &mut egui::Ui, st: &PackStatus) {
        let status = match st {
            PackStatus::EnvVar { .. }
            | PackStatus::Bundled(_)
            | PackStatus::Installed(_)
            | PackStatus::Linked(_)
            | PackStatus::OnPath(_) => Status::Pass,
            PackStatus::NotInstalled => Status::Pending,
        };
        theme::status_chip(ui, status, st.badge()).on_hover_text(st.detail());
    }

    /// The unified Settings > "Databases & Packs" tab.
    pub fn panel(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        let p = pal();
        let can_download = chipdb::download_base().is_some();
        if can_download {
            self.ensure_index(ctx);
        }

        let max_h = (ctx.screen_rect().height() - 220.0).clamp(260.0, 520.0);
        egui::ScrollArea::vertical()
            .id_salt("packs_panel_scroll")
            .max_height(max_h)
            .auto_shrink([false, false])
            .show(ui, |ui| {
                ui.set_width(ui.available_width() - 8.0);

                // ---- Section 1: Core Lattice Chip Databases
                ui.horizontal(|ui| {
                    theme::section_label(ui, "Lattice chip databases");
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if let Ok(dir) = chipdb::packs_dir() {
                            if theme::ghost_button(ui, icon::FOLDER_OPEN, "Open folder")
                                .on_hover_text(dir.display().to_string())
                                .clicked()
                            {
                                let _ = std::fs::create_dir_all(&dir);
                                open_folder(&dir);
                            }
                        }
                        ui.add_enabled_ui(!self.file_job, |ui| {
                            if theme::ghost_button(ui, icon::FILE_ARROW_UP, "Install from file…")
                                .on_hover_text("Install a Lattice chip database pack (fpgaflow-db-<family>-<version>.tar.gz)")
                                .clicked()
                            {
                                self.start_from_file(None, ctx);
                            }
                        });
                    });
                });
                ui.label(theme::small(
                    "Required for place & route, bitstreams, and chip/pin views on Lattice iCE40, ECP5, MachXO and Nexus.",
                ));
                ui.add_space(6.0);

                let mut db_actions: Vec<(Family, &'static str)> = Vec::new();
                egui::Frame::none()
                    .stroke(theme::stroke(1.0, p.border))
                    .rounding(8.0)
                    .inner_margin(Margin::symmetric(12.0, 4.0))
                    .show(ui, |ui| {
                        ui.set_width(ui.available_width());
                        for (i, fam) in Family::ALL.into_iter().enumerate() {
                            if i > 0 {
                                theme::hline(ui);
                            }
                            ui.add_space(5.0);
                            ui.horizontal(|ui| {
                                theme::dot(ui, theme::family_color(family_flow(fam)), 4.0);
                                ui.vertical(|ui| {
                                    ui.spacing_mut().item_spacing.y = 1.0;
                                    ui.label(theme::strong(fam.label()));
                                    ui.label(theme::faint(family_devices(fam)));
                                });
                                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                                    let loc = self.location(fam);
                                    if let Some(job) = self.jobs.get(&fam) {
                                        if Self::progress_row(ui, job) {
                                            job.cancel.store(true, Ordering::Relaxed);
                                        }
                                        return;
                                    }
                                    match &loc {
                                        Some(Location::Bundled(path)) => {
                                            theme::status_chip(ui, Status::Pass, "Bundled")
                                                .on_hover_text(format!("Bundled ({})", path.display()));
                                        }
                                        Some(Location::Pack(path)) => {
                                            if theme::ghost_button(ui, icon::TRASH, "Remove").clicked() {
                                                db_actions.push((fam, "remove"));
                                            }
                                            theme::status_chip(ui, Status::Pass, "Installed")
                                                .on_hover_text(path.display().to_string());
                                        }
                                        None => {
                                            if can_download {
                                                if theme::primary_button(ui, icon::DOWNLOAD_SIMPLE, "Install").clicked() {
                                                    db_actions.push((fam, "install"));
                                                }
                                                if let Some(info) = self.pack_info(fam) {
                                                    ui.label(theme::faint(chipdb::fmt_size(info.size)));
                                                }
                                            } else {
                                                theme::status_chip(ui, Status::Pending, "Not installed");
                                            }
                                        }
                                    }
                                });
                            });
                            if let Some(e) = self.errors.get(&fam) {
                                ui.label(RichText::new(capitalize(e)).size(12.0).color(p.danger));
                            }
                            ui.add_space(5.0);
                        }
                    });
                for (fam, what) in db_actions {
                    match what {
                        "install" => self.start_download(fam, ctx),
                        _ => self.remove(fam),
                    }
                }
                if self.file_job {
                    ui.add_space(4.0);
                    ui.horizontal(|ui| {
                        theme::spinner(ui, 13.0);
                        ui.label(theme::small("Installing chip database archive…"));
                    });
                }

                ui.add_space(14.0);

                // ---- Section 2: Optional Families & Tool Packs
                ui.horizontal(|ui| {
                    theme::section_label(ui, "Optional families & tool packs");
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if let Ok(dir) = packs::trusted_packs_root() {
                            if theme::ghost_button(ui, icon::FOLDER_OPEN, "Open packs folder")
                                .on_hover_text(dir.display().to_string())
                                .clicked()
                            {
                                let _ = std::fs::create_dir_all(&dir);
                                open_folder(&dir);
                            }
                        }
                        if theme::ghost_button(ui, icon::ARROWS_CLOCKWISE, "Rescan").clicked() {
                            self.invalidate_cache();
                        }
                    });
                });
                ui.label(theme::small(
                    "Install an archive, link a local installation folder, or use tools on your PATH. Environment variables take priority.",
                ));
                ui.add_space(6.0);

                let mut tool_actions: Vec<(ToolPack, &'static str)> = Vec::new();
                let tc_bin = self.toolchain_bin();

                for pack in ToolPack::ALL {
                    let focused = self.focused_pack == Some(pack);
                    let st = self.pack_status(pack);
                    let manifest_info = self.tool_pack_info(pack).cloned();
                    let row_frame = egui::Frame::none()
                        .fill(if focused { p.accent_soft } else { p.surface })
                        .stroke(theme::stroke(1.0, if focused { p.accent } else { p.border }))
                        .rounding(8.0)
                        .inner_margin(Margin::symmetric(12.0, 8.0));
                    let resp = row_frame
                        .show(ui, |ui| {
                            ui.set_width(ui.available_width());
                            ui.horizontal(|ui| {
                                theme::dot(ui, theme::family_color(pack.flow_color_key()), 4.0);
                                ui.label(theme::strong(pack.label()));
                                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                                    Self::pack_status_chip(ui, &st);
                                });
                            });
                            ui.label(theme::faint(pack.description()));
                            if pack == ToolPack::Simulators && st.is_available() {
                                ui.label(theme::small(packs::simulators_detail(tc_bin.as_deref())));
                            } else if let Some(path) = st.path() {
                                ui.add(egui::Label::new(theme::faint(path.display().to_string())).truncate())
                                    .on_hover_text(st.detail());
                            }
                            ui.add_space(4.0);
                            if let Some(job) = self.tool_jobs.get(&pack) {
                                if Self::progress_row(ui, job) {
                                    job.cancel.store(true, Ordering::Relaxed);
                                }
                            } else {
                                ui.horizontal_wrapped(|ui| {
                                    if let Some(info) = &manifest_info {
                                        if !matches!(st, PackStatus::Installed(_) | PackStatus::Linked(_)) {
                                            let lbl = if info.size > 0 {
                                                format!("Install ({})", chipdb::fmt_size(info.size))
                                            } else {
                                                "Install".to_string()
                                            };
                                            if theme::primary_button(ui, icon::DOWNLOAD_SIMPLE, &lbl).clicked() {
                                                tool_actions.push((pack, "download"));
                                            }
                                        }
                                    }
                                    if theme::button(ui, icon::FOLDER_OPEN, "Locate folder…")
                                        .on_hover_text(format!("Link an existing folder containing {}", pack.expected_summary()))
                                        .clicked()
                                    {
                                        tool_actions.push((pack, "locate"));
                                    }
                                    if theme::button(ui, icon::FILE_ARROW_UP, "Install from file…")
                                        .on_hover_text(format!("Unpack a verified .tar.gz archive for {}", pack.label()))
                                        .clicked()
                                    {
                                        tool_actions.push((pack, "file"));
                                    }
                                    match &st {
                                        PackStatus::Installed(_) => {
                                            if theme::ghost_button(ui, icon::TRASH, "Remove").clicked() {
                                                tool_actions.push((pack, "remove"));
                                            }
                                        }
                                        PackStatus::Linked(_) => {
                                            if theme::ghost_button(ui, icon::X, "Unlink")
                                                .on_hover_text("Remove the link without deleting files in your folder")
                                                .clicked()
                                            {
                                                tool_actions.push((pack, "unlink"));
                                            }
                                        }
                                        _ => {}
                                    }
                                });
                            }
                            if let Some(e) = self.tool_errors.get(&pack) {
                                ui.add_space(3.0);
                                ui.label(RichText::new(capitalize(e)).size(12.0).color(p.danger));
                            }
                        })
                        .response;
                    if focused && self.scroll_to_focused {
                        resp.scroll_to_me(Some(Align::Center));
                        self.scroll_to_focused = false;
                    }
                    ui.add_space(6.0);
                }

                for (pack, what) in tool_actions {
                    match what {
                        "download" => self.start_tool_download(pack, ctx),
                        "file" => self.start_tool_from_file(pack, ctx),
                        "locate" => {
                            self.locate_tool_folder(pack);
                        }
                        "unlink" => self.unlink_tool(pack),
                        "remove" => self.remove_tool(pack),
                        _ => {}
                    }
                }

                if !can_download {
                    ui.add_space(4.0);
                    ui.label(theme::small(
                        "Direct downloads are not configured in this build. Use Locate folder or Install from file, or set FPGAFLOW_DB_URL.",
                    ));
                } else if let Some(Err(e)) = &self.index {
                    ui.add_space(4.0);
                    ui.label(RichText::new(format!("Could not reach the release manifest: {e}")).size(12.0).color(p.warning));
                }
            });
    }

    /// Guided dialog shown when a build, simulation, program or compile needs a missing database
    /// or optional pack.
    pub fn prompt_dialog(
        &mut self,
        ctx: &egui::Context,
        installed_dbs: &[Family],
        ready_packs: &[ToolPack],
    ) -> PromptOutcome {
        let Some(prompt) = self.prompt.clone() else {
            return PromptOutcome::None;
        };
        match prompt {
            Prompt::Database { family: fam, device } => {
                if installed_dbs.contains(&fam) {
                    self.prompt = None;
                    return PromptOutcome::Resume(ResumeAction::Build);
                }
                let can_download = chipdb::download_base().is_some();
                if can_download {
                    self.ensure_index(ctx);
                }
                let mut open = true;
                let mut action = "";
                theme::modal(ctx, "db_prompt", "Chip database needed", 520.0, &mut open, |ui| {
                    let p = pal();
                    ui.label(RichText::new(format!("Building for {device} needs the {} chip database.", fam.label())).color(p.text));
                    ui.add_space(4.0);
                    let size = self.pack_info(fam).map(|i| format!(" ({} download)", chipdb::fmt_size(i.size))).unwrap_or_default();
                    ui.label(theme::muted(if can_download {
                        format!("It is installed once{size} and then works offline. The build starts when it is ready.")
                    } else {
                        "Install it from the pack file on the release page (fpgaflow-db-".to_string() + fam.id() + "-<version>.tar.gz). The build starts when it is ready."
                    }));
                    if let Some(job) = self.jobs.get(&fam) {
                        ui.add_space(12.0);
                        if Self::progress_row(ui, job) {
                            job.cancel.store(true, Ordering::Relaxed);
                        }
                    } else if self.file_job {
                        ui.add_space(12.0);
                        ui.horizontal(|ui| {
                            theme::spinner(ui, 13.0);
                            ui.label(theme::small("Installing…"));
                        });
                    }
                    if let Some(e) = self.errors.get(&fam) {
                        ui.add_space(8.0);
                        ui.label(RichText::new(capitalize(e)).size(12.0).color(p.danger));
                    }
                    let busy = self.jobs.contains_key(&fam) || self.file_job;
                    theme::dialog_footer(ui, |ui| {
                        if !busy {
                            if can_download && theme::primary_button(ui, icon::DOWNLOAD_SIMPLE, "Download and install").clicked() {
                                action = "download";
                            }
                            let file_btn = if can_download {
                                theme::button(ui, icon::FILE_ARROW_UP, "Install from file…")
                            } else {
                                theme::primary_button(ui, icon::FILE_ARROW_UP, "Install from file…")
                            };
                            if file_btn.clicked() {
                                action = "file";
                            }
                            if theme::ghost_button(ui, icon::DATABASE, "Open Pack Manager").clicked() {
                                action = "manager";
                            }
                        }
                        if theme::button(ui, "", "Cancel").clicked() {
                            action = "cancel";
                        }
                    });
                });
                match action {
                    "download" => self.start_download(fam, ctx),
                    "file" => self.start_from_file(Some(fam), ctx),
                    "manager" => {
                        self.prompt = None;
                        return PromptOutcome::OpenPackManager(None);
                    }
                    "cancel" => open = false,
                    _ => {}
                }
                if !open {
                    if let Some(j) = self.jobs.get(&fam) {
                        j.cancel.store(true, Ordering::Relaxed);
                    }
                    self.prompt = None;
                }
                PromptOutcome::None
            }
            Prompt::Tool { pack, reason, resume } => {
                if ready_packs.contains(&pack) {
                    self.prompt = None;
                    return PromptOutcome::Resume(resume);
                }
                let can_download = chipdb::download_base().is_some();
                if can_download {
                    self.ensure_index(ctx);
                }
                let manifest_info = self.tool_pack_info(pack).cloned();
                let mut open = true;
                let mut action = "";
                theme::modal(ctx, "pack_prompt", "Tool pack needed", 560.0, &mut open, |ui| {
                    let p = pal();
                    ui.label(RichText::new(&reason).color(p.text));
                    ui.add_space(4.0);
                    ui.label(theme::muted(format!(
                        "Locate an existing folder containing {}, install a verified .tar.gz archive, or open the Pack Manager.",
                        pack.expected_summary()
                    )));
                    if let Some(job) = self.tool_jobs.get(&pack) {
                        ui.add_space(12.0);
                        if Self::progress_row(ui, job) {
                            job.cancel.store(true, Ordering::Relaxed);
                        }
                    }
                    if let Some(e) = self.tool_errors.get(&pack) {
                        ui.add_space(8.0);
                        ui.label(RichText::new(capitalize(e)).size(12.0).color(p.danger));
                    }
                    let busy = self.tool_jobs.contains_key(&pack);
                    theme::dialog_footer(ui, |ui| {
                        if !busy {
                            if let Some(info) = &manifest_info {
                                let lbl = if info.size > 0 {
                                    format!("Download ({})", chipdb::fmt_size(info.size))
                                } else {
                                    "Download and install".to_string()
                                };
                                if theme::primary_button(ui, icon::DOWNLOAD_SIMPLE, &lbl).clicked() {
                                    action = "download";
                                }
                            }
                            let locate_btn = if manifest_info.is_none() {
                                theme::primary_button(ui, icon::FOLDER_OPEN, "Locate folder…")
                            } else {
                                theme::button(ui, icon::FOLDER_OPEN, "Locate folder…")
                            };
                            if locate_btn.clicked() {
                                action = "locate";
                            }
                            if theme::button(ui, icon::FILE_ARROW_UP, "Install from file…").clicked() {
                                action = "file";
                            }
                            if theme::ghost_button(ui, icon::DATABASE, "Open Pack Manager").clicked() {
                                action = "manager";
                            }
                        }
                        if theme::button(ui, "", "Cancel").clicked() {
                            action = "cancel";
                        }
                    });
                });
                match action {
                    "download" => self.start_tool_download(pack, ctx),
                    "file" => self.start_tool_from_file(pack, ctx),
                    "locate" => {
                        if self.locate_tool_folder(pack) {
                            self.prompt = None;
                            return PromptOutcome::Resume(resume);
                        }
                    }
                    "manager" => {
                        self.prompt = None;
                        return PromptOutcome::OpenPackManager(Some(pack));
                    }
                    "cancel" => open = false,
                    _ => {}
                }
                if !open {
                    if let Some(j) = self.tool_jobs.get(&pack) {
                        j.cancel.store(true, Ordering::Relaxed);
                    }
                    self.prompt = None;
                }
                PromptOutcome::None
            }
        }
    }

    /// One line for the home page: which Lattice families are ready.
    pub fn summary(&self) -> (Vec<Family>, Vec<Family>) {
        Family::ALL.into_iter().partition(|f| self.location(*f).is_some())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn location_scan_is_cached_and_invalidated_on_demand() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_db_panel_cache_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        let mgr = DbManager::new(Some(dir.clone()));
        // This computer may have the iCE40 pack installed; the bundled folder comes first either way.
        let before = mgr.location(Family::Ice40);
        assert_ne!(before, Some(Location::Bundled(dir.clone())));
        // Create bundled icebox on disk after caching: the cached result stays until invalidated.
        fs::create_dir_all(dir.join("icebox")).unwrap();
        assert_eq!(mgr.location(Family::Ice40), before);
        mgr.invalidate_cache();
        assert_eq!(mgr.location(Family::Ice40), Some(Location::Bundled(dir.clone())));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn closing_waits_for_a_cancelled_download_but_not_forever() {
        let mut mgr = DbManager::new(None);
        let (cancel, cleaned) = (Arc::new(AtomicBool::new(false)), Arc::new(AtomicBool::new(false)));
        mgr.jobs.insert(Family::Nexus, Job { phase: Phase::Verifying, cancel: cancel.clone() });
        let done = cleaned.clone();
        mgr.start_worker(move || {
            while !cancel.load(Ordering::Relaxed) {
                std::thread::sleep(Duration::from_millis(5));
            }
            std::thread::sleep(Duration::from_millis(200)); // stops curl, deletes the file
            done.store(true, Ordering::Relaxed);
        });
        drop(mgr);
        assert!(cleaned.load(Ordering::Relaxed));

        // An install that cannot be cancelled does not keep the app open.
        let mut mgr = DbManager::new(None);
        mgr.start_worker(|| std::thread::sleep(Duration::from_secs(30)));
        let start = Instant::now();
        mgr.cancel_all();
        assert!(start.elapsed() >= CLOSE_WAIT);
        // closing calls this more than once
        mgr.cancel_all();
        drop(mgr);
        assert!(start.elapsed() < CLOSE_WAIT * 3);
    }

    #[test]
    fn guided_tool_prompt_resumes_when_pack_arrives_and_tracks_focus() {
        let ctx = egui::Context::default();
        let mut mgr = DbManager::new(None);
        assert!(!mgr.prompt_open());
        mgr.prompt_tool_pack(ToolPack::OpenXc7, "Needs OpenXC7", ResumeAction::Build);
        assert!(mgr.prompt_open());
        assert_eq!(
            mgr.prompt_dialog(&ctx, &[], &[ToolPack::OpenXc7]),
            PromptOutcome::Resume(ResumeAction::Build)
        );
        assert!(!mgr.prompt_open());

        mgr.prompt_tool_pack(ToolPack::Riscv, "Needs RISC-V compiler", ResumeAction::SystemLoad);
        assert_eq!(
            mgr.prompt_dialog(&ctx, &[], &[ToolPack::Riscv]),
            PromptOutcome::Resume(ResumeAction::SystemLoad)
        );
        assert!(!mgr.prompt_open());

        mgr.focus_pack(Some(ToolPack::Riscv));
        assert_eq!(mgr.focused_pack, Some(ToolPack::Riscv));
        assert!(mgr.scroll_to_focused);
    }
}
