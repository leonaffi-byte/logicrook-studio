// SPDX-License-Identifier: MPL-2.0
//! Loads programs into a running system over its serial link and follows their state.

use super::firmware::Hex;
use crate::scope::{client::{Client, Link, NO_RESPONSE}, protocol::crc16};
use super::source_hash;
use std::{fmt, path::Path, sync::mpsc::Receiver, time::{Duration, Instant}};

pub const IDENTIFY: u8 = 0x20;
const STOP: u8 = 0x21;
const WRITE: u8 = 0x22;
const CHECK: u8 = 0x23;
const RUN: u8 = 0x24;
const STATUS: u8 = 0x25;
/// Most data bytes in one write frame.
const CHUNK: usize = 128;
/// Bytes that are written before the board is asked for their checksum.
const BLOCK: usize = 1024;
const TRIES: u32 = 3;

/// How often the state is read while the line is idle.
const STATUS_EVERY: Duration = Duration::from_secs(1);

const NO_ANSWER: &str = "The system does not answer. Check the cable, and that the FPGA still runs this build.";
pub const BUILD_FIRST: &str =
    "The program was compiled for another version of this system than the board runs. Build and program the FPGA first.";
pub const OLDER_HARDWARE: &str =
    "The Verilog sources changed since the hardware on the board was built. Build and program the FPGA to use the change.";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum RunState {
    Stopped,
    Running,
    Exited(u8),
    /// An illegal instruction or a misaligned access, near this address.
    Trap(u32),
    /// An access to this address was never answered.
    Fault(u32),
}

impl RunState {
    fn new(state: u8, code: u8, address: u32) -> Result<Self, String> {
        Ok(match state {
            0 => Self::Stopped,
            1 => Self::Running,
            2 => Self::Exited(code),
            3 => Self::Trap(address),
            4 => Self::Fault(address),
            _ => return Err(format!("The board reported the unknown state {state}.")),
        })
    }

    fn parse(reply: &[u8]) -> Result<Self, String> {
        match *reply {
            [state, code, a, b, c, d] => Self::new(state, code, u32::from_le_bytes([a, b, c, d])),
            _ => Err("The board sent a damaged reply.".into()),
        }
    }
}

impl fmt::Display for RunState {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Stopped => f.write_str("The program is stopped."),
            Self::Running => f.write_str("The program is running."),
            Self::Exited(code) => write!(f, "The program ended with code {code}."),
            Self::Trap(address) => write!(f, "The program stopped near 0x{address:08x} at an instruction that the processor cannot run, or a misaligned access."),
            Self::Fault(address) => write!(f, "The program stopped at an access to 0x{address:08x}. Nothing answers there."),
        }
    }
}

/// What a system says about itself.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Board {
    pub memory_kb: u32,
    pub clock_hz: u32,
    /// `System::interface_hash` of the system that was built.
    pub interface: [u8; 8],
    /// `source_hash` of the project when it was built.
    pub sources: [u8; 8],
    /// Without the details that only `status` gives.
    pub state: RunState,
}

impl Board {
    pub fn parse(p: &[u8]) -> Result<Self, String> {
        let hash = |at: usize| -> [u8; 8] { p[at..at + 8].try_into().expect("8 bytes") };
        if p.len() != 24 {
            return Err("The system sent an incomplete identity.".into());
        }
        if p[0] != 1 {
            return Err(format!("The system on the board uses protocol version {}. Build and program the FPGA again.", p[0]));
        }
        Ok(Self {
            memory_kb: u16::from_le_bytes([p[2], p[3]]) as u32,
            clock_hz: u32::from_le_bytes([p[4], p[5], p[6], p[7]]),
            interface: hash(8),
            sources: hash(16),
            state: RunState::new(p[1], 0, 0)?,
        })
    }
}

