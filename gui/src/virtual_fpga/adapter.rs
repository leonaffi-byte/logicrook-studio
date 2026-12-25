// SPDX-License-Identifier: MPL-2.0
//! Optional named-port adapter for a user's DUT. No expressions or raw HDL
//! are interpolated from the port map.
use super::*;

#[derive(Clone, Default)]
pub(super) struct Adapter {
    pub custom: bool,
    pub vhdl: bool,
    pub top: String,
    pub ports: String,
    pub divider: u32,
    pub files: Vec<PathBuf>,
    /// Inputs held high.
    pub idle: Vec<String>,
    pub system: Option<SystemPart>,
}

/// What only a generated system needs.
#[derive(Clone, Default)]
pub(super) struct SystemPart {
    /// Declares the pins of the blocks, with the levels of unused ones.
    pub wires: String,
    pub connections: String,
    pub parameters: String,
    /// Its sources and its program are copied from this folder.
    pub project: Option<PathBuf>,
}

pub(super) const GROUPS: &[(&str, &str)] = &[
    ("SPI", "spi_cs_n spi_sck spi_mosi spi_miso"),
    ("I2C", "scl sda"),
    ("RAM", "ram_we ram_addr ram_din ram_dout"),
    ("Video", "video_valid video_sof video_rgb"),
];
const MODELS: &str = include_str!("../../../lib/sim/panel.sv");

fn identifier(name: &str) -> bool {
    name.starts_with(|c: char| c.is_ascii_alphabetic() || c == '_')
        && name.chars().all(|c| c.is_ascii_alphanumeric() || c == '_')
}

impl Adapter {
    pub fn maps(&self, signal: &str) -> bool {
        self.custom
            && self
                .ports
                .split_ascii_whitespace()
                .any(|word| word.split('=').next() == Some(signal))
    }

    pub fn use_top(&mut self, top: &str, layout: &Panel) {
        self.top = top.into();
        self.custom = true;
        self.ports = "clk led".into();
        if layout.board.is_some_and(|b| b.clk_n.is_some()) {
            self.ports += " clk_n";
        }
        self.divider = (layout.mhz() * 1e6 / 115200.).round() as u32;
    }

    pub fn instance(&self, layout: &Panel) -> Result<String, String> {
        if !identifier(&self.top) {
            return Err("Enter a simple top module or entity name.".into());
        }
        let mut used = std::collections::BTreeSet::new();
        let mut actual = std::collections::BTreeSet::new();
        let mut ports = Vec::new();
        for item in self.ports.split_ascii_whitespace() {
            let (signal, port) = item.split_once('=').unwrap_or((item, item));
            if !identifier(port) || !actual.insert(port) || !used.insert(signal) {
                return Err(format!("Invalid or duplicate port mapping: {item}"));
            }
            let wire = match signal {
                "clk_n" => "~clk".into(),
                "rst_n" => "~rst".into(),
                "rst" | "uart_rx" | "uart_tx" | "gpio_in" | "gpio_out" => signal.into(),
                s if GROUPS
                    .iter()
                    .any(|(_, group)| group.split_whitespace().any(|k| k == s)) =>
                {
                    signal.into()
                }
                _ => {
                    let Some((_, width, _)) =
                        layout.ports().into_iter().find(|(k, _, _)| *k == signal)
                    else {
                        return Err(format!("No {signal} signal on this panel."));
                    };
                    if matches!(signal, "sw" | "btn") {
                        format!("{signal}[{}:0]", width - 1)
                    } else {
                        signal.into()
                    }
                }
            };
            ports.push(format!(".{port}({wire})"));
        }
        ports.extend(self.idle.iter().map(|port| format!(".{port}(1'b1)")));
        if !used.contains("clk") {
            return Err("Include clk or map it with clk=your_clock.".into());
        }
        for (name, group) in GROUPS.iter().copied().chain([("Display", "an seg")]) {
            if group.split_whitespace().any(|k| used.contains(k))
                && !group.split_whitespace().all(|k| used.contains(k))
            {
                return Err(format!("{name} requires all of {group}."));
            }
        }
        let mut model = String::new();
        if used.contains("uart_rx") || used.contains("uart_tx") {
            if !(4..=100_000).contains(&self.divider) {
                return Err("Set UART clocks per bit between 4 and 100000.".into());
            }
            model += &format!("wire uart_rx,uart_tx;\n    ff_uart_host #(.DIV({})) host(clk,send_byte,uart_rx,uart_tx);\n    ",self.divider);
        }
        if used.contains("scl") {
            model += "tri scl,sda;\n    ff_i2c_target i2c(scl,sda);\n    ";
        }
        if used.contains("spi_sck") {
            model += "wire spi_cs_n,spi_sck,spi_mosi,spi_miso;\n    ff_spi_loop spi(spi_cs_n,spi_sck,spi_mosi,spi_miso);\n    ";
        }
        if used.contains("ram_we") {
            model += "wire ram_we; wire [7:0] ram_addr,ram_din,ram_dout;\n    ff_panel_ram ram(clk,ram_we,ram_addr,ram_din,ram_dout);\n    ";
        }
        if used.contains("video_valid") {
            model += "wire video_valid,video_sof; wire [7:0] video_rgb;\n    ff_video_sink sink(clk,video_valid,video_sof,video_rgb);\n    ";
        }
        if used.contains("gpio_out") {
            model += "wire [7:0] gpio_out;\n    always @(gpio_out) $display(\"BUS:GPIO %02x\",gpio_out);\n    ";
        }
        let none = SystemPart::default();
        let s = self.system.as_ref().unwrap_or(&none);
        Ok(format!("{}{model}{} {}dut({}{});", s.wires, self.top, s.parameters, ports.join(","), s.connections))
    }

