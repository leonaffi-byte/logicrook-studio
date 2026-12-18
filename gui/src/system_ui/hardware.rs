// SPDX-License-Identifier: MPL-2.0
//! The processor, the peripherals and their registers.
use super::*;
use fpgaflow_studio::system::{Access, Peripheral, SLOTS, SYSTEM_REGISTERS};

const ROW: f32 = 28.0;
/// Where the columns of the peripheral table start, as a part of its width.
const COLUMNS: [f32; 4] = [0.0, 0.34, 0.50, 0.74];
const ACCESS: [(Access, &str); 3] = [(Access::ReadWrite, "read, write"), (Access::Read, "read"), (Access::Write, "write")];

fn access_name(access: Access) -> &'static str {
    ACCESS.iter().find(|(a, _)| *a == access).expect("all are listed").1
}

/// The dialog that adds a custom block.
#[derive(Default)]
pub(super) struct NewBlock {
    name: String,
    /// Use a module of the project instead of a new file.
    existing: bool,
    /// File and module.
    choice: Option<(String, String)>,
    modules: Vec<(String, String)>,
    error: String,
}

/// A text field that changes `value` only when the user has finished.
fn field(ui: &mut egui::Ui, id: egui::Id, value: &str, width: f32) -> Option<String> {
    let mut text = ui.data(|d| d.get_temp::<String>(id)).unwrap_or_else(|| value.to_string());
    let edit = egui::TextEdit::singleline(&mut text).id(id).font(egui::TextStyle::Monospace).desired_width(width);
    let response = ui.add(edit);
    if response.has_focus() {
        ui.data_mut(|d| d.insert_temp(id, text));
        return None;
    }
    ui.data_mut(|d| d.remove::<String>(id));
    (response.lost_focus() && text.trim() != value).then(|| text.trim().to_string())
}

fn parse_offset(text: &str) -> Option<u32> {
    match text.to_ascii_lowercase().strip_prefix("0x") {
        Some(digits) => u32::from_str_radix(digits, 16).ok(),
        None => text.parse().ok(),
    }
}

impl Pins {
    fn text(&self) -> (String, bool) {
        let open = self.set < self.total;
        let rest = match self.total {
            0 => String::new(),
            total => format!("{} of {total} set", self.set),
        };
        (match (self.leds, rest.is_empty()) {
            (true, true) => "LEDs".into(),
            (true, false) => format!("LEDs, {rest}"),
            (false, true) => "none".into(),
            (false, false) => rest,
        }, open)
    }
}

impl SystemPage {
    pub(super) fn hardware(&mut self, ui: &mut egui::Ui, requests: &mut Vec<Request>) {
        let Some(mut s) = self.draft.take() else { return };
        theme::card_with_header(ui, "Hardware", |_| {}, |ui| {
            let board = s.board().map(|b| format!("{}, {} MHz", b.name, trim_num(b.clk_mhz))).unwrap_or_else(|_| s.board.clone());
            let wide = ui.available_width() > 450.0;
            egui::Grid::new("system_cpu").num_columns(2).spacing([14.0, 8.0]).show(ui, |ui| {
                theme::kv_row(ui, "Board", board);
                ui.label(theme::muted("Processor"));
                let mut options = |ui: &mut egui::Ui| {
                    ui.checkbox(&mut s.cpu.mul_div, "Multiply and divide").on_hover_text("Faster arithmetic, for more logic");
                    ui.checkbox(&mut s.cpu.fast_shift, "Fast shifts").on_hover_text("Shifts in one step, for more logic");
                };
                // A row of a grid does not grow for text that wraps.
                if wide {
                    ui.horizontal(|ui| {
                        ui.label("RV32I, interrupts");
                        options(ui);
                    });
                } else {
                    ui.label("RV32I, interrupts");
                    ui.end_row();
                    ui.label("");
                    ui.horizontal(options);
                }
                ui.end_row();
                ui.label(theme::muted("Memory"));
                let sizes = System::memory_sizes(&s.board);
                egui::ComboBox::from_id_salt("system_memory").width(84.0).selected_text(format!("{} KB", s.memory_kb)).show_ui(ui, |ui| {
                    for size in sizes {
                        ui.selectable_value(&mut s.memory_kb, *size, format!("{size} KB"));
                    }
                }).response.on_hover_text("Block RAM for the program, its variables and the stack");
                ui.end_row();
            });
            ui.add_space(10.0);
            self.table(ui, &s, requests);
            ui.add_space(8.0);
            self.add_menu(ui, &mut s);
        });
        self.draft = Some(s);
    }