#[derive(Clone, Debug)]
pub enum SystemCommand {
    /// Stop, write, check and run.
    Load(Hex),
    Stop,
    /// Typed bytes for the program.
    Text(Vec<u8>),
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum SystemEvent {
    Connected(Board),
    Loading { sent: usize, total: usize },
    State(RunState),
    Text(Vec<u8>),
    Warning(String),
    Failed(String),
}

impl<L: Link> Client<L> {
    fn system(&mut self, kind: u8, payload: &[u8]) -> Result<Vec<u8>, String> {
        match self.request(kind, payload) {
            Ok(frame) => Ok(frame.map(|frame| frame.payload).unwrap_or_default()),
            Err(e) if e == NO_RESPONSE => Err(NO_ANSWER.into()),
            Err(e) => Err(e),
        }
    }

    pub fn identify_system(&mut self) -> Result<Board, String> {
        Board::parse(&self.system(IDENTIFY, &[])?)
    }

    pub fn system_state(&mut self) -> Result<RunState, String> {
        RunState::parse(&self.system(STATUS, &[])?)
    }

    pub fn stop_program(&mut self) -> Result<RunState, String> {
        RunState::parse(&self.system(STOP, &[])?)
    }

    fn memory_is(&mut self, address: usize, data: &[u8]) -> Result<bool, String> {
        let mut range = (address as u32).to_le_bytes().to_vec();
        range.extend((data.len() as u32).to_le_bytes());
        Ok(self.system(CHECK, &range)? == crc16(data).to_le_bytes())
    }

    /// Replaces the program of a system that was identified as `board`, and runs it. After an
    /// error the processor is stopped, and the text says so. `interrupted` ends the load early.
    pub fn load_program(
        &mut self, board: &Board, hex: &Hex, interrupted: &dyn Fn() -> bool, progress: &mut dyn FnMut(usize, usize),
    ) -> Result<RunState, String> {
        if hex.interface != board.interface || hex.memory_kb != board.memory_kb {
            return Err(BUILD_FIRST.into());
        }
        self.stop_program()?;
        // What the replaced program still printed.
        self.take_text();
        self.write_program(&hex.program.bytes, interrupted, progress)
            .map_err(|e| format!("{e} The program is not complete, so the processor stays stopped."))?;
        RunState::parse(&self.system(RUN, &[])?)
    }

    fn write_program(&mut self, data: &[u8], interrupted: &dyn Fn() -> bool, progress: &mut dyn FnMut(usize, usize)) -> Result<(), String> {
        const DAMAGED: &str = "The data on the board is still wrong after 3 tries. Check the cable, then load again.";
        progress(0, data.len());
        for (i, block) in data.chunks(BLOCK).enumerate() {
            let start = i * BLOCK;
            let mut tries = 0;
            loop {
                if interrupted() {
                    return Err("The load was cancelled.".into());
                }
                for (k, chunk) in block.chunks(CHUNK).enumerate() {
                    let mut payload = ((start + k * CHUNK) as u32).to_le_bytes().to_vec();
                    payload.extend(chunk);
                    self.send(WRITE, &payload)?;
                }
                if self.memory_is(start, block)? {
                    break;
                }
                tries += 1;
                if tries == TRIES {
                    return Err(DAMAGED.into());
                }
            }
            progress(start + block.len(), data.len());
        }
        // Finds a board that was reset or programmed meanwhile.
        if self.memory_is(0, data)? { Ok(()) } else { Err(DAMAGED.into()) }
    }
}

type Tell<'a> = &'a dyn Fn(SystemEvent);

/// The system side of a session with a board.
#[derive(Default)]
pub struct Follower {
    board: Option<Board>,
    state: Option<RunState>,
    asked: Option<Instant>,
}

impl Follower {
    pub fn connected(&mut self, board: Board, tell: Tell) {
        *self = Self { board: Some(board.clone()), state: None, asked: None };
        tell(SystemEvent::Connected(board));
    }

