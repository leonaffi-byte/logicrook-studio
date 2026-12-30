// SPDX-License-Identifier: MPL-2.0
//! Composite widgets used by the application shell: the build-flow step list, the seed chart,
//! utilization bars and log-line helpers.

use crate::core::{BuildProgress, BuildReport, SeedRow, UtilItem};
use crate::theme::{self, icon, pal, Status};
use eframe::egui;
use egui::{Align2, Event, FontId, InputState, Key, Modifiers, Pos2, Rect, RichText, Rounding, Sense, Ui, Vec2};

// -------------------------------------------------------------------------------------------
// Input
// -------------------------------------------------------------------------------------------

/// Whether `key` was pressed in this frame while `held` was true for the modifiers. A slow frame can hold a whole
/// key stroke. `InputState::modifiers` is the state at its end, when Ctrl is already up, so ask the key event.
pub fn pressed_with(i: &InputState, key: Key, held: impl Fn(Modifiers) -> bool) -> bool {
    i.events.iter().any(|e| {
        matches!(e, Event::Key { key: k, pressed: true, modifiers, .. } if *k == key && held(*modifiers))
    })
}

/// Separates a mouse press from the movement before it. egui adds up the movement of a frame, so a press at the end
/// of a slow frame would drag the pane behind the button by the way the mouse came.
#[derive(Default)]
pub struct PressQueue(Vec<Event>);

impl PressQueue {
    /// Call with the events of every frame. True if some of them wait for the next frame.
    pub fn feed(&mut self, events: &mut Vec<Event>) -> bool {
        if !self.0.is_empty() {
            let new = std::mem::replace(events, std::mem::take(&mut self.0));
            events.extend(new);
        }
        let mut moved = false;
        let press = events.iter().position(|e| {
            moved |= matches!(e, Event::PointerMoved(_));
            moved && matches!(e, Event::PointerButton { pressed: true, .. })
        });
        if let Some(at) = press {
            self.0 = events.split_off(at);
        }
        !self.0.is_empty()
    }
}

// -------------------------------------------------------------------------------------------
// Build flow
// -------------------------------------------------------------------------------------------

/// The implementation steps, in order, as reported by the engine's Stage events.
pub const FLOW_STEPS: [(&str, &str); 6] = [
    ("synth", "Synthesis"),
    ("pnr", "Place & route"),
    ("pack", "Bitstream"),
    ("timing", "Timing analysis"),
    ("check", "Post-route simulation"),
    ("formal", "Formal equivalence"),
];

pub struct StepView<'a> {
    pub key: &'static str,
    pub label: &'static str,
    pub status: Status,
    pub detail: String,
    pub action: StepAction,
    pub result: Option<&'a str>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum StepAction {
    Output,
    Timing,
    Chip,
    Program,
    Verification,
}

impl StepAction {
    fn hint(self) -> &'static str {
        match self {
            Self::Output => "Show build output",
            Self::Timing => "Open timing analysis",
            Self::Chip => "Inspect placement in chip view",
            Self::Program => "Review the bitstream and programming options",
            Self::Verification => "View verification details in the build report",
        }
    }
}

fn stage_index(stage: &str) -> Option<usize> {
    FLOW_STEPS.iter().position(|(k, _)| *k == stage)
}

/// Derive each step's status from the live stage and/or the finished report.
pub fn flow_steps<'a>(
    building: bool,
    active_stage: &str,
    failed_stage: Option<&str>,
    rep: Option<&'a BuildReport>,
) -> Vec<StepView<'a>> {
    let active = stage_index(active_stage);
    let failed = failed_stage.and_then(stage_index);
    FLOW_STEPS
        .iter()
        .enumerate()
        .map(|(i, (key, label))| {
            let (status, detail) = if building {
                match active {
                    Some(a) if i < a && matches!(*key, "timing" | "check") =>
                        (Status::Info, "Awaiting result".into()),
                    Some(a) if i < a => (Status::Pass, String::new()),
                    Some(a) if i == a => (Status::Running, "Running…".to_string()),
                    _ => (Status::Pending, String::new()),
                }
            } else if let Some(f) = failed {
                if i < f {
                    (Status::Pass, String::new())
                } else if i == f {
                    (Status::Fail, "Failed — see the output log".into())
                } else {
                    (Status::Pending, String::new())
                }
            } else if let Some(r) = rep {
                step_from_report(key, r)
            } else {
                (Status::Pending, String::new())
            };
            let finished = rep.filter(|_| !building && failed.is_none());
            let action = match (*key, finished) {
                ("timing", Some(_)) => StepAction::Timing,
                ("pnr", Some(r)) if r.build_ok => StepAction::Chip,
                ("pack", Some(r)) if r.build_ok => StepAction::Program,
                ("check" | "formal", Some(_)) => StepAction::Verification,
                _ => StepAction::Output,
            };
            let result = match (*key, finished) {
                ("check", Some(r)) => Some(r.check_line.as_str()),
                ("formal", Some(r)) => Some(r.formal_line.as_str()),
                _ => None,
            };
            StepView { key, label, status, detail, action, result }
        })
        .collect()
}

