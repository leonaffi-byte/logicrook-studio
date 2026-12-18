// SPDX-License-Identifier: MPL-2.0
//! Talks to `lib/debug/ff_live_scope.v` over a serial port, the virtual board or a recording, and to a
//! system (`lib/system/ff_system_link.v`) on the same line.

use super::protocol::{
    capture_len, configure_payload, encode, parse_identity, Capture, Decoder, Frame, Identity, Item, ARM, CAPTURE, CONFIGURE, ERROR_BUSY,
    IDENTIFY, REPLY, STATE_ARMED, STATE_IDLE, STOP, TRIGGER_NOW,
};
use super::settings::{ScopeMap, Settings, BAUD};
use crate::system::{self, Board, SystemCommand, SystemEvent};
use std::cell::RefCell;
use std::collections::VecDeque;
use std::io::{ErrorKind, Read, Write};
use std::path::{Path, PathBuf};
use std::sync::mpsc::{channel, Receiver, RecvTimeoutError, Sender, TryRecvError};
use std::time::{Duration, Instant};

pub const SERIAL_REPLY: Duration = Duration::from_millis(500);
/// The virtual board runs far slower than real time.
pub const VIRTUAL_REPLY: Duration = Duration::from_secs(10);

const TRIES: u32 = 3;
const CUT_SHORT: &str = "The capture was cut short. Check the connection, then arm again.";
pub const NO_RESPONSE: &str = "No response. Check the port, the capture clock and its frequency.";
pub const NO_ANALYZER: &str = "This image has no analyzer. Make a debug build and load it.";
/// Console text that waits to be taken. The oldest is dropped beyond this.
const MAX_TEXT: usize = 1 << 20;

/// A byte stream to and from the capture core. `read` returns as soon as it has data, or with
/// nothing after `wait`. An error means that the link is gone.
pub trait Link: Send {
    fn write(&mut self, b: &[u8]) -> Result<(), String>;
    fn read(&mut self, wait: Duration) -> Result<Vec<u8>, String>;
}

impl Link for Box<dyn Link> {
    fn write(&mut self, b: &[u8]) -> Result<(), String> {
        (**self).write(b)
    }
    fn read(&mut self, wait: Duration) -> Result<Vec<u8>, String> {
        (**self).read(wait)
    }
}

pub struct SerialLink {
    port: Box<dyn serialport::SerialPort>,
}

impl SerialLink {
    pub fn open(port: &str) -> Result<Self, String> {
        let open = serialport::new(port, BAUD as u32).timeout(SERIAL_REPLY).open();
        let port = open.map_err(|e| {
            let hint = match e.kind() {
                serialport::ErrorKind::NoDevice => " Check that it is connected and not open in another program.",
                serialport::ErrorKind::Io(ErrorKind::PermissionDenied) if cfg!(target_os = "linux") => {
                    " Your user needs access to serial ports, usually through the dialout group."
                }
                serialport::ErrorKind::Io(ErrorKind::PermissionDenied) => " Another program may have it open.",
                _ => "",
            };
            format!("Cannot open {port}: {}.{hint}", e.to_string().trim_end_matches('.'))
        })?;
        Ok(Self { port })
    }
}

impl Link for SerialLink {
    fn write(&mut self, b: &[u8]) -> Result<(), String> {
        self.port.write_all(b).and_then(|_| self.port.flush()).map_err(|e| format!("The serial port failed: {e}"))
    }

    fn read(&mut self, wait: Duration) -> Result<Vec<u8>, String> {
        let lost = |e: String| format!("The serial port failed: {e}");
        self.port.set_timeout(wait.max(Duration::from_millis(1))).map_err(|e| lost(e.to_string()))?;
        let mut buffer = [0; 4096];
        match self.port.read(&mut buffer) {
            Ok(0) => Err(lost("the port was closed".into())),
            Ok(n) => Ok(buffer[..n].to_vec()),
            Err(e) if matches!(e.kind(), ErrorKind::TimedOut | ErrorKind::WouldBlock | ErrorKind::Interrupted) => Ok(Vec::new()),
            Err(e) => Err(lost(e.to_string())),
        }
    }
}

/// Bytes recorded from a device. Commands go nowhere.
pub struct FileLink {
    data: Vec<u8>,
}

impl FileLink {
    pub fn open(path: &Path) -> Result<Self, String> {
        let data = std::fs::read(path).map_err(|e| format!("Cannot read {}: {e}", path.display()))?;
        Ok(Self { data })
    }
}

impl Link for FileLink {
    fn write(&mut self, _: &[u8]) -> Result<(), String> {
        Ok(())
    }

    fn read(&mut self, _: Duration) -> Result<Vec<u8>, String> {
        if self.data.is_empty() {
            return Err("The recording has no more analyzer data.".into());
        }
        Ok(std::mem::take(&mut self.data))
    }
}

