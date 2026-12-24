// SPDX-License-Identifier: MPL-2.0
//! Inspect the same project on another family without changing the physical
//! target, constraints, programming state or previous implementation report.
use super::*;
use engine::synthesis::{self, Report};

type Outcome = Result<Report, String>;

#[derive(Default)]
pub(super) struct Panel {
    pub open: bool,
    pub(super) query: String,
    pub(super) family: String,
    pub(super) vendor: Option<vendor_ui::Panel>,
    pub(super) external_only: bool,
    pub(super) native_only: bool,
    selected: String,
    job: Option<Receiver<Outcome>>,
    cancel: Arc<AtomicBool>,
    result: Option<Outcome>,
}

impl Drop for Panel {
    fn drop(&mut self) {
        self.cancel.store(true, Ordering::Relaxed);
    }
}

fn matches(d: &DeviceRow, q: &str, family: &str) -> bool {
    (family.is_empty() || d.family == family)
        && (q.is_empty()
            || d.device.to_lowercase().contains(q)
            || d.family.to_lowercase().contains(q)
            || d.aliases.iter().any(|s| s.to_lowercase().contains(q)))
}

impl StudioApp {
    pub(super) fn open_synthesis(&mut self) {
        if self.synth_ui.selected.is_empty() {
            self.synth_ui.selected = self
                .current_device_row()
                .map(|d| d.device.clone())
                .unwrap_or_default();
        }
        self.synth_ui.open = true;
    }