/// Keep intermediate results separate from the final report. Advancing
/// the foreground stage does not imply a clock or simulation passed.
#[derive(Default)]
pub struct LiveBuild {
    skip_check: bool,
    skip_formal: bool,
    seeds: Option<(usize, usize)>,
    preparing_gate: bool,
    proving: bool,
    proof_ready: bool,
    timing: Option<(Status, String)>,
    simulation: Option<(Status, String)>,
}

impl LiveBuild {
    pub fn new(check: bool, formal: bool) -> Self {
        Self { skip_check: !check, skip_formal: !check || !formal, ..Self::default() }
    }

    pub fn update(&mut self, update: BuildProgress) {
        match update {
            BuildProgress::Seeds { finished, total } => self.seeds = Some((finished, total)),
            BuildProgress::Checking { simulation, formal } => {
                self.preparing_gate = simulation;
                self.proving = formal;
            }
            BuildProgress::ProofReady => self.proof_ready = true,
            BuildProgress::Timing { state, mhz, target } => self.timing = Some(timing_step(&state, mhz, target)),
            BuildProgress::Simulation { state, line } => self.simulation = Some(simulation_step(&state, &line)),
        }
    }

    pub fn apply(&self, steps: &mut [StepView<'_>], active: &str) {
        for step in steps {
            let display = match step.key {
                "pnr" if active == "pnr" => self.seeds.map(|(finished, total)| {
                    let noun = if total == 1 { "seed" } else { "seeds" };
                    (Status::Running, format!("{finished} of {total} {noun} finished"))
                }),
                "timing" => self.timing.clone(),
                "check" if self.skip_check => Some((Status::Skipped, "Disabled in Implementation".into())),
                "check" if self.preparing_gate && matches!(active, "pack" | "timing") =>
                    Some((Status::Running, "Preparing gate model…".into())),
                "check" => self.simulation.clone(),
                "formal" if self.skip_formal => Some((Status::Skipped, "Disabled in Implementation".into())),
                "formal" if self.proving && active != "formal" => Some(if self.proof_ready {
                    (Status::Pending, "Waiting for simulation".into())
                } else {
                    (Status::Running, "Checking register transitions…".into())
                }),
                _ => None,
            };
            if let Some((status, detail)) = display {
                step.status = status;
                step.detail = detail;
            }
        }
    }
}

fn timing_step(state: &str, mhz: f64, target: f64) -> (Status, String) {
    match state {
        "met" => (Status::Pass, format!("{mhz:.2} MHz ≥ {target:.2} MHz")),
        "hold violation" => (Status::Fail, "Hold time violation".into()),
        "missed" => (Status::Fail, format!("{mhz:.2} MHz < {target:.2} MHz")),
        "no clock" => (Status::Info, "No clocked path".into()),
        _ => (Status::Skipped, "Not run".into()),
    }
}

// Older reports may lack coverage figures. Never infer them from a pass alone.
fn simulation_coverage(line: &str) -> Option<String> {
    fn unknown(text: &str) -> Option<u8> {
        let (prefix, _) = text.split_once("% of output samples unknown in RTL")?;
        let number = prefix.rsplit(|c: char| !c.is_ascii_digit()).next()?;
        number.parse::<u8>().ok().filter(|p| *p <= 100)
    }
    let mut runs = line.splitn(2, ". With configuration held at zero, ");
    let first = unknown(runs.next()?)?;
    if let Some(extra) = runs.next() {
        let second = unknown(extra).or_else(|| extra.contains(", 0 mismatches").then_some(0))?;
        Some(format!("Unknown samples · {first}% then {second}%"))
    } else {
        Some(format!("{first}% unknown · known outputs match"))
    }
}

fn simulation_step(state: &str, line: &str) -> (Status, String) {
    match state {
        "pass" if line.contains("unknown in RTL") => (
            Status::Pass,
            simulation_coverage(line).unwrap_or_else(|| "Known outputs match RTL".into()),
        ),
        "not run" if line.contains("no output bit was ever known") =>
            (Status::Warn, "No known outputs to compare".into()),
        "pass" if line.contains("floating in both") =>
            (Status::Pass, "Levels and floating outputs match RTL".into()),
        "pass" => (Status::Pass, "Routed netlist matches RTL".into()),
        "fail" => (Status::Fail, short_detail(line)),
        _ => (Status::Warn, "Not run".into()),
    }
}

fn step_from_report(key: &str, r: &BuildReport) -> (Status, String) {
    match key {
        "synth" if r.reused => (Status::Pass, "Verified build restored".into()),
        "synth" if r.synthesis_reused => (Status::Pass, "Reused synthesized netlist".into()),
        "synth" => (Status::Pass, String::new()),
        "pnr" => {
            let ok = r.routed_seeds();
            if r.seeds.is_empty() {
                (Status::Pass, String::new())
            } else {
                (if ok == 0 { Status::Fail } else { Status::Pass }, r.routing_summary())
            }
        }
        "pack" => {
            if r.build_ok {
                let size = r
                    .artifacts
                    .iter()
                    .find(|a| a.name.ends_with(".bin") || a.name.ends_with(".bit") || a.name.ends_with(".jed"))
                    .map(|a| theme::human_bytes(a.size))
                    .unwrap_or_default();
                (Status::Pass, size)
            } else {
                (Status::Fail, "No bitstream".into())
            }
        }
        "timing" => timing_step(&r.timing_state, r.fmax, r.target_mhz),
        "check" => simulation_step(&r.check_state, &r.check_line),
        _ => match r.formal_state.as_str() {
            "pass" => (Status::Pass, "Proven equivalent".into()),
            "fail" => (Status::Fail, short_detail(&r.formal_line)),
            "unproven" => (Status::Warn, "Inconclusive".into()),
            _ => (Status::Warn, "Not run".into()),
        },
    }
}

/// Replace characters the UI font lacks with plain text.
pub fn plain(s: &str) -> String {
    s.replace('\u{2261}', "=").replace('\u{2260}', "!=")
}

pub fn short_detail(line: &str) -> String {
    let t = line.trim();
    let t = t
        .strip_prefix("Simulation:")
        .or_else(|| t.strip_prefix("Formal:"))
        .unwrap_or(t)
        .trim();
    plain(t)
}

/// Paint one line of text, cut with an ellipsis at `max_w`.
pub fn paint_elided(ui: &Ui, pos: Pos2, text: &str, font: FontId, color: egui::Color32, max_w: f32) {
    let mut job = egui::text::LayoutJob::simple_singleline(text.to_string(), font, color);
    job.wrap = egui::text::TextWrapping { max_width: max_w.max(10.0), max_rows: 1, break_anywhere: true, overflow_character: Some('\u{2026}') };
    let g = ui.fonts(|f| f.layout_job(job));
    ui.painter().galley(Pos2::new(pos.x, pos.y - g.size().y / 2.0), g, color);
}

/// Vertical list of flow steps with status icons and a preview of the click action.
pub fn draw_flow_steps(ui: &mut Ui, steps: &[StepView<'_>]) -> Option<StepAction> {
    let p = pal();
    let mut clicked = None;
    for (i, s) in steps.iter().enumerate() {
        let row_h = if s.detail.is_empty() { 30.0 } else { 42.0 };
        let (rect, resp) = ui.allocate_exact_size(Vec2::new(ui.available_width(), row_h), Sense::click());
        if resp.hovered() {
            let hover = if p.dark { p.chrome } else { p.surface_alt };
            ui.painter().rect_filled(rect, Rounding::same(6.0), hover);
            ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
        }
        if resp.has_focus() { theme::interaction_outline(ui, &resp); }
        let cx = rect.left() + 16.0;
        let cy = rect.top() + 15.0;
        let action_color = if resp.hovered() || resp.has_focus() { p.accent } else { p.text_faint };
        ui.painter().text(
            Pos2::new(rect.right() - 12.0, cy), Align2::CENTER_CENTER,
            icon::CARET_RIGHT, FontId::proportional(14.0), action_color,
        );
        resp.widget_info(|| egui::WidgetInfo::labeled(
            egui::WidgetType::Button, ui.is_enabled(), format!("{} — {}", s.label, s.action.hint()),
        ));
        // connector line to the next step
        if i + 1 < steps.len() {
            ui.painter().line_segment(
                [Pos2::new(cx, cy + 9.0), Pos2::new(cx, rect.bottom() + 6.0)],
                theme::stroke(1.0, p.border_strong),
            );
        }
        let col = s.status.color();
        let ic = if s.status == Status::Running {
            // rotate a spinner glyph substitute: animated arc
            let t = ui.input(|i| i.time) as f32;
            let r = 6.5;
            let pts: Vec<Pos2> = (0..=16)
                .map(|k| {
                    let a = t * 6.0 + k as f32 * 0.28;
                    Pos2::new(cx + r * a.cos(), cy + r * a.sin())
                })
                .collect();
            ui.painter().add(egui::Shape::line(pts, theme::stroke(2.0, col)));
            ui.ctx().request_repaint();
            None
        } else {
            Some(s.status.icon())
        };
        if let Some(ic) = ic {
            ui.painter().circle_filled(Pos2::new(cx, cy), 9.0, p.surface);
            ui.painter().text(Pos2::new(cx, cy), Align2::CENTER_CENTER, ic, FontId::proportional(16.0), col);
        }
        let text_col = match s.status {
            Status::Pending | Status::Skipped => p.text_muted,
            _ => p.text,
        };
        ui.painter().text(
            Pos2::new(rect.left() + 34.0, cy),
            Align2::LEFT_CENTER,
            s.label,
            theme::medium(13.0),
            text_col,
        );
        if !s.detail.is_empty() {
            let dc = match s.status {
                Status::Fail => p.danger,
                Status::Warn => p.warning,
                _ => p.text_faint,
            };
            paint_elided(ui, Pos2::new(rect.left() + 34.0, cy + 16.0), &s.detail, FontId::proportional(11.5), dc, rect.width() - 56.0);
        }
        if resp.clicked() {
            clicked = Some(s.action);
        }
        resp.on_hover_ui(|ui| {
            if let Some(result) = s.result.filter(|line| !line.trim().is_empty()) {
                ui.set_max_width(340.0);
                ui.add(egui::Label::new(short_detail(result)).wrap());
                ui.separator();
            } else if !s.detail.is_empty() {
                ui.label(&s.detail);
            }
            ui.label(theme::muted(s.action.hint()));
        });
    }
    clicked
}

// -------------------------------------------------------------------------------------------
// Charts
// -------------------------------------------------------------------------------------------

fn seed_frequency(seed: &SeedRow) -> Option<f64> {
    seed.mhz.filter(|v| seed.rc == "0" && v.is_finite() && *v > 0.0)
}

fn seed_result(s: &SeedRow) -> String {
    match seed_frequency(s) {
        Some(v) => format!("{v:.2} MHz"),
        None if s.rc == "0" => "No clock estimate".into(),
        None if s.rc == "timeout" => "Timed out".into(),
        None => "Did not route".into(),
    }
}

pub fn seed_details(ui: &mut Ui, report: &BuildReport) {
    if report.seeds.is_empty() {
        return;
    }
    let measured = report.seeds.iter().filter_map(seed_frequency);
    let total = measured.clone().count();
    let met = measured.filter(|v| *v >= report.target_mhz).count();
    let title = if total > 0 && report.target_mhz > 0.0 {
        format!("Compare seeds · {met} of {total} timed routes met target")
    } else {
        format!("Compare seeds · {} routed", report.routed_seeds())
    };
    egui::CollapsingHeader::new(theme::strong(title)).id_salt("seed_details").show(ui, |ui| {
        if report.reused {
            ui.label(theme::faint("Times are from the original build."));
        } else if !report.reused_seeds.is_empty() {
            ui.label(theme::muted("Reused seeds show their original run times."));
        }
        for s in &report.seeds {
            let selected = report.selected_seed == Some(s.seed);
            ui.horizontal_wrapped(|ui| {
                let name = if selected { format!("Seed {} · selected", s.seed) } else { format!("Seed {}", s.seed) };
                ui.label(RichText::new(name).font(theme::medium(12.5)).color(if selected { pal().accent } else { pal().text }));
                ui.label(theme::mono(seed_result(s)));
                ui.label(theme::faint(format!("{:.2} s", s.seconds)));
                if report.reused_seeds.contains(&s.seed) {
                    ui.label(theme::muted("Reused"));
                }
            });
            if !s.routing.is_empty() {
                ui.label(theme::faint(&s.routing));
            }
            ui.add_space(3.0);
        }
    });
}

/// Bar chart of the achieved Fmax per place-and-route seed, with the target as a line.
pub fn draw_seed_chart(ui: &mut Ui, report: &BuildReport) {
    let seeds = &report.seeds;
    let target = report.target_mhz;
    let p = pal();
    let Some(best) = seeds.iter().filter_map(seed_frequency).reduce(f64::max) else {
        let (rect, _) = ui.allocate_exact_size(Vec2::new(ui.available_width(), 48.0), Sense::hover());
        ui.painter().text(
            rect.center(),
            Align2::CENTER_CENTER,
            if report.routed_seeds() > 0 { "Routed without a clock estimate" } else { "No routed seeds" },
            FontId::proportional(12.0),
            p.text_faint,
        );
        return;
    };
    // Keep all columns aligned. With a monospaced face the largest value
    // determines whether every frequency fits, even at fractional UI scales.
    let n = seeds.len();
    let width = ui.available_width();
    let slot = width / n as f32;
    let font = FontId::monospace(12.0);
    let fits = |s| ui.painter().layout_no_wrap(s, font.clone(), p.text).size().x + 8.0 <= slot;
    let with_units = slot >= 72.0 && fits(format!("{best:.2} MHz"));
    let values = with_units || (target > 0.0 && slot >= 46.0 && fits(format!("{best:.2}")));
    let pad_b = if values { 39.0 } else { 16.0 };
    let (rect, resp) = ui.allocate_exact_size(Vec2::new(width, 104.0 + pad_b), Sense::hover());
    if !ui.is_rect_visible(rect) {
        return;
    }
    let top = best.max(target) * 1.08;
    let floor = 0.0;
    let span = (top - floor).max(1.0);
    // Keep labels out of the plot so the target never obscures a bar or seed number.
    let legend = if target > 0.0 { 22.0 } else { 4.0 };
    let plot = Rect::from_min_max(rect.min + Vec2::new(0.0, legend), Pos2::new(rect.right(), rect.bottom() - pad_b));
    let bw = (slot * 0.62).min(28.0);
    let y_of = |v: f64| plot.bottom() - (((v - floor) / span) as f32) * plot.height();
    let hover = resp.hover_pos();
    let mut tip = None;
    for (i, s) in seeds.iter().enumerate() {
        let cx = plot.left() + slot * (i as f32 + 0.5);
        let frequency = seed_frequency(s);
        let (top_y, col, text_color) = match frequency {
            Some(v) => {
                let is_best = report.selected_seed.map_or((v - best).abs() < 1e-6, |selected| selected == s.seed);
                if v < target {
                    (y_of(v), p.danger, p.danger)
                } else if is_best {
                    (y_of(v), p.success, p.success)
                } else {
                    (y_of(v), p.accent.gamma_multiply(0.75), p.text)
                }
            }
            None => (plot.bottom() - 3.0, p.border_strong, p.text_faint),
        };
        let bar = Rect::from_min_max(Pos2::new(cx - bw / 2.0, top_y), Pos2::new(cx + bw / 2.0, plot.bottom()));
        ui.painter().rect_filled(bar, Rounding { nw: 3.0, ne: 3.0, sw: 0.0, se: 0.0 }, col);
        if values {
            let label = match frequency {
                Some(v) if with_units => format!("{v:.2} MHz"),
                Some(v) => format!("{v:.2}"),
                None => "—".to_owned(),
            };
            ui.painter().text(
                Pos2::new(cx, plot.bottom() + 12.0),
                Align2::CENTER_CENTER,
                label,
                font.clone(),
                text_color,
            );
        }
        if values || (n <= 16 && slot >= 16.0) {
            ui.painter().text(
                Pos2::new(cx, rect.bottom() - 8.0),
                Align2::CENTER_CENTER,
                if values { format!("Seed {}", s.seed) } else { s.seed.to_string() },
                theme::medium(11.0),
                if report.selected_seed == Some(s.seed) { p.accent } else { p.text_faint },
            );
        }
        if let Some(h) = hover {
            if h.x >= cx - slot / 2.0 && h.x < cx + slot / 2.0 && h.y >= plot.top() {
                let mut detail = format!("Seed {} · {} · {:.2} s", s.seed, seed_result(s), s.seconds);
                if report.reused || report.reused_seeds.contains(&s.seed) {
                    detail.push_str("\nReused from a verified build");
                }
                if let Some(v) = frequency.filter(|_| target > 0.0) {
                    detail.push_str(&format!("\nTarget margin {:+.2} MHz", v - target));
                }
                if !s.routing.is_empty() {
                    detail.push('\n');
                    detail.push_str(&s.routing);
                }
                tip = Some(detail);
            }
        }
    }
    if target > 0.0 {
        let y = y_of(target);
        ui.painter().hline(plot.x_range(), y, theme::stroke(1.0, p.warning));
        let mid = rect.top() + 9.0;
        ui.painter().hline(rect.left()..=rect.left() + 16.0, mid, theme::stroke(2.0, p.warning));
        ui.painter().text(
            Pos2::new(rect.left() + 22.0, mid),
            Align2::LEFT_CENTER,
            format!("Target {target:.2} MHz"),
            FontId::proportional(11.5),
            p.warning,
        );
        if rect.width() >= 270.0 {
            ui.painter().text(
                Pos2::new(rect.right(), mid),
                Align2::RIGHT_CENTER,
                format!("Best {best:.2} MHz"),
                theme::medium(11.5),
                if best >= target { p.success } else { p.danger },
            );
        }
    }
    if let Some(t) = tip {
        resp.on_hover_text(t);
    }
}

/// Utilization rows: name, used/total and a bar.
pub fn draw_utilization(ui: &mut Ui, items: &[UtilItem], max_rows: usize) {
    let p = pal();
    if items.is_empty() {
        ui.label(theme::faint("No utilization data"));
        return;
    }
    let mut sorted: Vec<&UtilItem> = items.iter().filter(|u| u.total > 0).collect();
    sorted.sort_by(|a, b| b.pct.cmp(&a.pct).then(b.used.cmp(&a.used)));
    for u in sorted.into_iter().take(max_rows) {
        ui.horizontal(|ui| {
            ui.label(RichText::new(friendly_resource(&u.name)).color(p.text));
            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                ui.label(RichText::new(u.percentage_label()).font(theme::medium(12.5)).color(p.text));
                ui.label(theme::faint(format!("{} / {}", u.used, u.total)));
            });
        });
        let col = if u.pct >= 90 {
            p.danger
        } else if u.pct >= 75 {
            p.warning
        } else {
            p.accent
        };
        theme::bar(ui, (u.used as f32 / u.total as f32).min(1.0), col, ui.available_width(), 5.0);
        ui.add_space(6.0);
    }
}