    /// Passes on what the program printed. Without a system it is noise.
    pub fn pass_text<L: Link>(&self, client: &mut Client<L>, tell: Tell) {
        let text = client.take_text();
        if self.board.is_some() && !text.is_empty() {
            tell(SystemEvent::Text(text));
        }
    }

    fn set_state<L: Link>(&mut self, state: RunState, client: &mut Client<L>, tell: Tell) {
        self.pass_text(client, tell);
        self.asked = Some(Instant::now());
        if self.state != Some(state) {
            self.state = Some(state);
            tell(SystemEvent::State(state));
        }
    }

    /// Carries out a command. An error has been reported already.
    pub fn run<L: Link>(
        &mut self, client: &mut Client<L>, project: &Path, command: SystemCommand, interrupted: &dyn Fn() -> bool, tell: Tell,
    ) -> Result<(), String> {
        let result = match command {
            SystemCommand::Load(hex) => self.load(client, project, &hex, interrupted, tell).map(Some),
            SystemCommand::Stop => client.stop_program().map(Some),
            SystemCommand::Text(text) => client.send_text(&text).map(|_| None),
        };
        match result {
            Ok(Some(state)) => self.set_state(state, client, tell),
            Ok(None) => {}
            Err(e) => {
                tell(SystemEvent::Failed(e.clone()));
                return Err(e);
            }
        }
        Ok(())
    }

    fn load<L: Link>(
        &mut self, client: &mut Client<L>, project: &Path, hex: &Hex, interrupted: &dyn Fn() -> bool, tell: Tell,
    ) -> Result<RunState, String> {
        // The FPGA may have been programmed with another build while the port stayed open.
        let board = client.identify_system()?;
        let same = |known: &Board| Board { state: board.state, ..known.clone() } == board;
        if !self.board.as_ref().is_some_and(same) {
            self.connected(board.clone(), tell);
        }
        if board.sources != source_hash(project)? {
            tell(SystemEvent::Warning(OLDER_HARDWARE.into()));
        }
        self.pass_text(client, tell);
        // The load stops the program, also if it fails later.
        self.state = None;
        client.load_program(&board, hex, interrupted, &mut |sent, total| tell(SystemEvent::Loading { sent, total }))
    }

    /// Reads the state, or looks for a system that was not there before. An error means that the
    /// link is gone.
    pub fn follow<L: Link>(&mut self, client: &mut Client<L>, may_look: bool, tell: Tell) -> Result<(), String> {
        if self.asked.is_some_and(|at| at.elapsed() < STATUS_EVERY) || !client.quiet() {
            return Ok(());
        }
        if self.board.is_none() {
            if may_look {
                self.asked = Some(Instant::now());
                client.send(IDENTIFY, &[])?;
            }
            return Ok(());
        }
        match client.system_state() {
            Ok(state) => self.set_state(state, client, tell),
            Err(e) if client.lost => return Err(e),
            Err(e) => {
                *self = Self { asked: Some(Instant::now()), ..Self::default() };
                tell(SystemEvent::Failed(e));
            }
        }
        Ok(())
    }