    fn table(&mut self, ui: &mut egui::Ui, s: &System, requests: &mut Vec<Request>) {
        let p = pal();
        let width = ui.available_width();
        let row = |ui: &mut egui::Ui, sense| ui.allocate_exact_size(Vec2::new(width, ROW), sense);
        let cell = |ui: &egui::Ui, rect: egui::Rect, column: usize, text: &str, font: egui::FontId, color: Color32| {
            let end = COLUMNS.get(column + 1).copied().unwrap_or(1.0);
            let pos = egui::pos2(rect.left() + 8.0 + COLUMNS[column] * (width - 8.0), rect.center().y);
            widgets::paint_elided(ui, pos, text, font, color, (end - COLUMNS[column]) * (width - 8.0) - 8.0);
        };
        let (head, _) = row(ui, Sense::hover());
        for (i, title) in ["Name", "Type", "Address", "Pins"].into_iter().enumerate() {
            cell(ui, head, i, title, theme::medium(12.0), p.text_muted);
        }
        theme::hline(ui);
        let mut errors = Vec::new();
        for slot in 0..SLOTS {
            let block = s.peripherals.iter().find(|p| p.slot == slot);
            let (name, kind) = match block {
                Some(p) => (p.name.as_str(), p.kind.label()),
                None if slot == 0 => ("system", "Console, timer"),
                None => continue,
            };
            let (rect, response) = row(ui, Sense::click());
            response.widget_info(|| egui::WidgetInfo::selected(egui::WidgetType::SelectableLabel, true, self.selected == slot, name));
            theme::list_row(ui, &response, self.selected == slot);
            let error = self.block_error(name).filter(|_| block.is_some());
            let body = egui::FontId::proportional(13.5);
            cell(ui, rect, 0, name, theme::medium(13.5), if error.is_some() { p.danger } else { p.text });
            cell(ui, rect, 1, kind, body.clone(), p.text_muted);
            cell(ui, rect, 2, &format!("0x{:08x}", system::SLOT_BASE + slot as u32 * system::SLOT_SIZE), egui::FontId::monospace(12.5), p.text_muted);
            let (pins, open) = match (block, self.facts.pins.get(name)) {
                (None, _) => ("USB".into(), false),
                (_, Some(pins)) => pins.text(),
                (_, None) => (String::new(), false),
            };
            cell(ui, rect, 3, &pins, body, if open { p.warning } else { p.text_muted });
            if let Some(e) = error {
                errors.push(e.to_string());
            }
            let response = if open { response.on_hover_text("Choose the missing pins on the Constraints page before you build.") } else { response };
            if response.clicked() {
                self.selected = slot;
            }
        }
        for e in errors {
            ui.add_space(4.0);
            ui.label(RichText::new(e).color(p.danger));
        }
        if self.facts.pins.values().any(|pins| pins.set < pins.total) {
            ui.add_space(6.0);
            ui.horizontal_wrapped(|ui| {
                ui.label(RichText::new(Status::Warn.icon()).color(p.warning));
                ui.label("Some pins have no place on the board yet.");
                if theme::ghost_button(ui, icon::PUSH_PIN, "Choose pins").clicked() {
                    requests.push(Request::Pins);
                }
            });
        }
    }

    fn add_menu(&mut self, ui: &mut egui::Ui, s: &mut System) {
        let full = s.peripherals.len() + 1 >= SLOTS as usize;
        ui.add_enabled_ui(!full, |ui| {
            ui.menu_button(format!("{}  Add peripheral", icon::PLUS), |ui| {
                for (text, base, kind) in [
                    ("GPIO: pins that the program reads and sets", "gpio", Kind::Gpio { width: 8 }),
                    ("PWM: brightness, speed or tone", "pwm", Kind::Pwm { channels: 1, bits: 8 }),
                    ("UART: a second serial port", "serial", Kind::Uart),
                    ("SPI: master for one device", "spi", Kind::Spi),
                    ("I2C: master", "i2c", Kind::I2c),
                ] {
                    if ui.button(text).clicked() {
                        let name = (1..).map(|i| if i == 1 { base.to_string() } else { format!("{base}{i}") })
                            .find(|name| s.peripherals.iter().all(|p| p.name != *name)).expect("there is a free name");
                        match s.add(&name, kind) {
                            Ok(slot) => self.selected = slot,
                            Err(e) => self.message = Some((Status::Fail, e)),
                        }
                        ui.close_menu();
                    }
                }
                ui.separator();
                if ui.button("Custom: your own Verilog module").clicked() {
                    let modules = project_modules(&self.dir);
                    self.adding = Some(NewBlock { modules, ..Default::default() });
                    ui.close_menu();
                }
            });
        }).response.on_disabled_hover_text("All 15 slots are used. Remove a peripheral first.");
    }

