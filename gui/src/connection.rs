// SPDX-License-Identifier: MPL-2.0
//! The one connection to a board. The System and Analyzer pages share its port and its events.
use super::*;
use fpgaflow_studio::scope::client::{
    ports, spawn, ChannelLink, Command, Event, Link, PortInfo, SerialLink, SERIAL_REPLY, VIRTUAL_REPLY,
};
use fpgaflow_studio::scope::settings::{ScopeMap, Settings};
use fpgaflow_studio::system::{Board, Hex, RunState, System, SystemCommand, SystemEvent};

/// The console keeps this much of what a program printed.
const CONSOLE: usize = 64 * 1024;
pub(super) const NO_TOOLS: &str = "The native toolchain is not installed. See Settings, Toolchain.";

#[derive(Clone, PartialEq, Eq, Debug)]
pub(super) enum Target {
    Virtual,
    Serial(String),
}

/// What the analyzer of the board is doing.
#[derive(Clone, Copy, PartialEq, Debug)]
pub(super) enum SessionState {
    Connecting,
    Idle,
    /// A command is on its way.
    Busy,
    Waiting,
    Receiving(f32),
}

struct Session {
    commands: mpsc::Sender<Command>,
    events: Receiver<Event>,
    map: Option<ScopeMap>,
    state: SessionState,
    board: Option<Board>,
    run: Option<RunState>,
    /// Sent and total bytes of a load.
    loading: Option<(usize, usize)>,
    sent: Option<Hex>,
    /// The last program that was loaded here.
    loaded: Option<Hex>,
    /// `firmware_hash` of the running program, if it is known.
    program: Option<[u8; 8]>,
}

type Opened = Result<Box<dyn Link>, String>;

/// Work that ends in a session.
enum Opening {
    Port(Receiver<Opened>),
    Board(Receiver<Result<Simulation, String>>, Arc<AtomicBool>),
}

/// A design for the virtual board.
pub(super) enum Simulation {
    Scope(engine::Simulation),
    System(engine::SystemSimulation),
}

/// Which button of the connection row was clicked.
#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Click {
    Connect,
    ShowBoard,
}

pub(super) struct Connection {
    pub target: Target,
    ports: Vec<PortInfo>,
    ports_rx: Option<Receiver<Result<Vec<PortInfo>, String>>>,
    ports_known: bool,
    opening: Option<Opening>,
    session: Option<Session>,
    /// Why there is no connection.
    pub error: Option<String>,
    /// What the program printed. It stays after the connection has ended.
    pub console: String,
    /// The first bytes of a character whose rest has not arrived.
    partial: Vec<u8>,
}

impl Default for Connection {
    fn default() -> Self {
        Self {
            target: Target::Virtual, ports: Vec::new(), ports_rx: None, ports_known: false, opening: None, session: None,
            error: None, console: String::new(), partial: Vec::new(),
        }
    }
}

impl Drop for Connection {
    fn drop(&mut self) {
        self.cancel_opening();
    }
}

/// Nothing while the worker is busy. A worker that vanishes has failed.
pub(super) fn finished<T>(rx: &Receiver<Result<T, String>>) -> Option<Result<T, String>> {
    match rx.try_recv() {
        Ok(result) => Some(result),
        Err(TryRecvError::Empty) => None,
        Err(TryRecvError::Disconnected) => Some(Err("The task stopped unexpectedly. Try again.".into())),
    }
}

impl Connection {
    fn cancel_opening(&mut self) {
        if let Some(Opening::Board(_, cancel)) = self.opening.take() {
            cancel.store(true, Ordering::Relaxed);
        }
    }

    pub fn state(&self) -> Option<SessionState> {
        self.session.as_ref().map(|s| s.state)
    }

    #[cfg(test)]
    pub fn set_state(&mut self, state: SessionState) {
        self.session.as_mut().unwrap().state = state;
    }

    pub fn no_analyzer(&mut self) {
        if let Some(session) = &mut self.session {
            session.state = SessionState::Idle;
        }
    }

    pub fn map(&self) -> Option<&ScopeMap> {
        self.session.as_ref()?.map.as_ref()
    }

