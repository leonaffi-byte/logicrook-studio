// SPDX-License-Identifier: MPL-2.0
//! The System page: describe the hardware, compile the program, load it and talk to it.
//! Compiling, generating and reading the project run on other threads. The page only polls them.
use super::connection::{Connection, SessionState, Target};
use super::*;
use fpgaflow_studio::system::{
    self, BlockPorts, Blocks, CompileError, FileState, GenerateError, Hex, Image, Kind, Message, PrepareError, ProgramState,
    Register, System, SystemCommand, SystemEvent, BUILD_FIRST, HEX_FILE,
};
use std::collections::BTreeMap;

#[path = "system_ui/hardware.rs"]
mod hardware;
#[path = "system_ui/program.rs"]
mod program;

/// How often a visible page looks at the files again.
const LOOK_EVERY: std::time::Duration = std::time::Duration::from_secs(1);
const MAIN: &str = "firmware/main.c";

/// What the page knows about the files of the project.
#[derive(Default)]
struct Facts {
    /// None without a `system.json`.
    system: Option<Result<System, String>>,
    program: Option<ProgramState>,
    hex: Option<Hex>,
    /// Hashes of the sources as they are now.
    firmware: Option<[u8; 8]>,
    hardware: Option<[u8; 8]>,
    sources: Vec<String>,
    blocks: BTreeMap<String, Result<BlockPorts, String>>,
    pins: BTreeMap<String, Pins>,
    /// Generated files that are missing or old, and those that the user changed.
    old: Vec<String>,
    edited: Vec<String>,
    /// Why the files cannot be generated.
    problem: Option<String>,
    compiler: Option<Result<String, String>>,
}

/// Package pins of one peripheral.
struct Pins {
    leds: bool,
    set: usize,
    total: usize,
}

/// Ports that were read from a block's file, and a hash of what was read.
type Cache = Arc<Mutex<BTreeMap<[String; 3], (u64, Result<BlockPorts, String>)>>>;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Action {
    Compile,
    Load,
    Build,
    BuildWithout,
}

enum Applied {
    /// The user changed these generated files. Nothing was written.
    Edited(Vec<String>),
    /// `system.json` was not written.
    Failed(String),
    /// Saved. The files were generated unless there is a problem.
    Saved { files: Vec<String>, problem: Option<String> },
}

enum Done {
    Applied(System, Applied),
    Added(Result<System, String>),
    Compiled { result: Result<Hex, CompileError>, warnings: Vec<Message>, notes: Vec<String>, load: bool },
}

struct Job {
    what: &'static str,
    done: Receiver<Done>,
}

/// What to do with generated files that the user changed.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Edited {
    Ask,
    KeepCopy,
    Replace,
}

struct Ask {
    system: System,
    files: Vec<String>,
}

pub(super) struct SystemPage {
    dir: PathBuf,
    /// The system as shown. It is saved as soon as it is valid.
    pub draft: Option<System>,
    saved: Option<System>,
    /// A draft that could not be saved, so that it is not tried again and again.
    refused: Option<System>,
    facts: Facts,
    cache: Cache,
    look: Option<Receiver<Facts>>,
    looked: Option<Instant>,
    /// Cheap metadata fingerprint of `dir` and `dir/firmware` to avoid spawning idle threads.
    last_fingerprint: Option<u64>,
    stale: bool,
    job: Option<Job>,
    cancel: Arc<AtomicBool>,
    after: Option<Action>,
    ask: Option<Ask>,
    message: Option<(Status, String)>,
    compiler: Option<Result<String, String>>,
    selected: u8,
    adding: Option<hardware::NewBlock>,
    typed: String,
    /// Files of the project with changes in the editor that are not saved, relative to the project.
    unsaved: Vec<String>,
}

impl Default for SystemPage {
    fn default() -> Self {
        Self {
            dir: PathBuf::new(), draft: None, saved: None, refused: None, facts: Facts::default(), cache: Cache::default(), look: None,
            looked: None, last_fingerprint: None, stale: false, job: None, cancel: Default::default(), after: None, ask: None, message: None, compiler: None,
            selected: 1, adding: None, typed: String::new(), unsaved: vec![],
        }
    }
}

/// Cheap metadata-only fingerprint of project and firmware files (no file reads or codegen).
fn dir_fingerprint(dir: &Path) -> u64 {
    use std::hash::{Hash, Hasher};
    let mut entries: Vec<(u8, std::ffi::OsString, u64, Option<std::time::SystemTime>)> = Vec::new();
    for (bucket, sub) in [(0u8, dir.to_path_buf()), (1u8, dir.join("firmware"))] {
        let Ok(rd) = fs::read_dir(&sub) else { continue };
        for e in rd.flatten() {
            // Follows a link to a shared source, as the compiler does.
            let Ok(meta) = fs::metadata(e.path()) else { continue };
            if meta.is_file() {
                entries.push((bucket, e.file_name(), meta.len(), meta.modified().ok()));
            }
        }
    }
    entries.sort_by(|a, b| a.0.cmp(&b.0).then_with(|| a.1.cmp(&b.1)));
    let mut h = std::hash::DefaultHasher::new();
    entries.hash(&mut h);
    h.finish()
}

