// SPDX-License-Identifier: MPL-2.0
//! Build results reflow with the workspace. Defer commands until after drawing
//! so the report and its seed logs can stay borrowed for the entire frame.
use super::{icon, pal, theme, widgets, workspace, BuildReport, Effort, Status, StudioApp, Verdict};
use eframe::egui::{self, Align, Layout, RichText, Ui, Vec2};

pub(super) enum Action {
    ExportHtml,
    ExportMarkdown,
    ExportArchive,
    SaveBitstream,
    Timing,
    Search(Effort),
    Copied,
}

pub(super) fn summary(ui: &mut Ui, app: &StudioApp, r: &BuildReport) -> Option<Action> {
    let mut action = None;
    egui::ScrollArea::vertical().auto_shrink([false, false]).show(ui, |ui| {
        theme::page_frame().show(ui, |ui| {
            let width = ui.available_width().min(1920.0);
            ui.set_width(width);
            ui.spacing_mut().item_spacing.x = 12.0;
            ui.horizontal(|ui| {
                ui.vertical(|ui| {
                    ui.set_max_width((ui.available_width() - 268.0).max(120.0));
                    let title = format!("{} build report", app.project_name());
                    ui.add(egui::Label::new(theme::page_title(&title)).truncate())
                        .on_hover_text(title);
                    ui.label(theme::muted(format!(
                        "{} · {}{}",
                        r.device,
                        if r.package.is_empty() { &app.package } else { &r.package },
                        if app.report_time > 0 {
                            format!(" · {}", workspace::relative_time(ui.ctx(), app.report_time))
                        } else {
                            String::new()
                        }
                    )));
                });
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    ui.menu_button(
                        RichText::new(format!("{}  Export  {}", icon::EXPORT, icon::CARET_DOWN)),
                        |ui| {
                            if ui.button("HTML report…").clicked() {
                                ui.close_menu();
                                action = Some(Action::ExportHtml);
                            }
                            if ui.button("Markdown report…").clicked() {
                                ui.close_menu();
                                action = Some(Action::ExportMarkdown);
                            }
                            if ui.button("Project archive (.zip)…").clicked() {
                                ui.close_menu();
                                action = Some(Action::ExportArchive);
                            }
                        },
                    );
                    if theme::button(ui, icon::FOLDER_OPEN, "Build folder").clicked() {
                        workspace::open_folder_in_os(&r.out_dir);
                    }
                });
            });
            ui.add_space(16.0);

            metrics(ui, r, app.build_elapsed as f64);
            ui.add_space(12.0);
            let results = |ui: &mut Ui, action: &mut Option<Action>| {
                verification(ui, r, action);
                ui.add_space(12.0);
                let resources = |ui: &mut Ui| {
                    theme::card_with_header(
                        ui,
                        "Resource utilization",
                        |_| {},
                        |ui| {
                            widgets::draw_utilization(ui, &r.utilization, 16);
                        },
                    )
                };
                if ui.available_width() >= 850.0 {
                    ui.columns(2, |cols| {
                        resources(&mut cols[0]);
                        seeds(&mut cols[1], app, r, action);
                    });
                } else {
                    resources(ui);
                    ui.add_space(12.0);
                    seeds(ui, app, r, action);
                }
            };
            if width >= 1440.0 {
                let files_width = (width * 0.27).clamp(400.0, 480.0);
                let results_width = width - files_width - ui.spacing().item_spacing.x;
                ui.horizontal_top(|ui| {
                    ui.vertical(|ui| {
                        ui.set_width(results_width);
                        results(ui, &mut action);
                    });
                    ui.vertical(|ui| {
                        ui.set_width(files_width);
                        files(ui, r, &mut action);
                    });
                });
            } else {
                results(ui, &mut action);
                ui.add_space(12.0);
                files(ui, r, &mut action);
            }
        });
    });
    action
}