    /// Notices the answer of a system that `follow` looked for.
    pub fn look<L: Link>(&mut self, client: &mut Client<L>, tell: Tell) {
        if self.board.is_none() {
            if let Some(Ok(board)) = client.late_reply(IDENTIFY).map(|frame| Board::parse(&frame.payload)) {
                self.connected(board, tell);
            }
        }
    }
}

/// Loads a program if there is one, then passes text in both directions until the program ends.
/// Returns at once after a load if `until_end` is not set. For the command line.
pub fn converse<L: Link>(
    client: &mut Client<L>, project: &Path, hex: Option<Hex>, until_end: bool, timeout: Option<Duration>,
    typed: &Receiver<Vec<u8>>, tell: Tell,
) -> Result<RunState, String> {
    let start = Instant::now();
    let mut system = Follower::default();
    match hex {
        Some(hex) => system.run(client, project, SystemCommand::Load(hex), &|| false, tell)?,
        None => system.connected(client.identify_system()?, tell),
    }
    loop {
        if let Some(state) = system.state.filter(|state| !until_end || *state != RunState::Running) {
            // Text that the board still had to send.
            while until_end && !client.quiet() {
                client.receive(Duration::from_millis(10))?;
            }
            system.pass_text(client, tell);
            return Ok(state);
        }
        if let Some(limit) = timeout.filter(|limit| start.elapsed() >= *limit) {
            return Err(format!("The program did not end within {} s. It is still running.", limit.as_secs_f64()));
        }
        while let Ok(text) = typed.try_recv() {
            system.run(client, project, SystemCommand::Text(text), &|| false, tell)?;
        }
        client.receive(Duration::from_millis(20))?;
        system.pass_text(client, tell);
        system.follow(client, false, tell)?;
        if system.board.is_none() {
            return Err(NO_ANSWER.into());
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::scope::client::{spawn, Command, Event};
    use crate::scope::protocol::encode;
    use crate::scope::settings::{Probe, Settings};
    use crate::system::{new_project, program_state, source_hash, ProgramState, System};
    use crate::workspace::{write_files, BOARD_PRESETS};
    use std::collections::VecDeque;
    use std::fs;
    use std::path::PathBuf;
    use std::sync::{mpsc::{RecvTimeoutError, Sender}, Arc, Mutex};

    const FAST: Duration = Duration::from_millis(60);

    #[derive(Default)]
    struct State {
        /// None for an image without a system.
        identity: Option<Vec<u8>>,
        analyzer: Option<[u8; 8]>,
        memory: Vec<u8>,
        state: [u8; 6],
        out: VecDeque<u8>,
        typed: Vec<u8>,
        kinds: Vec<u8>,
        writes: usize,
        /// These writes arrive damaged, so the board ignores them.
        damaged: Vec<usize>,
        unplugged_after_writes: Option<usize>,
        /// The running program prints without pause.
        chatty: bool,
        /// What a program does once it runs.
        after_run: Option<[u8; 6]>,
        prints: Vec<u8>,
        buffer: Vec<u8>,
    }

    /// The table of the loader's protocol, in memory.
    #[derive(Clone, Default)]
    struct Fake(Arc<Mutex<State>>);

    impl State {
        fn reply(&mut self, kind: u8, payload: &[u8]) {
            self.out.extend(encode(kind | 0x80, payload));
        }

        fn frame(&mut self, kind: u8, p: &[u8]) {
            if kind == 1 {
                if let Some(hash) = self.analyzer {
                    let mut id = vec![1, 8, 8];
                    id.extend(83_333u32.to_le_bytes());
                    id.extend(hash);
                    self.reply(1, &id);
                }
                return;
            }
            let Some(mut identity) = self.identity.clone() else { return };
            self.kinds.push(kind);
            let word = |at: usize| u32::from_le_bytes(p[at..at + 4].try_into().unwrap()) as usize;
            let stopped = self.state[0] == 0;
            match kind {
                IDENTIFY => {
                    identity[1] = self.state[0];
                    self.reply(kind, &identity);
                }
                STOP => {
                    self.state = [0; 6];
                    self.reply(kind, &[0; 6]);
                }
                WRITE => {
                    self.writes += 1;
                    assert!(stopped && (p.len() - 4) % 4 == 0 && (4..=128).contains(&(p.len() - 4)));
                    if !self.damaged.contains(&self.writes) {
                        self.memory[word(0)..word(0) + p.len() - 4].copy_from_slice(&p[4..]);
                    }
                }
                CHECK if stopped => {
                    let crc = crc16(&self.memory[word(0)..word(0) + word(4)]);
                    self.reply(kind, &crc.to_le_bytes());
                }
                RUN if stopped => {
                    self.reply(kind, &[1, 0, 0, 0, 0, 0]);
                    self.state = self.after_run.unwrap_or([1, 0, 0, 0, 0, 0]);
                    self.out.extend(&self.prints);
                }
                STATUS => {
                    let state = self.state;
                    self.reply(kind, &state);
                }
                _ => {}
            }
        }
    }

    impl Link for Fake {
        fn write(&mut self, b: &[u8]) -> Result<(), String> {
            let mut s = self.0.lock().unwrap();
            if s.unplugged_after_writes.is_some_and(|n| s.writes >= n) {
                return Err("The port is gone.".into());
            }
            s.buffer.extend(b);
            while let Some(first) = s.buffer.first().copied() {
                let size = if s.buffer.starts_with(&[0xa5, 0x5a]) { 7 + u16::from_le_bytes([s.buffer[3], s.buffer[4]]) as usize } else { 1 };
                let bytes = s.buffer.drain(..size).collect::<Vec<_>>();
                if size == 1 {
                    s.typed.push(first);
                } else {
                    assert_eq!(crc16(&bytes[2..size - 2]).to_le_bytes(), bytes[size - 2..]);
                    s.frame(bytes[2], &bytes[5..size - 2]);
                }
            }
            Ok(())
        }

        fn read(&mut self, wait: Duration) -> Result<Vec<u8>, String> {
            let mut s = self.0.lock().unwrap();
            if s.unplugged_after_writes.is_some_and(|n| s.writes >= n) {
                return Err("The port is gone.".into());
            }
            if s.chatty && s.state[0] == 1 {
                s.out.extend(b"x\xa5");
            }
            let n = s.out.len().min(61);
            if n > 0 {
                return Ok(s.out.drain(..n).collect());
            }
            drop(s);
            std::thread::sleep(wait.min(Duration::from_millis(10)));
            Ok(Vec::new())
        }
    }

    struct Project {
        dir: PathBuf,
        fake: Fake,
        hex: Hex,
    }

    impl Project {
        /// The example, on a board that runs its current build.
        fn new() -> Self {
            let dir = crate::engine::new_run_dir("unittest").unwrap();
            write_files(&dir, &new_project(BOARD_PRESETS.iter().find(|b| b.id == "ice40hx8k").unwrap(), "demo", true).unwrap()).unwrap();
            let s = System::load(&dir).unwrap();
            assert_eq!(program_state(&dir, &s).unwrap(), ProgramState::Current);
            let mut identity = vec![1, 1, 8, 0];
            identity.extend(12_000_000u32.to_le_bytes());
            identity.extend(s.interface_hash());
            identity.extend(source_hash(&dir).unwrap());
            let fake = Fake::default();
            {
                let mut state = fake.0.lock().unwrap();
                state.identity = Some(identity);
                state.memory = vec![0x55; 8192];
                state.state[0] = 1;
            }
            let hex = Hex::read(&dir).unwrap().unwrap();
            // Two blocks, so that progress and repeats can be seen.
            let mut long = hex.clone();
            long.program.bytes.resize(1500, 7);
            Self { dir, fake, hex: long }
        }

        fn state(&self) -> std::sync::MutexGuard<'_, State> {
            self.fake.0.lock().unwrap()
        }

        fn client(&self) -> Client<Fake> {
            Client::new(self.fake.clone(), FAST)
        }

        fn load(&self) -> (Result<RunState, String>, Vec<(usize, usize)>) {
            let mut seen = Vec::new();
            let mut c = self.client();
            let board = c.identify_system().unwrap();
            let result = c.load_program(&board, &self.hex, &|| false, &mut |sent, total| seen.push((sent, total)));
            (result, seen)
        }

        fn session(&self) -> (Sender<Command>, Receiver<Event>) {
            spawn(Box::new(self.fake.clone()), self.dir.clone(), FAST, || {})
        }
    }

    impl Drop for Project {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.dir);
        }
    }