impl Drop for SystemPage {
    fn drop(&mut self) {
        // Ends a compiler. Files that are being written are still finished.
        self.cancel.store(true, Ordering::Relaxed);
    }
}

// ---- Work on other threads

fn read_blocks(root: &Path, dir: &Path, s: &System, cache: &Cache) -> BTreeMap<String, Result<BlockPorts, String>> {
    use std::hash::{Hash, Hasher};
    let mut tools = None;
    s.by_slot().into_iter().filter_map(|p| {
        let Kind::Custom { file, module, .. } = &p.kind else { return None };
        let mut hash = std::hash::DefaultHasher::new();
        let mut paths = fs::read_dir(dir).into_iter().flatten().flatten().map(|e| e.path()).filter(|path| {
            let name = path.file_name().unwrap_or_default().to_string_lossy().to_lowercase();
            name == file.to_lowercase() || [".vh", ".svh", ".inc"].iter().any(|ext| name.ends_with(ext))
        }).collect::<Vec<_>>();
        paths.sort();
        for path in paths {
            (path.as_os_str(), fs::read(&path).ok()).hash(&mut hash);
        }
        let (hash, key) = (hash.finish(), [p.name.clone(), file.clone(), module.clone()]);
        if let Some((_, known)) = cache.lock().expect("no panic while locked").get(&key).filter(|(of, _)| *of == hash) {
            return Some((p.name.clone(), known.clone()));
        }
        let ports = match tools.get_or_insert_with(|| engine::NativeToolchain::detect(root)) {
            Some(tc) => system::read_block(tc, dir, &p.name, file, module, &AtomicBool::new(false)),
            // Not remembered: the tools may be installed later.
            None => return Some((p.name.clone(), Err(connection::NO_TOOLS.into()))),
        };
        cache.lock().expect("no panic while locked").insert(key, (hash, ports.clone()));
        Some((p.name.clone(), ports))
    }).collect()
}

/// All ports, or the first problem.
fn all_ports(blocks: &BTreeMap<String, Result<BlockPorts, String>>) -> Result<Blocks, String> {
    blocks.iter().map(|(name, ports)| ports.clone().map(|ports| (name.clone(), ports))).collect()
}

fn look(root: &Path, dir: &Path, cache: &Cache, compiler: Option<Option<PathBuf>>) -> Facts {
    let mut facts = Facts {
        compiler: compiler.map(|chosen| system::find_compiler(chosen.as_deref()).map(|c| c.version)),
        ..Default::default()
    };
    if !System::exists(dir) {
        return facts;
    }
    let s = match System::load(dir) {
        Ok(s) => s,
        Err(e) => {
            facts.system = Some(Err(e));
            return facts;
        }
    };
    facts.program = system::program_state(dir, &s).ok();
    facts.hex = Hex::read(dir).ok().flatten();
    facts.firmware = system::firmware_hash(dir).ok();
    facts.hardware = system::source_hash(dir).ok();
    let generated = system::firmware_files(&s).into_iter().map(|(name, _)| name).collect::<Vec<_>>();
    facts.sources = fs::read_dir(dir.join("firmware")).into_iter().flatten().flatten()
        .map(|e| format!("firmware/{}", e.file_name().to_string_lossy()))
        .filter(|name| [".c", ".h", ".S"].iter().any(|ext| name.ends_with(ext)) && !generated.contains(name)).collect();
    facts.sources.sort_by_key(|name| (name != MAIN, name.clone()));
    facts.blocks = read_blocks(root, dir, &s, cache);
    let known = facts.blocks.iter().filter_map(|(name, ports)| Some((name.clone(), ports.clone().ok()?))).collect::<Blocks>();
    let placed = system::placed_pins(dir, &s).unwrap_or_default();
    for p in &s.peripherals {
        let Ok(ports) = p.pins(&known) else { continue };
        let others = ports.into_iter().filter(|o| p.board_leds.as_ref() != Some(&o.name))
            .flat_map(|o| system::bits(&scope::signals::UserPort { name: format!("{}_{}", p.name, o.name), ..o })).collect::<Vec<_>>();
        let set = others.iter().filter(|bit| placed.contains(*bit)).count();
        facts.pins.insert(p.name.clone(), Pins { leds: p.board_leds.is_some(), set, total: others.len() });
    }
    match all_ports(&facts.blocks).and_then(|blocks| system::generate(&system::top_name(dir)?, &s, &blocks)) {
        Ok(files) => {
            for (name, state) in system::state(dir, &files) {
                match state {
                    FileState::Missing | FileState::Outdated => facts.old.push(name),
                    FileState::Edited => facts.edited.push(name),
                    FileState::Current => {}
                }
            }
        }
        Err(e) => facts.problem = Some(e),
    }
    facts.system = Some(Ok(s));
    facts
}

