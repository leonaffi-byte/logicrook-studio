// SPDX-License-Identifier: MPL-2.0
//! LogicRook Studio design system.
//!
//! Every colour, font and recurring widget in the application comes from this module, so the
//! dark and light themes stay consistent and readable. Views must not hard-code `Color32`
//! values: use `pal()` tokens (`pal().text`, `pal().surface`, `pal().accent`, ...) instead.

use eframe::egui;
use egui::{
    Align, Color32, FontData, FontDefinitions, FontFamily, FontId, Layout, Margin, Response,
    RichText, Rounding, Sense, Stroke, TextStyle, Ui, Vec2,
};
#[cfg(not(test))]
use std::sync::atomic::{AtomicU8, Ordering};
use std::time::{Duration, Instant};

pub use egui_phosphor::regular as icon;

// -------------------------------------------------------------------------------------------
// Palette
// -------------------------------------------------------------------------------------------

/// Semantic colour tokens. Pick by meaning, never by hue.
#[derive(Clone, Copy, Debug)]
pub struct Palette {
    pub dark: bool,
    /// Central work area background.
    pub bg: Color32,
    /// Persistent navigation and status bar.
    pub rail: Color32,
    /// App bars, pane titles and editor tabs.
    pub chrome: Color32,
    /// Output well below the console tab strip.
    pub console: Color32,
    /// Boundaries between major workspace panes.
    pub divider: Color32,
    /// Build results and the chip inspector.
    pub inspector: Color32,
    /// File tree, outline and page toolbars.
    pub panel: Color32,
    /// Cards and grouped content.
    pub surface: Color32,
    /// Hovered rows, table stripes, nested blocks inside cards.
    pub surface_alt: Color32,
    /// Popups, menus, dialogs.
    pub elevated: Color32,
    /// Text inputs and code areas.
    pub input: Color32,
    pub code_bg: Color32,
    pub border: Color32,
    pub border_strong: Color32,
    pub text: Color32,
    pub text_muted: Color32,
    pub text_faint: Color32,
    pub accent: Color32,
    pub accent_hover: Color32,
    pub accent_soft: Color32,
    /// Opaque selection for navigation and lists, independent of the pane beneath it.
    pub selected: Color32,
    pub on_accent: Color32,
    pub success: Color32,
    pub success_soft: Color32,
    pub warning: Color32,
    pub warning_soft: Color32,
    pub danger: Color32,
    pub danger_soft: Color32,
    pub info: Color32,
    pub info_soft: Color32,
    /// Neutral chip background (skipped / idle).
    pub neutral_soft: Color32,
    // Data-visualisation categories (chip view, utilisation, charts).
    pub cat_logic: Color32,
    pub cat_ff: Color32,
    pub cat_io: Color32,
    pub cat_bram: Color32,
    pub cat_dsp: Color32,
    pub cat_clock: Color32,
    pub cat_other: Color32,
    /// A timing path is a selection overlay, independent of the timing verdict.
    pub critical_path: Color32,
    // Waveform viewer.
    pub wave_bit: Color32,
    pub wave_bus: Color32,
    pub wave_x: Color32,
    pub wave_z: Color32,
    pub cursor_a: Color32,
    pub cursor_b: Color32,
}

const fn rgb(r: u8, g: u8, b: u8) -> Color32 {
    Color32::from_rgb(r, g, b)
}

const fn rgba(r: u8, g: u8, b: u8, a: u8) -> Color32 {
    // premultiplied by hand so it can be const
    Color32::from_rgba_premultiplied(
        ((r as u16 * a as u16) / 255) as u8,
        ((g as u16 * a as u16) / 255) as u8,
        ((b as u16 * a as u16) / 255) as u8,
        a,
    )
}

pub const DARK: Palette = Palette {
    dark: true,
    bg: rgb(28, 33, 40),
    rail: rgb(7, 10, 14),
    chrome: rgb(36, 42, 50),
    // Separate the panes by luminance and reserve saturated colours for information.
    console: rgb(50, 60, 66),
    divider: rgb(218, 225, 232),
    inspector: rgb(74, 79, 89),
    panel: rgb(89, 97, 108),
    surface: rgb(53, 63, 74),
    surface_alt: rgb(62, 72, 84),
    elevated: rgb(48, 55, 65),
    input: rgb(16, 20, 26),
    code_bg: rgb(2, 3, 6),
    border: rgb(97, 110, 124),
    border_strong: rgb(162, 178, 195),
    text: rgb(240, 244, 248),
    text_muted: rgb(221, 227, 234),
    text_faint: rgb(213, 221, 231),
    accent: rgb(192, 224, 252),
    accent_hover: rgb(215, 236, 255),
    accent_soft: rgba(117, 169, 224, 54),
    selected: rgb(46, 78, 112),
    on_accent: rgb(14, 26, 40),
    success: rgb(128, 245, 191),
    success_soft: rgba(57, 213, 152, 34),
    warning: rgb(255, 215, 131),
    warning_soft: rgba(255, 184, 63, 34),
    danger: rgb(255, 209, 216),
    danger_soft: rgba(255, 93, 112, 32),
    info: rgb(188, 225, 250),
    info_soft: rgba(88, 166, 255, 34),
    neutral_soft: rgba(172, 181, 194, 30),
    cat_logic: rgb(156, 234, 255),
    cat_ff: rgb(153, 243, 180),
    cat_io: rgb(255, 219, 115),
    cat_bram: rgb(236, 216, 255),
    cat_dsp: rgb(255, 208, 227),
    cat_clock: rgb(115, 245, 237),
    cat_other: rgb(210, 223, 240),
    critical_path: rgb(255, 207, 249),
    wave_bit: rgb(128, 246, 185),
    wave_bus: rgb(156, 234, 255),
    wave_x: rgb(255, 209, 216),
    wave_z: rgb(255, 219, 115),
    cursor_a: rgb(255, 222, 72),
    cursor_b: rgb(250, 211, 255),
};

pub const LIGHT: Palette = Palette {
    dark: false,
    bg: rgb(244, 247, 251),
    rail: rgb(234, 240, 247),
    chrome: rgb(248, 250, 253),
    console: rgb(248, 250, 253),
    divider: rgb(122, 139, 163),
    inspector: rgb(255, 255, 255),
    panel: rgb(255, 255, 255),
    surface: rgb(255, 255, 255),
    surface_alt: rgb(242, 244, 247),
    elevated: rgb(255, 255, 255),
    input: rgb(255, 255, 255),
    code_bg: rgb(252, 252, 253),
    border: rgb(209, 217, 227),
    border_strong: rgb(144, 160, 181),
    text: rgb(29, 33, 38),
    text_muted: rgb(87, 96, 106),
    text_faint: rgb(87, 100, 120),
    accent: rgb(26, 87, 202),
    accent_hover: rgb(14, 61, 158),
    accent_soft: rgba(26, 87, 202, 30),
    selected: rgb(228, 237, 253),
    on_accent: rgb(255, 255, 255),
    success: rgb(17, 106, 54),
    success_soft: rgba(17, 106, 54, 30),
    warning: rgb(132, 83, 0),
    warning_soft: rgba(191, 135, 0, 34),
    danger: rgb(183, 31, 50),
    danger_soft: rgba(183, 31, 50, 28),
    info: rgb(16, 88, 186),
    info_soft: rgba(16, 88, 186, 28),
    neutral_soft: rgba(87, 96, 106, 24),
    cat_logic: rgb(16, 88, 186),
    cat_ff: rgb(17, 106, 54),
    cat_io: rgb(161, 86, 0),
    cat_bram: rgb(123, 74, 216),
    cat_dsp: rgb(198, 28, 104),
    cat_clock: rgb(0, 113, 124),
    cat_other: rgb(89, 100, 115),
    critical_path: rgb(153, 20, 109),
    wave_bit: rgb(17, 106, 54),
    wave_bus: rgb(16, 88, 186),
    wave_x: rgb(183, 31, 50),
    wave_z: rgb(140, 78, 0),
    cursor_a: rgb(135, 83, 0),
    cursor_b: rgb(154, 52, 193),
};