/// Name a single failed stage. Keep the overall failure visible when
/// multiple stages failed and the report needs to explain all of them.
pub(super) fn result_status(r: &BuildReport) -> (Status, &'static str) {
    match r.verdict() {
        Verdict::Verified => (Status::Pass, "Verified"),
        Verdict::Unverified => (Status::Warn, "Not fully verified"),
        Verdict::Failed => {
            let label = match (r.timing_state == "missed", r.check_state == "fail", r.formal_state == "fail") {
                _ if !r.build_ok => "Build failed",
                _ if r.timing_state == "hold violation" => "Hold violation",
                (true, false, false) => "Timing missed",
                (false, true, false) => "Simulation failed",
                (false, false, true) => "Proof failed",
                _ => "Failed",
            };
            (Status::Fail, label)
        }
    }
}

fn has_frequency(r: &BuildReport) -> bool {
    r.fmax.is_finite() && r.fmax > 0.0 && r.timing_state != "no clock"
}

pub(super) fn result_line(r: &BuildReport, label: &str) -> String {
    if has_frequency(r) {
        format!("{label} · {:.2} MHz", r.fmax)
    } else {
        label.to_owned()
    }
}

pub(super) fn completion_message(r: &BuildReport) -> String {
    match r.verdict() {
        Verdict::Verified if r.reused => result_line(r, "Restored verified build"),
        Verdict::Verified => result_line(r, "Build verified"),
        Verdict::Unverified => format!("Not fully verified · {}", r.verdict_reasons().join(", ")),
        Verdict::Failed if !r.build_ok => "Build failed. See the output log.".into(),
        Verdict::Failed => format!("Failed · {}", r.verdict_reasons().join(", ")),
    }
}

pub(super) fn frequency_metric(ui: &mut Ui, r: &BuildReport) {
    let p = pal();
    if has_frequency(r) {
        let color = match r.timing_state.as_str() {
            "met" => p.success,
            "missed" | "hold violation" => p.danger,
            _ => p.text,
        };
        theme::metric(ui, "Maximum frequency", &format!("{:.2}", r.fmax), "MHz", &r.frequency_caption(), color);
    } else {
        theme::metric(ui, "Maximum frequency", "—", "", &frequency_detail(r), p.text);
    }
}

fn frequency_detail(r: &BuildReport) -> String {
    if r.timing_state == "no clock" {
        return "No clocked path".into();
    }
    if !has_frequency(r) {
        if r.timing_state == "not run" && !r.timing_source.is_empty() {
            return r.timing_source.clone();
        }
        return "No frequency estimate".into();
    }
    if r.target_mhz <= 0.0 {
        return format!("{:.2} MHz achieved", r.fmax);
    }
    format!("{:.2} MHz achieved, {:.2} MHz required", r.fmax, r.target_mhz)
}

fn metrics(ui: &mut Ui, r: &BuildReport, elapsed: f64) {
    let p = pal();
    let res = workspace::summarize_resources(r);
    let (status, label) = result_status(r);
    let caption = if r.reused {
        "Verified build restored"
    } else if !r.build_ok {
        "No bitstream"
    } else if r.implementation_reused {
        "Reused verified route"
    } else if r.verification_reused {
        "Kept verified route"
    } else if !r.reused_seeds.is_empty() {
        "New route selected"
    } else if r.synthesis_reused {
        "Reused synthesis · routed again"
    } else {
        "Bitstream generated"
    };
    let n = if ui.available_width() >= 950.0 { 4 } else { 2 };
    for row in 0..(4 / n) {
        ui.columns(n, |cols| {
            for (col, ui) in cols.iter_mut().enumerate() {
                theme::card().show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    match row * n + col {
                        0 => {
                            let label = match r.verdict() {
                                Verdict::Unverified => "Unverified",
                                Verdict::Failed if ui.available_width() < 220.0 => "Failed",
                                _ => label,
                            };
                            theme::metric(
                                ui,
                                "Result",
                                &format!("{} {label}", status.icon()),
                                "",
                                caption,
                                status.color(),
                            );
                        }
                        1 => frequency_metric(ui, r),
                        2 => {
                            if res.logic_total > 0 {
                                let caption = if res.ffs > 0 {
                                    format!("{} LUTs · {} flip-flops", res.luts, res.ffs)
                                } else {
                                    format!("{} of {} logic cells", res.luts, res.logic_total)
                                };
                                theme::metric(ui, "Logic used", &res.logic_pct.to_string(), "%", &caption, p.text);
                            } else {
                                theme::metric(ui, "Logic used", "—", "", "No logic capacity reported", p.text);
                            }
                        }
                        _ => {
                            let t = if r.elapsed_s > 0.0 { r.elapsed_s } else { elapsed };
                            theme::metric(
                                ui,
                                if r.reused { "Restore time" } else { "Build time" },
                                &widgets::fmt_duration(t),
                                "",
                                &r.routing_summary(),
                                p.text,
                            );
                        }
                    }
                });
            }
        });
    }
}