    fn next(rx: &Receiver<Event>) -> Event {
        rx.recv_timeout(Duration::from_secs(4)).expect("an event")
    }

    fn system_event(rx: &Receiver<Event>) -> SystemEvent {
        match next(rx) {
            Event::System(e) => e,
            other => panic!("{other:?}"),
        }
    }

    #[test]
    fn load_and_run() {
        let p = Project::new();
        let (result, seen) = p.load();
        assert_eq!(result, Ok(RunState::Running));
        assert_eq!(seen, [(0, 1500), (1024, 1500), (1500, 1500)]);
        let s = p.state();
        assert_eq!(s.memory[..1500], p.hex.program.bytes[..]);
        assert_eq!((s.kinds[1], *s.kinds.last().unwrap(), s.writes), (STOP, RUN, 12));
    }

    #[test]
    fn wrong_system_is_refused() {
        let mut p = Project::new();
        p.hex.interface[0] ^= 1;
        assert_eq!(p.load().0.unwrap_err(), BUILD_FIRST);
        // The running program is left alone.
        let s = p.state();
        assert_eq!((&s.kinds[..], s.state[0]), (&[IDENTIFY][..], 1));
    }

    #[test]
    fn damaged_write_is_repeated() {
        let p = Project::new();
        p.state().damaged = vec![3, 18];
        assert_eq!(p.load().0, Ok(RunState::Running));
        assert_eq!(p.state().memory[..1500], p.hex.program.bytes[..]);
        assert_eq!(p.state().writes, 8 + 8 + 4 + 4);
    }

