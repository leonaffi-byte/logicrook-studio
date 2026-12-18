// SPDX-License-Identifier: MPL-2.0
//! The live analyzer and systems on the virtual board.
use super::*;
use fpgaflow_studio::scope::client::ChannelLink;
use fpgaflow_studio::system;

/// Simulated clocks per step that keep the window responsive. The step adapts to the design.
const FIRST_BATCH: u32 = 1000;
const MAX_BATCH: u32 = 100_000;
/// A system ignores its serial line for the first 1024 clocks.
const START_UP: u64 = 2000;

/// A debug design on the board. The source and the port map in the window stay as they are.
pub(super) struct Attached {
    pub source: String,
    pub adapter: Adapter,
    pub batch: u32,
    /// What the panel says about the serial line.
    pub user: &'static str,
    outgoing: Receiver<u8>,
    incoming: mpsc::Sender<u8>,
}

impl Attached {
    /// What to simulate next: a byte to send, if any, and a number of clocks. One byte needs the
    /// line for ten bits. Nothing once the other side has disconnected.
    pub fn step(&self, cycles: u64) -> Option<Vec<(Option<u8>, u32)>> {
        let wait = vec![(None, self.batch)];
        if cycles < START_UP {
            return Some(wait);
        }
        let time = self.adapter.divider * 10 + 1;
        let mut steps = Vec::new();
        while steps.is_empty() || (steps.len() as u32 + 1) * time <= self.batch {
            match self.outgoing.try_recv() {
                Ok(byte) => steps.push((Some(byte), time)),
                Err(TryRecvError::Empty) => break,
                Err(TryRecvError::Disconnected) if steps.is_empty() => return None,
                Err(TryRecvError::Disconnected) => break,
            }
        }
        Some(if steps.is_empty() { wait } else { steps })
    }

    pub fn receive(&self, bytes: impl Iterator<Item = u8>) {
        for byte in bytes {
            // The next step notices a closed link.
            let _ = self.incoming.send(byte);
        }
    }

    pub fn adapt(&mut self, took: Duration) {
        if took < Duration::from_millis(25) {
            self.batch = (self.batch * 2).min(MAX_BATCH);
        } else if took > Duration::from_millis(80) {
            self.batch = (self.batch / 2).max(FIRST_BATCH);
        }
    }
}

impl VirtualFpga {
    /// Restarts the board with a debug design and returns the analyzer's serial link.
    pub(crate) fn load_scope(&mut self, design: engine::Simulation) -> Result<ChannelLink, String> {
        let is_input = |name: &str| design.ports.iter().any(|p| p.name == name && p.direction == "input");
        let mut adapter = Adapter { custom: true, top: design.top.clone(), ..Default::default() };
        let mut mapped: Vec<(String, String)> = if self.adapter.custom && self.adapter.top == design.top {
            self.adapter.ports.split_ascii_whitespace()
                .map(|item| item.split_once('=').unwrap_or((item, item)))
                .map(|(signal, port)| (signal.into(), port.into()))
                .collect()
        } else {
            let panel = self.layout.ports();
            let known = |name: &str| matches!(name, "clk_n" | "rst" | "rst_n" | "uart_rx") || panel.iter().any(|(k, _, _)| *k == name);
            design.ports.iter().filter(|p| known(&p.name)).map(|p| (p.name.clone(), p.name.clone())).collect()
        };
        // The analyzer has the board's UART. An idle line is high.
        adapter.idle = mapped.iter().filter(|(signal, port)| signal == "uart_rx" && is_input(port)).map(|(_, port)| port.clone()).collect();
        mapped.retain(|(signal, _)| signal != "uart_rx" && signal != "uart_tx");

        let open: Vec<_> = design.ports.iter()
            .filter(|p| p.direction == "input" && !adapter.idle.contains(&p.name) && !mapped.iter().any(|(_, port)| *port == p.name))
            .map(|p| p.name.as_str())
            .collect();
        if !open.is_empty() {
            return Err(format!(
                "Nothing on the virtual board drives {}. Load {} in the Virtual FPGA window and connect every input under Custom ports.",
                open.join(", "), design.top
            ));
        }
        mapped.push(("uart_tx".into(), "ff_scope_tx".into()));
        mapped.push(("uart_rx".into(), "ff_scope_rx".into()));
        adapter.ports = mapped.iter().map(|(signal, port)| format!("{signal}={port}")).collect::<Vec<_>>().join(" ");
        // The analyzer counts capture clocks, the board counts its own.
        let ratio = design.clock_hz.map_or(1., |hz| self.layout.mhz() * 1e6 / hz as f64);
        adapter.divider = (engine::SIMULATED_BIT as f64 * ratio).round() as u32;
        self.attach(design.source, adapter, "The live analyzer uses the UART. Reset runs the source below again.")
    }

