// SPDX-License-Identifier: MPL-2.0
//! Studio's project launcher and the small example set shipped with the executable.
use super::*;

// A release need not include the repository's benchmark tree. Ship one working
// project per family without carrying any local build outputs into a bundle.
macro_rules! sample {
    ($name:literal, $rtl:literal, $pins:literal) => {
        (
            $name,
            &[
                (
                    "design.cfg",
                    include_str!(concat!("../../designs/", $name, "/design.cfg")),
                ),
                ($rtl, include_str!(concat!("../../designs/", $name, "/", $rtl))),
                ($pins, include_str!(concat!("../../designs/", $name, "/", $pins))),
            ],
        )
    };
}

type Sample = (&'static str, &'static [(&'static str, &'static str)]);
const SAMPLES: [Sample; 5] = [
    sample!("crc8_hx1k", "crc8.v", "pins.pcf"),
    sample!("fir_ecp5", "fir.v", "pins.lpf"),
    sample!("uart_xo2", "uart.v", "pins.lpf"),
    sample!("acc8_lifcl", "acc8.v", "pins.pdc"),
    sample!("counter_artix7", "counter.v", "pins.xdc"),
];

pub(super) fn examples(root: &Path) -> Vec<Example> {
    let mut items: Vec<_> = core::list_designs(root)
        .into_iter()
        .filter_map(|info| {
            Some(Example {
                title: example_title(&info.name)?,
                info,
                embedded: None,
            })
        })
        .collect();
    for (name, files) in SAMPLES {
        if items.iter().any(|e| e.info.name == name) {
            continue;
        }
        let cfg = core::parse_cfg_text(files[0].1);
        items.push(Example {
            title: example_title(name).unwrap_or(name),
            embedded: Some(files),
            info: DesignInfo {
                name: name.into(),
                path: PathBuf::new(),
                device: cfg["DEVICE"].clone(),
                package: cfg["PACKAGE"].clone(),
                family: cfg.get("FAMILY").cloned().unwrap_or_else(|| "ice40".into()),
                top: cfg["TOP"].clone(),
                freq: cfg["FREQ"].parse().unwrap_or_default(),
                is_example: true,
            },
        });
    }
    items.sort_by(|a, b| a.title.cmp(b.title).then(a.info.name.cmp(&b.info.name)));
    items
}

impl Example {
    pub(super) fn create(&self, parent: &Path) -> Result<PathBuf, String> {
        let Some(files) = self.embedded else {
            return workspace::copy_example(&self.info.path, parent);
        };
        let dir = workspace::create_example_dir(parent, &self.info.name)?;
        for (name, source) in files {
            fs::write(dir.join(name), source).map_err(|e| format!("Cannot create {name}: {e}"))?;
        }
        Ok(dir)
    }
}