    pub(super) fn synthesis_dialog(&mut self, ctx: &egui::Context) {
        if self.synth_ui.vendor.is_some() {
            self.vendor_dialog(ctx);
            return;
        }
        let panel = &mut self.synth_ui;
        if let Some(rx) = &panel.job {
            let result = match rx.try_recv() {
                Err(TryRecvError::Empty) => None,
                Err(TryRecvError::Disconnected) => {
                    Some(Err("Synthesis stopped unexpectedly.".into()))
                }
                Ok(result) => Some(result),
            };
            if let Some(result) = result {
                panel.job = None;
                panel.result = Some(result);
                if !panel.open {
                    self.toasts.info(
                        "Synthesis finished. Open Synthesis and bitstreams to see the result.",
                    );
                }
            }
        }
        if !panel.open {
            return;
        }
        let busy = panel.job.is_some();
        let mut open = panel.open;
        let mut start = false;
        let mut external = None;
        theme::modal(
            ctx,
            "synthesis",
            "Synthesis and bitstreams",
            640.0,
            &mut open,
            |ui| {
                ui.label(theme::muted("Map HDL with Yosys or build an image with open or vendor tools. Your project target and pin assignments stay unchanged."));
                ui.add_space(10.0);
                let mut rows: Vec<_> = self
                    .devices
                    .iter()
                    .filter(|d| synthesis::mapper(d).is_some() || d.flow == "open")
                    .filter(|d| {
                        !panel.native_only
                            || engine::vendor::Backend::native_for_device(d).is_some()
                    })
                    .filter(|d| !panel.external_only || d.status == "external")
                    .collect();
                rows.sort_by_key(|d| (&d.family, &d.device));
                ui.add_enabled_ui(!busy, |ui| {
                    ui.horizontal_wrapped(|ui| {
                        theme::search_field(
                            ui,
                            &mut panel.query,
                            "Search devices and aliases",
                            240.0,
                        );
                        let label = if panel.family.is_empty() {
                            "All families"
                        } else {
                            &panel.family
                        };
                        egui::ComboBox::from_id_salt("synthesis_family")
                            .width(180.0)
                            .selected_text(label)
                            .show_ui(ui, |ui| {
                                ui.selectable_value(
                                    &mut panel.family,
                                    String::new(),
                                    "All families",
                                );
                                let mut prev = "";
                                for d in &rows {
                                    if d.family != prev {
                                        ui.selectable_value(
                                            &mut panel.family,
                                            d.family.clone(),
                                            &d.family,
                                        );
                                        prev = &d.family;
                                    }
                                }
                            });
                    });
                    ui.horizontal_wrapped(|ui| {
                        if ui
                            .checkbox(&mut panel.native_only, "Open bitstream tools")
                            .changed()
                        {
                            panel.external_only = false;
                            panel.family.clear();
                        }
                        if ui
                            .checkbox(&mut panel.external_only, "External bitstream tools")
                            .changed()
                        {
                            panel.native_only = false;
                            panel.family.clear();
                        }
                    });
                    let q = panel.query.trim().to_lowercase();
                    rows.retain(|d| matches(d, &q, &panel.family));
                    if !rows.iter().any(|d| d.device == panel.selected) {
                        if let Some(d) = rows.iter().find(|d| {
                            rows.len() == 1
                                || d.device.eq_ignore_ascii_case(&q)
                                || d.aliases.iter().any(|a| a.eq_ignore_ascii_case(&q))
                        }) {
                            panel.selected.clone_from(&d.device);
                        }
                    }
                    ui.add_space(6.0);
                    if rows.is_empty() {
                        ui.label(theme::muted(
                            "No matching targets. Try a base model or a different family.",
                        ));
                    }
                    let height = (ctx.screen_rect().height() - 440.0).clamp(100.0, 260.0);
                    egui::ScrollArea::vertical()
                        .max_height(height)
                        .id_salt(("synth_models", &q, &panel.family))
                        .auto_shrink([false, false])
                        .show_rows(ui, 24.0, rows.len(), |ui, range| {
                            for row in &rows[range] {
                                let tool = engine::vendor::Backend::native_for_device(row)
                                    .filter(|_| !panel.external_only)
                                    .or_else(|| engine::vendor::Backend::for_device(row));
                                let suffix = tool
                                    .map(|t| format!("    ·    {}", t.name()))
                                    .unwrap_or_default();
                                let label =
                                    format!("{}    ·    {}{suffix}", row.device, row.family);
                                let r = ui.selectable_value(
                                    &mut panel.selected,
                                    row.device.clone(),
                                    label,
                                );
                                if !row.aliases.is_empty() {
                                    r.on_hover_text(row.aliases.join(", "));
                                }
                            }
                        });
                });
                let current = rows.iter().find(|d| d.device == panel.selected);
                if let Some(row) = current {
                    ui.horizontal_wrapped(|ui| {
                        ui.strong(&row.device);
                        ui.monospace(synthesis::mapper(row).unwrap_or_default());
                        let native = engine::vendor::Backend::native_for_device(row)
                            .filter(|_| !panel.external_only);
                        let vendor = engine::vendor::Backend::for_device(row)
                            .filter(|t| !panel.native_only && Some(*t) != native);
                        for tool in native.into_iter().chain(vendor) {
                            if ui
                                .add_enabled(
                                    !busy && !self.building,
                                    egui::Button::new(format!("Build with {}…", tool.name())),
                                )
                                .clicked()
                            {
                                external = Some((tool, (*row).clone()));
                            }
                        }
                    });
                }
                if let Some(result) = &panel.result {
                    ui.add_space(8.0);
                    match result {
                        Err(msg) => {
                            ui.colored_label(pal().warning, msg);
                        }
                        Ok(r) => {
                            ui.horizontal_wrapped(|ui| {
                                theme::status_chip(ui, Status::Pass, "Mapped");
                                ui.label(format!(
                                    "{} · {} · {} top-level cells · {:.2} s",
                                    r.device,
                                    r.top,
                                    r.top_cells.values().sum::<usize>(),
                                    r.elapsed_s
                                ));
                            });
                            ui.collapsing("Cell counts", |ui| {
                                for (kind, n) in &r.top_cells {
                                    ui.monospace(format!("{kind:<24} {n}"));
                                }
                            });
                        }
                    }
                }
                theme::dialog_footer(ui, |ui| {
                    if busy {
                        if theme::button(ui, icon::STOP, "Cancel").clicked() {
                            panel.cancel.store(true, Ordering::Relaxed);
                        }
                        ui.spinner();
                    } else {
                        start = ui
                            .add_enabled_ui(
                                current.is_some_and(|d| synthesis::mapper(d).is_some())
                                    && !self.building,
                                |ui| theme::primary_button(ui, icon::CPU, "Synthesize"),
                            )
                            .inner
                            .clicked();
                        if let Some(Ok(r)) = &panel.result {
                            if theme::button(ui, icon::FOLDER_OPEN, "Open results").clicked() {
                                workspace::open_folder_in_os(&r.dir);
                            }
                            if theme::button(ui, icon::EXPORT, "Export…").clicked() {
                                if let Some(out) = rfd::FileDialog::new()
                                    .set_title("Choose an empty folder")
                                    .pick_folder()
                                {
                                    match r.export(&out) {
                                        Ok(()) => {
                                            self.toasts.success("Exported netlist, report and log")
                                        }
                                        Err(e) => self
                                            .toasts
                                            .error(format!("Cannot export synthesis results: {e}")),
                                    }
                                }
                            }
                        }
                    }
                });
            },
        );
        panel.open = open;
        if let Some((tool, row)) = external {
            if let Some(dir) = self.project_dir() {
                self.synth_ui.vendor = Some(vendor_ui::Panel::new(
                    tool,
                    &row,
                    self.synth_ui.query.trim(),
                    &self.top_module,
                    &dir,
                ));
            } else {
                self.toasts.info("Open a project before building.");
            }
            return;
        }
        if start && self.save_dirty() {
            let Some(dir) = self.project_dir() else {
                return;
            };
            let req = BuildRequest {
                device: self.synth_ui.selected.clone(),
                top: self.top_module.clone(),
                design_dir: Some(dir),
                ..Default::default()
            };
            let root = self.root.clone();
            let rows = self.devices.clone();
            let (tx, rx) = mpsc::channel();
            let cancel = Arc::new(AtomicBool::new(false));
            self.synth_ui.cancel = cancel.clone();
            self.synth_ui.job = Some(rx);
            self.synth_ui.result = None;
            let ctx = ctx.clone();
            std::thread::spawn(move || {
                let result = match engine::NativeToolchain::detect(&root) {
                    Some(tc) => synthesis::run(&tc, &rows, &req, &cancel).map_err(|e| e.1),
                    None => {
                        Err("Install the native synthesis tools or set FPGAFLOW_TOOLCHAIN.".into())
                    }
                };
                let _ = tx.send(result);
                ctx.request_repaint();
            });
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn synthesis_search_preserves_the_implementation_target() {
        for mode in [theme::ThemeMode::Dark, theme::ThemeMode::Light] {
            let ctx = egui::Context::default();
            let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
            theme::apply(&ctx, mode, 1.0);
            let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
            app.devices = core::read_devices_checked(root).unwrap();
            app.device = "5CEBA4F23C8".into();
            app.package = "F23".into();
            app.open_synthesis();
            for (query, target) in [
                ("10m50daf484c7g", "10M50DA"),
                ("6slx9", "XC6SLX9"),
                ("xck26", "XCK26"),
            ] {
                app.synth_ui.query = query.into();
                let input = egui::RawInput {
                    screen_rect: Some(egui::Rect::from_min_size(
                        egui::Pos2::ZERO,
                        Vec2::new(1024.0, 640.0),
                    )),
                    ..Default::default()
                };
                let _ = ctx.run(input, |ctx| app.synthesis_dialog(ctx));
                assert_eq!(app.synth_ui.selected, target);
                assert_eq!(app.device, "5CEBA4F23C8");
                assert_eq!(app.package, "F23");
                assert!(!app.building);
            }
        }
    }
}
