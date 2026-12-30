// SPDX-License-Identifier: MPL-2.0
//! The Analyzer page: choose signals, build a debug image, arm it and look at the capture.
//! Tools and ports run on other threads. The page only polls channels.
use super::connection::{finished, Click, Connection, SessionState, Target, NO_TOOLS};
use super::*;
use fpgaflow_studio::scope::client::{check_image, Command, Event, NO_ANALYZER, OTHER_PROJECT};
use fpgaflow_studio::scope::instrument::check_family;
use fpgaflow_studio::scope::protocol::Capture;
use fpgaflow_studio::scope::settings::{Probe, Settings, MAP_DIR, MAX_PROBES, SETTINGS_FILE};
use fpgaflow_studio::scope::signals::{Design, Signal};
use fpgaflow_studio::system::SystemEvent;
use std::collections::{BTreeMap, HashSet};

#[path = "scope_ui/setup.rs"]
mod setup;

/// One letter per bit, highest first. A number without `x` is compared as a whole. With `x`,
/// bits that are not written are ignored.
pub(super) fn parse_trigger(text: &str, width: u32) -> Result<String, String> {
    let text = text.trim().replace('_', "").to_ascii_lowercase();
    if text.is_empty() {
        return Ok("x".repeat(width as usize));
    }
    let help = || Err("Enter a value such as 0x1F, 0b01x or 31. x ignores a bit.".to_string());
    let (digits, size) = match (text.strip_prefix("0x"), text.strip_prefix("0b")) {
        (Some(hex), _) => (hex.to_string(), 4),
        (_, Some(binary)) => (binary.to_string(), 1),
        _ => match text.parse::<u64>() {
            Ok(value) if text.bytes().all(|b| b.is_ascii_digit()) => (format!("{value:b}"), 1),
            _ => return help(),
        },
    };
    let mut bits = String::new();
    for digit in digits.chars() {
        match digit.to_digit(1 << size) {
            Some(value) => bits += &format!("{value:0size$b}"),
            None if digit == 'x' => bits += &"x".repeat(size),
            None => return help(),
        }
    }
    if bits.is_empty() {
        return help();
    }
    let width = width as usize;
    let extra = bits.len().saturating_sub(width);
    if bits[..extra].contains('1') {
        return Err(format!("The value does not fit in {width} bits."));
    }
    let fill = if bits.contains('x') { "x" } else { "0" };
    Ok(fill.repeat(width.saturating_sub(bits.len())) + &bits[extra..])
}

/// The shortest text that `parse_trigger` turns into the same letters.
pub(super) fn format_trigger(letters: &str) -> String {
    if letters.bytes().all(|b| b == b'x') {
        return String::new();
    }
    let width = letters.len();
    let fill = if letters.starts_with('x') { "x" } else { "0" };
    let padded = fill.repeat(width.next_multiple_of(4) - width) + letters;
    let hex: Option<String> = padded.as_bytes().chunks(4).map(|nibble| {
        let nibble = std::str::from_utf8(nibble).ok()?;
        if nibble == "xxxx" {
            return Some('x');
        }
        char::from_digit(u32::from_str_radix(nibble, 2).ok()?, 16).map(|c| c.to_ascii_uppercase())
    }).collect();
    hex.map(|h| format!("0x{h}"))
        .filter(|h| parse_trigger(h, width as u32).as_deref() == Ok(letters))
        .unwrap_or_else(|| format!("0b{letters}"))
}

struct Listing {
    result: Receiver<Result<Design, String>>,
    cancel: Arc<AtomicBool>,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum View {
    Setup,
    Capture,
}

/// What the page asks the application to do.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Request {
    ListSignals,
    Build,
    Connect,
    ShowBoard,
    Program,
    Help,
}

pub(super) struct Analyzer {
    dir: PathBuf,
    pub settings: Settings,
    /// Trigger as typed, one per probe.
    triggers: Vec<String>,
    /// The settings file could not be read, so it must not be overwritten.
    unreadable: Option<String>,
    changed: bool,

    design: Option<Design>,
    listing: Option<Listing>,
    list_error: String,
    search: String,
    /// Scopes that differ from their initial state.
    toggled: HashSet<String>,
    rows: Vec<setup::Row>,
    rows_key: Option<String>,

    message: Option<(Status, String)>,

    building: bool,
    build_error: String,
    conflict: bool,
    image: Option<core::ScopeBuild>,

    view: View,
    pub viewer: WaveformViewer,
    captures: u32,
}

