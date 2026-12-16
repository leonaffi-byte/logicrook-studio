// SPDX-License-Identifier: MPL-2.0
//! Bounded output and simulation logs. Filtering and copying operate on the
//! original messages, while the viewport only lays out visible display rows.
use crate::{
    theme::{self, icon},
    widgets::{self, LineKind},
};
use eframe::egui::{self, RichText, Sense};
use std::{cell::OnceCell, collections::VecDeque, ops::Range};

struct Message {
    text: String,
    kind: LineKind,
    source: OnceCell<Option<(String, usize)>>,
}

impl Message {
    fn source(&self) -> Option<&(String, usize)> {
        self.source
            .get_or_init(|| widgets::parse_error_loc(&self.text))
            .as_ref()
    }
}

pub(super) struct LogBuf {
    lines: VecDeque<Message>,
    cap: usize,
    offset: usize,
    filter: Option<LogFilter>,
    wrap: Option<WrapIndex>,
    scrolled_back: bool,
    jump_to_tail: bool,
}

#[derive(Default)]
struct LogFilter {
    text: String,
    issues_only: bool,
    focus: bool,
    needle: String,
    // Absolute message numbers survive eviction from the bounded log.
    hits: VecDeque<usize>,
}

impl LogFilter {
    fn matches(&self, line: &Message) -> bool {
        (!self.issues_only || matches!(line.kind, LineKind::Warning | LineKind::Error))
            && (self.needle.is_empty() || line.text.to_lowercase().contains(&self.needle))
    }
}

struct WrapIndex {
    columns: usize,
    rows: VecDeque<(usize, Range<usize>)>,
}

impl WrapIndex {
    // Store byte ranges, never a second copy of a message. Only reflow the
    // backlog when the viewport changes width or the filter changes.
    fn append(&mut self, id: usize, text: &str) {
        let mut start = 0;
        let mut used = 0;
        let mut word_break = None;
        for (i, ch) in text.char_indices() {
            let width = match ch {
                '\t' => 4,
                c if c.len_utf8() >= 3 => 2,
                _ => 1,
            };
            if ch == '\n' {
                self.rows.push_back((id, start..i));
                start = i + 1;
                used = 0;
                word_break = None;
                continue;
            }
            if used + width > self.columns && i > start {
                let (end, consumed) = word_break
                    .take()
                    .filter(|&(_, n)| n >= self.columns / 2 && used - n + width <= self.columns)
                    .unwrap_or((i, used));
                self.rows.push_back((id, start..end));
                start = end;
                used -= consumed;
            }
            used += width;
            if ch.is_whitespace() || matches!(ch, '/' | '\\') {
                word_break = Some((i + ch.len_utf8(), used));
            }
        }
        self.rows.push_back((id, start..text.len()));
    }
}

impl LogBuf {
    pub(super) fn new(cap: usize) -> Self {
        Self {
            lines: VecDeque::new(),
            cap,
            offset: 0,
            filter: None,
            wrap: None,
            scrolled_back: false,
            jump_to_tail: true,
        }
    }

    pub(super) fn push(&mut self, line: impl Into<String>) {
        let text = line.into();
        let line = Message {
            kind: LineKind::classify(&text),
            text,
            source: OnceCell::new(),
        };
        let id = self.offset + self.lines.len();
        if self.filter.as_ref().is_none_or(|f| f.matches(&line)) {
            if let Some(f) = &mut self.filter {
                f.hits.push_back(id);
            }
            if let Some(wrap) = &mut self.wrap {
                wrap.append(id, &line.text);
            }
        }
        self.lines.push_back(line);
        if self.lines.len() > self.cap {
            self.lines.pop_front();
            if let Some(f) = &mut self.filter {
                if f.hits.front() == Some(&self.offset) {
                    f.hits.pop_front();
                }
            }
            if let Some(wrap) = &mut self.wrap {
                while wrap.rows.front().is_some_and(|r| r.0 == self.offset) {
                    wrap.rows.pop_front();
                }
            }
            self.offset += 1;
        }
    }

    pub(super) fn clear(&mut self) {
        self.lines.clear();
        self.filter = None;
        self.wrap = None;
        self.offset = 0;
        self.scrolled_back = false;
        self.jump_to_tail = true;
    }