/// Saves a system and generates its files. A broken block does not stop the saving.
fn apply(root: &Path, dir: &Path, old: Option<&System>, new: &System, answer: Edited, cache: &Cache) -> Applied {
    let ready = all_ports(&read_blocks(root, dir, new, cache))
        .and_then(|blocks| Ok((system::generate(&system::top_name(dir)?, new, &blocks)?, blocks)));
    if let Ok((files, _)) = &ready {
        let edited = system::state(dir, files).into_iter().filter(|(_, s)| *s == FileState::Edited).map(|(name, _)| name).collect::<Vec<_>>();
        if !edited.is_empty() && answer == Edited::Ask {
            return Applied::Edited(edited);
        }
        for name in edited.iter().filter(|_| answer == Edited::KeepCopy) {
            if let Err(e) = copy_aside(&dir.join(name), "edited") {
                return Applied::Failed(e);
            }
        }
    }
    if old != Some(new) {
        if let Err(e) = new.save(dir) {
            return Applied::Failed(e);
        }
    }
    let written = ready.and_then(|(_, blocks)| {
        if let Some(old) = old {
            system::rename_pins(dir, old, new, &blocks)?;
        }
        system::regenerate_with(dir, new, &blocks, answer != Edited::Ask).map_err(|e: GenerateError| e.to_string())
    });
    match written {
        Ok(files) => Applied::Saved { files, problem: None },
        Err(e) => Applied::Saved { files: Vec::new(), problem: Some(e) },
    }
}

/// Copies a file to a free name that no tool reads, such as `demo.v.edited`.
fn copy_aside(path: &Path, ending: &str) -> Result<(), String> {
    let name = |number: usize| {
        let mut name = path.as_os_str().to_owned();
        name.push(if number == 1 { format!(".{ending}") } else { format!(".{ending}{number}") });
        PathBuf::from(name)
    };
    let copy = (1..).map(name).find(|copy| fs::symlink_metadata(copy).is_err()).expect("there is a free name");
    fs::copy(path, &copy).map(|_| ()).map_err(|e| format!("Cannot copy {}: {e}", path.display()))
}

/// Keeps the file as `system.json.old` and starts again with only a GPIO for the LEDs.
fn replace_invalid(dir: &Path, device: &str) -> Result<System, String> {
    let board = workspace::BOARD_PRESETS.iter()
        .find(|b| b.device.eq_ignore_ascii_case(device) && !System::memory_sizes(b.id).is_empty())
        .ok_or("The System builder supports the HX8K Breakout and the ULX3S in this version.")?;
    let s = System::new(board)?;
    copy_aside(&dir.join(system::FILE), "old")?;
    s.save(dir)?;
    Ok(s)
}

/// Compiles the program. `load` only needs a program that fits, so it compiles only a changed one
/// and can use the old one without a compiler.
fn compile(dir: &Path, s: &System, chosen: Option<&Path>, load: bool, cancel: &AtomicBool) -> Done {
    let notes = std::cell::RefCell::new(Vec::new());
    let mut warnings = Vec::new();
    let mut build = || {
        if load && system::program_state(dir, s) == Ok(ProgramState::Current) {
            if let Some(hex) = Hex::read(dir).map_err(CompileError::Other)? {
                return Ok(hex);
            }
        }
        let compiler = match system::find_compiler(chosen) {
            Ok(compiler) => compiler,
            Err(install) if load => {
                let log = |line| notes.borrow_mut().push(line);
                return system::program_to_load(dir, s, &|| Err(install.clone()), &log, cancel).map_err(|e| match e {
                    PrepareError::Refused(text) | PrepareError::Failed(text) => CompileError::NoCompiler(text),
                    PrepareError::Cancelled => CompileError::Cancelled,
                });
            }
            Err(install) => return Err(CompileError::NoCompiler(install)),
        };
        notes.borrow_mut().push(format!("Compiling the program: {}", compiler.version));
        let (hex, list) = system::compile(dir, s, &compiler, cancel)?;
        warnings = list;
        hex.write(dir).map_err(CompileError::Other)?;
        Ok(hex)
    };
    let result = build();
    Done::Compiled { result, warnings, notes: notes.into_inner(), load }
}

// ---- The page's state

impl SystemPage {
    pub fn open(&mut self, dir: &Path) {
        *self = Self::default();
        self.dir = dir.into();
        self.stale = true;
    }

    /// The files may have changed, so the page looks at them again.
    pub fn changed_on_disk(&mut self) {
        self.stale = !self.dir.as_os_str().is_empty();
    }