/// Human-readable names for nextpnr cell types.
pub fn friendly_resource(name: &str) -> String {
    let n = name.trim();
    let pretty = match n {
        "ICESTORM_LC" => "Logic cells",
        "ICESTORM_RAM" => "Block RAM",
        "ICESTORM_DSP" => "DSP blocks",
        "ICESTORM_PLL" => "PLLs",
        "ICESTORM_SPRAM" => "SPRAM",
        "ICESTORM_HFOSC" | "ICESTORM_LFOSC" => "Oscillators",
        "SB_IO" | "TRELLIS_IO" | "SEIO33_CORE" | "SEIO18_CORE" | "DIFFIO18_CORE" | "FACADE_IO" => "I/O pins",
        "SB_GB" | "DCCA" | "DCC" => "Global buffers",
        "TRELLIS_SLICE" | "FACADE_SLICE" => "Slices",
        "SLICE_FFX" => "Flip-flops",
        "LUT_SITES" => "Physical LUTs",
        "DSP48E1_DSP48E1" => "DSP48E1",
        "SLICE_LUTX" | "TRELLIS_COMB" | "OXIDE_COMB" => "LUTs",
        "TRELLIS_FF" | "OXIDE_FF" => "Flip-flops",
        "DP16KD" | "DP8KC" | "OXIDE_EBR" => "Block RAM",
        "MULT18X18D" | "MULT9X9D" | "PREADD9_CORE" | "MULT18_CORE" => "Multipliers",
        "EHXPLLL" | "EHXPLLJ" | "PLL_CORE" => "PLLs",
        _ => "",
    };
    if pretty.is_empty() {
        n.to_string()
    } else {
        pretty.to_string()
    }
}