    /// The selected peripheral.
    pub(super) fn details(&mut self, ui: &mut egui::Ui, requests: &mut Vec<Request>) {
        let Some(mut s) = self.draft.take() else { return };
        let leds = s.board().map_or(0, |b| b.target().led_count());
        let mut remove = false;
        match s.peripherals.iter_mut().find(|p| p.slot == self.selected) {
            Some(block) => {
                theme::card_with_header(ui, &format!("{}: registers", block.name), |ui| {
                    remove = theme::icon_button(ui, icon::TRASH, "Remove this peripheral. The others keep their addresses.").clicked();
                }, |ui| self.block(ui, block, leds, requests));
            }
            None => {
                theme::card_with_header(ui, "system: registers", |_| {}, |ui| {
                    ui.label(theme::small("The helpers in runtime.h use these. A program seldom needs them directly."));
                    ui.add_space(4.0);
                    for (name, offset, access) in SYSTEM_REGISTERS {
                        fixed_register(ui, name, *offset, *access);
                    }
                });
            }
        }
        if remove {
            s.peripherals.retain(|p| p.slot != self.selected);
            self.selected = 0;
        }
        self.draft = Some(s);
    }

    fn block(&mut self, ui: &mut egui::Ui, block: &mut Peripheral, leds: usize, requests: &mut Vec<Request>) {
        let slot = block.slot;
        egui::Grid::new(("system_block", slot)).num_columns(2).spacing([14.0, 8.0]).show(ui, |ui| {
            ui.label(theme::muted("Name"));
            if let Some(name) = field(ui, egui::Id::new(("system_name", slot)), &block.name, 150.0) {
                block.name = name;
            }
            ui.end_row();
            match &mut block.kind {
                Kind::Gpio { width } => {
                    ui.label(theme::muted("Pins"));
                    ui.add(egui::DragValue::new(width).range(1..=32));
                    ui.end_row();
                }
                Kind::Pwm { channels, bits } => {
                    ui.label(theme::muted("Channels"));
                    ui.add(egui::DragValue::new(channels).range(1..=8));
                    ui.end_row();
                    ui.label(theme::muted("Bits"));
                    ui.add(egui::DragValue::new(bits).range(8..=16)).on_hover_text("More bits give finer steps");
                    ui.end_row();
                }
                Kind::Custom { file, module, .. } => {
                    ui.label(theme::muted("Module"));
                    ui.horizontal_wrapped(|ui| {
                        ui.label(theme::mono(module.as_str()));
                        if theme::ghost_button(ui, icon::FILE_CODE, file).on_hover_text("Open in the editor").clicked() {
                            requests.push(Request::Open(file.clone()));
                        }
                    });
                    ui.end_row();
                }
                Kind::Uart | Kind::Spi | Kind::I2c => {}
            }
            // Outputs that fit on the LEDs of the board.
            let ports = match self.facts.blocks.get(&block.name) {
                Some(Ok(known)) => known.pins.iter().filter(|p| p.direction == "output" && p.msb.abs_diff(p.lsb) < leds as u64)
                    .map(|p| p.name.clone()).collect(),
                _ => block.kind.led_ports().into_iter().filter(|(_, width)| *width as usize <= leds).map(|(name, _)| name.to_string()).collect::<Vec<_>>(),
            };
            if !ports.is_empty() || block.board_leds.is_some() {
                ui.label(theme::muted("Board LEDs"));
                let label = block.board_leds.clone().unwrap_or_else(|| "not used".into());
                egui::ComboBox::from_id_salt(("system_leds", slot)).width(110.0).selected_text(label).show_ui(ui, |ui| {
                    ui.selectable_value(&mut block.board_leds, None, "not used");
                    for port in ports {
                        ui.selectable_value(&mut block.board_leds, Some(port.clone()), port);
                    }
                }).response.on_hover_text("The output that drives the LEDs. Only one peripheral can have them.");
                ui.end_row();
            }
        });
        ui.add_space(8.0);
        match &mut block.kind {
            Kind::Custom { registers, .. } => register_table(ui, slot, registers),
            kind => {
                for r in kind.registers() {
                    fixed_register(ui, &r.name, r.offset, r.access);
                }
            }
        }
    }