    pub fn forget_message(&mut self) {
        self.message = None;
    }

    pub fn reset_compiler_cache(&mut self) {
        self.compiler = None;
        self.changed_on_disk();
    }

    /// A draft that is valid and not saved yet.
    fn unsaved(&self) -> Option<&System> {
        let draft = self.draft.as_ref()?;
        (self.saved.as_ref() != Some(draft) && self.refused.as_ref() != Some(draft) && self.ask.is_none() && draft.validate().is_ok())
            .then_some(draft)
    }

    #[cfg(test)]
    pub fn idle(&self) -> bool {
        self.job.is_none() && self.look.is_none() && !self.stale && self.unsaved().is_none()
    }

    #[cfg(test)]
    pub fn set_compiler(&mut self, found: Result<String, String>) {
        self.compiler = Some(found);
    }

    pub fn block_error(&self, name: &str) -> Option<&str> {
        self.facts.blocks.get(name)?.as_ref().err().map(String::as_str)
    }

    fn start(&mut self, what: &'static str, ctx: &egui::Context, work: impl FnOnce() -> Done + Send + 'static) {
        let (tx, done) = mpsc::channel();
        self.job = Some(Job { what, done });
        // What an unfinished look has read may be older than what this job writes.
        self.look = None;
        let ctx = ctx.clone();
        std::thread::spawn(move || {
            let _ = tx.send(work());
            ctx.request_repaint();
        });
    }

    fn save(&mut self, system: System, answer: Edited, root: &Path, ctx: &egui::Context) {
        let (root, dir, old, cache) = (root.to_path_buf(), self.dir.clone(), self.saved.clone(), self.cache.clone());
        self.message = None;
        self.start("Writing the files…", ctx, move || {
            let done = apply(&root, &dir, old.as_ref(), &system, answer, &cache);
            Done::Applied(system, done)
        });
    }

    /// Starts the next piece of work, if there is any.
    fn tick(&mut self, root: &Path, chosen: &Option<PathBuf>, ctx: &egui::Context) {
        if self.job.is_some() {
            return;
        }
        if let Some(draft) = self.unsaved().cloned() {
            self.save(draft, Edited::Ask, root, ctx);
            return;
        }
        if !self.stale && self.look.is_none() && self.looked.is_some_and(|at| at.elapsed() >= LOOK_EVERY) {
            self.looked = Some(Instant::now());
            let fp = dir_fingerprint(&self.dir);
            if self.last_fingerprint != Some(fp) || self.compiler.is_none() {
                self.stale = true;
            }
        }
        if self.stale && self.look.is_none() {
            self.stale = false;
            self.looked = Some(Instant::now());
            self.last_fingerprint = Some(dir_fingerprint(&self.dir));
            let (tx, rx) = mpsc::channel();
            self.look = Some(rx);
            let compiler = self.compiler.is_none().then(|| chosen.clone());
            let (root, dir, cache, ctx) = (root.to_path_buf(), self.dir.clone(), self.cache.clone(), ctx.clone());
            std::thread::spawn(move || {
                let _ = tx.send(look(&root, &dir, &cache, compiler));
                ctx.request_repaint();
            });
        }
        ctx.request_repaint_after(LOOK_EVERY);
    }

    fn take_facts(&mut self, mut facts: Facts) {
        if let Some(found) = facts.compiler.take() {
            self.compiler = Some(found);
        }
        match &facts.system {
            Some(Ok(s)) if self.saved.as_ref() != Some(s) => {
                // Changed outside the page.
                (self.draft, self.saved) = (Some(s.clone()), Some(s.clone()));
                self.refused = None;
            }
            Some(Ok(_)) => {}
            Some(Err(_)) | None => (self.draft, self.saved) = (None, None),
        }
        self.facts = facts;
    }

    /// Why a program cannot be loaded now.
    pub fn load_blocked(&self, link: &Connection) -> Option<String> {
        let Some(state) = link.state() else { return Some("Connect to a board first.".into()) };
        let Some(board) = link.board() else {
            let connecting = state == SessionState::Connecting;
            return Some(if connecting { "Connecting…" } else { "The image on the board has no system. Build and program the FPGA first." }.into());
        };
        let Some(s) = &self.saved else { return Some("There is no system.".into()) };
        if board.interface != s.interface_hash() || board.memory_kb != s.memory_kb {
            return Some(match link.target {
                Target::Virtual => "The system changed. Disconnect, then connect to run it on the virtual board.",
                Target::Serial(_) => BUILD_FIRST,
            }.into());
        }
        if link.loading().is_some() {
            return Some("A program is being loaded.".into());
        }
        self.blocked()
    }

    /// Why no work can start now.
    fn blocked(&self) -> Option<String> {
        if let Some(job) = &self.job {
            return Some(job.what.into());
        }
        self.draft.as_ref().and_then(|s| s.validate().err())
    }

