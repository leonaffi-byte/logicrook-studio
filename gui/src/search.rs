// SPDX-License-Identifier: MPL-2.0
//! Project-wide search. Keep one snapshot while the dialog is open, including
//! unsaved tabs. File I/O, case folding and line matching run off the UI thread.
use super::*;
use std::sync::{atomic::AtomicUsize, OnceLock};

struct Source {
    tab: Option<u64>,
    path: PathBuf,
    name: String,
    text: String,
    starts: Vec<usize>,
    folded: OnceLock<String>,
}

impl Source {
    fn new(tab: Option<u64>, path: PathBuf, text: String) -> Self {
        let name = path.file_name().unwrap_or_default().to_string_lossy().into_owned();
        let mut starts = vec![0];
        starts.extend(text.match_indices('\n').map(|(index, _)| index + 1));
        Self {
            tab,
            path,
            name,
            text,
            starts,
            folded: OnceLock::new(),
        }
    }

    fn line(&self, line: usize) -> &str {
        let end = self.starts.get(line + 1).copied().unwrap_or(self.text.len());
        self.text[self.starts[line]..end].trim_end_matches(['\r', '\n'])
    }
}

#[derive(Default)]
struct Snapshot {
    files: Vec<Source>,
    skipped: usize,
}

#[derive(Clone, Copy)]
struct Hit {
    file: usize,
    line: usize,
    // Offset in the searched line. Unicode lowercasing may alter its length.
    offset: usize,
}

struct Query {
    revision: usize,
    needle: String,
    case: bool,
}

struct Results {
    query: Query,
    snapshot: Arc<Snapshot>,
    hits: Vec<Hit>,
    matched_files: usize,
}

fn scan(snapshot: &Arc<Snapshot>, query: Query, newest: &AtomicUsize) -> Option<Results> {
    let mut hits = Vec::new();
    let mut matched_files = 0;
    let stale = || newest.load(Ordering::Relaxed) != query.revision;
    for (file, source) in snapshot.files.iter().enumerate() {
        if stale() {
            return None;
        }
        let text = if query.case {
            &source.text
        } else {
            source.folded.get_or_init(|| {
                if source.text.is_ascii() {
                    source.text.to_ascii_lowercase()
                } else {
                    source.text.to_lowercase()
                }
            })
        };
        let before = hits.len();
        for (line, row) in text.lines().enumerate() {
            if line % 4096 == 0 && stale() {
                return None;
            }
            if let Some(offset) = row.find(&query.needle) {
                hits.push(Hit { file, line, offset });
            }
        }
        matched_files += usize::from(hits.len() != before);
    }
    Some(Results {
        query,
        snapshot: snapshot.clone(),
        hits,
        matched_files,
    })
}

/// Map a folded hit back to complete source characters, even when one
/// character expands to several lowercase code points.
fn span(text: &str, offset: usize, query: &Query) -> std::ops::Range<usize> {
    let end = offset + query.needle.len();
    if query.case || text.is_ascii() {
        return offset..end;
    }
    let mut start = 0;
    let mut folded = 0;
    for (byte, c) in text.char_indices() {
        if folded <= offset {
            start = byte;
        }
        folded += c.to_lowercase().map(char::len_utf8).sum::<usize>();
        if folded >= end {
            return start..byte + c.len_utf8();
        }
    }
    start..text.len()
}

struct Worker {
    send: mpsc::Sender<Query>,
    receive: Receiver<Results>,
    newest: Arc<AtomicUsize>,
}

impl Drop for Worker {
    fn drop(&mut self) {
        self.newest.store(usize::MAX, Ordering::Relaxed);
    }
}