// The softer option keeps the same text and status colours. Only workspace
// surfaces change, so selections and verification results keep their meaning.
const STANDARD_DARK: Palette = Palette {
    rail: rgb(14, 17, 22),
    bg: rgb(30, 34, 41),
    chrome: rgb(38, 44, 53),
    panel: rgb(63, 72, 84),
    inspector: rgb(53, 59, 68),
    console: rgb(34, 44, 50),
    code_bg: rgb(13, 17, 22),
    divider: rgb(175, 187, 202),
    ..DARK
};

#[cfg(not(test))]
static MODE: AtomicU8 = AtomicU8::new(0);

// Parallel UI tests own independent egui contexts. Changing one test's
// palette must not invalidate another test's cached syntax highlighting.
#[cfg(test)]
thread_local! {
    static MODE: std::cell::Cell<u8> = const { std::cell::Cell::new(0) };
}

/// The active palette.
pub fn pal() -> &'static Palette {
    #[cfg(not(test))]
    let mode = MODE.load(Ordering::Relaxed);
    #[cfg(test)]
    let mode = MODE.get();
    match mode {
        1 => &LIGHT,
        2 => &STANDARD_DARK,
        _ => &DARK,
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug, Default, serde::Serialize, serde::Deserialize)]
pub enum ThemeMode {
    #[default]
    Dark,
    Light,
}

impl ThemeMode {
    /// The action describes the destination in both the toolbar and Quick open.
    pub fn switch_action(self) -> (Self, &'static str, &'static str) {
        match self {
            Self::Dark => (Self::Light, icon::SUN, "Switch to light theme"),
            Self::Light => (Self::Dark, icon::MOON, "Switch to dark theme"),
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            ThemeMode::Dark => "Dark",
            ThemeMode::Light => "Light",
        }
    }
}

// -------------------------------------------------------------------------------------------
// Fonts & style
// -------------------------------------------------------------------------------------------

pub const FONT_MEDIUM: &str = "medium";
pub const FONT_SEMIBOLD: &str = "semibold";

pub fn medium(size: f32) -> FontId {
    FontId::new(size, FontFamily::Name(FONT_MEDIUM.into()))
}

pub fn semibold(size: f32) -> FontId {
    FontId::new(size, FontFamily::Name(FONT_SEMIBOLD.into()))
}

/// Install the bundled typefaces (Inter, JetBrains Mono) and the Phosphor icon font.
pub fn install_fonts(ctx: &egui::Context) {
    let mut fonts = FontDefinitions::default();
    fonts.font_data.insert(
        "Inter".into(),
        FontData::from_static(include_bytes!("../assets/fonts/Inter-Regular.ttf")),
    );
    fonts.font_data.insert(
        "Inter-Medium".into(),
        FontData::from_static(include_bytes!("../assets/fonts/Inter-Medium.ttf")),
    );
    fonts.font_data.insert(
        "Inter-SemiBold".into(),
        FontData::from_static(include_bytes!("../assets/fonts/Inter-SemiBold.ttf")),
    );
    fonts.font_data.insert(
        "JetBrainsMono".into(),
        FontData::from_static(include_bytes!("../assets/fonts/JetBrainsMono-Regular.ttf")),
    );
    fonts
        .font_data
        .insert("phosphor".into(), egui_phosphor::Variant::Regular.font_data());

    let fallbacks: Vec<String> = ["phosphor", "NotoEmoji-Regular", "emoji-icon-font"]
        .iter()
        .map(|s| s.to_string())
        .collect();
    let family = |primary: &str| {
        let mut v = vec![primary.to_string()];
        v.extend(fallbacks.iter().cloned());
        v
    };
    fonts.families.insert(FontFamily::Proportional, family("Inter"));
    fonts.families.insert(FontFamily::Monospace, {
        let mut v = vec!["JetBrainsMono".to_string(), "Hack".to_string()];
        v.extend(fallbacks.iter().cloned());
        v
    });
    fonts
        .families
        .insert(FontFamily::Name(FONT_MEDIUM.into()), family("Inter-Medium"));
    fonts
        .families
        .insert(FontFamily::Name(FONT_SEMIBOLD.into()), family("Inter-SemiBold"));
    ctx.set_fonts(fonts);
}

/// Apply the theme and UI scale. Safe to call every time the setting changes.
pub fn apply(ctx: &egui::Context, mode: ThemeMode, scale: f32) {
    apply_with_contrast(ctx, mode, scale, true);
}

pub fn apply_with_contrast(ctx: &egui::Context, mode: ThemeMode, scale: f32, high_contrast: bool) {
    let palette = match mode {
        ThemeMode::Light => 1,
        ThemeMode::Dark if !high_contrast => 2,
        ThemeMode::Dark => 0,
    };
    #[cfg(not(test))]
    MODE.store(palette, Ordering::Relaxed);
    #[cfg(test)]
    MODE.set(palette);
    let p = pal();
    ctx.set_theme(if p.dark { egui::Theme::Dark } else { egui::Theme::Light });
    ctx.set_zoom_factor(scale.clamp(0.8, 1.6));

    let mut style = (*ctx.style()).clone();
    style.text_styles = [
        (TextStyle::Heading, semibold(18.0)),
        (TextStyle::Body, FontId::proportional(13.5)),
        (TextStyle::Button, FontId::proportional(13.5)),
        (TextStyle::Small, FontId::proportional(11.5)),
        (TextStyle::Monospace, FontId::monospace(12.5)),
    ]
    .into();
    style.spacing.item_spacing = Vec2::new(8.0, 6.0);
    style.spacing.button_padding = Vec2::new(10.0, 4.0);
    style.spacing.interact_size = Vec2::new(36.0, 26.0);
    style.spacing.window_margin = Margin::same(14.0);
    style.spacing.menu_margin = Margin::same(6.0);
    style.spacing.combo_height = 320.0;
    // Use the contrasting foreground for the thumb. Background-colored
    // thumbs disappear on side panes, especially at the resting width.
    style.spacing.scroll = egui::style::ScrollStyle {
        foreground_color: true,
        floating_width: 4.0,
        dormant_handle_opacity: 0.57,
        active_handle_opacity: 0.76,
        interact_handle_opacity: 0.9,
        ..egui::style::ScrollStyle::thin()
    };
    style.interaction.resize_grab_radius_side = 5.0;
    style.spacing.icon_width = 15.0;
    style.spacing.icon_width_inner = 9.0;
    style.spacing.icon_spacing = 6.0;
    style.interaction.selectable_labels = false;
    style.visuals = visuals(p);
    ctx.set_style(style);
}