// -------------------------------------------------------------------------------------------
// Log lines
// -------------------------------------------------------------------------------------------

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum LineKind {
    Normal,
    Heading,
    Success,
    Warning,
    Error,
    Muted,
}

impl LineKind {
    pub fn classify(line: &str) -> LineKind {
        let lo = line.trim_start().to_ascii_lowercase();
        if lo.starts_with("error")
            || lo.contains(" error:")
            || lo.contains(": error")
            || lo.starts_with("fail")
            || lo.contains("result: failed")
            || lo.contains(" failed")
            || lo.starts_with("fatal")
        {
            LineKind::Error
        } else if lo.starts_with("warning") || lo.contains(": warning") || lo.contains("not fully verified") || lo.contains("missed") {
            LineKind::Warning
        } else if lo.starts_with("result: verified") || lo.starts_with("pass") || lo.contains(" — met") {
            LineKind::Success
        } else if lo.starts_with("result:")
            || lo.starts_with("synthesis")
            || lo.starts_with("place & route")
            || lo.starts_with("bitstream:")
            || lo.starts_with("timing:")
            || lo.starts_with("simulation")
            || lo.starts_with("formal")
            || lo.starts_with("device:")
        {
            LineKind::Heading
        } else if lo.starts_with("info:") || lo.starts_with("  ") {
            LineKind::Muted
        } else {
            LineKind::Normal
        }
    }

