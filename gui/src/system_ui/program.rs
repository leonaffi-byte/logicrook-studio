// SPDX-License-Identifier: MPL-2.0
//! The layout of the page, the program, the connection and the console.
use super::super::connection::{grouped, Click};
use super::*;
use std::borrow::Cow;
use fpgaflow_studio::system::RunState;

/// A wider page shows the hardware and the program side by side.
const TWO_COLUMNS: f32 = 860.0;

impl SystemPage {
    pub(super) fn show(
        &mut self, ui: &mut egui::Ui, link: &mut Connection, image: Option<&Image>, building: bool, requests: &mut Vec<Request>,
    ) {
        let p = pal();
        egui::Frame::none().fill(p.panel).inner_margin(Margin::symmetric(14.0, 8.0)).show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.horizontal(|ui| {
                let avail = (ui.available_width() - 34.0).max(120.0);
                ui.allocate_ui_with_layout(Vec2::new(avail, 0.0), Layout::left_to_right(Align::Center), |ui| {
                    ui.horizontal_wrapped(|ui| self.buttons(ui, link, building, requests));
                });
                ui.with_layout(Layout::right_to_left(Align::Min), |ui| {
                    if theme::icon_button(ui, icon::QUESTION, "Open System chapter in handbook").clicked() {
                        requests.push(Request::Help);
                    }
                });
            });
            ui.add_space(4.0);
            self.message_line(ui, link);
            self.files_line(ui, requests);
        });
        theme::hline(ui);
        let height = ui.available_height();
        egui::TopBottomPanel::bottom("system_console").resizable(true).default_height((height * 0.28).clamp(130.0, 280.0))
            .height_range(96.0..=(height - 120.0).max(96.0))
            .frame(egui::Frame::none().fill(p.console).stroke(theme::stroke(1.0, p.divider)).inner_margin(Margin::symmetric(14.0, 8.0)))
            .show_inside(ui, |ui| self.console(ui, link, requests));
        egui::CentralPanel::default().frame(egui::Frame::none().inner_margin(Margin::same(14.0))).show_inside(ui, |ui| {
            egui::ScrollArea::vertical().id_salt("system_page").auto_shrink([false, false]).show(ui, |ui| {
                if ui.available_width() < TWO_COLUMNS {
                    self.hardware(ui, requests);
                    ui.add_space(12.0);
                    self.details(ui, requests);
                    ui.add_space(12.0);
                    self.program(ui, link, image, building, requests);
                } else {
                    ui.columns(2, |columns| {
                        self.hardware(&mut columns[0], requests);
                        columns[0].add_space(12.0);
                        self.program(&mut columns[0], link, image, building, requests);
                        self.details(&mut columns[1], requests);
                    });
                }
            });
        });
    }

    fn buttons(&mut self, ui: &mut egui::Ui, link: &Connection, building: bool, requests: &mut Vec<Request>) {
        let blocked = self.blocked();
        let compile = ui.add_enabled_ui(blocked.is_none(), |ui| theme::button(ui, icon::CODE, "Compile")).inner;
        if compile.on_disabled_hover_text(blocked.clone().unwrap_or_default()).clicked() {
            requests.push(Request::Run(Action::Compile));
        }
        let why = self.load_blocked(link);
        let load = ui.add_enabled_ui(why.is_none(), |ui| theme::primary_button(ui, icon::UPLOAD_SIMPLE, "Load")).inner;
        let load = load.on_hover_text("Compile the program if it changed, send it to the board and start it. Power-off ends it.");
        if load.on_disabled_hover_text(why.unwrap_or_default()).clicked() {
            requests.push(Request::Run(Action::Load));
        }
        let why = blocked.or_else(|| building.then(|| "A build is running.".into()));
        let build = ui.add_enabled_ui(why.is_none(), |ui| theme::button(ui, icon::HAMMER, "Build FPGA")).inner;
        let build = build.on_hover_text("Make a bitstream with the hardware and the program");
        if build.on_disabled_hover_text(why.unwrap_or_default()).clicked() {
            requests.push(Request::Run(Action::Build));
        }
    }

    pub(super) fn message_line(&self, ui: &mut egui::Ui, link: &Connection) {
        let p = pal();
        if let Some((sent, total)) = link.loading() {
            ui.horizontal(|ui| {
                theme::bar(ui, sent as f32 / total.max(1) as f32, p.accent, 160.0, 6.0);
                ui.label(format!("Loading {} of {} bytes", grouped(sent), grouped(total)));
            });
            return;
        }
        let invalid = self.draft.as_ref().and_then(|s| s.validate().err()).map(|e| (Status::Fail, format!("Not saved: {e}")));
        let (status, text) = match (&self.job, invalid, &self.message) {
            (Some(job), ..) => (Status::Running, job.what.to_string()),
            (_, Some(line), _) => line,
            (_, _, Some(line)) => line.clone(),
            _ => {
                ui.label(theme::small("Changes are saved at once. The system builder has not been tested on a physical board."));
                return;
            }
        };
        ui.horizontal_wrapped(|ui| {
            ui.label(RichText::new(status.icon()).color(status.color()));
            ui.label(RichText::new(text).color(if status == Status::Fail { p.danger } else { p.text }));
        });
    }

    /// Generated files that do not match the system.
    fn files_line(&self, ui: &mut egui::Ui, requests: &mut Vec<Request>) {
        let f = &self.facts;
        let text = if let Some(problem) = f.problem.as_ref().filter(|_| self.job.is_none()) {
            format!("The Verilog files are not up to date: {problem}")
        } else if !f.edited.is_empty() {
            format!("Changed by hand: {}. A build needs these files as Studio generates them.", f.edited.join(", "))
        } else if !f.old.is_empty() && self.job.is_none() {
            format!("Not up to date: {}.", shortened(&f.old))
        } else {
            return;
        };
        let broken = self.facts.blocks.values().any(Result::is_err);
        ui.horizontal_wrapped(|ui| {
            ui.label(RichText::new(Status::Warn.icon()).color(Status::Warn.color()));
            ui.label(text);
            if !broken && ui.add_enabled_ui(self.blocked().is_none(), |ui| theme::button(ui, "", "Generate")).inner.clicked() {
                requests.push(Request::Generate);
            }
        });
    }

    fn program(&mut self, ui: &mut egui::Ui, link: &Connection, image: Option<&Image>, building: bool, requests: &mut Vec<Request>) {
        let f = &self.facts;
        let mut open = Vec::new();
        let header = |ui: &mut egui::Ui| {
            // This row is laid out from right to left.
            if theme::ghost_button(ui, icon::FILE, "system.h").on_hover_text("The names of all registers. Generated").clicked() {
                open.push("firmware/system.h".to_string());
            }
            for name in f.sources.iter().rev() {
                let short = name.trim_start_matches("firmware/");
                if ui.available_width() > 180.0 && theme::ghost_button(ui, icon::FILE_CODE, short).on_hover_text("Open in the editor").clicked() {
                    open.push(name.clone());
                }
            }
        };
        theme::card_with_header(ui, "Program", header, |ui| {
            egui::Grid::new("system_program").num_columns(2).spacing([14.0, 8.0]).show(ui, |ui| {
                let size = f.hex.as_ref().map_or(String::new(), |hex| {
                    let (used, memory) = (hex.program.data_end as usize, hex.memory_kb as usize * 1024);
                    format!("{} of {} bytes", grouped(used), grouped(memory))
                });
                let unsaved = self.unsaved.iter().find(|name| name.starts_with("firmware/"));
                let (status, text) = match f.program {
                    _ if unsaved.is_some() => (Status::Warn, format!("{} is not saved", unsaved.unwrap().trim_start_matches("firmware/"))),
                    Some(ProgramState::Current) => (Status::Pass, format!("Compiled, {size}")),
                    Some(ProgramState::SourceNewer) => (Status::Warn, format!("Changed since the last compile, {size} then")),
                    Some(ProgramState::OtherSystem) => (Status::Warn, "Compiled for another version of the system".into()),
                    Some(ProgramState::Missing) | None => (Status::Warn, "Not compiled yet".into()),
                };
                line(ui, "Program", (status, &text));
                if let Some(board) = link.board() {
                    let same = self.saved.as_ref().is_some_and(|s| s.interface_hash() == board.interface && s.memory_kb == board.memory_kb);
                    line(ui, "Board runs", match link.program() {
                        _ if !same => (Status::Warn, match link.target {
                            Target::Virtual => "The system before your change. Connect again",
                            Target::Serial(_) => "Another system. Build and program the FPGA first",
                        }),
                        Some(_) if unsaved.is_some() => (Status::Warn, "An older program"),
                        None => (Status::Info, "The program in its bitstream"),
                        Some(hash) if Some(hash) == f.firmware => (Status::Pass, "This program"),
                        Some(_) => (Status::Warn, "An older program"),
                    });
                }
                let (status, text) = self.bitstream(image);
                line(ui, "Bitstream", (status, &text));
            });
            if let Some(Err(install)) = &self.compiler {
                ui.add_space(8.0);
                ui.label(RichText::new(install).color(pal().warning));
                let fits = matches!(f.program, Some(ProgramState::Current | ProgramState::SourceNewer));
                if !fits && ui.add_enabled_ui(!building && self.blocked().is_none(), |ui| theme::button(ui, icon::HAMMER, "Build without a program")).inner
                    .on_hover_text("The bitstream then holds a program that only waits. You can load one later.").clicked() {
                    requests.push(Request::Run(Action::BuildWithout));
                }
            }
            ui.add_space(6.0);
            ui.horizontal_wrapped(|ui| {
                if let Some(Ok(version)) = &self.compiler {
                    ui.label(theme::small(version));
                }
                if theme::ghost_button(ui, icon::FOLDER_OPEN, "Choose compiler").clicked() {
                    requests.push(Request::ChooseCompiler);
                }
                if theme::ghost_button(ui, icon::ARROWS_CLOCKWISE, "Find compiler").on_hover_text("Look in the usual folders again").clicked() {
                    requests.push(Request::FindCompiler);
                }
                if theme::ghost_button(ui, icon::DATABASE, "Manage packs…").on_hover_text("Install or link the RISC-V compiler pack").clicked() {
                    requests.push(Request::ManageRiscvPack);
                }
            });
        });
        requests.extend(open.into_iter().map(Request::Open));
    }

    /// What the last build of this session holds, compared with the project.
    fn bitstream(&self, image: Option<&Image>) -> (Status, Cow<'static, str>) {
        let Some(image) = image else { return (Status::Pending, "Not built yet in this session".into()) };
        let same = self.saved.as_ref().is_some_and(|s| s.interface_hash() == image.interface);
        if !same || self.facts.hardware.is_some_and(|now| now != image.sources) {
            return (Status::Warn, "Out of date: the hardware changed".into());
        }
        if let Some(name) = self.unsaved.iter().find(|name| name.ends_with(".v")) {
            return (Status::Warn, format!("Out of date: {name} is not saved").into());
        }
        let unsaved = self.unsaved.iter().any(|name| name.starts_with("firmware/"));
        let text = match image.program {
            Some(_) if unsaved => (Status::Warn, "Holds an older program"),
            None => (Status::Info, "Holds no program, it only waits"),
            Some(hash) if Some(hash) == self.facts.firmware => (Status::Pass, "Holds this program"),
            Some(_) => (Status::Warn, "Holds an older program"),
        };
        (text.0, text.1.into())
    }

    fn console(&mut self, ui: &mut egui::Ui, link: &mut Connection, requests: &mut Vec<Request>) {
        let p = pal();
        ui.horizontal_wrapped(|ui| {
            let connected = link.state().is_some() || link.opening().is_some();
            match link.controls(ui) {
                Some(Click::Connect) => requests.push(Request::Connect),
                Some(Click::ShowBoard) => requests.push(Request::ShowBoard),
                None if connected && link.state().is_none() && link.opening().is_none() => requests.push(Request::Disconnected),
                None => {}
            }
            let (status, text) = state_text(link);
            ui.label(RichText::new(status.icon()).color(status.color()));
            ui.label(RichText::new(text).color(if status == Status::Fail { p.danger } else { p.text }));
            if link.board().is_some() {
                let loading = link.loading().is_some();
                let runs = loading || link.run() == Some(RunState::Running);
                if ui.add_enabled_ui(runs, |ui| theme::button(ui, icon::STOP, "Stop")).inner.clicked() {
                    requests.push(Request::Stop);
                }
                let why = self.load_blocked(link);
                let restart = ui.add_enabled_ui(why.is_none(), |ui| theme::button(ui, icon::ARROW_COUNTER_CLOCKWISE, "Restart")).inner;
                let restart = restart.on_hover_text("Load the same program again and start it");
                if restart.on_disabled_hover_text(why.unwrap_or_default()).clicked() {
                    requests.push(Request::Restart);
                }
            }
        });
        if link.target == Target::Virtual && link.state().is_some() {
            ui.label(theme::small("The virtual board is in slow motion: one second of the real board takes minutes. Long delays and the LEDs are slow."));
        }
        ui.add_space(4.0);
        let input = 30.0;
        let height = (ui.available_height() - input).max(24.0);
        egui::ScrollArea::both().id_salt("system_console_text").max_height(height).auto_shrink([false, false]).stick_to_bottom(true).show(ui, |ui| {
            if link.console.is_empty() {
                ui.label(theme::faint("What the program prints appears here."));
            } else {
                let mut text = link.console.as_str();
                let edit = egui::TextEdit::multiline(&mut text).font(egui::TextStyle::Monospace).frame(false).desired_width(f32::INFINITY);
                ui.add(edit.margin(Margin::ZERO));
            }
        });
        let ready = link.board().is_some();
        ui.add_enabled_ui(ready, |ui| {
            let edit = egui::TextEdit::singleline(&mut self.typed).id(egui::Id::new("system_keys")).font(egui::TextStyle::Monospace)
                .hint_text("Type here. Each key goes to the program at once.").desired_width(f32::INFINITY);
            let response = ui.add(edit);
            if ready && !self.typed.is_empty() {
                link.send_system(SystemCommand::Text(std::mem::take(&mut self.typed).into_bytes()));
            }
            if ready && response.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter)) {
                link.send_system(SystemCommand::Text(b"\n".to_vec()));
                response.request_focus();
            }
        });
    }
}