fn visuals(p: &Palette) -> egui::Visuals {
    let mut v = if p.dark {
        egui::Visuals::dark()
    } else {
        egui::Visuals::light()
    };
    let r = Rounding::same(6.0);
    v.override_text_color = None;
    v.panel_fill = p.panel;
    v.window_fill = p.elevated;
    v.window_stroke = stroke(1.0, p.border_strong);
    v.window_rounding = Rounding::same(10.0);
    v.menu_rounding = Rounding::same(8.0);
    v.window_shadow = egui::epaint::Shadow {
        offset: Vec2::new(0.0, 8.0),
        blur: 24.0,
        spread: 0.0,
        color: Color32::from_black_alpha(if p.dark { 110 } else { 40 }),
    };
    v.popup_shadow = egui::epaint::Shadow {
        offset: Vec2::new(0.0, 4.0),
        blur: 14.0,
        spread: 0.0,
        color: Color32::from_black_alpha(if p.dark { 90 } else { 30 }),
    };
    v.extreme_bg_color = p.input;
    v.faint_bg_color = p.surface_alt;
    v.code_bg_color = p.code_bg;
    v.hyperlink_color = p.accent;
    v.warn_fg_color = p.warning;
    v.error_fg_color = p.danger;
    v.selection.bg_fill = p.accent_soft;
    v.selection.stroke = stroke(1.0, p.accent);
    v.striped = false;
    v.slider_trailing_fill = true;
    v.handle_shape = egui::style::HandleShape::Circle;
    v.button_frame = true;
    v.collapsing_header_frame = false;
    v.indent_has_left_vline = false;

    let w = &mut v.widgets;
    w.noninteractive.bg_fill = p.surface;
    w.noninteractive.weak_bg_fill = p.surface;
    // egui paints the panel separator on top of the frame.
    w.noninteractive.bg_stroke = stroke(1.0, if p.dark { p.divider } else { p.border });
    w.noninteractive.fg_stroke = stroke(1.0, p.text);
    w.noninteractive.rounding = r;

    w.inactive.bg_fill = p.surface_alt;
    w.inactive.weak_bg_fill = p.surface_alt;
    w.inactive.bg_stroke = stroke(1.0, if p.dark { p.border_strong } else { p.divider });
    w.inactive.fg_stroke = stroke(1.0, p.text);
    w.inactive.rounding = r;
    w.inactive.expansion = 0.0;

    w.hovered.bg_fill = if p.dark { p.chrome } else { rgb(224, 232, 243) };
    w.hovered.weak_bg_fill = w.hovered.bg_fill;
    w.hovered.bg_stroke = stroke(1.5, p.accent);
    w.hovered.fg_stroke = stroke(1.5, p.text);
    w.hovered.rounding = r;
    w.hovered.expansion = 0.0;

    w.active.bg_fill = p.accent_soft;
    w.active.weak_bg_fill = p.accent_soft;
    w.active.bg_stroke = stroke(1.5, p.accent);
    w.active.fg_stroke = stroke(1.5, p.text);
    w.active.rounding = r;
    w.active.expansion = 0.0;

    w.open.bg_fill = p.elevated;
    w.open.weak_bg_fill = p.elevated;
    w.open.bg_stroke = stroke(1.0, p.border_strong);
    w.open.fg_stroke = stroke(1.0, p.text);
    w.open.rounding = r;
    v
}

// -------------------------------------------------------------------------------------------
// Text helpers
// -------------------------------------------------------------------------------------------

pub fn muted(t: impl Into<String>) -> RichText {
    RichText::new(t).color(pal().text_muted)
}

pub fn faint(t: impl Into<String>) -> RichText {
    RichText::new(t).color(pal().text_faint)
}

pub fn strong(t: impl Into<String>) -> RichText {
    RichText::new(t).font(medium(13.5)).color(pal().text)
}

pub fn title(t: impl Into<String>) -> RichText {
    RichText::new(t).font(semibold(15.0)).color(pal().text)
}

pub fn page_title(t: impl Into<String>) -> RichText {
    RichText::new(t).font(semibold(20.0)).color(pal().text)
}

pub fn mono(t: impl Into<String>) -> RichText {
    RichText::new(t).monospace().color(pal().text)
}

pub fn small(t: impl Into<String>) -> RichText {
    RichText::new(t).size(11.5).color(pal().text_muted)
}

/// Small uppercase heading used above groups of controls.
pub fn section_label(ui: &mut Ui, t: &str) {
    ui.label(RichText::new(t.to_uppercase()).font(semibold(10.5)).color(pal().text_faint));
}

/// Label used above a form field.
pub fn field_label(ui: &mut Ui, t: &str) {
    ui.label(RichText::new(t).size(12.0).color(pal().text_muted));
}

// -------------------------------------------------------------------------------------------
// Containers
// -------------------------------------------------------------------------------------------

pub fn card() -> egui::Frame {
    let p = pal();
    egui::Frame::none()
        .fill(p.surface)
        .stroke(stroke(1.0, p.border))
        .rounding(Rounding::same(8.0))
        .inner_margin(Margin::same(14.0))
}

/// Flat nested block inside a card.
pub fn inset() -> egui::Frame {
    let p = pal();
    egui::Frame::none()
        .fill(p.surface_alt)
        .rounding(Rounding::same(6.0))
        .inner_margin(Margin::symmetric(10.0, 8.0))
}

pub fn code_frame() -> egui::Frame {
    let p = pal();
    egui::Frame::none()
        .fill(p.code_bg)
        .stroke(stroke(1.0, p.border))
        .rounding(Rounding::same(6.0))
        .inner_margin(Margin::same(10.0))
}

pub fn panel_frame() -> egui::Frame {
    egui::Frame::none().fill(pal().panel).inner_margin(Margin::same(0.0))
}

/// Draw over the panel's existing drag target so resizing stays native.
pub fn resize_grip(panel: &Response, side: egui::panel::Side, name: &'static str) {
    let (edge, inward) = match side {
        egui::panel::Side::Left => (panel.rect.right(), -1.0),
        egui::panel::Side::Right => (panel.rect.left(), 1.0),
    };
    let center = egui::pos2(edge, panel.rect.center().y);
    draw_grip(panel, name, center, Vec2::new(inward, 0.0), panel.rect.height());
}

pub fn console_grip(panel: &Response, name: &'static str) {
    draw_grip(panel, name, panel.rect.center_top(), Vec2::Y, panel.rect.width());
}

pub fn reset_pane_size(ctx: &egui::Context, name: &'static str) {
    ctx.data_mut(|data| data.remove::<egui::panel::PanelState>(egui::Id::new(name)));
    ctx.request_repaint();
}

fn draw_grip(panel: &Response, name: &'static str, edge: egui::Pos2, inward: Vec2, length: f32) {
    let ctx = &panel.ctx;
    let p = pal();
    let cross = inward.abs();
    let along = Vec2::new(cross.y, cross.x);
    let radius = ctx.style().interaction.resize_grab_radius_side;
    let hit = egui::Rect::from_center_size(edge, cross * (radius * 2.0) + along * length);
    let hover = ctx.pointer_hover_pos().is_some_and(|at| hit.contains(at) && ctx.layer_id_at(at) == Some(panel.layer_id));
    if hover && ctx.input(|i| i.pointer.button_double_clicked(egui::PointerButton::Primary)) {
        reset_pane_size(ctx, name);
    }

    let painter = ctx.layer_painter(panel.layer_id);
    let line = |offset, width, color| {
        let center = edge + inward * offset;
        let half = along * (length * 0.5);
        painter.line_segment([center - half, center + half], stroke(width, color));
    };
    let center = edge + inward * 2.5;
    if p.dark {
        // The dark gutter separates the edge from scroll thumbs on either side.
        line(2.5, 5.0, p.rail);
        line(1.0, 2.0, if hover { p.accent_hover } else { p.divider });
    }
    if hover {
        line(2.5, 5.0, p.accent);
    }
    let size = cross * 5.0 + along * length.min(44.0);
    let handle = egui::Rect::from_center_size(center, size);
    painter.rect_filled(handle.expand(1.0), 3.0, if p.dark { p.rail } else { p.bg });
    painter.rect_filled(handle, 2.5, if hover { p.accent_hover } else { p.divider });
    for i in [-1.0, 0.0, 1.0] {
        painter.circle_filled(center + along * (i * 5.0), 1.1, if p.dark { p.rail } else { p.bg });
    }
}

