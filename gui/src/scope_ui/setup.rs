// SPDX-License-Identifier: MPL-2.0
//! Widgets of the Analyzer page.
use super::*;
use fpgaflow_studio::scope::settings::{UartPins, DEPTHS};

const EDGES: [(&str, &str); 6] = [
    ("x", "Ignore"), ("0", "Low"), ("1", "High"), ("r", "Rising edge"), ("f", "Falling edge"), ("e", "Either edge"),
];
const ROW: f32 = 22.0;
/// Larger designs start with closed scopes.
const OPEN_SCOPES: usize = 60;

pub(super) enum Row {
    Scope { path: String, count: usize, open: bool },
    Signal(usize),
}

impl Analyzer {
    fn status(&self) -> (Status, String) {
        match (&self.opening, self.state()) {
            (Some(Opening::Design(..)), _) => return (Status::Running, "Preparing the virtual board…".into()),
            (Some(Opening::Port(_)), _) => return (Status::Running, "Connecting…".into()),
            _ => {}
        }
        if let Some((status, text)) = &self.message {
            return (*status, text.clone());
        }
        match self.state() {
            None => (Status::Pending, "Not connected".into()),
            Some(SessionState::Connecting) => (Status::Running, "Connecting…".into()),
            Some(SessionState::Waiting) => (Status::Running, "Waiting for the trigger…".into()),
            Some(SessionState::Busy) => (Status::Running, "Sending…".into()),
            Some(SessionState::Receiving(part)) => (Status::Running, format!("Reading the capture, {:.0} %", part * 100.0)),
            Some(SessionState::Idle) => match self.blocked() {
                None => (Status::Pass, "Connected. The probes match.".into()),
                Some(why) => (Status::Warn, format!("Connected. {why}")),
            },
        }
    }

