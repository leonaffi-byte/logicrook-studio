// SPDX-License-Identifier: MPL-2.0
//! Project files are grouped once per scan. Only visible rows create widgets.
use super::*;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Row {
    Header(&'static str, usize),
    File { index: usize, testbench: bool },
}

#[derive(Default)]
pub(super) struct FileList {
    rows: Vec<Row>,
    // Indexed in project order, independent of the grouped display order.
    pub names: Vec<FileName>,
    last_active: Option<PathBuf>,
}

pub(super) struct FileName {
    pub title: Arc<str>,
    pub search_key: Arc<str>,
    pub icon: &'static str,
}

impl FileList {
    pub fn new(files: &[PathBuf]) -> Self {
        let mut groups: [Vec<Row>; 4] = Default::default();
        let mut names = Vec::with_capacity(files.len());
        for (index, path) in files.iter().enumerate() {
            let title: Arc<str> = path.file_name().unwrap_or_default().to_string_lossy().as_ref().into();
            let name = title.to_lowercase();
            let testbench = engine::is_tb_name(&name);
            let group = if is_hdl(&name) {
                usize::from(testbench)
            } else if [".pcf", ".lpf", ".pdc", ".sdc", ".xdc", ".cst", ".qsf", ".ccf"]
                .iter()
                .any(|ext| name.ends_with(ext))
            {
                2
            } else {
                3
            };
            groups[group].push(Row::File {
                index,
                testbench: group == 1,
            });
            let icon = widgets::file_icon_lowercase(&name, group == 1).0;
            let search_key = if name == &*title { title.clone() } else { name.into() };
            names.push(FileName { icon, title, search_key });
        }
        let mut rows = Vec::with_capacity(files.len() + groups.len());
        for (title, items) in ["SOURCES", "TESTBENCHES", "CONSTRAINTS", "OTHER"]
            .into_iter()
            .zip(groups)
        {
            if !items.is_empty() {
                rows.push(Row::Header(title, items.len()));
                rows.extend(items);
            }
        }
        Self {
            rows,
            names,
            last_active: None,
        }
    }

    pub fn show(
        &mut self,
        ui: &mut egui::Ui,
        files: &[PathBuf],
        editor: &mut CodeEditor,
        sim_tb: &mut Option<PathBuf>,
        settings_collapsed: bool,
    ) {
        const HEIGHT: f32 = 28.0;
        let p = pal();
        let active = editor.tabs.get(editor.active).and_then(|tab| tab.path.as_ref());
        // Reveal a newly opened file once, without undoing manual scrolling.
        let reveal = if self.last_active.as_ref() != active {
            self.last_active = active.cloned();
            active.and_then(|path| {
                self.rows
                    .iter()
                    .position(|row| matches!(row, Row::File { index, .. } if &files[*index] == path))
            })
        } else {
            None
        };
        let mut open = None;
        // Keep the settings toggle accessible below the virtualized file list.
        let reserve = if settings_collapsed { 48.0 } else { 280.0 };
        egui::ScrollArea::vertical()
            .id_salt("explorer_files")
            .max_height((ui.available_height() - reserve).max(120.0))
            .show_rows(ui, HEIGHT, self.rows.len(), |ui, range| {
                if let Some(row) = reveal {
                    theme::reveal_row(ui, range.start, row, HEIGHT);
                }
                for row in &self.rows[range] {
                    let (rect, resp) = ui.allocate_exact_size(
                        Vec2::new(ui.available_width(), HEIGHT),
                        if matches!(row, Row::Header(..)) {
                            Sense::hover()
                        } else {
                            Sense::click()
                        },
                    );
                    let (index, testbench) = match *row {
                        Row::Header(title, count) => {
                            ui.painter().text(
                                rect.left_center(),
                                Align2::LEFT_CENTER,
                                title,
                                theme::semibold(10.5),
                                p.text_faint,
                            );
                            ui.painter().text(
                                rect.right_center() - Vec2::new(6.0, 0.0),
                                Align2::RIGHT_CENTER,
                                count,
                                theme::medium(11.0),
                                p.text_muted,
                            );
                            continue;
                        }
                        Row::File { index, testbench } => (index, testbench),
                    };
                    let path = &files[index];
                    let file = &self.names[index];
                    let is_active = active == Some(path);
                    let is_dirty = editor.tabs.iter().any(|t| t.dirty && t.path.as_ref() == Some(path));
                    let (ic, col) = widgets::file_icon_lowercase(&file.search_key, testbench);
                    let resp = resp
                        .on_hover_ui(|ui| {
                            ui.label(path.display().to_string());
                        })
                        .on_hover_cursor(egui::CursorIcon::PointingHand);
                    theme::list_row(ui, &resp, is_active);
                    ui.painter().text(
                        rect.left_center() + Vec2::new(10.0, 0.0),
                        Align2::LEFT_CENTER,
                        ic,
                        egui::FontId::proportional(14.0),
                        col,
                    );
                    let font = if is_active {
                        theme::medium(13.0)
                    } else {
                        egui::FontId::proportional(13.0)
                    };
                    let color = if is_active { p.text } else { p.text_muted };
                    let width = rect.width() - if is_dirty { 50.0 } else { 36.0 };
                    widgets::paint_elided(
                        ui,
                        rect.left_center() + Vec2::new(30.0, 0.0),
                        &file.title,
                        font,
                        color,
                        width,
                    );
                    if is_dirty {
                        ui.painter()
                            .circle_filled(rect.right_center() - Vec2::new(10.0, 0.0), 3.5, p.text_muted);
                    }
                    if resp.clicked() {
                        open = Some(path);
                    }
                    resp.context_menu(|ui| {
                        if ui.button("Open").clicked() {
                            open = Some(path);
                            ui.close_menu();
                        }
                        if testbench && ui.button("Use as simulation testbench").clicked() {
                            *sim_tb = Some(path.clone());
                            ui.close_menu();
                        }
                        if ui.button("Show in file manager").clicked() {
                            if let Some(dir) = path.parent() {
                                workspace::open_folder_in_os(dir);
                            }
                            ui.close_menu();
                        }
                    });
                }
            });
        if let Some(path) = open {
            editor.open_file(path);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn scan_groups_all_files_once_and_retains_original_indices() {
        let files = ["crc_tb.SV", "design.cfg", "pins.LPF", "top.v", "types.svh"].map(PathBuf::from);
        let list = FileList::new(&files);
        assert_eq!(
            list.rows,
            [
                Row::Header("SOURCES", 2),
                Row::File {
                    index: 3,
                    testbench: false
                },
                Row::File {
                    index: 4,
                    testbench: false
                },
                Row::Header("TESTBENCHES", 1),
                Row::File {
                    index: 0,
                    testbench: true
                },
                Row::Header("CONSTRAINTS", 1),
                Row::File {
                    index: 2,
                    testbench: false
                },
                Row::Header("OTHER", 1),
                Row::File {
                    index: 1,
                    testbench: false
                },
            ]
        );
        assert!(FileList::new(&[]).rows.is_empty());
    }

    #[test]
    fn constraints_group_includes_cst_qsf_and_ccf() {
        let files = ["board.CST", "cyclone.qsf", "evb.CCF", "top.v"].map(PathBuf::from);
        let list = FileList::new(&files);
        assert_eq!(
            list.rows,
            [
                Row::Header("SOURCES", 1),
                Row::File { index: 3, testbench: false },
                Row::Header("CONSTRAINTS", 3),
                Row::File { index: 0, testbench: false },
                Row::File { index: 1, testbench: false },
                Row::File { index: 2, testbench: false },
            ]
        );
        for i in 0..3 {
            assert_eq!(list.names[i].icon, icon::PUSH_PIN);
        }
    }

    #[test]
    fn large_file_list_draws_a_window_and_follows_active_tab_changes() {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let files: Vec<_> = (0..5000).map(|i| PathBuf::from(format!("unit{i:04}.v"))).collect();
        let mut list = FileList::new(&files);
        let mut editor = CodeEditor::default();
        editor.tabs[0].path = Some(files[0].clone());
        editor.new_tab("unit4999.v", "", editor::Lang::Verilog);
        editor.tabs[1].path = Some(files[4999].clone());
        let mut frame = 0;
        let mut draw = |index: usize| {
            editor.active = index;
            frame += 1;
            let input = egui::RawInput {
                time: Some(frame as f64 / 30.0),
                screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(260.0, 630.0))),
                ..Default::default()
            };
            let output = ctx.run(input, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| list.show(ui, &files, &mut editor, &mut None, false));
            });
            output
                .shapes
                .into_iter()
                .filter_map(|shape| {
                    if let egui::Shape::Text(text) = shape.shape {
                        let name = text.galley.text();
                        if name.starts_with("unit") && shape.clip_rect.contains(text.pos) {
                            return Some(name.to_owned());
                        }
                    }
                    None
                })
                .collect::<Vec<_>>()
        };
        for (tab, expected) in [(0, "unit0000.v"), (1, "unit4999.v"), (0, "unit0000.v")] {
            // Allow the scroll animation to finish.
            for _ in 0..20 {
                draw(tab);
            }
            let visible = draw(tab);
            assert!(visible.len() < 20);
            assert!(
                visible.iter().any(|name| name == expected),
                "Expected {expected} in {visible:?}"
            );
        }
    }
}