impl Default for Analyzer {
    fn default() -> Self {
        Self {
            dir: PathBuf::new(),
            settings: Settings {
                version: 1,
                board: None,
                pins: None,
                clock: String::new(),
                clock_hz: 0,
                depth: 1024,
                pre: 256,
                take_uart: false,
                probes: Vec::new(),
            },
            triggers: Vec::new(),
            unreadable: None,
            changed: false,
            design: None,
            listing: None,
            list_error: String::new(),
            search: String::new(),
            toggled: HashSet::new(),
            rows: Vec::new(),
            rows_key: None,
            message: None,
            building: false,
            build_error: String::new(),
            conflict: false,
            image: None,
            view: View::Setup,
            viewer: WaveformViewer::default(),
            captures: 0,
        }
    }
}

impl Drop for Analyzer {
    fn drop(&mut self) {
        self.cancel_listing();
    }
}

// ---- Settings and probes

impl Analyzer {
    /// Starts over with the settings of another project.
    pub fn open(&mut self, dir: &Path) {
        *self = Self::default();
        self.dir = dir.into();
        if dir.join(SETTINGS_FILE).exists() {
            match Settings::load(dir) {
                Ok(settings) => {
                    self.triggers = settings.probes.iter().map(|p| format_trigger(&p.trigger)).collect();
                    self.settings = settings;
                }
                Err(e) => self.unreadable = Some(e),
            }
        } else if let Ok(system) = fpgaflow_studio::system::System::load(dir) {
            self.settings.board = Some(system.board);
        }
    }

    fn cancel_listing(&mut self) {
        if let Some(listing) = self.listing.take() {
            listing.cancel.store(true, Ordering::Relaxed);
        }
    }

    /// The sources changed, so the list must be read again when the page is next shown.
    pub fn sources_changed(&mut self) {
        self.cancel_listing();
        self.design = None;
        self.list_error.clear();
    }

    #[cfg(test)]
    pub fn design(&self) -> Option<&Design> {
        self.design.as_ref()
    }

    pub fn set_design(&mut self, design: Design) {
        if self.settings.clock.is_empty() {
            // The clock that drives most signals is the likely choice.
            let mut uses: BTreeMap<&str, usize> = BTreeMap::new();
            for clock in design.signals.iter().filter_map(|s| s.clock.as_deref()) {
                *uses.entry(clock).or_default() += 1;
            }
            if let Some((clock, _)) = uses.into_iter().max_by_key(|(_, n)| *n) {
                self.settings.clock = clock.into();
            }
        }
        self.design = Some(design);
        self.rows_key = None;
        if self.settings.clock_hz == 0 {
            self.board_clock();
        }
    }

    /// The frequency is filled in only when the capture clock is the board's clock input.
    fn board_clock(&mut self) {
        let id = self.settings.board.as_deref();
        let Some(board) = workspace::BOARD_PRESETS.iter().find(|b| Some(b.id) == id) else { return };
        let Some(file) = workspace::find_constraints_file(&self.dir) else { return };
        let Ok(text) = fs::read_to_string(self.dir.join(&file)) else { return };
        let pins = engine::parse_constraints_text(file.rsplit('.').next().unwrap_or_default(), &text).pins;
        let clock = &self.settings.clock;
        let input = self.design.as_ref().is_some_and(|d| d.ports.iter().any(|p| p.name == *clock && p.direction == "input"));
        let pin = pins.get(clock).or_else(|| pins.get(&format!("{clock}[0]")));
        if input && pin.is_some_and(|p| p.eq_ignore_ascii_case(board.clk_pin)) {
            self.settings.clock_hz = (board.clk_mhz * 1e6).round() as u64;
        }
    }

    pub fn count(&self) -> String {
        format!("{} of {MAX_PROBES}", self.settings.width())
    }

    fn left(&self) -> u32 {
        MAX_PROBES.saturating_sub(self.settings.width())
    }

    /// Adds a probe, or as many low bits of it as still fit.
    pub fn add(&mut self, signal: &Signal) -> bool {
        let width = signal.width.min(self.left());
        if width == 0 || self.settings.probes.iter().any(|p| p.name == signal.name) {
            return false;
        }
        let span = width as i64 - 1;
        let msb = if signal.msb >= signal.lsb { signal.lsb + span } else { signal.lsb - span };
        let trigger = "x".repeat(width as usize);
        self.settings.probes.push(Probe { name: signal.name.clone(), msb, lsb: signal.lsb, trigger });
        self.triggers.push(String::new());
        self.changed = true;
        true
    }

    pub fn remove(&mut self, index: usize) {
        self.settings.probes.remove(index);
        self.triggers.remove(index);
        self.changed = true;
    }