fn gowin_models(ui: &mut Ui, r: &BuildReport) {
    let models = &r.unverified_gowin_models;
    let margins = models.iter().all(|m| m.checks.is_some());
    let mut mhz = r.target_mhz;
    if margins {
        let id = ui.make_persistent_id(("gowin_trial_mhz", &r.out_dir, &r.sha256, r.target_mhz.to_bits()));
        mhz = ui.data(|data| data.get_temp::<f64>(id)).unwrap_or(r.target_mhz);
        ui.horizontal_wrapped(|ui| {
            ui.label(theme::strong("Try a clock"));
            ui.add(egui::DragValue::new(&mut mhz).range(0.001..=1_000_000.0)
                .speed(0.5).max_decimals(3).suffix(" MHz"))
                .on_hover_text("Drag or type a frequency. Only this comparison changes.");
            if mhz != r.target_mhz && ui.small_button("Reset to build target").clicked() {
                mhz = r.target_mhz;
            }
            ui.label(theme::muted(format!("{:.3} ns per cycle", 1000.0 / mhz)));
        });
        ui.data_mut(|data| data.insert_temp(id, mhz));
        ui.label(theme::muted("Negative setup slack means the modeled path is too slow. Same-edge hold slack stays fixed when the clock changes."));
    }
    // Keep setup and hold together on narrow report panels.
    egui::ScrollArea::horizontal().id_salt("gowin_model_scroll").show(ui, |ui| {
        egui::Grid::new("gowin_models").spacing(Vec2::new(12.0, 4.0)).show(ui, |ui| {
            ui.label(theme::strong("Table"));
            ui.label(theme::strong("Model MHz"));
            if margins {
                ui.label(theme::strong("Setup ns")).on_hover_text("Worst setup slack, assuming a 50% duty cycle");
                ui.label(theme::strong("Hold ns")).on_hover_text("Worst hold slack between registers on the same edge");
            }
            for label in ["Path ns", "Cells ns", "Routing ns", "Hypothesis"] {
                ui.label(theme::strong(label));
            }
            ui.end_row();
            for row in models {
                ui.label(&row.model);
                ui.monospace(format!("{:.2}", row.model_mhz));
                if let Some(checks) = row.checks.as_ref().filter(|_| margins) {
                    for ns in [checks.setup_slack_ns(mhz), checks.hold_slack_ns] {
                        let text = ns.map(|v| format!("{v:+.3}")).unwrap_or_else(|| "—".into());
                        let mut value = RichText::new(text).monospace();
                        if ns.is_some_and(|v| v < 0.0) {
                            value = value.color(pal().warning);
                        }
                        ui.label(value);
                    }
                }
                for ns in [row.path_ns, row.cells_ns, row.routing_ns] {
                    ui.monospace(format!("{ns:.3}"));
                }
                ui.label(theme::muted(row.hypothesis.as_deref().unwrap_or("")));
                ui.end_row();
            }
        });
    });
}