    pub fn color(self) -> egui::Color32 {
        let p = pal();
        match self {
            LineKind::Normal => p.text,
            LineKind::Heading => p.info,
            LineKind::Success => p.success,
            LineKind::Warning => p.warning,
            LineKind::Error => p.danger,
            LineKind::Muted => p.text_muted,
        }
    }
}

const HDL_EXTS: [&str; 14] = [
    ".v", ".sv", ".svh", ".vh", ".vhd", ".vhdl", ".pcf", ".lpf", ".pdc", ".sdc", ".xdc", ".cst", ".qsf", ".ccf",
];

/// Find a `file:line` reference in a tool message. Handles Windows drive letters
/// (`D:\path\top.v:12:`), paths with spaces, and Yosys ranges (`top.v:12.5-12.9`).
pub fn parse_error_loc(line: &str) -> Option<(String, usize)> {
    let lower = line.to_ascii_lowercase();
    let mut best: Option<(usize, String, usize)> = None;
    for ext in HDL_EXTS {
        let mut from = 0;
        while let Some(pos) = lower[from..].find(&format!("{ext}:")) {
            let end_name = from + pos + ext.len();
            from = end_name;
            // the line number follows the colon
            let digits: String = line[end_name + 1..].chars().take_while(|c| c.is_ascii_digit()).collect();
            let Ok(ln) = digits.parse::<usize>() else { continue };
            if ln == 0 {
                continue;
            }
            // walk back to the start of the file name (stop at separators or quotes)
            let head = &line[..end_name];
            let start = head
                .char_indices()
                .rev()
                .find(|(_, c)| matches!(c, '/' | '\\' | ' ' | '\t' | '"' | '\'' | '(' | '[' | '<'))
                .map(|(i, c)| i + c.len_utf8())
                .unwrap_or(0);
            let name = head[start..].to_string();
            if name.len() <= ext.len() {
                continue;
            }
            if best.as_ref().map(|b| start < b.0).unwrap_or(true) {
                best = Some((start, name, ln));
            }
        }
    }
    best.map(|(_, n, l)| (n, l))
}