    #[test]
    fn three_failures_leave_it_stopped() {
        let p = Project::new();
        p.state().damaged = vec![1, 9, 17];
        let error = p.load().0.unwrap_err();
        assert!(error.contains("3 tries") && error.contains("stays stopped"), "{error}");
        let s = p.state();
        assert_eq!((s.state[0], s.kinds.contains(&RUN)), (0, false));
    }

    #[test]
    fn unplugged_during_load() {
        let p = Project::new();
        p.state().unplugged_after_writes = Some(5);
        let error = p.load().0.unwrap_err();
        assert!(error.contains("gone") && error.contains("stays stopped"), "{error}");
    }

    #[test]
    fn interrupted_load() {
        let p = Project::new();
        let mut c = p.client();
        let board = c.identify_system().unwrap();
        let error = c.load_program(&board, &p.hex, &|| p.state().writes >= 8, &mut |_, _| {}).unwrap_err();
        assert!(error.contains("cancelled") && error.contains("stays stopped"), "{error}");
        assert_eq!(p.state().writes, 8);
    }

    #[test]
    fn endless_text_does_not_block_load() {
        let p = Project::new();
        p.state().chatty = true;
        let start = Instant::now();
        assert_eq!(p.load().0, Ok(RunState::Running));
        assert!(start.elapsed() < Duration::from_secs(1), "{:?}", start.elapsed());
    }

    #[test]
    fn fault_is_explained() {
        assert_eq!(RunState::parse(&[4, 0, 0, 0x90, 0, 0x10]).unwrap().to_string(),
            "The program stopped at an access to 0x10009000. Nothing answers there.");
        assert_eq!(RunState::parse(&[2, 7, 0, 0, 0, 0]).unwrap(), RunState::Exited(7));
        assert!(RunState::parse(&[9, 0, 0, 0, 0, 0]).is_err() && RunState::parse(&[1]).is_err());
    }

    // ---- the command line

    /// What the command line gets, and the text that it shows.
    fn converse(p: &Project, load: bool, until_end: bool) -> (Result<RunState, String>, String) {
        let text = std::cell::RefCell::new(Vec::new());
        let (typed, keys) = std::sync::mpsc::channel();
        typed.send(b"k".to_vec()).unwrap();
        let tell = |event| if let SystemEvent::Text(t) = event { text.borrow_mut().extend(t) };
        let hex = load.then(|| p.hex.clone());
        let result = super::converse(&mut p.client(), &p.dir, hex, until_end, Some(Duration::from_millis(1500)), &keys, &tell);
        (result, String::from_utf8_lossy(&text.into_inner()).into_owned())
    }