/// The serial pins of a running virtual board.
pub struct ChannelLink {
    pub tx: Sender<u8>,
    pub rx: Receiver<u8>,
}

impl Link for ChannelLink {
    fn write(&mut self, b: &[u8]) -> Result<(), String> {
        b.iter().try_for_each(|b| self.tx.send(*b)).map_err(|_| "The virtual board has stopped.".into())
    }

    fn read(&mut self, wait: Duration) -> Result<Vec<u8>, String> {
        match self.rx.recv_timeout(wait) {
            Ok(first) => Ok(std::iter::once(first).chain(self.rx.try_iter()).collect()),
            Err(RecvTimeoutError::Timeout) => Ok(Vec::new()),
            Err(RecvTimeoutError::Disconnected) => Err("The virtual board has stopped.".into()),
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PortInfo {
    pub name: String,
    pub detail: String,
}

pub fn ports() -> Result<Vec<PortInfo>, String> {
    let mut list: Vec<_> = serialport::available_ports()
        .map_err(|e| format!("Cannot list the serial ports: {e}"))?
        .into_iter()
        .map(|p| {
            let detail = match p.port_type {
                serialport::SerialPortType::UsbPort(usb) => {
                    let text = [usb.manufacturer, usb.product].into_iter().flatten().collect::<Vec<_>>().join(" ");
                    let text = if text.is_empty() { "USB serial port".into() } else { text };
                    format!("{text} ({:04x}:{:04x})", usb.vid, usb.pid)
                }
                serialport::SerialPortType::BluetoothPort => "Bluetooth".into(),
                serialport::SerialPortType::PciPort => "Built-in".into(),
                serialport::SerialPortType::Unknown => String::new(),
            };
            PortInfo { name: p.port_name, detail }
        })
        .collect();
    // COM3 before COM10.
    list.sort_by(|a, b| (a.name.len(), &a.name).cmp(&(b.name.len(), &b.name)));
    Ok(list)
}

pub struct Client<L: Link> {
    link: L,
    reply: Duration,
    decoder: Decoder,
    /// When the last bytes arrived.
    heard: Instant,
    frames: VecDeque<Frame>,
    captures: VecDeque<Frame>,
    /// Console output of a system. Other images send none, only noise.
    text: Vec<u8>,
    /// The last command went out more than once, so the device may have run it already.
    repeated: bool,
    /// The last typed byte was the first one of a frame marker.
    typed_a5: bool,
    /// Set after a link error. No further command can work.
    pub lost: bool,
}

impl<L: Link> Client<L> {
    pub fn new(link: L, reply: Duration) -> Self {
        Self {
            link,
            reply,
            decoder: Decoder::default(),
            heard: Instant::now(),
            frames: VecDeque::new(),
            captures: VecDeque::new(),
            text: Vec::new(),
            repeated: false,
            typed_a5: false,
            lost: false,
        }
    }

    /// Returns whether any bytes arrived.
    pub fn receive(&mut self, wait: Duration) -> Result<bool, String> {
        let bytes = self.link.read(wait).inspect_err(|_| self.lost = true)?;
        for item in self.decoder.push_all(&bytes) {
            match item {
                Item::Frame(frame) if frame.kind == CAPTURE => self.captures.push_back(frame),
                Item::Frame(frame) => self.frames.push_back(frame),
                Item::Text(text) => self.text.extend(text),
            }
        }
        if !bytes.is_empty() {
            self.heard = Instant::now();
        } else if self.quiet() && !self.decoder.capture_started() {
            // A frame has no pauses, so this was text.
            self.text.extend(self.decoder.release());
        }
        let excess = self.text.len().saturating_sub(MAX_TEXT);
        self.text.drain(..excess);
        Ok(!bytes.is_empty())
    }

    /// Whether nothing arrived for a while.
    pub fn quiet(&self) -> bool {
        self.heard.elapsed() >= self.reply / 5
    }

    pub fn take_text(&mut self) -> Vec<u8> {
        std::mem::take(&mut self.text)
    }

    /// Takes the latest reply of this kind that nobody waited for.
    pub fn late_reply(&mut self, kind: u8) -> Option<Frame> {
        self.frames.drain(..).rfind(|frame| frame.kind == kind | REPLY)
    }

    /// Sends a command without waiting for a reply.
    pub fn send(&mut self, kind: u8, payload: &[u8]) -> Result<(), String> {
        self.write(&encode(kind, payload))
    }

    fn write(&mut self, bytes: &[u8]) -> Result<(), String> {
        self.link.write(bytes).inspect_err(|_| self.lost = true)
    }

    /// Sends typed bytes to a system. Its receiver takes A5 5A for the start of a frame, unless
    /// there is a pause between the two.
    pub fn send_text(&mut self, text: &[u8]) -> Result<(), String> {
        for part in text.split_inclusive(|b| *b == 0xa5) {
            if self.typed_a5 && part[0] == 0x5a {
                std::thread::sleep(self.reply / 5);
            }
            self.write(part)?;
            self.typed_a5 = part.ends_with(&[0xa5]);
        }
        Ok(())
    }

    /// Asks for an analyzer and a system, and returns the identity of each that answers.
    fn hello(&mut self) -> Result<(Option<Frame>, Option<Frame>), String> {
        let end = Instant::now() + self.reply * 15 / 4;
        let mut found = (None, None);
        for _ in 0..TRIES {
            self.send(IDENTIFY, &[])?;
            self.send(system::IDENTIFY, &[])?;
            let mut deadline = end.min(Instant::now() + self.reply);
            loop {
                while let Some(frame) = self.frames.pop_front() {
                    let place = match frame.kind {
                        k if k == IDENTIFY | REPLY => &mut found.0,
                        k if k == system::IDENTIFY | REPLY => &mut found.1,
                        _ => continue,
                    };
                    if place.is_none() {
                        *place = Some(frame);
                        // The other one answers next, if there is one.
                        deadline = deadline.min(Instant::now() + self.reply / 4);
                    }
                }
                let left = deadline.saturating_duration_since(Instant::now());
                if left.is_zero() || found.0.is_some() && found.1.is_some() {
                    break;
                }
                match self.receive(left.min(self.reply / 10)) {
                    Err(_) if found != (None, None) => return Ok(found),
                    result => result?,
                };
            }
            if found != (None, None) {
                return Ok(found);
            }
        }
        Err(NO_RESPONSE.into())
    }

    /// Forgets an unfinished frame after a long silence. Returns whether it was a capture.
    fn drop_stalled(&mut self) -> bool {
        if self.decoder.pending() == 0 || self.heard.elapsed() < self.reply {
            return false;
        }
        let capture = self.decoder.capture_started();
        self.decoder.give_up();
        capture
    }

    /// Sends a command until its reply arrives. The core ignores commands while it sends a
    /// capture, so after other traffic the command is repeated as soon as the line is quiet.
    /// Returns nothing when a capture arrives instead of the reply to a capture command.
    pub fn request(&mut self, kind: u8, payload: &[u8]) -> Result<Option<Frame>, String> {
        let bytes = encode(kind, payload);
        let end = Instant::now() + self.reply * 15 / 4;
        let mut silent = 0;
        let mut sent = 0;
        while silent < TRIES && Instant::now() < end {
            self.write(&bytes)?;
            sent += 1;
            self.repeated = sent > 1;
            let deadline = end.min(Instant::now() + self.reply);
            let mut active = false;
            loop {
                while let Some(frame) = self.frames.pop_front() {
                    if frame.kind == kind | REPLY {
                        return Ok(Some(frame));
                    }
                }
                if !self.captures.is_empty() && matches!(kind, ARM | TRIGGER_NOW) {
                    return Ok(None);
                }
                let left = deadline.saturating_duration_since(Instant::now());
                if left.is_zero() {
                    break;
                }
                if self.receive(left.min(self.reply / 10))? {
                    active = true;
                } else if active {
                    break;
                }
            }
            if !active {
                silent += 1;
            }
        }
        Err(NO_RESPONSE.into())
    }

    /// State and error of a command other than identify.
    fn command(&mut self, kind: u8, payload: &[u8]) -> Result<Option<(u8, u8)>, String> {
        match self.request(kind, payload)? {
            None => Ok(None),
            Some(frame) => match frame.payload[..] {
                [state, error] => Ok(Some((state, error))),
                _ => Err("The analyzer sent a damaged reply.".into()),
            },
        }
    }

    pub fn identify(&mut self) -> Result<Identity, String> {
        let frame = self.request(IDENTIFY, &[])?.ok_or(NO_RESPONSE)?;
        parse_identity(&frame.payload)
    }

    fn explain(error: u8) -> String {
        match error {
            ERROR_BUSY => "The analyzer is busy with an earlier capture. Wait for it or stop it first.".into(),
            _ => "The analyzer rejected the settings. Rebuild the debug image.".into(),
        }
    }

    /// Configures the trigger and arms. A capture that is still arriving is kept, and the
    /// caller has to fetch it first.
    pub fn start(&mut self, s: &Settings) -> Result<(), String> {
        let payload = configure_payload(s)?;
        if !self.captures.is_empty() {
            return Err(Self::explain(ERROR_BUSY));
        }
        match self.command(CONFIGURE, &payload)? {
            Some((_, 0)) => {}
            Some((_, error)) => return Err(Self::explain(error)),
            None => return Err(NO_RESPONSE.into()),
        }
        if !self.captures.is_empty() {
            return Err(Self::explain(ERROR_BUSY));
        }
        self.arm()
    }

    fn arm(&mut self) -> Result<(), String> {
        match self.command(ARM, &[])? {
            // A fast trigger can overtake a lost reply.
            None | Some((_, 0)) => Ok(()),
            Some((state, ERROR_BUSY)) if self.repeated && state >= STATE_ARMED => Ok(()),
            Some((_, error)) => Err(Self::explain(error)),
        }
    }

    pub fn stop(&mut self) -> Result<(), String> {
        self.command(STOP, &[])?;
        self.captures.clear();
        Ok(())
    }

    pub fn trigger_now(&mut self) -> Result<(), String> {
        match self.command(TRIGGER_NOW, &[])? {
            Some((STATE_IDLE, _)) if self.captures.is_empty() => Err("The analyzer is not waiting for a trigger.".into()),
            _ => Ok(()),
        }
    }

    /// Waits for capture data. Returns nothing if no complete capture arrived in time, and an
    /// error if one broke off.
    pub fn poll(&mut self, map: &ScopeMap, wait: Duration) -> Result<Option<Capture>, String> {
        let end = Instant::now() + wait;
        while self.captures.is_empty() {
            let left = end.saturating_duration_since(Instant::now());
            if left.is_zero() {
                return Ok(None);
            }
            self.receive(left.min(self.reply))?;
            self.frames.clear();
            if self.drop_stalled() {
                return Err(CUT_SHORT.into());
            }
        }
        let frame = self.captures.pop_front().unwrap();
        Capture::parse(map.clone(), &frame.payload).map(Some)
    }
}

#[derive(Clone, Debug)]
pub enum Command {
    Start(Settings),
    TriggerNow,
    Stop,
    System(SystemCommand),
    Close,
}

#[derive(Clone, Debug)]
pub enum Event {
    /// The map is missing if this project did not build the image.
    Connected(Identity, Option<ScopeMap>),
    Armed,
    /// Capture data has started to arrive. Sent repeatedly on a slow link.
    Receiving { received: usize, total: usize },
    Captured(Capture),
    Stopped,
    /// From the system on the same line. It may be there with or without an analyzer.
    System(SystemEvent),
    /// The worker continues unless the link is gone. Then it closes the event channel.
    Failed(String),
}

const POLL: Duration = Duration::from_millis(50);

/// Runs a client on its own thread. `wake` is called after every event.
pub fn spawn(
    link: Box<dyn Link>,
    project: PathBuf,
    reply: Duration,
    wake: impl Fn() + Send + 'static,
) -> (Sender<Command>, Receiver<Event>) {
    let (commands, inbox) = channel();
    let (tx, events) = channel();
    std::thread::spawn(move || {
        let mut client = Client::new(link, reply);
        let send = |event| {
            let _ = tx.send(event);
            wake();
        };
        if let Err(e) = session(&mut client, &project, &inbox, &send) {
            send(Event::Failed(e));
        }
        // The receiver learns from the closed channel that the session is over.
        drop(tx);
        wake();
    });
    (commands, events)
}

fn session(
    client: &mut Client<Box<dyn Link>>,
    project: &Path,
    inbox: &Receiver<Command>,
    send: &impl Fn(Event),
) -> Result<(), String> {
    let (analyzer, found) = client.hello()?;
    let mut has_analyzer = analyzer.is_some();
    let mut map = None;
    if let Some(frame) = analyzer {
        let id = parse_identity(&frame.payload)?;
        map = ScopeMap::find(project, &id.hash)?;
        send(Event::Connected(id, map.clone()));
    }
    let tell = |event| send(Event::System(event));
    let mut system = system::Follower::default();
    if let Some(frame) = found {
        match Board::parse(&frame.payload) {
            Ok(board) => system.connected(board, &tell),
            Err(e) => tell(SystemEvent::Failed(e)),
        }
    }
    let mut armed = false;
    let mut received = 0;
    // Commands that arrived while a program was loaded.
    let waiting = RefCell::new(VecDeque::new());
    let take = || match inbox.try_recv() {
        Ok(command) => Some(command),
        Err(TryRecvError::Empty) => None,
        Err(TryRecvError::Disconnected) => Some(Command::Close),
    };
    let interrupted = || {
        let mut waiting = waiting.borrow_mut();
        let ends = |c: &Command| matches!(c, Command::Close | Command::System(SystemCommand::Stop));
        while !waiting.iter().any(ends) {
            let Some(command) = take() else { return false };
            waiting.push_back(command);
        }
        true
    };
    loop {
        let queued = waiting.borrow_mut().pop_front();
        let command = queued.or_else(take);
        let command_given = command.is_some();
        let result = match command {
            Some(Command::Close) => {
                if armed {
                    let _ = client.stop();
                }
                return Ok(());
            }
            Some(Command::System(command)) => match system.run(client, project, command, &interrupted, &tell) {
                Err(e) if client.lost => Err(e),
                // Already reported.
                _ => Ok(()),
            },
            Some(Command::Stop | Command::TriggerNow) if !has_analyzer => Err(NO_ANALYZER.into()),
            Some(Command::Start(s)) => start(client, project, &mut has_analyzer, &mut map, &s, send).map(|_| {
                armed = true;
                send(Event::Armed);
            }),
            Some(Command::Stop) => client.stop().map(|_| {
                armed = false;
                send(Event::Stopped);
            }),
            Some(Command::TriggerNow) => client.trigger_now(),
            None => system.follow(client, !armed, &tell).and_then(|_| match &map {
                Some(map) if armed => client.poll(map, POLL).map(|capture| {
                    if let Some(capture) = capture {
                        armed = false;
                        send(Event::Captured(capture));
                    } else if client.decoder.pending() > received {
                        send(Event::Receiving { received: client.decoder.pending(), total: capture_len(map) });
                    }
                    received = client.decoder.pending();
                }),
                // Reading also notices an unplugged cable.
                _ => client.receive(POLL).map(|_| {
                    client.drop_stalled();
                    system.look(client, &tell);
                    client.frames.clear();
                    client.captures.clear();
                }),
            }),
        };
        system.pass_text(client, &tell);
        if let Err(e) = result {
            if client.lost {
                return Err(e);
            }
            // A damaged capture also ends the wait.
            armed &= command_given;
            send(Event::Failed(e));
        }
    }
}

fn start(
    client: &mut Client<Box<dyn Link>>,
    project: &Path,
    has_analyzer: &mut bool,
    map: &mut Option<ScopeMap>,
    s: &Settings,
    send: &impl Fn(Event),
) -> Result<(), String> {
    // The board may have been programmed with another image while the port stayed open.
    let id = match client.identify() {
        Err(_) if !*has_analyzer && !client.lost => return Err(NO_ANALYZER.into()),
        result => result?,
    };
    let found = ScopeMap::find(project, &id.hash)?;
    if found != *map || !*has_analyzer {
        (*map, *has_analyzer) = (found, true);
        send(Event::Connected(id, map.clone()));
    }
    let Some(map) = map else {
        return Err(OTHER_PROJECT.into());
    };
    check_image(map, s)?;
    client.start(s)
}

pub const OTHER_PROJECT: &str = "This image was not built from this project. Make a debug build and load it.";

/// The settings may have changed since the image was built. Only the trigger can change freely.
pub fn check_image(map: &ScopeMap, s: &Settings) -> Result<(), String> {
    if s.map(&map.top).hash() == map.hash() {
        return Ok(());
    }
    Err("The board runs an image with other probes, clock or depth. Make a debug build and load it.".into())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::scope::protocol::{crc16, encode};
    use crate::scope::settings::Probe;
    use std::collections::VecDeque;
    use std::sync::{Arc, Mutex};

    const FAST: Duration = Duration::from_millis(60);

    #[derive(Default)]
    struct State {
        hash: [u8; 8],
        state: u8,
        configured: Option<Vec<u8>>,
        out: VecDeque<u8>,
        received: Vec<u8>,
        /// Replies that get lost on the way.
        drop: usize,
        /// The device ignores commands until this many bytes have been read.
        sending: usize,
        noise: bool,
        unplugged: bool,
        never_triggers: bool,
        slow: bool,
        /// The next capture stops after this many bytes, as after a reset of the board.
        cut: Option<usize>,
    }

    /// Behaves like the core in front of 8 probes and 256 samples.
    #[derive(Clone, Default)]
    struct Fake(Arc<Mutex<State>>);

    impl Fake {
        fn new(map: &ScopeMap) -> Self {
            let fake = Self::default();
            fake.0.lock().unwrap().hash = map.hash();
            fake
        }
    }

    impl State {
        fn send(&mut self, kind: u8, payload: &[u8]) {
            self.out.extend(encode(kind, payload));
        }

        fn capture(&mut self, forced: bool) {
            let config = self.configured.clone().unwrap();
            // The trigger code of probe 0 shows up in the data, so a test can tell captures apart.
            let mut payload = vec![config[0], config[1], forced.into()];
            payload.extend((0..256).map(|_| config[2] & 15));
            self.state = STATE_IDLE;
            self.send(CAPTURE, &payload);
            if let Some(length) = self.cut.take() {
                self.out.truncate(length);
            }
        }
    }

    impl Link for Fake {
        fn write(&mut self, b: &[u8]) -> Result<(), String> {
            let mut s = self.0.lock().unwrap();
            if s.unplugged {
                return Err("The port is gone.".into());
            }
            if s.sending > 0 || s.noise {
                return Ok(());
            }
            assert_eq!(b[..2], [0xa5, 0x5a]);
            assert_eq!(crc16(&b[2..b.len() - 2]).to_le_bytes(), b[b.len() - 2..]);
            let (kind, payload) = (b[2], &b[5..b.len() - 2]);
            s.received.push(kind);
            let mut error = 0;
            match kind {
                CONFIGURE if s.state != STATE_IDLE => error = ERROR_BUSY,
                CONFIGURE => s.configured = Some(payload.to_vec()),
                ARM if s.state != STATE_IDLE => error = ERROR_BUSY,
                ARM => s.state = STATE_ARMED,
                STOP => s.state = STATE_IDLE,
                _ => {}
            }
            let reply = if kind == IDENTIFY {
                let mut p = vec![1, 8, 8];
                p.extend(83_333u32.to_le_bytes());
                p.extend(s.hash);
                p
            } else {
                vec![s.state, error]
            };
            if s.drop > 0 {
                s.drop -= 1;
            } else {
                s.send(kind | REPLY, &reply);
            }
            if s.state == STATE_ARMED && (kind == TRIGGER_NOW || kind == ARM && !s.never_triggers) {
                s.capture(kind == TRIGGER_NOW);
            }
            Ok(())
        }

        fn read(&mut self, wait: Duration) -> Result<Vec<u8>, String> {
            let mut s = self.0.lock().unwrap();
            if s.unplugged {
                return Err("The port is gone.".into());
            }
            if s.noise {
                drop(s);
                std::thread::sleep(Duration::from_millis(1));
                let seed = Instant::now().elapsed().as_nanos() as u8;
                return Ok((0..40).map(|i: u8| i.wrapping_mul(73) ^ seed ^ 0xa5).collect());
            }
            let n = s.out.len().min(61);
            if n > 0 {
                s.sending = s.sending.saturating_sub(n);
                let bytes = s.out.drain(..n).collect();
                if s.slow {
                    drop(s);
                    std::thread::sleep(Duration::from_millis(30));
                }
                return Ok(bytes);
            }
            drop(s);
            std::thread::sleep(wait);
            Ok(Vec::new())
        }
    }

    fn settings(trigger: &str) -> Settings {
        Settings {
            version: 1,
            board: Some("ice40hx8k".into()),
            pins: None,
            clock: "clk".into(),
            clock_hz: 12_000_000,
            depth: 256,
            pre: 10,
            take_uart: false,
            probes: vec![
                Probe { name: "go".into(), msb: 0, lsb: 0, trigger: trigger.into() },
                Probe { name: "n".into(), msb: 6, lsb: 0, trigger: "xxxxxxx".into() },
            ],
        }
    }

    fn client(fake: &Fake) -> Client<Fake> {
        Client::new(fake.clone(), FAST)
    }

    fn capture(c: &mut Client<Fake>, map: &ScopeMap) -> Capture {
        let end = Instant::now() + Duration::from_secs(2);
        while Instant::now() < end {
            if let Some(capture) = c.poll(map, FAST).unwrap() {
                return capture;
            }
        }
        panic!("no capture");
    }

    #[test]
    fn full_session() {
        let map = settings("1").map("demo");
        let mut c = client(&Fake::new(&map));
        let id = c.identify().unwrap();
        assert_eq!((id.width, id.depth, id.hash), (8, 256, map.hash()));
        c.start(&settings("1")).unwrap();
        let first = capture(&mut c, &map);
        assert_eq!((first.trigger, first.forced, first.samples[0]), (10, false, 2));
        c.start(&settings("f")).unwrap();
        assert_eq!(capture(&mut c, &map).samples[0], 4);
        assert_eq!(c.poll(&map, FAST).unwrap(), None);
    }

    #[test]
    fn forced_and_stopped() {
        let map = settings("1").map("demo");
        let fake = Fake::new(&map);
        fake.0.lock().unwrap().never_triggers = true;
        let mut c = client(&fake);
        c.start(&settings("1")).unwrap();
        assert_eq!(c.poll(&map, FAST).unwrap(), None);
        c.trigger_now().unwrap();
        assert!(capture(&mut c, &map).forced);
        c.start(&settings("1")).unwrap();
        c.stop().unwrap();
        assert_eq!(fake.0.lock().unwrap().state, STATE_IDLE);
    }

    #[test]
    fn lost_reply_is_retried() {
        let map = settings("1").map("demo");
        let fake = Fake::new(&map);
        fake.0.lock().unwrap().drop = 1;
        let mut c = client(&fake);
        c.identify().unwrap();
        // The core is already armed when a repeated arm command reaches it.
        let mut s = settings("1");
        for never_triggers in [true, false] {
            let fake = Fake::new(&map);
            fake.0.lock().unwrap().never_triggers = never_triggers;
            let mut c = client(&fake);
            c.request(CONFIGURE, &configure_payload(&s).unwrap()).unwrap();
            fake.0.lock().unwrap().drop = 1;
            c.arm().unwrap();
            s.pre = 11;
        }
        fake.0.lock().unwrap().drop = 3;
        assert_eq!(c.identify().unwrap_err(), "No response. Check the port, the capture clock and its frequency.");
        assert_eq!(fake.0.lock().unwrap().received.iter().filter(|k| **k == IDENTIFY).count(), 5);
    }

    #[test]
    fn chatty_port_times_out() {
        let fake = Fake::default();
        fake.0.lock().unwrap().noise = true;
        let start = Instant::now();
        let mut c = Client::new(fake, SERIAL_REPLY);
        assert!(c.identify().unwrap_err().contains("No response"));
        assert!(start.elapsed() < Duration::from_secs(2), "{:?}", start.elapsed());
    }

    #[test]
    fn busy_is_reported() {
        let map = settings("1").map("demo");
        let fake = Fake::new(&map);
        fake.0.lock().unwrap().state = STATE_ARMED;
        let err = client(&fake).start(&settings("1")).unwrap_err();
        assert!(err.contains("busy"), "{err}");
    }

    #[test]
    fn late_connect() {
        let map = settings("1").map("demo");
        let fake = Fake::new(&map);
        {
            let mut s = fake.0.lock().unwrap();
            s.out = (0..3000u32).map(|i| (i * 31) as u8).collect();
            s.sending = 3000;
        }
        assert_eq!(client(&fake).identify().unwrap().hash, map.hash());
    }

    #[test]
    fn capture_cut_short() {
        let map = settings("1").map("demo");
        let fake = Fake::new(&map);
        fake.0.lock().unwrap().cut = Some(100);
        let mut c = client(&fake);
        c.start(&settings("1")).unwrap();
        let start = Instant::now();
        let error = loop {
            match c.poll(&map, FAST) {
                Ok(None) => assert!(start.elapsed() < Duration::from_secs(2)),
                Ok(Some(_)) => panic!("a whole capture"),
                Err(e) => break e,
            }
        };
        assert!(error.contains("cut short"), "{error}");
        // Commands work at once, also without the pause.
        c.start(&settings("f")).unwrap();
        assert_eq!(capture(&mut c, &map).samples[0], 4);
        fake.0.lock().unwrap().cut = Some(100);
        c.start(&settings("1")).unwrap();
        assert_eq!(c.identify().unwrap().hash, map.hash());
    }

    #[test]
    fn start_does_not_discard_a_running_capture() {
        let map = settings("1").map("demo");
        let fake = Fake::new(&map);
        let mut c = client(&fake);
        c.start(&settings("1")).unwrap();
        fake.0.lock().unwrap().sending = 200;
        let error = c.start(&settings("f")).unwrap_err();
        assert!(error.contains("busy"), "{error}");
        assert_eq!(capture(&mut c, &map).samples[0], 2);
        c.start(&settings("f")).unwrap();
        assert_eq!(capture(&mut c, &map).samples[0], 4);
    }

    // ---- The worker thread

    #[test]
    fn another_image_is_noticed() {
        let map = settings("1").map("demo");
        let w = Worker::new("another", &map, true);
        assert!(matches!(w.next(), Event::Connected(_, Some(m)) if m == map));
        // The board gets another image with the same width and depth while the port stays open.
        let mut other = settings("1");
        other.probes[1].name = "m".into();
        let new = other.map("demo");
        new.save(&w.dir).unwrap();
        w.fake.0.lock().unwrap().hash = new.hash();
        w.tx.send(Command::Start(settings("1"))).unwrap();
        assert!(matches!(w.next(), Event::Connected(_, Some(m)) if m == new));
        assert!(matches!(w.next(), Event::Failed(e) if e.contains("debug build")));
        assert!(!w.fake.0.lock().unwrap().received.contains(&ARM));
        w.tx.send(Command::Start(other)).unwrap();
        assert!(matches!(w.next(), Event::Armed));
        assert!(matches!(w.next(), Event::Captured(c) if c.map == new));
    }

    #[test]
    fn slow_capture_reports_progress() {
        let map = settings("1").map("demo");
        let w = Worker::new("progress", &map, true);
        assert!(matches!(w.next(), Event::Connected(..)));
        w.fake.0.lock().unwrap().slow = true;
        w.tx.send(Command::Start(settings("1"))).unwrap();
        let mut seen = Vec::new();
        loop {
            match w.next() {
                Event::Receiving { received, total } => {
                    assert!(received < total && total == 259 + 7, "{received} of {total}");
                    seen.push(received);
                }
                Event::Captured(_) => break,
                Event::Armed => assert!(seen.is_empty()),
                other => panic!("{other:?}"),
            }
        }
        assert!(!seen.is_empty() && seen.windows(2).all(|w| w[0] < w[1]), "{seen:?}");
    }

    struct Worker {
        fake: Fake,
        dir: PathBuf,
        tx: Sender<Command>,
        rx: Receiver<Event>,
    }

    impl Worker {
        fn new(tag: &str, map: &ScopeMap, saved: bool) -> Self {
            let dir = std::env::temp_dir().join(format!("ff scope client {tag} {}", std::process::id()));
            let _ = std::fs::remove_dir_all(&dir);
            std::fs::create_dir_all(&dir).unwrap();
            if saved {
                map.save(&dir).unwrap();
            }
            let fake = Fake::new(map);
            let (tx, rx) = spawn(Box::new(fake.clone()), dir.clone(), FAST, || {});
            Self { fake, dir, tx, rx }
        }

        fn next(&self) -> Event {
            self.rx.recv_timeout(Duration::from_secs(3)).expect("an event")
        }
    }

    impl Drop for Worker {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.dir);
        }
    }

    #[test]
    fn worker_session() {
        let map = settings("1").map("demo");
        let w = Worker::new("session", &map, true);
        assert!(matches!(w.next(), Event::Connected(_, Some(m)) if m == map));
        w.tx.send(Command::Start(settings("1"))).unwrap();
        assert!(matches!(w.next(), Event::Armed));
        assert!(matches!(w.next(), Event::Captured(c) if c.samples.len() == 256));
        w.fake.0.lock().unwrap().never_triggers = true;
        w.tx.send(Command::Start(settings("r"))).unwrap();
        assert!(matches!(w.next(), Event::Armed));
        w.tx.send(Command::Stop).unwrap();
        assert!(matches!(w.next(), Event::Stopped));
        // Other probes need another image.
        let mut other = settings("1");
        other.probes[1].name = "m".into();
        w.tx.send(Command::Start(other)).unwrap();
        assert!(matches!(w.next(), Event::Failed(e) if e.contains("debug build")));
        // Closing must not leave the core armed.
        w.tx.send(Command::Start(settings("1"))).unwrap();
        assert!(matches!(w.next(), Event::Armed));
        w.tx.send(Command::Close).unwrap();
        assert!(w.rx.recv_timeout(Duration::from_secs(3)).is_err());
        assert_eq!(w.fake.0.lock().unwrap().state, STATE_IDLE);
    }

    #[test]
    fn unknown_map() {
        let map = settings("1").map("demo");
        let w = Worker::new("unknown", &map, false);
        assert!(matches!(w.next(), Event::Connected(_, None)));
        w.tx.send(Command::Start(settings("1"))).unwrap();
        assert!(matches!(w.next(), Event::Failed(e) if e.contains("debug build")));
        assert!(!w.fake.0.lock().unwrap().received.contains(&ARM));
    }

    #[test]
    fn unplugged() {
        let map = settings("1").map("demo");
        for armed in [false, true] {
            let w = Worker::new(&format!("unplugged {armed}"), &map, true);
            assert!(matches!(w.next(), Event::Connected(..)));
            if armed {
                w.fake.0.lock().unwrap().never_triggers = true;
                w.tx.send(Command::Start(settings("1"))).unwrap();
                assert!(matches!(w.next(), Event::Armed));
            }
            w.fake.0.lock().unwrap().unplugged = true;
            assert!(matches!(w.next(), Event::Failed(e) if e.contains("gone")));
            assert!(matches!(w.rx.recv_timeout(Duration::from_secs(3)), Err(std::sync::mpsc::RecvTimeoutError::Disconnected)));
        }
    }

    #[test]
    fn recordings_replay_and_end() {
        let map = settings("1").map("demo");
        let path = std::env::temp_dir().join(format!("ff scope recording {}.bin", std::process::id()));
        let mut identity = vec![1, 8, 8];
        identity.extend(map.period_ps.to_le_bytes());
        identity.extend(map.hash());
        let mut capture = vec![3, 0, 0];
        capture.extend([7; 256]);
        let mut bytes = encode(IDENTIFY | REPLY, &identity);
        bytes.extend(encode(CONFIGURE | REPLY, &[0, 0]));
        bytes.extend(encode(CAPTURE, &capture));
        std::fs::write(&path, bytes).unwrap();
        let mut c = Client::new(FileLink::open(&path).unwrap(), FAST);
        std::fs::remove_file(&path).unwrap();
        assert_eq!(c.identify().unwrap().hash, map.hash());
        assert_eq!(c.poll(&map, FAST).unwrap().unwrap().trigger, 3);
        assert!(c.poll(&map, FAST).unwrap_err().contains("recording"));
        assert!(FileLink::open(&path).is_err());
    }
}