    fn refilter(&mut self) {
        self.wrap = None;
        if let Some(f) = &mut self.filter {
            f.needle = f.text.to_lowercase();
            f.hits = self
                .lines
                .iter()
                .enumerate()
                .filter(|(_, line)| f.matches(line))
                .map(|(i, _)| self.offset + i)
                .collect();
        }
    }

    fn visible(&self) -> usize {
        self.filter
            .as_ref()
            .map_or(self.lines.len(), |f| f.hits.len())
    }

    fn index(&self, i: usize) -> usize {
        self.filter.as_ref().map_or(i, |f| f.hits[i] - self.offset)
    }

    fn reflow(&mut self, columns: Option<usize>) -> usize {
        let Some(columns) = columns else {
            self.wrap = None;
            return self.visible();
        };
        if self.wrap.as_ref().map(|w| w.columns) != Some(columns) {
            let mut wrap = WrapIndex {
                columns,
                rows: VecDeque::with_capacity(self.visible()),
            };
            for i in 0..self.visible() {
                let index = self.index(i);
                wrap.append(index + self.offset, &self.lines[index].text);
            }
            self.wrap = Some(wrap);
        }
        self.wrap.as_ref().unwrap().rows.len()
    }

    fn display_row(&self, i: usize) -> (&Message, &str) {
        if let Some(wrap) = &self.wrap {
            let (id, range) = &wrap.rows[i];
            let line = &self.lines[*id - self.offset];
            (line, &line.text[range.clone()])
        } else {
            let line = &self.lines[self.index(i)];
            (line, &line.text)
        }
    }

    pub(super) fn text(&self) -> String {
        (0..self.visible())
            .map(|i| self.lines[self.index(i)].text.as_str())
            .collect::<Vec<_>>()
            .join("\n")
    }

    pub(super) fn is_empty(&self) -> bool {
        self.lines.is_empty()
    }

    pub(super) fn messages(&self) -> impl Iterator<Item = (&str, LineKind)> {
        self.lines.iter().map(|l| (l.text.as_str(), l.kind))
    }

    pub(super) fn tail_button(&mut self, ui: &mut egui::Ui) {
        if self.scrolled_back && theme::icon_button(ui, icon::ARROW_DOWN, "Jump to latest output and follow new messages").clicked() {
            self.jump_to_tail = true;
        }
    }

    pub(super) fn filter_button(&mut self, ui: &mut egui::Ui) {
        let mut on = self.filter.is_some();
        if theme::icon_toggle(ui, &mut on, icon::FUNNEL, "Filter log messages").changed() {
            self.filter = on.then(|| LogFilter {
                focus: true,
                ..Default::default()
            });
            self.refilter();
        }
    }

    fn filter_bar(&mut self, ui: &mut egui::Ui) {
        ui.horizontal(|ui| {
            let f = self.filter.as_mut().unwrap();
            let compact = ui.available_width() < 440.0;
            let width =
                (ui.available_width() - if compact { 215.0 } else { 294.0 }).clamp(68.0, 330.0);
            let r = ui.add(
                egui::TextEdit::singleline(&mut f.text)
                    .hint_text("Filter messages")
                    .desired_width(width),
            );
            if std::mem::take(&mut f.focus) {
                r.request_focus();
            }
            let issues = ui
                .checkbox(
                    &mut f.issues_only,
                    if compact {
                        "Issues"
                    } else {
                        "Warnings & errors"
                    },
                )
                .on_hover_text("Show only warnings and errors");
            if r.changed() || issues.changed() {
                self.refilter();
            }
            ui.label(theme::small(format!(
                "{} / {}",
                self.visible(),
                self.lines.len()
            )));
            if theme::icon_button(ui, icon::X, "Remove filter").clicked() {
                self.filter = None;
                self.refilter();
            }
        });
    }

