// SPDX-License-Identifier: MPL-2.0
//! Keyboard-accessible launch point for Studio commands and project files.
use super::*;

#[derive(Default)]
pub(super) struct Palette {
    pub open: bool,
    query: String,
    selected: usize,
    focus: bool,
    entries: Vec<Entry>,
    state: Option<CommandState>,
}

#[derive(Default, Clone, Copy, PartialEq, Eq)]
struct CommandState {
    jobs: [bool; 3],
    show_files: Option<bool>,
    show_results: Option<bool>,
    console: bool,
}

impl Palette {
    // File actions refer to the indices of the last scan.
    pub fn invalidate(&mut self) {
        self.state = None;
    }

    fn replace_entries(&mut self, entries: Vec<Entry>, state: CommandState, reset: bool) {
        // A completed build can insert commands above the selected file. Keep
        // Enter tied to the same result even if a rescan changed file indices.
        let previous = self.entries.get(self.selected).filter(|_| !reset);
        self.selected = previous
            .and_then(|old| {
                entries
                    .iter()
                    .position(|new| new.hint == old.hint && new.title == old.title)
            })
            .unwrap_or(0);
        self.entries = entries;
        self.state = Some(state);
    }

    pub fn show(&mut self) {
        *self = Self {
            open: true,
            focus: true,
            ..Default::default()
        };
    }
}

#[derive(Clone, Copy)]
enum Action {
    New,
    Open,
    Examples,
    OpenVcd,
    Recent(usize),
    File(usize),
    NewFile,
    Save,
    Find,
    Device,
    Page(Page),
    Build,
    Rebuild,
    Sim,
    VirtualFpga,
    Lint,
    Console,
    SetPane(EditorPane, bool),
    Focus,
    ToggleWrap,
    SwitchTheme,
    ToggleContrast,
    ResetLayout,
    Settings(SettingsTab),
    Help,
    Handbook,
    Export,
}

struct Entry {
    title: Arc<str>,
    icon: &'static str,
    hint: &'static str,
    action: Action,
}

fn matches(terms: &[&str], normalized: &str) -> bool {
    terms.iter().all(|term| normalized.contains(term))
}

impl StudioApp {
    fn command_state(&self, width: f32) -> CommandState {
        CommandState {
            jobs: [self.lint_running, self.sim_running, self.building],
            show_files: self.pane_action(EditorPane::Files, width),
            show_results: self.pane_action(EditorPane::Build, width),
            console: self.console_visible(),
        }
    }