fn verification(ui: &mut Ui, r: &BuildReport, action: &mut Option<Action>) {
    let p = pal();
    let mut show_timing = false;
    theme::card_with_header(
        ui,
        "Verification",
        |ui| {
            show_timing = theme::ghost_button(ui, icon::TIMER, "Timing details").clicked();
        },
        |ui| {
            if r.implementation_reused {
                ui.label(theme::muted("Synthesis produced the same circuit. The formal proof still applies. Simulation uses the current RTL."));
                ui.add_space(6.0);
            } else if r.verification_reused {
                ui.label(theme::muted("The original route still won. Its bitstream and verification files matched the saved checksums."));
                ui.add_space(6.0);
            }
            let detail_width = (ui.available_width() - 312.0).max(160.0);
            egui::Grid::new("verif")
                .num_columns(3)
                .max_col_width(detail_width)
                .spacing(Vec2::new(16.0, 10.0))
                .show(ui, |ui| {
                    for (label, state, line) in [
                        ("Timing", r.timing_state.as_str(), frequency_detail(r)),
                        ("Post-route simulation", r.check_state.as_str(), r.check_line.clone()),
                        ("Formal equivalence", r.formal_state.as_str(), r.formal_line.clone()),
                    ] {
                        ui.label(theme::strong(label));
                        let (st, txt) = match state {
                            "pass" => (Status::Pass, "Passed"),
                            "met" => (Status::Pass, "Met"),
                            "fail" => (Status::Fail, "Failed"),
                            "hold violation" => (Status::Fail, "Hold violation"),
                            "missed" => (Status::Fail, "Missed"),
                            "no clock" => (Status::Info, "No clock"),
                            "unproven" => (Status::Warn, "Inconclusive"),
                            _ => (Status::Skipped, "Not run"),
                        };
                        theme::status_chip(ui, st, txt);
                        ui.add(egui::Label::new(theme::muted(widgets::short_detail(&line))).wrap());
                        ui.end_row();
                    }
                });
            if let Some(search) = &r.optimization {
                ui.add_space(10.0);
                ui.label(theme::strong(search.summary()));
                egui::Grid::new("mapping_trials").spacing(Vec2::new(16.0, 5.0)).show(ui, |ui| {
                    for title in ["Mapping", if search.physical_luts { "Physical LUTs" } else { "Logic cells" }, "Best clock", "Result"] {
                        ui.label(theme::muted(title));
                    }
                    ui.end_row();
                    for t in &search.trials {
                        ui.label(&t.mapping);
                        ui.label(t.cells.map(|v| v.to_string()).unwrap_or_else(|| "—".into()));
                        ui.label(t.mhz.map(|v| format!("{v:.2} MHz")).unwrap_or_else(|| "—".into()));
                        if t.mapping == search.selected {
                            theme::status_chip(ui, Status::Info, "Selected");
                        } else {
                            ui.label(theme::muted(&t.status));
                        }
                        ui.end_row();
                    }
                });
            }
            if !r.unverified_gowin_models.is_empty() {
                ui.add_space(10.0);
                ui.horizontal_wrapped(|ui| {
                    theme::status_chip(ui, Status::Warn, "Unverified");
                    ui.label(theme::strong("Timing models on this route"));
                });
                ui.label(theme::muted(format!("{} None of these estimates sets a safe clock for this part.", r.gowin_model_guidance())));
                gowin_models(ui, r);
                for row in &r.unverified_gowin_models {
                    let Some(path) = &row.critical_path else { continue };
                    let Some(slowest) = path.longest_step() else { continue };
                    let title = format!("Table {}   ·   {} steps   ·   Longest step {:.3} ns ({})",
                                        row.model, path.steps.len(), slowest.delay_ns, slowest.kind);
                    egui::CollapsingHeader::new(title)
                        .id_salt(("gowin_path", &row.model))
                        .show(ui, |ui| {
                            if let Some(checks) = &row.checks {
                                if let (Some(ns), Some(end)) = (checks.hold_slack_ns, &checks.hold_endpoint) {
                                    ui.add(egui::Label::new(theme::muted(format!("Worst same-edge hold slack {ns:+.3} ns at {end}"))).wrap().selectable(true));
                                }
                            }
                            ui.label(theme::muted(format!("Unverified critical path on {}", path.clock)));
                            let mut total = 0.0;
                            for (index, step) in path.steps.iter().enumerate() {
                                total += step.delay_ns;
                                ui.add_space(4.0);
                                let label = format!("{}. {}    {:+.3} ns    {:.3} ns total",
                                                    index + 1, step.kind, step.delay_ns, total);
                                if std::ptr::eq(step, slowest) {
                                    ui.label(theme::strong(format!("{label}    Longest step")));
                                } else {
                                    ui.label(theme::muted(label));
                                }
                                let endpoints = if step.from == step.to {
                                    step.from.clone()
                                } else {
                                    format!("{} → {}", step.from, step.to)
                                };
                                ui.add(egui::Label::new(theme::mono(&endpoints)).wrap().selectable(true));
                                if let Some(net) = &step.net {
                                    ui.add(egui::Label::new(theme::muted(format!("Net {net}"))).wrap().selectable(true));
                                }
                            }
                        });
                }
            }
            if !r.notes.is_empty() {
                ui.add_space(8.0);
                for n in &r.notes {
                    ui.horizontal_wrapped(|ui| {
                        ui.label(RichText::new(icon::INFO).color(p.warning));
                        ui.label(theme::muted(n));
                    });
                }
            }
            log_preview(ui, r, action);
            ui.add_space(6.0);
            ui.label(theme::faint("Simulation compares RTL and routed outputs for the same inputs. Formal verification checks equivalence with the synthesized netlist."));
        },
    );
    if show_timing {
        *action = Some(Action::Timing);
    }
}

