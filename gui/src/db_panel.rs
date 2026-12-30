// SPDX-License-Identifier: MPL-2.0
//! Chip databases in the studio: the Settings tab that lists, installs and removes the packs of
//! each family, and the prompt shown when a build needs a family that is not installed.
//! Downloads and installs run on worker threads; the app calls [`DbManager::poll`] every frame.

use crate::chipdb::{self, Family, Location, PackInfo, Phase};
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

/// Re-scan chipdb directories at most once every 5 seconds unless explicitly invalidated.
const LOCATION_CACHE_TTL: Duration = Duration::from_secs(5);

/// How long closing the app waits for cancelled downloads to stop curl and delete their files.
const CLOSE_WAIT: Duration = Duration::from_secs(2);

struct LocationCache {
    bundled: Option<PathBuf>,
    packs: PathBuf,
    entries: [Option<Location>; 4],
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

enum Msg {
    Phase(Family, Phase),
    Done(Option<Family>, Result<Family, String>),
    Index(Result<Vec<PackInfo>, String>),
}

struct Job {
    phase: Phase,
    cancel: Arc<AtomicBool>,
}

/// What happened since the last [`DbManager::poll`], for the app to show.
pub enum DbEvent {
    Installed(Family),
    Removed(Family),
    Failed(Option<Family>, String),
}

pub struct DbManager {
    /// The toolchain's own share folder (a full bundle has every family there).
    pub bundled_share: Option<PathBuf>,
    jobs: HashMap<Family, Job>,
    /// An install from a file, which names its family only once unpacked.
    file_job: bool,
    /// The threads of the installs, to wait for when the app closes.
    workers: Vec<JoinHandle<()>>,
    errors: HashMap<Family, String>,
    index: Option<Result<Vec<PackInfo>, String>>,
    index_loading: bool,
    tx: Sender<Msg>,
    rx: Receiver<Msg>,
    events: Vec<DbEvent>,
    /// The family a blocked build waits for, and the device it is for.
    prompt: Option<(Family, String)>,
    /// Cached per-family location scan to avoid hitting `fs::read_dir` every frame.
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
            file_job: false,
            workers: Vec::new(),
            errors: HashMap::new(),
            index: None,
            index_loading: false,
            tx,
            rx,
            events: Vec::new(),
            prompt: None,
            loc_cache: RefCell::new(None),
        }
    }

    /// Cancels every active chip database download on application exit. A worker needs a moment to
    /// stop curl and delete the partial file, which would otherwise go on without the app.
    pub fn cancel_all(&mut self) {
        for job in self.jobs.values() {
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

    /// Invalidates the cached directory scan so the next `location()` call re-checks disk.
    pub fn invalidate_cache(&self) {
        *self.loc_cache.borrow_mut() = None;
    }

    pub fn location(&self, fam: Family) -> Option<Location> {
        let packs = chipdb::packs_dir();
        let mut cache = self.loc_cache.borrow_mut();
        let fresh = cache.as_ref().is_some_and(|c| {
            c.at.elapsed() < LOCATION_CACHE_TTL
                && c.bundled == self.bundled_share
                && c.packs == packs
        });
        if !fresh {
            let b = self.bundled_share.as_deref();
            let entries = [
                chipdb::locate_in(b, &packs, Family::Ice40),
                chipdb::locate_in(b, &packs, Family::Ecp5),
                chipdb::locate_in(b, &packs, Family::MachXo),
                chipdb::locate_in(b, &packs, Family::Nexus),
            ];
            *cache = Some(LocationCache {
                bundled: self.bundled_share.clone(),
                packs,
                entries,
                at: Instant::now(),
            });
        }
        cache.as_ref().unwrap().entries[family_index(fam)].clone()
    }

    pub fn installed(&self) -> Vec<Family> {
        Family::ALL.into_iter().filter(|f| self.location(*f).is_some()).collect()
    }

    pub fn prompt_open(&self) -> bool {
        self.prompt.is_some()
    }

    pub fn busy(&self) -> bool {
        !self.jobs.is_empty() || self.file_job
    }

    /// Asks for the family a build needs; returns true when it is there and the build can go on.
    pub fn check_for_build(&mut self, flow: &str, device: &str) -> bool {
        let Some(fam) = Family::from_flow(flow) else {
            return true;
        };
        self.invalidate_cache();
        if self.location(fam).is_some() {
            return true;
        }
        self.prompt = Some((fam, device.to_string()));
        false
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
            let _ = tx.send(Msg::Index(chipdb::fetch_index(&base)));
            c.request_repaint();
        });
    }

    fn pack_info(&self, fam: Family) -> Option<&PackInfo> {
        self.index.as_ref()?.as_ref().ok()?.iter().find(|p| p.family == fam)
    }

    pub fn start_download(&mut self, fam: Family, ctx: &egui::Context) {
        if self.jobs.contains_key(&fam) {
            return;
        }
        self.errors.remove(&fam);
        let cancel = Arc::new(AtomicBool::new(false));
        self.jobs.insert(fam, Job { phase: Phase::Downloading(0, self.pack_info(fam).map(|p| p.size).unwrap_or(0)), cancel: cancel.clone() });
        let (tx, c) = (self.tx.clone(), ctx.clone());
        self.start_worker(move || {
            let dest = chipdb::packs_dir();
            let mut last = std::time::Instant::now();
            let mut progress = |ph: Phase| {
                let urgent = !matches!(ph, Phase::Downloading(..));
                if urgent || last.elapsed().as_millis() > 150 {
                    last = std::time::Instant::now();
                    let _ = tx.send(Msg::Phase(fam, ph));
                    c.request_repaint();
                }
            };
            let res = chipdb::install_download(fam, &dest, &cancel, &mut progress).map(|_| fam);
            let _ = tx.send(Msg::Done(Some(fam), res));
            c.request_repaint();
        });
    }

    /// Asks for a pack file and installs it. `expect` is the family the caller needs, if any.
    pub fn start_from_file(&mut self, expect: Option<Family>, ctx: &egui::Context) {
        if self.file_job {
            return;
        }
        let Some(file) = rfd::FileDialog::new()
            .set_title("Install a chip database pack")
            .add_filter("Chip database pack", &["gz", "tgz"])
            .pick_file()
        else {
            return;
        };
        self.file_job = true;
        let (tx, c) = (self.tx.clone(), ctx.clone());
        self.start_worker(move || {
            let res = chipdb::install_archive(&file, &chipdb::packs_dir(), expect);
            let _ = tx.send(Msg::Done(None, res));
            c.request_repaint();
        });
    }

    fn remove(&mut self, fam: Family) {
        match chipdb::remove(&chipdb::packs_dir(), fam) {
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
                    (Some(f), format!("Downloading {}% of {}", (f * 100.0).min(100.0) as u32, chipdb::fmt_size(total)))
                }
                Phase::Downloading(done, _) => (None, format!("Downloading {}", chipdb::fmt_size(done))),
                Phase::Verifying => (None, "Checking download".to_string()),
                Phase::Installing => (None, "Installing".to_string()),
            };
            match frac {
                Some(f) => {
                    theme::bar(ui, f, p.accent, 140.0, 6.0);
                }
                None => theme::spinner(ui, 13.0),
            }
            ui.label(theme::small(text));
            if matches!(job.phase, Phase::Downloading(..)) && theme::icon_button(ui, icon::X, "Cancel download").clicked() {
                cancel = true;
            }
        });
        cancel
    }

    /// The Settings tab.
    pub fn panel(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        let p = pal();
        let can_download = chipdb::download_base().is_some();
        if can_download {
            self.ensure_index(ctx);
        }
        ui.label(theme::muted(
            "Each device family needs its chip database for place & route, bitstreams and the chip and pin views. \
             Install the families you use; once installed they work offline.",
        ));
        ui.add_space(10.0);
        let mut actions: Vec<(Family, &'static str)> = Vec::new();
        egui::Frame::none().stroke(theme::stroke(1.0, p.border)).rounding(8.0).inner_margin(Margin::symmetric(12.0, 4.0)).show(ui, |ui| {
            ui.set_width(ui.available_width());
            for (i, fam) in Family::ALL.into_iter().enumerate() {
                if i > 0 {
                    theme::hline(ui);
                }
                ui.add_space(6.0);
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
                            Some(Location::Bundled(_)) => {
                                theme::status_chip(ui, Status::Pass, "Included").on_hover_text("Part of this installation");
                            }
                            Some(Location::Pack(_)) => {
                                if theme::ghost_button(ui, icon::TRASH, "Remove").clicked() {
                                    actions.push((fam, "remove"));
                                }
                                theme::status_chip(ui, Status::Pass, "Installed");
                            }
                            None => {
                                if can_download {
                                    if theme::primary_button(ui, icon::DOWNLOAD_SIMPLE, "Install").clicked() {
                                        actions.push((fam, "install"));
                                    }
                                    if let Some(info) = self.pack_info(fam) {
                                        ui.label(theme::faint(chipdb::fmt_size(info.size)));
                                    }
                                } else {
                                    ui.label(theme::faint("Not installed"));
                                }
                            }
                        }
                    });
                });
                if let Some(e) = self.errors.get(&fam) {
                    ui.label(RichText::new(capitalize(e)).size(12.0).color(p.danger));
                }
                ui.add_space(6.0);
            }
        });
        for (fam, what) in actions {
            match what {
                "install" => self.start_download(fam, ctx),
                _ => self.remove(fam),
            }
        }
        ui.add_space(10.0);
        ui.horizontal(|ui| {
            ui.add_enabled_ui(!self.file_job, |ui| {
                if theme::button(ui, icon::FILE_ARROW_UP, "Install from file…").on_hover_text("A pack downloaded from the release page (fpgaflow-db-<family>-<version>.tar.gz)").clicked() {
                    self.start_from_file(None, ctx);
                }
            });
            if self.file_job {
                theme::spinner(ui, 13.0);
                ui.label(theme::small("Installing…"));
            }
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                let dir = chipdb::packs_dir();
                if theme::ghost_button(ui, icon::FOLDER_OPEN, "Open folder").on_hover_text(dir.display().to_string()).clicked() {
                    let _ = std::fs::create_dir_all(&dir);
                    open_folder(&dir);
                }
            });
        });
        if !can_download {
            ui.add_space(6.0);
            ui.label(theme::small("This build does not download packs. Get them from the release page and use Install from file."));
        } else if let Some(Err(e)) = &self.index {
            ui.add_space(6.0);
            ui.label(RichText::new(format!("Could not reach the release: {e}")).size(12.0).color(p.warning));
        }
    }

    /// The dialog shown when a build needs a family that is not installed. Returns true when the
    /// family has just been installed and the build should start.
    pub fn prompt_dialog(&mut self, ctx: &egui::Context, installed_now: &[Family]) -> bool {
        let Some((fam, device)) = self.prompt.clone() else {
            return false;
        };
        if installed_now.contains(&fam) {
            self.prompt = None;
            return true;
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
                // while installing only Cancel is offered (it also stops a download)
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
                }
                if theme::button(ui, "", "Cancel").clicked() {
                    action = "cancel";
                }
            });
        });
        match action {
            "download" => self.start_download(fam, ctx),
            "file" => self.start_from_file(Some(fam), ctx),
            "cancel" => open = false,
            _ => {}
        }
        if !open {
            if let Some(j) = self.jobs.get(&fam) {
                j.cancel.store(true, Ordering::Relaxed);
            }
            self.prompt = None;
        }
        false
    }

    /// One line for the home page: which families are ready.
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
}