    /// The system on the board.
    pub fn board(&self) -> Option<&Board> {
        self.session.as_ref()?.board.as_ref()
    }

    pub fn run(&self) -> Option<RunState> {
        self.session.as_ref()?.run
    }

    pub fn loading(&self) -> Option<(usize, usize)> {
        self.session.as_ref()?.loading
    }

    pub fn program(&self) -> Option<[u8; 8]> {
        self.session.as_ref()?.program
    }

    pub fn loaded(&self) -> Option<&Hex> {
        self.session.as_ref()?.loaded.as_ref()
    }

    /// The step before a session exists.
    pub fn opening(&self) -> Option<&'static str> {
        match self.opening.as_ref()? {
            Opening::Board(..) => Some("Preparing the virtual board…"),
            Opening::Port(_) => Some("Connecting…"),
        }
    }

    pub fn attach(&mut self, commands: mpsc::Sender<Command>, events: Receiver<Event>) {
        self.session = Some(Session {
            commands, events, map: None, state: SessionState::Connecting, board: None, run: None, loading: None, sent: None,
            loaded: None, program: None,
        });
        self.error = None;
        self.console.clear();
        self.partial.clear();
    }

    pub fn attach_link(&mut self, link: Box<dyn Link>, dir: &Path, reply: std::time::Duration, ctx: &egui::Context) {
        let ctx = ctx.clone();
        let (commands, events) = spawn(link, dir.into(), reply, move || ctx.request_repaint());
        self.attach(commands, events);
    }

    pub fn attach_board(&mut self, link: Result<ChannelLink, String>, dir: &Path, program: Option<[u8; 8]>, ctx: &egui::Context) {
        match link {
            Ok(link) => {
                self.attach_link(Box::new(link), dir, VIRTUAL_REPLY, ctx);
                self.session.as_mut().expect("just attached").program = program;
            }
            Err(e) => self.error = Some(e),
        }
    }

    pub fn disconnect(&mut self) {
        self.cancel_opening();
        // The worker stops the capture and closes the link.
        self.session = None;
        self.error = None;
    }

    pub fn send(&mut self, command: Command, state: SessionState) {
        if let Some(session) = &mut self.session {
            let _ = session.commands.send(command);
            session.state = state;
        }
    }

    /// Commands for the program do not change what the analyzer does.
    pub fn send_system(&mut self, command: SystemCommand) {
        if let Some(session) = &mut self.session {
            if let SystemCommand::Load(hex) = &command {
                session.sent = Some(hex.clone());
                session.loading = Some((0, hex.program.bytes.len()));
            }
            let _ = session.commands.send(Command::System(command));
        }
    }

    fn print(&mut self, bytes: &[u8]) {
        self.partial.extend(bytes.iter().filter(|b| **b != b'\r'));
        let mut rest = self.partial.as_slice();
        while !rest.is_empty() {
            match std::str::from_utf8(rest) {
                Ok(text) => {
                    self.console += text;
                    rest = &[];
                }
                Err(e) => {
                    let (good, bad) = rest.split_at(e.valid_up_to());
                    self.console += std::str::from_utf8(good).expect("checked");
                    let Some(length) = e.error_len() else {
                        rest = bad;
                        break;
                    };
                    self.console.push(char::REPLACEMENT_CHARACTER);
                    rest = &bad[length..];
                }
            }
        }
        self.partial = rest.to_vec();
        if self.console.len() > CONSOLE {
            let mut start = self.console.len() - CONSOLE;
            while !self.console.is_char_boundary(start) {
                start += 1;
            }
            self.console.drain(..start);
        }
    }

    /// Takes results from the worker threads. Returns a design for the virtual board, and the
    /// events that a page has to show.
    pub fn poll(&mut self, dir: &Path, ctx: &egui::Context) -> (Option<Simulation>, Vec<Event>) {
        if let Some(result) = self.ports_rx.as_ref().and_then(finished) {
            self.ports_rx = None;
            match result {
                Ok(ports) => self.ports = ports,
                Err(e) => self.error = Some(e),
            }
        }
        let mut simulation = None;
        match &self.opening {
            Some(Opening::Port(rx)) => if let Some(result) = finished(rx) {
                self.opening = None;
                match result {
                    Ok(link) => self.attach_link(link, dir, SERIAL_REPLY, ctx),
                    Err(e) => self.error = Some(e),
                }
            },
            Some(Opening::Board(rx, _)) => if let Some(result) = finished(rx) {
                self.opening = None;
                match result {
                    Ok(design) => simulation = Some(design),
                    Err(e) => self.error = Some(e),
                }
            },
            None => {}
        }
        let mut pass = Vec::new();
        while let Some(session) = &mut self.session {
            let event = match session.events.try_recv() {
                Ok(event) => event,
                Err(TryRecvError::Empty) => break,
                Err(TryRecvError::Disconnected) => {
                    self.session = None;
                    let last = pass.iter().rev().find_map(|event| match event {
                        Event::Failed(e) => Some(e.clone()),
                        _ => None,
                    });
                    self.error = last.or(self.error.take()).or_else(|| Some("The connection was closed.".into()));
                    break;
                }
            };
            match &event {
                Event::Connected(_, map) => {
                    session.map.clone_from(map);
                    session.state = SessionState::Idle;
                }
                Event::Armed => session.state = SessionState::Waiting,
                Event::Receiving { received, total } => {
                    session.state = SessionState::Receiving(*received as f32 / (*total).max(1) as f32);
                }
                Event::Stopped | Event::Captured(_) => session.state = SessionState::Idle,
                Event::Failed(e) => {
                    session.state = SessionState::Idle;
                    // Kept in case the session is over. That may be seen only later.
                    self.error = Some(e.clone());
                }
                Event::System(event) => match event {
                    SystemEvent::Connected(board) => {
                        if session.board.is_some() {
                            session.program = None;
                        }
                        session.board = Some(board.clone());
                        session.run = Some(board.state);
                    }
                    SystemEvent::Loading { sent, total } => session.loading = Some((*sent, *total)),
                    SystemEvent::State(state) => {
                        session.run = Some(*state);
                        if session.loading.take().is_some() {
                            session.loaded = session.sent.take();
                            session.program = session.loaded.as_ref().map(|hex| hex.sources);
                        }
                    }
                    SystemEvent::Failed(_) => {
                        if session.loading.take().is_some() {
                            (session.sent, session.program) = (None, None);
                        }
                    }
                    SystemEvent::Text(bytes) => {
                        let bytes = bytes.clone();
                        self.print(&bytes);
                        continue;
                    }
                    SystemEvent::Warning(_) => {}
                },
            }
            pass.push(event);
        }
        (simulation, pass)
    }

    fn refresh_ports(&mut self, ctx: &egui::Context) {
        if self.ports_rx.is_some() {
            return;
        }
        let (tx, rx) = mpsc::channel();
        self.ports_rx = Some(rx);
        self.ports_known = true;
        let ctx = ctx.clone();
        std::thread::spawn(move || {
            let _ = tx.send(ports());
            ctx.request_repaint();
        });
    }

    /// The target, and the button that connects or disconnects.
    pub fn controls(&mut self, ui: &mut egui::Ui) -> Option<Click> {
        if !self.ports_known {
            self.refresh_ports(&ui.ctx().clone());
        }
        let mut click = None;
        let busy = self.opening.is_some() || self.session.is_some();
        let label = match &self.target {
            Target::Virtual => "Virtual board",
            Target::Serial(port) => port,
        }.to_string();
        ui.add_enabled_ui(!busy, |ui| {
            egui::ComboBox::from_id_salt("board_target").width(130.0).truncate().selected_text(label).show_ui(ui, |ui| {
                ui.selectable_value(&mut self.target, Target::Virtual, "Virtual board");
                for port in &self.ports {
                    let text = if port.detail.is_empty() { port.name.clone() } else { format!("{}   {}", port.name, port.detail) };
                    ui.selectable_value(&mut self.target, Target::Serial(port.name.clone()), text);
                }
                ui.separator();
                if ui.button("Look for ports again").clicked() {
                    self.ports_known = false;
                }
            }).response.on_hover_text("Where the design runs");
        });
        if busy {
            if theme::button(ui, icon::X, "Disconnect").clicked() {
                self.disconnect();
            }
        } else if theme::button(ui, icon::PLUGS, "Connect").clicked() {
            click = Some(Click::Connect);
        }
        if self.target == Target::Virtual && self.session.is_some() && theme::ghost_button(ui, icon::CPU, "Show board").clicked() {
            click = Some(Click::ShowBoard);
        }
        click
    }
}