    /// Restarts the board with a system and returns its serial link. With an analyzer, both use it.
    pub(crate) fn load_system(&mut self, design: engine::SystemSimulation) -> Result<ChannelLink, String> {
        if let Some(board) = workspace::virtual_boards().find(|b| b.id == design.board) {
            self.select(Some(*board));
        }
        let mut part = adapter::SystemPart {
            wires: system::idle_wires(&design.pins),
            connections: system::connections(&design.pins),
            parameters: String::new(),
            project: None,
        };
        part.wires += &match design.pins.iter().find(|p| p.leds) {
            Some(leds) => format!("    assign led={};\n", leds.port.name),
            None => "    assign led=0;\n".into(),
        };
        let source = match design.scope {
            Some(scope) => scope.source,
            None => {
                part.parameters = format!("#(.CLKS_PER_BIT({})) ", engine::SIMULATED_BIT);
                part.project = Some(design.project);
                String::new()
            }
        };
        let adapter = Adapter {
            custom: true,
            top: design.top,
            ports: "clk uart_rx uart_tx".into(),
            divider: engine::SIMULATED_BIT,
            system: Some(part),
            ..Default::default()
        };
        self.attach(source, adapter, "The System page uses the UART. Reset runs the source below again.")
    }

    fn attach(&mut self, source: String, adapter: Adapter, user: &'static str) -> Result<ChannelLink, String> {
        adapter.instance(&self.layout)?;
        self.reset();
        let (tx, outgoing) = mpsc::channel();
        let (incoming, rx) = mpsc::channel();
        self.scope = Some(Attached { source, adapter, batch: FIRST_BATCH, user, outgoing, incoming });
        self.run = true;
        Ok(ChannelLink { tx, rx })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::engine::{simulation_source, NativeToolchain, Simulation};
    use fpgaflow_studio::scope::client::{spawn, Command, Event, VIRTUAL_REPLY};
    use fpgaflow_studio::scope::protocol::Capture;
    use fpgaflow_studio::scope::settings::{Probe, Settings};
    use fpgaflow_studio::scope::signals::UserPort;
    use fpgaflow_studio::system::{Hex, Program, RunState, System, SystemCommand, SystemEvent};
    use workspace::{BoardPreset, ProjectLang, ProjectTemplate};

    fn root() -> &'static Path {
        Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap()
    }

    fn preset(id: &str) -> BoardPreset {
        *workspace::BOARD_PRESETS.iter().find(|b| b.id == id).unwrap()
    }

    struct Project(PathBuf);
    impl Project {
        fn new(files: Vec<(String, String)>) -> Self {
            static NEXT: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
            let id = NEXT.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
            let dir = std::env::temp_dir().join(format!("ff virtual scope {} {id}", std::process::id()));
            let _ = fs::remove_dir_all(&dir);
            fs::create_dir(&dir).unwrap();
            for (name, text) in files {
                fs::write(dir.join(name), text).unwrap();
            }
            Self(dir)
        }

        /// The counter project with another body.
        fn with_body(body: &str) -> Self {
            let files = workspace::generate_project_files(
                "demo", &preset("icestick").target(), ProjectTemplate::Counter, ProjectLang::Verilog);
            let p = Self::new(files);
            fs::write(p.0.join("demo.v"), format!("module demo(input wire clk, output wire [4:0] led);\n{body}\nendmodule\n")).unwrap();
            p
        }

        fn source(&self, s: &Settings) -> Result<Simulation, String> {
            let request = core::BuildRequest {
                root: root().into(),
                design_dir: Some(self.0.clone()),
                scope: Some(s.clone()),
                ..Default::default()
            };
            simulation_source(&NativeToolchain::detect(root()).unwrap(), &core::read_devices(root()), &request, &Default::default())
        }
    }
    impl Drop for Project {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    fn settings(board: &str, depth: u32, probes: &[(&str, i64, i64, &str)]) -> Settings {
        Settings {
            version: 1,
            board: Some(board.into()),
            pins: None,
            clock: "clk".into(),
            clock_hz: (preset(board).clk_mhz * 1e6) as u64,
            depth,
            pre: 16,
            take_uart: false,
            probes: probes.iter().map(|&(name, msb, lsb, trigger)| {
                Probe { name: name.into(), msb, lsb, trigger: trigger.into() }
            }).collect(),
        }
    }