    pub fn bench(&self, layout: &Panel, record: bool) -> Result<String, String> {
        let dut = self.instance(layout)?;
        let mut bench = layout.render(
            &dut,
            "cycle; rst=0;",
            self.maps("seg"),
            false,
            record,
            layout.board.is_some_and(|b| b.clk_n.is_some()),
        );
        bench.push_str(MODELS);
        Ok(bench)
    }
}

impl Adapter {
    pub fn is_vhdl(path: &Path) -> bool {
        path.extension()
            .is_some_and(|e| e.eq_ignore_ascii_case("vhdl") || e.eq_ignore_ascii_case("vhd"))
    }
}

impl VirtualFpga {
    pub(super) fn load_top(&mut self, path: &Path, text: String) {
        self.reset();
        self.adapter = Adapter::default();
        self.adapter.vhdl = Adapter::is_vhdl(path);
        self.starter = false;
        if self.adapter.vhdl {
            let name = text
                .lines()
                .find_map(|line| {
                    let mut parts = line.split_ascii_whitespace();
                    if parts.next()?.eq_ignore_ascii_case("entity") {
                        parts.next()
                    } else {
                        None
                    }
                })
                .unwrap_or_default();
            self.adapter
                .use_top(&name.to_ascii_lowercase(), &self.layout);
            if text.contains("-- Target:") {
                if text.contains("uart_tx") {
                    self.adapter.ports += " uart_tx";
                }
                let helper = path.with_file_name("fpgaflow_ibufds.v");
                if text.contains("component fpgaflow_ibufds") && helper.is_file() {
                    self.adapter.files.push(helper);
                }
            }
        } else if let Some(top) = Self::project_top(&text) {
            if text.contains("// Target:") || top == "demo" {
                self.starter = true;
                if text.contains("picorv32 #(") && text.contains("boot_image program_rom") {
                    for file in ["picorv32.v", "boot_image.v"] {
                        let extra = path.with_file_name(file);
                        if extra.is_file() {
                            self.adapter.files.push(extra);
                        }
                    }
                }
                let helper = path.with_file_name("ff_scope.v");
                if text.contains("ff_scope #(") && helper.is_file() {
                    self.adapter.files.push(helper);
                }
            } else if top != "virtual_top" {
                self.adapter.use_top(top, &self.layout);
            }
        }
        self.source = text;
    }