impl Worker {
    fn start(ctx: &egui::Context, editor: &CodeEditor, paths: &[PathBuf]) -> std::io::Result<Self> {
        let tabs: Vec<_> = editor
            .tabs
            .iter()
            .map(|tab| {
                let path = tab.path.clone().unwrap_or_else(|| PathBuf::from(&tab.name));
                (tab.id, path, tab.content.clone(), tab.unreadable)
            })
            .collect();
        let paths = paths.to_vec();
        let (send, jobs) = mpsc::channel::<Query>();
        let (done, receive) = mpsc::channel();
        let newest = Arc::new(AtomicUsize::new(0));
        let current = newest.clone();
        let ctx = ctx.clone();
        std::thread::Builder::new()
            .name("project search".into())
            .spawn(move || {
                let mut snapshot = Snapshot::default();
                let mut seen = std::collections::HashSet::new();
                for (id, path, text, unreadable) in tabs {
                    seen.insert(path.clone());
                    if unreadable {
                        snapshot.skipped += 1;
                    } else {
                        snapshot.files.push(Source::new(Some(id), path, text));
                    }
                }
                for path in paths {
                    if current.load(Ordering::Relaxed) == usize::MAX {
                        return;
                    }
                    if !seen.insert(path.clone()) {
                        continue;
                    }
                    match fs::read_to_string(&path) {
                        Ok(text) => snapshot.files.push(Source::new(None, path, text)),
                        Err(_) => snapshot.skipped += 1,
                    }
                }
                let snapshot = Arc::new(snapshot);
                while let Ok(mut job) = jobs.recv() {
                    // Coalesce keys typed while the project was loading.
                    for next in jobs.try_iter() {
                        job = next;
                    }
                    if let Some(result) = scan(&snapshot, job, &current) {
                        if done.send(result).is_err() {
                            break;
                        }
                        ctx.request_repaint();
                    }
                }
            })?;
        Ok(Self { send, receive, newest })
    }
}

#[derive(Default)]
pub(super) struct ProjectSearch {
    pub open: bool,
    query: String,
    case: bool,
    worker: Option<Worker>,
    results: Option<Results>,
    selected: usize,
    refresh: bool,
    pending: bool,
    enter: bool,
    error: Option<String>,
}

impl ProjectSearch {
    pub(super) fn show(&mut self, seed: Option<String>) {
        if let Some(seed) = seed {
            self.query = seed;
        }
        self.open = true;
        self.refresh = true;
    }

    fn reset(&mut self) {
        self.worker = None;
        self.results = None;
        self.pending = false;
        self.enter = false;
        self.error = None;
        self.selected = 0;
    }

    fn request(&mut self, ctx: &egui::Context, editor: &CodeEditor, paths: &[PathBuf]) {
        self.results = None;
        self.error = None;
        self.selected = 0;
        self.enter = false;
        self.pending = false;
        let query = self.query.trim();
        if query.is_empty() {
            // Invalidate any outstanding request, but keep the snapshot.
            if let Some(w) = &self.worker {
                w.newest.fetch_add(1, Ordering::Relaxed);
            }
            return;
        }
        if self.worker.is_none() {
            match Worker::start(ctx, editor, paths) {
                Ok(w) => self.worker = Some(w),
                Err(err) => {
                    self.error = Some(format!("Could not start search. {err}"));
                    return;
                }
            }
        }
        let w = self.worker.as_ref().unwrap();
        let revision = w.newest.fetch_add(1, Ordering::Relaxed) + 1;
        let needle = if self.case {
            query.to_owned()
        } else {
            query.to_lowercase()
        };
        if w.send
            .send(Query {
                revision,
                needle,
                case: self.case,
            })
            .is_err()
        {
            self.error = Some("Search stopped. Refresh to retry.".into());
        } else {
            self.pending = true;
        }
    }

    fn poll(&mut self) -> bool {
        let Some(w) = &self.worker else { return false };
        while self.pending {
            match w.receive.try_recv() {
                Ok(result) if result.query.revision == w.newest.load(Ordering::Relaxed) => {
                    self.results = Some(result);
                    self.pending = false;
                    return true;
                }
                Ok(_) => continue,
                Err(TryRecvError::Empty) => break,
                Err(TryRecvError::Disconnected) => {
                    self.pending = false;
                    self.error = Some("Search stopped. Refresh to retry.".into());
                }
            }
        }
        false
    }
}