    pub(super) fn show(
        &mut self,
        ui: &mut egui::Ui,
        id: &str,
        wrap: bool,
    ) -> Option<(String, usize)> {
        if self.filter.is_some() {
            self.filter_bar(ui);
            if self.visible() == 0 {
                ui.label(theme::muted("No matching messages."));
                return None;
            }
        }
        // Align virtual rows with the pixel-snapped labels, including at fractional zoom.
        let pixels = ui.ctx().pixels_per_point();
        ui.spacing_mut().item_spacing.y = (3.0 * pixels).round() / pixels;
        ui.visuals_mut().clip_rect_margin = 0.0;
        let font = egui::TextStyle::Monospace.resolve(ui.style());
        let row_h = (ui.text_style_height(&egui::TextStyle::Monospace) * pixels).ceil() / pixels;
        let columns = wrap.then(|| {
            // Match egui's per-glyph pixel rounding, including fractional UI scales.
            let advance = ui.fonts(|f| f.glyph_width(&font, '0'));
            let cell = (advance * pixels).round() / pixels;
            ((ui.available_width() - 12.0) / cell).floor().max(4.0) as usize
        });
        let count = self.reflow(columns);
        // Start and end on whole lines when following the tail. Center any
        // spare pixels so a partial first row never runs under the tab strip.
        let spacing = ui.spacing().item_spacing.y;
        let stride = row_h + spacing;
        let height = ui.available_height();
        let rows = ((height + spacing) / stride).floor().max(1.0);
        let visible_height = (rows * stride - spacing).min(height);
        if count > rows as usize {
            ui.add_space((height - visible_height) * 0.5);
        }
        let mut jump = None;
        let mut area = egui::ScrollArea::new([!wrap, true])
            .id_salt((id, wrap))
            .max_height(visible_height)
            .auto_shrink([false, false])
            .stick_to_bottom(true);
        if std::mem::take(&mut self.jump_to_tail) {
            area = area.vertical_scroll_offset((count as f32 * stride - spacing - visible_height).max(0.0));
        }
        let output = area.show_rows(ui, row_h, count, |ui, range| {
            for i in range {
                let (line, fragment) = self.display_row(i);
                let loc = line.source();
                let mut rt = RichText::new(fragment).monospace().color(line.kind.color());
                if loc.is_some() {
                    rt = rt.underline();
                }
                let sense = if loc.is_some() {
                    Sense::click()
                } else {
                    Sense::hover()
                };
                let r = ui.add(egui::Label::new(rt).sense(sense).extend());
                if r.hovered() && r.rect.width() > ui.clip_rect().width() {
                    r.clone().on_hover_text(&line.text);
                }
                if loc.is_some() && r.hovered() {
                    ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
                }
                if r.clicked() {
                    jump = loc.cloned();
                }
            }
        });
        self.scrolled_back = output.state.offset.y + output.inner_rect.height() + 1.0 < output.content_size.y;
        jump
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn filtered_log_tracks_live_output_and_eviction() {
        let mut log = LogBuf::new(3);
        log.push("Warning: A.v");
        log.push("normal a.v");
        log.push("Error: b.v");
        log.filter = Some(LogFilter {
            text: "a.v".into(),
            issues_only: true,
            ..Default::default()
        });
        log.refilter();
        assert_eq!(log.text(), "Warning: A.v");
        log.push("Error: a.v");
        assert_eq!(log.text(), "Error: a.v");
        log.filter = None;
        assert_eq!(log.visible(), 3);
        log.clear();
        assert!(log.is_empty());
    }

    #[test]
    fn wrapping_preserves_messages_and_click_targets_through_eviction() {
        let mut log = LogBuf::new(2);
        let text = "Error: block.sv:12: invalid 信号 αβγ";
        log.push(text);
        let count = log.reflow(Some(9));
        assert!(count > 1);
        let mut fragments = String::new();
        for i in 0..count {
            let (message, part) = log.display_row(i);
            assert_eq!(message.source(), Some(&("block.sv".into(), 12)));
            fragments.push_str(part);
        }
        assert_eq!(fragments, text);
        assert_eq!(log.text(), text);
        log.push("two");
        log.push("three");
        assert_eq!(log.reflow(Some(9)), 2);
        assert_eq!(log.display_row(0).1, "two");
        assert_eq!(log.display_row(1).1, "three");
        log.clear();
        assert_eq!(log.reflow(Some(9)), 0);
    }

    #[test]
    fn changing_width_and_filter_keeps_copy_and_counts_logical() {
        let mut log = LogBuf::new(3);
        log.push("abcdefghijkl");
        log.push("");
        log.push("WARNING: abcdef");
        assert_eq!(log.reflow(Some(6)), 6);
        assert_eq!(log.reflow(Some(30)), 3);
        log.filter = Some(LogFilter {
            text: "aBc".into(),
            issues_only: true,
            ..Default::default()
        });
        log.refilter();
        assert_eq!(log.reflow(Some(6)), 3);
        assert_eq!(log.visible(), 1);
        log.push("Normal abc");
        log.push("Error: ABC");
        assert_eq!(log.reflow(None), 2);
        assert_eq!(log.text(), "WARNING: abcdef\nError: ABC");
        log.filter = None;
        log.refilter();
        assert_eq!(log.reflow(Some(30)), 3);
    }

    #[test]
    fn long_paths_break_at_a_folder_boundary() {
        let mut log = LogBuf::new(2);
        log.push(r"X:\project\build_1234");
        log.push("/work/design/build_1234");
        assert_eq!(log.reflow(Some(15)), 4);
        assert_eq!(log.display_row(0).1, "X:\\project\\");
        assert_eq!(log.display_row(2).1, "/work/design/");
    }

    #[test]
    fn console_follows_new_rows_and_resumes_after_scrolling_back() {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        theme::apply(&ctx, theme::ThemeMode::Dark, 1.0);
        let mut log = LogBuf::new(100);
        for i in 0..50 {
            log.push(format!("Message {i}"));
        }
        let draw = |log: &mut LogBuf, events| {
            ctx.run(egui::RawInput {
                screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, egui::vec2(400.0, 97.0))),
                events,
                ..Default::default()
            }, |ctx| {
                egui::CentralPanel::default().frame(egui::Frame::none()).show(ctx, |ui| {
                    log.show(ui, "output", true);
                });
            })
        };
        let check = |frame: egui::FullOutput, last: &str| {
            let mut lines = Vec::new();
            for s in frame.shapes {
                if let egui::Shape::Text(t) = s.shape {
                    let rect = t.visual_bounding_rect();
                    if s.clip_rect.intersects(rect) {
                        assert!(s.clip_rect.expand(0.5).contains_rect(rect), "clipped output {:?}", t.galley.text());
                        lines.push(t.galley.text().to_owned());
                    }
                }
            }
            assert_eq!(lines.len(), 5);
            assert_eq!(lines.last().unwrap(), last);
        };
        draw(&mut log, vec![]);
        check(draw(&mut log, vec![]), "Message 49");
        draw(&mut log, vec![
            egui::Event::PointerMoved(egui::pos2(90.0, 40.0)),
            egui::Event::MouseWheel {
                unit: egui::MouseWheelUnit::Point,
                delta: egui::vec2(0.0, 190.0),
                modifiers: egui::Modifiers::NONE,
            },
        ]);
        for _ in 0..35 { draw(&mut log, vec![]); }
        assert!(log.scrolled_back);
        log.push("Latest");
        draw(&mut log, vec![]);
        assert!(log.scrolled_back);
        log.jump_to_tail = true;
        draw(&mut log, vec![]);
        check(draw(&mut log, vec![]), "Latest");
        assert!(!log.scrolled_back);
    }

    #[test]
    fn large_wrapped_log_only_parses_visible_messages() {
        let mut log = LogBuf::new(40_000);
        for i in 0..40_000 {
            log.push(format!(
                "Warning: test.v:{i}: {}",
                "long message ".repeat(10)
            ));
        }
        let ctx = egui::Context::default();
        for _ in 0..3 {
            let _ = ctx.run(
                egui::RawInput {
                    screen_rect: Some(egui::Rect::from_min_size(
                        egui::Pos2::ZERO,
                        egui::vec2(450.0, 190.0),
                    )),
                    ..Default::default()
                },
                |ctx| {
                    egui::CentralPanel::default().show(ctx, |ui| {
                        log.show(ui, "test", true);
                    });
                },
            );
        }
        let parsed = log
            .lines
            .iter()
            .filter(|l| l.source.get().is_some())
            .count();
        assert!((1..50).contains(&parsed), "parsed {parsed} messages");
    }
}