impl StudioApp {
    pub(super) fn poll_connection(&mut self, ctx: &egui::Context) {
        let dir = self.project_dir().unwrap_or_default();
        let (simulation, events) = self.connection.poll(&dir, ctx);
        match simulation {
            Some(Simulation::Scope(design)) => {
                let id = self.analyzer.settings.board.as_deref();
                if let Some(board) = workspace::virtual_boards().find(|b| Some(b.id) == id) {
                    self.virtual_fpga.select(Some(*board));
                }
                let link = self.virtual_fpga.load_scope(design);
                self.connection.attach_board(link, &dir, None, ctx);
            }
            Some(Simulation::System(design)) => {
                for note in &design.notes {
                    self.out_log.push(note.clone());
                }
                let program = Hex::read(&design.project).ok().flatten().map(|hex| hex.sources);
                let link = self.virtual_fpga.load_system(design);
                self.connection.attach_board(link, &dir, program, ctx);
                self.system.changed_on_disk();
            }
            None => {}
        }
        for event in events {
            match event {
                Event::System(event) => {
                    self.analyzer.system_event(&event, &mut self.connection);
                    self.system.event(event);
                }
                event => self.analyzer.event(event),
            }
        }
        if let Some(why) = self.virtual_fpga.run_hidden(ctx, &self.root) {
            self.disconnect();
            self.connection.error = Some(why);
        }
    }