    pub fn event(&mut self, event: SystemEvent) {
        match event {
            SystemEvent::Failed(e) => self.message = Some((Status::Fail, e)),
            SystemEvent::Warning(text) => self.message = Some((Status::Warn, text)),
            SystemEvent::State(_) | SystemEvent::Connected(_) | SystemEvent::Text(_) | SystemEvent::Loading { .. } => {}
        }
    }

    fn check_names(&self, s: &System) -> Result<(), String> {
        system::check_project_name(&system::top_name(&self.dir)?, s)
    }

    /// Adds a block with a new file that already works.
    pub fn add_starter(&mut self, name: &str) -> Result<(), String> {
        use std::io::Write;
        let file = format!("{name}.v");
        let mut s = self.draft.clone().ok_or("There is no system.")?;
        let slot = s.add(name, Kind::Custom { file: file.clone(), module: name.into(), registers: system::template_registers() })?;
        self.check_names(&s)?;
        fs::OpenOptions::new().write(true).create_new(true).open(self.dir.join(&file))
            .and_then(|mut f| f.write_all(system::block_template(name).as_bytes()))
            .map_err(|e| match e.kind() {
                std::io::ErrorKind::AlreadyExists => format!("{file} exists already. Choose another name, or use the module in it."),
                _ => format!("Cannot write {file}: {e}"),
            })?;
        (self.draft, self.selected) = (Some(s), slot);
        Ok(())
    }

    /// Adds a block for a module that is already in the project.
    fn add_module(&mut self, name: &str, file: &str, module: &str) -> Result<(), String> {
        let mut s = self.draft.clone().ok_or("There is no system.")?;
        let slot = s.add(name, Kind::Custom { file: file.into(), module: module.into(), registers: Vec::new() })?;
        self.check_names(&s)?;
        (self.draft, self.selected) = (Some(s), slot);
        Ok(())
    }
}

// ---- Application

/// What the page asks the application to do.
#[derive(Clone, PartialEq, Eq)]
enum Request {
    Add,
    ReplaceInvalid,
    Run(Action),
    Generate,
    Restart,
    Stop,
    Connect,
    Disconnected,
    ShowBoard,
    Open(String),
    Pins,
    ChooseCompiler,
    FindCompiler,
    Help,
    ManageRiscvPack,
}

impl StudioApp {
    pub(super) fn open_system(&mut self, dir: &Path) {
        self.system.open(dir);
    }

    pub(super) fn poll_system(&mut self, ctx: &egui::Context) {
        if let Some(facts) = self.system.look.as_ref().and_then(|rx| rx.try_recv().ok()) {
            self.system.look = None;
            self.system.take_facts(facts);
        }
        let done = match self.system.job.as_ref().map(|job| job.done.try_recv()) {
            None | Some(Err(TryRecvError::Empty)) => return,
            Some(Ok(done)) => done,
            Some(Err(TryRecvError::Disconnected)) => {
                self.system.job = None;
                self.system.after = None;
                self.system.refused.clone_from(&self.system.draft);
                self.system.message = Some((Status::Fail, "The task stopped unexpectedly. Try again.".into()));
                return;
            }
        };
        self.system.job = None;
        self.system.changed_on_disk();
        match done {
            Done::Applied(system, applied) => self.finish_apply(system, applied, ctx),
            Done::Added(Ok(s)) => {
                self.system.message = None;
                (self.system.draft, self.system.saved) = (Some(s.clone()), Some(s));
                let dir = self.system.dir.clone();
                self.load_target(&dir);
                self.files_written(&["design.cfg".into()]);
            }
            Done::Added(Err(e)) => self.system.message = Some((Status::Fail, e)),
            Done::Compiled { result, warnings, notes, load } => {
                for note in notes {
                    self.out_log.push(note);
                }
                let hex = result.as_ref().ok().filter(|_| load).cloned();
                self.finish_compile_with_load(result, warnings, load);
                if let Some(hex) = hex {
                    match self.system.load_blocked(&self.connection) {
                        None => self.connection.send_system(SystemCommand::Load(hex)),
                        Some(why) => self.system.message = Some((Status::Fail, why)),
                    }
                }
            }
        }
    }

    fn finish_apply(&mut self, system: System, applied: Applied, ctx: &egui::Context) {
        let after = self.system.after.take();
        match applied {
            Applied::Edited(files) => self.system.ask = Some(Ask { system, files }),
            Applied::Failed(e) => {
                self.system.refused = Some(system);
                self.system.message = Some((Status::Fail, e));
            }
            Applied::Saved { mut files, problem } => {
                self.system.saved = Some(system);
                self.system.refused = None;
                files.push(system::FILE.into());
                self.files_written(&files);
                match (after, problem) {
                    (Some(action @ (Action::Build | Action::BuildWithout)), None) => {
                        self.build_system(action == Action::BuildWithout, ctx);
                    }
                    (Some(action @ (Action::Compile | Action::Load)), _) => self.run_program(action == Action::Load, ctx),
                    (Some(_), Some(e)) => self.system.message = Some((Status::Fail, e)),
                    (None, _) => {}
                }
            }
        }
    }