    #[test]
    fn command_line_session() {
        let p = Project::new();
        p.state().prints = b"bye\n".to_vec();
        assert_eq!(converse(&p, true, false).0, Ok(RunState::Running));
        for (state, end) in [([2, 3, 0, 0, 0, 0], RunState::Exited(3)), ([3, 0, 8, 0, 0, 0], RunState::Trap(8))] {
            p.state().after_run = Some(state);
            assert_eq!(converse(&p, true, true), (Ok(end), "bye\n".into()));
            // The console alone also sees how the program ended.
            assert_eq!(converse(&p, false, true).0, Ok(end));
        }
        p.state().after_run = None;
        let (result, text) = converse(&p, true, true);
        assert!(result.as_ref().is_err_and(|e| e.contains("did not end within 1.5 s")), "{result:?}");
        assert_eq!((text.as_str(), p.state().typed.contains(&b'k')), ("bye\n", true));
        p.state().chatty = true;
        assert!(converse(&p, false, true).0.unwrap_err().contains("did not end"));
        p.state().identity = None;
        assert!(converse(&p, false, true).0.unwrap_err().contains("does not answer"));
    }

    // ---- the worker thread

    #[test]
    fn session_follows_a_program() {
        let p = Project::new();
        p.state().out.extend(b"Hi \xc3\xa5");
        let (tx, rx) = p.session();
        assert!(matches!(system_event(&rx), SystemEvent::Connected(b) if b.memory_kb == 8 && b.state == RunState::Running));
        // The last byte could start a frame. It must not stay away for long.
        let mut text = Vec::new();
        while text != b"Hi \xc3\xa5" {
            match system_event(&rx) {
                SystemEvent::Text(t) => text.extend(t),
                SystemEvent::State(RunState::Running) => {}
                other => panic!("{other:?}"),
            }
        }
        tx.send(Command::System(SystemCommand::Text(b"+\xa5Z".to_vec()))).unwrap();
        p.state().after_run = Some([4, 0, 0, 0x90, 0, 0x10]);
        tx.send(Command::System(SystemCommand::Load(p.hex.clone()))).unwrap();
        let mut seen = Vec::new();
        loop {
            match system_event(&rx) {
                SystemEvent::State(RunState::Fault(0x1000_9000)) => break,
                SystemEvent::State(_) => {}
                e => seen.push(e),
            }
        }
        assert_eq!(seen.last(), Some(&SystemEvent::Loading { sent: 1500, total: 1500 }));
        tx.send(Command::System(SystemCommand::Stop)).unwrap();
        assert_eq!(system_event(&rx), SystemEvent::State(RunState::Stopped));
        // The analyzer is not in this image.
        tx.send(Command::Stop).unwrap();
        assert!(matches!(next(&rx), Event::Failed(e) if e.contains("debug build")));
        tx.send(Command::Close).unwrap();
        assert!(matches!(rx.recv_timeout(Duration::from_secs(3)), Err(RecvTimeoutError::Disconnected)));
    }

    #[test]
    fn typed_bytes_reach_the_program() {
        let p = Project::new();
        let (tx, rx) = p.session();
        assert!(matches!(system_event(&rx), SystemEvent::Connected(_)));
        tx.send(Command::System(SystemCommand::Text(b"+\xa5Z-".to_vec()))).unwrap();
        let end = Instant::now() + Duration::from_secs(2);
        while p.state().typed != b"+\xa5Z-" {
            assert!(Instant::now() < end);
            std::thread::sleep(Duration::from_millis(5));
        }
    }