    pub(super) fn connection_bar(&mut self, ui: &mut egui::Ui, app_building: bool, requests: &mut Vec<Request>) {
        let p = pal();
        egui::Frame::none().fill(p.panel).inner_margin(Margin::symmetric(14.0, 8.0)).show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.horizontal_wrapped(|ui| {
                theme::segmented(ui, &mut self.view, &[(View::Setup, "Setup"), (View::Capture, "Capture")]);
                vsep(ui);
                self.connection(ui, requests);
                vsep(ui);
                self.run_buttons(ui);
                vsep(ui);
                let why = self.build_blocked();
                let build = ui.add_enabled_ui(why.is_none() && !app_building, |ui| theme::button(ui, icon::HAMMER, "Debug build")).inner;
                let build = build.on_hover_text("Build an image with the analyzer inside, for the real board");
                if build.on_disabled_hover_text(why.unwrap_or_else(|| "A build is running.".into())).clicked() {
                    requests.push(Request::Build);
                }
            });
            ui.add_space(4.0);
            let (status, text) = self.status();
            ui.horizontal_wrapped(|ui| {
                ui.label(RichText::new(status.icon()).color(status.color()));
                ui.label(RichText::new(text).color(if status == Status::Fail { p.danger } else { p.text }));
            });
            self.build_line(ui, app_building, requests);
        });
    }

    fn connection(&mut self, ui: &mut egui::Ui, requests: &mut Vec<Request>) {
        let busy = self.opening.is_some() || self.session.is_some();
        let label = match &self.target {
            Target::Virtual => "Virtual board",
            Target::Serial(port) => port,
        }.to_string();
        ui.add_enabled_ui(!busy, |ui| {
            egui::ComboBox::from_id_salt("analyzer_target").width(130.0).truncate().selected_text(label).show_ui(ui, |ui| {
                ui.selectable_value(&mut self.target, Target::Virtual, "Virtual board");
                for port in &self.ports {
                    let text = if port.detail.is_empty() { port.name.clone() } else { format!("{}   {}", port.name, port.detail) };
                    ui.selectable_value(&mut self.target, Target::Serial(port.name.clone()), text);
                }
                ui.separator();
                if ui.button("Look for ports again").clicked() {
                    self.ports_known = false;
                }
            }).response.on_hover_text("Where the debug image runs");
        });
        if busy {
            if theme::button(ui, icon::X, "Disconnect").clicked() {
                self.disconnect();
            }
        } else if theme::button(ui, icon::PLUGS, "Connect").clicked() {
            requests.push(Request::Connect);
        }
        if self.target == Target::Virtual && self.session.is_some() && theme::ghost_button(ui, icon::CPU, "Show board").clicked() {
            requests.push(Request::ShowBoard);
        }
    }

    fn run_buttons(&mut self, ui: &mut egui::Ui) {
        let blocked = self.blocked();
        let idle = self.state() == Some(SessionState::Idle);
        let waiting = self.state() == Some(SessionState::Waiting);
        // After an error the core may still wait for its trigger.
        let unsure = idle && matches!(self.message, Some((Status::Fail, _)));
        let arm = ui.add_enabled_ui(idle && blocked.is_none(), |ui| theme::primary_button(ui, icon::CROSSHAIR, "Arm")).inner;
        if arm.on_disabled_hover_text(blocked.unwrap_or_else(|| "A capture is running.".into())).clicked() {
            let settings = self.settings.clone();
            self.send(Command::Start(settings), SessionState::Busy);
        }
        if ui.add_enabled_ui(waiting, |ui| theme::button(ui, icon::LIGHTNING, "Trigger now")).inner.clicked() {
            self.send(Command::TriggerNow, SessionState::Waiting);
        }
        if ui.add_enabled_ui(waiting || unsure, |ui| theme::button(ui, icon::STOP, "Stop")).inner.clicked() {
            self.send(Command::Stop, SessionState::Busy);
        }
    }

    fn build_line(&mut self, ui: &mut egui::Ui, app_building: bool, requests: &mut Vec<Request>) {
        let p = pal();
        if self.building {
            ui.horizontal(|ui| {
                theme::spinner(ui, 14.0);
                ui.label(theme::muted("Building the debug image…"));
            });
        } else if !self.build_error.is_empty() {
            ui.horizontal_wrapped(|ui| {
                ui.label(RichText::new(Status::Fail.icon()).color(p.danger));
                ui.label(RichText::new(&self.build_error).color(p.danger));
                if self.conflict && ui.add_enabled_ui(!app_building, |ui| theme::button(ui, "", "Let the analyzer use the UART")).inner.clicked() {
                    self.settings.take_uart = true;
                    self.changed = true;
                    requests.push(Request::Build);
                }
            });
        } else if let Some(image) = &self.image {
            ui.horizontal_wrapped(|ui| {
                ui.label(RichText::new(Status::Pass.icon()).color(p.success));
                let mut text = "The debug image is ready.".to_string();
                if !image.taken.is_empty() {
                    text += &format!(" It uses the pins of {}.", image.taken.join(", "));
                }
                for warning in &image.warnings {
                    text += &format!(" {warning}");
                }
                ui.label(text);
                if theme::ghost_button(ui, icon::LIGHTNING, "Program the board").clicked() {
                    requests.push(Request::Program);
                }
            });
        }
    }

    pub(super) fn setup(&mut self, ui: &mut egui::Ui, device: &str, requests: &mut Vec<Request>) {
        let p = pal();
        let width = (ui.available_width() * 0.36).clamp(230.0, 460.0);
        egui::SidePanel::left("analyzer_signals").resizable(true).default_width(width).width_range(220.0..=560.0)
            .frame(egui::Frame::none().fill(p.panel).inner_margin(Margin::same(10.0)).stroke(theme::stroke(1.0, p.divider)))
            .show_inside(ui, |ui| self.signal_list(ui, requests));
        egui::CentralPanel::default().frame(egui::Frame::none().inner_margin(Margin::same(14.0))).show_inside(ui, |ui| {
            egui::ScrollArea::vertical().id_salt("analyzer_setup").auto_shrink([false, false]).show(ui, |ui| {
                if let Some(e) = self.unreadable.clone() {
                    ui.horizontal_wrapped(|ui| {
                        ui.label(RichText::new(&e).color(p.danger));
                        if theme::button(ui, "", "Replace the file").on_hover_text("Start with new analyzer settings").clicked() {
                            self.unreadable = None;
                            self.changed = true;
                        }
                    });
                    ui.add_space(8.0);
                }
                self.probe_list(ui);
                ui.add_space(14.0);
                self.capture_settings(ui, device);
            });
        });
    }

    fn signal_list(&mut self, ui: &mut egui::Ui, requests: &mut Vec<Request>) {
        ui.set_min_width(ui.available_width());
        ui.horizontal(|ui| {
            let field = ui.available_width() - 76.0;
            theme::search_field(ui, &mut self.search, "Search signals", field.max(60.0));
            if theme::icon_button(ui, icon::ARROWS_CLOCKWISE, "Read the signals again").clicked() {
                requests.push(Request::ListSignals);
            }
        });
        ui.add_space(6.0);
        if self.listing.is_some() {
            ui.horizontal(|ui| {
                theme::spinner(ui, 16.0);
                ui.label(theme::muted("Reading the design…"));
            });
            return;
        }
        if !self.list_error.is_empty() {
            egui::ScrollArea::vertical().id_salt("analyzer_list_error").show(ui, |ui| {
                ui.label(RichText::new(&self.list_error).color(pal().danger));
            });
            return;
        }
        self.build_rows();
        let Some(design) = self.design.take() else { return };
        if self.rows.is_empty() {
            ui.label(theme::muted(if self.search.is_empty() { "The design has no named signals." } else { "No signal has this name." }));
        }
        let rows = std::mem::take(&mut self.rows);
        egui::ScrollArea::vertical().id_salt("analyzer_signals").auto_shrink([false, false]).show_rows(ui, ROW, rows.len(), |ui, range| {
            for row in &rows[range] {
                match row {
                    Row::Scope { path, count, open } => {
                        let caret = if *open { icon::CARET_DOWN } else { icon::CARET_RIGHT };
                        let text = RichText::new(format!("{caret}  {path}   {count}")).color(pal().text_muted);
                        let button = egui::Button::new(text).frame(false).truncate().min_size(Vec2::new(0.0, ROW));
                        if ui.add(button).on_hover_text(path).clicked() {
                            if !self.toggled.remove(path) {
                                self.toggled.insert(path.clone());
                            }
                            self.rows_key = None;
                        }
                    }
                    Row::Signal(index) => self.signal_row(ui, &design.signals[*index]),
                }
            }
        });
        self.rows = rows;
        self.design = Some(design);
    }

    fn signal_row(&mut self, ui: &mut egui::Ui, signal: &Signal) {
        let at = self.settings.probes.iter().position(|p| p.name == signal.name);
        let mut on = at.is_some();
        let leaf = signal.name.rsplit('.').next().unwrap_or(&signal.name);
        let range = if signal.width == 1 { String::new() } else { format!("[{}:{}]", signal.msb, signal.lsb) };
        let full = at.is_none() && self.left() == 0;
        let mut hover = format!("{}{range}\n", signal.name);
        hover += &signal.clock.as_ref().map_or("Clock not checked".into(), |clock| format!("Changes on {clock}"));
        if !signal.src.is_empty() {
            hover += &format!("\n{}", signal.src);
        }
        if full {
            hover += &format!("\nAll {MAX_PROBES} probe bits are used.");
        }
        let size = Vec2::new(ui.available_width(), ROW);
        let clicked = ui.allocate_ui_with_layout(size, Layout::left_to_right(Align::Center), |ui| {
            ui.set_min_height(ROW);
            if signal.name.contains('.') {
                ui.add_space(14.0);
            }
            ui.add_enabled_ui(!full, |ui| {
                let check = ui.checkbox(&mut on, "");
                let text = theme::mono(format!("{leaf}{range}"));
                let name = ui.add(egui::Label::new(text).truncate().sense(Sense::click()));
                let clicked = check.changed() || name.clicked();
                check.on_hover_text(&hover).on_disabled_hover_text(&hover);
                name.on_hover_text(&hover).on_disabled_hover_text(&hover);
                clicked
            }).inner
        }).inner;
        if clicked {
            match at {
                Some(index) => self.remove(index),
                None => {
                    self.add(signal);
                }
            }
        }
    }

    fn build_rows(&mut self) {
        let key = self.search.trim().to_lowercase();
        if self.rows_key.as_ref() == Some(&key) {
            return;
        }
        let Some(design) = &self.design else { return };
        let mut scopes: BTreeMap<&str, Vec<usize>> = BTreeMap::new();
        for (i, signal) in design.signals.iter().enumerate() {
            if key.is_empty() || signal.name.to_lowercase().contains(&key) {
                let scope = signal.name.rsplit_once('.').map_or("", |(scope, _)| scope);
                scopes.entry(scope).or_default().push(i);
            }
        }
        let expand = !key.is_empty() || design.signals.len() <= OPEN_SCOPES;
        self.rows.clear();
        for (path, signals) in scopes {
            let open = path.is_empty() || expand != self.toggled.contains(path);
            if !path.is_empty() {
                self.rows.push(Row::Scope { path: path.into(), count: signals.len(), open });
            }
            if open {
                self.rows.extend(signals.into_iter().map(Row::Signal));
            }
        }
        self.rows_key = Some(key);
    }

    fn probe_list(&mut self, ui: &mut egui::Ui) {
        let p = pal();
        ui.horizontal(|ui| {
            ui.label(theme::title("Probes"));
            ui.label(theme::muted(self.count()));
        });
        ui.add_space(4.0);
        if self.settings.probes.is_empty() {
            ui.label(theme::muted("Choose signals on the left. A capture records them on every clock."));
            return;
        }
        let mut remove = None;
        for i in 0..self.settings.probes.len() {
            let probe = self.settings.probes[i].clone();
            let limits = self.design.as_ref().and_then(|d| d.find(&probe.name).ok()).map(|s| (s.msb, s.lsb));
            let size = Vec2::new(ui.available_width(), 30.0);
            ui.allocate_ui_with_layout(size, Layout::right_to_left(Align::Center), |ui| {
                if theme::icon_button(ui, icon::X, "Remove this probe").clicked() {
                    remove = Some(i);
                }
                self.trigger_field(ui, i, &probe);
                if probe.msb != probe.lsb || limits.is_some_and(|(m, l)| m != l) {
                    self.range_field(ui, i, &probe, limits);
                }
                ui.with_layout(Layout::left_to_right(Align::Center), |ui| {
                    let missing = self.design.is_some() && limits.is_none();
                    let name = theme::mono(&probe.name).color(if missing { p.danger } else { p.text });
                    let label = ui.add(egui::Label::new(name).truncate());
                    label.on_hover_text(if missing { format!("{}\nThe design has no such signal now.", probe.name) } else { probe.name.clone() });
                });
            });
            theme::hline(ui);
        }
        if let Some(i) = remove {
            self.remove(i);
        }
        ui.add_space(4.0);
        ui.label(theme::small("All conditions must match on the same clock. Empty values are ignored."));
    }

    fn trigger_field(&mut self, ui: &mut egui::Ui, i: usize, probe: &Probe) {
        if probe.width() == 1 {
            let label = EDGES.iter().find(|(code, _)| *code == probe.trigger).map_or("Ignore", |(_, name)| name);
            egui::ComboBox::from_id_salt(("analyzer_trigger", i)).width(118.0).selected_text(label).show_ui(ui, |ui| {
                for (code, name) in EDGES {
                    if ui.selectable_label(probe.trigger == code, name).clicked() {
                        self.set_trigger(i, code);
                    }
                }
            }).response.on_hover_text("Trigger condition");
            return;
        }
        let mut text = self.triggers[i].clone();
        let error = parse_trigger(&text, probe.width()).err();
        let edit = egui::TextEdit::singleline(&mut text).hint_text("ignore").font(egui::TextStyle::Monospace).desired_width(110.0);
        let response = ui.add(edit);
        if error.is_some() {
            ui.painter().rect_stroke(response.rect.expand(1.0), 4.0, theme::stroke(1.5, pal().danger));
        }
        if response.changed() {
            self.set_trigger(i, &text);
        }
        response.on_hover_text(error.unwrap_or_else(|| "Trigger value, such as 0x1F or 0b01x. x ignores a bit.".into()));
    }

    fn range_field(&mut self, ui: &mut egui::Ui, i: usize, probe: &Probe, limits: Option<(i64, i64)>) {
        let (first, last) = limits.unwrap_or((probe.msb, probe.lsb));
        let (low, high) = (first.min(last), first.max(last));
        let (mut msb, mut lsb) = (probe.msb, probe.lsb);
        // This row is laid out from right to left.
        let b = ui.add(egui::DragValue::new(&mut lsb).range(low..=high)).on_hover_text("Last bit");
        ui.label(theme::muted(":"));
        let a = ui.add(egui::DragValue::new(&mut msb).range(low..=high)).on_hover_text("First bit");
        if a.changed() || b.changed() {
            // Keep the direction of the declaration.
            if msb != lsb && (first >= last) != (msb > lsb) {
                (msb, lsb) = (lsb, msb);
            }
            self.set_range(i, msb, lsb);
        }
    }

    fn capture_settings(&mut self, ui: &mut egui::Ui, device: &str) {
        ui.label(theme::title("Capture"));
        ui.add_space(4.0);
        let before = self.settings.clone();
        egui::Grid::new("analyzer_capture").num_columns(2).spacing([14.0, 8.0]).show(ui, |ui| {
            ui.label(theme::muted("Clock"));
            ui.horizontal(|ui| {
                self.clock_menu(ui);
                let mut mhz = self.settings.clock_hz as f64 / 1e6;
                let drag = egui::DragValue::new(&mut mhz).range(0.0..=1000.0).speed(0.1).max_decimals(6).suffix(" MHz");
                if ui.add(drag).on_hover_text("The real frequency of this clock. It sets the serial speed and the time scale.").changed() {
                    self.settings.clock_hz = (mhz * 1e6).round() as u64;
                }
            });
            ui.end_row();

            ui.label(theme::muted("Depth"));
            ui.horizontal(|ui| {
                theme::segmented(ui, &mut self.settings.depth, &[(DEPTHS[0], "256"), (DEPTHS[1], "1024"), (DEPTHS[2], "4096")]);
                ui.label(theme::muted("samples"));
            });
            self.settings.pre = self.settings.pre.min(self.settings.depth - 1);
            ui.end_row();

            ui.label(theme::muted("Before trigger"));
            let limit = self.settings.depth - 1;
            ui.horizontal(|ui| {
                ui.add(egui::DragValue::new(&mut self.settings.pre).range(0..=limit));
                ui.label(theme::muted("samples"));
            });
            ui.end_row();

            ui.label(theme::muted("Board"));
            self.board_fields(ui, device);
            ui.end_row();
        });
        if self.settings != before {
            self.changed = true;
            if self.settings.board != before.board || self.settings.clock != before.clock {
                self.board_clock();
            }
        }
    }

    fn clock_menu(&mut self, ui: &mut egui::Ui) {
        let label = if self.settings.clock.is_empty() { "Choose" } else { &self.settings.clock }.to_string();
        egui::ComboBox::from_id_salt("analyzer_clock").width(150.0).truncate().selected_text(label).show_ui(ui, |ui| {
            let mut names: Vec<&str> = Vec::new();
            if let Some(design) = &self.design {
                names.extend(design.signals.iter().filter_map(|s| s.clock.as_deref()));
                names.extend(design.ports.iter().filter(|p| p.direction == "input" && p.msb == p.lsb).map(|p| p.name.as_str()));
            }
            names.sort_unstable();
            names.dedup();
            for name in names {
                if ui.selectable_label(self.settings.clock == name, name).clicked() {
                    self.settings.clock = name.into();
                }
            }
        }).response.on_hover_text("Every probe is recorded on the rising edge of this clock");
    }

    fn board_fields(&mut self, ui: &mut egui::Ui, device: &str) {
        ui.vertical(|ui| {
            let label = match (&self.settings.board, &self.settings.pins) {
                (Some(id), _) => workspace::BOARD_PRESETS.iter().find(|b| b.id == id).map_or(id.as_str(), |b| b.name),
                (None, Some(_)) => "Other board",
                (None, None) => "Choose",
            }.to_string();
            egui::ComboBox::from_id_salt("analyzer_board").width(230.0).truncate().selected_text(label).show_ui(ui, |ui| {
                for board in workspace::BOARD_PRESETS.iter().filter(|b| b.device.eq_ignore_ascii_case(device)) {
                    if ui.selectable_label(self.settings.board.as_deref() == Some(board.id), board.name).clicked() {
                        self.settings.board = Some(board.id.into());
                        // Without a known receive pin the user has to enter both.
                        self.settings.pins = board.uart_rx.is_none().then(|| UartPins {
                            tx: board.uart_tx.unwrap_or_default().into(), rx: String::new(), io: board.uart_io.into(),
                        });
                    }
                }
                if ui.selectable_label(self.settings.board.is_none() && self.settings.pins.is_some(), "Other board").clicked() {
                    self.settings.board = None;
                    self.settings.pins.get_or_insert(UartPins { tx: String::new(), rx: String::new(), io: "LVCMOS33".into() });
                }
            });
            if let Some(pins) = &mut self.settings.pins {
                ui.horizontal_wrapped(|ui| {
                    for (name, pin, width, hint) in [
                        ("TX pin", &mut pins.tx, 44.0, "Output of the FPGA to the USB serial chip"),
                        ("RX pin", &mut pins.rx, 44.0, "Input of the FPGA from the USB serial chip"),
                        ("I/O", &mut pins.io, 80.0, "I/O standard. iCE40 ignores it."),
                    ] {
                        ui.label(theme::muted(name));
                        ui.add(egui::TextEdit::singleline(pin).desired_width(width)).on_hover_text(hint);
                    }
                });
            } else if let Ok(pins) = self.settings.pins() {
                ui.label(theme::small(format!("UART pins {} and {}", pins.tx, pins.rx)));
            }
            ui.label(theme::small("The analyzer has not been tested on a physical board."));
            ui.checkbox(&mut self.settings.take_uart, "Use these pins even if the design has them")
                .on_hover_text("The design's own serial port is then disconnected in the debug image.");
        });
    }
}
