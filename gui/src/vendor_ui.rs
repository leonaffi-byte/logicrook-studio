// SPDX-License-Identifier: MPL-2.0
//! An explicit implementation target independent of the open build and programmer.
use super::*;
use engine::vendor::{self, Backend, Report, Request};

type Outcome = Result<Report, String>;

fn choose_file(ui: &mut egui::Ui, label: &str, ext: &str, path: &mut PathBuf) {
    ui.label(label);
    ui.horizontal_wrapped(|ui| {
        if ui.button("Choose file…").clicked() {
            if let Some(file) = rfd::FileDialog::new().add_filter(ext, &[ext]).pick_file() {
                *path = file;
            }
        }
        if let Some(name) = path.file_name() {
            ui.label(name.to_string_lossy())
                .on_hover_text(path.display().to_string());
            if ui.small_button("Clear").clicked() {
                path.clear();
            }
        }
    });
    ui.end_row();
}

pub(super) struct Panel {
    tool: Backend,
    request: Request,
    codes: Vec<String>,
    job: Option<Receiver<Outcome>>,
    cancel: Arc<AtomicBool>,
    result: Option<Outcome>,
}

impl Drop for Panel {
    fn drop(&mut self) {
        self.cancel.store(true, Ordering::Relaxed);
    }
}

impl Panel {
    pub(super) fn new(tool: Backend, row: &DeviceRow, exact: &str, top: &str, dir: &Path) -> Self {
        let cfg = core::parse_cfg(&dir.join("design.cfg"));
        let codes = if matches!(tool, Backend::Open(_)) {
            Backend::native_codes(row).to_vec()
        } else if matches!(tool, Backend::Quartus | Backend::Radiant | Backend::Anlogic) {
            row.aliases.clone()
        } else if tool == Backend::QuickLogic {
            vendor::EOS_PARTS.iter().map(|p| p.to_string()).collect()
        } else if tool == Backend::Libero {
            std::iter::once(row.device.clone())
                .chain(row.aliases.iter().cloned())
                .collect()
        } else {
            Vec::new()
        };
        let part = codes
            .iter()
            .find(|a| a.eq_ignore_ascii_case(exact))
            .or_else(|| {
                codes
                    .iter()
                    .find(|a| cfg.get("DEVICE").is_some_and(|p| a.eq_ignore_ascii_case(p)))
            })
            .cloned()
            .unwrap_or_default();
        let request = Request {
            native: matches!(tool, Backend::Open(_)) || tool == Backend::QuickLogic,
            device: row.device.clone(),
            part,
            top: if tool == Backend::Efinity {
                String::new()
            } else if top.is_empty() {
                cfg.get("TOP").cloned().unwrap_or_default()
            } else {
                top.into()
            },
            clock: cfg.get("CLK").cloned().unwrap_or_default(),
            mhz: cfg.get("FREQ").cloned().unwrap_or_default(),
            ..Default::default()
        };
        Self {
            tool,
            request,
            codes,
            job: None,
            result: None,
            cancel: Arc::new(AtomicBool::new(false)),
        }
    }

