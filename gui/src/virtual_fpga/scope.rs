// SPDX-License-Identifier: MPL-2.0
//! The live analyzer on the virtual board.
use super::*;
use fpgaflow_studio::scope::client::ChannelLink;

/// Simulated clocks per step that keep the window responsive. The step adapts to the design.
const FIRST_BATCH: u32 = 1000;
const MAX_BATCH: u32 = 100_000;

/// A debug design on the board. The source and the port map in the window stay as they are.
pub(super) struct Attached {
    pub source: String,
    pub adapter: Adapter,
    pub batch: u32,
    outgoing: Receiver<u8>,
    incoming: mpsc::Sender<u8>,
}

impl Attached {
    /// The next command byte, and how many clocks to simulate. One byte needs the line for
    /// ten bits, so the next one waits for another step. Nothing once the analyzer has
    /// disconnected.
    pub fn step(&self) -> Option<(Option<u8>, u32)> {
        match self.outgoing.try_recv() {
            Ok(byte) => Some((Some(byte), self.adapter.divider * 10 + 1)),
            Err(TryRecvError::Empty) => Some((None, self.batch)),
            Err(TryRecvError::Disconnected) => None,
        }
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
        adapter.instance(&self.layout)?;

        self.reset();
        let (tx, outgoing) = mpsc::channel();
        let (incoming, rx) = mpsc::channel();
        self.scope = Some(Attached { source: design.source, adapter, batch: FIRST_BATCH, outgoing, incoming });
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
}