impl Results {
    fn open(&self, index: usize, editor: &mut CodeEditor) -> bool {
        let hit = self.hits[index];
        let source = &self.snapshot.files[hit.file];
        let row = source.line(hit.line);
        editor.select_search_hit(
            source.tab,
            &source.path,
            hit.line + 1,
            row,
            span(row, hit.offset, &self.query),
        )
    }

    fn row(&self, ui: &mut egui::Ui, index: usize, selected: bool, height: f32) -> bool {
        let hit = self.hits[index];
        let source = &self.snapshot.files[hit.file];
        let row = source.line(hit.line);
        let found = span(row, hit.offset, &self.query);
        let p = pal();
        let (rect, response) = ui.allocate_exact_size(Vec2::new(ui.available_width(), height), Sense::click());
        let response = response
            .on_hover_cursor(egui::CursorIcon::PointingHand)
            .on_hover_ui(|ui| {
                ui.label(format!("{} · line {}", source.path.display(), hit.line + 1));
                ui.monospace(row.trim().chars().take(500).collect::<String>());
            });
        theme::list_row(ui, &response, selected);
        let edge = rect.width() * 0.32;
        let pos = rect.left_center();
        widgets::paint_elided(
            ui,
            pos + Vec2::new(11.0, 0.0),
            &source.name,
            theme::medium(12.5),
            p.text,
            edge - 82.0,
        );
        ui.painter().text(
            pos + Vec2::new(edge - 10.0, 0.0),
            Align2::RIGHT_CENTER,
            (hit.line + 1).to_string(),
            egui::FontId::monospace(11.5),
            p.text_faint,
        );
        ui.painter().vline(
            pos.x + edge,
            rect.shrink(7.0).y_range(),
            theme::stroke(1.0, p.border_strong),
        );

        // Keep the first match in view even when it follows a long expression.
        let before = row[..found.start].trim_start();
        let offset = before.char_indices().rev().nth(17).map_or(0, |(i, _)| i);
        let mut job = egui::text::LayoutJob::default();
        let style = egui::TextFormat::simple(egui::FontId::monospace(12.0), p.text_muted);
        if offset > 0 {
            job.append("…", 0.0, style.clone());
        }
        job.append(&before[offset..], 0.0, style.clone());
        job.append(
            &row[found.clone()],
            0.0,
            egui::TextFormat {
                color: p.accent,
                underline: theme::stroke(1.0, p.accent),
                ..style.clone()
            },
        );
        let suffix = &row[found.end..];
        let end = suffix.char_indices().nth(100).map_or(suffix.len(), |(i, _)| i);
        job.append(&suffix[..end], 0.0, style);
        job.wrap = egui::text::TextWrapping {
            max_width: (rect.width() - edge - 24.0).max(10.0),
            max_rows: 1,
            break_anywhere: true,
            overflow_character: Some('…'),
        };
        let g = ui.fonts(|f| f.layout_job(job));
        ui.painter()
            .galley(pos + Vec2::new(edge + 12.0, -g.size().y * 0.5), g, p.text);
        response.clicked()
    }
}