    pub(super) fn disconnect(&mut self) {
        self.connection.disconnect();
        self.analyzer.forget_message();
        self.system.forget_message();
    }

    /// Opens the port, or prepares the project for the virtual board. `scope` adds the analyzer.
    pub(super) fn connect(&mut self, scope: Option<Settings>, ctx: &egui::Context) {
        self.disconnect();
        let repaint = ctx.clone();
        if let Target::Serial(port) = self.connection.target.clone() {
            let (tx, rx) = mpsc::channel();
            self.connection.opening = Some(Opening::Port(rx));
            std::thread::spawn(move || {
                let _ = tx.send(SerialLink::open(&port).map(|link| Box::new(link) as Box<dyn Link>));
                repaint.request_repaint();
            });
            return;
        }
        let Some(dir) = self.project_dir() else { return };
        if !self.save_dirty() {
            return;
        }
        let Some(tc) = engine::NativeToolchain::detect(&self.root) else {
            self.connection.error = Some(NO_TOOLS.into());
            return;
        };
        let system = System::exists(&dir);
        let request = self.tool_request(dir, scope);
        let (tx, rx) = mpsc::channel();
        let cancel = Arc::new(AtomicBool::new(false));
        self.connection.opening = Some(Opening::Board(rx, cancel.clone()));
        let devices = self.devices.clone();
        std::thread::spawn(move || {
            let _ = tx.send(if system {
                engine::system_simulation(&tc, &devices, &request, &cancel).map(Simulation::System)
            } else {
                engine::simulation_source(&tc, &devices, &request, &cancel).map(Simulation::Scope)
            });
            repaint.request_repaint();
        });
    }

    /// A request for the steps that do not need the build options.
    pub(super) fn tool_request(&self, dir: PathBuf, scope: Option<Settings>) -> BuildRequest {
        BuildRequest {
            root: self.root.clone(),
            design_dir: Some(dir),
            device: self.device.clone(),
            package: self.package.clone(),
            top: self.top_module.trim().to_string(),
            compiler: self.settings.riscv_compiler.clone(),
            scope,
            ..Default::default()
        }
    }
}

/// `1204` as `1,204`.
pub(super) fn grouped(number: usize) -> String {
    let digits = number.to_string();
    let mut out = String::new();
    for (i, digit) in digits.chars().enumerate() {
        if i > 0 && (digits.len() - i) % 3 == 0 {
            out.push(',');
        }
        out.push(digit);
    }
    out
}