/// Pane titles, their controls and the appearance preview use the same cues.
#[derive(Clone, Copy)]
pub enum Pane {
    Files,
    Results,
    Console,
}

impl Pane {
    fn body(self, p: &Palette) -> Color32 {
        match self {
            Self::Files => p.panel,
            Self::Results => p.inspector,
            Self::Console => p.console,
        }
    }

    pub fn ink(self, p: &Palette) -> Color32 {
        if p.dark { return p.text_muted; }
        match self {
            Self::Files => p.accent,
            Self::Results => p.cat_bram,
            Self::Console => p.cat_clock,
        }
    }

    pub fn header(self, p: &Palette) -> Color32 {
        if p.dark { p.rail.lerp_to_gamma(self.body(p), 0.32) } else { p.surface_alt }
    }

    pub fn rule(self, p: &Palette) -> Stroke {
        if p.dark { stroke(2.0, self.ink(p)) } else { stroke(1.0, p.divider) }
    }
}

/// Keep the title and actions visible when a side pane scrolls.
pub fn pane_header(ui: &mut Ui, pane: Pane, contents: impl FnOnce(&mut Ui)) {
    let p = pal();
    let row = egui::Frame::none()
        .fill(pane.header(p))
        .inner_margin(Margin::symmetric(10.0, 4.0))
        .show(ui, |ui| {
            let size = Vec2::new(ui.available_width(), 30.0);
            ui.allocate_ui_with_layout(size, Layout::left_to_right(Align::Center), contents);
        });
    let rect = row.response.rect;
    let rule = pane.rule(p);
    ui.painter().hline(rect.x_range(), rect.bottom() - rule.width * 0.5, rule);
}

/// Show adjoining colours in their actual positions, outside the dimmed
/// backdrop. Leave the code sample at the user's chosen font size.
pub fn pane_preview(ui: &mut Ui, sample: egui::text::LayoutJob) {
    let p = pal();
    let code = ui.fonts(|fonts| fonts.layout_job(sample));
    let height = code.size().y + 50.0;
    let (rect, _) = ui.allocate_exact_size(Vec2::new(ui.available_width(), height), Sense::hover());
    let painter = ui.painter_at(rect);
    let side = (rect.width() * 0.19).clamp(80.0, 130.0);
    let middle = rect.shrink2(Vec2::new(side, 0.0));
    let output = middle.with_min_y(middle.bottom() - 32.0);
    let editor = middle.with_max_y(output.top());
    painter.rect_filled(editor, 0.0, p.code_bg);
    painter.with_clip_rect(editor.intersect(ui.clip_rect()))
        .galley(editor.min + Vec2::new(12.0, 9.0), code, p.text);
    for (pane, ic, name, area) in [
        (Pane::Files, icon::FOLDER_OPEN, "Files", rect.with_max_x(middle.left())),
        (Pane::Results, icon::LIST_CHECKS, "Results", rect.with_min_x(middle.right())),
        (Pane::Console, icon::TERMINAL_WINDOW, "Output", output),
    ] {
        painter.rect_filled(area, 0.0, pane.body(p));
        painter.text(area.center(), egui::Align2::CENTER_CENTER, label_with_icon(ic, name), medium(13.0), p.text);
    }
    for x in [middle.left(), middle.right()] {
        painter.vline(x, rect.y_range(), stroke(2.0, p.divider));
    }
    painter.hline(output.x_range(), output.top(), Pane::Console.rule(p));
    painter.rect_stroke(rect, 0.0, stroke(1.0, p.divider));
}

/// A selection on a bright side pane needs more contrast than on the rail.
pub fn file_selection(p: &Palette) -> Color32 {
    if p.dark { p.input } else { p.selected }
}

// With show_rows, the target may be far outside the current slice of widgets.
pub fn reveal_row(ui: &egui::Ui, start: usize, target: usize, height: f32) {
    let stride = height + ui.spacing().item_spacing.y;
    let top = ui.max_rect().top() + (target as f32 - start as f32) * stride;
    let rect = egui::Rect::from_x_y_ranges(ui.max_rect().x_range(), top..=top + height);
    ui.scroll_to_rect(rect, None);
}

/// Shared active row for the project tree, outline and completion list.
/// The bar marks the current item even while another row has keyboard focus.
pub fn list_row(ui: &Ui, response: &Response, selected: bool) {
    let p = pal();
    let rect = response.rect;
    if selected {
        ui.painter().rect_filled(rect, 5.0, file_selection(p));
        ui.painter().rect_stroke(rect.shrink(0.5), 5.0, stroke(1.0, p.border_strong));
        let bar = egui::Rect::from_min_size(rect.left_top() + Vec2::new(0.0, 5.0), Vec2::new(3.0, rect.height() - 10.0));
        ui.painter().rect_filled(bar, 2.0, p.accent);
    } else if response.hovered() {
        ui.painter().rect_filled(rect, 5.0, if p.dark { p.chrome } else { p.surface_alt });
    }
    if response.has_focus() {
        interaction_outline(ui, response);
    }
}

pub fn page_frame() -> egui::Frame {
    egui::Frame::none()
        .fill(pal().bg)
        .inner_margin(Margin::symmetric(20.0, 16.0))
}

/// Card with a title row; `actions` is laid out right-aligned on the title row.
pub fn card_with_header<R>(
    ui: &mut Ui,
    header: &str,
    actions: impl FnOnce(&mut Ui),
    body: impl FnOnce(&mut Ui) -> R,
) -> R {
    card()
        .show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.horizontal(|ui| {
                ui.label(title(header));
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| actions(ui));
            });
            ui.add_space(8.0);
            body(ui)
        })
        .inner
}

pub fn hline(ui: &mut Ui) {
    let rect = ui.available_rect_before_wrap();
    let y = rect.top();
    ui.painter().hline(rect.x_range(), y, stroke(1.0, pal().border));
    ui.add_space(1.0);
}

// -------------------------------------------------------------------------------------------
// Buttons
// -------------------------------------------------------------------------------------------

fn label_with_icon(ic: &str, text: &str) -> String {
    match (ic.is_empty(), text.is_empty()) {
        (true, _) => text.to_string(),
        (false, true) => ic.to_string(),
        (false, false) => format!("{ic}  {text}"),
    }
}

/// Filled accent button for the main action of a view.
pub fn primary_button(ui: &mut Ui, ic: &str, text: &str) -> Response {
    let p = pal();
    let enabled = ui.is_enabled();
    let b = egui::Button::new(
        RichText::new(label_with_icon(ic, text))
            .font(medium(13.5))
            .color(p.on_accent),
    )
    .fill(if enabled { p.accent } else { p.border_strong })
    .stroke(Stroke::NONE)
    .rounding(Rounding::same(6.0))
    .min_size(Vec2::new(0.0, 30.0));
    let r = ui.add(b);
    if r.has_focus() {
        ui.painter().rect_stroke(r.rect.shrink(2.0), 5.0, stroke(1.5, p.on_accent));
    } else if r.hovered() && enabled {
        ui.painter().rect_stroke(r.rect.shrink(0.5), 6.0, stroke(2.0, p.accent_hover));
        ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
    }
    r
}