    /// Shows new contents of files that Studio wrote itself.
    fn files_written(&mut self, files: &[String]) {
        let dir = self.system.dir.clone();
        let unsaved = files.iter().filter(|name| !self.editor.reload_file(&dir.join(name))).map(String::as_str).collect::<Vec<_>>();
        if !unsaved.is_empty() {
            self.toasts.push(Status::Warn, format!("{} changed on disk, but the tab has unsaved edits.", unsaved.join(", ")));
        }
        self.analyzer.sources_changed();
        self.rescan_files();
    }

    pub(super) fn run_program(&mut self, load: bool, ctx: &egui::Context) {
        let Some(s) = self.system.saved.clone() else { return };
        let (dir, chosen, cancel) = (self.system.dir.clone(), self.settings.riscv_compiler.clone(), self.system.cancel.clone());
        self.system.start("Compiling the program…", ctx, move || compile(&dir, &s, chosen.as_deref(), load, &cancel));
    }

    /// Resumes a compile or load after the RISC-V compiler pack arrives; revalidates the hardware
    /// or virtual board connection before starting a load.
    pub(super) fn resume_system_program(&mut self, load: bool, ctx: &egui::Context) {
        if load {
            if let Some(why) = self.system.load_blocked(&self.connection) {
                self.system.message = Some((Status::Fail, why));
                return;
            }
        } else if let Some(why) = self.system.blocked() {
            self.system.message = Some((Status::Fail, why));
            return;
        }
        self.run_program(load, ctx);
    }

    /// Puts the messages of the compiler into the problem list.
    #[cfg(test)]
    pub(super) fn finish_compile(&mut self, result: Result<Hex, CompileError>, warnings: Vec<Message>) {
        self.finish_compile_with_load(result, warnings, false);
    }

    fn finish_compile_with_load(&mut self, result: Result<Hex, CompileError>, warnings: Vec<Message>, load: bool) {
        let mut messages = warnings;
        let mut missing_compiler = false;
        self.system.message = match result {
            Ok(hex) => {
                let (used, memory) = (hex.program.data_end as usize, hex.memory_kb as usize * 1024);
                Some(match hex.program.stack_warning(hex.memory_kb) {
                    Some(text) => (Status::Warn, text),
                    None => (Status::Pass, format!("The program uses {} of {} bytes.", connection::grouped(used), connection::grouped(memory))),
                })
            }
            Err(CompileError::Failed(list)) => {
                messages = list;
                let count = messages.iter().filter(|m| m.error).count();
                Some((Status::Fail, format!("The program has {count} error{}. See Problems.", if count == 1 { "" } else { "s" })))
            }
            Err(CompileError::NoCompiler(text)) => {
                missing_compiler = true;
                Some((Status::Fail, text))
            }
            Err(CompileError::Cancelled) => None,
            Err(e) => Some((Status::Fail, e.to_string())),
        };
        if missing_compiler {
            self.db.prompt_tool_pack(
                packs::ToolPack::Riscv,
                "Compiling System firmware requires a RISC-V C compiler (clang + ld.lld or riscv-none-elf-gcc).",
                if load {
                    db_panel::ResumeAction::SystemLoad
                } else {
                    db_panel::ResumeAction::SystemCompile
                },
            );
        }
        let list = &mut self.editor.diagnostics;
        list.retain(|d| !d.file.starts_with("firmware/"));
        let found = !messages.is_empty();
        list.extend(messages.into_iter().map(|m| editor::Diagnostic {
            // The linker does not always name a place.
            file: if m.file.is_empty() { MAIN.into() } else { m.file },
            line: m.line.max(1),
            col: m.col.max(1),
            is_error: m.error,
            message: m.text,
        }));
        if found {
            self.console_tab = ConsoleTab::Problems;
            self.reveal_console();
        }
    }