    struct Bench {
        sim: VirtualFpga,
        commands: mpsc::Sender<Command>,
        events: Receiver<Event>,
    }
    impl Bench {
        fn new(board: &str, project: &Project, s: &Settings) -> Self {
            let mut sim = VirtualFpga::default();
            sim.select(Some(preset(board)));
            let link = sim.load_scope(project.source(s).unwrap()).unwrap();
            let (commands, events) = spawn(Box::new(link), project.0.clone(), VIRTUAL_REPLY, || {});
            let mut bench = Self { sim, commands, events };
            let Event::Connected(_, Some(map)) = bench.event() else { panic!("no probe map") };
            assert_eq!(map, s.map(&map.top));
            bench
        }

        /// Runs the board as the window does until the analyzer reports something.
        fn event(&mut self) -> Event {
            let ctx = egui::Context::default();
            let start = Instant::now();
            while start.elapsed() < Duration::from_secs(240) {
                self.sim.update(root(), &ctx).unwrap();
                match self.events.recv_timeout(Duration::from_millis(1)) {
                    Ok(Event::Failed(e)) => panic!("{e}"),
                    Ok(Event::Receiving { .. }) => {}
                    Ok(event) => return event,
                    Err(_) => {}
                }
            }
            panic!("no event after {} cycles", self.sim.cycles());
        }

        fn capture(&mut self, s: &Settings) -> Capture {
            self.commands.send(Command::Start(s.clone())).unwrap();
            let Event::Armed = self.event() else { panic!("not armed") };
            let Event::Captured(capture) = self.event() else { panic!("no capture") };
            capture
        }
    }

    #[test]
    #[ignore = "requires the native toolchain and Icarus"]
    fn live_scope_on_virtual_board() {
        let project = Project::new(workspace::processor_project(&preset("ice40hx8k"), "cpu_lab").unwrap());
        let mut s = settings("ice40hx8k", 1024, &[("core.cpu_state", 6, 0, "xxxxxxx"), ("core.mem_valid", 0, 0, "r")]);
        s.take_uart = true;
        let mut bench = Bench::new("ice40hx8k", &project, &s);
        let mem_valid = |c: &Capture| {
            let at = c.trigger as usize;
            (c.samples[at - 1] >> 7 & 1, c.samples[at] >> 7 & 1)
        };
        let first = bench.capture(&s);
        assert_eq!((first.trigger, first.forced, first.samples.len()), (16, false, 1024));
        assert_eq!(mem_valid(&first), (0, 1));
        // PicoRV32 states are one-hot.
        assert!(first.samples.iter().all(|v| (v & 0x7f).count_ones() == 1));
        let cycles = bench.sim.cycles();
        s.probes[1].trigger = "f".into();
        let second = bench.capture(&s);
        assert_eq!(mem_valid(&second), (1, 0));
        assert!(bench.sim.cycles() > cycles, "the board restarted");
        assert!(bench.sim.serial_text.is_empty());
    }

    #[test]
    #[ignore = "requires the native toolchain and Icarus"]
    fn full_depth_is_lossless() {
        let project = Project::with_body("reg [31:0] wide;\nalways @(posedge clk) wide <= wide + 32'h01010101;\nassign led = wide[4:0];");
        let s = settings("icestick", 4096, &[("wide", 31, 0, &"x".repeat(32))]);
        let capture = Bench::new("icestick", &project, &s).capture(&s);
        assert_eq!(capture.samples.len(), 4096);
        assert!(capture.samples.windows(2).all(|w| w[1] == w[0].wrapping_add(0x01010101)));
    }