fn line(ui: &mut egui::Ui, key: &str, (status, text): (Status, &str)) {
    ui.label(theme::muted(key));
    ui.horizontal(|ui| {
        ui.label(RichText::new(status.icon()).color(status.color()));
        ui.label(text);
    });
    ui.end_row();
}

fn shortened(names: &[String]) -> String {
    match names {
        [a, b, c, rest @ ..] if !rest.is_empty() => format!("{a}, {b}, {c} and {} more", rest.len()),
        _ => names.join(", "),
    }
}

fn state_text(link: &Connection) -> (Status, String) {
    if let Some(step) = link.opening() {
        return (Status::Running, step.into());
    }
    match (link.state(), &link.error, link.run()) {
        (None, Some(e), _) => (Status::Fail, e.clone()),
        (None, None, _) => (Status::Pending, "Not connected".into()),
        (Some(SessionState::Connecting), _, None) => (Status::Running, "Connecting…".into()),
        (Some(_), _, None) => (Status::Warn, "Connected. The image on the board has no system.".into()),
        (Some(_), _, Some(state)) => (match state {
            RunState::Running | RunState::Exited(0) => Status::Pass,
            RunState::Stopped => Status::Pending,
            RunState::Exited(_) | RunState::Trap(_) | RunState::Fault(_) => Status::Fail,
        }, state.to_string()),
    }
}