    pub(super) fn page_system(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        if self.project.is_none() {
            egui::Frame::none().fill(pal().panel).inner_margin(Margin::symmetric(14.0, 8.0)).show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.horizontal(|ui| {
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if theme::icon_button(ui, icon::QUESTION, "Open System chapter in handbook").clicked() {
                            self.open_handbook_topic(ctx, "system");
                        }
                    });
                });
            });
            theme::hline(ui);
            theme::empty_state(ui, icon::CPU, "Open a project", "A system is a small RISC-V computer with your own hardware blocks.", None);
            return;
        }
        let mut requests = Vec::new();
        if self.system.draft.is_some() {
            let image = self.last_report.as_ref().filter(|r| r.build_ok).and_then(|r| r.system.clone());
            let tabs = self.editor.tabs.iter().filter(|t| t.dirty);
            self.system.unsaved = tabs.filter_map(|t| Some(t.path.as_ref()?.strip_prefix(&self.system.dir).ok()?.to_string_lossy().replace('\\', "/"))).collect();
            self.system.show(ui, &mut self.connection, image.as_ref(), self.building, &mut requests);
        } else if let Some(Err(e)) = &self.system.facts.system {
            theme::page_frame().show(ui, |ui| {
                ui.horizontal(|ui| {
                    ui.label(theme::page_title("System"));
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if theme::icon_button(ui, icon::QUESTION, "Open System chapter in handbook").clicked() {
                            requests.push(Request::Help);
                        }
                    });
                });
                ui.add_space(8.0);
                ui.label(RichText::new(e).color(pal().danger));
                ui.add_space(10.0);
                ui.horizontal_wrapped(|ui| {
                    if theme::button(ui, icon::FILE_CODE, "Open the file").clicked() {
                        requests.push(Request::Open(system::FILE.into()));
                    }
                    if theme::button(ui, "", "Replace with a new system").on_hover_text("Your file is kept as system.json.old").clicked() {
                        requests.push(Request::ReplaceInvalid);
                    }
                });
                ui.add_space(10.0);
                self.system.message_line(ui, &self.connection);
            });
        } else if self.system.looked.is_some() && self.system.look.is_none() {
            egui::Frame::none().fill(pal().panel).inner_margin(Margin::symmetric(14.0, 8.0)).show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.horizontal(|ui| {
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if theme::icon_button(ui, icon::QUESTION, "Open System chapter in handbook").clicked() {
                            requests.push(Request::Help);
                        }
                    });
                });
            });
            theme::hline(ui);
            let text = "A small RISC-V computer with a C program, for the HX8K Breakout and the ULX3S. You can add your own hardware \
                blocks to it. It has not been tested on a physical board.";
            if theme::empty_state(ui, icon::CPU, "No system in this project", text, Some((icon::PLUS, "Add a system to this project"))) {
                requests.push(Request::Add);
            }
            ui.add_space(12.0);
            ui.vertical_centered(|ui| self.system.message_line(ui, &self.connection));
        }
        for request in requests {
            self.system_request(request, ctx);
        }
        self.system.tick(&self.root, &self.settings.riscv_compiler, ctx);
    }

    fn system_request(&mut self, request: Request, ctx: &egui::Context) {
        let dir = self.system.dir.clone();
        match request {
            Request::Add | Request::ReplaceInvalid => {
                if !self.save_dirty() {
                    return;
                }
                let device = self.current_device_row().map_or(self.device.clone(), |d| d.device.clone());
                let (name, package) = (self.project_name(), self.package.clone());
                self.system.message = None;
                self.system.start("Adding the system…", ctx, move || Done::Added(if request == Request::Add {
                    system::add_to_project(&dir, &name, &device, &package)
                } else {
                    replace_invalid(&dir, &device)
                }));
            }
            Request::Run(action) => {
                if !self.save_dirty() {
                    return;
                }
                let Some(draft) = self.system.draft.clone() else { return };
                if let Err(e) = draft.validate() {
                    self.system.message = Some((Status::Fail, e));
                } else if matches!(action, Action::Compile | Action::Load) && self.system.saved.as_ref() == Some(&draft) {
                    self.run_program(action == Action::Load, ctx);
                } else {
                    self.system.after = Some(action);
                    self.system.save(draft, Edited::Ask, &self.root, ctx);
                }
            }
            Request::Generate => {
                if let Some(s) = self.system.draft.clone().filter(|s| s.validate().is_ok()) {
                    self.system.save(s, Edited::Ask, &self.root, ctx);
                }
            }
            Request::Restart => {
                let loaded = self.connection.loaded().cloned();
                self.system.message = match loaded.map(Ok).or_else(|| Hex::read(&dir).transpose()) {
                    Some(Ok(hex)) => {
                        self.connection.send_system(SystemCommand::Load(hex));
                        None
                    }
                    Some(Err(e)) => Some((Status::Fail, e)),
                    None => Some((Status::Fail, format!("There is no compiled program {HEX_FILE}. Use Load."))),
                }
            }
            Request::Stop => self.connection.send_system(SystemCommand::Stop),
            Request::Connect => self.connect(None, ctx),
            Request::Disconnected => {
                self.system.forget_message();
                self.analyzer.forget_message();
            }
            Request::ShowBoard => self.virtual_fpga.open = true,
            Request::Open(file) => self.goto_location(&dir.join(file).to_string_lossy(), 1),
            Request::Pins => self.page = Page::Constraints,
            Request::ChooseCompiler => {
                if let Some(path) = rfd::FileDialog::new().set_title("Choose clang or a RISC-V GCC").pick_file() {
                    self.set_compiler(Some(path));
                }
            }
            Request::FindCompiler => self.set_compiler(None),
            Request::Help => self.open_handbook_topic(ctx, "system"),
            Request::ManageRiscvPack => self.open_pack_manager(Some(packs::ToolPack::Riscv)),
        }
    }

    fn set_compiler(&mut self, path: Option<PathBuf>) {
        if self.settings.riscv_compiler != path {
            self.settings.riscv_compiler = path;
            self.settings.save();
        }
        self.system.message = None;
        self.system.compiler = None;
        self.system.changed_on_disk();
    }

    pub(super) fn system_dialogs(&mut self, ctx: &egui::Context) {
        self.system.new_block_dialog(ctx);
        let Some(Ask { system, files }) = &self.system.ask else { return };
        let mut open = true;
        let mut answer = None;
        theme::modal(ctx, "system_edited", "Keep your changes?", 520.0, &mut open, |ui| {
            ui.label("Studio has to write these generated files again, but they were changed by hand:");
            ui.add_space(6.0);
            for name in files {
                ui.label(theme::mono(format!("•  {name}")));
            }
            ui.add_space(6.0);
            ui.label(theme::muted("A copy gets the ending .edited, which no tool reads. Cancel also undoes your last change on this page."));
            theme::dialog_footer(ui, |ui| {
                if theme::primary_button(ui, "", "Keep my copy").clicked() {
                    answer = Some(Edited::KeepCopy);
                }
                if theme::danger_button(ui, "", "Replace").clicked() {
                    answer = Some(Edited::Replace);
                }
                if theme::button(ui, "", "Cancel").clicked() {
                    answer = Some(Edited::Ask);
                }
            });
        });
        let Some(answer) = answer.or((!open).then_some(Edited::Ask)) else { return };
        let system = system.clone();
        self.system.ask = None;
        if answer == Edited::Ask {
            self.system.draft.clone_from(&self.system.saved);
        } else {
            self.system.save(system, answer, &self.root, ctx);
        }
    }

    pub(super) fn system_dialog_open(&self) -> bool {
        self.system.ask.is_some() || self.system.adding.is_some()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dir_fingerprint_is_stable_when_idle_and_detects_edits() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_sys_fp_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(dir.join("firmware")).unwrap();
        fs::write(dir.join("system.json"), "{}").unwrap();
        fs::write(dir.join("firmware/main.c"), "int main(void) { return 0; }\n").unwrap();
        let fp1 = dir_fingerprint(&dir);
        let fp2 = dir_fingerprint(&dir);
        assert_eq!(fp1, fp2);
        // Editing a firmware file changes the fingerprint without spawning threads while idle.
        fs::write(dir.join("firmware/main.c"), "int main(void) { return 42; } // edited\n").unwrap();
        let fp3 = dir_fingerprint(&dir);
        assert_ne!(fp1, fp3);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn missing_compiler_preserves_load_intent_and_revalidates_connection_on_resume() {
        let ctx = egui::Context::default();
        let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
        app.finish_compile_with_load(Err(CompileError::NoCompiler("missing cc".into())), vec![], true);
        assert!(app.db.prompt_open());
        assert_eq!(
            app.db.prompt_dialog(&ctx, &[], &[packs::ToolPack::Riscv]),
            db_panel::PromptOutcome::Resume(db_panel::ResumeAction::SystemLoad)
        );
        // Resuming SystemLoad while disconnected must fail cleanly instead of starting a load job.
        app.resume_system_program(true, &ctx);
        assert!(app.system.job.is_none());
        let (st, msg) = app.system.message.as_ref().expect("revalidation message");
        assert_eq!(*st, Status::Fail);
        assert!(msg.contains("Connect"), "{msg}");
    }

    #[cfg(unix)]
    #[test]
    fn links_to_shared_sources_are_watched_and_copies_do_not_go_through_links() {
        use std::os::unix::fs::symlink;
        let base = std::env::temp_dir().join(format!("fpgaflow_sys_links_{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let project = base.join("project");
        fs::create_dir_all(project.join("firmware")).unwrap();
        fs::write(base.join("main.c"), "int main(void) { return 0; }\n").unwrap();
        symlink(base.join("main.c"), project.join("firmware/main.c")).unwrap();
        let before = dir_fingerprint(&project);
        fs::write(base.join("main.c"), "int main(void) { return 42; } // edited\n").unwrap();
        assert_ne!(before, dir_fingerprint(&project));

        fs::write(project.join("demo.v"), "module demo; endmodule\n").unwrap();
        symlink(base.join("new"), project.join("demo.v.edited")).unwrap();
        copy_aside(&project.join("demo.v"), "edited").unwrap();
        assert!(!base.join("new").exists() && project.join("demo.v.edited2").is_file());
        fs::remove_dir_all(&base).unwrap();
    }
}