/// Compact duration: "850 ms", "12.3 s", "2 min 05 s".
pub fn fmt_duration(secs: f64) -> String {
    if secs < 1.0 {
        format!("{:.0} ms", secs * 1000.0)
    } else if secs < 60.0 {
        format!("{:.1} s", secs)
    } else {
        let m = (secs / 60.0).floor() as u64;
        format!("{} min {:02} s", m, (secs - m as f64 * 60.0).round() as u64)
    }
}

/// Small coloured file-type glyph for the project explorer.
pub fn file_icon(name: &str) -> (&'static str, egui::Color32) {
    let lo = name.to_ascii_lowercase();
    file_icon_lowercase(&lo, crate::engine::is_tb_name(&lo))
}

/// The Explorer already classifies and normalizes each file during its scan.
pub fn file_icon_lowercase(lo: &str, testbench: bool) -> (&'static str, egui::Color32) {
    let p = pal();
    if testbench {
        (icon::FLASK, p.cat_ff)
    } else if lo.ends_with(".v") || lo.ends_with(".sv") || lo.ends_with(".vh") || lo.ends_with(".svh") {
        (icon::FILE_CODE, p.cat_logic)
    } else if lo.ends_with(".vhd") || lo.ends_with(".vhdl") {
        (icon::FILE_CODE, p.cat_bram)
    } else if lo.ends_with(".pcf")
        || lo.ends_with(".lpf")
        || lo.ends_with(".pdc")
        || lo.ends_with(".sdc")
        || lo.ends_with(".xdc")
        || lo.ends_with(".cst")
        || lo.ends_with(".qsf")
        || lo.ends_with(".ccf")
    {
        (icon::PUSH_PIN, p.cat_io)
    } else if lo.ends_with(".hex") || lo.ends_with(".mem") {
        (icon::MEMORY, p.cat_dsp)
    } else if lo == "design.cfg" {
        (icon::GEAR, p.text_muted)
    } else {
        (icon::FILE, p.text_muted)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn error_loc_formats() {
        assert_eq!(parse_error_loc("top.v:42: error: x"), Some(("top.v".into(), 42)));
        assert_eq!(
            parse_error_loc(r"D:\Work Area\proj\top.v:12: syntax error"),
            Some(("top.v".into(), 12))
        );
        assert_eq!(parse_error_loc("ERROR: src/crc8.v:11.13-11.16: bad"), Some(("crc8.v".into(), 11)));
        assert_eq!(parse_error_loc("counter.vhd:17:5: error"), Some(("counter.vhd".into(), 17)));
        assert_eq!(parse_error_loc("no location here"), None);
        assert_eq!(parse_error_loc("pins.pcf:3: unknown pin"), Some(("pins.pcf".into(), 3)));
    }

    #[test]
    fn build_actions_follow_the_current_result() {
        let report = BuildReport {
            build_ok: true,
            check_state: "pass".into(),
            check_line: "Simulation: 25% of output samples unknown in RTL".into(),
            ..Default::default()
        };
        let done = flow_steps(false, "", None, Some(&report));
        let check = done.iter().find(|s| s.key == "check").unwrap();
        assert_eq!(check.action, StepAction::Verification);
        assert_eq!(check.detail, "25% unknown · known outputs match");
        assert_eq!(check.result, Some(report.check_line.as_str()));
        assert_eq!(short_detail(&report.check_line), "25% of output samples unknown in RTL");
        for steps in [flow_steps(true, "pnr", None, Some(&report)),
                      flow_steps(false, "", Some("pnr"), Some(&report)),
                      flow_steps(false, "", None, None)] {
            assert!(steps.iter().all(|s| s.action == StepAction::Output && s.result.is_none()));
        }
    }

    #[test]
    fn simulation_shows_both_coverage_results_without_masking_failures() {
        let line = "Simulation: post-route netlist matches RTL, 2000 cycles, 0 mismatches (57% of output samples unknown in RTL, not compared). With configuration held at zero, post-route netlist matches RTL, 2000 cycles, 0 mismatches";
        assert_eq!(simulation_step("pass", line).1, "Unknown samples · 57% then 0%");
        let partial = format!("{line} (4% of output samples unknown in RTL, not compared)");
        assert_eq!(simulation_step("pass", &partial).1, "Unknown samples · 57% then 4%");
        let floating = "Simulation: post-route netlist matches RTL, 2000 cycles, 0 mismatches, 24% of output samples floating in both";
        assert_eq!(simulation_step("pass", floating), (Status::Pass, "Levels and floating outputs match RTL".into()));
        assert_eq!(simulation_step("pass", &format!("{floating} (3% of output samples unknown in RTL, not compared)")).1,
            "3% unknown · known outputs match");
        let replay = line.replace("RTL, 2000 cycles, 0 mismatches", "RTL, 2000 cycles, 0 mismatches, 24% of output samples floating in both");
        assert_eq!(simulation_step("pass", &replay).1, "Unknown samples · 57% then 0%");
        assert_eq!(simulation_step("fail", line).0, Status::Fail);
        assert_eq!(simulation_step("pass", "Some signals unknown in RTL").1, "Known outputs match RTL");
        assert_eq!(simulation_step("not run", "no output bit was ever known").1, "No known outputs to compare");
    }

    #[test]
    fn timing_margin_and_route_counts_do_not_confuse_unclocked_or_failed_seeds() {
        let row = |seed, rc: &str, mhz| SeedRow { seed, rc: rc.into(), routing: String::new(), seconds: 1.0, mhz };
        let mut r = BuildReport {
            seeds: vec![row(1, "0", None), row(2, "timeout", Some(99.0)), row(3, "0", Some(40.52))],
            fmax: 40.52, target_mhz: 40.0, timing_state: "met".into(),
            ..Default::default()
        };
        assert_eq!(r.routed_seeds(), 2);
        assert_eq!(step_from_report("pnr", &r).1, "2 of 3 seeds routed");
        assert_eq!(r.seeds.iter().filter_map(seed_frequency).collect::<Vec<_>>(), vec![40.52]);
        assert_eq!(r.frequency_caption(), "Target 40.00 MHz · +0.52 MHz");
        r.timing_state = "missed".into();
        r.fmax = 37.95;
        assert_eq!(r.frequency_caption(), "Target 40.00 MHz · -2.05 MHz");
        r.timing_state = "no clock".into();
        assert!(!r.frequency_caption().contains("MHz"));
    }

    #[test]
    fn seed_chart_shows_exact_values_only_when_all_columns_fit() {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let row = |seed, rc: &str, mhz| SeedRow { seed, rc: rc.into(), routing: String::new(), seconds: 1.0, mhz };
        let report = BuildReport {
            seeds: vec![row(1, "0", Some(96.77)), row(2, "timeout", Some(250.0)),
                        row(3, "0", Some(103.61)), row(4, "0", None)],
            selected_seed: Some(3), target_mhz: 100.0,
            ..Default::default()
        };
        let draw = |width| {
            let input = egui::RawInput {
                screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(width, 220.0))),
                ..Default::default()
            };
            let output = ctx.run(input, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| draw_seed_chart(ui, &report));
            });
            output.shapes.into_iter().filter_map(|shape| match shape.shape {
                egui::Shape::Text(text) => Some(text.galley.text().to_owned()),
                _ => None,
            }).collect::<Vec<_>>()
        };
        let wide = draw(520.0);
        assert!(wide.iter().any(|s| s == "96.77 MHz"));
        assert!(wide.iter().any(|s| s == "103.61 MHz"));
        assert_eq!(wide.iter().filter(|s| *s == "—").count(), 2);
        assert!(!wide.iter().any(|s| s.contains("250")));
        assert_eq!(seed_result(&report.seeds[1]), "Timed out");
        assert_eq!(seed_result(&report.seeds[3]), "No clock estimate");
        let medium = draw(260.0);
        assert!(medium.iter().any(|s| s == "103.61"), "{medium:?}");
        assert!(medium.iter().any(|s| s == "Seed 3"));
        let narrow = draw(162.0);
        assert!(narrow.iter().any(|s| s == "3"));
        assert!(!narrow.iter().any(|s| s.contains("96.77")));
    }

    #[test]
    fn restored_results_are_distinct_from_reused_synthesis() {
        let mut report = BuildReport::default();
        assert!(step_from_report("synth", &report).1.is_empty());
        report.synthesis_reused = true;
        assert_eq!(step_from_report("synth", &report).1, "Reused synthesized netlist");
        report.synthesis_reused = false;
        report.reused = true;
        assert_eq!(step_from_report("synth", &report).1, "Verified build restored");
    }

    #[test]
    fn line_classes() {
        assert_eq!(LineKind::classify("ERROR: oops"), LineKind::Error);
        assert_eq!(LineKind::classify("Warning: foo"), LineKind::Warning);
        assert_eq!(LineKind::classify("Result: VERIFIED"), LineKind::Success);
    }

    #[test]
    fn durations() {
        assert_eq!(fmt_duration(0.25), "250 ms");
        assert_eq!(fmt_duration(12.34), "12.3 s");
        assert_eq!(fmt_duration(125.0), "2 min 05 s");
    }

    #[test]
    fn resource_names() {
        assert_eq!(friendly_resource("ICESTORM_LC"), "Logic cells");
        assert_eq!(friendly_resource("FOO"), "FOO");
    }

    #[test]
    fn error_loc_and_icons_cover_cst_qsf_ccf() {
        assert_eq!(parse_error_loc("ERROR: tang9.cst:14: bad IO_LOC"), Some(("tang9.cst".into(), 14)));
        assert_eq!(parse_error_loc(r"D:\Work Area\proj\de10nano.qsf:7: unknown pin"), Some(("de10nano.qsf".into(), 7)));
        assert_eq!(parse_error_loc("evb.ccf:22: unsupported site"), Some(("evb.ccf".into(), 22)));
        for name in ["pins.cst", "BOARD.QSF", "gatemate.ccf"] {
            assert_eq!(file_icon(name).0, icon::PUSH_PIN, "{name}");
        }
    }
}