/// Custom fills bypass egui's default hover and focus strokes.
pub fn interaction_outline(ui: &Ui, response: &Response) {
    if response.has_focus() || response.hovered() {
        let color = if response.has_focus() { pal().accent } else { pal().border_strong };
        ui.painter().rect_stroke(response.rect.shrink(0.5), 5.0, stroke(1.5, color));
        if response.has_focus() {
            ui.painter().rect_stroke(response.rect.shrink(2.0), 4.0, stroke(1.5, pal().on_accent));
        }
    }
}

/// Standard bordered button.
pub fn button(ui: &mut Ui, ic: &str, text: &str) -> Response {
    let p = pal();
    let r = ui.add(
        egui::Button::new(RichText::new(label_with_icon(ic, text)).color(p.text))
            .fill(p.surface_alt)
            .stroke(stroke(1.0, if p.dark { p.border_strong } else { p.divider }))
            .rounding(Rounding::same(6.0))
            .min_size(Vec2::new(0.0, 28.0)),
    );
    interaction_outline(ui, &r);
    r
}

/// Destructive action button.
pub fn danger_button(ui: &mut Ui, ic: &str, text: &str) -> Response {
    let p = pal();
    let r = ui.add(
        egui::Button::new(
            RichText::new(label_with_icon(ic, text))
                .font(medium(13.5))
                .color(p.danger),
        )
        .fill(p.danger_soft)
        .stroke(stroke(1.0, p.danger.gamma_multiply(0.5)))
        .rounding(Rounding::same(6.0))
        .min_size(Vec2::new(0.0, 30.0)),
    );
    interaction_outline(ui, &r);
    r
}

/// Borderless button for toolbars.
pub fn ghost_button(ui: &mut Ui, ic: &str, text: &str) -> Response {
    let p = pal();
    let r = ui.add(
        egui::Button::new(RichText::new(label_with_icon(ic, text)).color(p.text_muted))
            .fill(Color32::TRANSPARENT)
            .stroke(Stroke::NONE)
            .rounding(Rounding::same(6.0))
            .min_size(Vec2::new(0.0, 26.0)),
    );
    interaction_outline(ui, &r);
    r
}

/// Square icon-only button with a tooltip.
pub fn icon_button(ui: &mut Ui, ic: &str, tooltip: &str) -> Response {
    let p = pal();
    let r = ui.add(
        egui::Button::new(RichText::new(ic).size(16.0).color(p.text_muted))
            .fill(Color32::TRANSPARENT)
            .stroke(Stroke::NONE)
            .rounding(Rounding::same(6.0))
            .min_size(Vec2::new(28.0, 28.0)),
    )
    .on_hover_text(tooltip);
    interaction_outline(ui, &r);
    r
}

/// Icon button that shows a pressed state.
pub fn icon_toggle(ui: &mut Ui, on: &mut bool, ic: &str, tooltip: &str) -> Response {
    toggle_button(ui, on, ic, "", tooltip)
}

pub fn toggle_button(ui: &mut Ui, on: &mut bool, ic: &str, label: &str, tooltip: &str) -> Response {
    let p = pal();
    let mut r = ui
        .add(
            egui::Button::new(
                RichText::new(label_with_icon(ic, label))
                    .size(if label.is_empty() { 16.0 } else { 13.0 })
                    .color(if *on { p.accent_hover } else { p.text_muted }),
            )
            .fill(if *on { p.selected } else { Color32::TRANSPARENT })
            .stroke(if *on { stroke(1.0, p.accent) } else { Stroke::NONE })
            .rounding(Rounding::same(6.0))
            .min_size(Vec2::new(28.0, 28.0)),
        )
        .on_hover_text(tooltip);
    r.widget_info(|| egui::WidgetInfo::selected(egui::WidgetType::Checkbox, ui.is_enabled(), *on, if label.is_empty() { tooltip } else { label }));
    interaction_outline(ui, &r);
    if r.clicked() {
        *on = !*on;
        r.mark_changed();
    }
    r
}

/// Segmented control; returns true when the selection changed.
pub fn segmented<T: PartialEq + Copy>(ui: &mut Ui, value: &mut T, options: &[(T, &str)]) -> bool {
    let p = pal();
    let mut changed = false;
    egui::Frame::none()
        .fill(p.input)
        .stroke(stroke(1.0, p.border))
        .rounding(Rounding::same(7.0))
        .inner_margin(Margin::same(2.0))
        .show(ui, |ui| {
            ui.spacing_mut().item_spacing.x = 2.0;
            ui.horizontal(|ui| {
                for (v, label) in options {
                    let sel = *value == *v;
                    let b = egui::Button::new(RichText::new(*label).size(12.5).color(if sel {
                        p.on_accent
                    } else {
                        p.text_muted
                    }))
                    .fill(if sel { p.accent } else { Color32::TRANSPARENT })
                    .stroke(if sel {
                        stroke(1.0, p.accent)
                    } else {
                        Stroke::NONE
                    })
                    .rounding(Rounding::same(5.0))
                    .min_size(Vec2::new(0.0, 24.0));
                    let r = ui.add(b);
                    r.widget_info(|| egui::WidgetInfo::selected(egui::WidgetType::SelectableLabel, ui.is_enabled(), sel, *label));
                    interaction_outline(ui, &r);
                    if r.clicked() && !sel {
                        *value = *v;
                        changed = true;
                    }
                }
            });
        });
    changed
}

/// Underlined tab strip. Returns true when the selection changed.
pub fn tabs<T: PartialEq + Copy>(ui: &mut Ui, value: &mut T, options: &[(T, &str)]) -> bool {
    tabs_with_fill(ui, value, options, file_selection(pal()))
}

pub fn tabs_with_fill<T: PartialEq + Copy>(ui: &mut Ui, value: &mut T, options: &[(T, &str)], selected: Color32) -> bool {
    let p = pal();
    let mut changed = false;
    ui.horizontal(|ui| {
        ui.spacing_mut().item_spacing.x = 18.0;
        for (v, label) in options {
            let sel = *value == *v;
            let galley = ui.painter().layout_no_wrap(
                label.to_string(),
                if sel { medium(13.5) } else { FontId::proportional(13.5) },
                if sel { p.text } else { p.text_muted },
            );
            let size = Vec2::new(galley.size().x, galley.size().y + 12.0);
            let (id, rect) = ui.allocate_space(size);
            let hit = rect.expand2(Vec2::new(5.0, 0.0));
            let resp = ui.interact(hit, id, Sense::click());
            resp.widget_info(|| egui::WidgetInfo::selected(egui::WidgetType::SelectableLabel, ui.is_enabled(), sel, *label));
            let col = if sel || resp.hovered() || resp.has_focus() { p.text } else { p.text_muted };
            if sel {
                ui.painter().rect_filled(hit, 4.0, selected);
            }
            if resp.has_focus() {
                ui.painter().rect_stroke(hit.shrink(0.75), 4.0, stroke(1.5, p.accent));
            } else if resp.hovered() && !sel {
                ui.painter().rect_filled(hit, 4.0, if p.dark { p.chrome } else { p.surface_alt });
            }
            ui.painter().galley_with_override_text_color(
                egui::pos2(rect.left(), rect.top() + 4.0),
                galley,
                col,
            );
            if sel {
                ui.painter().line_segment(
                    [
                        egui::pos2(rect.left(), rect.bottom() - 1.0),
                        egui::pos2(rect.right(), rect.bottom() - 1.0),
                    ],
                    stroke(2.0, p.accent),
                );
            }
            if resp.hovered() {
                ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
            }
            if resp.clicked() && !sel {
                *value = *v;
                changed = true;
            }
        }
    });
    changed
}