    pub(super) fn new_block_dialog(&mut self, ctx: &egui::Context) {
        let Some(mut new) = self.adding.take() else { return };
        let (mut open, mut add, mut cancel) = (true, false, false);
        theme::modal(ctx, "system_block", "Add your own block", 520.0, &mut open, |ui| {
            theme::segmented(ui, &mut new.existing, &[(false, "New file"), (true, "Module in this project")]);
            ui.add_space(10.0);
            egui::Grid::new("system_new_block").num_columns(2).spacing([14.0, 8.0]).show(ui, |ui| {
                ui.label(theme::muted("Name"));
                let edit = egui::TextEdit::singleline(&mut new.name).hint_text("such as meter").desired_width(200.0);
                if ui.add(edit).lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter)) {
                    add = true;
                }
                ui.end_row();
                if new.existing {
                    ui.label(theme::muted("Module"));
                    let label = new.choice.as_ref().map_or("Choose".into(), |(file, module)| format!("{module} in {file}"));
                    egui::ComboBox::from_id_salt("system_module").width(260.0).truncate().selected_text(label).show_ui(ui, |ui| {
                        for (file, module) in &new.modules {
                            let choice = Some((file.clone(), module.clone()));
                            ui.selectable_value(&mut new.choice, choice, format!("{module} in {file}"));
                        }
                    });
                    ui.end_row();
                }
            });
            ui.add_space(8.0);
            ui.label(theme::muted(if new.existing {
                "The module needs the bus ports clk, rst and wb_*, with the names and widths of a new file. Its other ports become pins. Add its registers on the page afterwards."
            } else {
                "Writes a Verilog file that works at once: four registers, an interrupt and an 8-bit output, with a comment at each place to edit."
            }));
            if !new.error.is_empty() {
                ui.add_space(8.0);
                ui.label(RichText::new(&new.error).color(pal().danger));
            }
            theme::dialog_footer(ui, |ui| {
                add |= theme::primary_button(ui, "", "Add block").clicked();
                cancel = theme::button(ui, "", "Cancel").clicked();
            });
        });
        if cancel || !open {
            return;
        }
        if add {
            let name = new.name.trim().to_string();
            let result = match (&new.choice, new.existing) {
                (_, false) => self.add_starter(&name),
                (Some((file, module)), true) => self.add_module(&name, file, module),
                (None, true) => Err("Choose a module.".into()),
            };
            match result {
                Ok(()) => return,
                Err(e) => new.error = e,
            }
        }
        self.adding = Some(new);
    }
}

/// File and name of each module that the user wrote.
fn project_modules(dir: &Path) -> Vec<(String, String)> {
    let mut list = Vec::new();
    for path in fs::read_dir(dir).into_iter().flatten().flatten().map(|e| e.path()) {
        let name = path.file_name().unwrap_or_default().to_string_lossy().to_string();
        let lower = name.to_lowercase();
        let Ok(text) = fs::read_to_string(&path) else { continue };
        if (lower.ends_with(".v") || lower.ends_with(".sv")) && !engine::is_tb_name(&lower) && !system::is_generated(&text) {
            list.extend(editor::parse_verilog_modules(&text).into_iter().map(|m| (name.clone(), m.name)));
        }
    }
    list.sort();
    list
}

fn fixed_register(ui: &mut egui::Ui, name: &str, offset: u32, access: Access) {
    ui.horizontal(|ui| {
        ui.label(theme::mono(format!("0x{offset:02x}  {name}")));
        ui.label(theme::muted(access_name(access)));
    });
}

fn register_table(ui: &mut egui::Ui, slot: u8, registers: &mut Vec<Register>) {
    let mut remove = None;
    for (i, r) in registers.iter_mut().enumerate() {
        ui.horizontal(|ui| {
            if let Some(offset) = field(ui, egui::Id::new(("system_offset", slot, i)), &format!("0x{:x}", r.offset), 44.0).and_then(|t| parse_offset(&t)) {
                r.offset = offset;
            }
            if let Some(name) = field(ui, egui::Id::new(("system_register", slot, i)), &r.name, 100.0) {
                r.name = name;
            }
            egui::ComboBox::from_id_salt(("system_access", slot, i)).width(92.0).selected_text(access_name(r.access)).show_ui(ui, |ui| {
                for (access, text) in ACCESS {
                    ui.selectable_value(&mut r.access, access, text);
                }
            });
            if theme::icon_button(ui, icon::X, "Remove this register").clicked() {
                remove = Some(i);
            }
        });
    }
    if let Some(i) = remove {
        registers.remove(i);
    }
    ui.add_space(4.0);
    if theme::button(ui, icon::PLUS, "Register").on_hover_text("The next free offset").clicked() {
        let offset = (0..).step_by(4).find(|o| registers.iter().all(|r| r.offset != *o)).expect("there is a free offset");
        let name = (0..).map(|i| format!("reg{i}")).find(|n| registers.iter().all(|r| r.name != *n)).expect("there is a free name");
        registers.push(Register { name, offset, access: Access::ReadWrite });
    }
    ui.add_space(4.0);
    ui.label(theme::small("These names and offsets go into the C header. Studio does not compare them with the Verilog file."));
}