// Read a bounded excerpt only on demand. Formal logs can be many megabytes.
fn check_logs(r: &BuildReport) -> String {
    use std::io::{Read, Seek, SeekFrom};
    const LIMIT: u64 = 4096;
    let mut text = String::new();
    for (state, names) in [
        (&r.check_state, &["check.log", "check_stable.log", "check_compile.log"][..]),
        (&r.formal_state, &["formal.log", "formal_bmc.log"][..]),
    ] {
        if state == "pass" {
            continue;
        }
        for name in names {
            let path = r.out_dir.join(name);
            let Ok(meta) = path.symlink_metadata() else { continue };
            if !meta.is_file() || meta.len() == 0 {
                continue;
            }
            let Ok(mut file) = std::fs::File::open(&path) else { continue };
            let offset = meta.len().saturating_sub(LIMIT);
            let mut bytes = Vec::new();
            if file.seek(SeekFrom::Start(offset)).is_err()
                || file.take(LIMIT).read_to_end(&mut bytes).is_err()
            {
                continue;
            }
            let excerpt = String::from_utf8_lossy(&bytes);
            if excerpt.trim().is_empty() {
                continue;
            }
            if !text.is_empty() {
                text.push_str("\n\n");
            }
            text.push_str(name);
            if offset > 0 {
                text.push_str(" · last 4 KiB");
            }
            text.push('\n');
            text.push_str(excerpt.trim());
        }
    }
    text
}

fn log_preview(ui: &mut Ui, r: &BuildReport, action: &mut Option<Action>) {
    use std::sync::Arc;
    if !r.build_ok || r.out_dir.as_os_str().is_empty()
        || (r.check_state == "pass" && r.formal_state == "pass")
    {
        return;
    }
    let id = ui.make_persistent_id(("check_log_preview", &r.out_dir));
    let mut preview = ui.data(|d| d.get_temp::<Arc<String>>(id));
    ui.horizontal_wrapped(|ui| {
        let (arrow, label) = if preview.is_some() {
            (icon::CARET_DOWN, "Hide verification logs")
        } else {
            (icon::CARET_RIGHT, "View verification logs")
        };
        if theme::ghost_button(ui, arrow, label).clicked() {
            if preview.take().is_some() {
                ui.data_mut(|d| d.remove::<Arc<String>>(id));
            } else {
                let logs = Arc::new(check_logs(r));
                ui.data_mut(|d| d.insert_temp(id, logs.clone()));
                preview = Some(logs);
            }
        }
        if let Some(text) = preview.as_deref().filter(|s| !s.is_empty()) {
            if theme::ghost_button(ui, icon::COPY, "Copy excerpt").clicked() {
                ui.output_mut(|out| out.copied_text = text.clone());
                *action = Some(Action::Copied);
            }
        }
    });
    if let Some(text) = preview {
        if text.is_empty() {
            ui.label(theme::muted("No verification logs are available for these checks. Open the build folder to inspect the other files."));
            return;
        }
        egui::Frame::none()
            .fill(pal().code_bg)
            .inner_margin(10.0)
            .rounding(5.0)
            .show(ui, |ui| {
                ui.set_width(ui.available_width());
                egui::ScrollArea::vertical().id_salt(id).max_height(180.0).show(ui, |ui| {
                    ui.add(egui::Label::new(theme::mono(text.as_str())).wrap().selectable(true));
                });
            });
    }
}