/// Single-line text field with a leading magnifier icon.
pub fn search_field(ui: &mut Ui, text: &mut String, hint: &str, width: f32) -> Response {
    let p = pal();
    let field = egui::Frame::none()
        .fill(p.input)
        .stroke(stroke(1.0, p.divider))
        .rounding(Rounding::same(6.0))
        .inner_margin(Margin::symmetric(8.0, 3.0))
        .show(ui, |ui| {
            ui.horizontal(|ui| {
                ui.label(RichText::new(icon::MAGNIFYING_GLASS).color(p.text_faint));
                // Keep the field's outer width fixed when the clear button appears.
                let clearable = !text.is_empty() && width >= 54.0;
                let inset = if clearable { 20.0 + ui.spacing().item_spacing.x } else { 0.0 };
                let mut edit = ui.add(
                    egui::TextEdit::singleline(text)
                        .hint_text(hint)
                        .frame(false)
                        .desired_width(width - inset),
                );
                if clearable {
                    let clear = ui.add_sized(
                        [20.0, 20.0],
                        egui::Button::new(RichText::new(icon::X).size(13.0).color(p.text_muted)).frame(false),
                    ).on_hover_text("Clear search");
                    interaction_outline(ui, &clear);
                    if clear.clicked() {
                        text.clear();
                        edit.mark_changed();
                        edit.request_focus();
                    }
                }
                edit
            })
            .inner
        });
    if field.inner.has_focus() {
        ui.painter().rect_stroke(field.response.rect, 6.0, stroke(1.5, p.accent));
    }
    field.inner
}

// -------------------------------------------------------------------------------------------
// Status
// -------------------------------------------------------------------------------------------

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Status {
    Pass,
    Fail,
    Warn,
    Running,
    Pending,
    Skipped,
    Info,
}

impl Status {
    pub fn color(self) -> Color32 {
        let p = pal();
        match self {
            Status::Pass => p.success,
            Status::Fail => p.danger,
            Status::Warn => p.warning,
            Status::Running => p.accent,
            Status::Info => p.info,
            Status::Pending | Status::Skipped => p.text_faint,
        }
    }

    pub fn soft(self) -> Color32 {
        let p = pal();
        match self {
            Status::Pass => p.success_soft,
            Status::Fail => p.danger_soft,
            Status::Warn => p.warning_soft,
            Status::Running => p.accent_soft,
            Status::Info => p.info_soft,
            Status::Pending | Status::Skipped => p.neutral_soft,
        }
    }

    pub fn icon(self) -> &'static str {
        match self {
            Status::Pass => icon::CHECK_CIRCLE,
            Status::Fail => icon::X_CIRCLE,
            Status::Warn => icon::WARNING,
            Status::Running => icon::SPINNER_GAP,
            Status::Info => icon::INFO,
            Status::Pending => icon::CIRCLE,
            Status::Skipped => icon::MINUS,
        }
    }
}

// A translucent tint changes contrast with the pane behind a small label.
// Mix against a fixed, opaque base so tags stay legible on striped rows too.
fn badge_fill(p: &Palette, ink: Color32) -> Color32 {
    if p.dark {
        p.code_bg.lerp_to_gamma(ink, 0.18)
    } else {
        p.panel.lerp_to_gamma(ink, 0.065)
    }
}

/// A list box with a search field above its choices. `choices` draws the ones that match `query`.
/// Typing works as soon as the list opens, and each search starts with the full list.
pub fn search_combo(
    ui: &mut Ui,
    id_salt: &str,
    size: Vec2,
    selected: &str,
    query: &mut String,
    hint: &str,
    choices: impl FnOnce(&mut Ui, &str),
) {
    let popup = ui.make_persistent_id(egui::Id::new(id_salt)).with("popup");
    let was_open = ui.memory(|m| m.is_popup_open(popup));
    let mut keep_open = false;
    let list = egui::ComboBox::from_id_salt(id_salt).width(size.x).height(size.y).selected_text(selected);
    list.show_ui(ui, |ui| {
        let field = ui.add(egui::TextEdit::singleline(query).hint_text(hint).desired_width(ui.available_width()));
        if !was_open {
            field.request_focus();
        }
        if field.changed() {
            ui.scroll_to_rect(field.rect, Some(Align::Min));
        }
        keep_open = field.clicked();
        choices(ui, query);
    });
    // egui closes the list after every click, also after a click in the search field.
    if keep_open {
        ui.memory_mut(|m| m.open_popup(popup));
    }
    if was_open && !ui.memory(|m| m.is_popup_open(popup)) {
        query.clear();
    }
}

/// Pill-shaped status chip: icon + text on a tinted background.
pub fn status_chip(ui: &mut Ui, status: Status, text: &str) -> Response {
    let c = status.color();
    egui::Frame::none()
        .fill(badge_fill(pal(), c))
        .rounding(Rounding::same(10.0))
        .inner_margin(Margin::symmetric(8.0, 2.0))
        .show(ui, |ui| {
            ui.spacing_mut().item_spacing.x = 5.0;
            ui.horizontal(|ui| {
                ui.label(RichText::new(status.icon()).size(12.5).color(c));
                ui.label(RichText::new(text).font(medium(12.0)).color(c));
            });
        })
        .response
}

/// Compact label for a cell type or timing step.
pub fn tag(ui: &mut Ui, text: &str, color: Color32) -> Response {
    egui::Frame::none()
        .fill(badge_fill(pal(), color))
        .rounding(Rounding::same(4.0))
        .inner_margin(Margin::symmetric(6.0, 1.0))
        .show(ui, |ui| {
            ui.label(RichText::new(text).font(medium(11.5)).color(color));
        })
        .response
}

pub fn dot(ui: &mut Ui, color: Color32, radius: f32) {
    let (rect, _) = ui.allocate_exact_size(Vec2::splat(radius * 2.0 + 2.0), Sense::hover());
    ui.painter().circle_filled(rect.center(), radius, color);
}

/// Animated spinner in the accent colour.
pub fn spinner(ui: &mut Ui, size: f32) {
    ui.add(egui::Spinner::new().size(size).color(pal().accent));
}

/// Horizontal progress bar.
pub fn bar(ui: &mut Ui, frac: f32, color: Color32, width: f32, height: f32) -> Response {
    let (rect, resp) = ui.allocate_exact_size(Vec2::new(width, height), Sense::hover());
    let p = pal();
    let r = Rounding::same(height / 2.0);
    ui.painter().rect_filled(rect, r, if p.dark { p.input } else { p.border });
    let f = frac.clamp(0.0, 1.0);
    if f > 0.0 {
        let mut fill = rect;
        fill.set_width((rect.width() * f).max(height));
        ui.painter().rect_filled(fill, r, color);
    }
    resp
}

/// Big number tile: label on top, value + unit, optional caption below.
pub fn metric(ui: &mut Ui, label: &str, value: &str, unit: &str, caption: &str, accent: Color32) {
    let p = pal();
    ui.vertical(|ui| {
        ui.spacing_mut().item_spacing.y = 2.0;
        ui.label(RichText::new(label).size(12.0).color(p.text_muted));
        ui.horizontal(|ui| {
            ui.spacing_mut().item_spacing.x = 4.0;
            ui.label(RichText::new(value).font(semibold(24.0)).color(accent));
            if !unit.is_empty() {
                ui.label(RichText::new(unit).size(13.0).color(p.text_muted));
            }
        });
        if !caption.is_empty() {
            ui.label(RichText::new(caption).size(11.5).color(p.text_faint));
        }
    });
}