impl StudioApp {
    pub(super) fn page_home(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        let p = pal();
        let pad = ((ui.available_width() - 1040.0) / 2.0).max(24.0);
        egui::ScrollArea::vertical()
            .id_salt("start")
            .auto_shrink([false, false])
            .show(ui, |ui| {
                egui::Frame::none()
                    .inner_margin(Margin::symmetric(pad, 34.0))
                    .show(ui, |ui| {
                        ui.set_width(ui.available_width());
                        ui.horizontal(|ui| {
                            ui.label(RichText::new("Projects").font(theme::semibold(26.0)).color(p.text));
                            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                                if theme::primary_button(ui, icon::PLUS, "New project")
                                    .on_hover_text("Create a project from a board or device template (Ctrl+N)")
                                    .clicked()
                                {
                                    self.begin_new_project();
                                }
                                if theme::button(ui, icon::WAVEFORM, "Virtual FPGA")
                                    .on_hover_text("Run editable Verilog on a simulated board without hardware")
                                    .clicked()
                                {
                                    self.virtual_fpga.open = true;
                                }
                                if theme::button(ui, icon::FOLDER_OPEN, "Open folder")
                                    .on_hover_text("Open a project folder (Ctrl+O)")
                                    .clicked()
                                {
                                    self.open_project_dialog(ctx);
                                }
                            });
                        });
                        ui.add_space(14.0);
                        theme::hline(ui);
                        ui.add_space(16.0);
                        let width = ui.available_width();
                        if width >= 810.0 {
                            ui.horizontal_top(|ui| {
                                ui.spacing_mut().item_spacing.x = 36.0;
                                let side = (width * 0.31).min(318.0);
                                ui.vertical(|ui| {
                                    ui.set_width(width - side - 36.0);
                                    ui.spacing_mut().item_spacing.x = 8.0;
                                    self.project_list(ui, ctx);
                                });
                                ui.vertical(|ui| {
                                    ui.set_width(side);
                                    ui.spacing_mut().item_spacing.x = 8.0;
                                    self.environment(ui);
                                });
                            });
                        } else {
                            self.project_list(ui, ctx);
                            ui.add_space(24.0);
                            self.environment(ui);
                        }
                    });
            });
    }

    fn project_list(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        let p = pal();
        ui.label(theme::title("Recent projects"));
        ui.add_space(4.0);
        if self.settings.recent_projects.is_empty() {
            egui::Frame::none()
                .fill(p.surface)
                .rounding(8.0)
                .inner_margin(16.0)
                .show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    ui.horizontal(|ui| {
                        ui.label(RichText::new(icon::FOLDER_OPEN).size(26.0).color(p.accent));
                        ui.add_space(4.0);
                        ui.vertical(|ui| {
                            ui.spacing_mut().item_spacing.y = 3.0;
                            ui.label(theme::strong("Drop a project folder or design.cfg here"));
                            ui.label(theme::muted("Projects you open will appear in this list."));
                        });
                    });
                });
        } else {
            let mut forget = None;
            let mut open = None;
            egui::ScrollArea::vertical()
                .id_salt("recent")
                .max_height(212.0)
                .show(ui, |ui| {
                    ui.spacing_mut().item_spacing.y = 2.0;
                    for path in &self.settings.recent_projects {
                        let dir = Path::new(path);
                        let name = dir.file_name().unwrap_or_default().to_string_lossy();
                        let current = self.project.as_ref().is_some_and(|pr| pr.dir == dir);
                        ui.horizontal(|ui| {
                            let width = ui.available_width() - 48.0;
                            let r = launch_row(
                                ui,
                                width,
                                icon::FOLDER,
                                p.accent,
                                &name,
                                path,
                                if current { "Resume" } else { "Open" },
                            );
                            let r = r.on_hover_text(path);
                            if r.clicked() {
                                open = Some(dir.to_path_buf());
                            }
                            r.context_menu(|ui| {
                                if ui.button("Show in file manager").clicked() {
                                    workspace::open_folder_in_os(dir);
                                    ui.close_menu();
                                }
                                if ui.button("Remove from list").clicked() {
                                    forget = Some(path.clone());
                                    ui.close_menu();
                                }
                            });
                            if !current && theme::icon_button(ui, icon::X, "Remove from recent projects").clicked() {
                                forget = Some(path.clone());
                            }
                        });
                    }
                });
            if let Some(path) = forget {
                self.settings.forget_recent(&path);
            }
            if let Some(dir) = open {
                self.open_recent(dir, ctx);
            }
        }

        ui.add_space(24.0);
        ui.horizontal(|ui| {
            ui.label(theme::title("Example projects"));
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                if theme::ghost_button(ui, icon::BOOK_OPEN, &format!("Browse all ({})", self.examples.len())).clicked()
                {
                    self.show_examples = true;
                    self.examples_family = FamilyFilter::All;
                    self.examples_search.clear();
                }
            });
        });
        ui.label(theme::muted("Open an editable copy in your projects folder."));
        ui.add_space(8.0);
        if self.examples.len() > SAMPLES.len() {
            self.home_filter.selector(ui, "home_filter");
            ui.add_space(6.0);
        }
        let mut create = None;
        let mut seen = Vec::new();
        let featured = SAMPLES
            .iter()
            .filter_map(|(name, _)| self.examples.iter().position(|e| e.info.name == *name));
        for i in featured.chain(0..self.examples.len()) {
            let e = &self.examples[i];
            let d = &e.info;
            if !self.home_filter.matches(&d.family) || seen.contains(&e.title) {
                continue;
            }
            seen.push(e.title);
            let device = self
                .resolve_device(&d.device)
                .map_or(d.device.as_str(), |r| r.device.as_str());
            let subtitle = format!(
                "{}  ·  {}  ·  {} MHz",
                device,
                d.package.to_uppercase(),
                trim_num(d.freq)
            );
            let r = launch_row(
                ui,
                ui.available_width(),
                icon::CPU,
                theme::family_color(&d.family),
                e.title,
                &subtitle,
                "Copy & open",
            );
            if r.on_hover_text(format!("Create a copy of {} in {}", d.name, self.settings.projects_dir))
                .clicked()
            {
                create = Some(i);
            }
            if seen.len() == 5 {
                break;
            }
        }
        if let Some(i) = create {
            self.request(Pending::CopyExample(i), ctx);
        }
    }

    pub(super) fn open_recent(&mut self, dir: PathBuf, ctx: &egui::Context) {
        if self.project.as_ref().is_some_and(|p| p.dir == dir) {
            self.page = Page::Editor;
        } else {
            self.request(Pending::OpenProject(dir), ctx);
        }
    }

    fn environment(&mut self, ui: &mut egui::Ui) {
        theme::card().show(ui, |ui| {
            ui.set_width(ui.available_width());
            self.toolchain_and_shortcuts(ui);
        });
    }

    fn toolchain_and_shortcuts(&mut self, ui: &mut egui::Ui) {
        let p = pal();
        ui.horizontal(|ui| {
            ui.label(theme::title("Toolchain"));
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                if self.doctor_rx.is_some() {
                    theme::spinner(ui, 16.0);
                } else if self.doctor.ok {
                    theme::status_chip(ui, Status::Pass, "Ready");
                } else {
                    theme::status_chip(ui, Status::Warn, "Check setup");
                }
            });
        });
        ui.add_space(4.0);
        if self.db.bundled_share.is_some() {
            theme::section_label(ui, "Chip databases");
            for family in chipdb::Family::ALL {
                let installed = self
                    .doctor
                    .items
                    .iter()
                    .find(|it| it.name == engine::db_item_name(family))
                    .map(|it| it.ok);
                ui.horizontal(|ui| {
                    theme::dot(ui, theme::family_color(family.id()), 4.0);
                    ui.label(theme::strong(family.label()));
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| match installed {
                        Some(true) => {
                            ui.label(theme::muted("Installed"));
                        }
                        Some(false) => {
                            if ui.link("Install…").clicked() {
                                self.open_pack_manager(None);
                            }
                        }
                        None => {
                            ui.label(theme::faint("Checking…"));
                        }
                    });
                });
            }
            ui.add_space(8.0);
        }
        theme::section_label(ui, "Optional packs");
        for pack in packs::ToolPack::ALL {
            let st = self.db.pack_status(pack);
            ui.horizontal(|ui| {
                theme::dot(ui, theme::family_color(pack.flow_color_key()), 4.0);
                ui.label(theme::strong(pack.short_label()));
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if st.is_available() {
                        ui.label(theme::muted(st.badge())).on_hover_text(st.detail());
                    } else if ui.link("Set up…").on_hover_text(pack.description()).clicked() {
                        self.open_pack_manager(Some(pack));
                    }
                });
            });
        }
        ui.add_space(6.0);
        if theme::button(ui, icon::DATABASE, "Manage packs…").clicked() {
            self.open_pack_manager(None);
        }
        if !self.doctor.ok && self.doctor_rx.is_none() {
            ui.label(
                RichText::new("Check the required tools and install at least one chip database.").color(p.warning),
            );
        }
        if theme::ghost_button(ui, icon::LIST_CHECKS, "Toolchain details").clicked() {
            self.settings_tab = SettingsTab::Toolchain;
            self.show_settings = true;
        }
        ui.add_space(16.0);
        theme::hline(ui);
        ui.add_space(14.0);
        ui.label(theme::title("Quick access"));
        for (ic, title, key, tip, id) in [
            (icon::MAGNIFYING_GLASS, "Find commands", "Ctrl+K", "Search commands, views and project files", "cmd"),
            (icon::WAVEFORM, "Open VCD waveform…", "", "Open a .vcd waveform or .ffs logic analyzer capture", "vcd"),
            (icon::BOOK_OPEN, "Getting started", "F1", "Quick-start steps and keyboard shortcuts", "help"),
            (icon::BOOK_OPEN, "Open handbook", "", "Open the offline handbook (or logicrook.dev/guide/)", "guide"),
            (icon::GEAR_SIX, "Settings", "Ctrl+,", "Appearance, toolchain, chip databases and About", "settings"),
        ] {
            ui.horizontal(|ui| {
                if theme::ghost_button(ui, ic, title).on_hover_text(tip).clicked() {
                    match id {
                        "help" => self.show_help = true,
                        "cmd" => self.commands.show(),
                        "vcd" => self.open_waveform(),
                        "guide" => self.open_handbook_topic(ui.ctx(), ""),
                        _ => self.show_settings = true,
                    }
                }
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    ui.label(theme::small(key));
                });
            });
        }
    }
}