impl StudioApp {
    pub(super) fn search_dialog(&mut self, ctx: &egui::Context) {
        if !self.search.open {
            return;
        }
        let mut open = true;
        let mut jump = None;
        let mut rescan = false;
        let search = &mut self.search;
        theme::modal(ctx, "search", "Find in project", 720.0, &mut open, |ui| {
            let key = |k| ctx.input_mut(|i| i.consume_key(egui::Modifiers::NONE, k));
            let up = key(egui::Key::ArrowUp);
            let down = key(egui::Key::ArrowDown);
            let enter = key(egui::Key::Enter);
            let reload = std::mem::take(&mut search.refresh);
            // Keep the search field stationary as results arrive. Leave
            // space below the last complete row for the keyboard hints.
            let rows = ((ctx.screen_rect().height() - 295.0) / 33.0).floor().clamp(3.0, 11.0);
            let list_height = rows * 33.0 - 1.0;
            ui.set_min_height(list_height + 116.0);
            let mut changed = false;
            ui.horizontal(|ui| {
                let r = theme::search_field(
                    ui,
                    &mut search.query,
                    "Search source files and open tabs",
                    ui.available_width() - 146.0,
                );
                if !r.has_focus() {
                    r.request_focus();
                }
                changed = r.changed();
                changed |= theme::icon_toggle(ui, &mut search.case, "Aa", "Match case").changed();
                rescan = theme::icon_button(ui, icon::ARROWS_CLOCKWISE, "Refresh project files").clicked();
            });
            if rescan {
                return;
            }
            if reload {
                search.reset();
            }
            if changed || reload {
                let paths = self
                    .project
                    .as_ref()
                    .map_or(&[][..], |project| project.files.as_slice());
                search.request(ctx, &self.editor, paths);
            }
            let ready = search.poll();
            if search.pending {
                search.enter |= enter;
                ui.label(theme::muted("Searching project…"));
                ctx.request_repaint_after(std::time::Duration::from_millis(100));
                return;
            }
            if let Some(err) = &search.error {
                ui.colored_label(pal().danger, err);
                return;
            }
            let Some(results) = &search.results else {
                ui.label(theme::muted("Type a name or phrase to find it across the project."));
                return;
            };
            let n = results.hits.len();
            let files = results.matched_files;
            ui.horizontal(|ui| {
                let summary = match n {
                    0 => "No matches. Try a shorter phrase or check the case setting.".to_string(),
                    1 => "1 matching line in 1 file".to_string(),
                    _ => format!(
                        "{n} matching lines in {files} file{}",
                        if files == 1 { "" } else { "s" }
                    ),
                };
                ui.label(theme::muted(summary));
                let skipped = results.snapshot.skipped;
                if skipped > 0 {
                    ui.colored_label(pal().warning, format!("{skipped} skipped"))
                        .on_hover_text("Some files could not be read as UTF-8.");
                }
            });
            if n == 0 {
                return;
            }
            if up {
                search.selected = (search.selected + n - 1) % n;
            }
            if down {
                search.selected = (search.selected + 1) % n;
            }
            if enter || std::mem::take(&mut search.enter) {
                jump = Some(search.selected);
            }
            let height = 32.0;
            let spacing = ui.spacing().item_spacing.y;
            ui.spacing_mut().item_spacing.y = 1.0;
            egui::ScrollArea::vertical()
                .id_salt("search_hits")
                .max_height(list_height)
                .auto_shrink([false, false])
                .show_rows(ui, height, n, |ui, range| {
                    if up || down || ready {
                        theme::reveal_row(ui, range.start, search.selected, height);
                    }
                    for i in range {
                        if results.row(ui, i, search.selected == i, height) {
                            jump = Some(i);
                        }
                    }
                });
            ui.spacing_mut().item_spacing.y = spacing;
            ui.add_space(7.0);
            theme::hline(ui);
            ui.add_space(5.0);
            ui.label(theme::small(
                "↑ ↓   Navigate       Enter   Open match       Esc   Dismiss",
            ));
        });
        if let Some(index) = jump.filter(|_| open) {
            if search.results.as_ref().is_some_and(|r| r.open(index, &mut self.editor)) {
                self.page = Page::Editor;
                open = false;
            } else {
                search.refresh = true;
                self.toasts.info("Source changed. Updating search results.");
            }
        }
        search.open = open;
        if !open {
            search.reset();
        } else if rescan {
            search.refresh = true;
            self.rescan_files();
            ctx.request_repaint();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn wait_for_results(search: &mut ProjectSearch) {
        let start = Instant::now();
        while search.pending {
            assert!(start.elapsed().as_secs() < 5, "search did not finish");
            search.poll();
            std::thread::yield_now();
        }
        assert!(search.error.is_none(), "{:?}", search.error);
    }

    #[test]
    fn search_prefers_unsaved_content_and_discards_obsolete_results() {
        let ctx = egui::Context::default();
        let mut editor = CodeEditor::default();
        editor.close_all();
        let dir = Path::new(env!("CARGO_MANIFEST_DIR")).join("../designs/acc8_hx1k");
        let src = dir.join("acc8.v");
        editor.open_file(&src);
        editor.tabs[0].content = "wire n;\n// 𝛼 Ünicode TEST_hit\n".to_string();
        editor.tabs[0].dirty = true;
        let paths = [src, dir.join("design.cfg"), dir.join("missing_26.v")];
        let mut search = ProjectSearch::default();
        for text in ["acc", "NCH", "TEST", "", "ünicode"] {
            search.query = text.into();
            search.request(&ctx, &editor, &paths);
        }
        wait_for_results(&mut search);
        let r = search.results.as_ref().unwrap();
        assert_eq!(r.snapshot.files.len(), 2);
        assert_eq!(r.snapshot.skipped, 1);
        assert_eq!(r.hits.len(), 1);
        assert!(r.open(0, &mut editor));
        assert_eq!(editor.cursor_line, 2);
        assert_eq!(editor.word_under_cursor().as_deref(), Some("nicode"));
        assert_eq!(editor.cursor_col, 13);
        editor.tabs[0].content = "x\nwrong line".into();
        assert!(!r.open(0, &mut editor));
        search.case = true;
        search.request(&ctx, &editor, &paths);
        wait_for_results(&mut search);
        assert!(search.results.as_ref().unwrap().hits.is_empty());
        search.query = "NCH".into();
        search.request(&ctx, &editor, &paths);
        wait_for_results(&mut search);
        assert!(search.results.as_ref().unwrap().hits.is_empty());
        search.reset();
        assert!(search.worker.is_none() && search.results.is_none());
    }

    #[test]
    fn original_spelling_and_columns_survive_unicode_lowercase_expansion() {
        let row = "İstanbul · BÜS";
        let q = Query {
            revision: 1,
            needle: "büs".into(),
            case: false,
        };
        let range = span(row, row.to_lowercase().find(&q.needle).unwrap(), &q);
        assert_eq!(&row[range], "BÜS");
        let q = Query {
            revision: 1,
            needle: "i".into(),
            case: false,
        };
        assert_eq!(&row[span(row, 0, &q)], "İ");
    }

    #[test]
    fn project_dialog_navigates_past_the_first_500_lines() {
        let ctx = egui::Context::default();
        let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
        let text: String = (0..5000).map(|i| format!("assign lane_{i:04} = payload;\n")).collect();
        app.editor.close_all();
        app.editor.new_tab("same.v", "first buffer", editor::Lang::Verilog);
        app.editor.new_tab("same.v", &text, editor::Lang::Verilog);
        app.editor.new_tab("third.v", "another buffer", editor::Lang::Verilog);
        app.search.show(Some("lane_".into()));
        let draw = |app: &mut StudioApp, events| {
            let input = egui::RawInput {
                screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(1100.0, 700.0))),
                events,
                ..Default::default()
            };
            ctx.run(input, |ctx| app.search_dialog(ctx))
        };
        let key = |key| egui::Event::Key {
            key,
            physical_key: None,
            pressed: true,
            repeat: false,
            modifiers: egui::Modifiers::NONE,
        };
        draw(&mut app, vec![]);
        wait_for_results(&mut app.search);
        assert_eq!(app.search.results.as_ref().unwrap().hits.len(), 5000);
        draw(&mut app, vec![]);
        draw(&mut app, vec![key(egui::Key::ArrowUp)]);
        assert_eq!(app.search.selected, 4999);
        for _ in 0..25 {
            draw(&mut app, vec![]);
        }
        let out = draw(&mut app, vec![]);
        let rows: Vec<_> = out
            .shapes
            .iter()
            .filter_map(|s| match &s.shape {
                egui::Shape::Text(t) if t.galley.text().contains("lane_") => Some(t.galley.text()),
                _ => None,
            })
            .collect();
        assert!(
            rows.len() < 20 && rows.iter().any(|s| s.contains("lane_4999")),
            "{rows:?}"
        );
        draw(&mut app, vec![key(egui::Key::Enter)]);
        assert_eq!(app.editor.active, 1);
        assert_eq!((app.editor.cursor_line, app.editor.cursor_col), (5000, 13));
        assert!(!app.search.open && app.search.worker.is_none());
    }
}