/// Centered placeholder for empty views. Returns true if the action button was clicked.
pub fn empty_state(ui: &mut Ui, ic: &str, heading: &str, body: &str, action: Option<(&str, &str)>) -> bool {
    let p = pal();
    let mut clicked = false;
    ui.vertical_centered(|ui| {
        ui.add_space((ui.available_height() * 0.28).clamp(24.0, 180.0));
        ui.label(RichText::new(ic).size(40.0).color(p.text_faint));
        ui.add_space(10.0);
        ui.label(RichText::new(heading).font(semibold(16.0)).color(p.text));
        ui.add_space(4.0);
        ui.label(RichText::new(body).color(p.text_muted));
        if let Some((aic, atext)) = action {
            ui.add_space(14.0);
            clicked = primary_button(ui, aic, atext).clicked();
        }
    });
    clicked
}

/// Two-column key/value row inside a `Grid`.
pub fn kv_row(ui: &mut Ui, key: &str, value: impl Into<egui::WidgetText>) {
    ui.label(RichText::new(key).color(pal().text_muted));
    ui.label(value);
    ui.end_row();
}

pub fn family_color(flow: &str) -> Color32 {
    let p = pal();
    match flow {
        "ice40" => p.cat_clock,
        "ecp5" => p.cat_logic,
        "machxo2" | "machxo" => p.cat_bram,
        "nexus" => p.cat_io,
        _ => p.cat_other,
    }
}

pub fn family_label(flow: &str) -> &'static str {
    match flow {
        "ice40" => "iCE40",
        "ecp5" => "ECP5",
        "machxo2" | "machxo" => "MachXO",
        "nexus" => "Nexus",
        "artix7" => "Artix-7",
        "spartan7" => "Spartan-7",
        "gowin" => "Gowin",
        "cyclonev" => "Cyclone V",
        "gatemate" => "GateMate",
        "synth" => "Synthesis only",
        "kintex7" => "Kintex-7",
        "zynq7" => "Zynq-7000 PL",
        _ => "Other",
    }
}

// -------------------------------------------------------------------------------------------
// Toasts
// -------------------------------------------------------------------------------------------

struct Toast {
    status: Status,
    text: String,
    born: Instant,
}

/// Transient notifications shown in the bottom-right corner.
#[derive(Default)]
pub struct Toasts {
    items: Vec<Toast>,
}

impl Toasts {
    pub fn push(&mut self, status: Status, text: impl Into<String>) {
        self.items.push(Toast {
            status,
            text: text.into(),
            born: Instant::now(),
        });
        if self.items.len() > 4 {
            self.items.remove(0);
        }
    }

    pub fn success(&mut self, text: impl Into<String>) {
        self.push(Status::Pass, text);
    }

    pub fn error(&mut self, text: impl Into<String>) {
        self.push(Status::Fail, text);
    }

    pub fn info(&mut self, text: impl Into<String>) {
        self.push(Status::Info, text);
    }

    pub fn show(&mut self, ctx: &egui::Context) {
        let life = Duration::from_millis(4200);
        self.items.retain(|t| t.born.elapsed() < life);
        if self.items.is_empty() {
            return;
        }
        let p = pal();
        egui::Area::new(egui::Id::new("toasts"))
            .anchor(egui::Align2::RIGHT_BOTTOM, Vec2::new(-16.0, -40.0))
            .order(egui::Order::Foreground)
            .interactable(false)
            .show(ctx, |ui| {
                for t in &self.items {
                    egui::Frame::none()
                        .fill(p.elevated)
                        .stroke(stroke(1.0, p.border_strong))
                        .rounding(Rounding::same(8.0))
                        .shadow(ctx.style().visuals.popup_shadow)
                        .inner_margin(Margin::symmetric(12.0, 9.0))
                        .show(ui, |ui| {
                            ui.set_max_width(380.0);
                            ui.horizontal(|ui| {
                                ui.label(RichText::new(t.status.icon()).size(15.0).color(t.status.color()));
                                ui.add(egui::Label::new(RichText::new(&t.text).color(p.text)).wrap());
                            });
                        });
                    ui.add_space(6.0);
                }
            });
        ctx.request_repaint_after(Duration::from_millis(250));
    }
}