    #[test]
    #[ignore = "requires the native toolchain and Icarus"]
    fn divided_capture_clock() {
        // Neither register has a reset, as is common on parts that power up at zero.
        let project = Project::with_body(
            "reg [1:0] divide;\nalways @(posedge clk) divide <= divide + 1'b1;\nwire slow = divide[1];\n\
             reg [4:0] count;\nalways @(posedge slow) count <= count + 1'b1;\nassign led = count;");
        let mut s = settings("icestick", 256, &[("count", 4, 0, "10101")]);
        s.clock = "slow".into();
        s.clock_hz = 3_000_000;
        let capture = Bench::new("icestick", &project, &s).capture(&s);
        assert_eq!(capture.samples[16], 0b10101);
        assert_eq!(capture.samples[17], 0b10110);
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn pll_is_refused() {
        let project = Project::with_body(
            "wire fast;\nSB_PLL40_CORE #(.FEEDBACK_PATH(\"SIMPLE\"), .DIVR(4'd0), .DIVF(7'd63), .DIVQ(3'd4), .FILTER_RANGE(3'd1))\n\
             pll(.REFERENCECLK(clk), .PLLOUTCORE(fast), .RESETB(1'b1), .BYPASS(1'b0));\n\
             reg [4:0] count;\nalways @(posedge fast) count <= count + 1'b1;\nassign led = count;");
        let mut s = settings("icestick", 256, &[("count", 4, 0, "xxxxx")]);
        s.clock = "fast".into();
        s.clock_hz = 48_000_000;
        let error = project.source(&s).err().unwrap();
        assert!(error.contains("SB_PLL40_CORE"), "{error}");
    }

    fn ports(names: &[(&str, &str)]) -> Simulation {
        Simulation {
            source: String::new(),
            top: "demo".into(),
            ports: names.iter().map(|(name, direction)| UserPort {
                name: name.to_string(), direction: direction.to_string(), msb: 0, lsb: 0,
            }).collect(),
            clock_hz: None,
            warnings: Vec::new(),
            shared: false,
        }
    }

    #[test]
    fn every_input_is_driven() {
        let mut sim = VirtualFpga::default();
        sim.load_scope(ports(&[("clk", "input"), ("rst_n", "input"), ("uart_rx", "input"), ("uart_tx", "output")])).unwrap();
        let instance = |sim: &VirtualFpga| sim.scope.as_ref().unwrap().adapter.instance(&sim.layout).unwrap();
        let text = instance(&sim);
        for part in [".clk(clk)", ".rst_n(~rst)", ".uart_rx(1'b1)", ".ff_scope_tx(uart_tx)", ".ff_scope_rx(uart_rx)", ".DIV(8)"] {
            assert!(text.contains(part), "{part}: {text}");
        }

        let design = [("clock", "input"), ("reset", "input"), ("serial", "input"), ("lights", "output")];
        let error = sim.load_scope(ports(&design)).err().unwrap();
        assert!(error.contains("clock") && error.contains("reset") && error.contains("serial"), "{error}");
        // The user's own port map from the Virtual FPGA window is kept.
        sim.adapter.use_top("demo", &sim.layout);
        sim.adapter.ports = "clk=clock rst=reset uart_rx=serial led=lights".into();
        sim.load_scope(ports(&design)).unwrap();
        let text = instance(&sim);
        for part in [".clock(clk)", ".reset(rst)", ".serial(1'b1)", ".lights(led)", ".ff_scope_rx(uart_rx)"] {
            assert!(text.contains(part), "{part}: {text}");
        }
    }

    // ---- a system

    fn system_project() -> Project {
        let p = Project::new(vec![]);
        workspace::write_files(&p.0, &system::new_project(&preset("ice40hx8k"), "demo", true).unwrap()).unwrap();
        p
    }

    struct SystemBench {
        sim: VirtualFpga,
        commands: mpsc::Sender<Command>,
        events: Receiver<Event>,
        text: String,
        start: Instant,
    }
    impl SystemBench {
        fn new(project: &Project, scope: Option<Settings>) -> Self {
            let start = Instant::now();
            let request = core::BuildRequest { root: root().into(), design_dir: Some(project.0.clone()), scope, ..Default::default() };
            let tc = NativeToolchain::detect(root()).unwrap();
            let design = engine::system_simulation(&tc, &core::read_devices(root()), &request, &Default::default()).unwrap();
            assert_eq!(design.notes, Vec::<String>::new());
            let mut sim = VirtualFpga::default();
            let link = sim.load_system(design).unwrap();
            let (commands, events) = spawn(Box::new(link), project.0.clone(), VIRTUAL_REPLY, || {});
            Self { sim, commands, events, text: String::new(), start }
        }

        fn send(&self, command: SystemCommand) {
            self.commands.send(Command::System(command)).unwrap();
        }

        /// Runs the board until `done` accepts an event or the text so far.
        fn until(&mut self, what: &str, mut done: impl FnMut(&str, Option<&Event>) -> bool) {
            let ctx = egui::Context::default();
            let start = Instant::now();
            while start.elapsed() < Duration::from_secs(120) {
                self.sim.update(root(), &ctx).unwrap();
                let event = self.events.recv_timeout(Duration::from_millis(1)).ok();
                match &event {
                    Some(Event::Failed(e) | Event::System(SystemEvent::Failed(e))) => panic!("{what}: {e}"),
                    Some(Event::System(SystemEvent::Text(t))) => self.text += &String::from_utf8_lossy(t),
                    _ => {}
                }
                if done(&self.text, event.as_ref()) {
                    return;
                }
            }
            panic!("no {what} after {} cycles. Text: {}", self.sim.cycles(), self.text);
        }

        fn expect(&mut self, wanted: &str) {
            self.until(wanted, |text, _| text.contains(wanted));
            self.text.clear();
        }

        fn state(&mut self, wanted: RunState) {
            self.until("state", |_, e| matches!(e, Some(Event::System(SystemEvent::State(s))) if *s == wanted));
        }
    }

    /// The test program that prints f and stops as the next key asks for.
    fn faults(project: &Project) -> Hex {
        let words = fs::read_to_string(root().join("tests/system/programs/faults.hex")).unwrap();
        let mut bytes = words.split_whitespace().flat_map(|w| u32::from_str_radix(w, 16).unwrap().to_le_bytes()).collect::<Vec<_>>();
        bytes.truncate(1024);
        let s = System::load(&project.0).unwrap();
        let data_end = bytes.len() as u32;
        Hex { interface: s.interface_hash(), sources: [0; 8], memory_kb: s.memory_kb, program: Program { bytes, data_end } }
    }

    #[test]
    #[ignore = "requires the native toolchain and Icarus"]
    fn system_on_virtual_board() {
        let project = system_project();
        let mut b = SystemBench::new(&project, None);
        b.expect("Fade speed 4. Press + or - to change it.\r\n");
        let seconds = b.start.elapsed().as_secs_f64();
        println!("first text after {seconds:.1} s");
        assert!(seconds < 10., "{seconds}");
        b.send(SystemCommand::Text(b"+".to_vec()));
        b.expect("Fade speed 5");
        let cycles = b.sim.cycles();
        let start = Instant::now();
        b.send(SystemCommand::Load(faults(&project)));
        b.expect("f");
        println!("loaded 1 KB in {:.1} s", start.elapsed().as_secs_f64());
        assert!(b.sim.cycles() > cycles, "the board restarted");
        // The LEDs follow the block that owns them, and none is unknown.
        assert!(b.sim.led[..16].iter().all(|c| b"01".contains(c)), "{:?}", String::from_utf8_lossy(&b.sim.led));
    }

    #[test]
    #[ignore = "requires the native toolchain and Icarus"]
    fn fault_shows_on_virtual_board() {
        let project = system_project();
        let mut b = SystemBench::new(&project, None);
        b.send(SystemCommand::Load(faults(&project)));
        b.expect("f");
        b.send(SystemCommand::Text(b"2".to_vec()));
        b.state(RunState::Fault(0x1000_9010));
    }

    #[test]
    #[ignore = "requires the native toolchain and Icarus"]
    fn system_with_analyzer() {
        let project = system_project();
        let mut s = settings("ice40hx8k", 256, &[("fade.speed", 7, 0, "xxxxxxxx"), ("fade.wb_ack", 0, 0, "r")]);
        let mut b = SystemBench::new(&project, Some(s.clone()));
        b.expect("change it.\r\n");
        let capture = |b: &mut SystemBench, s: &Settings, key: Option<&[u8]>| {
            b.commands.send(Command::Start(s.clone())).unwrap();
            b.until("arm", |_, e| matches!(e, Some(Event::Armed)));
            if let Some(key) = key {
                b.send(SystemCommand::Text(key.to_vec()));
            }
            let mut found = None;
            b.until("capture", |_, e| {
                if let Some(Event::Captured(c)) = e { found = Some(c.clone()); }
                found.is_some()
            });
            found.unwrap()
        };
        // The program writes the new speed to the block.
        let first = capture(&mut b, &s, Some(b"+"));
        assert_eq!((first.samples[0] & 0xff, first.samples[255] & 0xff), (4, 5));
        b.expect("Fade speed 5");
        b.send(SystemCommand::Load(faults(&project)));
        b.expect("f");
        s.probes[1].trigger = "0".into();
        let second = capture(&mut b, &s, Some(b"p"));
        // The load resets the block.
        assert!(second.samples.iter().all(|v| *v == 0), "{:?}", second.samples[0]);
        b.expect("xxx");
    }
}