    pub(super) fn instruments(&mut self, ui: &mut egui::Ui) {
        if let Some(scope) = &self.scope {
            ui.label(theme::strong(scope.user));
        } else if self.adapter.maps("uart_rx") {
            ui.horizontal_wrapped(|ui| {
                ui.label(theme::strong("UART RX"));
                ui.add(egui::DragValue::new(&mut self.tx_byte).range(0..=255));
                ui.monospace(format!("0x{:02X}", self.tx_byte));
                if ui
                    .add_enabled(!self.send, egui::Button::new("Send byte"))
                    .clicked()
                {
                    self.send = true;
                    if !self.run {
                        self.step = true;
                    }
                }
                ui.label(theme::small(format!(
                    "8N1 · allow {} cycles",
                    self.adapter.divider * 10 + 1
                )));
            });
        }
        if self.adapter.maps("gpio_in") {
            ui.horizontal_wrapped(|ui| {
                ui.label(theme::strong("Expansion input"));
                for bit in (0..8).rev() {
                    if ui
                        .selectable_label(self.gpio & (1 << bit) != 0, bit.to_string())
                        .clicked()
                    {
                        self.gpio ^= 1 << bit;
                    }
                }
                ui.monospace(format!("0x{:02X}", self.gpio));
            });
        }
        if !self.bus.is_empty() {
            ui.horizontal(|ui| {
                ui.label(theme::strong("Bus activity"));
                if ui.small_button("Clear log").clicked() {
                    self.bus.clear();
                }
            });
            egui::ScrollArea::vertical()
                .max_height(76.)
                .id_salt("virtual_bus")
                .stick_to_bottom(true)
                .show(ui, |ui| {
                    for text in &self.bus {
                        ui.monospace(text);
                    }
                });
        }
        if let Some(texture) = &self.video {
            ui.image((texture.id(), egui::vec2(256., 192.)));
        }
    }