    fn entries(&self, state: CommandState) -> Vec<Entry> {
        use Action::*;
        let normalized = self.commands.query.to_lowercase();
        let terms: Vec<_> = normalized.split_whitespace().collect();
        let mut entries = Vec::new();
        let mut add = |title: &str, icon, hint, action| {
            if terms.is_empty() || matches(&terms, &title.to_lowercase()) {
                entries.push(Entry {
                    title: title.into(),
                    icon,
                    hint,
                    action,
                });
            }
        };
        if self.project.is_some() {
            add("Find in project", icon::LIST_MAGNIFYING_GLASS, "Ctrl+Shift+F", Find);
            add("Create project file", icon::FILE_PLUS, "", NewFile);
            add("Save all files", icon::FLOPPY_DISK, "Ctrl+Shift+S", Save);
            add("Change target device and package", icon::CPU, "", Device);
            add(
                if self.focus_editor && self.page == super::Page::Editor {
                    "Exit editor focus mode"
                } else {
                    "Focus editor"
                },
                icon::CORNERS_OUT,
                "F11",
                Focus,
            );
            add("Toggle word wrap in editor", icon::ARROW_BEND_DOWN_LEFT, "Alt+Z", ToggleWrap);
            // In compact mode one pane is always visible. Offer the other one.
            if let Some(show) = state.show_files {
                let title = if show { "Show project files pane" } else { "Hide project files pane" };
                add(title, icon::FOLDER_OPEN, "Ctrl+1", SetPane(EditorPane::Files, show));
            }
            if let Some(show) = state.show_results {
                let title = if show { "Show build results pane" } else { "Hide build results pane" };
                add(title, icon::LIST_CHECKS, "Ctrl+2", SetPane(EditorPane::Build, show));
            }
            add(if state.console { "Hide console" } else { "Show console" }, icon::TERMINAL_WINDOW, "Ctrl+J", Console);
            add("Reset editor layout", icon::ARROW_COUNTER_CLOCKWISE, "Panes", ResetLayout);
            if !self.lint_running {
                add("Lint project sources", icon::SEAL_CHECK, "F7", Lint);
            }
            if !self.sim_running {
                add("Run simulation", icon::PLAY, "F5", Sim);
            }
            add("Open in Virtual FPGA", icon::WAVEFORM, "", VirtualFpga);
            if !self.building {
                add("Build project", icon::HAMMER, "Ctrl+B", Build);
                add("Rebuild all stages", icon::HAMMER, "Ctrl+Shift+B", Rebuild);
            }
            add("Export project archive", icon::EXPORT, "", Export);
            for page in [
                super::Page::Home,
                super::Page::Editor,
                super::Page::Constraints,
                super::Page::Ip,
                super::Page::System,
                super::Page::Simulation,
                super::Page::Analyzer,
                super::Page::Reports,
                super::Page::Timing,
                super::Page::Chip,
                super::Page::Program,
            ] {
                add(page.title(), page.icon(), "View", Page(page));
            }
        }
        add("New project", icon::FILE_PLUS, "Ctrl+N", New);
        add("Open project folder", icon::FOLDER_OPEN, "Ctrl+O", Open);
        add("Open VCD waveform", icon::WAVEFORM, "", OpenVcd);
        add("Browse example projects", icon::BOOK_OPEN, "", Examples);
        add("Settings", icon::GEAR_SIX, "Ctrl+,", Settings(SettingsTab::Appearance));
        let (_, symbol, title) = self.settings.theme.switch_action();
        add(title, symbol, "Appearance", SwitchTheme);
        if self.settings.theme == ThemeMode::Dark {
            let label = if self.settings.high_pane_contrast {
                "Use standard pane contrast"
            } else {
                "Use high pane contrast"
            };
            add(label, icon::MOON, "Appearance", ToggleContrast);
        }
        add(
            "Check toolchain",
            icon::LIST_CHECKS,
            "Settings",
            Settings(SettingsTab::Toolchain),
        );
        add(
            "Manage databases & tool packs",
            icon::DATABASE,
            "Settings",
            Settings(SettingsTab::Databases),
        );
        add("Getting started and keyboard shortcuts", icon::QUESTION, "F1", Help);
        add("Open handbook", icon::BOOK_OPEN, "Docs", Handbook);
        for (i, path) in self.settings.recent_projects.iter().enumerate() {
            add(path, icon::FOLDER, "Recent", Recent(i));
        }
        // A long file list must never bury Settings or the other global actions.
        if let Some(project) = &self.project {
            let names = &project.explorer.names;
            if terms.is_empty() {
                entries.reserve(names.len());
            }
            for (i, name) in names.iter().enumerate() {
                if matches(&terms, &name.search_key) {
                    entries.push(Entry {
                        title: name.title.clone(),
                        icon: name.icon,
                        hint: "File",
                        action: File(i),
                    });
                }
            }
        }
        entries
    }

    fn execute(&mut self, action: Action, ctx: &egui::Context) {
        use Action::*;
        match action {
            New => self.begin_new_project(),
            Open => self.open_project_dialog(ctx),
            Examples => self.show_examples = true,
            OpenVcd => self.open_waveform(),
            Recent(i) => self.open_recent(PathBuf::from(&self.settings.recent_projects[i]), ctx),
            File(i) => {
                if let Some(path) = self.project.as_ref().and_then(|p| p.files.get(i)) {
                    self.editor.open_file(path);
                    self.page = super::Page::Editor;
                }
            }
            NewFile => {
                self.new_file_name.clear();
                self.show_new_file = true;
                self.page = super::Page::Editor;
            }
            Save => {
                if self.save_dirty() {
                    self.toasts.success("All files saved");
                }
            }
            Find => {
                self.search.show(None);
            }
            Device => self.open_device_picker(),
            Page(page) => self.page = page,
            Build => self.start_build(ctx),
            Rebuild => self.build_project(ctx, true),
            Sim => self.start_sim(ctx),
            VirtualFpga => self.open_project_in_virtual_fpga(),
            Lint => self.start_lint(ctx),
            Console => self.toggle_console(),
            SetPane(pane, visible) => self.set_pane(pane, visible, ctx.screen_rect().width()),
            Focus => self.toggle_focus(),
            ToggleWrap => {
                self.page = super::Page::Editor;
                self.editor.wrap_lines = !self.editor.wrap_lines;
            }
            SwitchTheme => self.set_theme(ctx, self.settings.theme.switch_action().0),
            ToggleContrast => {
                self.settings.high_pane_contrast = !self.settings.high_pane_contrast;
                self.apply_appearance(ctx);
            }
            ResetLayout => self.reset_editor_layout(ctx),
            Settings(tab) => {
                self.settings_tab = tab;
                self.show_settings = true;
            }
            Help => self.show_help = true,
            Handbook => self.open_handbook_topic(ctx, ""),
            Export => self.export_zip(),
        }
    }