    /// Ignores a range that needs more bits than are left.
    pub fn set_range(&mut self, index: usize, msb: i64, lsb: i64) {
        let left = self.left();
        let probe = &mut self.settings.probes[index];
        let width = msb.abs_diff(lsb) + 1;
        if width > (left + probe.width()) as u64 {
            return;
        }
        (probe.msb, probe.lsb) = (msb, lsb);
        // The old value may not fit, and an edge needs a single bit.
        probe.trigger = "x".repeat(width as usize);
        self.triggers[index].clear();
        self.changed = true;
    }

    /// Text that is not valid stays in the field and blocks the next run.
    pub fn set_trigger(&mut self, index: usize, text: &str) {
        self.triggers[index] = text.into();
        let probe = &mut self.settings.probes[index];
        let letters = if probe.width() == 1 { Ok(text.to_string()) } else { parse_trigger(text, probe.width()) };
        if let Ok(letters) = letters {
            probe.trigger = letters;
            self.changed = true;
        }
    }

    fn trigger_error(&self) -> Option<String> {
        self.settings.probes.iter().zip(&self.triggers).filter(|(p, _)| p.width() > 1)
            .find_map(|(p, text)| parse_trigger(text, p.width()).err().map(|e| format!("Trigger of {}: {e}", p.name)))
    }

    /// Why the settings cannot be used yet.
    fn incomplete(&self) -> Option<String> {
        if let Some(e) = &self.unreadable {
            return Some(e.clone());
        }
        if self.settings.probes.is_empty() {
            return Some("Choose signals first.".into());
        }
        if self.settings.clock.is_empty() {
            return Some("Choose the capture clock.".into());
        }
        if self.settings.clock_hz == 0 {
            return Some("Enter the real frequency of the capture clock.".into());
        }
        self.trigger_error().or_else(|| self.settings.validate().err())
    }

    /// Why a debug build for a real board cannot start.
    fn build_blocked(&self) -> Option<String> {
        self.incomplete()
            .or_else(|| self.settings.pins().err())
            .or_else(|| self.settings.clks_per_bit().err())
    }

    /// Keeps the file that the command line also uses in step with the page.
    fn autosave(&mut self) {
        if self.changed && self.incomplete().is_none() {
            self.changed = false;
            if let Err(e) = self.settings.save(&self.dir) {
                self.message = Some((Status::Fail, e));
            }
        }
    }
}

// ---- Debug builds

impl Analyzer {
    pub fn start_build(&mut self) {
        self.building = true;
        self.build_error.clear();
        self.conflict = false;
        self.image = None;
    }

    pub fn build_log(&mut self, line: &str) {
        if let Some(why) = line.strip_prefix("Error: ").filter(|_| self.building) {
            self.build_error = why.into();
            self.conflict = why.contains("(take_uart)");
        }
    }

    pub fn finish_build(&mut self, code: i32, report: Option<&BuildReport>) {
        if !std::mem::take(&mut self.building) {
            // A normal build replaces the debug image.
            self.image = None;
            return;
        }
        self.image = report.filter(|r| r.build_ok).and_then(|r| r.scope.clone());
        if self.image.is_none() && self.build_error.is_empty() && code != core::EXIT_CANCELLED {
            self.build_error = "The debug build failed. See the output log.".into();
        }
    }
}

// ---- Connection and captures

impl Analyzer {
    /// Why Arm is disabled.
    pub fn blocked(&self, link: &Connection) -> Option<String> {
        let Some(state) = link.state() else { return Some("Connect to a board first.".into()) };
        if state == SessionState::Connecting {
            return Some("Connecting…".into());
        }
        let Some(map) = link.map() else { return Some(OTHER_PROJECT.into()) };
        if let Some(why) = self.incomplete() {
            return Some(why);
        }
        check_image(map, &self.settings).err().map(|_| match link.target {
            Target::Virtual => "Connect again to use the new probes.".into(),
            Target::Serial(_) => "Make a debug build to use the new probes. Load it, then connect again.".into(),
        })
    }

    pub fn forget_message(&mut self) {
        self.message = None;
    }

    fn send(&mut self, link: &mut Connection, command: Command, state: SessionState) {
        link.send(command, state);
        self.message = None;
    }

    /// Takes the signal list from its worker thread.
    pub fn poll(&mut self) {
        if let Some(result) = self.listing.as_ref().and_then(|l| finished(&l.result)) {
            self.listing = None;
            match result {
                Ok(design) => self.set_design(design),
                Err(e) => self.list_error = e,
            }
        }
    }

    pub fn event(&mut self, event: Event) {
        match event {
            Event::Captured(capture) => self.show_capture(&capture),
            Event::Failed(e) => self.message = Some((Status::Fail, e)),
            _ => {}
        }
    }