fn seeds(ui: &mut Ui, app: &StudioApp, r: &BuildReport, action: &mut Option<Action>) {
    let p = pal();
    theme::card_with_header(
        ui,
        "Place-and-route seeds",
        |ui| {
            if let Some(seed) = r.selected_seed {
                ui.label(
                    RichText::new(format!("Seed {seed} selected"))
                        .font(theme::medium(12.0))
                        .color(p.accent),
                );
            }
        },
        |ui| {
            widgets::draw_seed_chart(ui, r);
            ui.add_space(4.0);
            widgets::seed_details(ui, r);
            if r.build_ok && app.project.is_some() && app.device == r.device && app.package == r.package {
                if let Some((effort, label, total)) = Effort::next_search(&app.flow(), r.seeds.len(), app.seeds) {
                    ui.add_space(8.0);
                    ui.horizontal_wrapped(|ui| {
                                    if theme::button(ui, icon::HAMMER, &format!("Try {label} · {total} seeds"))
                                        .on_hover_text("Build the current design once at higher effort. Compatible verified routes can be reused. Your usual build settings stay the same.")
                                        .clicked()
                                    {
                                        *action = Some(Action::Search(effort));
                                    }
                                    ui.label(theme::small("One build only"));
                                });
                }
            }
        },
    );
}

fn files(ui: &mut Ui, r: &BuildReport, action: &mut Option<Action>) {
    let mut save = false;
    let generated = r.bitstream.is_some()
        || r.artifacts
            .iter()
            .any(|f| matches!(f.name.as_str(), "design.bin" | "design.bit" | "design.jed"));
    theme::card_with_header(
        ui,
        "Output files",
        |ui| {
            if generated && theme::button(ui, icon::DOWNLOAD_SIMPLE, "Save bitstream…").clicked() {
                save = true;
            }
        },
        |ui| {
            if r.artifacts.is_empty() {
                ui.label(theme::muted("No output files listed."));
            }
            let compact = ui.available_width() < 560.0;
            for a in &r.artifacts {
                let (ic, col) = widgets::file_icon(&a.name);
                theme::hline(ui);
                ui.add_space(5.0);
                ui.horizontal(|ui| {
                    ui.label(RichText::new(ic).color(col));
                    let desc = artifact_desc(&a.name);
                    if compact {
                        ui.vertical(|ui| {
                            ui.spacing_mut().item_spacing.y = 2.0;
                            ui.label(theme::mono(&a.name));
                            if !desc.is_empty() {
                                ui.label(theme::small(desc));
                            }
                        });
                    } else {
                        ui.label(theme::mono(&a.name));
                        ui.label(theme::muted(desc));
                    }
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if theme::icon_button(ui, icon::COPY, &format!("Copy path to {}", a.name)).clicked() {
                            ui.output_mut(|o| o.copied_text = r.out_dir.join(&a.name).display().to_string());
                            *action = Some(Action::Copied);
                        }
                        ui.label(theme::faint(theme::human_bytes(a.size)));
                    });
                });
            }
            if !r.sha256.is_empty() {
                theme::hline(ui);
                ui.horizontal(|ui| {
                    ui.label(theme::strong("Bitstream SHA-256"));
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if theme::icon_button(ui, icon::COPY, "Copy bitstream checksum").clicked() {
                            ui.output_mut(|o| o.copied_text = r.sha256.clone());
                            *action = Some(Action::Copied);
                        }
                    });
                });
                ui.add(egui::Label::new(theme::mono(&r.sha256)).wrap());
            }
        },
    );
    if save {
        *action = Some(Action::SaveBitstream);
    }
}

fn artifact_desc(name: &str) -> &'static str {
    match name {
        "design.bin" | "design.bit" => "Bitstream",
        "design.asc" => "Text configuration (IceStorm)",
        "design.config" => "Text configuration (Trellis)",
        "design.fasm" => "FPGA assembly (Oxide)",
        "design.jed" => "JEDEC file",
        "synth.json" => "Synthesized netlist",
        "post_pnr.v" => "Routed netlist (Verilog)",
        "post_pnr.json" => "Routed netlist",
        _ => "",
    }
}