fn launch_row(
    ui: &mut egui::Ui,
    width: f32,
    ic: &str,
    tint: Color32,
    title: &str,
    detail: &str,
    action: &str,
) -> egui::Response {
    let p = pal();
    let (rect, r) = ui.allocate_exact_size(Vec2::new(width, 54.0), Sense::click());
    let hot = r.hovered() || r.has_focus();
    let hover = ui.ctx().animate_bool(r.id, hot);
    let paint = ui.painter();
    paint.rect_filled(rect, 6.0, p.surface_alt.gamma_multiply(hover));
    let left = rect.left_center();
    let center = left + Vec2::new(24.0, 0.0);
    paint.rect_filled(
        egui::Rect::from_center_size(center, Vec2::splat(34.0)),
        7.0,
        tint.gamma_multiply(0.12),
    );
    paint.text(
        center,
        Align2::CENTER_CENTER,
        ic,
        egui::FontId::proportional(20.0),
        tint,
    );
    widgets::paint_elided(
        ui,
        left + Vec2::new(54.0, -9.0),
        title,
        theme::medium(14.0),
        p.text,
        width - 174.0,
    );
    widgets::paint_elided(
        ui,
        left + Vec2::new(54.0, 10.0),
        detail,
        egui::FontId::proportional(12.0),
        p.text_muted,
        width - 174.0,
    );
    paint.text(
        rect.right_center() - Vec2::new(12.0 - hover * 3.0, 0.0),
        Align2::RIGHT_CENTER,
        format!("{action}  {}", icon::CARET_RIGHT),
        theme::medium(12.0),
        if hot { p.accent } else { p.text_muted },
    );
    r.on_hover_cursor(egui::CursorIcon::PointingHand)
}