    /// The identity of an analyzer comes first. If a system answers alone, there is none.
    pub fn system_event(&mut self, event: &SystemEvent, link: &mut Connection) {
        if matches!(event, SystemEvent::Connected(_)) && link.state() == Some(SessionState::Connecting) {
            link.no_analyzer();
            self.message = Some((Status::Warn, match link.target {
                Target::Virtual => VIRTUAL_WITHOUT.into(),
                Target::Serial(_) => NO_ANALYZER.into(),
            }));
        }
    }

    fn show_capture(&mut self, capture: &Capture) {
        let start = if capture.forced { "Started by hand" } else { "Trigger" };
        let text = format!("Captured {} samples. {start} at sample {}.", capture.samples.len(), capture.trigger);
        self.message = Some(match self.save_capture(capture) {
            Ok(path) => {
                self.viewer.load_capture(&path);
                self.view = View::Capture;
                (Status::Pass, text)
            }
            Err(e) => (Status::Fail, e),
        });
    }

    fn save_capture(&mut self, capture: &Capture) -> Result<PathBuf, String> {
        use std::io::Write;
        let dir = self.dir.join(MAP_DIR).join("captures");
        let fail = |e: std::io::Error| format!("Cannot save the capture in {}: {e}", dir.display());
        fs::create_dir_all(&dir).map_err(fail)?;
        let now = workspace::now_secs();
        let minute: String = workspace::format_utc_compact(now).chars().filter(char::is_ascii_digit).collect();
        loop {
            self.captures += 1;
            let path = dir.join(format!("{minute}{:02}-{}.ffs", now % 60, self.captures));
            match fs::OpenOptions::new().write(true).create_new(true).open(&path) {
                Ok(mut file) => return file.write_all(&capture.to_ffs()).map(|_| path).map_err(fail),
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {}
                Err(e) => return Err(fail(e)),
            }
        }
    }

}

// ---- Application

impl StudioApp {
    pub(super) fn poll_analyzer(&mut self, ctx: &egui::Context) {
        self.analyzer.poll();
        self.poll_connection(ctx);
    }

    fn list_signals(&mut self, ctx: &egui::Context) {
        let Some(dir) = self.project_dir() else { return };
        self.analyzer.sources_changed();
        if let Err(e) = check_family(&self.flow()) {
            self.analyzer.list_error = e;
            return;
        }
        let Some(tc) = engine::NativeToolchain::detect(&self.root) else {
            self.analyzer.list_error = NO_TOOLS.into();
            return;
        };
        let request = self.tool_request(dir, None);
        let (tx, result) = mpsc::channel();
        let cancel = Arc::new(AtomicBool::new(false));
        self.analyzer.listing = Some(Listing { result, cancel: cancel.clone() });
        let (devices, ctx) = (self.devices.clone(), ctx.clone());
        std::thread::spawn(move || {
            let _ = tx.send(engine::list_signals(&tc, &devices, &request, &cancel));
            ctx.request_repaint();
        });
    }

    fn connect_analyzer(&mut self, ctx: &egui::Context) {
        let virtual_board = self.connection.target == Target::Virtual;
        if let Some(why) = self.analyzer.incomplete().filter(|_| virtual_board) {
            self.disconnect();
            self.analyzer.message = Some((Status::Warn, why));
            return;
        }
        self.connect(Some(self.analyzer.settings.clone()), ctx);
    }

    pub(super) fn page_analyzer(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        if self.project.is_none() {
            theme::empty_state(ui, icon::PULSE, "Open a project", "The analyzer records signals inside a running design.", None);
            return;
        }
        let device = self.current_device_row().map(|d| d.device.clone()).unwrap_or_default();
        let a = &mut self.analyzer;
        let mut requests = Vec::new();
        if a.design.is_none() && a.listing.is_none() && a.list_error.is_empty() {
            requests.push(Request::ListSignals);
        }
        a.connection_bar(ui, &mut self.connection, self.building, &mut requests);
        theme::hline(ui);
        match a.view {
            View::Setup => a.setup(ui, &device, &mut requests),
            View::Capture if a.viewer.data.is_none() => {
                theme::empty_state(ui, icon::PULSE, "No capture yet", "Connect to a board and press Arm.", None);
            }
            View::Capture => a.viewer.ui(ui),
        }
        a.autosave();
        for request in requests {
            match request {
                Request::ListSignals => self.list_signals(ctx),
                Request::Build => {
                    let scope = self.analyzer.settings.clone();
                    self.build_at_effort(ctx, false, self.effort, Some(scope));
                }
                Request::Connect => self.connect_analyzer(ctx),
                Request::ShowBoard => self.virtual_fpga.open = true,
                Request::Program => self.page = Page::Program,
                Request::Help => self.open_handbook_topic(ctx, "simulation"),
            }
        }
    }
}

const VIRTUAL_WITHOUT: &str = "The virtual board runs without the analyzer. Disconnect, then connect on this page.";