    fn settings(&mut self, ui: &mut egui::Ui) {
        let r = &mut self.request;
        let tool = self.tool;
        ui.label(theme::muted(format!(
            "{} · {}   {}",
            r.device,
            tool.name(),
            tool.scope()
        )));
        ui.label(theme::small("Use only trusted sources and constraints. Vendor constraints can execute Tcl. The project target stays unchanged."));
        ui.add_space(10.0);
        egui::Grid::new("vendor_settings")
            .spacing(Vec2::new(14.0, 8.0))
            .num_columns(2)
            .show(ui, |ui| {
                if tool == Backend::NanoXplore {
                    ui.label("Die");
                    ui.label(&r.device);
                } else {
                    ui.label(if tool == Backend::Libero {
                        "Exact die"
                    } else {
                        "Exact part"
                    });
                    if self.codes.is_empty() {
                        ui.add(
                            egui::TextEdit::singleline(&mut r.part)
                                .hint_text(if tool == Backend::Efinity {
                                    "Packaged device, e.g. Ti60F225"
                                } else {
                                    "Include package and speed grade"
                                })
                                .desired_width(290.0),
                        );
                    } else {
                        egui::ComboBox::from_id_salt("vendor_code")
                            .width(280.0)
                            .selected_text(if r.part.is_empty() {
                                "Choose an order code"
                            } else {
                                &r.part
                            })
                            .show_ui(ui, |ui| {
                                for name in &self.codes {
                                    ui.selectable_value(&mut r.part, name.clone(), name);
                                }
                            });
                    }
                }
                ui.end_row();
                if tool == Backend::Efinity {
                    choose_file(ui, "Efinity project", "xml", &mut r.constraints);
                    ui.label("Sources");
                    ui.label(theme::muted(
                        "Uses HDL and constraints from the selected XML project.",
                    ));
                    ui.end_row();
                } else {
                    ui.label("Top");
                    ui.text_edit_singleline(&mut r.top);
                    ui.end_row();
                    let ext = tool.constraints();
                    choose_file(
                        ui,
                        &format!("{} constraints", ext.to_uppercase()),
                        ext,
                        &mut r.constraints,
                    );
                }
                if matches!(tool, Backend::Libero | Backend::Anlogic | Backend::Ace) {
                    choose_file(ui, "Timing constraints", "sdc", &mut r.sdc);
                }
                if tool == Backend::Anlogic && r.part != "EG4S20BG256" {
                    choose_file(ui, "TD project (.al)", "al", &mut r.project_file);
                }
                if tool == Backend::Libero {
                    ui.label("Package");
                    ui.text_edit_singleline(&mut r.package);
                    ui.end_row();
                    for (label, field, choices) in [
                        ("Speed", &mut r.speed, &["STD", "-1"][..]),
                        ("Voltage (V)", &mut r.voltage, &["1.0", "1.05", "1.2"][..]),
                        (
                            "Temperature",
                            &mut r.range,
                            &["COM", "IND", "EXT", "MIL", "TGrade1", "TGrade2"][..],
                        ),
                    ] {
                        ui.label(label);
                        egui::ComboBox::from_id_salt(label)
                            .selected_text(if field.is_empty() {
                                "Choose"
                            } else {
                                field.as_str()
                            })
                            .show_ui(ui, |ui| {
                                for choice in choices {
                                    ui.selectable_value(field, choice.to_string(), *choice);
                                }
                            });
                        ui.end_row();
                    }
                }
                if matches!(
                    tool,
                    Backend::Open(vendor::Flow::Spartan | vendor::Flow::Certus)
                        | Backend::QuickLogic
                ) {
                    ui.label("Route seeds");
                    egui::ComboBox::from_id_salt("open_route_seeds")
                        .selected_text(
                            r.seeds
                                .map(|n| n.to_string())
                                .unwrap_or_else(|| "Automatic".into()),
                        )
                        .show_ui(ui, |ui| {
                            ui.selectable_value(&mut r.seeds, None, "Automatic");
                            for n in 1..=8 {
                                ui.selectable_value(&mut r.seeds, Some(n), n.to_string());
                            }
                        });
                    ui.end_row();
                }
                if tool == Backend::Open(vendor::Flow::Spartan) {
                    ui.label("Optimize for");
                    ui.horizontal(|ui| {
                        for (key, label) in
                            [("", "Speed"), ("area", "Area"), ("fast", "Build time")]
                        {
                            ui.selectable_value(&mut r.spartan.opt_goal, key.to_string(), label);
                        }
                    });
                    ui.end_row();
                    ui.label("Effort");
                    ui.horizontal(|ui| {
                        for (key, label) in [("", "Normal"), ("high", "High")] {
                            ui.selectable_value(&mut r.spartan.effort, key.to_string(), label);
                        }
                        ui.label("First seed");
                        let mut seed = r.spartan.seed.unwrap_or(1);
                        if ui
                            .add(egui::DragValue::new(&mut seed).range(1..=u32::MAX))
                            .changed()
                        {
                            r.spartan.seed = Some(seed);
                        }
                    });
                    ui.end_row();
                    ui.label("Startup clock");
                    ui.horizontal(|ui| {
                        for (key, label) in
                            [("", "Cclk"), ("JtagClk", "JtagClk"), ("UserClk", "UserClk")]
                        {
                            ui.selectable_value(&mut r.spartan.startup_clk, key.to_string(), label);
                        }
                    });
                    ui.end_row();
                    ui.label("PROM output");
                    ui.checkbox(&mut r.spartan.prom_bin, "Also export raw design.bin")
                        .on_hover_text("The configuration payload without the .bit file header.");
                    ui.end_row();
                }
                if tool == Backend::QuickLogic {
                    ui.label("Include and memory files");
                    ui.horizontal_wrapped(|ui| {
                        if ui.button("Add files…").clicked() {
                            if let Some(paths) = rfd::FileDialog::new()
                                .add_filter(
                                    "HDL includes or memory",
                                    &["vh", "svh", "hex", "mem", "bin", "dat"],
                                )
                                .pick_files()
                            {
                                r.extras.extend(paths);
                            }
                        }
                        if !r.extras.is_empty() {
                            let names = r
                                .extras
                                .iter()
                                .map(|p| p.display().to_string())
                                .collect::<Vec<_>>();
                            ui.label(format!("{} files", names.len()))
                                .on_hover_text(names.join("\n"));
                            if ui.button("Clear").clicked() {
                                r.extras.clear();
                            }
                        }
                    });
                    ui.end_row();
                    ui.label("Logic");
                    ui.checkbox(&mut r.no_clock, "Combinational design without clocks");
                    ui.end_row();
                }
                if matches!(tool, Backend::Quartus | Backend::QuickLogic) && !r.no_clock {
                    ui.label("Clock");
                    ui.horizontal(|ui| {
                        ui.add(
                            egui::TextEdit::singleline(&mut r.clock)
                                .hint_text("Clock port")
                                .desired_width(120.0),
                        );
                        ui.add(
                            egui::TextEdit::singleline(&mut r.mhz)
                                .hint_text("Frequency")
                                .desired_width(86.0),
                        );
                        ui.label("MHz");
                    });
                    ui.end_row();
                }
                if matches!(tool, Backend::Open(flow) if flow.timed()) {
                    ui.label("Clock target");
                    ui.horizontal(|ui| {
                        ui.add(
                            egui::TextEdit::singleline(&mut r.mhz)
                                .hint_text("Optional")
                                .desired_width(86.0),
                        );
                        ui.label("MHz. No image is written if the estimate misses it.");
                    });
                    ui.end_row();
                }
                if tool == Backend::Quartus {
                    ui.label("I/O standard");
                    egui::ComboBox::from_id_salt("vendor_io")
                        .width(250.0)
                        .selected_text(if r.io_standard.is_empty() {
                            "Choose for all pins"
                        } else {
                            &r.io_standard
                        })
                        .show_ui(ui, |ui| {
                            for s in vendor::STANDARDS {
                                ui.selectable_value(&mut r.io_standard, s.to_string(), *s);
                            }
                        });
                    ui.end_row();
                }
                if tool.linux() {
                    ui.label(if cfg!(windows) {
                        "WSL tools folder"
                    } else {
                        "Linux tools folder"
                    });
                    let mut path = r
                        .tool
                        .as_ref()
                        .map(|p| p.display().to_string())
                        .unwrap_or_default();
                    if ui
                        .add(
                            egui::TextEdit::singleline(&mut path)
                                .hint_text(if tool == Backend::QuickLogic {
                                    "/opt/quicklogic"
                                } else {
                                    "Default Linux installation"
                                })
                                .desired_width(310.0),
                        )
                        .changed()
                    {
                        r.tool = (!path.is_empty()).then(|| PathBuf::from(path));
                    }
                    ui.end_row();
                    return;
                }
                ui.label(if matches!(tool, Backend::Open(_)) {
                    "Open tools folder"
                } else if matches!(tool, Backend::Ise | Backend::Ise10) {
                    "ISE bin folder"
                } else if tool == Backend::Efinity {
                    "efx_run.py"
                } else {
                    "Tool executable"
                });
                ui.horizontal_wrapped(|ui| {
                    if ui.button("Browse…").clicked() {
                        let picker = rfd::FileDialog::new();
                        let selected =
                            if matches!(tool, Backend::Ise | Backend::Ise10 | Backend::Open(_)) {
                                picker.pick_folder()
                            } else {
                                picker.pick_file()
                            };
                        if let Some(path) = selected {
                            r.tool = Some(path);
                        }
                    }
                    if let Some(path) = &r.tool {
                        ui.label(path.file_name().unwrap_or_default().to_string_lossy())
                            .on_hover_text(path.display().to_string());
                        if ui.small_button("Reset").clicked() {
                            r.tool = None;
                        }
                    } else {
                        ui.label(theme::muted("Automatic detection"));
                    }
                });
                ui.end_row();
            });
    }
}