    pub(super) fn console_visible(&self) -> bool {
        self.project.is_some() && self.page != Page::Home && if self.focus_editor && self.page == Page::Editor {
            self.focus_console
        } else {
            self.settings.show_console
        }
    }

    // A new task must still surface errors while editing in focus mode.
    pub(super) fn reveal_console(&mut self) {
        self.focus_console = true;
        self.settings.show_console = true;
    }

    pub(super) fn toggle_console(&mut self) {
        if self.project.is_none() {
            return;
        }
        if self.page == Page::Home {
            self.page = Page::Editor;
            self.reveal_console();
        } else if self.focus_editor && self.page == Page::Editor {
            self.focus_console = !self.focus_console;
        } else {
            self.settings.show_console = !self.settings.show_console;
        }
        self.console_expanded = false;
    }

    pub(super) fn toggle_focus(&mut self) {
        if self.project.is_some() {
            self.focus_editor = self.page != Page::Editor || !self.focus_editor;
            self.focus_console = false;
            self.page = Page::Editor;
            self.commands.invalidate();
        }
    }

    pub(super) fn command_dialog(&mut self, ctx: &egui::Context) {
        let mut open = self.commands.open;
        if !open {
            return;
        }
        let mut action = None;
        let p = pal();
        theme::modal(ctx, "commands", "Quick open", 550.0, &mut open, |ui| {
            let key = |k| ctx.input_mut(|i| i.consume_key(egui::Modifiers::NONE, k));
            let down = key(egui::Key::ArrowDown);
            let up = key(egui::Key::ArrowUp);
            let enter = key(egui::Key::Enter);
            let search = theme::search_field(
                ui,
                &mut self.commands.query,
                "Search commands, views and files",
                ui.available_width() - 42.0,
            );
            if self.commands.focus || !search.has_focus() {
                search.request_focus();
            }
            // The modal owns focus. The list can also change when a background
            // job ends or a project scan updates the file indices.
            let reset = std::mem::take(&mut self.commands.focus) || search.changed();
            let state = self.command_state(ctx.screen_rect().width());
            let refresh = reset || self.commands.state != Some(state);
            if refresh {
                self.commands.replace_entries(self.entries(state), state, reset);
            }
            let entries = &self.commands.entries;
            let selected = &mut self.commands.selected;
            let count = entries.len();
            if count > 0 {
                if down {
                    *selected = (*selected + 1) % count;
                }
                if up {
                    *selected = (*selected + count - 1) % count;
                }
                if enter {
                    action = Some(entries[*selected].action);
                }
            }
            ui.add_space(4.0);
            let spacing = ui.spacing().item_spacing.y;
            ui.spacing_mut().item_spacing.y = 1.0;
            egui::ScrollArea::vertical()
                .id_salt("command_list")
                // Leave room for the navigation hints and result counter so
                // the modal doesn't scroll independently of its results.
                .max_height((ctx.screen_rect().height() - 240.0).clamp(66.0, 296.0))
                .auto_shrink([false, false])
                .show_rows(ui, 32.0, count.max(1), |ui, range| {
                    if count == 0 {
                        ui.label(theme::muted("No matches. Try a command or part of a file name."));
                        return;
                    }
                    if down || up || refresh {
                        theme::reveal_row(ui, range.start, *selected, 32.0);
                    }
                    for i in range {
                        let entry = &entries[i];
                        let (rect, r) = ui.allocate_exact_size(Vec2::new(ui.available_width(), 32.0), Sense::click());
                        theme::list_row(ui, &r, *selected == i);
                        r.widget_info(|| egui::WidgetInfo::selected(
                            egui::WidgetType::SelectableLabel, ui.is_enabled(), *selected == i, &*entry.title,
                        ));
                        let pos = rect.left_center();
                        ui.painter().text(
                            pos + Vec2::new(18.0, 0.0),
                            Align2::CENTER_CENTER,
                            entry.icon,
                            egui::FontId::proportional(16.0),
                            if i == *selected { p.accent } else { p.text_muted },
                        );
                        widgets::paint_elided(
                            ui,
                            pos + Vec2::new(38.0, 0.0),
                            &entry.title,
                            theme::medium(13.0),
                            p.text,
                            rect.width() - 157.0,
                        );
                        ui.painter().text(
                            rect.right_center() - Vec2::new(10.0, 0.0),
                            Align2::RIGHT_CENTER,
                            entry.hint,
                            egui::FontId::proportional(12.0),
                            p.text_muted,
                        );
                        if r.on_hover_cursor(egui::CursorIcon::PointingHand).clicked() {
                            action = Some(entry.action);
                        }
                    }
                });
            ui.spacing_mut().item_spacing.y = spacing;
            theme::hline(ui);
            ui.horizontal(|ui| {
                ui.label(theme::small("↑ ↓   Navigate       Enter   Open       Esc   Dismiss"));
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    let position = if count == 0 { 0 } else { *selected + 1 };
                    ui.label(theme::small(format!("{position} of {count}")));
                });
            });
        });
        self.commands.open = open && action.is_none();
        if !self.commands.open {
            self.commands.entries.clear();
        }
        if open {
            if let Some(action) = action {
                self.execute(action, ctx);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Run with --release -- --ignored --nocapture to measure typing in Quick open.
    #[test]
    #[ignore = "interactive performance benchmark"]
    fn quick_open_filter_cost() {
        let ctx = egui::Context::default();
        let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
        let files: Vec<_> = (0..5000)
            .map(|i| PathBuf::from(format!("demo/rtl_block_{i:05}.sv")))
            .collect();
        app.project = Some(Project {
            dir: "demo".into(),
            name: "demo".into(),
            explorer: explorer::FileList::new(&files),
            files,
        });
        app.commands.show();
        for (query, count) in [("", 5000), ("block", 5000), ("SV 049", 115), ("04999", 1)] {
            app.commands.query = query.into();
            let mut samples = Vec::new();
            for _ in 0..41 {
                let start = Instant::now();
                let entries = std::hint::black_box(app.entries(app.command_state(1440.0)));
                samples.push(start.elapsed());
                assert_eq!(entries.iter().filter(|e| matches!(e.action, Action::File(_))).count(), count);
            }
            samples.sort_unstable();
            println!("{query:?} ({count} files) median {:?}", samples[samples.len() / 2]);
        }
    }

    #[test]
    fn selected_file_survives_an_inserted_command_and_rescan() {
        let mut palette = Palette::default();
        let file = |i| Entry {
            title: "foo.v".into(),
            hint: "File",
            action: Action::File(i),
            icon: "",
        };
        let build = || Entry {
            title: "Build".into(),
            hint: "Ctrl+B",
            action: Action::Build,
            icon: "",
        };
        let building = CommandState { jobs: [false, false, true], ..Default::default() };
        palette.replace_entries(vec![file(8)], building, true);
        palette.invalidate();
        palette.replace_entries(vec![build(), file(10)], CommandState::default(), false);
        assert!(matches!(palette.entries[palette.selected].action, Action::File(10)));
        palette.replace_entries(vec![build(), file(10)], CommandState::default(), true);
        assert_eq!(palette.selected, 0);
    }

    #[test]
    fn command_search_matches_all_terms_in_any_order() {
        let ctx = egui::Context::default();
        let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
        let files = vec![PathBuf::from("CRC8.v"), PathBuf::from("Änderung.sv")];
        app.project = Some(Project {
            name: "demo".into(), dir: "demo".into(), explorer: explorer::FileList::new(&files), files,
        });
        let mut finds = |query: &str, title: &str| {
            app.commands.query = query.into();
            app.entries(app.command_state(1440.0)).iter().any(|e| &*e.title == title)
        };
        assert!(finds("  target  deV  ", "Change target device and package"));
        assert!(!finds("project lint", "New project"));
        assert!(finds("crc8.V", "CRC8.v"));
        assert!(finds("SV änder", "Änderung.sv"));
        assert!(finds("", "Open project folder"));
    }
}