    pub(super) fn connections(&mut self, ui: &mut egui::Ui) {
        let mut changed = false;
        if !self.adapter.vhdl {
            ui.horizontal_wrapped(|ui| {
                ui.label(theme::muted("Connect"));
                if ui
                    .selectable_label(!self.adapter.custom && !self.starter, "Panel demo")
                    .clicked()
                {
                    self.adapter.custom = false;
                    self.starter = false;
                    changed = true;
                }
                if ui
                    .selectable_label(self.starter, "Generated project")
                    .clicked()
                {
                    self.adapter.custom = false;
                    self.starter = true;
                    changed = true;
                }
                if ui
                    .selectable_label(self.adapter.custom, "Custom ports")
                    .clicked()
                    && !self.adapter.custom
                {
                    if self.adapter.top.is_empty() {
                        self.adapter
                            .use_top(Self::project_top(&self.source).unwrap_or(""), &self.layout);
                        if self.adapter.top == "virtual_top" {
                            self.adapter.ports = self
                                .layout
                                .ports()
                                .iter()
                                .map(|(k, _, _)| *k)
                                .collect::<Vec<_>>()
                                .join(" ");
                        }
                    }
                    self.adapter.custom = true;
                    self.starter = false;
                    changed = true;
                }
            });
        }
        if self.adapter.custom {
            ui.horizontal_wrapped(|ui| {
                ui.label(if self.adapter.vhdl {
                    "VHDL entity"
                } else {
                    "Top module"
                });
                // Fixed ids keep the keyboard when an edit changes the rows above.
                let top = egui::TextEdit::singleline(&mut self.adapter.top).id_salt("virtual_top");
                changed |= ui.add(top).changed();
                if self.adapter.maps("uart_rx") || self.adapter.maps("uart_tx") {
                    ui.label("UART clocks/bit");
                    changed |= ui
                        .add(egui::DragValue::new(&mut self.adapter.divider).range(4..=100000))
                        .changed();
                }
            });
            ui.label(theme::small("Use panel=port or just the shared name. Example  clk=sys_clk rst_n=reset_n led=lights"));
            changed |= ui
                .add(
                    egui::TextEdit::multiline(&mut self.adapter.ports)
                        .id_salt("virtual_ports")
                        .code_editor()
                        .desired_rows(2)
                        .desired_width(f32::INFINITY),
                )
                .changed();
            ui.horizontal_wrapped(|ui| {
                ui.label("Add");
                for (label, group) in GROUPS.iter().copied().chain([
                    ("RX", "uart_rx"),
                    ("TX", "uart_tx"),
                    ("GPIO", "gpio_in gpio_out"),
                ]) {
                    if ui.small_button(label).on_hover_text(group).clicked() {
                        for port in group.split_whitespace() {
                            if !self.adapter.maps(port) {
                                self.adapter.ports.push(' ');
                                self.adapter.ports.push_str(port);
                                changed = true;
                            }
                        }
                    }
                }
            });
            if let Err(e) = self.adapter.instance(&self.layout) {
                ui.colored_label(pal().warning, e);
            }
        }
        ui.horizontal_wrapped(|ui| {
            if ui.small_button("Add source files").clicked() {
                if let Some(paths) = rfd::FileDialog::new()
                    .add_filter("HDL", &["v", "sv", "vh", "svh", "vhdl", "vhd"])
                    .pick_files()
                {
                    for path in paths {
                        if !self.adapter.files.contains(&path) {
                            self.adapter.files.push(path);
                            changed = true;
                        }
                    }
                }
            }
            let mut remove = None;
            for (i, p) in self.adapter.files.iter().enumerate() {
                if ui
                    .small_button(format!(
                        "{}  ×",
                        p.file_name().unwrap_or_default().to_string_lossy()
                    ))
                    .on_hover_text(format!("Remove {}", p.display()))
                    .clicked()
                {
                    remove = Some(i);
                }
            }
            if let Some(i) = remove {
                self.adapter.files.remove(i);
                changed = true;
            }
        });
        if changed {
            self.reset();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn root() -> &'static Path {
        Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap()
    }

    #[test]
    fn validate_ports_before_invoking_tools() {
        let panel = Panel::new(None);
        let mut a = Adapter::default();
        a.use_top("my_dut", &panel);
        for invalid in [
            "clk=clk);",
            "clk clk=other",
            "clk led=clk",
            "clk spi_cs_n",
            "clk scl",
            "clk an seg",
            "clk foo",
            "rst",
        ] {
            a.ports = invalid.into();
            assert!(a.instance(&panel).is_err(), "{invalid}");
        }
        a.ports = "clk=clock rst_n=reset led=lights".into();
        assert!(a.instance(&panel).unwrap().contains(".reset(~rst)"));
        a.top = "bad name".into();
        assert!(a.instance(&panel).is_err());
    }

    #[test]
    #[ignore = "requires Icarus"]
    fn interactive_bus_models() {
        let panel = Panel::new(None);
        let mut a = Adapter::default();
        a.use_top("client", &panel);
        a.divider = 8;
        a.ports="clk=sys_clk rst=reset uart_rx=rx uart_tx=tx led=lights spi_cs_n=cs_n spi_sck=sck spi_mosi=mosi spi_miso=miso scl sda ram_we ram_addr ram_din ram_dout gpio_in gpio_out video_valid video_sof video_rgb".into();
        let bench = a.bench(&panel, false).unwrap();
        let mut session = Session::compile(
            root(),
            include_str!("../../../tests/virtual/panel_client.sv"),
            &bench,
            &a,
        )
        .unwrap();
        session.drive(1, 0, 0, 0x96, Some(0x5a)).unwrap();
        session
            .replies
            .recv_timeout(Duration::from_secs(5))
            .unwrap();
        session.drive(4000, 0, 0, 0x96, Some(0x57)).unwrap();
        let frame = session.replies.recv_timeout(Duration::from_secs(5));
        let bus = session.bus.try_iter().collect::<Vec<_>>().join("\n");
        eprintln!("{bus}");
        assert_eq!(bus.matches("UART busy").count(), 1);
        assert_eq!(&frame.unwrap()[8..16], b"10010110");
        for msg in [
            "UART busy",
            "UART framing error",
            "SPI aa",
            "SPI incomplete byte (7 bits)",
            "I2C NACK address 52",
            "I2C read [ff] de",
            "I2C read [00] ad",
            "RAM unknown",
            "GPIO 69",
            "Video short frame",
        ] {
            assert!(bus.contains(msg), "{msg}");
        }
        assert_eq!(session.serial.try_iter().collect::<Vec<_>>(), [0x5a]);
        let pixels = session.video.try_recv().unwrap();
        assert_eq!(pixels, (0..3072).map(|x| x as u8).collect::<Vec<_>>());
    }

    #[test]
    #[ignore = "requires Icarus"]
    fn run_riscv_on_virtual_board() {
        let board = workspace::BOARD_PRESETS
            .iter()
            .find(|b| b.id == "ice40hx8k")
            .unwrap();
        let mut sim = VirtualFpga::default();
        sim.select(Some(*board));
        let files = workspace::processor_project(board, "cpu_lab").unwrap();
        let path = std::env::temp_dir().join(format!("ff-processor-{}", std::process::id()));
        fs::create_dir(&path).unwrap();
        for (name, text) in &files {
            fs::write(path.join(name), text).unwrap();
        }
        sim.load_top(
            &path.join("cpu_lab.v"),
            fs::read_to_string(path.join("cpu_lab.v")).unwrap(),
        );
        assert_eq!(sim.adapter.files.len(), 2);
        let bench = sim.layout.instrument(
            VirtualFpga::project_top(&sim.source),
            sim.uart_enabled(),
            false,
        );
        let mut session = Session::compile(root(), &sim.source, &bench, &sim.adapter).unwrap();
        session.step(20000, 0, 0).unwrap();
        let frame = session
            .replies
            .recv_timeout(Duration::from_secs(12))
            .unwrap();
        assert_eq!(&frame[8..16], b"10100101");
        assert_eq!(
            session.serial.try_iter().collect::<Vec<_>>(),
            b"FPGAFlow\r\n"
        );
        for (name, _) in files {
            fs::remove_file(path.join(name)).unwrap();
        }
        fs::remove_dir(path).unwrap();
    }

    #[test]
    #[ignore = "requires Icarus"]
    fn scope_to_viewer() {
        let board = workspace::BOARD_PRESETS
            .iter()
            .find(|b| b.id == "icestick")
            .unwrap();
        let mut sim = VirtualFpga::default();
        sim.select(Some(*board));
        let files = fpgaflow_studio::scope::project(board, "lab").unwrap();
        let path = std::env::temp_dir().join(format!("ff-analyzer-{}", std::process::id()));
        fs::create_dir(&path).unwrap();
        for (name, text) in &files {
            fs::write(path.join(name), text).unwrap();
        }
        sim.load_top(
            &path.join("lab.v"),
            fs::read_to_string(path.join("lab.v")).unwrap(),
        );
        assert_eq!(sim.adapter.files, vec![path.join("ff_scope.v")]);
        let bench = sim.layout.instrument(
            VirtualFpga::project_top(&sim.source),
            sim.uart_enabled(),
            false,
        );
        let mut session = Session::compile(root(), &sim.source, &bench, &sim.adapter).unwrap();
        session.step(290000, 0, 0).unwrap();
        session
            .replies
            .recv_timeout(Duration::from_secs(15))
            .unwrap();
        let packet = session.serial.try_iter().collect::<Vec<_>>();
        let capture = path.join("test.ffs");
        fs::write(&capture, packet).unwrap();
        let trace = waveform::parse_vcd_file(&capture).unwrap();
        assert_eq!(trace.value_at(0, 0), "00010000");
        assert_eq!(trace.value_at(0, 64 * 83333), "01010000");
        assert_eq!(trace.value_at(1, 64 * 83333), "1");
        for (name, _) in files {
            fs::remove_file(path.join(name)).unwrap();
        }
        fs::remove_file(capture).unwrap();
        fs::remove_dir(path).unwrap();
    }

    #[test]
    #[ignore = "requires Icarus and GHDL"]
    fn vhdl_and_multi_file_panel() {
        let mut sim = VirtualFpga::default();
        let board = workspace::BOARD_PRESETS
            .iter()
            .find(|b| b.id == "kc705")
            .unwrap();
        sim.select(Some(*board));
        let files = workspace::generate_project_files(
            "example",
            &board.target(),
            workspace::ProjectTemplate::UartHello,
            workspace::ProjectLang::Vhdl,
        );
        let path = std::env::temp_dir().join(format!("ff-top-{}", std::process::id()));
        fs::create_dir(&path).unwrap();
        let helper = path.join("fpgaflow_ibufds.v");
        let file = |name: &str| files.iter().find(|(n, _)| n == name).unwrap().1.clone();
        fs::write(&helper, file("fpgaflow_ibufds.v")).unwrap();
        sim.load_top(&path.join("example.vhd"), file("example.vhd"));
        let bench = sim.adapter.bench(&sim.layout, false).unwrap();
        let result = Session::compile(root(), &sim.source, &bench, &sim.adapter);
        fs::remove_file(helper).unwrap();
        fs::remove_dir(path).unwrap();
        let mut session = result.unwrap();
        session.step(180000, 0, 0).unwrap();
        session
            .replies
            .recv_timeout(Duration::from_secs(10))
            .unwrap();
        assert_eq!(
            session.serial.try_iter().take(7).collect::<Vec<_>>(),
            b"Hello\r\n"
        );
    }
}