impl StudioApp {
    pub(super) fn vendor_dialog(&mut self, ctx: &egui::Context) {
        let Some(panel) = self.synth_ui.vendor.as_mut() else {
            return;
        };
        if let Some(rx) = &panel.job {
            let result = match rx.try_recv() {
                Ok(r) => Some(r),
                Err(TryRecvError::Empty) => None,
                Err(TryRecvError::Disconnected) => {
                    Some(Err("Implementation stopped unexpectedly.".into()))
                }
            };
            if let Some(r) = result {
                panel.result = Some(r);
                panel.job = None;
            }
        }
        let busy = panel.job.is_some();
        let mut open = true;
        let mut start = false;
        let mut back = false;
        theme::modal(
            ctx,
            "external_bitstream",
            if panel.request.native {
                "Build with open tools"
            } else {
                "Build an external bitstream"
            },
            620.0,
            &mut open,
            |ui| {
                let before = panel.request.clone();
                ui.add_enabled_ui(!busy, |ui| panel.settings(ui));
                if panel.request != before {
                    panel.result = None;
                }
                ui.add_space(12.0);
                if let Some(result) = &panel.result {
                    match result {
                        Err(msg) => {
                            egui::ScrollArea::vertical()
                                .max_height(112.0)
                                .show(ui, |ui| {
                                    ui.colored_label(pal().warning, msg);
                                });
                        }
                        Ok(r) => {
                            ui.strong(format!("{}  ·  {}  ·  {} bytes", r.part, r.image, r.bytes));
                            ui.colored_label(pal().warning, "Unverified image. Review placement, timing, warnings and board wiring.");
                            for note in &r.notices {
                                ui.label(egui::RichText::new(note).small().color(pal().warning));
                            }
                            ui.horizontal_wrapped(|ui| {
                                if ui.button("Open results").clicked() {
                                    workspace::open_folder_in_os(&r.dir);
                                }
                                if ui.button("Export image and reports…").clicked() {
                                    if let Some(out) = rfd::FileDialog::new()
                                        .set_title("Choose an empty folder")
                                        .pick_folder()
                                    {
                                        match r.export(&out) {
                                            Ok(()) => {
                                                self.toasts.success("Exported image and reports")
                                            }
                                            Err(e) => self.toasts.error(e.to_string()),
                                        }
                                    }
                                }
                            });
                        }
                    }
                }
                theme::dialog_footer(ui, |ui| {
                    if busy {
                        ui.spinner();
                        ui.label("Running implementation…");
                        if ui.button("Cancel").clicked() {
                            panel.cancel.store(true, Ordering::Relaxed);
                        }
                    } else {
                        back = ui.button("Back to devices").clicked();
                        start = ui
                            .add_enabled_ui(!self.building, |ui| {
                                theme::primary_button(ui, icon::CPU, "Build bitstream")
                            })
                            .inner
                            .clicked();
                    }
                });
            },
        );
        if !open || back {
            if busy {
                panel.cancel.store(true, Ordering::Relaxed);
            } else {
                self.synth_ui.open = back;
                self.synth_ui.vendor = None;
            }
            return;
        }
        if start && self.save_dirty() {
            let Some(dir) = self.project_dir() else {
                return;
            };
            let panel = self.synth_ui.vendor.as_mut().unwrap();
            let mut request = panel.request.clone();
            if panel.tool != Backend::Efinity {
                if let Err(e) = request.project(&dir) {
                    panel.result = Some(Err(e.1));
                    return;
                }
            }
            if panel.tool == Backend::Anlogic && request.part == "EG4S20BG256" {
                request.project_file.clear();
            }
            let rows = self.devices.clone();
            let (tx, rx) = mpsc::channel();
            let cancel = Arc::new(AtomicBool::new(false));
            panel.cancel = cancel.clone();
            panel.job = Some(rx);
            panel.result = None;
            let ctx = ctx.clone();
            std::thread::spawn(move || {
                let outcome = vendor::run(&request, &rows, &cancel).map_err(|e| e.1);
                let _ = tx.send(outcome);
                ctx.request_repaint();
            });
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn external_build_forms_preserve_project_and_require_explicit_io_settings() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let rows = core::read_devices_checked(root).unwrap();
        for mode in [theme::ThemeMode::Dark, theme::ThemeMode::Light] {
            let ctx = egui::Context::default();
            let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
            theme::apply(&ctx, mode, 1.0);
            app.device = "5CEBA4F23C8".into();
            for target in [
                "XC2C32A-6-VQ44",
                "EPM3064ATC44-10",
                "5M240ZT100C5",
                "EPM240T100C5",
                "PAL20L8-5PC",
                "PALC16R4-25VC",
                "XCR3032XL-VQ44",
                "XC9572-PC84",
                "XC95144XV-TQ100",
                "XA6SLX9-CSG225-2",
                "XC9536XL-PC44",
                "LC4032V-5TN44C",
                "ATF1502AS-10JU44",
                "ATF1508AS-10JU84",
                "XA2C32A-6-VQ44",
                "SLG46621V",
                "EP4CE22F17C6",
                "XC6SLX9-TQG144-2",
                "LFD2NX-17-8MG121C",
                "XC7VX485TFFG1761-2",
            ] {
                let (row, _) = engine::resolve_device(&rows, target).unwrap();
                let tool = Backend::native_for_device(row).unwrap();
                let panel = Panel::new(tool, row, target, "top", root);
                assert!(panel.request.native);
                assert_eq!(panel.request.part, target);
                app.synth_ui.vendor = Some(panel);
                let _ = ctx.run(egui::RawInput::default(), |ctx| app.vendor_dialog(ctx));
                assert_eq!(app.device, "5CEBA4F23C8");
                assert!(!app.building);
            }
            for target in [
                "10M50DAF484C7G",
                "XC6SLX9",
                "XC2S50",
                "XCZU7EV",
                "LIFCL-33",
                "M2S005",
                "EG4S20BG256",
                "Ti60",
                "NX1H35AS",
                "HD1000",
                "EOS-S3-PD64",
            ] {
                let (row, _) = engine::resolve_device(&rows, target).unwrap();
                let tool = Backend::for_device(row).unwrap();
                let panel = Panel::new(tool, row, target, "top", root);
                if tool == Backend::Quartus {
                    assert_eq!(panel.request.part, target);
                    assert!(panel.request.io_standard.is_empty());
                }
                app.synth_ui.vendor = Some(panel);
                let _ = ctx.run(egui::RawInput::default(), |ctx| app.vendor_dialog(ctx));
                assert_eq!(app.device, "5CEBA4F23C8");
                assert!(!app.building);
            }
        }
    }
}