/// Format a byte count for humans.
pub fn human_bytes(n: u64) -> String {
    let f = n as f64;
    if f >= 1024.0 * 1024.0 {
        format!("{:.1} MB", f / 1024.0 / 1024.0)
    } else if f >= 1024.0 {
        format!("{:.1} KB", f / 1024.0)
    } else {
        format!("{n} B")
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn contrast(a: Color32, b: Color32) -> f32 {
        fn luminance(c: Color32) -> f32 {
            assert_eq!(c.a(), 255);
            let linear = |byte: u8| {
                let v = f32::from(byte) / 255.0;
                if v <= 0.04045 { v / 12.92 } else { ((v + 0.055) / 1.055).powf(2.4) }
            };
            0.2126 * linear(c.r()) + 0.7152 * linear(c.g()) + 0.0722 * linear(c.b())
        }
        let (a, b) = (luminance(a), luminance(b));
        (a.max(b) + 0.05) / (a.min(b) + 0.05)
    }

    #[test]
    fn dark_panes_keep_a_neutral_base() {
        for p in [DARK, STANDARD_DARK] {
            for color in [p.panel, p.inspector, p.console, p.rail, p.bg, p.chrome, p.surface, p.elevated] {
                let rgb = [color.r(), color.g(), color.b()];
                assert!(rgb.iter().max().unwrap() - rgb.iter().min().unwrap() <= 22, "{color:?}");
            }
        }
    }

    #[test]
    fn dark_workspace_surfaces_stay_distinct() {
        let p = DARK;
        // Separate major regions even when a user cannot see a one-pixel rule.
        assert!(contrast(p.panel, p.code_bg) >= 3.25);
        assert!(contrast(p.console, p.code_bg) >= 1.8);
        assert!(contrast(p.panel, p.console) >= 1.75);
        assert!(contrast(p.divider, p.console) >= 3.0);
        assert!(contrast(p.panel, p.rail) >= 1.90);
        assert!(contrast(p.panel, p.bg) >= 2.0);
        assert!(contrast(p.bg, p.rail) >= 1.22);
        assert!(contrast(p.bg, p.code_bg) >= 1.20);
        assert!(contrast(p.chrome, p.code_bg) >= 1.35);
        assert!(contrast(p.panel, p.chrome) >= 1.75);
        assert!(contrast(p.panel, file_selection(&p)) >= 1.70);
        assert!(contrast(p.accent, file_selection(&p)) >= 4.5);
        assert!(contrast(p.surface, p.bg) >= 1.40);
        assert!(contrast(p.divider, p.panel) >= 4.5);
        assert!(contrast(p.panel, p.inspector) >= 1.30);
        assert!(contrast(p.inspector, p.code_bg) >= 2.5);
        assert!(contrast(p.inspector, p.input) >= 1.80);
        assert!(contrast(p.inspector, p.console) >= 1.35);
        assert!(contrast(p.inspector, p.bg) >= 1.60);
        assert!(contrast(p.selected, p.rail) >= 2.0);
        let edge = visuals(&p).widgets.noninteractive.bg_stroke;
        assert!(edge.width >= 1.0 && contrast(edge.color, p.panel) >= 3.0);
    }

    #[test]
    fn pane_rules_and_active_editor_tabs_stand_out() {
        for p in [DARK, STANDARD_DARK] {
            for pane in [Pane::Files, Pane::Results, Pane::Console] {
                let rule = pane.rule(&p);
                assert!(rule.width >= 2.0);
                assert!(contrast(rule.color, pane.header(&p)) >= 4.5);
                assert!(contrast(rule.color, pane.body(&p)) >= 4.5);
                assert!(contrast(p.text, pane.header(&p)) >= 7.0);
            }
            assert!(contrast(p.accent_hover, p.chrome) >= 7.0);
            for fg in [LIGHT.text, LIGHT.text_muted, LIGHT.text_faint, LIGHT.danger] {
                assert!(contrast(fg, p.accent_hover) >= 4.5);
            }
            for fg in [LIGHT.cat_logic, LIGHT.cat_ff, LIGHT.cat_io, LIGHT.cat_bram,
                       LIGHT.cat_dsp, LIGHT.cat_clock, LIGHT.cat_other] {
                assert!(contrast(fg, p.accent_hover) >= 3.0);
            }
        }
    }

    #[test]
    fn high_contrast_increases_separation_on_all_major_dark_panes() {
        for surface in [|p: Palette| p.panel, |p: Palette| p.console, |p: Palette| p.inspector] {
            assert!(contrast(surface(DARK), DARK.code_bg) >
                contrast(surface(STANDARD_DARK), STANDARD_DARK.code_bg));
        }
        for p in [DARK, STANDARD_DARK] {
            for background in [p.panel, p.inspector, p.console, p.chrome, p.code_bg] {
                assert!(contrast(p.divider, background) >= 3.0);
            }
        }
    }

    #[test]
    fn text_and_syntax_contrast_in_all_palettes() {
        for p in [DARK, STANDARD_DARK, LIGHT] {
            let backgrounds = [p.bg, p.rail, p.chrome, p.console, p.panel, p.inspector, p.surface, p.surface_alt, p.elevated, p.input, p.code_bg];
            for bg in backgrounds {
                for fg in [p.text, p.text_muted, p.text_faint, p.accent, p.info, p.success, p.warning, p.danger] {
                    assert!(contrast(fg, bg) >= 4.5, "{fg:?} on {bg:?}");
                }
            }
            for fg in [p.cat_logic, p.cat_ff, p.cat_io, p.cat_clock, p.cat_bram, p.cat_dsp, p.cat_other] {
                for bg in [p.code_bg, p.panel, p.inspector, p.surface, p.elevated, p.selected, file_selection(&p)] {
                    assert!(contrast(fg, bg) >= 4.5, "syntax or pin label {fg:?} on {bg:?}");
                }
            }
            // Chip-view lines and their outlines must remain distinguishable on any tile.
            assert!(contrast(p.critical_path, p.code_bg) >= 7.0);
            assert!(contrast(p.critical_path, p.panel) >= 4.5);
            assert!(contrast(p.divider, p.bg) >= 3.0);
            assert!(contrast(p.divider, p.surface) >= 3.0);
            assert!(contrast(p.text, p.selected) >= 4.5);
            assert!(contrast(p.accent, p.selected) >= 3.0);
            assert!(contrast(p.on_accent, p.accent) >= 4.5);
        }
    }

    #[test]
    fn small_status_and_cell_labels_keep_contrast_on_every_pane() {
        for p in [DARK, STANDARD_DARK, LIGHT] {
            for ink in [
                p.success, p.danger, p.warning, p.accent, p.info, p.text_faint, p.cat_logic, p.cat_ff,
                p.cat_io, p.cat_bram, p.cat_dsp, p.cat_clock, p.cat_other,
            ] {
                let fill = badge_fill(&p, ink);
                assert_eq!(fill.a(), 255);
                assert!(contrast(ink, fill) >= 4.5, "badge {ink:?} on {fill:?}");
            }
        }
    }

    #[test]
    fn waveform_values_and_cursor_labels_are_legible() {
        for p in [DARK, STANDARD_DARK, LIGHT] {
            for fg in [p.wave_bit, p.wave_bus, p.wave_x, p.wave_z, p.cursor_a, p.cursor_b] {
                for bg in [p.rail, p.chrome, p.panel, p.inspector, p.bg, p.code_bg, p.selected] {
                    assert!(contrast(fg, bg) >= 4.5, "waveform {fg:?} on {bg:?}");
                }
            }
        }
    }

    #[test]
    fn human_bytes_formats() {
        assert_eq!(human_bytes(512), "512 B");
        assert_eq!(human_bytes(2048), "2.0 KB");
        assert_eq!(human_bytes(3 * 1024 * 1024), "3.0 MB");
    }

    #[test]
    fn soft_colors_are_translucent() {
        assert!(DARK.accent_soft.a() < 255);
        assert!(LIGHT.success_soft.a() < 255);
    }
}

/// Typed stroke constructor (avoids float-literal inference ambiguity).
pub fn stroke(width: f32, color: Color32) -> Stroke {
    Stroke::new(width, color)
}

// -------------------------------------------------------------------------------------------
// Modal dialogs
// -------------------------------------------------------------------------------------------

/// Centered modal dialog with a dimmed backdrop that blocks interaction with the window
/// behind it. Esc or the close button set `*open = false`. Returns the body's result while open.
pub fn modal<R>(
    ctx: &egui::Context,
    id: &str,
    heading: &str,
    width: f32,
    open: &mut bool,
    body: impl FnOnce(&mut Ui) -> R,
) -> Option<R> {
    if !*open {
        return None;
    }
    let p = pal();
    let screen = ctx.screen_rect();
    let width = width.min((screen.width() - 72.0).max(280.0));
    egui::Area::new(egui::Id::new((id, "backdrop")))
        .order(egui::Order::Middle)
        .fixed_pos(screen.min)
        .interactable(true)
        .show(ctx, |ui| {
            let (rect, _) = ui.allocate_exact_size(screen.size(), Sense::click_and_drag());
            ui.painter().rect_filled(
                rect,
                Rounding::ZERO,
                Color32::from_black_alpha(if p.dark { 150 } else { 90 }),
            );
        });
    let wid = egui::Id::new(id);
    let mut result = None;
    let mut close = false;
    egui::Window::new(heading)
        .id(wid)
        .title_bar(false)
        .collapsible(false)
        .resizable(false)
        .min_width(width)
        .max_width(width)
        .default_height((screen.height() - 80.0).max(180.0))
        .anchor(egui::Align2::CENTER_CENTER, Vec2::ZERO)
        .frame(
            egui::Frame::window(&ctx.style())
                .fill(p.elevated)
                .stroke(stroke(1.0, p.border))
                .rounding(Rounding::same(12.0))
                .inner_margin(Margin::same(20.0)),
        )
        .show(ctx, |ui| {
            ui.set_width(width);
            ui.horizontal(|ui| {
                ui.label(RichText::new(heading).font(semibold(17.0)).color(p.text));
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if icon_button(ui, icon::X, "Close").clicked() {
                        close = true;
                    }
                });
            });
            ui.add_space(12.0);
            result = Some(egui::ScrollArea::both()
                .id_salt((id, "body"))
                .max_height((screen.height() - 132.0).max(120.0))
                .auto_shrink([false, true])
                .show(ui, |ui| {
                    // A vertical scrollbar must not force a horizontal one as well.
                    ui.set_width(width.min(ui.available_width()));
                    body(ui)
                }).inner);
        });
    ctx.move_to_top(egui::LayerId::new(egui::Order::Middle, wid));
    if close || ctx.input(|i| i.key_pressed(egui::Key::Escape)) {
        *open = false;
    }
    result
}

/// Right-aligned dialog footer with buttons laid out by `f` (add the primary button first).
pub fn dialog_footer(ui: &mut Ui, f: impl FnOnce(&mut Ui)) {
    ui.add_space(16.0);
    hline(ui);
    ui.add_space(12.0);
    // one row: a plain right-to-left layout would centre the buttons in all the height left in the window
    ui.allocate_ui_with_layout(Vec2::new(ui.available_width(), 30.0), Layout::right_to_left(Align::Center), f);
}