    #[test]
    fn older_hardware_warns() {
        let p = Project::new();
        let fade = p.dir.join("fade.v");
        fs::write(&fade, fs::read_to_string(&fade).unwrap() + "// new\n").unwrap();
        let (tx, rx) = p.session();
        assert!(matches!(system_event(&rx), SystemEvent::Connected(_)));
        tx.send(Command::System(SystemCommand::Load(p.hex.clone()))).unwrap();
        let mut warned = false;
        loop {
            match system_event(&rx) {
                SystemEvent::Warning(text) => warned = text == OLDER_HARDWARE,
                SystemEvent::Loading { sent: 1500, .. } => break,
                SystemEvent::Failed(e) => panic!("{e}"),
                _ => {}
            }
        }
        assert!(warned);
    }

    fn settings() -> Settings {
        let probe = |name: &str, msb: i64| Probe { name: name.into(), msb, lsb: 0, trigger: "x".repeat(msb as usize + 1) };
        Settings { version: 1, board: Some("ice40hx8k".into()), pins: None, clock: "clk".into(), clock_hz: 12_000_000, depth: 256, pre: 0,
            take_uart: false, probes: vec![probe("n", 7)] }
    }

    #[test]
    fn every_kind_of_image_connects() {
        let p = Project::new();
        let map = settings().map("demo");
        map.save(&p.dir).unwrap();
        let identity = p.state().identity.clone();
        for (system, analyzer) in [(true, true), (true, false), (false, true), (false, false)] {
            p.state().identity = identity.clone().filter(|_| system);
            p.state().analyzer = analyzer.then(|| map.hash());
            let start = Instant::now();
            let (_tx, rx) = p.session();
            if analyzer {
                assert!(matches!(next(&rx), Event::Connected(_, Some(_))));
            }
            if system {
                assert!(matches!(system_event(&rx), SystemEvent::Connected(_)));
            }
            if !system && !analyzer {
                assert!(matches!(next(&rx), Event::Failed(e) if e.contains("No response")));
                assert!(rx.recv_timeout(Duration::from_secs(3)).is_err());
            }
            assert!(start.elapsed() < Duration::from_secs(1));
        }
    }

    #[test]
    fn another_image_is_noticed() {
        let p = Project::new();
        let (tx, rx) = p.session();
        assert!(matches!(system_event(&rx), SystemEvent::Connected(_)));
        // The FPGA gets a system with another interface while the port stays open.
        p.state().identity.as_mut().unwrap()[8] ^= 1;
        tx.send(Command::System(SystemCommand::Load(p.hex.clone()))).unwrap();
        loop {
            match system_event(&rx) {
                SystemEvent::Failed(e) => break assert_eq!(e, BUILD_FIRST),
                SystemEvent::State(_) | SystemEvent::Connected(_) => {}
                other => panic!("{other:?}"),
            }
        }
        // Then one without a system, and the first one again.
        let identity = p.state().identity.take();
        loop {
            match system_event(&rx) {
                SystemEvent::Failed(e) => break assert!(e.contains("answer"), "{e}"),
                SystemEvent::State(_) => {}
                other => panic!("{other:?}"),
            }
        }
        p.state().identity = identity;
        assert!(matches!(system_event(&rx), SystemEvent::Connected(_)));
    }

    #[test]
    fn closing_ends_a_load() {
        let p = Project::new();
        let (tx, rx) = p.session();
        assert!(matches!(system_event(&rx), SystemEvent::Connected(_)));
        p.state().damaged = (0..1000).collect();
        tx.send(Command::System(SystemCommand::Load(p.hex.clone()))).unwrap();
        tx.send(Command::Close).unwrap();
        while let Ok(event) = rx.recv_timeout(Duration::from_secs(3)) {
            assert!(!matches!(event, Event::System(SystemEvent::State(RunState::Running))) || p.state().writes == 0);
        }
        assert!(p.state().writes <= 8);
    }
}
