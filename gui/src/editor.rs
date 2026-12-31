// SPDX-License-Identifier: MPL-2.0
//! HDL source editor: tabs, syntax highlighting, find & replace, outline, go-to, autocomplete
//! and testbench generation.
//!
//! Buffers are always LF-normalised in memory; files that used CRLF (or a UTF-8 BOM) are written
//! back in their original form on save. Syntax colours follow the application theme
//! (`theme::pal()`), so dark and light modes are both readable.

use crate::theme::{self, icon, pal};
use crate::widgets::pressed_with;
use eframe::egui;
use egui::{
    text::{CCursor, CCursorRange, LayoutJob, LayoutSection},
    Align, Color32, FontId, Galley, Layout, Margin, Pos2, Rect, RichText, Rounding, Sense, Shape,
    TextFormat, UiBuilder, Vec2,
};
use std::collections::{BTreeSet, HashMap};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;

#[derive(Clone, Copy, PartialEq, Eq, Debug, Hash)]
pub enum Lang {
    Verilog,
    SystemVerilog,
    Vhdl,
    Pcf,
    Lpf,
    Pdc,
    Xdc,
    Cst,
    Sdc,
    Tcl,
    Makefile,
    Json,
    Hex,
    Config,
    Plain,
}

impl Lang {
    pub fn from_name(name: &str) -> Self {
        let lower = name.to_lowercase();
        if lower == "makefile" || lower.ends_with(".mk") {
            Lang::Makefile
        } else if lower.ends_with(".sv") || lower.ends_with(".svh") {
            Lang::SystemVerilog
        } else if lower.ends_with(".v") || lower.ends_with(".vh") {
            Lang::Verilog
        } else if lower.ends_with(".vhd") || lower.ends_with(".vhdl") {
            Lang::Vhdl
        } else if lower.ends_with(".pcf") {
            Lang::Pcf
        } else if lower.ends_with(".lpf") {
            Lang::Lpf
        } else if lower.ends_with(".cst") {
            Lang::Cst
        } else if lower.ends_with(".xdc") {
            Lang::Xdc
        } else if lower.ends_with(".pdc") {
            Lang::Pdc
        } else if lower.ends_with(".sdc") {
            Lang::Sdc
        } else if lower.ends_with(".tcl") || lower.ends_with(".qsf") {
            Lang::Tcl
        } else if lower.ends_with(".json") {
            Lang::Json
        } else if lower.ends_with(".hex") || lower.ends_with(".mem") || lower.ends_with(".mif") {
            Lang::Hex
        } else if lower.ends_with(".cfg") || lower.ends_with(".ini") || lower.ends_with(".toml") {
            Lang::Config
        } else {
            Lang::Plain
        }
    }

    /// Short, user-facing language name.
    pub fn label(self) -> &'static str {
        match self {
            Lang::Verilog => "Verilog",
            Lang::SystemVerilog => "SystemVerilog",
            Lang::Vhdl => "VHDL",
            Lang::Pcf => "PCF",
            Lang::Lpf => "LPF",
            Lang::Pdc => "PDC",
            Lang::Xdc => "XDC",
            Lang::Cst => "CST",
            Lang::Sdc => "SDC",
            Lang::Tcl => "Tcl",
            Lang::Makefile => "Makefile",
            Lang::Json => "JSON",
            Lang::Hex => "Memory",
            Lang::Config => "Config",
            Lang::Plain => "Plain text",
        }
    }

    /// Category colour used for the small language dot on tabs.
    pub fn badge_color(self) -> Color32 {
        self.badge_on(pal())
    }

    fn badge_on(self, p: &theme::Palette) -> Color32 {
        match self {
            Lang::Verilog => p.cat_logic,
            Lang::SystemVerilog => p.cat_bram,
            Lang::Vhdl => p.cat_dsp,
            Lang::Pcf | Lang::Lpf | Lang::Pdc | Lang::Xdc | Lang::Cst | Lang::Sdc => p.cat_ff,
            Lang::Tcl | Lang::Makefile => p.cat_io,
            Lang::Json | Lang::Hex => p.cat_clock,
            Lang::Config | Lang::Plain => p.cat_other,
        }
    }

    pub fn comment_prefix(self) -> &'static str {
        match self {
            Lang::Verilog | Lang::SystemVerilog => "// ",
            Lang::Vhdl => "-- ",
            Lang::Pcf | Lang::Lpf | Lang::Pdc | Lang::Xdc | Lang::Cst | Lang::Sdc | Lang::Tcl | Lang::Makefile | Lang::Config => "# ",
            Lang::Json | Lang::Hex | Lang::Plain => "// ",
        }
    }

    pub fn is_hdl(self) -> bool {
        matches!(self, Lang::Verilog | Lang::SystemVerilog | Lang::Vhdl)
    }
}

/// Kept for settings compatibility. Syntax colours now always follow the application theme, so
/// there is a single variant and no picker.
#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
pub enum EditorTheme {
    #[default]
    App,
}

impl EditorTheme {
    pub const ALL: [EditorTheme; 1] = [EditorTheme::App];

    pub fn name(self) -> &'static str {
        "App theme"
    }

    pub fn from_name(_name: &str) -> Self {
        EditorTheme::App
    }
}

/// Syntax colours derived from the active application palette.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct SyntaxColors {
    pub text: Color32,
    pub keyword: Color32,
    pub ty: Color32,
    pub number: Color32,
    pub string: Color32,
    pub comment: Color32,
    pub macro_sys: Color32,
    pub prim: Color32,
    pub punct: Color32,
}

impl SyntaxColors {
    pub fn current() -> Self {
        let p = pal();
        Self {
            text: p.text,
            keyword: p.cat_bram,
            ty: p.cat_clock,
            number: p.cat_io,
            string: p.cat_ff,
            comment: p.text_faint,
            macro_sys: p.cat_dsp,
            prim: p.cat_logic,
            punct: p.text_muted,
        }
    }
}

#[derive(Clone, Debug)]
pub struct Diagnostic {
    pub file: String,
    pub line: usize,
    pub col: usize,
    pub is_error: bool,
    pub message: String,
}

#[derive(Clone, Debug)]
pub struct OutlineSymbol {
    pub kind: &'static str,
    pub name: String,
    pub line: usize,
    /// Zero-based character column used by the editor's selection API.
    pub col: usize,
}

impl OutlineSymbol {
    fn columns(&self) -> (usize, usize) {
        (self.col, self.col + self.name.chars().count())
    }
}

fn current_symbol(symbols: &[OutlineSymbol], line: usize, col: usize) -> Option<usize> {
    let first = symbols.partition_point(|s| s.line < line);
    if symbols.get(first)?.line != line {
        return None;
    }
    let count = symbols[first..].partition_point(|s| s.line == line && s.col <= col);
    Some(first + count.saturating_sub(1))
}

#[derive(Clone, Debug)]
pub struct CompletionItem {
    pub label: String,
    pub insert: String,
    pub kind: &'static str, // "KW", "SNIP", "SIG", "PRIM", "SYS", "DIR"
    pub detail: String,
}

pub const STARTER_VERILOG: &str = r#"module counter (
    input  wire       clk,
    input  wire       rst,
    output reg  [7:0] q
);
    always @(posedge clk) begin
        if (rst)
            q <= 8'd0;
        else
            q <= q + 8'd1;
    end
endmodule
"#;

pub const STARTER_SV: &str = r#"module counter_sv #(
    parameter int WIDTH = 8
) (
    input  logic             clk,
    input  logic             rst,
    output logic [WIDTH-1:0] q
);
    always_ff @(posedge clk) begin
        if (rst)
            q <= '0;
        else
            q <= q + 1'b1;
    end
endmodule
"#;

pub const STARTER_VHDL: &str = r#"library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity counter_vhdl is
    port (
        clk : in  std_logic;
        rst : in  std_logic;
        q   : out std_logic_vector(7 downto 0)
    );
end entity counter_vhdl;

architecture rtl of counter_vhdl is
    signal cnt : unsigned(7 downto 0) := (others => '0');
begin
    process (clk)
    begin
        if rising_edge(clk) then
            if rst = '1' then
                cnt <= (others => '0');
            else
                cnt <= cnt + 1;
            end if;
        end if;
    end process;

    q <= std_logic_vector(cnt);
end architecture rtl;
"#;

pub const STARTER_TB_VERILOG: &str = r#"`timescale 1ns/1ps

module tb_counter;
    reg        clk = 1'b0;
    reg        rst = 1'b1;
    wire [7:0] q;

    always #10 clk = ~clk; // 50 MHz

    counter dut (
        .clk (clk),
        .rst (rst),
        .q   (q)
    );

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, tb_counter);
        repeat (4) @(posedge clk);
        rst = 1'b0;
        repeat (64) @(posedge clk);
        $display("PASS: final q = 0x%02x", q);
        $finish;
    end
endmodule
"#;

pub const STARTER_TB_VHDL: &str = r#"library ieee;
use ieee.std_logic_1164.all;

entity tb_counter_vhdl is
end entity tb_counter_vhdl;

architecture sim of tb_counter_vhdl is
    signal clk : std_logic := '0';
    signal rst : std_logic := '1';
    signal q   : std_logic_vector(7 downto 0);
begin
    clk <= not clk after 10 ns;

    dut : entity work.counter_vhdl
        port map (
            clk => clk,
            rst => rst,
            q   => q
        );

    stim : process
    begin
        wait for 50 ns;
        rst <= '0';
        wait for 1200 ns;
        report "PASS: VHDL simulation finished";
        std.env.stop;
    end process;
end architecture sim;
"#;

// =========================================================================
// Tabs
// =========================================================================

static NEXT_TAB_ID: AtomicU64 = AtomicU64::new(1);

fn next_tab_id() -> u64 {
    NEXT_TAB_ID.fetch_add(1, Ordering::Relaxed)
}

#[derive(Clone, Debug)]
pub struct EditorTab {
    pub name: String,
    pub path: Option<PathBuf>,
    /// LF-normalised text.
    pub content: String,
    pub dirty: bool,
    pub lang: Lang,
    pub read_only: bool,
    /// Stable identity for widget state (undo history, caret, scroll). Never reused.
    pub id: u64,
    /// The file used CRLF line endings; they are restored on save.
    pub crlf: bool,
    /// The file started with a UTF-8 byte-order mark; it is restored on save.
    pub bom: bool,
    /// Why the tab is read-only (for example "not valid UTF-8"). Shown as a banner.
    pub notice: Option<String>,
    /// The file could not be read at all. The buffer is empty and is never saved or built.
    pub unreadable: bool,
    /// Fingerprint `(byte_len, fnv1a_64)` of the raw disk bytes when loaded or last saved, used to
    /// detect concurrent external edits before merging into a dirty buffer.
    pub disk_fingerprint: Option<(usize, u64)>,
}

/// Content fingerprint `(byte_len, fnv1a_64)` of raw disk bytes used to detect concurrent external
/// modifications reliably even within sub-second filesystem mtime granularity.
pub fn bytes_fingerprint(bytes: &[u8]) -> (usize, u64) {
    let mut h: u64 = 0xcbf2_9ce4_8422_2325;
    for &b in bytes {
        h ^= u64::from(b);
        h = h.wrapping_mul(0x0100_0000_01b3);
    }
    (bytes.len(), h)
}

impl EditorTab {
    /// New in-memory tab. CRLF content is normalised to LF (and remembered).
    pub fn new(name: &str, path: Option<PathBuf>, content: &str, lang: Lang) -> Self {
        let (content, crlf) = normalize_newlines(content);
        Self {
            name: name.to_string(),
            path,
            content,
            dirty: false,
            lang,
            read_only: false,
            id: next_tab_id(),
            crlf,
            bom: false,
            notice: None,
            unreadable: false,
            disk_fingerprint: None,
        }
    }

    /// Load a tab from disk. Non-UTF-8 files open read-only (decoded lossily for viewing);
    /// unreadable files open as an empty, read-only, never-saved tab with an explanation.
    pub fn from_disk(path: &Path) -> Self {
        let name = path
            .file_name()
            .map(|s| s.to_string_lossy().to_string())
            .unwrap_or_else(|| "untitled".to_string());
        let lang = Lang::from_name(&name);
        let mut tab = EditorTab::new(&name, Some(path.to_path_buf()), "", lang);
        match fs::read(path) {
            Ok(bytes) => {
                tab.disk_fingerprint = Some(bytes_fingerprint(&bytes));
                match decode_utf8_text(&bytes) {
                    Ok((c, crlf, bom)) => {
                        tab.content = c;
                        tab.crlf = crlf;
                        tab.bom = bom;
                    }
                    Err(_) => {
                        let (rest, bom) = match bytes.strip_prefix(&[0xEF, 0xBB, 0xBF]) {
                            Some(r) => (r, true),
                            None => (bytes.as_slice(), false),
                        };
                        let s = String::from_utf8_lossy(rest).to_string();
                        let (c, crlf) = normalize_newlines(&s);
                        tab.content = c;
                        tab.crlf = crlf;
                        tab.bom = bom;
                        tab.read_only = true;
                        tab.notice = Some(
                            "Opened read-only: this file is not valid UTF-8 text, so saving could corrupt it."
                                .into(),
                        );
                    }
                }
            }
            Err(e) => {
                tab.read_only = true;
                tab.unreadable = true;
                tab.notice = Some(format!("This file couldn't be read ({}).", friendly_io_error(&e)));
            }
        }
        tab
    }

    /// Returns `true` if this tab was loaded or saved from disk and the file at `path` has since
    /// been modified or deleted externally, OR if this tab has never been loaded/saved from disk
    /// (`disk_fingerprint == None`) yet an entry (file, directory, symlink, etc.) already exists
    /// on disk at `path`.
    pub fn disk_changed_externally(&self, path: &Path) -> bool {
        match self.disk_fingerprint {
            Some(expected) => match fs::read(path) {
                Ok(bytes) => bytes_fingerprint(&bytes) != expected,
                Err(_) => true,
            },
            None => !matches!(
                fs::symlink_metadata(path),
                Err(e) if e.kind() == std::io::ErrorKind::NotFound
            ),
        }
    }

    pub fn line_ending(&self) -> &'static str {
        if self.crlf {
            "CRLF"
        } else {
            "LF"
        }
    }

    /// Bytes to write to disk, restoring the original line endings and BOM.
    pub fn disk_bytes(&self) -> Vec<u8> {
        encode_disk_bytes(&self.content, self.crlf, self.bom)
    }
}

/// Decodes UTF-8 bytes using the editor's conventions: strips an optional UTF-8 BOM and
/// normalises CRLF to LF, returning `(text, crlf, bom)`.
pub(crate) fn decode_utf8_text(bytes: &[u8]) -> Result<(String, bool, bool), std::str::Utf8Error> {
    let (rest, bom) = match bytes.strip_prefix(&[0xEF, 0xBB, 0xBF]) {
        Some(r) => (r, true),
        None => (bytes, false),
    };
    let s = std::str::from_utf8(rest)?;
    let (text, crlf) = normalize_newlines(s);
    Ok((text, crlf, bom))
}

/// Encodes text back to disk bytes, restoring `crlf` and `bom` without ever double-prepending a BOM.
pub(crate) fn encode_disk_bytes(content: &str, crlf: bool, bom: bool) -> Vec<u8> {
    let stripped = content.strip_prefix('\u{FEFF}').unwrap_or(content);
    let lf = stripped.replace("\r\n", "\n");
    let text = if crlf { lf.replace('\n', "\r\n") } else { lf };
    let mut out = Vec::with_capacity(text.len() + if bom { 3 } else { 0 });
    if bom {
        out.extend_from_slice(&[0xEF, 0xBB, 0xBF]);
    }
    out.extend_from_slice(text.as_bytes());
    out
}

/// Reads a UTF-8 file from disk using the editor's BOM/newline conventions (`(text, crlf, bom)`).
pub fn read_text_file(path: &Path) -> Result<(String, bool, bool), String> {
    let bytes = fs::read(path).map_err(|e| friendly_io_error(&e))?;
    decode_utf8_text(&bytes).map_err(|_| "file is not valid UTF-8 text".to_string())
}

fn normalize_newlines(s: &str) -> (String, bool) {
    if s.contains("\r\n") {
        (s.replace("\r\n", "\n"), true)
    } else {
        (s.to_string(), false)
    }
}

fn friendly_io_error(e: &std::io::Error) -> String {
    match e.kind() {
        std::io::ErrorKind::NotFound => "file not found".into(),
        std::io::ErrorKind::PermissionDenied => "access denied or the file is locked".into(),
        _ => e.to_string(),
    }
}

fn same_path(a: &Path, b: &Path) -> bool {
    if a == b {
        return true;
    }
    match (fs::canonicalize(a), fs::canonicalize(b)) {
        (Ok(x), Ok(y)) => x == y,
        _ => false,
    }
}

fn base_name(s: &str) -> &str {
    Path::new(s).file_name().and_then(|name| name.to_str()).unwrap_or(s)
}

// Count each diagnostic once, even for a strip with many open files. Match
// basenames and ASCII case exactly as the editor gutter does.
fn tab_errors(diagnostics: &[Diagnostic]) -> HashMap<String, usize> {
    // A single broken file can generate hundreds of messages. Group by
    // borrowed path first so each distinct path is parsed and folded once.
    let mut paths = HashMap::new();
    for d in diagnostics.iter().filter(|d| d.is_error) {
        *paths.entry(d.file.as_str()).or_insert(0) += 1;
    }
    let mut errors = HashMap::with_capacity(paths.len());
    for (path, count) in paths {
        *errors.entry(base_name(path).to_ascii_lowercase()).or_default() += count;
    }
    errors
}

// =========================================================================
// Caches (rebuilt only when the text changes)
// =========================================================================

/// Per-document derived data for the active tab.
#[derive(Default)]
struct DocCache {
    tab_id: u64,
    lang: Option<Lang>,
    text: String,
    /// Char index of the first character of every line (always at least one entry).
    line_starts: Vec<usize>,
    total_chars: usize,
    outline: Option<Vec<OutlineSymbol>>,
    last_symbol: Option<usize>,
    generation: u64,
}

impl DocCache {
    fn rebuild(&mut self, tab: &EditorTab) {
        self.tab_id = tab.id;
        self.lang = Some(tab.lang);
        self.text.clear();
        self.text.push_str(&tab.content);
        self.line_starts = line_starts_chars(&tab.content);
        self.total_chars = tab.content.chars().count();
        self.outline = None;
        self.last_symbol = None;
        self.generation += 1;
    }

    fn line_count(&self) -> usize {
        self.line_starts.len().max(1)
    }

    /// Length in chars of 0-based line `i`, excluding the newline.
    fn line_len(&self, i: usize) -> usize {
        let start = self.line_starts.get(i).copied().unwrap_or(self.total_chars);
        let end = match self.line_starts.get(i + 1) {
            Some(n) => n.saturating_sub(1),
            None => self.total_chars,
        };
        end.saturating_sub(start)
    }

    /// 1-based (line, column) for a char index.
    fn line_col(&self, char_idx: usize) -> (usize, usize) {
        let li = self.line_starts.partition_point(|&s| s <= char_idx).max(1) - 1;
        let start = self.line_starts.get(li).copied().unwrap_or(0);
        (li + 1, char_idx.saturating_sub(start) + 1)
    }

    fn char_idx(&self, line: usize, col0: usize) -> usize {
        let li = line.clamp(1, self.line_count()) - 1;
        let start = self.line_starts.get(li).copied().unwrap_or(0);
        start + col0.min(self.line_len(li))
    }
}

fn line_starts_chars(text: &str) -> Vec<usize> {
    let mut v = vec![0usize];
    for (i, ch) in text.chars().enumerate() {
        if ch == '\n' {
            v.push(i + 1);
        }
    }
    v
}

/// Memoised syntax-highlighted galley, so idle frames never re-highlight or re-layout.
#[derive(Default)]
struct HighlightCache {
    text: String,
    key: Option<(Lang, u32, bool, u32)>,
    // For soft wraps, map painted rows to (zero-based source line, character offset).
    // Keep the unwrapped path allocation-free.
    wrapped_rows: Vec<(usize, usize)>,
    galley: Option<Arc<Galley>>,
    // Cached glyph coordinates are valid only for the atlas that produced them.
    atlas: std::sync::Weak<egui::epaint::mutex::Mutex<egui::epaint::TextureAtlas>>,
    builds: u64,
}

impl HighlightCache {
    fn galley(&mut self, ui: &egui::Ui, text: &str, lang: Lang, font_size: f32, width: f32) -> Arc<Galley> {
        let key = (lang, font_size.to_bits(), pal().dark, width.to_bits());
        // egui replaces the atlas on zoom, monitor DPI and font changes, and
        // when it fills up. A weak reference avoids retaining obsolete textures.
        let atlas = ui.fonts(|f| Arc::downgrade(&f.texture_atlas()));
        if let Some(g) = &self.galley {
            if self.key == Some(key) && self.atlas.ptr_eq(&atlas) && self.text == text {
                return g.clone();
            }
        }
        let mut job = highlight_code(text, lang, SyntaxColors::current(), font_size);
        job.wrap.max_width = width;
        let g = ui.fonts(|f| f.layout_job(job));
        self.wrapped_rows.clear();
        if width.is_finite() {
            let (mut line, mut offset) = (0, 0);
            for row in &g.rows {
                self.wrapped_rows.push((line, offset));
                offset += row.char_count_including_newline();
                line += usize::from(row.ends_with_newline);
            }
        }
        self.text.clear();
        self.text.push_str(text);
        self.key = Some(key);
        self.atlas = atlas;
        self.galley = Some(g.clone());
        self.builds += 1;
        g
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct FindMatch {
    byte: usize,
    chars: usize,
}

#[derive(Default)]
struct FindCache {
    key: Option<(u64, u64, String, bool, bool)>,
    matches: Vec<FindMatch>,
    chars: usize,
}

#[derive(Clone, Copy, Debug)]
struct PendingJump {
    tab_id: u64,
    line: usize,
    cols: Option<(usize, usize)>,
    focus: bool,
    scroll: bool,
}

const STATUS_H: f32 = 24.0;

// =========================================================================
// Editor
// =========================================================================

// Keep just the geometry for offscreen tabs. Galleys depend on the font
// atlas and theme, so visible labels are always drawn with the current UI.
#[derive(Default)]
struct TabMeasure {
    name: String,
    errors: usize,
    width: f32,
    limit: f32,
    pixels_per_point: f32,
    active: bool,
}

pub struct CodeEditor {
    pub tabs: Vec<EditorTab>,
    pub active: usize,
    /// Kept for settings compatibility; syntax colours follow the app theme.
    pub theme: EditorTheme,
    pub show_find: bool,
    pub show_replace: bool,
    pub show_goto: bool,
    pub goto_input: String,
    pub find_query: String,
    pub replace_with: String,
    pub find_case: bool,
    pub find_word: bool,
    /// Line (1-based) to flash. Setting it from outside also moves the caret there and scrolls.
    pub highlight_line: Option<usize>,
    pub font_size: f32,
    /// Last informational message (also returned once by `take_message`).
    pub status_msg: String,
    pub cursor_line: usize,
    pub cursor_col: usize,
    pub cursor_char_idx: usize,
    pub show_outline: bool,
    pub wrap_lines: bool,
    /// Draw the slim status strip (Ln/Col, language, line ending, problems) under the editor.
    pub show_status_bar: bool,
    pub diagnostics: Vec<Diagnostic>,
    /// Project root used to resolve relative file names in `goto`.
    pub project_dir: Option<PathBuf>,

    // Autocomplete state
    pub ac_open: bool,
    pub ac_prefix: String,
    pub ac_items: Vec<CompletionItem>,
    pub ac_selected: usize,
    pub ac_dismissed_prefix: String,
    pub pending_cursor_idx: Option<usize>,

    // One-shot action signals polled by the app
    pub request_lint: bool,
    pub request_sim: bool,
    pub request_goto_def: bool,
    pub request_project_search: bool,
    pub request_virtual_fpga: bool,
    pub generated_tb: Option<PathBuf>,
    /// Monotonic counter bumped whenever tabs or their contents/dirty state change.
    pub revision: u64,

    // private state
    ac_anchor: usize,
    ac_scroll_to_sel: bool,
    sel: (usize, usize),
    last_highlight_seen: Option<usize>,
    pending_jump: Option<PendingJump>,
    pending_close: Option<u64>,
    find_cur: Option<usize>,
    find_focus: bool,
    goto_focus: bool,
    error_msg: Option<String>,
    msg_pending: bool,
    saved_paths: Vec<PathBuf>,
    doc: DocCache,
    hl: HighlightCache,
    find: FindCache,
    sym_cache: HashMap<u64, SymbolIndex>,
    tab_measures: Vec<TabMeasure>,
    last_scroll_offset: Vec2,
    ac_caret_pos: Option<Pos2>,
}

impl Default for CodeEditor {
    fn default() -> Self {
        Self {
            tabs: vec![EditorTab::new("top.v", None, STARTER_VERILOG, Lang::Verilog)],
            active: 0,
            theme: EditorTheme::App,
            show_find: false,
            show_replace: false,
            show_goto: false,
            goto_input: String::new(),
            find_query: String::new(),
            replace_with: String::new(),
            find_case: false,
            find_word: false,
            highlight_line: None,
            font_size: 13.0,
            status_msg: String::new(),
            cursor_line: 1,
            cursor_col: 1,
            cursor_char_idx: 0,
            show_outline: false,
            wrap_lines: false,
            show_status_bar: true,
            diagnostics: Vec::new(),
            project_dir: None,
            ac_open: false,
            ac_prefix: String::new(),
            ac_items: Vec::new(),
            ac_selected: 0,
            ac_dismissed_prefix: String::new(),
            pending_cursor_idx: None,
            request_lint: false,
            request_sim: false,
            request_goto_def: false,
            request_project_search: false,
            request_virtual_fpga: false,
            generated_tb: None,
            revision: 1,
            ac_anchor: 0,
            ac_scroll_to_sel: false,
            sel: (0, 0),
            last_highlight_seen: None,
            pending_jump: None,
            pending_close: None,
            find_cur: None,
            find_focus: false,
            goto_focus: false,
            error_msg: None,
            msg_pending: false,
            saved_paths: Vec::new(),
            doc: DocCache::default(),
            hl: HighlightCache::default(),
            find: FindCache::default(),
            sym_cache: HashMap::new(),
            tab_measures: Vec::new(),
            last_scroll_offset: Vec2::ZERO,
            ac_caret_pos: None,
        }
    }
}

impl CodeEditor {
    // ---------------------------------------------------------------------
    // Messages
    // ---------------------------------------------------------------------

    fn info(&mut self, msg: impl Into<String>) {
        self.status_msg = msg.into();
        self.msg_pending = true;
        self.error_msg = None;
    }

    fn error(&mut self, msg: impl Into<String>) {
        let m = msg.into();
        self.status_msg = m.clone();
        self.msg_pending = true;
        self.error_msg = Some(m);
    }

    /// The latest user-facing message (save result, jump failure, ...), returned once.
    /// Use it to show a toast; the editor itself only shows errors in its status strip.
    pub fn take_message(&mut self) -> Option<String> {
        if self.msg_pending && !self.status_msg.is_empty() {
            self.msg_pending = false;
            Some(self.status_msg.clone())
        } else {
            None
        }
    }

    // ---------------------------------------------------------------------
    // Queries
    // ---------------------------------------------------------------------

    pub fn any_dirty(&self) -> bool {
        self.tabs.iter().any(|t| t.dirty)
    }

    pub fn dirty_names(&self) -> Vec<String> {
        self.tabs.iter().filter(|t| t.dirty).map(|t| t.name.clone()).collect()
    }

    /// 1-based caret position in the active tab.
    pub fn cursor_line_col(&self) -> Option<(usize, usize)> {
        self.tabs.get(self.active).map(|_| (self.cursor_line.max(1), self.cursor_col.max(1)))
    }

    pub fn active_lang_label(&self) -> &'static str {
        self.tabs.get(self.active).map(|t| t.lang.label()).unwrap_or("")
    }

    pub fn active_path(&self) -> Option<PathBuf> {
        self.tabs.get(self.active).and_then(|t| t.path.clone())
    }

    pub fn active_tab(&self) -> Option<&EditorTab> {
        self.tabs.get(self.active)
    }

    pub fn find_tab_by_path(&self, path: &Path) -> Option<usize> {
        self.tabs
            .iter()
            .position(|t| t.path.as_deref().map(|p| same_path(p, path)).unwrap_or(false))
    }

    fn activate(&mut self, idx: usize) {
        if idx < self.tabs.len() {
            if idx != self.active {
                self.ac_open = false;
                self.find_cur = None;
            }
            self.active = idx;
        }
    }

    // ---------------------------------------------------------------------
    // Opening / closing
    // ---------------------------------------------------------------------

    pub fn bump_revision(&mut self) {
        self.revision = self.revision.wrapping_add(1);
    }

    /// Open `path` in a new tab, or focus it if it is already open. Never discards other tabs.
    pub fn open_file(&mut self, path: &Path) {
        if let Some(idx) = self.find_tab_by_path(path) {
            self.activate(idx);
            return;
        }
        let tab = EditorTab::from_disk(path);
        if tab.unreadable {
            self.error(format!("Couldn't open {}", tab.name));
        }
        self.tabs.push(tab);
        let idx = self.tabs.len() - 1;
        self.activate(idx);
        self.set_highlight(None);
        self.bump_revision();
    }

    /// Replace all tabs with the project's main files: the top-level RTL file first, then other
    /// sources, constraints and testbenches (up to 8 files). Does NOT check for unsaved changes;
    /// the caller must ask first (see `any_dirty` / `dirty_names`).
    pub fn load_project(&mut self, dir: &Path) {
        let files = project_main_files(dir, 8);
        self.close_all();
        self.project_dir = Some(dir.to_path_buf());
        self.diagnostics.clear();
        for f in files {
            self.open_file(&f);
        }
        self.active = 0;
        self.msg_pending = false;
    }

    /// Older name for `load_project`. Refuses (returns false, changes nothing) when there are
    /// unsaved tabs, so callers can never discard edits silently.
    pub fn load_directory_first(&mut self, dir: &Path) -> bool {
        if self.any_dirty() {
            return false;
        }
        self.load_project(dir);
        true
    }

    pub fn new_tab(&mut self, name: &str, content: &str, lang: Lang) {
        let mut tab = EditorTab::new(name, None, content, lang);
        tab.dirty = true;
        self.tabs.push(tab);
        let idx = self.tabs.len() - 1;
        self.activate(idx);
        self.set_highlight(None);
        self.bump_revision();
    }

    /// Re-read `path` from disk if it is open and has no unsaved changes (its undo history and
    /// caret are reset; it stays active if it was). Returns false when the tab is dirty (the
    /// caller should warn), true when reloaded or when no tab shows that file.
    pub fn reload_file(&mut self, path: &Path) -> bool {
        let Some(idx) = self.find_tab_by_path(path) else { return true };
        if self.tabs[idx].dirty {
            return false;
        }
        let old = &self.tabs[idx];
        let mut fresh = EditorTab::from_disk(old.path.as_deref().unwrap_or(path));
        fresh.name = old.name.clone();
        let old_id = old.id;
        self.sym_cache.remove(&old_id);
        self.tabs[idx] = fresh;
        self.bump_revision();
        if idx == self.active {
            self.cursor_line = 1;
            self.cursor_col = 1;
            self.cursor_char_idx = 0;
            self.sel = (0, 0);
            self.ac_open = false;
            self.find_cur = None;
        }
        true
    }

    /// Force-close every tab without prompting.
    pub fn close_all(&mut self) {
        self.saved_paths.clear();
        self.tabs.clear();
        self.active = 0;
        self.pending_close = None;
        self.pending_jump = None;
        self.ac_open = false;
        self.find_cur = None;
        self.sym_cache.clear();
        self.set_highlight(None);
        self.bump_revision();
    }

    /// Close tab `idx`. A tab with unsaved changes is not closed: an inline
    /// "Save / Don't save / Cancel" prompt is shown instead and `false` is returned.
    pub fn request_close_tab(&mut self, idx: usize) -> bool {
        let Some(tab) = self.tabs.get(idx) else { return false };
        if tab.dirty {
            self.pending_close = Some(tab.id);
            false
        } else {
            self.close_tab_discard(idx);
            true
        }
    }

    /// Close tab `idx` immediately, discarding unsaved changes.
    pub fn close_tab_discard(&mut self, idx: usize) {
        if idx >= self.tabs.len() {
            return;
        }
        let removed = self.tabs.remove(idx);
        self.sym_cache.remove(&removed.id);
        if self.pending_close == Some(removed.id) {
            self.pending_close = None;
        }
        if idx < self.active {
            self.active -= 1;
        } else if self.active >= self.tabs.len() {
            self.active = self.tabs.len().saturating_sub(1);
        }
        self.ac_open = false;
        self.find_cur = None;
        self.bump_revision();
    }

    // ---------------------------------------------------------------------
    // Saving
    // ---------------------------------------------------------------------

    fn write_tab(tab: &mut EditorTab, path: &Path) -> Result<(), String> {
        if tab.unreadable || tab.read_only {
            return Err(format!("{} is read-only", tab.name));
        }
        let bytes = tab.disk_bytes();
        fs::write(path, &bytes).map_err(|e| format!("{}: {}", tab.name, friendly_io_error(&e)))?;
        tab.dirty = false;
        tab.disk_fingerprint = Some(bytes_fingerprint(&bytes));
        Ok(())
    }

    /// Save the active tab (asks for a location if it has never been saved).
    pub fn save_active(&mut self) {
        let Some(tab) = self.tabs.get_mut(self.active) else { return };
        if tab.read_only {
            let n = tab.name.clone();
            self.error(format!("{n} is read-only"));
            return;
        }
        let path = match tab.path.clone() {
            Some(p) => p,
            None => match {
                let mut dialog = rfd::FileDialog::new().set_file_name(&tab.name);
                if let Some(dir) = &self.project_dir {
                    dialog = dialog.set_directory(dir);
                }
                dialog.save_file()
            } {
                Some(p) => p,
                None => return,
            },
        };
        if self.tabs.iter().enumerate().any(|(i, t)| {
            i != self.active && t.path.as_deref().is_some_and(|p| same_path(p, &path))
        }) {
            self.error("That file is already open in another tab. Choose a different name.");
            return;
        }
        let tab = &mut self.tabs[self.active];
        match Self::write_tab(tab, &path) {
            Ok(()) => {
                tab.name = path
                    .file_name()
                    .map(|s| s.to_string_lossy().to_string())
                    .unwrap_or_else(|| tab.name.clone());
                tab.lang = Lang::from_name(&tab.name);
                self.saved_paths.push(path.clone());
                tab.path = Some(path);
                let n = tab.name.clone();
                self.bump_revision();
                self.info(format!("Saved {n}"));
            }
            Err(e) => self.error(format!("Couldn't save {e}")),
        }
    }

    pub fn take_saved_paths(&mut self) -> Vec<PathBuf> {
        std::mem::take(&mut self.saved_paths)
    }

    /// Atomically persist `content` to `project_dir/fname`, rejecting external or dangling
    /// symlinks and updating any open tab ONLY AFTER persistence succeeds. Preserves the
    /// file's UTF-8 BOM and CRLF conventions without ever double-prepending a BOM.
    pub fn write_project_file(
        &mut self,
        project_dir: &Path,
        fname: &str,
        content: &str,
        disk_crlf: Option<bool>,
        disk_bom: Option<bool>,
    ) -> Result<PathBuf, String> {
        let safe_name = crate::workspace::safe_file_name(fname)
            .ok_or_else(|| format!("Invalid project file name: {fname}"))?;
        let path = crate::core::project_file(project_dir, &safe_name)?;
        let tab_idx = self.find_tab_by_path(&path).or_else(|| {
            self.tabs
                .iter()
                .position(|t| t.path.is_none() && t.name.eq_ignore_ascii_case(&safe_name))
        });

        let stripped = content.strip_prefix('\u{FEFF}').unwrap_or(content);
        let (norm, had_crlf) = normalize_newlines(stripped);
        let (crlf, bom) = if let Some(i) = tab_idx {
            let tab = &self.tabs[i];
            if tab.read_only || tab.unreadable {
                return Err(format!("{} is read-only", tab.name));
            }
            if tab.path.is_some() {
                (tab.crlf, tab.bom)
            } else {
                (
                    disk_crlf.unwrap_or(tab.crlf || had_crlf),
                    disk_bom.unwrap_or(tab.bom),
                )
            }
        } else {
            (disk_crlf.unwrap_or(had_crlf), disk_bom.unwrap_or(false))
        };

        let bytes = encode_disk_bytes(&norm, crlf, bom);
        crate::core::replace_file(&path, &bytes)
            .map_err(|e| format!("{safe_name}: {}", friendly_io_error(&e)))?;

        if let Some(i) = tab_idx {
            let tab = &mut self.tabs[i];
            tab.content = norm;
            tab.crlf = crlf;
            tab.bom = bom;
            tab.dirty = false;
            tab.disk_fingerprint = Some(bytes_fingerprint(&bytes));
            tab.path = Some(path.clone());
            tab.name = safe_name;
            tab.lang = Lang::from_name(&tab.name);
            let id = tab.id;
            self.sym_cache.remove(&id);
        }
        self.saved_paths.push(path.clone());
        self.bump_revision();
        Ok(path)
    }

    /// Interactive Save All must not let a pending project switch or quit discard untitled tabs.
    pub fn save_all_interactive(&mut self) -> Result<(), String> {
        self.save_all()?;
        let active = self.active;
        while let Some(i) = self.tabs.iter().position(|tab| tab.dirty) {
            self.activate(i);
            self.error_msg = None;
            self.save_active();
            if self.tabs[i].dirty {
                let reason = self.error_msg.clone().unwrap_or_else(|| format!("{} was not saved.", self.tabs[i].name));
                self.info(&reason);
                return Err(reason);
            }
        }
        self.activate(active);
        Ok(())
    }

    /// Save every modified tab that has a file on disk. Untitled tabs are skipped (they need
    /// "Save" with a location). Returns how many files were written; `Err` lists failures.
    pub fn save_all(&mut self) -> Result<usize, String> {
        let mut count = 0usize;
        let mut failures = Vec::new();
        for tab in &mut self.tabs {
            if !tab.dirty || tab.read_only {
                continue;
            }
            if let Some(p) = tab.path.clone() {
                match Self::write_tab(tab, &p) {
                    Ok(()) => {
                        self.saved_paths.push(p);
                        count += 1;
                    }
                    Err(e) => failures.push(e),
                }
            }
        }
        if failures.is_empty() {
            if count > 0 {
                self.bump_revision();
                self.info(format!("Saved {count} file{}", if count == 1 { "" } else { "s" }));
            }
            Ok(count)
        } else {
            if count > 0 {
                self.bump_revision();
            }
            let msg = format!("Couldn't save {}", failures.join("; "));
            self.error(msg.clone());
            Err(msg)
        }
    }

    // ---------------------------------------------------------------------
    // Navigation
    // ---------------------------------------------------------------------

    fn set_highlight(&mut self, line: Option<usize>) {
        self.highlight_line = line;
        self.last_highlight_seen = line;
    }

    /// Move the caret of tab `idx` to `line` (1-based), optionally selecting `cols` (char columns
    /// within the line), and scroll it into view on the next frame.
    fn jump_to(&mut self, idx: usize, line: usize, cols: Option<(usize, usize)>, focus: bool, scroll: bool) {
        let Some(tab) = self.tabs.get(idx) else { return };
        // Public tab contents can also change outside the text widget.
        let fresh;
        let starts = if self.doc.tab_id == tab.id && self.doc.text == tab.content {
            &self.doc.line_starts
        } else {
            fresh = line_starts_chars(&tab.content);
            &fresh
        };
        let line = line.clamp(1, starts.len());
        let start = starts[line - 1];
        let id = tab.id;
        self.activate(idx);
        let caret_col = cols.map(|c| c.1).unwrap_or(0);
        self.cursor_line = line;
        self.cursor_col = caret_col + 1;
        self.cursor_char_idx = start + caret_col;
        self.sel = (start + cols.map(|c| c.0).unwrap_or(0), self.cursor_char_idx);
        if scroll {
            self.set_highlight(Some(line));
        }
        self.pending_jump = Some(PendingJump { tab_id: id, line, cols, focus, scroll });
    }

    /// Go to `line` (1-based) of the active tab.
    pub fn goto_line(&mut self, line: usize) {
        if self.active < self.tabs.len() {
            self.jump_to(self.active, line, None, true, true);
        }
    }

    /// Resolve a file name or path to a tab index, opening it if needed.
    fn resolve_and_open(&mut self, file: &str, extra_dir: Option<&Path>) -> Option<usize> {
        let file = file.trim().trim_matches('"');
        if file.is_empty() {
            return None;
        }
        let p = Path::new(file);
        if let Some(i) = self.find_tab_by_path(p) {
            return Some(i);
        }
        if p.is_file() {
            self.open_file(p);
            return Some(self.active);
        }
        let base = base_name(file);
        if let Some(i) = self
            .tabs
            .iter()
            .position(|t| t.path.as_deref().map(|tp| tp.ends_with(p)).unwrap_or(false))
        {
            return Some(i);
        }
        if let Some(i) = self.tabs.iter().position(|t| t.name.eq_ignore_ascii_case(base)) {
            return Some(i);
        }
        let mut dirs: Vec<PathBuf> = Vec::new();
        if let Some(d) = extra_dir {
            dirs.push(d.to_path_buf());
        }
        if let Some(d) = &self.project_dir {
            dirs.push(d.clone());
        }
        if let Some(d) = self.active_path().and_then(|p| p.parent().map(|x| x.to_path_buf())) {
            dirs.push(d);
        }
        for d in &dirs {
            for cand in [d.join(p), d.join(base)] {
                if cand.is_file() {
                    self.open_file(&cand);
                    return Some(self.active);
                }
            }
        }
        for d in &dirs {
            if let Some(found) = find_file_recursive(d, base, 3) {
                self.open_file(&found);
                return Some(self.active);
            }
        }
        None
    }

    /// Open or focus `file_name_or_path`, move the caret to `line` (1-based) and scroll it into
    /// view. Relative names are resolved against open tabs, `project_dir`, the editor's project
    /// folder and the active file's folder. Returns false if the file can't be found.
    pub fn goto(&mut self, file_name_or_path: &str, line: usize, project_dir: Option<&Path>) -> bool {
        match self.resolve_and_open(file_name_or_path, project_dir) {
            Some(idx) => {
                self.jump_to(idx, line.max(1), None, true, true);
                true
            }
            None => {
                self.error(format!("Couldn't find {}", base_name(file_name_or_path)));
                false
            }
        }
    }

    /// Open a project search hit by identity. If the file changed while the
    /// dialog was open, avoid selecting unrelated text at an old offset.
    pub fn select_search_hit(
        &mut self,
        tab: Option<u64>,
        path: &Path,
        line: usize,
        expected: &str,
        matched: std::ops::Range<usize>,
    ) -> bool {
        if line == 0 || expected.get(matched.clone()).is_none() {
            return false;
        }
        let valid = |t: &EditorTab| !t.unreadable && t.content.lines().nth(line - 1) == Some(expected);
        let idx = if let Some(id) = tab {
            let Some(idx) = self.tabs.iter().position(|t| t.id == id) else { return false };
            idx
        } else if let Some(idx) = self.find_tab_by_path(path) {
            idx
        } else {
            let file = EditorTab::from_disk(path);
            if !valid(&file) { return false; }
            self.tabs.push(file);
            self.tabs.len() - 1
        };
        if !valid(&self.tabs[idx]) { return false; }
        let start = expected[..matched.start].chars().count();
        let end = start + expected[matched].chars().count();
        self.ac_open = false;
        self.jump_to(idx, line, Some((start, end)), true, true);
        true
    }

    /// Kept for compatibility: same as `goto`.
    pub fn jump_to_file_line(&mut self, filename: &str, line: usize, search_dir: Option<&Path>) {
        self.goto(filename, line, search_dir);
    }

    /// Identifier under the caret (used for F12 go-to-definition).
    pub fn word_under_cursor(&self) -> Option<String> {
        let tab = self.tabs.get(self.active)?;
        let bytes = tab.content.as_bytes();
        let at = char_to_byte_idx(&tab.content, self.cursor_char_idx);
        let ident = |b: u8| b.is_ascii_alphanumeric() || b == b'_';
        let mut lo = at;
        while lo > 0 && ident(bytes[lo - 1]) {
            lo -= 1;
        }
        let mut hi = at;
        while hi < bytes.len() && ident(bytes[hi]) {
            hi += 1;
        }
        (hi > lo).then(|| tab.content[lo..hi].to_owned())
    }

    /// Jump to the declaration of `raw_sym` (module, entity, port, signal, parameter, ...) in
    /// the open tabs or `project_files`. Hierarchical and netlist names are understood:
    /// `u_core.u_alu.sum[3]` tries `sum`, then `u_alu`, then `u_core`; synthesis suffixes such
    /// as `_SB_DFFR` are stripped. The identifier is selected and scrolled into view.
    pub fn jump_to_symbol_definition(&mut self, raw_sym: &str, project_files: &[PathBuf]) -> bool {
        self.jump_to_definition(raw_sym, project_files, 0)
    }

    /// The same for the word at the caret. When several files declare a name, such as a port
    /// `clk`, the file with the caret comes first.
    pub fn jump_from_caret_to_definition(&mut self, project_files: &[PathBuf]) -> bool {
        self.word_under_cursor()
            .is_some_and(|word| self.jump_to_definition(&word, project_files, self.active))
    }

    fn jump_to_definition(&mut self, raw_sym: &str, project_files: &[PathBuf], first_tab: usize) -> bool {
        let candidates = symbol_candidates(raw_sym);
        if candidates.is_empty() {
            return false;
        }
        let mut tabs: Vec<usize> = (0..self.tabs.len()).collect();
        tabs.sort_by_key(|&i| i != first_tab);
        let mut closed: Option<Vec<(&PathBuf, String)>> = None;
        for sym in &candidates {
            let len = sym.chars().count();
            // The first use in an open file, for names that no file declares: instances and labels.
            let mut used = None;
            for &ti in &tabs {
                match find_symbol(&self.tabs[ti].content, sym) {
                    Some(at) if at.declared => {
                        self.show_definition(sym, ti, at.line, at.col, len);
                        return true;
                    }
                    Some(at) if used.is_none() => used = Some((ti, at)),
                    _ => {}
                }
            }
            let closed = closed.get_or_insert_with(|| {
                project_files
                    .iter()
                    .filter(|p| self.find_tab_by_path(p).is_none())
                    .filter_map(|p| Some((p, normalize_newlines(&fs::read_to_string(p).ok()?).0)))
                    .collect()
            });
            let found = |declared| {
                closed.iter().find_map(|(p, text)| {
                    find_symbol(text, sym).filter(|at| at.declared == declared).map(|at| (*p, at))
                })
            };
            if let Some((path, at)) = found(true) {
                self.open_file(path);
                self.show_definition(sym, self.active, at.line, at.col, len);
                return true;
            }
            if let Some((ti, at)) = used {
                self.show_definition(sym, ti, at.line, at.col, len);
                return true;
            }
            if let Some((path, at)) = found(false) {
                self.open_file(path);
                self.show_definition(sym, self.active, at.line, at.col, len);
                return true;
            }
        }
        self.error(format!("No definition found for {}", candidates[0]));
        false
    }

    fn show_definition(&mut self, sym: &str, tab: usize, line: usize, col: usize, len: usize) {
        self.jump_to(tab, line, Some((col, col + len)), true, true);
        let name = self.tabs[tab].name.clone();
        self.info(format!("{sym} — {name}:{line}"));
    }

    /// (file name, content) for every readable tab, used for custom-source builds and lint.
    pub fn collect_custom_files(&self) -> Vec<(String, String)> {
        self.tabs
            .iter()
            .filter(|t| !t.unreadable && !t.name.ends_with(".cfg"))
            .map(|t| (t.name.clone(), t.content.clone()))
            .collect()
    }

    // ---------------------------------------------------------------------
    // Editing commands
    // ---------------------------------------------------------------------

    /// Create a testbench for the top module / entity of the active tab.
    /// When a project folder is open, writes directly to `project_dir/tb_<mod>.<ext>`
    /// (picking `tb_<mod>_2.<ext>`, ... instead of overwriting an existing file) and opens the
    /// saved tab so simulation (F5) works immediately without a Save dialog.
    pub fn generate_testbench_for_active(&mut self) {
        let Some(tab) = self.tabs.get(self.active) else { return };
        enum TbSpec {
            Vhdl(VhdlEntity),
            Verilog(ModuleHeader, bool, Lang),
        }
        let (base_stem, ext, spec) = match tab.lang {
            Lang::Vhdl => {
                let ents = parse_vhdl_entities(&tab.content);
                let Some(ent) = ents.into_iter().find(|e| !e.ports.is_empty()) else {
                    self.error("No entity with ports found in this file");
                    return;
                };
                let stem = format!("tb_{}", ent.name);
                (stem, "vhd", TbSpec::Vhdl(ent))
            }
            Lang::Verilog | Lang::SystemVerilog => {
                let mods = parse_verilog_modules(&tab.content);
                let Some(m) = pick_top_module(&mods).cloned() else {
                    self.error("No module with ports found in this file");
                    return;
                };
                let sv = tab.lang == Lang::SystemVerilog;
                let ext = if sv { "sv" } else { "v" };
                let stem = format!("tb_{}", m.name);
                (stem, ext, TbSpec::Verilog(m, sv, tab.lang))
            }
            _ => {
                self.error("Open a Verilog or VHDL file to generate a testbench");
                return;
            }
        };

        let render = |tb_ident: &str| match &spec {
            TbSpec::Vhdl(ent) => (build_vhdl_tb(ent, tb_ident), Lang::Vhdl),
            TbSpec::Verilog(m, sv, lang) => (build_verilog_tb(m, *sv, tb_ident), *lang),
        };

        if let Some(dir) = self.project_dir.clone().filter(|d| d.is_dir()) {
            use std::io::Write;
            let safe_stem = crate::workspace::sanitize_ident(&base_stem);
            let stem = if safe_stem.is_empty() { "tb_design".to_string() } else { safe_stem };
            for idx in 1u32..=10_000 {
                let tb_ident = if idx == 1 {
                    stem.clone()
                } else {
                    format!("{stem}_{idx}")
                };
                let fname = format!("{tb_ident}.{ext}");
                if self.tabs.iter().any(|t| t.name.eq_ignore_ascii_case(&fname)) {
                    continue;
                }
                let path = dir.join(&fname);
                match fs::OpenOptions::new().write(true).create_new(true).open(&path) {
                    Ok(mut file) => {
                        let (code, _lang) = render(&tb_ident);
                        if let Err(e) = file.write_all(code.as_bytes()) {
                            drop(file);
                            let _ = fs::remove_file(&path);
                            self.error(format!("Couldn't save {fname}: {}", friendly_io_error(&e)));
                            return;
                        }
                        drop(file);
                        self.saved_paths.push(path.clone());
                        self.generated_tb = Some(path.clone());
                        self.open_file(&path);
                        self.info(format!("Saved {fname} — press F5 to simulate"));
                        return;
                    }
                    Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists
                        || path.symlink_metadata().is_ok_and(|m| m.is_dir()) =>
                    {
                        continue
                    }
                    Err(e) => {
                        self.error(format!("Couldn't save {fname}: {}", friendly_io_error(&e)));
                        return;
                    }
                }
            }
            self.error(format!("Couldn't pick a free testbench filename for {stem}.{ext}"));
            return;
        }

        let want = format!("{base_stem}.{ext}");
        let name = self.unique_tab_name(&want);
        let tb_ident = name.rsplit_once('.').map_or(base_stem.as_str(), |(s, _)| s);
        let (code, lang) = render(tb_ident);
        self.new_tab(&name, &code, lang);
        self.info(format!("Created {name}"));
    }

    fn unique_tab_name(&self, want: &str) -> String {
        let taken = |n: &str| self.tabs.iter().any(|t| t.name.eq_ignore_ascii_case(n));
        if !taken(want) {
            return want.to_string();
        }
        let (stem, ext) = match want.rsplit_once('.') {
            Some((s, e)) => (s.to_string(), format!(".{e}")),
            None => (want.to_string(), String::new()),
        };
        (2..)
            .map(|i| format!("{stem}_{i}{ext}"))
            .find(|n| !taken(n))
            .unwrap_or_else(|| want.to_string())
    }

    /// Selected line range (0-based, inclusive) from the current selection.
    fn selected_lines(&self) -> (usize, usize) {
        let starts = line_starts_chars(&self.tabs[self.active].content);
        let line_of = |c: usize| starts.partition_point(|&s| s <= c).max(1) - 1;
        let (a, b) = (self.sel.0.min(self.sel.1), self.sel.0.max(self.sel.1));
        let la = line_of(a);
        let mut lb = line_of(b);
        // A selection ending at column 0 doesn't include that line.
        if lb > la && starts.get(lb) == Some(&b) {
            lb -= 1;
        }
        (la, lb)
    }

    fn toggle_comment_active(&mut self) {
        let Some(tab) = self.tabs.get(self.active) else { return };
        if tab.read_only {
            return;
        }
        let (la, lb) = self.selected_lines();
        let prefix = tab.lang.comment_prefix();
        let old_line_len = line_text(&tab.content, la).chars().count();
        let new = toggle_comment_text(&tab.content, la, lb, prefix);
        let new_line_len = line_text(&new, la).chars().count();
        let caret_col = (self.cursor_col.saturating_sub(1) as isize + new_line_len as isize - old_line_len as isize)
            .max(0) as usize;
        let tab = &mut self.tabs[self.active];
        if new != tab.content {
            tab.content = new;
            tab.dirty = true;
            let idx = self.active;
            self.bump_revision();
            self.jump_to(idx, self.cursor_line.max(1), Some((caret_col, caret_col)), true, false);
        }
    }

    fn duplicate_current_line(&mut self) {
        let Some(tab) = self.tabs.get(self.active) else { return };
        if tab.read_only {
            return;
        }
        let line0 = self.cursor_line.saturating_sub(1);
        let new = duplicate_line_text(&tab.content, line0);
        let col = self.cursor_col.saturating_sub(1);
        let tab = &mut self.tabs[self.active];
        if new != tab.content {
            tab.content = new;
            tab.dirty = true;
            let idx = self.active;
            self.bump_revision();
            self.jump_to(idx, line0 + 2, Some((col, col)), true, false);
        }
    }

    // ---------------------------------------------------------------------
    // Find & replace
    // ---------------------------------------------------------------------

    fn refresh_doc(&mut self) {
        let Some(tab) = self.tabs.get(self.active) else { return };
        if self.doc.tab_id != tab.id || self.doc.lang != Some(tab.lang) || self.doc.text != tab.content {
            self.doc.rebuild(tab);
        }
    }

    fn refresh_find(&mut self) {
        if self.find_query.is_empty() || self.tabs.is_empty() {
            self.find.matches.clear();
            self.find.key = None;
            self.find_cur = None;
            return;
        }
        let key = (
            self.doc.tab_id,
            self.doc.generation,
            self.find_query.clone(),
            self.find_case,
            self.find_word,
        );
        if self.find.key.as_ref() != Some(&key) {
            self.find.matches = find_matches(&self.doc.text, &self.find_query, self.find_case, self.find_word);
            self.find.chars = self.find_query.chars().count();
            self.find.key = Some(key);
            self.find_cur = None;
        }
    }

    fn select_match(&mut self, i: usize, focus: bool) {
        if let Some(m) = self.find.matches.get(i).copied() {
            self.find_cur = Some(i);
            let idx = self.active;
            let (line, col) = self.doc.line_col(m.chars);
            self.jump_to(idx, line, Some((col - 1, col - 1 + self.find.chars)), focus, true);
            // Searching is not a "jump": don't leave a flashing line behind.
            self.set_highlight(None);
        }
    }

    fn find_next(&mut self, from: usize) {
        if self.find.matches.is_empty() {
            return;
        }
        let i = self.find.matches.partition_point(|m| m.chars < from);
        let i = if i >= self.find.matches.len() { 0 } else { i };
        self.select_match(i, false);
    }

    fn find_prev(&mut self) {
        if self.find.matches.is_empty() {
            return;
        }
        let caret = self.cursor_char_idx;
        let i = self.find.matches.partition_point(|m| m.chars + self.find.chars < caret);
        let i = if i == 0 { self.find.matches.len() - 1 } else { i - 1 };
        self.select_match(i, false);
    }

    /// The find fields have focus when a button is pressed. Record the source
    /// explicitly so Ctrl+Z can undo the entire operation on the first edit too.
    fn remember_replacement(&self, ctx: &egui::Context, original: String) {
        let id = egui::Id::new(("fpgaflow_editor_text", self.tabs[self.active].id));
        let mut state = egui::TextEdit::load_state(ctx, id).unwrap_or_default();
        let mut undo = state.undoer();
        let range = CCursorRange::two(CCursor::new(self.sel.0), CCursor::new(self.sel.1));
        undo.add_undo(&(range, original));
        state.set_undoer(undo);
        state.store(ctx, id);
        ctx.memory_mut(|m| m.request_focus(id));
    }

    fn replace_current(&mut self, ctx: &egui::Context) {
        let Some(i) = self.find_cur else {
            self.find_next(self.sel.0.min(self.sel.1));
            return;
        };
        let Some(m) = self.find.matches.get(i).copied() else { return };
        let tab = &mut self.tabs[self.active];
        if tab.read_only {
            return;
        }
        let span = m.byte..m.byte + self.find_query.len();
        if tab.content[span.clone()] != self.replace_with {
            let old = tab.content.clone();
            tab.content.replace_range(span, &self.replace_with);
            tab.dirty = true;
            self.remember_replacement(ctx, old);
            self.bump_revision();
        }
        let next_from = m.chars + self.replace_with.chars().count();
        self.refresh_doc();
        self.refresh_find();
        self.find_next(next_from);
    }

    fn replace_all(&mut self, ctx: &egui::Context) {
        let n = self.find.matches.len();
        let Some(tab) = self.tabs.get(self.active) else { return };
        if n == 0 || tab.read_only {
            return;
        }
        let len = self.find_query.len();
        // Matches are sorted, disjoint ranges into this exact document.
        let unchanged = tab.content.len() - n * len;
        let size = self.replace_with.len().checked_mul(n).and_then(|added| added.checked_add(unchanged));
        let mut result = String::new();
        if !size.is_some_and(|s| result.try_reserve_exact(s).is_ok()) {
            self.error("Not enough memory for all replacements. The file is unchanged.");
            return;
        }
        let mut start = 0;
        let mut changed = 0;
        for m in &self.find.matches {
            result.push_str(&tab.content[start..m.byte]);
            result.push_str(&self.replace_with);
            start = m.byte + len;
            changed += usize::from(tab.content[m.byte..start] != self.replace_with);
        }
        if changed == 0 {
            self.info("All matches already have this value");
            return;
        }
        result.push_str(&tab.content[start..]);
        let tab = &mut self.tabs[self.active];
        let old = std::mem::replace(&mut tab.content, result);
        tab.dirty = true;
        self.remember_replacement(ctx, old);
        self.bump_revision();
        self.info(format!("Replaced {changed} occurrence{}", if changed == 1 { "" } else { "s" }));
        self.refresh_doc();
        self.refresh_find();
    }

    // ---------------------------------------------------------------------
    // Autocomplete
    // ---------------------------------------------------------------------

    fn completions(&mut self, lang: Lang, prefix: &str) -> Vec<CompletionItem> {
        let mut items = build_completions(lang, prefix);
        if items.len() == MAX_COMPLETIONS || prefix.starts_with(['$', '`']) {
            return items;
        }
        for tab in &self.tabs {
            self.sym_cache.entry(tab.id).or_default().update(&tab.content);
        }
        let mut matches = Vec::new();
        for tab in &self.tabs {
            for block in &self.sym_cache[&tab.id].blocks {
                block.matches(prefix, &mut matches);
            }
        }
        // Keep the same case-sensitive order and precedence across open tabs.
        matches.sort_unstable();
        matches.dedup();
        for name in matches {
            if !items.iter().any(|it| it.label == name) {
                items.push(CompletionItem {
                    label: name.into(), insert: name.into(), kind: "SIG", detail: "Project symbol".into(),
                });
                if items.len() == MAX_COMPLETIONS { break; }
            }
        }
        items
    }

    fn refresh_autocomplete(&mut self, force: bool) {
        let Some(tab) = self.tabs.get(self.active) else {
            self.ac_open = false;
            return;
        };
        if tab.read_only {
            self.ac_open = false;
            return;
        }
        let lang = tab.lang;
        let prefix = word_before_char_idx(&tab.content, self.cursor_char_idx);
        if !force {
            if prefix.len() < 2 && !prefix.starts_with('$') && !prefix.starts_with('`') {
                self.ac_open = false;
                return;
            }
            if !self.ac_dismissed_prefix.is_empty() && prefix == self.ac_dismissed_prefix {
                self.ac_open = false;
                return;
            }
        }
        self.ac_dismissed_prefix.clear();
        let items = self.completions(lang, &prefix);
        if items.is_empty() {
            self.ac_open = false;
            self.ac_items.clear();
        } else {
            // More of the same word keeps the entry the user moved to. Every other list starts at its first entry.
            let start = |caret: usize, word: &str| caret.saturating_sub(word.chars().count());
            let same_word = self.ac_open
                && start(self.ac_anchor, &self.ac_prefix) == start(self.cursor_char_idx, &prefix);
            self.ac_selected = self.ac_items.get(self.ac_selected)
                .filter(|_| same_word && self.ac_selected > 0)
                .and_then(|old| items.iter().position(|it| it.label == old.label && it.kind == old.kind))
                .unwrap_or(0);
            self.ac_scroll_to_sel = true;
            self.ac_prefix = prefix;
            self.ac_items = items;
            self.ac_open = true;
            self.ac_anchor = self.cursor_char_idx;
        }
    }

    fn accept_completion(&mut self, idx: usize) {
        self.ac_open = false;
        if self.active >= self.tabs.len() || idx >= self.ac_items.len() {
            return;
        }
        let item = self.ac_items[idx].clone();
        self.ac_items.clear();
        let tab = &mut self.tabs[self.active];
        if tab.read_only {
            return;
        }
        let end_char = self.cursor_char_idx.min(tab.content.chars().count());
        // The caret must still sit right after the prefix the popup was opened for.
        if end_char != self.ac_anchor || word_before_char_idx(&tab.content, end_char) != self.ac_prefix {
            return;
        }
        let prefix_len = self.ac_prefix.chars().count();
        let start_char = end_char.saturating_sub(prefix_len);
        let start_byte = char_to_byte_idx(&tab.content, start_char);
        let end_byte = char_to_byte_idx(&tab.content, end_char);
        // Indent continuation lines of multi-line snippets like the current line.
        let line_start = tab.content[..start_byte].rfind('\n').map(|i| i + 1).unwrap_or(0);
        let indent: String = tab.content[line_start..start_byte]
            .chars()
            .take_while(|c| *c == ' ' || *c == '\t')
            .collect();
        let insert = item.insert.replace('\n', &format!("\n{indent}"));
        tab.content.replace_range(start_byte..end_byte, &insert);
        tab.dirty = true;
        let new_char = start_char + insert.chars().count();
        self.cursor_char_idx = new_char;
        self.pending_cursor_idx = Some(new_char);
        self.bump_revision();
    }
}

/// Up to `limit` files to open for a project folder: the top RTL file first, then other RTL,
/// constraints, testbenches and other supported files.
fn project_main_files(dir: &Path, limit: usize) -> Vec<PathBuf> {
    let mut files: Vec<PathBuf> = Vec::new();
    let mut scan = |d: &Path| {
        if let Ok(rd) = fs::read_dir(d) {
            for e in rd.flatten() {
                let p = e.path();
                if p.is_file()
                    && p.file_name().map(|n| is_supported_filename(&n.to_string_lossy())).unwrap_or(false)
                {
                    files.push(p);
                }
            }
        }
    };
    scan(dir);
    for sub in ["src", "rtl", "hdl", "constraints", "tb", "sim"] {
        let d = dir.join(sub);
        if d.is_dir() {
            scan(&d);
        }
    }
    files.sort();
    files.dedup();

    let name_of = |p: &Path| p.file_name().map(|n| n.to_string_lossy().to_lowercase()).unwrap_or_default();
    let is_tb = crate::engine::is_tb_name;
    let mut rtl: Vec<(PathBuf, String)> = Vec::new();
    let mut cons = Vec::new();
    let mut tbs = Vec::new();
    let mut other = Vec::new();
    for p in files {
        let n = name_of(&p);
        let lang = Lang::from_name(&n);
        if lang.is_hdl() && is_tb(&n) {
            tbs.push(p);
        } else if lang.is_hdl() {
            let txt = fs::read_to_string(&p).unwrap_or_default();
            rtl.push((p, txt));
        } else if matches!(lang, Lang::Pcf | Lang::Lpf | Lang::Pdc | Lang::Xdc | Lang::Cst | Lang::Sdc) {
            cons.push(p);
        } else if !matches!(lang, Lang::Json | Lang::Hex) {
            other.push(p);
        }
    }
    let sources: Vec<(String, String)> = rtl
        .iter()
        .map(|(p, t)| (p.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default(), t.clone()))
        .collect();
    if let Some((_, top_file)) = guess_top_module(&sources) {
        if let Some(pos) = sources.iter().position(|(n, _)| *n == top_file) {
            let item = rtl.remove(pos);
            rtl.insert(0, item);
        }
    }
    let mut out: Vec<PathBuf> = rtl.into_iter().map(|(p, _)| p).collect();
    out.extend(cons);
    out.extend(tbs);
    out.extend(other);
    out.truncate(limit);
    out
}

fn find_file_recursive(dir: &Path, name: &str, depth: usize) -> Option<PathBuf> {
    let rd = fs::read_dir(dir).ok()?;
    let mut subdirs = Vec::new();
    for e in rd.flatten() {
        let p = e.path();
        if p.is_file() {
            if p.file_name().map(|n| n.to_string_lossy().eq_ignore_ascii_case(name)).unwrap_or(false) {
                return Some(p);
            }
        } else if p.is_dir() && depth > 0 {
            let n = p.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
            if !n.starts_with('.') && n != "target" && n != "node_modules" {
                subdirs.push(p);
            }
        }
    }
    subdirs.into_iter().find_map(|d| find_file_recursive(&d, name, depth - 1))
}

/// Names to try for a (possibly hierarchical / netlist) symbol, most specific first.
fn symbol_candidates(raw: &str) -> Vec<String> {
    let raw = raw.trim().trim_start_matches('\\');
    let mut out: Vec<String> = Vec::new();
    let mut push = |s: &str| {
        let s = s.split('[').next().unwrap_or("").trim().trim_start_matches('\\');
        if s.is_empty() || s.starts_with('$') || !s.chars().all(|c| c.is_ascii_alphanumeric() || c == '_') {
            return;
        }
        if !out.iter().any(|o| o == s) {
            out.push(s.to_string());
        }
    };
    // Split hierarchy on '.' outside of brackets, then try leaf first.
    let mut segs = Vec::new();
    let mut depth = 0i32;
    let mut cur = String::new();
    for ch in raw.chars() {
        match ch {
            '[' => {
                depth += 1;
                cur.push(ch)
            }
            ']' => {
                depth -= 1;
                cur.push(ch)
            }
            '.' | '/' if depth <= 0 => segs.push(std::mem::take(&mut cur)),
            _ => cur.push(ch),
        }
    }
    segs.push(cur);
    for seg in segs.iter().rev() {
        push(seg);
        let cut = ["_SB_", "_TRELLIS_", "_OXIDE_", "_LUT", "_DFF"]
            .iter()
            .filter_map(|suffix| seg.find(suffix))
            .min();
        if let Some(pos) = cut {
            push(&seg[..pos]);
        }
    }
    out
}

/// A place where a text names a symbol.
struct SymbolAt {
    /// 1-based line.
    line: usize,
    /// 0-based character column.
    col: usize,
    /// False if the text only uses the name.
    declared: bool,
}

/// Find the declaration of `sym` in `text`, or else its first use. A VHDL component counts as a
/// use, because it repeats an entity.
fn find_symbol(text: &str, sym: &str) -> Option<SymbolAt> {
    let sym_lo = sym.to_ascii_lowercase();
    let mut fallback = None;
    const DECL: &[&str] = &[
        "module", "macromodule", "entity", "input", "output", "inout", "wire", "reg", "logic", "integer",
        "parameter", "localparam", "signal", "constant", "variable", "function", "task", "genvar",
        "type", "interface", "package", "bit", "var", "port",
    ];
    for (idx, line) in text.lines().enumerate() {
        let code = line.split("//").next().unwrap_or("");
        let code = if code.trim_start().starts_with("--") { "" } else { code };
        let lo = code.to_ascii_lowercase();
        let Some(first_use) = ident_position(&lo, &sym_lo) else { continue };
        let at = |byte_col: usize, declared| SymbolAt { line: idx + 1, col: lo[..byte_col].chars().count(), declared };
        if fallback.is_none() {
            fallback = Some(at(first_use, false));
        }
        // `input [WIDTH-1:0] data` declares `data` and uses `WIDTH`.
        let Some(byte_col) = ident_outside_brackets(&lo, &sym_lo) else { continue };
        let t = lo.trim_start();
        let first = t.split(|c: char| !c.is_ascii_alphanumeric() && c != '_').next().unwrap_or("");
        let vhdl_decl = lo[..byte_col].trim().is_empty() && lo[byte_col + sym_lo.len()..].trim_start().starts_with(':');
        if DECL.contains(&first) || vhdl_decl || (lo.contains("module ") && lo.contains('(')) {
            return Some(at(byte_col, true));
        }
    }
    fallback
}

/// Byte position of `needle` as a whole identifier in `hay`.
fn ident_position(hay: &str, needle: &str) -> Option<usize> {
    if needle.is_empty() {
        return None;
    }
    let hb = hay.as_bytes();
    let nb = needle.as_bytes();
    let is_id = |b: u8| b.is_ascii_alphanumeric() || b == b'_';
    let mut i = 0;
    while i + nb.len() <= hb.len() {
        if &hb[i..i + nb.len()] == nb {
            let left_ok = i == 0 || !is_id(hb[i - 1]);
            let right_ok = i + nb.len() == hb.len() || !is_id(hb[i + nb.len()]);
            if left_ok && right_ok {
                return Some(i);
            }
        }
        i += 1;
    }
    None
}

/// Like `ident_position`, for the first place that is not inside square brackets.
fn ident_outside_brackets(hay: &str, needle: &str) -> Option<usize> {
    let mut from = 0;
    loop {
        let at = from + ident_position(&hay[from..], needle)?;
        if hay[..at].matches('[').count() <= hay[..at].matches(']').count() {
            return Some(at);
        }
        from = at + needle.len();
    }
}

fn contains_ident(hay: &str, needle: &str) -> bool {
    ident_position(hay, needle).is_some()
}

/// Byte spans of every line: (start, end excluding "\n"/"\r\n", end including terminator).
fn line_spans(text: &str) -> Vec<(usize, usize, usize)> {
    let mut v = Vec::new();
    let mut start = 0;
    let b = text.as_bytes();
    for (i, &c) in b.iter().enumerate() {
        if c == b'\n' {
            let end = if i > start && b[i - 1] == b'\r' { i - 1 } else { i };
            v.push((start, end, i + 1));
            start = i + 1;
        }
    }
    v.push((start, text.len(), text.len()));
    v
}

fn line_text(text: &str, line0: usize) -> &str {
    let spans = line_spans(text);
    spans.get(line0).map(|&(s, e, _)| &text[s..e]).unwrap_or("")
}

/// Toggle line comments on lines `first..=last` (0-based). Only those lines change; line
/// endings and the presence of a trailing newline are preserved.
fn toggle_comment_text(text: &str, first: usize, last: usize, prefix: &str) -> String {
    let spans = line_spans(text);
    if spans.is_empty() || first >= spans.len() {
        return text.to_string();
    }
    let last = last.min(spans.len() - 1).max(first);
    let bare = prefix.trim_end();
    let lines: Vec<&str> = (first..=last).map(|i| &text[spans[i].0..spans[i].1]).collect();
    let non_blank: Vec<&&str> = lines.iter().filter(|l| !l.trim().is_empty()).collect();
    if non_blank.is_empty() {
        return text.to_string();
    }
    let all_commented = non_blank.iter().all(|l| l.trim_start().starts_with(bare));
    let indent_of = |l: &str| l.len() - l.trim_start().len();
    let min_indent = non_blank.iter().map(|l| indent_of(l)).min().unwrap_or(0);
    let mut out = String::with_capacity(text.len() + lines.len() * prefix.len());
    out.push_str(&text[..spans[first].0]);
    for (k, l) in lines.iter().enumerate() {
        let i = first + k;
        if l.trim().is_empty() {
            out.push_str(l);
        } else if all_commented {
            let ws = indent_of(l);
            let rest = &l[ws..];
            let stripped = rest.strip_prefix(prefix).or_else(|| rest.strip_prefix(bare)).unwrap_or(rest);
            out.push_str(&l[..ws]);
            out.push_str(stripped);
        } else {
            let at = if l.is_char_boundary(min_indent) { min_indent } else { indent_of(l) };
            out.push_str(&l[..at]);
            out.push_str(prefix);
            out.push_str(&l[at..]);
        }
        out.push_str(&text[spans[i].1..spans[i].2]);
    }
    out.push_str(&text[spans[last].2..]);
    out
}

/// Duplicate 0-based line `line0` below itself, preserving line endings.
fn duplicate_line_text(text: &str, line0: usize) -> String {
    let spans = line_spans(text);
    let Some(&(s, e, full)) = spans.get(line0) else { return text.to_string() };
    let line = &text[s..e];
    let term = &text[e..full];
    let mut out = String::with_capacity(text.len() + line.len() + 2);
    if term.is_empty() {
        let nl = if text.contains("\r\n") { "\r\n" } else { "\n" };
        out.push_str(text);
        out.push_str(nl);
        out.push_str(line);
    } else {
        out.push_str(&text[..full]);
        out.push_str(line);
        out.push_str(term);
        out.push_str(&text[full..]);
    }
    out
}

/// Non-overlapping literal matches, with the editor's ASCII case and word rules.
/// Store starts only. The query length is shared, and the document already
/// indexes lines. Keeping byte and character offsets handles UTF-8 replacements.
fn find_matches(text: &str, query: &str, case: bool, word: bool) -> Vec<FindMatch> {
    if query.is_empty() {
        return Vec::new();
    }
    let folded_text;
    let folded_query;
    let (hay, needle) = if case {
        (text, query)
    } else {
        folded_text = text.to_ascii_lowercase();
        folded_query = query.to_ascii_lowercase();
        (folded_text.as_str(), folded_query.as_str())
    };
    let bytes = text.as_bytes();
    let is_id = |b: u8| b.is_ascii_alphanumeric() || b == b'_';
    let mut out = Vec::new();
    let mut last = 0;
    let mut chars = 0;
    let ascii = text.is_ascii();
    for (byte, _) in hay.match_indices(needle) {
        let end = byte + needle.len();
        if word && ((byte > 0 && is_id(bytes[byte - 1])) || (end < bytes.len() && is_id(bytes[end]))) {
            continue;
        }
        if ascii {
            chars = byte;
        } else {
            chars += text[last..byte].chars().count();
            last = byte;
        }
        out.push(FindMatch { byte, chars });
    }
    out
}

// =========================================================================
// UI
// =========================================================================

/// Result of one frame of the code area.
struct CodeFrame {
    changed: bool,
    cursor: Option<(usize, usize)>,
    caret_screen: Option<Pos2>,
    gutter_click: Option<usize>,
    offset: Vec2,
}

fn bar_frame(fill: Color32) -> egui::Frame {
    egui::Frame::none().fill(fill).inner_margin(Margin::symmetric(8.0, 4.0))
}

fn bottom_border(ui: &egui::Ui, rect: Rect) {
    ui.painter()
        .hline(rect.x_range(), rect.bottom() - 0.5, theme::stroke(1.0, pal().border));
}

fn toolbar_gap(ui: &mut egui::Ui) {
    ui.add_space(4.0);
    let (r, _) = ui.allocate_exact_size(Vec2::new(1.0, 18.0), Sense::hover());
    ui.painter().vline(r.center().x, r.y_range(), theme::stroke(1.0, pal().border));
    ui.add_space(4.0);
}

/// Kind label + colour for completion items and outline symbols.
fn kind_style(kind: &str) -> (&'static str, Color32) {
    let p = pal();
    match kind {
        "SNIP" => ("snippet", p.cat_bram),
        "PRIM" => ("primitive", p.cat_logic),
        "SIG" => ("symbol", p.cat_ff),
        "SYS" => ("system", p.cat_io),
        "DIR" => ("directive", p.cat_clock),
        "KW" => ("keyword", p.text_muted),
        "MOD" => ("module", p.cat_logic),
        "ENT" => ("entity", p.cat_logic),
        "ARC" => ("arch", p.cat_bram),
        "IN" => ("in", p.cat_ff),
        "OUT" => ("out", p.cat_io),
        "IO" => ("inout", p.cat_clock),
        "PAR" => ("param", p.cat_dsp),
        "BLK" => ("block", p.text_muted),
        "FN" => ("func", p.cat_bram),
        "PRC" => ("process", p.text_muted),
        _ => ("", p.text_muted),
    }
}

impl CodeEditor {
    pub fn ui(&mut self, ui: &mut egui::Ui) {
        self.ui_with_shortcuts(ui, true);
    }

    pub fn ui_with_shortcuts(&mut self, ui: &mut egui::Ui, shortcuts: bool) {
        if self.active >= self.tabs.len() {
            self.active = self.tabs.len().saturating_sub(1);
        }
        // External `highlight_line = Some(n)` means "go there".
        if self.highlight_line != self.last_highlight_seen {
            self.last_highlight_seen = self.highlight_line;
            if let Some(l) = self.highlight_line {
                if self.active < self.tabs.len() {
                    self.jump_to(self.active, l, None, true, true);
                }
            }
        }
        self.refresh_doc();
        if shortcuts { self.handle_shortcuts(ui); }
        self.refresh_doc();

        ui.scope(|ui| {
            ui.spacing_mut().item_spacing.y = 0.0;
            self.toolbar(ui);
            self.tab_strip(ui);
        });
        self.close_prompt(ui);
        if self.tabs.is_empty() {
            let clicked = theme::empty_state(
                ui,
                icon::FILE_CODE,
                "No open files",
                "Open a project or create a new file to start editing.",
                Some((icon::PLUS, "New Verilog file")),
            );
            if clicked {
                self.new_tab("top.v", STARTER_VERILOG, Lang::Verilog);
            }
            return;
        }
        if let Some(n) = self.tabs[self.active].notice.clone() {
            bar_frame(pal().info_soft).show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.horizontal(|ui| {
                    ui.label(RichText::new(icon::LOCK_SIMPLE).color(pal().info));
                    ui.label(RichText::new(n).color(pal().text));
                });
            });
        }
        self.refresh_doc(); // A click in the tab strip can change the active document.
        if self.show_find {
            self.find_bar(ui);
        }
        if self.show_goto {
            self.goto_bar(ui);
        }
        if self.show_find { self.refresh_find(); }

        let status_h = if self.show_status_bar { STATUS_H } else { 0.0 };
        let w = ui.available_width();
        let h = (ui.available_height() - status_h).max(80.0);
        let (area, _) = ui.allocate_exact_size(Vec2::new(w, h), Sense::hover());
        let outline_w = if self.show_outline { (w * 0.24).clamp(170.0, 260.0) } else { 0.0 };
        let code_rect = Rect::from_min_max(area.min, Pos2::new(area.right() - outline_w, area.bottom()));
        let frame = self.code_area(ui, code_rect);
        self.after_code_frame(frame);
        if self.show_outline {
            let orect = Rect::from_min_max(Pos2::new(code_rect.right(), area.top()), area.max);
            self.outline_panel(ui, orect);
        }
        self.autocomplete_popup(ui, code_rect);
        if self.show_status_bar {
            self.status_bar(ui);
        }
    }

    fn handle_shortcuts(&mut self, ui: &mut egui::Ui) {
        use egui::Key;
        if self.pending_close.is_none() && ui.input_mut(|i| take_alt_z(&mut i.events)) {
            self.wrap_lines = !self.wrap_lines;
        }
        if self.tabs.len() > 1 && self.pending_close.is_none() {
            let cycle = ui.input_mut(|i| {
                let ctrl = egui::Modifiers::COMMAND;
                // The plain combination also accepts Shift, so it comes last.
                i.consume_key(ctrl | egui::Modifiers::SHIFT, Key::Tab).then_some(true)
                    .or_else(|| i.consume_key(ctrl, Key::Tab).then_some(false))
            });
            if let Some(backwards) = cycle {
                let n = self.tabs.len();
                self.activate((self.active + if backwards { n - 1 } else { 1 }) % n);
                let id = egui::Id::new(("fpgaflow_editor_text", self.tabs[self.active].id));
                ui.memory_mut(|m| m.request_focus(id));
            }
        }
        let (save_all, save, find_proj, find, replace, f12, goto, comment, dup, ac, esc, f3, sf3) = ui.input(|i| {
            let ctrl = |key| pressed_with(i, key, |m| m.command);
            let ctrl_shift = |key, shift| pressed_with(i, key, |m| m.command && m.shift == shift);
            (
                ctrl_shift(Key::S, true),
                ctrl_shift(Key::S, false),
                ctrl_shift(Key::F, true),
                ctrl_shift(Key::F, false),
                ctrl(Key::H),
                i.key_pressed(Key::F12),
                ctrl(Key::G),
                ctrl(Key::Slash),
                ctrl(Key::D),
                ctrl(Key::Space),
                i.key_pressed(Key::Escape),
                pressed_with(i, Key::F3, |m| !m.shift),
                pressed_with(i, Key::F3, |m| m.shift),
            )
        });
        if save_all {
            let _ = self.save_all_interactive();
        } else if save {
            self.save_active();
        }
        if find_proj {
            self.request_project_search = true;
        } else if find || replace {
            self.show_find = true;
            self.show_replace |= replace;
            self.show_goto = false;
            self.find_focus = true;
            // Seed the query with the selection, like most editors.
            if let Some(tab) = self.tabs.get(self.active) {
                let (a, b) = (self.sel.0.min(self.sel.1), self.sel.0.max(self.sel.1));
                if b > a && b - a < 200 {
                    let s: String = tab.content.chars().skip(a).take(b - a).collect();
                    if !s.contains('\n') {
                        self.find_query = s;
                    }
                }
            }
        }
        if f3 {
            self.refresh_find();
            self.find_next(self.cursor_char_idx);
        } else if sf3 {
            self.refresh_find();
            self.find_prev();
        }
        if f12 {
            self.request_goto_def = true;
        }
        if goto {
            self.show_goto = true;
            self.show_find = false;
            self.goto_focus = true;
            self.goto_input.clear();
        }
        if comment {
            self.toggle_comment_active();
        }
        if dup {
            self.duplicate_current_line();
        }
        if ac {
            self.refresh_autocomplete(true);
        }
        if esc {
            if self.ac_open {
                self.ac_dismissed_prefix = self.ac_prefix.clone();
                self.ac_open = false;
            } else if self.pending_close.is_some() {
                self.pending_close = None;
            } else if self.show_find || self.show_goto {
                self.show_find = false;
                self.show_goto = false;
                if let Some(t) = self.tabs.get(self.active) {
                    let id = egui::Id::new(("fpgaflow_editor_text", t.id));
                    ui.memory_mut(|m| m.request_focus(id));
                }
            }
        }

        // Autocomplete navigation must run before the text area consumes the keys.
        let mut accept = false;
        if self.ac_open && !self.ac_items.is_empty() {
            let n = self.ac_items.len();
            if ui.input_mut(|i| i.consume_key(egui::Modifiers::NONE, Key::ArrowDown)) {
                self.ac_selected = (self.ac_selected + 1) % n;
                self.ac_scroll_to_sel = true;
            }
            if ui.input_mut(|i| i.consume_key(egui::Modifiers::NONE, Key::ArrowUp)) {
                self.ac_selected = if self.ac_selected == 0 { n - 1 } else { self.ac_selected - 1 };
                self.ac_scroll_to_sel = true;
            }
            if ui.input_mut(|i| i.consume_key(egui::Modifiers::NONE, Key::Tab)) {
                accept = true;
            }
        }
        if accept {
            self.accept_completion(self.ac_selected);
        }
    }

    fn toolbar(&mut self, ui: &mut egui::Ui) {
        let p = pal();
        let has_tab = self.active < self.tabs.len();
        let r = bar_frame(if p.dark { p.surface } else { p.panel }).show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.horizontal(|ui| {
                ui.spacing_mut().item_spacing.x = 2.0;
                let labels = ui.available_width() >= 660.0;
                if !labels { ui.spacing_mut().button_padding.x = 5.0; }
                ui.menu_button(RichText::new(icon::FILE_PLUS).size(16.0).color(p.text_muted), |ui| {
                    self.new_file_menu(ui);
                })
                .response
                .on_hover_text("New file");
                ui.add_enabled_ui(has_tab, |ui| {
                    let action = if labels {
                        theme::ghost_button(ui, icon::FLOPPY_DISK, "Save").on_hover_text("Save (Ctrl+S)")
                    } else {
                        theme::icon_button(ui, icon::FLOPPY_DISK, "Save (Ctrl+S)")
                    };
                    if action.clicked() {
                        self.save_active();
                    }
                });
                ui.add_enabled_ui(self.any_dirty(), |ui| {
                    if theme::icon_button(ui, icon::FILES, "Save all (Ctrl+Shift+S)").clicked() {
                        let _ = self.save_all_interactive();
                    }
                });
                toolbar_gap(ui);
                ui.add_enabled_ui(has_tab, |ui| {
                    let mut f = self.show_find;
                    if theme::icon_toggle(ui, &mut f, icon::MAGNIFYING_GLASS, "Find and replace (Ctrl+F)").clicked() {
                        self.show_find = f;
                        self.show_goto = false;
                        self.find_focus = f;
                    }
                    let mut g = self.show_goto;
                    if theme::icon_toggle(ui, &mut g, icon::HASH, "Go to line (Ctrl+G)").clicked() {
                        self.show_goto = g;
                        self.show_find = false;
                        self.goto_focus = g;
                        self.goto_input.clear();
                    }
                    if theme::icon_button(ui, icon::CROSSHAIR, "Go to definition (F12)").clicked() {
                        self.request_goto_def = true;
                    }
                });
                if theme::icon_button(ui, icon::LIST_MAGNIFYING_GLASS, "Search in project (Ctrl+Shift+F)").clicked() {
                    self.request_project_search = true;
                }
                toolbar_gap(ui);
                theme::icon_toggle(ui, &mut self.show_outline, icon::LIST_BULLETS, "Outline");
                theme::toggle_button(
                    ui, &mut self.wrap_lines, icon::ARROW_BEND_DOWN_LEFT, if labels { "Wrap" } else { "" },
                    "Wrap long lines in the editor (Alt+Z)",
                );
                toolbar_gap(ui);
                ui.add_enabled_ui(has_tab, |ui| {
                    let action = if labels {
                        theme::ghost_button(ui, icon::FLASK, "Testbench").on_hover_text("Generate testbench for this module")
                    } else {
                        theme::icon_button(ui, icon::FLASK, "Generate testbench for this module")
                    };
                    if action.clicked() {
                        self.generate_testbench_for_active();
                    }
                    let action = if labels {
                        theme::ghost_button(ui, icon::SEAL_CHECK, "Check").on_hover_text("Check syntax")
                    } else {
                        theme::icon_button(ui, icon::SEAL_CHECK, "Check syntax")
                    };
                    if action.clicked() {
                        self.request_lint = true;
                    }
                });
                if self.project_dir.is_some() {
                    let action = if labels {
                        theme::ghost_button(ui, icon::WAVEFORM, "Virtual FPGA")
                            .on_hover_text("Open active project in Virtual FPGA")
                    } else {
                        theme::icon_button(ui, icon::WAVEFORM, "Open active project in Virtual FPGA")
                    };
                    if action.clicked() {
                        self.request_virtual_fpga = true;
                    }
                }
            });
        });
        bottom_border(ui, r.response.rect);
    }

    fn new_file_menu(&mut self, ui: &mut egui::Ui) {
        ui.set_min_width(220.0);
        theme::section_label(ui, "HDL");
        let items: [(&str, &str, &str, Lang); 5] = [
            ("Verilog module", "module.v", STARTER_VERILOG, Lang::Verilog),
            ("SystemVerilog module", "module.sv", STARTER_SV, Lang::SystemVerilog),
            ("VHDL entity", "entity.vhd", STARTER_VHDL, Lang::Vhdl),
            ("Verilog testbench", "tb_counter.v", STARTER_TB_VERILOG, Lang::Verilog),
            ("VHDL testbench", "tb_counter.vhd", STARTER_TB_VHDL, Lang::Vhdl),
        ];
        for (label, file, body, lang) in items {
            if ui.button(label).clicked() {
                let n = self.unique_tab_name(file);
                self.new_tab(&n, body, lang);
                ui.close_menu();
            }
        }
        ui.separator();
        theme::section_label(ui, "Constraints");
        let cons = [
            ("iCE40 pins (.pcf)", "pins.pcf", "set_io clk 21\nset_io rst 1\nset_frequency clk 50\n", Lang::Pcf),
            (
                "ECP5 / MachXO pins (.lpf)",
                "pins.lpf",
                "LOCATE COMP \"clk\" SITE \"P3\";\nIOBUF PORT \"clk\" IO_TYPE=LVCMOS33;\nFREQUENCY PORT \"clk\" 50 MHZ;\n",
                Lang::Lpf,
            ),
            (
                "Gowin pins (.cst)",
                "pins.cst",
                "// Replace the example pin and voltage with the board wiring.\nIO_LOC \"clk\" 10;\nIO_PORT \"clk\" IO_TYPE=LVCMOS33;\n",
                Lang::Cst,
            ),
            (
                "Xilinx 7-series pins (.xdc)",
                "pins.xdc",
                "set_property -dict {PACKAGE_PIN W5 IOSTANDARD LVCMOS33} [get_ports clk]\ncreate_clock -period 10 [get_ports clk]\n",
                Lang::Xdc,
            ),
            (
                "Nexus pins (.pdc)",
                "pins.pdc",
                "ldc_set_location -site {E1} [get_ports clk]\nldc_set_port -iobuf {IO_TYPE=LVCMOS33} [get_ports clk]\ncreate_clock -name {clk} -period 20 [get_ports clk]\n",
                Lang::Pdc,
            ),
            (
                "Timing (.sdc)",
                "timing.sdc",
                "create_clock -name clk -period 20.0 [get_ports clk]\nset_input_delay -clock clk 2.0 [all_inputs]\nset_output_delay -clock clk 2.0 [all_outputs]\n",
                Lang::Sdc,
            ),
            ("Memory init (.hex)", "rom.hex", "00\n01\n02\n03\nAA\n55\nFF\n", Lang::Hex),
        ];
        for (label, file, body, lang) in cons {
            if ui.button(label).clicked() {
                let n = self.unique_tab_name(file);
                self.new_tab(&n, body, lang);
                ui.close_menu();
            }
        }
    }

    fn tab_strip(&mut self, ui: &mut egui::Ui) {
        if self.tabs.is_empty() {
            return;
        }
        let p = pal();
        let mut select: Option<usize> = None;
        let mut close: Option<usize> = None;
        let mut close_others: Option<usize> = None;
        let (strip, _) = ui.allocate_exact_size(Vec2::new(ui.available_width(), 32.0), Sense::hover());
        ui.painter().rect_filled(strip, 0.0, p.chrome);
        let mut viewport = strip;
        if self.tabs.len() > 1 {
            viewport.max.x -= 40.0;
            let menu_rect = Rect::from_min_max(viewport.right_top(), strip.right_bottom());
            let mut menu = ui.new_child(UiBuilder::new().max_rect(menu_rect).layout(Layout::right_to_left(Align::Center)));
            menu.spacing_mut().button_padding.x = 6.0;
            menu.menu_button(RichText::new(icon::CARET_DOWN).size(16.0), |ui| {
                ui.set_width(260.0);
                ui.style_mut().wrap_mode = Some(egui::TextWrapMode::Truncate);
                ui.label(theme::strong(format!("Open tabs ({})", self.tabs.len())));
                ui.separator();
                egui::ScrollArea::vertical().max_height(300.0).show(ui, |ui| {
                    for (i, tab) in self.tabs.iter().enumerate() {
                        let name = if tab.dirty { format!("{}  •", tab.name) } else { tab.name.clone() };
                        let response = ui.selectable_label(i == self.active, name);
                        if response.clicked() {
                            select = Some(i);
                            ui.close_menu();
                        }
                        if let Some(path) = &tab.path {
                            response.on_hover_ui(|ui| { ui.label(path.display().to_string()); });
                        }
                    }
                });
            }).response.on_hover_text("Open tabs  ·  Ctrl+Tab / Ctrl+Shift+Tab");
        }
        let mut child = ui.new_child(UiBuilder::new().max_rect(viewport).layout(Layout::left_to_right(Align::Center)));
        child.set_clip_rect(viewport.intersect(ui.clip_rect()));
        let errors = tab_errors(&self.diagnostics);
        let limit = (viewport.width() - 96.0).clamp(32.0, 250.0);
        let pixels_per_point = ui.ctx().pixels_per_point();
        self.tab_measures.resize_with(self.tabs.len(), TabMeasure::default);
        egui::ScrollArea::horizontal()
            .id_salt("fpgaflow_editor_tabs")
            .scroll_bar_visibility(egui::scroll_area::ScrollBarVisibility::AlwaysHidden)
            .show(&mut child, |ui| {
                ui.horizontal(|ui| {
                    ui.spacing_mut().item_spacing.x = 0.0;
                    // Reserve a single span for consecutive hidden tabs. Keep
                    // the widget IDs stable when the strip scrolls sideways.
                    let flush = |ui: &mut egui::Ui, count: usize, width: f32| {
                        if count > 0 {
                            ui.allocate_space(Vec2::new(width, 32.0));
                            ui.skip_ahead_auto_ids(count - 1);
                        }
                    };
                    let mut skipped = 0;
                    let mut span = 0.0;
                    for i in 0..self.tabs.len() {
                        let t = &self.tabs[i];
                        let active = i == self.active;
                        let errs = if errors.is_empty() {
                            0
                        } else {
                            errors.get(&t.name.to_ascii_lowercase()).copied().unwrap_or(0)
                        };
                        let measure = &mut self.tab_measures[i];
                        if !active && !measure.active && measure.name == t.name && measure.errors == errs
                            && measure.limit == limit && measure.pixels_per_point == pixels_per_point
                        {
                            let left = ui.cursor().left() + span;
                            if left >= viewport.right() || left + measure.width <= viewport.left() {
                                span += measure.width;
                                skipped += 1;
                                continue;
                            }
                        }
                        flush(ui, skipped, span);
                        skipped = 0;
                        span = 0.0;
                        let font = if active { theme::medium(12.5) } else { FontId::proportional(12.5) };
                        // The active dark-theme tab uses a light surface. Keep the
                        // language, diagnostics and unsaved markers legible on it.
                        let ink = if active && p.dark { &theme::LIGHT } else { p };
                        let name_col = if errs > 0 { ink.danger } else if active { ink.text } else { ink.text_muted };
                        let mut job = LayoutJob::simple_singleline(t.name.clone(), font, name_col);
                        job.wrap.max_width = limit;
                        job.wrap.max_rows = 1;
                        job.wrap.break_anywhere = true;
                        let galley = ui.fonts(|fonts| fonts.layout_job(job));
                        let err_galley = (errs > 0).then(|| {
                            ui.painter().layout_no_wrap(errs.to_string(), theme::medium(11.0), ink.danger)
                        });
                        let extra = err_galley.as_ref().map(|g| g.size().x + 6.0).unwrap_or(0.0);
                        let w = 12.0 + 8.0 + galley.size().x + extra + 8.0 + 16.0 + 8.0;
                        measure.name.clone_from(&t.name);
                        measure.errors = errs;
                        measure.active = active;
                        measure.limit = limit;
                        measure.pixels_per_point = pixels_per_point;
                        measure.width = w;
                        let (rect, resp) = ui.allocate_exact_size(Vec2::new(w, 32.0), Sense::click());
                        if active {
                            // Reveal once per selection or layout change, allowing manual scrolling afterwards.
                            let key = ui.id().with("active_tab_geometry");
                            let geometry = (t.id, rect.left() - ui.min_rect().left(), rect.width(), viewport.width());
                            let changed = ui.data_mut(|d| {
                                let last = d.get_temp_mut_or_default::<(u64, f32, f32, f32)>(key);
                                let changed = *last != geometry;
                                *last = geometry;
                                changed
                            });
                            if changed {
                                resp.scroll_to_me_animation(None, egui::style::ScrollAnimation::none());
                            }
                        }
                        if !ui.is_rect_visible(rect) { continue; }
                        resp.widget_info(|| egui::WidgetInfo::selected(
                            egui::WidgetType::SelectableLabel, ui.is_enabled(), active, &t.name,
                        ));
                        let close_rect = Rect::from_center_size(Pos2::new(rect.right() - 16.0, rect.center().y), Vec2::splat(18.0));
                        let hover = resp.hovered();
                        let over_close = ui.input(|i| i.pointer.hover_pos()).map(|q| close_rect.contains(q)).unwrap_or(false) && hover;
                        let painter = ui.painter();
                        if active {
                            painter.rect_filled(rect, 0.0, if p.dark { p.accent_hover } else { p.code_bg });
                            painter.hline(rect.x_range(), rect.top() + 1.5, theme::stroke(3.0, ink.accent));
                        } else if hover {
                            painter.rect_filled(rect, 0.0, p.surface_alt);
                        }
                        painter.vline(rect.right() - 0.5, rect.y_range(), theme::stroke(1.0, p.border));
                        if resp.has_focus() { theme::interaction_outline(ui, &resp); }
                        painter.circle_filled(Pos2::new(rect.left() + 14.0, rect.center().y), 3.5, t.lang.badge_on(ink));
                        let tx = rect.left() + 24.0;
                        painter.galley(Pos2::new(tx, rect.center().y - galley.size().y / 2.0), galley.clone(), name_col);
                        if let Some(g) = err_galley {
                            painter.galley(
                                Pos2::new(tx + galley.size().x + 6.0, rect.center().y - g.size().y / 2.0),
                                g,
                                ink.danger,
                            );
                        }
                        if over_close {
                            painter.rect_filled(close_rect, Rounding::same(4.0), ink.surface_alt);
                        }
                        if t.dirty && !over_close {
                            painter.circle_filled(close_rect.center(), 4.0, ink.text_muted);
                        } else if active || hover {
                            painter.text(
                                close_rect.center(),
                                egui::Align2::CENTER_CENTER,
                                icon::X,
                                FontId::proportional(12.0),
                                if over_close { ink.text } else { ink.text_faint },
                            );
                        }
                        let resp = resp.on_hover_cursor(egui::CursorIcon::PointingHand).on_hover_ui(|ui| {
                            if over_close {
                                ui.label(format!("Close {}", t.name));
                            } else {
                                ui.label(t.path.as_ref().map(|p| p.display().to_string())
                                    .unwrap_or_else(|| format!("{} (not saved yet)", t.name)));
                                if t.read_only { ui.label(theme::muted("Read-only")); }
                            }
                        });
                        if resp.clicked() {
                            if over_close {
                                close = Some(i);
                            } else {
                                select = Some(i);
                            }
                        }
                        if resp.middle_clicked() {
                            close = Some(i);
                        }
                        resp.context_menu(|ui| {
                            if ui.button("Close").clicked() {
                                close = Some(i);
                                ui.close_menu();
                            }
                            if ui.button("Close others").clicked() {
                                close_others = Some(i);
                                ui.close_menu();
                            }
                            if let Some(pp) = &t.path {
                                if ui.button("Copy path").clicked() {
                                    ui.output_mut(|o| o.copied_text = pp.display().to_string());
                                    ui.close_menu();
                                }
                            }
                        });
                    }
                    flush(ui, skipped, span);
                });
            });
        ui.painter().hline(strip.x_range(), strip.bottom() - 0.5, theme::stroke(1.0, p.divider));
        if let Some(i) = select {
            self.activate(i);
        }
        if let Some(i) = close {
            self.request_close_tab(i);
        }
        if let Some(keep) = close_others {
            let keep_id = self.tabs[keep].id;
            let mut i = 0;
            while i < self.tabs.len() {
                if self.tabs[i].id != keep_id && !self.tabs[i].dirty {
                    self.close_tab_discard(i);
                } else {
                    i += 1;
                }
            }
            if let Some(k) = self.tabs.iter().position(|t| t.id == keep_id) {
                self.activate(k);
            }
            if self.any_dirty() {
                self.info("Tabs with unsaved changes were kept open");
            }
        }
    }

    fn close_prompt(&mut self, ui: &mut egui::Ui) {
        let Some(id) = self.pending_close else { return };
        let Some(idx) = self.tabs.iter().position(|t| t.id == id) else {
            self.pending_close = None;
            return;
        };
        let p = pal();
        let name = self.tabs[idx].name.clone();
        let mut action = 0;
        let r = bar_frame(p.warning_soft).show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.horizontal(|ui| {
                ui.label(RichText::new(icon::WARNING).color(p.warning));
                ui.label(RichText::new(format!("Save changes to {name} before closing?")).color(p.text));
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if theme::ghost_button(ui, "", "Cancel").clicked() {
                        action = 3;
                    }
                    if theme::button(ui, "", "Don't save").clicked() {
                        action = 2;
                    }
                    if theme::button(ui, icon::FLOPPY_DISK, "Save").clicked() {
                        action = 1;
                    }
                });
            });
        });
        bottom_border(ui, r.response.rect);
        match action {
            1 => {
                let prev = self.active;
                self.active = idx;
                self.save_active();
                let still_dirty = self.tabs.get(idx).map(|t| t.dirty).unwrap_or(false);
                self.active = prev.min(self.tabs.len().saturating_sub(1));
                if !still_dirty {
                    self.close_tab_discard(idx);
                }
            }
            2 => self.close_tab_discard(idx),
            3 => self.pending_close = None,
            _ => {}
        }
    }

    fn find_bar(&mut self, ui: &mut egui::Ui) {
        let p = pal();
        self.refresh_find();
        let mut query_changed = false;
        let mut go_next = false;
        let mut go_prev = false;
        let mut opts_changed = false;
        let mut do_replace = false;
        let mut do_replace_all = false;
        let r = bar_frame(p.panel).show(ui, |ui| {
            ui.set_width(ui.available_width());
            let count_width = if self.find.matches.len() > 9_999 { 126.0 } else { 82.0 };
            let fw = (ui.available_width() * 0.30).min(ui.available_width() - count_width - 292.0).clamp(78.0, 280.0);
            ui.horizontal(|ui| {
                ui.spacing_mut().item_spacing.x = 4.0;
                let resp = theme::search_field(ui, &mut self.find_query, "Find", fw);
                if self.find_focus {
                    resp.request_focus();
                    self.find_focus = false;
                }
                if resp.changed() {
                    query_changed = true;
                }
                if resp.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter)) {
                    if ui.input(|i| pressed_with(i, egui::Key::Enter, |m| m.shift)) {
                        go_prev = true;
                    } else {
                        go_next = true;
                    }
                    resp.request_focus();
                }
                let n = self.find.matches.len();
                let count = if self.find_query.is_empty() {
                    String::new()
                } else if n == 0 {
                    "No results".to_string()
                } else if let Some(c) = self.find_cur {
                    format!("{} of {}", c + 1, n)
                } else {
                    format!("{n} result{}", if n == 1 { "" } else { "s" })
                };
                let col = if !self.find_query.is_empty() && n == 0 { p.danger } else { p.text_muted };
                ui.add_sized([count_width, 20.0], egui::Label::new(RichText::new(count).size(12.0).color(col)).truncate());
                ui.add_enabled_ui(n > 0, |ui| {
                    if theme::icon_button(ui, icon::CARET_UP, "Previous match (Shift+Enter)").clicked() {
                        go_prev = true;
                    }
                    if theme::icon_button(ui, icon::CARET_DOWN, "Next match (Enter)").clicked() {
                        go_next = true;
                    }
                });
                opts_changed |= theme::icon_toggle(ui, &mut self.find_case, icon::TEXT_AA, "Match case").clicked();
                opts_changed |= theme::icon_toggle(ui, &mut self.find_word, icon::TEXT_UNDERLINE, "Match whole word").clicked();
                theme::icon_toggle(ui, &mut self.show_replace, icon::ARROWS_LEFT_RIGHT, "Replace");
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if theme::icon_button(ui, icon::X, "Close (Esc)").clicked() {
                        self.show_find = false;
                    }
                });
            });
            if self.show_replace {
                ui.horizontal(|ui| {
                    ui.spacing_mut().item_spacing.x = 4.0;
                    egui::Frame::none()
                        .fill(p.input)
                        .stroke(theme::stroke(1.0, p.border))
                        .rounding(Rounding::same(6.0))
                        .inner_margin(Margin::symmetric(8.0, 3.0))
                        .show(ui, |ui| {
                            ui.horizontal(|ui| {
                                ui.label(RichText::new(icon::ARROWS_LEFT_RIGHT).color(p.text_faint));
                                ui.add(
                                    egui::TextEdit::singleline(&mut self.replace_with)
                                        .hint_text("Replace with")
                                        .frame(false)
                                        .desired_width(fw),
                                );
                            });
                        });
                    let editable = !self.tabs[self.active].read_only && !self.find.matches.is_empty();
                    ui.add_enabled_ui(editable, |ui| {
                        let hint = if self.find_cur.is_some() { "Replace the selected match and find the next one" } else { "Select the next match first" };
                        if theme::button(ui, "", "Replace").on_hover_text(hint).clicked() {
                            do_replace = true;
                        }
                        if theme::button(ui, "", "Replace all").on_hover_text("Replace all matches in this file. Ctrl+Z undoes the entire change.").clicked() {
                            do_replace_all = true;
                        }
                    });
                    if self.tabs[self.active].read_only {
                        ui.label(theme::faint("Read-only"));
                    }
                });
            }
        });
        bottom_border(ui, r.response.rect);
        if query_changed || opts_changed {
            self.refresh_find();
            if !self.find.matches.is_empty() {
                // Incremental search: select the first match at/after the selection start.
                self.find_next(self.sel.0.min(self.sel.1));
            }
        }
        if go_next {
            self.refresh_find();
            self.find_next(self.cursor_char_idx);
        }
        if go_prev {
            self.refresh_find();
            self.find_prev();
        }
        if do_replace {
            self.replace_current(ui.ctx());
        }
        if do_replace_all {
            self.replace_all(ui.ctx());
        }
    }

    fn goto_bar(&mut self, ui: &mut egui::Ui) {
        let p = pal();
        let mut go = false;
        let total = self.doc.line_count();
        let r = bar_frame(p.panel).show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.horizontal(|ui| {
                ui.spacing_mut().item_spacing.x = 6.0;
                ui.label(theme::muted("Go to line"));
                let resp = ui.add(
                    egui::TextEdit::singleline(&mut self.goto_input)
                        .hint_text(format!("1–{total}"))
                        .desired_width(90.0),
                );
                if self.goto_focus {
                    resp.request_focus();
                    self.goto_focus = false;
                }
                // The editor gets the focus in this frame, so it must not see the same key.
                if resp.lost_focus() && ui.input_mut(|i| i.consume_key(egui::Modifiers::NONE, egui::Key::Enter)) {
                    go = true;
                }
                ui.label(theme::faint(format!("of {total}")));
                if theme::button(ui, "", "Go").clicked() {
                    go = true;
                }
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if theme::icon_button(ui, icon::X, "Close (Esc)").clicked() {
                        self.show_goto = false;
                    }
                });
            });
        });
        bottom_border(ui, r.response.rect);
        if go {
            // Accept "120" or "120:5".
            let mut it = self.goto_input.trim().split(':');
            let line = it.next().and_then(|s| s.trim().parse::<usize>().ok());
            let col = it.next().and_then(|s| s.trim().parse::<usize>().ok()).unwrap_or(1);
            if let Some(l) = line {
                let c = col.saturating_sub(1);
                let idx = self.active;
                self.jump_to(idx, l.max(1), Some((c, c)), true, true);
                self.show_goto = false;
            }
        }
    }

    fn code_area(&mut self, ui: &mut egui::Ui, rect: Rect) -> CodeFrame {
        let p = pal();
        ui.painter().rect_filled(rect, 0.0, p.code_bg);
        let idx = self.active;
        let font = FontId::monospace(self.font_size);
        let gutter_font = FontId::monospace((self.font_size * 0.88).max(8.0));
        let (row_h, char_w, gchar_w) =
            ui.fonts(|f| (f.row_height(&font), f.glyph_width(&font, '0'), f.glyph_width(&gutter_font, '0')));
        let tab_id = self.tabs[idx].id;
        let line_count = self.doc.line_count();
        let digits = line_count.to_string().len().max(3);
        let gutter_w = digits as f32 * gchar_w + 30.0;
        let te_id = egui::Id::new(("fpgaflow_editor_text", tab_id));
        let ctx = ui.ctx().clone();

        // Caret placement / scrolling requested by goto, outline, find, F12, ...
        let wrap = self.wrap_lines;
        let mut scroll_to: Option<Vec2> = None;
        let mut reveal = None;
        if let Some(j) = self.pending_jump.take() {
            if j.tab_id == tab_id {
                let line = j.line.clamp(1, line_count);
                let (c0, c1) = j.cols.unwrap_or((0, 0));
                let a = self.doc.char_idx(line, c0);
                let b = self.doc.char_idx(line, c1);
                let mut st = egui::TextEdit::load_state(&ctx, te_id).unwrap_or_default();
                st.cursor.set_char_range(Some(CCursorRange::two(CCursor::new(a), CCursor::new(b))));
                egui::TextEdit::store_state(&ctx, te_id, st);
                if j.focus {
                    ctx.memory_mut(|m| m.request_focus(te_id));
                }
                if j.scroll && wrap {
                    // A logical line can span several rows. Wait for the actual layout.
                    reveal = Some(b);
                } else if j.scroll {
                    let y = ((line - 1) as f32 * row_h - rect.height() * 0.35).max(0.0);
                    let xpx = (b - self.doc.char_idx(line, 0)) as f32 * char_w;
                    let vis = rect.width() - gutter_w - 32.0;
                    let x = if xpx > vis { (xpx - vis * 0.5).max(0.0) } else { 0.0 };
                    scroll_to = Some(Vec2::new(x, y));
                }
                self.cursor_char_idx = b;
                self.sel = (a, b);
                let (l, c) = self.doc.line_col(b);
                self.cursor_line = l;
                self.cursor_col = c;
            } else if self.tabs.iter().any(|t| t.id == j.tab_id) {
                self.pending_jump = Some(j);
            }
        }
        if let Some(ci) = self.pending_cursor_idx.take() {
            let mut st = egui::TextEdit::load_state(&ctx, te_id).unwrap_or_default();
            st.cursor.set_char_range(Some(CCursorRange::one(CCursor::new(ci))));
            egui::TextEdit::store_state(&ctx, te_id, st);
            ctx.memory_mut(|m| m.request_focus(te_id));
        }

        // Diagnostics for this file: line -> (is_error, message)
        let mut diag_map: HashMap<usize, (bool, String)> = HashMap::new();
        {
            let name = &self.tabs[idx].name;
            for d in &self.diagnostics {
                if base_name(&d.file).eq_ignore_ascii_case(name) {
                    let e = diag_map.entry(d.line).or_insert((d.is_error, String::new()));
                    e.0 |= d.is_error;
                    if !e.1.is_empty() {
                        e.1.push('\n');
                    }
                    e.1.push_str(&format!(
                        "{} {}:{} — {}",
                        if d.is_error { "Error" } else { "Warning" },
                        d.line,
                        d.col,
                        d.message
                    ));
                }
            }
        }

        let highlight_line = self.highlight_line;
        let cur_line = self.cursor_line;
        let font_size = self.font_size;
        let want_caret_pos = self.ac_open;
        let find_cur = self.find_cur;
        let line_starts = &self.doc.line_starts;
        let CodeEditor { tabs, hl, find, show_find, .. } = self;
        let show_matches = *show_find;
        let tab = &mut tabs[idx];
        let lang = tab.lang;
        let read_only = tab.read_only;

        let mut child = ui.new_child(UiBuilder::new().max_rect(rect).layout(Layout::top_down(Align::Min)));
        let mut sa = egui::ScrollArea::new([!wrap, true])
            .id_salt(("fpgaflow_editor_scroll", tab_id))
            .animated(false)
            .auto_shrink([false, false]);
        if let Some(off) = scroll_to {
            sa = sa.scroll_offset(off);
        } else if wrap {
            sa = sa.horizontal_scroll_offset(0.0);
        }
        let mut result = CodeFrame { changed: false, cursor: None, caret_screen: None, gutter_click: None, offset: Vec2::ZERO };
        let out = sa.show(&mut child, |ui| {
            let viewport = ui.clip_rect();
            let bg_idx = ui.painter().add(Shape::Noop);
            let te_out = ui
                .horizontal_top(|ui| {
                    ui.spacing_mut().item_spacing.x = 0.0;
                    ui.add_space(gutter_w);
                    ui.visuals_mut().selection.bg_fill = p.selected;
                    let mut layouter = |ui: &egui::Ui, s: &str, width: f32| {
                        hl.galley(ui, s, lang, font_size, if wrap { width } else { f32::INFINITY })
                    };
                    let mut ro_text: &str;
                    let buffer: &mut dyn egui::TextBuffer = if read_only {
                        ro_text = tab.content.as_str();
                        &mut ro_text
                    } else {
                        &mut tab.content
                    };
                    egui::TextEdit::multiline(buffer)
                        .id(te_id)
                        .font(font.clone())
                        .lock_focus(true)
                        .frame(false)
                        .margin(Margin::symmetric(8.0, 4.0))
                        .desired_width((viewport.width() - gutter_w - 4.0).max(100.0))
                        .desired_rows(((viewport.height() / row_h) as usize).max(4))
                        .layouter(&mut layouter)
                        .show(ui)
                })
                .inner;
            result.changed = te_out.response.changed();
            let galley = te_out.galley.clone();
            let gpos = te_out.galley_pos;
            if let Some(cr) = te_out.cursor_range {
                result.cursor = Some((cr.primary.ccursor.index, cr.secondary.ccursor.index));
                if want_caret_pos {
                    let r = galley.pos_from_cursor(&cr.primary);
                    result.caret_screen = Some(gpos + r.left_bottom().to_vec2() + Vec2::new(0.0, 4.0));
                }
            }

            // Retain the visible source location when toggling Wrap or resizing
            // a pane, even when the user has scrolled far away from the caret.
            let anchor_id = te_id.with("wrap_anchor");
            let width = galley.job.wrap.max_width;
            let anchor = ui.data(|data| data.get_temp::<(f32, usize, Align)>(anchor_id));
            let target = reveal.map(|index| (index, Align::Center)).or_else(|| {
                let (old_width, index, align) = anchor?;
                (old_width != width && scroll_to.is_none()).then_some((index, align))
            });
            if let Some((index, align)) = target {
                let location = galley.pos_from_ccursor(CCursor::new(index)).translate(gpos.to_vec2());
                ui.scroll_to_rect(location, Some(align));
            }
            let source_line = |r: usize| if wrap { hl.wrapped_rows[r].0 + 1 } else { r + 1 };
            let row_top = viewport.top() - gpos.y;
            let row_bottom = viewport.bottom() - gpos.y;
            let first = galley.rows.partition_point(|row| row.max_y() < row_top);
            let last = galley.rows.partition_point(|row| row.min_y() <= row_bottom);
            if first < last {
                let caret = te_out.cursor_range.map(|range| range.primary);
                let (index, align) = if let Some(cursor) = caret.filter(|c| (first..last).contains(&c.rcursor.row)) {
                    (cursor.ccursor.index, Align::Center)
                } else {
                    let index = if wrap { hl.wrapped_rows[first].1 } else { line_starts.get(first).copied().unwrap_or(0) };
                    (index, Align::Min)
                };
                ui.data_mut(|data| data.insert_temp(anchor_id, (width, index, align)));
            }
            let line_at = |y: f32| {
                let r = galley.rows.partition_point(|row| row.max_y() <= y - gpos.y);
                (r < galley.rows.len() && y >= gpos.y).then(|| source_line(r))
            };
            let mut shapes: Vec<Shape> = Vec::new();
            for r in first..last {
                let row = &galley.rows[r];
                let ln = source_line(r);
                let full = Rect::from_x_y_ranges(
                    viewport.x_range(),
                    (gpos.y + row.min_y())..=(gpos.y + row.max_y()),
                );
                let fill = if let Some((err, _)) = diag_map.get(&ln) {
                    Some(if *err { p.danger_soft } else { p.warning_soft })
                } else if highlight_line == Some(ln) {
                    Some(p.accent_soft)
                } else if cur_line == ln {
                    Some(p.surface_alt.gamma_multiply(0.7))
                } else {
                    None
                };
                if let Some(c) = fill {
                    shapes.push(Shape::rect_filled(full, 0.0, c));
                }
            }
            if show_matches && !result.changed && !find.matches.is_empty() {
                // Intersect matches with each visible fragment. A match can begin on
                // the row above, or span several wrapped rows of a single long token.
                for r in first..last {
                    let row = &galley.rows[r];
                    let base = if wrap { hl.wrapped_rows[r].1 } else { line_starts[r] };
                    let len = row.char_count_excluding_newline();
                    let start = find.matches.partition_point(|m| m.chars + find.chars <= base);
                    let end = start + find.matches[start..].partition_point(|m| m.chars < base + len);
                    let from = start + find.matches[start..end].partition_point(|m| {
                        gpos.x + row.x_offset((m.chars + find.chars - base).min(len)) < viewport.left()
                    });
                    for (k, m) in find.matches[from..end].iter().enumerate() {
                        let x = gpos.x + row.x_offset(m.chars.saturating_sub(base));
                        if x > viewport.right() { break; }
                        let x_end = gpos.x + row.x_offset((m.chars + find.chars - base).min(len));
                        let bounds = Rect::from_min_max(
                            Pos2::new(x, gpos.y + row.min_y()), Pos2::new(x_end, gpos.y + row.max_y()),
                        );
                        if find_cur == Some(from + k) {
                            shapes.push(Shape::rect_filled(bounds, 2.0, p.warning.gamma_multiply(0.45)));
                            shapes.push(Shape::rect_stroke(bounds, 2.0, theme::stroke(1.0, p.warning)));
                        } else {
                            shapes.push(Shape::rect_filled(bounds, 2.0, p.warning_soft));
                        }
                    }
                }
            }
            ui.painter().set(bg_idx, Shape::Vec(shapes));

            // A jump can select a name on an already highlighted line. Its
            // outline remains visible when focus returns to the side pane.
            if let Some(range) = te_out.state.cursor.range(&galley).filter(|r| !r.is_empty()) {
                let [a, b] = range.sorted_cursors().map(|cursor| cursor.rcursor);
                if a.row == b.row && (first..last).contains(&a.row) {
                    let row = &galley.rows[a.row];
                    let bounds = Rect::from_min_max(
                        Pos2::new(gpos.x + row.x_offset(a.column) - 1.0, gpos.y + row.min_y()),
                        Pos2::new(gpos.x + row.x_offset(b.column) + 1.0, gpos.y + row.max_y()),
                    );
                    ui.painter().rect_stroke(bounds, 2.0, theme::stroke(1.0, p.accent));
                }
            }

            // Sticky gutter painted over the text so it stays put while scrolling sideways.
            let gutter = Rect::from_min_max(viewport.min, Pos2::new(viewport.left() + gutter_w, viewport.bottom()));
            let painter = ui.painter();
            painter.rect_filled(gutter, 0.0, if p.dark { p.bg } else { p.rail });
            painter.vline(gutter.right() - 0.5, gutter.y_range(), theme::stroke(1.0, p.border));
            for r in first..last {
                let row = &galley.rows[r];
                let ln = source_line(r);
                let cy = gpos.y + (row.min_y() + row.max_y()) * 0.5;
                if ln == cur_line {
                    let strip = Rect::from_min_max(
                        Pos2::new(gutter.left(), gpos.y + row.min_y()),
                        Pos2::new(gutter.right() - 1.0, gpos.y + row.max_y()),
                    );
                    painter.rect_filled(strip, 0.0, p.selected);
                    painter.rect_filled(strip.with_max_x(strip.left() + 2.0), 0.0, p.accent);
                }
                if wrap && r > 0 && !galley.rows[r - 1].ends_with_newline {
                    painter.text(
                        Pos2::new(gutter.right() - 10.0, cy), egui::Align2::RIGHT_CENTER,
                        icon::ARROW_BEND_DOWN_RIGHT, FontId::proportional(gutter_font.size), p.text_faint,
                    );
                    continue;
                }
                let diag = diag_map.get(&ln);
                let col = match diag {
                    Some((true, _)) => p.danger,
                    Some((false, _)) => p.warning,
                    None if ln == cur_line => p.text,
                    None => p.text_faint,
                };
                if let Some((err, _)) = diag {
                    painter.circle_filled(
                        Pos2::new(gutter.left() + 9.0, cy),
                        3.0,
                        if *err { p.danger } else { p.warning },
                    );
                }
                painter.text(
                    Pos2::new(gutter.right() - 10.0, cy),
                    egui::Align2::RIGHT_CENTER,
                    ln.to_string(),
                    gutter_font.clone(),
                    col,
                );
            }
            let gresp = ui.interact(gutter, te_id.with("gutter"), Sense::click());
            if let Some(pos) = gresp.hover_pos() {
                if let Some((_, msg)) = line_at(pos.y).and_then(|ln| diag_map.get(&ln)) {
                    gresp.clone().on_hover_text(msg);
                }
            }
            if gresp.clicked() {
                if let Some(pos) = gresp.interact_pointer_pos() {
                    result.gutter_click = line_at(pos.y);
                }
            }
        });
        result.offset = out.state.offset;
        result
    }

    fn after_code_frame(&mut self, f: CodeFrame) {
        self.last_scroll_offset = f.offset;
        let idx = self.active;
        if f.changed {
            if let Some(t) = self.tabs.get_mut(idx) {
                t.dirty = true;
            }
            self.bump_revision();
            self.set_highlight(None);
            self.refresh_doc();
        }
        let prev_caret = self.cursor_char_idx;
        if let Some((pri, sec)) = f.cursor {
            self.cursor_char_idx = pri;
            self.sel = (sec.min(pri), sec.max(pri));
            if let Some(m) = self.find_cur.and_then(|i| self.find.matches.get(i)) {
                if self.sel != (m.chars, m.chars + self.find.chars) {
                    self.find_cur = None;
                }
            }
            let (l, c) = self.doc.line_col(pri);
            self.cursor_line = l;
            self.cursor_col = c;
        }
        if !f.changed && self.cursor_char_idx != prev_caret {
            // The user moved the caret: drop the flash line and any stale completion popup.
            if self.highlight_line.is_some() && self.highlight_line != Some(self.cursor_line) {
                self.set_highlight(None);
            }
        }
        if f.changed {
            self.refresh_autocomplete(false);
        } else if self.ac_open && self.cursor_char_idx != self.ac_anchor {
            self.ac_open = false;
        }
        if let Some(p) = f.caret_screen {
            self.ac_caret_pos = Some(p);
        }
        if let Some(ln) = f.gutter_click {
            self.jump_to(idx, ln, None, true, false);
        }
    }

    fn outline_panel(&mut self, ui: &mut egui::Ui, rect: Rect) {
        let p = pal();
        ui.painter().rect_filled(rect, 0.0, p.panel);
        ui.painter().vline(rect.left() + 0.5, rect.y_range(), theme::stroke(1.0, p.divider));
        let mut child = ui.new_child(UiBuilder::new().max_rect(rect).layout(Layout::top_down(Align::Min)));
        child.shrink_clip_rect(rect);
        let doc = &mut self.doc;
        let symbols = doc.outline.get_or_insert_with(|| extract_outline(&doc.text, doc.lang.unwrap_or(Lang::Verilog)));
        let selected = current_symbol(symbols, self.cursor_line, self.cursor_col.saturating_sub(1));
        let reveal = selected.filter(|_| selected != doc.last_symbol);
        doc.last_symbol = selected;
        theme::pane_header(&mut child, theme::Pane::Files, |ui| {
            ui.label(RichText::new(icon::LIST_BULLETS).color(p.accent));
            ui.label(RichText::new("Outline").font(theme::semibold(13.0)).color(p.text));
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                if theme::icon_button(ui, icon::X, "Close outline").clicked() {
                    self.show_outline = false;
                }
                ui.label(theme::faint(symbols.len().to_string()));
            });
        });
        let mut jump = None;
        egui::Frame::none().inner_margin(Margin::symmetric(6.0, 2.0)).show(&mut child, |ui| {
            if symbols.is_empty() {
                ui.label(theme::faint("No symbols in this file"));
                return;
            }
            let row_h = 28.0;
            ui.spacing_mut().item_spacing.y = 2.0;
            let num_width = ui.fonts(|f| f.glyph_width(&FontId::monospace(11.0), '0'))
                * symbols.last().unwrap().line.to_string().len().max(2) as f32;
            egui::ScrollArea::vertical()
                .id_salt(("fpgaflow_editor_outline", doc.tab_id))
                .auto_shrink([false, false])
                .show_rows(ui, row_h, symbols.len(), |ui, range| {
                    if let Some(index) = reveal {
                        theme::reveal_row(ui, range.start, index, row_h);
                    }
                    for i in range {
                        let s = &symbols[i];
                        let (kind, col) = kind_style(s.kind);
                        let (r, resp) = ui.allocate_exact_size(Vec2::new(ui.available_width(), row_h), Sense::click());
                        let resp = resp.on_hover_cursor(egui::CursorIcon::PointingHand).on_hover_ui(|ui| {
                            ui.monospace(&s.name);
                            ui.label(format!("Jump to line {}, column {}", s.line, s.col + 1));
                        });
                        theme::list_row(ui, &resp, selected == Some(i));
                        ui.painter().text(
                            r.left_center() + Vec2::new(9.0, 0.0), egui::Align2::LEFT_CENTER,
                            kind, theme::medium(10.5), col,
                        );
                        let name = r.left_center() + Vec2::new(56.0, 0.0);
                        crate::widgets::paint_elided(ui, name, &s.name, FontId::monospace(12.0), p.text,
                            r.right() - name.x - num_width - 14.0);
                        ui.painter().text(
                            r.right_center() - Vec2::new(7.0, 0.0), egui::Align2::RIGHT_CENTER,
                            s.line.to_string(), FontId::monospace(11.0), p.text_faint,
                        );
                        if resp.clicked() {
                            jump = Some((s.line, s.columns()));
                        }
                    }
                });
        });
        if let Some((line, cols)) = jump {
            self.ac_open = false;
            self.jump_to(self.active, line, Some(cols), true, true);
        }
    }

    fn autocomplete_popup(&mut self, ui: &mut egui::Ui, code_rect: Rect) {
        if !self.ac_open || self.ac_items.is_empty() {
            return;
        }
        let p = pal();
        let mut pos = self.ac_caret_pos.unwrap_or_else(|| ui.min_rect().left_top() + Vec2::new(80.0, 60.0));
        // Prefer the code pane when a long line leaves little room to the right of the caret.
        let width = 330.0;
        pos.x = pos.x.min(code_rect.right() - width - 12.0).max(code_rect.left());
        let mut clicked: Option<usize> = None;
        let scroll_sel = std::mem::take(&mut self.ac_scroll_to_sel);
        egui::Area::new(egui::Id::new("fpgaflow_editor_autocomplete"))
            .order(egui::Order::Foreground)
            .fixed_pos(pos)
            .constrain(true)
            .show(ui.ctx(), |ui| {
                egui::Frame::none()
                    .fill(p.elevated)
                    .stroke(theme::stroke(1.0, p.border_strong))
                    .rounding(Rounding::same(8.0))
                    .shadow(ui.style().visuals.popup_shadow)
                    .inner_margin(Margin::same(4.0))
                    .show(ui, |ui| {
                        ui.set_width(width);
                        egui::ScrollArea::vertical()
                            .id_salt("fpgaflow_editor_ac_list")
                            .max_height(220.0)
                            .show(ui, |ui| {
                                for (i, item) in self.ac_items.iter().enumerate() {
                                    let sel = i == self.ac_selected;
                                    let (r, resp) = ui.allocate_exact_size(Vec2::new(ui.available_width(), 24.0), Sense::click());
                                    let resp = resp.on_hover_cursor(egui::CursorIcon::PointingHand).on_hover_ui(|ui| {
                                        ui.monospace(&item.label);
                                        if !item.detail.is_empty() { ui.label(&item.detail); }
                                    });
                                    theme::list_row(ui, &resp, sel);
                                    let (kind, col) = kind_style(item.kind);
                                    let detail = if item.detail.is_empty() { kind } else { &item.detail };
                                    let font = FontId::proportional(11.0);
                                    let width = r.width() - 28.0;
                                    let detail_w = ui.painter().layout_no_wrap(detail.to_owned(), font.clone(), col)
                                        .size().x.min(width * 0.48);
                                    crate::widgets::paint_elided(ui, r.left_center() + Vec2::new(10.0, 0.0),
                                        &item.label, FontId::monospace(12.0), p.text, width - detail_w);
                                    crate::widgets::paint_elided(ui, r.right_center() - Vec2::new(detail_w + 8.0, 0.0),
                                        detail, font, if sel { col } else { p.text_faint }, detail_w);
                                    if sel && scroll_sel {
                                        resp.scroll_to_me(None);
                                    }
                                    if resp.clicked() {
                                        clicked = Some(i);
                                    }
                                }
                            });
                        ui.add_space(2.0);
                        ui.label(theme::faint("Tab to insert · Esc to close").size(11.0));
                    });
            });
        if let Some(i) = clicked {
            self.accept_completion(i);
        }
    }

    fn status_bar(&mut self, ui: &mut egui::Ui) {
        let p = pal();
        let (rect, _) = ui.allocate_exact_size(Vec2::new(ui.available_width(), STATUS_H), Sense::hover());
        ui.painter().rect_filled(rect, 0.0, p.panel);
        ui.painter().hline(rect.x_range(), rect.top() + 0.5, theme::stroke(1.0, p.divider));
        let mut child = ui.new_child(
            UiBuilder::new()
                .max_rect(rect.shrink2(Vec2::new(10.0, 0.0)))
                .layout(Layout::left_to_right(Align::Center)),
        );
        let ui = &mut child;
        ui.spacing_mut().item_spacing.x = 6.0;
        let errs = self.diagnostics.iter().filter(|d| d.is_error).count();
        let warns = self.diagnostics.len() - errs;
        let small = |t: String, c: Color32| RichText::new(t).size(11.5).color(c);
        ui.label(small(icon::X_CIRCLE.to_string(), if errs > 0 { p.danger } else { p.text_faint }));
        ui.label(small(errs.to_string(), if errs > 0 { p.danger } else { p.text_muted }));
        ui.label(small(icon::WARNING.to_string(), if warns > 0 { p.warning } else { p.text_faint }));
        ui.label(small(warns.to_string(), if warns > 0 { p.warning } else { p.text_muted }))
            .on_hover_text("Problems from the last check");
        if let Some(e) = &self.error_msg {
            ui.add_space(8.0);
            ui.add(egui::Label::new(small(e.clone(), p.danger)).truncate());
        }
        let Some(tab) = self.tabs.get(self.active) else { return };
        let (lc, crlf, lang, ro) = ((self.cursor_line, self.cursor_col), tab.crlf, tab.lang.label(), tab.read_only);
        let sel_n = self.sel.1.saturating_sub(self.sel.0);
        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
            ui.spacing_mut().item_spacing.x = 14.0;
            ui.label(small(if crlf { "CRLF".into() } else { "LF".into() }, p.text_muted));
            ui.label(small("UTF-8".into(), p.text_muted));
            ui.label(small(lang.to_string(), p.text_muted));
            let pos = if sel_n > 0 {
                format!("Ln {}, Col {} ({} selected)", lc.0, lc.1, sel_n)
            } else {
                format!("Ln {}, Col {}", lc.0, lc.1)
            };
            ui.label(small(pos, p.text_muted));
            if ro {
                ui.label(small(format!("{}  Read-only", icon::LOCK_SIMPLE), p.text_muted));
            }
        });
    }
}

pub fn is_supported_filename(name: &str) -> bool {
    let s = name.to_lowercase();
    s == "makefile"
        || [
            ".v", ".sv", ".svh", ".vh", ".vhd", ".vhdl", ".pcf", ".lpf", ".pdc", ".sdc", ".xdc", ".cst", ".ccf", ".qsf", ".tcl", ".mk", ".cfg",
            ".hex", ".mem", ".json",
        ]
        .iter()
        .any(|e| s.ends_with(e))
}

/// Removes Alt+Z from the events. Linux also sends the letter as text right after the key, which would go into the file.
fn take_alt_z(events: &mut Vec<egui::Event>) -> bool {
    let (mut found, mut after_key) = (false, false);
    events.retain(|e| {
        let key = matches!(e, egui::Event::Key { key: egui::Key::Z, pressed: true, modifiers, .. }
            if modifiers.matches_logically(egui::Modifiers::ALT));
        let letter = after_key && matches!(e, egui::Event::Text(_));
        after_key = key;
        found |= key;
        !key && !letter
    });
    found
}

fn char_to_byte_idx(s: &str, char_idx: usize) -> usize {
    if char_idx >= s.len() || s.as_bytes()[..char_idx].is_ascii() {
        return char_idx.min(s.len());
    }
    s.char_indices().nth(char_idx).map(|(b, _)| b).unwrap_or(s.len())
}

fn word_before_char_idx(s: &str, char_idx: usize) -> String {
    let byte_end = char_to_byte_idx(s, char_idx);
    let prefix = &s[..byte_end];
    let mut start = byte_end;
    for (idx, ch) in prefix.char_indices().rev() {
        if ch.is_ascii_alphanumeric() || ch == '_' || ch == '$' || ch == '`' {
            start = idx;
            if ch == '$' || ch == '`' {
                break;
            }
        } else {
            break;
        }
    }
    prefix[start..].to_string()
}

/// Each block ends on a line boundary (except at EOF). Keep the source and ranges
/// together so suggestions can borrow names without copying every open tab's symbols.
struct SymbolBlock {
    text: Box<str>,
    words: Vec<std::ops::Range<usize>>,
}

fn folded(s: &str) -> impl Iterator<Item = u8> + '_ {
    s.bytes().map(|b| b.to_ascii_lowercase())
}

impl SymbolBlock {
    fn new(text: &str) -> Self {
        let mut words = Vec::new();
        let bytes = text.as_bytes();
        let mut i = 0;
        while i < bytes.len() {
            if !bytes[i].is_ascii_alphabetic() && bytes[i] != b'_' {
                i += 1;
                continue;
            }
            let start = i;
            i += 1;
            while i < bytes.len() && (bytes[i].is_ascii_alphanumeric() || bytes[i] == b'_') {
                i += 1;
            }
            if (2..=40).contains(&(i - start)) {
                words.push(start..i);
            }
        }
        words.sort_unstable_by(|a, b| {
            let (a, b) = (&text[a.clone()], &text[b.clone()]);
            folded(a).cmp(folded(b)).then_with(|| a.cmp(b))
        });
        words.dedup_by(|a, b| text[a.clone()] == text[b.clone()]);
        Self { text: text.into(), words }
    }

    fn matches<'a>(&'a self, prefix: &str, results: &mut Vec<&'a str>) {
        let first = self.words.partition_point(|r| folded(&self.text[r.clone()]).cmp(folded(prefix)).is_lt());
        for r in &self.words[first..] {
            let name = &self.text[r.clone()];
            if !name.get(..prefix.len()).is_some_and(|s| s.eq_ignore_ascii_case(prefix)) {
                break;
            }
            if name != prefix {
                results.push(name);
            }
        }
    }
}

#[derive(Default)]
struct SymbolIndex {
    blocks: Vec<SymbolBlock>,
}

impl SymbolIndex {
    fn update(&mut self, mut text: &str) {
        // Reuse whole lines on either side of an edit. A new character appended
        // to an unterminated line or the removal of a newline can join two tokens.
        const TARGET: usize = 8192;
        let mut left = 0;
        let mut right = self.blocks.len();
        for block in &self.blocks {
            let Some(rest) = text.strip_prefix(block.text.as_ref()) else { break };
            // Grow the last partial block as more lines are typed at EOF.
            if !rest.is_empty() && (!block.text.ends_with('\n') || (left + 1 == right && block.text.len() < TARGET)) {
                break;
            }
            text = rest;
            left += 1;
        }
        if left == right && text.is_empty() { return; }
        while right > left {
            let Some(rest) = text.strip_suffix(self.blocks[right - 1].text.as_ref()) else { break };
            // Keep a short insertion with its neighbor, even when repeated
            // lines could also match the old suffix.
            if !rest.is_empty() && (rest.len() < TARGET || !rest.ends_with('\n')) {
                break;
            }
            text = rest;
            right -= 1;
        }
        self.blocks.splice(left..right, std::iter::from_fn(|| {
            if text.is_empty() { return None; }
            let cut = text.as_bytes().get(TARGET..)
                .and_then(|tail| tail.iter().position(|&b| b == b'\n'))
                .map_or(text.len(), |i| TARGET + i + 1);
            let (part, remaining) = text.split_at(cut);
            text = remaining;
            Some(SymbolBlock::new(part))
        }));
    }
}

const MAX_COMPLETIONS: usize = 24;

fn build_completions(lang: Lang, prefix: &str) -> Vec<CompletionItem> {
    let mut out = Vec::new();
    let mut seen = BTreeSet::new();

    let mut push = |label: &str, insert: &str, kind: &'static str, detail: &str| {
        if out.len() < MAX_COMPLETIONS
            && label.get(..prefix.len()).is_some_and(|s| s.eq_ignore_ascii_case(prefix))
            && seen.insert(label.to_owned())
        {
            out.push(CompletionItem {
                label: label.to_string(),
                insert: insert.to_string(),
                kind,
                detail: detail.to_string(),
            });
        }
    };

    match lang {
        Lang::Verilog | Lang::SystemVerilog => {
            // Rich HDL Snippets
            push(
                "always_ff",
                "always_ff @(posedge clk) begin\n    if (rst) begin\n        \n    end else begin\n        \n    end\nend",
                "SNIP",
                "Clocked flip-flop block",
            );
            push(
                "always_comb",
                "always_comb begin\n    \nend",
                "SNIP",
                "Combinational block",
            );
            push(
                "always @(posedge clk)",
                "always @(posedge clk) begin\n    if (rst) begin\n        \n    end else begin\n        \n    end\nend",
                "SNIP",
                "Verilog clocked always",
            );
            push(
                "module",
                "module my_mod (\n    input  wire clk,\n    input  wire rst,\n    output reg  q\n);\n\nendmodule",
                "SNIP",
                "Module template",
            );
            push(
                "fsm",
                "localparam S_IDLE = 2'd0,\n           S_RUN  = 2'd1,\n           S_DONE = 2'd2;\nreg [1:0] state;\nalways @(posedge clk) begin\n    if (rst) state <= S_IDLE;\n    else case (state)\n        S_IDLE: state <= S_RUN;\n        S_RUN:  state <= S_DONE;\n        default: state <= S_IDLE;\n    endcase\nend",
                "SNIP",
                "Finite state machine",
            );
            push(
                "case",
                "case (sel)\n    2'd0: ;\n    default: ;\nendcase",
                "SNIP",
                "Case statement",
            );
            push(
                "generate",
                "genvar i;\ngenerate\n    for (i = 0; i < N; i = i + 1) begin : g_blk\n        \n    end\nendgenerate",
                "SNIP",
                "Generate for-loop",
            );
            push("initial_vcd", "initial begin\n    $dumpfile(\"wave.vcd\");\n    $dumpvars(0);\nend", "SNIP", "VCD waveform dump");
            push("clk_gen", "reg clk = 1'b0;\nalways #10 clk = ~clk; // 50 MHz", "SNIP", "50 MHz TB clock");

            // System tasks & compiler directives
            for (lbl, ins, det) in [
                ("$display", "$display(\"%0t: \", $time);", "Print formatted line"),
                ("$finish", "$finish;", "End simulation"),
                ("$dumpfile", "$dumpfile(\"wave.vcd\");", "Set VCD output file"),
                ("$dumpvars", "$dumpvars(0);", "Dump signals to VCD"),
                ("$readmemh", "$readmemh(\"rom.hex\", mem);", "Load hex memory file"),
                ("$readmemb", "$readmemb(\"rom.bin\", mem);", "Load bin memory file"),
                ("$clog2", "$clog2(N)", "Ceiling log2"),
                ("$signed", "$signed()", "Signed cast"),
                ("$unsigned", "$unsigned()", "Unsigned cast"),
                ("`timescale", "`timescale 1ns/1ps", "Simulation timescale"),
                ("`default_nettype", "`default_nettype none", "Require explicit nets"),
                ("`define", "`define NAME 1", "Macro definition"),
                ("`include", "`include \"defs.vh\"", "Include header"),
            ] {
                push(lbl, ins, "SYS", det);
            }

            // Lattice FPGA Hard Primitives
            for (lbl, ins, kind, det) in [
                ("SB_PLL40_CORE", "SB_PLL40_CORE #(\n    .FEEDBACK_PATH(\"SIMPLE\"),\n    .DIVR(4'd0),\n    .DIVF(7'd63),\n    .DIVQ(3'd4),\n    .FILTER_RANGE(3'd1)\n) u_pll (\n    .REFERENCECLK(clk_in),\n    .PLLOUTCORE(clk_out),\n    .LOCK(pll_lock),\n    .RESETB(1'b1),\n    .BYPASS(1'b0)\n);", "PRIM", "iCE40 PLL"),
                ("SB_MAC16", "SB_MAC16 u_dsp (\n    .CLK(clk),\n    .CE(1'b1),\n    .A(a),\n    .B(b),\n    .O(o)\n);", "PRIM", "iCE40UP 16x16 DSP"),
                ("SB_SPRAM256KA", "SB_SPRAM256KA u_spram (\n    .CLOCK(clk),\n    .ADDRESS(addr),\n    .DATAIN(wdata),\n    .MASKWREN(4'b1111),\n    .WREN(we),\n    .CHIPSELECT(1'b1),\n    .STANDBY(1'b0),\n    .SLEEP(1'b0),\n    .POWEROFF(1'b1),\n    .DATAOUT(rdata)\n);", "PRIM", "iCE40UP 256Kb SPRAM"),
                ("SB_GB", "SB_GB u_gb (.USER_SIGNAL_TO_GLOBAL_BUFFER(clk_in), .GLOBAL_BUFFER_OUTPUT(clk_glb));", "PRIM", "iCE40 Global Buffer"),
                ("SB_IO", "SB_IO #(.PIN_TYPE(6'b1010_01)) u_io (.PACKAGE_PIN(pad), .OUTPUT_ENABLE(oe), .D_OUT_0(dout), .D_IN_0(din));", "PRIM", "iCE40 Tristate IO"),
                ("EHXPLLL", "EHXPLLL #(\n    .CLKI_DIV(1),\n    .CLKFB_DIV(2),\n    .CLKOP_DIV(12)\n) u_pll (\n    .CLKI(clk_in),\n    .CLKFB(clk_out),\n    .CLKOP(clk_out),\n    .LOCK(pll_lock)\n);", "PRIM", "ECP5 PLL"),
                ("DP16KD", "DP16KD u_ebr ();", "PRIM", "ECP5 18Kb Block RAM"),
                ("MULT18X18D", "MULT18X18D u_mult ();", "PRIM", "ECP5 18x18 DSP"),
                ("OSCH", "OSCH #(.NOM_FREQ(\"26.60\")) u_osc (.STDBY(1'b0), .OSC(clk_int));", "PRIM", "MachXO2/3 Internal Osc"),
                ("OSCA", "OSCA #(.HF_CLK_DIV(\"4\")) u_osc (.HFOUTEN(1'b1), .HFCLKOUT(clk_int));", "PRIM", "Nexus Internal Osc"),
            ] {
                push(lbl, ins, kind, det);
            }

            // Keywords
            for &kw in VERILOG_KW {
                push(kw, kw, "KW", "Verilog keyword");
            }
            for &ty in VERILOG_TY {
                push(ty, ty, "KW", "HDL type/dir");
            }
        }
        Lang::Vhdl => {
            push("entity", "entity my_ent is\n    port (\n        clk : in  std_logic;\n        rst : in  std_logic;\n        q   : out std_logic_vector(7 downto 0)\n    );\nend entity my_ent;", "SNIP", "VHDL entity");
            push("architecture", "architecture rtl of my_ent is\n    signal r : unsigned(7 downto 0) := (others => '0');\nbegin\n\nend architecture rtl;", "SNIP", "VHDL architecture");
            push("process", "process (clk)\nbegin\n    if rising_edge(clk) then\n        if rst = '1' then\n            \n        else\n            \n        end if;\n    end if;\nend process;", "SNIP", "Clocked process");
            push("ieee", "library ieee;\nuse ieee.std_logic_1164.all;\nuse ieee.numeric_std.all;", "SNIP", "IEEE standard header");
            push("rising_edge", "rising_edge(clk)", "SNIP", "Clock rising edge");
            push("std_logic_vector", "std_logic_vector(7 downto 0)", "SNIP", "8-bit logic vector");
            push("unsigned", "unsigned(7 downto 0)", "SNIP", "8-bit unsigned");
            for &kw in VHDL_KW {
                push(kw, kw, "KW", "VHDL keyword");
            }
            for &ty in VHDL_TY {
                push(ty, ty, "KW", "IEEE type");
            }
        }
        Lang::Pcf => {
            push("set_io", "set_io -nowarn port_name PIN", "DIR", "Assign iCE40 pin");
            push("set_io_ff", "set_io_ff port_name PIN", "DIR", "Pin with IO FF");
            push("set_frequency", "set_frequency clk 50", "DIR", "Clock target MHz");
        }
        Lang::Lpf => {
            push("LOCATE COMP", "LOCATE COMP \"port\" SITE \"A1\";", "DIR", "Assign ECP5/XO pin");
            push("IOBUF PORT", "IOBUF PORT \"port\" IO_TYPE=LVCMOS33;", "DIR", "IO standard");
            push("FREQUENCY PORT", "FREQUENCY PORT \"clk\" 50 MHZ;", "DIR", "Clock target MHz");
            push("SYSCONFIG", "SYSCONFIG CONFIG_IOVOLTAGE=3.3;", "DIR", "Config bank");
        }
        Lang::Cst => {
            push("IO_LOC", "IO_LOC \"port\" 10;", "DIR", "Assign Gowin package pin");
            push("IO_PORT", "IO_PORT \"port\" IO_TYPE=LVCMOS33;", "DIR", "Gowin I/O standard");
        }
        Lang::Xdc => {
            push("set_property", "set_property -dict {PACKAGE_PIN W5 IOSTANDARD LVCMOS33} [get_ports clk]", "DIR", "Assign Xilinx 7-series pin and I/O standard");
            push("create_clock", "create_clock -period 10 [get_ports clk]", "DIR", "Clock period in ns");
        }
        Lang::Pdc => {
            push("ldc_set_location", "ldc_set_location -site {E1} [get_ports port]", "DIR", "Assign Nexus pin");
            push("ldc_set_port", "ldc_set_port -iobuf {IO_TYPE=LVCMOS33} [get_ports port]", "DIR", "IO standard");
            push("create_clock", "create_clock -name {clk} -period 20 [get_ports clk]", "DIR", "Clock period ns");
        }
        Lang::Sdc | Lang::Tcl => {
            push("create_clock", "create_clock -name clk -period 20.0 [get_ports clk]", "DIR", "Define clock");
            push("set_input_delay", "set_input_delay -clock clk 2.0 [get_ports din]", "DIR", "Input delay");
            push("set_output_delay", "set_output_delay -clock clk 2.0 [get_ports dout]", "DIR", "Output delay");
            push("set_false_path", "set_false_path -from [get_ports rst]", "DIR", "False path");
            push("set_max_delay", "set_max_delay 10.0 -from [get_ports a] -to [get_ports b]", "DIR", "Max path delay");
        }
        _ => {}
    }

    out
}

// =========================================================================
// Outline
// =========================================================================

pub fn extract_outline(code: &str, lang: Lang) -> Vec<OutlineSymbol> {
    let mut out = Vec::new();
    for (idx, raw) in code.lines().enumerate() {
        let ln = idx + 1;
        let t = raw.trim();
        if t.is_empty() || t.starts_with("//") || t.starts_with("--") || t.starts_with('#') {
            continue;
        }
        // Advance within a declaration so ports sharing a line have distinct targets.
        let mut byte = 0;
        let mut col = 0;
        let mut add = |kind, name: String| {
            let at = if kind == "BLK" {
                raw.len() - raw.trim_start().len()
            } else if let Some(at) = find_kw(raw, byte, &name) {
                at
            } else {
                return;
            };
            col += raw[byte..at].chars().count();
            byte = at + name.len();
            let start = col;
            col += name.chars().count();
            out.push(OutlineSymbol { kind, name, line: ln, col: start });
        };
        match lang {
            Lang::Verilog | Lang::SystemVerilog => {
                if let Some(rest) = strip_kw(t, "module").or_else(|| strip_kw(t, "macromodule")) {
                    let rest = strip_kw(rest, "automatic").or_else(|| strip_kw(rest, "static")).unwrap_or(rest);
                    let Some((name, tail)) = read_ident(rest.trim_start()) else { continue };
                    add("MOD", name.to_owned());
                    let mut tail = tail.trim_start();
                    if let Some(params) = tail.strip_prefix('#') {
                        let params = params.trim_start();
                        let Some(close) = match_bracket(params, 0) else { continue };
                        tail = params[close + 1..].trim_start();
                    }
                    if tail.starts_with('(') {
                        if let Some(end) = match_bracket(tail, 0) {
                            outline_ports(raw, &tail[1..end], ln, &mut out);
                        }
                    }
                } else if take_dir(t).is_some() {
                    outline_ports(raw, t, ln, &mut out);
                } else if t.starts_with("parameter ") || t.starts_with("localparam ") {
                    if let Some(name) = ident_before_eq(t) {
                        add("PAR", name);
                    }
                } else if t.starts_with("always") {
                    add("BLK", t.chars().take(28).collect());
                } else if t.starts_with("function ") || t.starts_with("task ") {
                    let head = t.split('(').next().unwrap_or(t);
                    if let Some(name) = last_ident_before_punct(head) {
                        add("FN", name);
                    }
                }
            }
            Lang::Vhdl => {
                let tl = t.to_ascii_lowercase();
                if tl.starts_with("entity ") && !tl.contains(" work.") {
                    if let Some(name) = first_ident(&t[7..]) {
                        add("ENT", name);
                    }
                } else if tl.starts_with("architecture ") {
                    if let Some(name) = first_ident(&t[13..]) {
                        add("ARC", name);
                    }
                } else if let Some((lhs, rhs)) = t.split_once(':') {
                    let r = rhs.trim_start().to_ascii_lowercase();
                    let kind = if r.starts_with("in ") || r.starts_with("in\t") {
                        Some("IN")
                    } else if r.starts_with("out ") || r.starts_with("buffer ") {
                        Some("OUT")
                    } else if r.starts_with("inout ") {
                        Some("IO")
                    } else if r.starts_with("process") {
                        Some("PRC")
                    } else {
                        None
                    };
                    if let Some(k) = kind {
                        for nm in lhs.split(',') {
                            if let Some(name) = first_ident(nm) {
                                add(k, name);
                            }
                        }
                    }
                } else if tl.starts_with("process") {
                    add("PRC", t[..7].to_string());
                }
            }
            _ => {}
        }
    }
    out
}

/// Keep the original name slices, including after a packed range or a direction change.
fn outline_ports(raw: &str, list: &str, line: usize, out: &mut Vec<OutlineSymbol>) {
    let mut kind = None;
    let mut byte = 0;
    let mut col = 0;
    for item in split_top(list, ',') {
        let mut rest = item.trim_start();
        if let Some((dir, tail)) = take_dir(rest) {
            kind = Some(match dir { "in" => "IN", "out" => "OUT", _ => "IO" });
            rest = tail;
        }
        let Some(kind) = kind else { continue };
        let (_, rest) = take_types(rest);
        let (_, rest) = take_range(rest);
        let Some((name, _)) = read_ident(rest.trim_start()) else { continue };
        let at = name.as_ptr() as usize - raw.as_ptr() as usize;
        col += raw[byte..at].chars().count();
        byte = at;
        out.push(OutlineSymbol { kind, name: name.into(), line, col });
    }
}

fn first_ident(s: &str) -> Option<String> {
    let t = s.trim_start();
    let end = t.find(|c: char| !c.is_ascii_alphanumeric() && c != '_').unwrap_or(t.len());
    if end > 0 {
        Some(t[..end].to_string())
    } else {
        None
    }
}

fn last_ident_before_punct(s: &str) -> Option<String> {
    let head = s.split("//").next().unwrap_or(s);
    let head = head.split('=').next().unwrap_or(head);
    let head = head.trim_end_matches(|c: char| c == ',' || c == ';' || c == ')' || c.is_whitespace());
    head.split(|c: char| !c.is_ascii_alphanumeric() && c != '_')
        .rfind(|w| !w.is_empty())
        .map(|w| w.to_string())
}

fn ident_before_eq(s: &str) -> Option<String> {
    let head = s.split('=').next()?;
    head.split(|c: char| !c.is_ascii_alphanumeric() && c != '_')
        .rfind(|w| !w.is_empty())
        .map(|w| w.to_string())
}

// =========================================================================
// HDL header parsing (Verilog / SystemVerilog / VHDL)
// =========================================================================

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct HdlParam {
    pub name: String,
    pub value: String,
    /// `localparam` (Verilog) — not overridable from outside.
    pub local: bool,
    /// VHDL generic type text (empty for Verilog).
    pub ty: String,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PortDecl {
    /// "in" | "out" | "inout"
    pub dir: String,
    pub name: String,
    /// Verilog: packed dimensions as written, e.g. "[WIDTH-1:0]". `None` for scalars.
    pub range: Option<String>,
    /// Verilog: data type keywords ("reg", "logic signed", ...). VHDL: full subtype text.
    pub ty: String,
    /// Width in bits when it can be evaluated (parameters are substituted).
    pub width: Option<usize>,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct ModuleHeader {
    pub name: String,
    pub params: Vec<HdlParam>,
    pub ports: Vec<PortDecl>,
    /// Other modules of the same file that this one instantiates.
    pub instantiates: Vec<String>,
}

/// Replace comments (and string contents' comment markers) with spaces, keeping newlines and
/// byte offsets.
fn strip_c_comments(code: &str) -> String {
    let b = code.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'"' {
            out.push(b[i]);
            i += 1;
            while i < b.len() && b[i] != b'"' && b[i] != b'\n' {
                if b[i] == b'\\' && i + 1 < b.len() {
                    out.push(b[i]);
                    i += 1;
                }
                out.push(b[i]);
                i += 1;
            }
            if i < b.len() {
                out.push(b[i]);
                i += 1;
            }
        } else if b[i] == b'/' && i + 1 < b.len() && b[i + 1] == b'/' {
            while i < b.len() && b[i] != b'\n' {
                out.push(b' ');
                i += 1;
            }
        } else if b[i] == b'/' && i + 1 < b.len() && b[i + 1] == b'*' {
            out.extend_from_slice(b"  ");
            i += 2;
            while i < b.len() && !(b[i] == b'*' && i + 1 < b.len() && b[i + 1] == b'/') {
                out.push(if b[i] == b'\n' { b'\n' } else { b' ' });
                i += 1;
            }
            if i < b.len() {
                out.extend_from_slice(b"  ");
                i += 2;
            }
        } else {
            out.push(b[i]);
            i += 1;
        }
    }
    // Only ASCII bytes were replaced by ASCII spaces, but a comment may have contained
    // multi-byte characters; replace any now-invalid sequences.
    String::from_utf8(out).unwrap_or_else(|e| String::from_utf8_lossy(e.as_bytes()).replace('\u{FFFD}', " "))
}

fn strip_vhdl_comments(code: &str) -> String {
    let mut out = String::with_capacity(code.len());
    for (i, line) in code.split('\n').enumerate() {
        if i > 0 {
            out.push('\n');
        }
        match line.find("--") {
            Some(p) => {
                out.push_str(&line[..p]);
                out.extend(std::iter::repeat_n(' ', line.len() - p));
            }
            None => out.push_str(line),
        }
    }
    out
}

fn is_ident_byte(b: u8) -> bool {
    b.is_ascii_alphanumeric() || b == b'_' || b == b'$'
}

/// Find keyword `kw` (whole word) in `s` starting at byte `from`.
fn find_kw(s: &str, from: usize, kw: &str) -> Option<usize> {
    let b = s.as_bytes();
    let mut i = from;
    while i < s.len() {
        let rel = s.get(i..)?.find(kw)?;
        let at = i + rel;
        let end = at + kw.len();
        let left_ok = at == 0 || !is_ident_byte(b[at - 1]);
        let right_ok = end >= b.len() || !is_ident_byte(b[end]);
        if left_ok && right_ok {
            return Some(at);
        }
        i = at + kw.len();
    }
    None
}

fn skip_ws(s: &str, mut i: usize) -> usize {
    let b = s.as_bytes();
    while i < b.len() && b[i].is_ascii_whitespace() {
        i += 1;
    }
    i
}

/// Identifier at the start of `s` and the rest.
fn read_ident(s: &str) -> Option<(&str, &str)> {
    let s = s.strip_prefix('\\').unwrap_or(s);
    let end = s
        .find(|c: char| !(c.is_ascii_alphanumeric() || c == '_' || c == '$'))
        .unwrap_or(s.len());
    if end == 0 || s.as_bytes()[0].is_ascii_digit() || s.as_bytes()[0] == b'$' {
        None
    } else {
        Some((&s[..end], &s[end..]))
    }
}

/// Index of the bracket matching the opener at `open` (one of `(`, `[`, `{`).
fn match_bracket(s: &str, open: usize) -> Option<usize> {
    let b = s.as_bytes();
    let mut depth = 0i32;
    let mut i = open;
    while i < b.len() {
        match b[i] {
            b'(' | b'[' | b'{' => depth += 1,
            b')' | b']' | b'}' => {
                depth -= 1;
                if depth == 0 {
                    return Some(i);
                }
            }
            b'"' => {
                i += 1;
                while i < b.len() && b[i] != b'"' {
                    i += 1;
                }
            }
            _ => {}
        }
        i += 1;
    }
    None
}

/// Split `s` on `sep` at bracket depth 0.
fn split_top(s: &str, sep: char) -> Vec<&str> {
    let mut out = Vec::new();
    let mut depth = 0i32;
    let mut start = 0;
    for (i, c) in s.char_indices() {
        match c {
            '(' | '[' | '{' => depth += 1,
            ')' | ']' | '}' => depth -= 1,
            _ if c == sep && depth <= 0 => {
                out.push(&s[start..i]);
                start = i + c.len_utf8();
            }
            _ => {}
        }
    }
    out.push(&s[start..]);
    out
}

/// `kw` as a whole word at the start of `t` -> rest.
fn strip_kw<'a>(t: &'a str, kw: &str) -> Option<&'a str> {
    let t = t.trim_start();
    let rest = t.strip_prefix(kw)?;
    if rest.is_empty() || !is_ident_byte(rest.as_bytes()[0]) {
        Some(rest)
    } else {
        None
    }
}

fn take_dir(t: &str) -> Option<(&'static str, &str)> {
    if let Some(r) = strip_kw(t, "input") {
        Some(("in", r))
    } else if let Some(r) = strip_kw(t, "output") {
        Some(("out", r))
    } else if let Some(r) = strip_kw(t, "inout") {
        Some(("inout", r))
    } else {
        None
    }
}

const TYPE_WORDS: &[&str] = &[
    "wire", "reg", "logic", "bit", "signed", "unsigned", "var", "tri", "tri0", "tri1", "wand", "wor",
    "supply0", "supply1", "uwire", "integer", "int", "byte", "shortint", "longint", "time", "real",
    "realtime", "shortreal",
];

/// Leading data-type keywords (and a user-defined type name if one is followed by another
/// identifier) -> (type text, rest).
fn take_types(t: &str) -> (String, &str) {
    let mut ty: Vec<&str> = Vec::new();
    let mut rest = t;
    loop {
        let r = rest.trim_start();
        match read_ident(r) {
            Some((w, after)) if TYPE_WORDS.contains(&w) => {
                ty.push(w);
                rest = after;
            }
            _ => break,
        }
    }
    // User-defined type (e.g. `state_t s` or `pkg::word_t [3:0] w`)?
    let r = rest.trim_start();
    if let Some((w, mut after)) = read_ident(r) {
        let mut full = w.to_string();
        while let Some(a) = after.strip_prefix("::") {
            match read_ident(a) {
                Some((w2, a2)) => {
                    full.push_str("::");
                    full.push_str(w2);
                    after = a2;
                }
                None => break,
            }
        }
        let a = after.trim_start();
        let next_is_name = a.starts_with('[') || read_ident(a).is_some();
        if next_is_name && ty.is_empty() {
            return (full, after);
        }
    }
    (ty.join(" "), rest)
}

/// Leading packed dimensions "[..][..]" -> (text, rest).
fn take_range(t: &str) -> (Option<String>, &str) {
    let mut rest = t.trim_start();
    let mut text = String::new();
    while rest.starts_with('[') {
        let Some(close) = match_bracket(rest, 0) else { break };
        text.push_str(&rest[..=close]);
        rest = rest[close + 1..].trim_start();
    }
    if text.is_empty() {
        (None, rest)
    } else {
        (Some(text), rest)
    }
}

fn type_default_width(ty: &str) -> Option<usize> {
    let words: Vec<&str> = ty.split_whitespace().collect();
    if words.iter().any(|w| matches!(*w, "real" | "realtime" | "shortreal")) {
        return None;
    }
    if words.iter().any(|w| matches!(*w, "integer" | "int")) {
        return Some(32);
    }
    if words.contains(&"byte") {
        return Some(8);
    }
    if words.contains(&"shortint") {
        return Some(16);
    }
    if words.iter().any(|w| matches!(*w, "longint" | "time")) {
        return Some(64);
    }
    if ty.contains("::") || (!ty.is_empty() && words.iter().all(|w| !TYPE_WORDS.contains(w))) {
        return None; // user-defined type
    }
    Some(1)
}

fn range_width(range: &str, env: &HashMap<String, i64>) -> Option<usize> {
    let mut total: usize = 1;
    let mut rest = range.trim();
    while rest.starts_with('[') {
        let close = match_bracket(rest, 0)?;
        let inner = &rest[1..close];
        let w = match split_top(inner, ':').as_slice() {
            [msb, lsb] => {
                let (m, l) = (eval_expr(msb, env)?, eval_expr(lsb, env)?);
                (m - l).unsigned_abs() as usize + 1
            }
            [n] => eval_expr(n, env)?.max(0) as usize,
            _ => return None,
        };
        total = total.checked_mul(w)?;
        rest = rest[close + 1..].trim_start();
    }
    Some(total)
}

/// Parameter list items ("parameter int W = 8, D = 4" / "WIDTH : integer := 8").
fn parse_param_items(text: &str, default_local: bool, out: &mut Vec<HdlParam>) {
    let mut local = default_local;
    for item in split_top(text, ',') {
        let mut t = item.trim();
        if let Some(r) = strip_kw(t, "parameter") {
            local = false;
            t = r;
        } else if let Some(r) = strip_kw(t, "localparam") {
            local = true;
            t = r;
        }
        let Some((lhs, rhs)) = t.split_once('=') else { continue };
        let lhs = lhs.trim();
        let (_, lhs_rest) = take_types(lhs);
        let (_, lhs_rest) = take_range(lhs_rest);
        let name = read_ident(lhs_rest.trim()).map(|(n, _)| n).or_else(|| {
            lhs.split(|c: char| !c.is_ascii_alphanumeric() && c != '_').rfind(|w| !w.is_empty())
        });
        if let Some(n) = name {
            if n == "type" {
                continue;
            }
            out.push(HdlParam { name: n.to_string(), value: rhs.trim().to_string(), local, ty: String::new() });
        }
    }
}

fn param_env(params: &[HdlParam], case_insensitive: bool) -> HashMap<String, i64> {
    let mut env = HashMap::new();
    for p in params {
        if let Some(v) = eval_expr(&p.value, &env) {
            let k = if case_insensitive { p.name.to_ascii_lowercase() } else { p.name.clone() };
            env.insert(k, v);
        }
    }
    env
}

/// Ports from a module header list (ANSI or names only) plus non-ANSI body declarations.
fn parse_port_list(list: Option<&str>, body: &str, env: &HashMap<String, i64>) -> Vec<PortDecl> {
    let items: Vec<&str> = list
        .map(|t| split_top(t, ','))
        .unwrap_or_default()
        .into_iter()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .collect();
    let mut ports = Vec::new();
    let ansi = items.iter().any(|it| take_dir(it).is_some());
    if ansi {
        let mut cur_dir: Option<&str> = None;
        let mut cur_range: Option<String> = None;
        let mut cur_ty = String::new();
        for it in items {
            let mut t = it;
            let dir_here = take_dir(t).map(|(d, r)| {
                t = r;
                d
            });
            let (ty, r) = take_types(t);
            let (range, r) = take_range(r);
            let Some((name, _)) = read_ident(r.trim_start()) else { continue };
            if let Some(d) = dir_here {
                cur_dir = Some(d);
                cur_range = range;
                cur_ty = ty;
            } else if range.is_some() || !ty.is_empty() {
                cur_range = range;
                cur_ty = ty;
            }
            let Some(d) = cur_dir else { continue };
            let width = match &cur_range {
                Some(rg) => range_width(rg, env),
                None => type_default_width(&cur_ty),
            };
            ports.push(PortDecl { dir: d.into(), name: name.to_string(), range: cur_range.clone(), ty: cur_ty.clone(), width });
        }
        return ports;
    }
    // Non-ANSI: names in the header, directions in the body.
    let mut decls: HashMap<String, PortDecl> = HashMap::new();
    let mut order_body: Vec<String> = Vec::new();
    for stmt in split_top(body, ';') {
        let Some((d, r)) = take_dir(stmt.trim()) else { continue };
        let (ty, r) = take_types(r);
        let (range, r) = take_range(r);
        for part in split_top(r, ',') {
            if let Some((name, _)) = read_ident(part.trim_start()) {
                let width = match &range {
                    Some(rg) => range_width(rg, env),
                    None => type_default_width(&ty),
                };
                order_body.push(name.to_string());
                decls.insert(
                    name.to_string(),
                    PortDecl { dir: d.into(), name: name.to_string(), range: range.clone(), ty: ty.clone(), width },
                );
            }
        }
    }
    let names: Vec<String> = items
        .iter()
        .filter_map(|it| read_ident(it.trim_start_matches('.')).map(|(n, _)| n.to_string()))
        .collect();
    let order = if names.is_empty() { order_body } else { names };
    for n in order {
        if let Some(p) = decls.remove(&n) {
            ports.push(p);
        }
    }
    ports
}

/// Parse every module header in a Verilog / SystemVerilog source.
pub fn parse_verilog_modules(code: &str) -> Vec<ModuleHeader> {
    let s = strip_c_comments(code);
    let mut mods = Vec::new();
    let mut bodies: Vec<String> = Vec::new();
    let mut i = 0;
    while i < s.len() {
        let m = match (find_kw(&s, i, "module"), find_kw(&s, i, "macromodule")) {
            (Some(a), Some(b)) => a.min(b),
            (Some(a), None) | (None, Some(a)) => a,
            (None, None) => break,
        };
        let kw_len = if s[m..].starts_with("macromodule") { 11 } else { 6 };
        let mut j = skip_ws(&s, m + kw_len);
        for life in ["automatic", "static"] {
            if let Some(r) = strip_kw(&s[j..], life) {
                j = s.len() - r.len();
                j = skip_ws(&s, j);
            }
        }
        let Some((name, _)) = read_ident(&s[j..]) else {
            i = m + kw_len;
            continue;
        };
        let name = name.to_string();
        j = skip_ws(&s, j + name.len());
        while let Some(r) = strip_kw(&s[j..], "import") {
            let semi = r.find(';').map(|k| s.len() - r.len() + k + 1).unwrap_or(s.len());
            j = skip_ws(&s, semi);
        }
        let mut params = Vec::new();
        if s[j..].starts_with('#') {
            j = skip_ws(&s, j + 1);
            if s[j..].starts_with('(') {
                if let Some(close) = match_bracket(&s, j) {
                    parse_param_items(&s[j + 1..close], false, &mut params);
                    j = skip_ws(&s, close + 1);
                }
            }
        }
        let mut port_text: Option<String> = None;
        if s[j..].starts_with('(') {
            if let Some(close) = match_bracket(&s, j) {
                port_text = Some(s[j + 1..close].to_string());
                j = close + 1;
            }
        }
        let semi = s[j..].find(';').map(|k| j + k).unwrap_or(j);
        let end = find_kw(&s, semi, "endmodule").unwrap_or(s.len());
        let body = s.get(semi + 1..end).unwrap_or("").to_string();
        for stmt in split_top(&body, ';') {
            let t = stmt.trim();
            if strip_kw(t, "parameter").is_some() {
                parse_param_items(t, false, &mut params);
            } else if strip_kw(t, "localparam").is_some() {
                parse_param_items(t, true, &mut params);
            }
        }
        let env = param_env(&params, false);
        let ports = parse_port_list(port_text.as_deref(), &body, &env);
        mods.push(ModuleHeader { name, params, ports, instantiates: Vec::new() });
        bodies.push(body);
        i = (end + "endmodule".len()).max(m + kw_len);
    }
    let names: Vec<String> = mods.iter().map(|m| m.name.clone()).collect();
    for (k, m) in mods.iter_mut().enumerate() {
        m.instantiates = names
            .iter()
            .enumerate()
            .filter(|(o, n)| *o != k && contains_ident(&bodies[k], n))
            .map(|(_, n)| n.clone())
            .collect();
    }
    mods
}

/// Top module of a single file: one that has ports and is not instantiated by another module.
pub fn pick_top_module(mods: &[ModuleHeader]) -> Option<&ModuleHeader> {
    let used: BTreeSet<&str> = mods.iter().flat_map(|m| m.instantiates.iter().map(|s| s.as_str())).collect();
    mods.iter()
        .find(|m| !m.ports.is_empty() && !used.contains(m.name.as_str()))
        .or_else(|| mods.iter().find(|m| !m.ports.is_empty()))
}

/// Guess the design's top module across several (file name, content) sources: a module or
/// entity with ports that no other source instantiates. Testbench files are ignored.
/// Returns (module name, file name).
pub fn guess_top_module(sources: &[(String, String)]) -> Option<(String, String)> {
    struct Cand {
        name: String,
        file: String,
        ports: usize,
    }
    let mut cands: Vec<Cand> = Vec::new();
    let mut bodies: Vec<String> = Vec::new();
    for (file, text) in sources {
        let low = file.to_ascii_lowercase();
        if low.starts_with("tb_") || low.contains("_tb.") {
            continue;
        }
        match Lang::from_name(file) {
            Lang::Verilog | Lang::SystemVerilog => {
                for m in parse_verilog_modules(text) {
                    cands.push(Cand { name: m.name, file: file.clone(), ports: m.ports.len() });
                }
                bodies.push(strip_c_comments(text));
            }
            Lang::Vhdl => {
                for e in parse_vhdl_entities(text) {
                    cands.push(Cand { name: e.name, file: file.clone(), ports: e.ports.len() });
                }
                bodies.push(strip_vhdl_comments(text).to_ascii_lowercase());
            }
            _ => {}
        }
    }
    let instantiated = |c: &Cand| {
        let n = c.name.to_ascii_lowercase();
        let all = bodies.join("\n");
        let lo = all.to_ascii_lowercase();
        // Verilog: `name [#(...)] inst (` ; VHDL: `entity work.name` / `component name`.
        lo.contains(&format!("work.{n}"))
            || lo.contains(&format!("component {n}"))
            || {
                let mut found = false;
                let mut from = 0;
                while let Some(p) = find_kw(&lo, from, &n) {
                    let before = lo[..p].trim_end();
                    let is_decl = before.ends_with("module")
                        || before.ends_with("entity")
                        || before.ends_with("end")
                        || before.ends_with("of")
                        || before.ends_with("endmodule :")
                        || before.ends_with("entity work.");
                    let after = lo[p + n.len()..].trim_start();
                    let looks_inst = after.starts_with('#') || read_ident(after).is_some();
                    if !is_decl && looks_inst && !before.ends_with('.') {
                        found = true;
                        break;
                    }
                    from = p + n.len();
                }
                found
            }
    };
    let pick = cands
        .iter()
        .find(|c| c.ports > 0 && !instantiated(c))
        .or_else(|| cands.iter().find(|c| c.ports > 0))?;
    Some((pick.name.clone(), pick.file.clone()))
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct VhdlEntity {
    pub name: String,
    pub generics: Vec<HdlParam>,
    pub ports: Vec<PortDecl>,
}

/// Parse VHDL entity declarations (generics and ports).
pub fn parse_vhdl_entities(code: &str) -> Vec<VhdlEntity> {
    let s = strip_vhdl_comments(code);
    let lo = s.to_ascii_lowercase();
    let mut out = Vec::new();
    let mut i = 0;
    while let Some(e) = find_kw(&lo, i, "entity") {
        let j = skip_ws(&lo, e + 6);
        let Some((name, _)) = read_ident(&s[j..]) else {
            i = e + 6;
            continue;
        };
        let name = name.to_string();
        let after = skip_ws(&lo, j + name.len());
        if strip_kw(&lo[after..], "is").is_none() {
            // `entity work.x` instantiation or similar.
            i = after;
            continue;
        }
        let body_start = after + 2;
        let end = find_kw(&lo, body_start, "end").unwrap_or(lo.len());
        let mut generics = Vec::new();
        let mut ports = Vec::new();
        let mut k = body_start;
        if let Some(g) = find_kw(&lo, k, "generic").filter(|g| *g < end) {
            let open = skip_ws(&lo, g + 7);
            if lo[open..].starts_with('(') {
                if let Some(close) = match_bracket(&s, open) {
                    for item in split_top(&s[open + 1..close], ';') {
                        let Some((lhs, rhs)) = item.split_once(':') else { continue };
                        let (ty, val) = match rhs.split_once(":=") {
                            Some((t, v)) => (t.trim(), v.trim()),
                            None => (rhs.trim(), ""),
                        };
                        for nm in lhs.split(',') {
                            if let Some(n) = first_ident(nm) {
                                generics.push(HdlParam { name: n, value: val.to_string(), local: false, ty: ty.to_string() });
                            }
                        }
                    }
                    k = close + 1;
                }
            }
        }
        let env = param_env(&generics, true);
        let end = find_kw(&lo, k, "end").unwrap_or(lo.len());
        if let Some(pk) = find_kw(&lo, k, "port").filter(|p| *p < end) {
            let open = skip_ws(&lo, pk + 4);
            if lo[open..].starts_with('(') {
                if let Some(close) = match_bracket(&s, open) {
                    for item in split_top(&s[open + 1..close], ';') {
                        let Some((lhs, rhs)) = item.split_once(':') else { continue };
                        let rhs = rhs.split(":=").next().unwrap_or(rhs).trim();
                        let rl = rhs.to_ascii_lowercase();
                        let (dir, ty) = if let Some(r) = strip_kw(&rl, "inout") {
                            ("inout", &rhs[rhs.len() - r.len()..])
                        } else if let Some(r) = strip_kw(&rl, "in") {
                            ("in", &rhs[rhs.len() - r.len()..])
                        } else if let Some(r) = strip_kw(&rl, "out").or_else(|| strip_kw(&rl, "buffer")) {
                            ("out", &rhs[rhs.len() - r.len()..])
                        } else {
                            ("in", rhs)
                        };
                        let ty = ty.trim().to_string();
                        let width = vhdl_type_width(&ty, &env);
                        for nm in lhs.split(',') {
                            if let Some(n) = first_ident(nm) {
                                ports.push(PortDecl { dir: dir.into(), name: n, range: None, ty: ty.clone(), width });
                            }
                        }
                    }
                }
            }
        }
        out.push(VhdlEntity { name, generics, ports });
        i = end.max(e + 6);
    }
    out
}

fn vhdl_type_width(ty: &str, env: &HashMap<String, i64>) -> Option<usize> {
    let lo = ty.to_ascii_lowercase();
    if let (Some(l), Some(r)) = (lo.find('('), lo.rfind(')')) {
        if r > l {
            let inner = &lo[l + 1..r];
            let (a, b) = if let Some(p) = find_kw(inner, 0, "downto") {
                (&inner[..p], &inner[p + 6..])
            } else {
                let p = find_kw(inner, 0, "to")?;
                (&inner[..p], &inner[p + 2..])
            };
            let (h, l) = (eval_expr(a, env)?, eval_expr(b, env)?);
            return Some((h - l).unsigned_abs() as usize + 1);
        }
    }
    match lo.trim() {
        "std_logic" | "std_ulogic" | "bit" | "boolean" => Some(1),
        "integer" | "natural" | "positive" => Some(32),
        _ => None,
    }
}

/// Small integer expression evaluator for ranges: numbers (incl. sized Verilog literals),
/// identifiers from `env` (VHDL lookups are lowercase), + - * / % ** << >>, parentheses,
/// `$clog2(x)`.
fn eval_expr(text: &str, env: &HashMap<String, i64>) -> Option<i64> {
    struct P<'a> {
        s: &'a [u8],
        i: usize,
        env: &'a HashMap<String, i64>,
    }
    impl P<'_> {
        fn ws(&mut self) {
            while self.i < self.s.len() && self.s[self.i].is_ascii_whitespace() {
                self.i += 1;
            }
        }
        fn eat(&mut self, t: &str) -> bool {
            self.ws();
            if self.s[self.i..].starts_with(t.as_bytes()) {
                self.i += t.len();
                true
            } else {
                false
            }
        }
        fn shift(&mut self) -> Option<i64> {
            let mut v = self.add()?;
            loop {
                if self.eat("<<") {
                    v = v.checked_shl(self.add()? as u32)?;
                } else if self.eat(">>") {
                    v = v.checked_shr(self.add()? as u32)?;
                } else {
                    return Some(v);
                }
            }
        }
        fn add(&mut self) -> Option<i64> {
            let mut v = self.mul()?;
            loop {
                if self.eat("+") {
                    v = v.checked_add(self.mul()?)?;
                } else if self.eat("-") {
                    v = v.checked_sub(self.mul()?)?;
                } else {
                    return Some(v);
                }
            }
        }
        fn mul(&mut self) -> Option<i64> {
            let mut v = self.pow()?;
            loop {
                self.ws();
                if self.s[self.i..].starts_with(b"**") {
                    return Some(v);
                }
                if self.eat("*") {
                    v = v.checked_mul(self.pow()?)?;
                } else if self.eat("/") {
                    v = v.checked_div(self.pow()?)?;
                } else if self.eat("%") {
                    v = v.checked_rem(self.pow()?)?;
                } else {
                    return Some(v);
                }
            }
        }
        fn pow(&mut self) -> Option<i64> {
            let b = self.unary()?;
            if self.eat("**") {
                let e = self.pow()?;
                return b.checked_pow(u32::try_from(e).ok()?);
            }
            Some(b)
        }
        fn unary(&mut self) -> Option<i64> {
            if self.eat("-") {
                return self.unary()?.checked_neg();
            }
            if self.eat("+") {
                return self.unary();
            }
            self.atom()
        }
        fn atom(&mut self) -> Option<i64> {
            self.ws();
            if self.eat("(") {
                let v = self.shift()?;
                return if self.eat(")") { Some(v) } else { None };
            }
            if self.eat("$clog2") {
                if !self.eat("(") {
                    return None;
                }
                let v = self.shift()?;
                if !self.eat(")") {
                    return None;
                }
                let mut r = 0i64;
                while (1i64 << r) < v {
                    r += 1;
                }
                return Some(r);
            }
            let st = self.i;
            let s = self.s;
            if st < s.len() && (s[st].is_ascii_digit() || s[st] == b'\'') {
                let mut i = st;
                while i < s.len() && (s[i].is_ascii_digit() || s[i] == b'_') {
                    i += 1;
                }
                if i < s.len() && s[i] == b'\'' {
                    i += 1;
                    if i < s.len() && (s[i] == b's' || s[i] == b'S') {
                        i += 1;
                    }
                    let radix = match s.get(i).map(|c| c.to_ascii_lowercase()) {
                        Some(b'h') => 16,
                        Some(b'b') => 2,
                        Some(b'o') => 8,
                        Some(b'd') => 10,
                        _ => return None,
                    };
                    i += 1;
                    let ds = i;
                    while i < s.len() && (s[i].is_ascii_hexdigit() || s[i] == b'_') {
                        i += 1;
                    }
                    let digits: String = std::str::from_utf8(&s[ds..i]).ok()?.replace('_', "");
                    self.i = i;
                    return i64::from_str_radix(&digits, radix).ok();
                }
                let digits: String = std::str::from_utf8(&s[st..i]).ok()?.replace('_', "");
                self.i = i;
                return digits.parse().ok();
            }
            let mut i = st;
            while i < s.len() && (s[i].is_ascii_alphanumeric() || s[i] == b'_') {
                i += 1;
            }
            if i == st {
                return None;
            }
            let name = std::str::from_utf8(&s[st..i]).ok()?;
            self.i = i;
            self.env
                .get(name)
                .or_else(|| self.env.get(&name.to_ascii_lowercase()))
                .copied()
        }
    }
    let mut p = P { s: text.as_bytes(), i: 0, env };
    let v = p.shift()?;
    p.ws();
    if p.i == p.s.len() {
        Some(v)
    } else {
        None
    }
}

// =========================================================================
// Testbench generation
// =========================================================================

fn is_clock_name(n: &str) -> bool {
    let l = n.to_ascii_lowercase();
    l == "clk" || l == "clock" || l.starts_with("clk") || l.ends_with("_clk") || l.contains("clock") || l.ends_with("clk_i")
}

fn is_reset_name(n: &str) -> bool {
    let l = n.to_ascii_lowercase();
    l.contains("rst") || l.contains("reset")
}

/// True when a reset port name denotes an active-low reset (`rst_n`, `resetn`, `nrst`,
/// `rst_b`, `rst_ni`, ...). `rst`, `reset`, `rst_in`, `rst_i`, `reset_sync` are active-high.
pub fn reset_is_active_low(name: &str) -> bool {
    let mut s = name.to_ascii_lowercase();
    for suf in ["_in", "_i", "_pad", "_sync", "_async", "_ext"] {
        if let Some(t) = s.strip_suffix(suf) {
            if t.contains("rst") || t.contains("reset") {
                s = t.to_string();
                break;
            }
        }
    }
    s.ends_with("_n")
        || s.ends_with("_b")
        || s.ends_with("_l")
        || s.ends_with("_ni")
        || s.ends_with("rstn")
        || s.ends_with("resetn")
        || s.ends_with("rst_bar")
        || s.starts_with("n_")
        || s.starts_with("nrst")
        || s.starts_with("nreset")
}

fn pick_clock_reset(ports: &[PortDecl]) -> (Option<String>, Option<String>) {
    let scalar_in = |p: &&PortDecl| p.dir == "in" && p.width.unwrap_or(1) == 1;
    let clk = ports
        .iter()
        .filter(scalar_in)
        .find(|p| p.name.eq_ignore_ascii_case("clk"))
        .or_else(|| ports.iter().filter(scalar_in).find(|p| is_clock_name(&p.name)))
        .map(|p| p.name.clone());
    let rst = ports
        .iter()
        .filter(scalar_in)
        .find(|p| is_reset_name(&p.name) && Some(&p.name) != clk.as_ref())
        .map(|p| p.name.clone());
    (clk, rst)
}

fn build_verilog_tb(m: &ModuleHeader, sv: bool, tb_ident: &str) -> String {
    let top = &m.name;
    let (clk, rst) = pick_clock_reset(&m.ports);
    let rst_low = rst.as_deref().map(reset_is_active_low).unwrap_or(false);
    let (assert_v, release_v) = if rst_low { ("1'b0", "1'b1") } else { ("1'b1", "1'b0") };
    let in_kw = if sv { "logic" } else { "reg " };
    let out_kw = if sv { "logic" } else { "wire" };
    let mut s = String::new();
    s.push_str("`timescale 1ns/1ps\n\n");
    s.push_str(&format!("module {tb_ident};\n"));
    if !m.params.is_empty() {
        s.push_str(&format!("    // Parameters of {top}\n"));
        for p in &m.params {
            s.push_str(&format!("    localparam {} = {};\n", p.name, p.value));
        }
        s.push('\n');
    }
    let decl_w = m
        .ports
        .iter()
        .map(|p| p.range.as_ref().map(|r| r.len() + 1).unwrap_or(0))
        .max()
        .unwrap_or(0);
    for p in &m.ports {
        let real = p.ty.contains("real");
        let rng = p.range.clone().unwrap_or_default();
        let kw = if real { "real" } else if p.dir == "in" { in_kw } else { out_kw };
        let pad = " ".repeat(decl_w.saturating_sub(rng.len() + usize::from(!rng.is_empty())));
        let rng = if rng.is_empty() { String::new() } else { format!("{rng} ") };
        if p.dir == "in" {
            let init = if Some(&p.name) == rst.as_ref() {
                assert_v.to_string()
            } else if real {
                "0.0".into()
            } else if Some(&p.name) == clk.as_ref() {
                "1'b0".into()
            } else {
                "'0".into()
            };
            let init = if !sv && init == "'0" { "0".to_string() } else { init };
            s.push_str(&format!("    {kw} {rng}{pad}{} = {init};\n", p.name));
        } else {
            s.push_str(&format!("    {kw} {rng}{pad}{};\n", p.name));
        }
    }
    s.push('\n');
    if let Some(c) = &clk {
        s.push_str(&format!("    always #10 {c} = ~{c}; // 50 MHz\n\n"));
    }
    let overridable: Vec<&HdlParam> = m.params.iter().filter(|p| !p.local).collect();
    if overridable.is_empty() {
        s.push_str(&format!("    {top} dut (\n"));
    } else {
        s.push_str(&format!("    {top} #(\n"));
        for (i, p) in overridable.iter().enumerate() {
            let comma = if i + 1 < overridable.len() { "," } else { "" };
            s.push_str(&format!("        .{0}({0}){comma}\n", p.name));
        }
        s.push_str("    ) dut (\n");
    }
    let name_w = m.ports.iter().map(|p| p.name.len()).max().unwrap_or(0);
    for (i, p) in m.ports.iter().enumerate() {
        let comma = if i + 1 < m.ports.len() { "," } else { "" };
        s.push_str(&format!("        .{:<w$} ({}){}\n", p.name, p.name, comma, w = name_w));
    }
    s.push_str("    );\n\n");
    s.push_str("    integer cyc;\n    initial begin\n");
    s.push_str("        $dumpfile(\"wave.vcd\");\n");
    s.push_str(&format!("        $dumpvars(0, {tb_ident});\n"));
    if let Some(r) = &rst {
        s.push_str(&format!("        {r} = {assert_v};\n"));
        match &clk {
            Some(c) => s.push_str(&format!("        repeat (4) @(posedge {c});\n")),
            None => s.push_str("        #40;\n"),
        }
        s.push_str(&format!("        {r} = {release_v};\n"));
    }
    s.push_str("        for (cyc = 0; cyc < 128; cyc = cyc + 1) begin\n");
    for p in &m.ports {
        if p.dir == "in" && Some(&p.name) != clk.as_ref() && Some(&p.name) != rst.as_ref() && !p.ty.contains("real") {
            s.push_str(&format!("            {} = $random;\n", p.name));
        }
    }
    match &clk {
        Some(c) => s.push_str(&format!("            @(posedge {c});\n")),
        None => s.push_str("            #20;\n"),
    }
    s.push_str("        end\n");
    s.push_str("        $display(\"PASS: simulation completed 128 cycles\");\n");
    s.push_str("        $finish;\n    end\nendmodule\n");
    s
}

fn vhdl_init(ty: &str) -> &'static str {
    let l = ty.to_ascii_lowercase();
    if l.starts_with("std_logic_vector") || l.starts_with("std_ulogic_vector") || l.starts_with("unsigned") || l.starts_with("signed") || l.starts_with("bit_vector") {
        " := (others => '0')"
    } else if l.starts_with("std_logic") || l.starts_with("std_ulogic") || l == "bit" {
        " := '0'"
    } else if l.starts_with("integer") || l.starts_with("natural") || l.starts_with("positive") {
        " := 0"
    } else if l == "boolean" {
        " := false"
    } else {
        ""
    }
}

fn build_vhdl_tb(e: &VhdlEntity, tb_ident: &str) -> String {
    let top = &e.name;
    let (clk, rst) = pick_clock_reset(&e.ports);
    let rst_low = rst.as_deref().map(reset_is_active_low).unwrap_or(false);
    let (assert_v, release_v) = if rst_low { ("'0'", "'1'") } else { ("'1'", "'0'") };
    let mut s = String::new();
    s.push_str("library ieee;\nuse ieee.std_logic_1164.all;\nuse ieee.numeric_std.all;\n\n");
    s.push_str(&format!("entity {tb_ident} is\nend entity {tb_ident};\n\n"));
    s.push_str(&format!("architecture sim of {tb_ident} is\n"));
    for g in &e.generics {
        let val = if g.value.is_empty() { "0".to_string() } else { g.value.clone() };
        s.push_str(&format!("    constant {} : {} := {};\n", g.name, g.ty, val));
    }
    let name_w = e.ports.iter().map(|p| p.name.len()).max().unwrap_or(0);
    for p in &e.ports {
        let init = if Some(&p.name) == rst.as_ref() {
            format!(" := {assert_v}")
        } else {
            vhdl_init(&p.ty).to_string()
        };
        s.push_str(&format!("    signal {:<w$} : {}{};\n", p.name, p.ty, init, w = name_w));
    }
    s.push_str("begin\n");
    if let Some(c) = &clk {
        s.push_str(&format!("    {c} <= not {c} after 10 ns; -- 50 MHz\n\n"));
    }
    s.push_str(&format!("    dut : entity work.{top}\n"));
    if !e.generics.is_empty() {
        s.push_str("        generic map (\n");
        for (i, g) in e.generics.iter().enumerate() {
            let comma = if i + 1 < e.generics.len() { "," } else { "" };
            s.push_str(&format!("            {0} => {0}{comma}\n", g.name));
        }
        s.push_str("        )\n");
    }
    s.push_str("        port map (\n");
    for (i, p) in e.ports.iter().enumerate() {
        let comma = if i + 1 < e.ports.len() { "," } else { "" };
        s.push_str(&format!("            {:<w$} => {}{}\n", p.name, p.name, comma, w = name_w));
    }
    s.push_str("        );\n\n    stim : process\n    begin\n");
    if let Some(r) = &rst {
        s.push_str(&format!("        {r} <= {assert_v};\n        wait for 50 ns;\n        {r} <= {release_v};\n"));
    }
    s.push_str("        wait for 1500 ns;\n        report \"PASS: VHDL simulation completed\";\n        std.env.stop;\n    end process;\nend architecture sim;\n");
    s
}

// =========================================================================
// Syntax highlighter
// =========================================================================

const VERILOG_KW: &[&str] = &[
    "module", "endmodule", "always", "always_ff", "always_comb", "always_latch",
    "begin", "end", "if", "else", "case", "casex", "casez", "endcase", "default",
    "for", "while", "repeat", "forever", "assign", "generate", "endgenerate",
    "function", "endfunction", "task", "endtask", "return", "initial",
    "posedge", "negedge", "edge", "or", "and", "not", "xor", "nand", "nor",
    "parameter", "localparam", "defparam", "genvar", "typedef", "struct", "enum",
    "packed", "union", "interface", "endinterface", "modport", "package", "endpackage",
    "import", "export", "unique", "priority", "assert", "property", "sequence",
    "disable", "iff", "wait", "fork", "join", "timescale",
];

const VERILOG_TY: &[&str] = &[
    "input", "output", "inout", "wire", "reg", "logic", "bit", "byte", "shortint",
    "int", "longint", "integer", "real", "time", "signed", "unsigned", "tri",
    "supply0", "supply1", "wand", "wor", "string", "void",
];

const LATTICE_PRIMS: &[&str] = &[
    "SB_LUT4", "SB_CARRY", "SB_DFF", "SB_DFFE", "SB_DFFR", "SB_DFFS", "SB_DFFSR",
    "SB_DFFSS", "SB_DFFESR", "SB_DFFESS", "SB_IO", "SB_GB", "SB_GB_IO",
    "SB_RAM40_4K", "SB_SPRAM256KA", "SB_MAC16", "SB_PLL40_CORE", "SB_PLL40_PAD",
    "SB_PLL40_2_PAD", "SB_PLL40_2F_CORE", "SB_HFOSC", "SB_LFOSC", "SB_RGBA_DRV",
    "TRELLIS_COMB", "TRELLIS_FF", "TRELLIS_IO", "DP16KD", "EHXPLLL", "MULT18X18D",
    "ALU54B", "OSCG", "DCCA", "ODDRX1F", "IDDRX1F", "OSCH", "EBR_B", "OXIDE_COMB",
    "OXIDE_FF", "SP16K", "PDPSC16K", "OSCA", "PLL_CORE", "MULT18X18",
];

const VHDL_KW: &[&str] = &[
    "library", "use", "entity", "is", "port", "generic", "end", "architecture", "of",
    "begin", "signal", "variable", "constant", "type", "subtype", "record", "array",
    "process", "if", "then", "elsif", "else", "case", "when", "others", "for", "in",
    "out", "inout", "buffer", "loop", "while", "generate", "component", "map",
    "downto", "to", "and", "or", "xor", "nand", "nor", "not", "sll", "srl", "sla",
    "sra", "rol", "ror", "mod", "rem", "with", "select", "wait", "until", "after",
    "report", "severity", "assert", "function", "procedure", "return", "package",
    "body", "all", "null", "open", "work", "rising_edge", "falling_edge",
];

const VHDL_TY: &[&str] = &[
    "std_logic", "std_logic_vector", "std_ulogic", "unsigned", "signed", "integer",
    "natural", "positive", "boolean", "bit", "bit_vector", "character", "string",
    "time", "real", "ieee", "std_logic_1164", "numeric_std", "std", "env",
];

const CONS_KW: &[&str] = &[
    "set_io", "set_io_ff", "set_frequency", "set_io_imp", "locate", "comp", "site",
    "iobuf", "port", "frequency", "mhz", "sysconfig", "block", "resetpaths",
    "set_property", "package_pin", "iostandard", "dict", "period",
    "asynchronous", "ldc_set_location", "ldc_set_port", "ldc_set_sysconfig",
    "ldc_set_attribute", "create_clock", "create_generated_clock", "set_input_delay",
    "set_output_delay", "set_false_path", "set_max_delay", "set_min_delay",
    "set_multicycle_path", "get_ports", "get_nets", "get_pins", "get_clocks",
    "all_inputs", "all_outputs", "all_clocks", "io_type", "pullmode", "drive",
    "slewrate", "opendrain", "diffresistor",
];

const TCL_MK_KW: &[&str] = &[
    "set", "proc", "if", "else", "elseif", "for", "foreach", "while", "return",
    "puts", "source", "expr", "list", "lappend", "dict", "array", "package",
    "PHONY", "ifeq", "ifneq", "endif", "define", "endef", "export", "include",
];

/// Builds a LayoutJob, merging adjacent runs with the same style into one section.
struct JobBuilder {
    job: LayoutJob,
    font: FontId,
    cur: Option<(Color32, bool)>,
    start: usize,
}

impl JobBuilder {
    fn new(font: FontId, cap: usize) -> Self {
        let mut job = LayoutJob::default();
        job.text.reserve(cap);
        Self { job, font, cur: None, start: 0 }
    }

    fn flush(&mut self) {
        if let Some((color, italics)) = self.cur {
            let end = self.job.text.len();
            if end > self.start {
                self.job.sections.push(LayoutSection {
                    leading_space: 0.0,
                    byte_range: self.start..end,
                    format: TextFormat { font_id: self.font.clone(), color, italics, ..Default::default() },
                });
            }
        }
        self.start = self.job.text.len();
    }

    fn push(&mut self, s: &str, color: Color32, italics: bool) {
        if s.is_empty() {
            return;
        }
        if self.cur != Some((color, italics)) {
            self.flush();
            self.cur = Some((color, italics));
        }
        self.job.text.push_str(s);
    }

    fn finish(mut self) -> LayoutJob {
        self.flush();
        self.job
    }
}

/// Use the editor's real syntax palette and font in the appearance dialog.
pub fn appearance_preview(ui: &mut egui::Ui, font_size: f32) {
    let example = "// Counter\nalways @(posedge clk)\n  q <= q + 1'b1;";
    theme::pane_preview(ui, highlight_code(example, Lang::Verilog, SyntaxColors::current(), font_size));
}

fn highlight_code(text: &str, lang: Lang, pal: SyntaxColors, font_size: f32) -> LayoutJob {
    let mut jb = JobBuilder::new(FontId::monospace(font_size), text.len());
    let mut in_block_comment = false;
    let c_like = matches!(lang, Lang::Verilog | Lang::SystemVerilog);

    for (line_idx, raw_line) in text.split('\n').enumerate() {
        if line_idx > 0 {
            jb.push("\n", pal.text, false);
        }
        let bytes = raw_line.as_bytes();
        let len = bytes.len();
        let mut i = 0;

        while i < len {
            if in_block_comment {
                if let Some(end_rel) = raw_line[i..].find("*/") {
                    let end = i + end_rel + 2;
                    jb.push(&raw_line[i..end], pal.comment, true);
                    in_block_comment = false;
                    i = end;
                } else {
                    jb.push(&raw_line[i..], pal.comment, true);
                    break;
                }
                continue;
            }

            // Comments
            let rest = &raw_line[i..];
            let line_comment = match lang {
                Lang::Verilog | Lang::SystemVerilog | Lang::Json | Lang::Plain => rest.starts_with("//"),
                Lang::Vhdl => rest.starts_with("--"),
                Lang::Pcf | Lang::Lpf | Lang::Pdc | Lang::Xdc | Lang::Cst | Lang::Sdc | Lang::Tcl | Lang::Makefile | Lang::Config | Lang::Hex => {
                    bytes[i] == b'#' || rest.starts_with("//")
                }
            };
            if line_comment && lang != Lang::Plain {
                jb.push(rest, pal.comment, true);
                break;
            }
            if (c_like || lang == Lang::Vhdl) && rest.starts_with("/*") {
                if let Some(end_rel) = raw_line[i + 2..].find("*/") {
                    let end = i + 2 + end_rel + 2;
                    jb.push(&raw_line[i..end], pal.comment, true);
                    i = end;
                } else {
                    in_block_comment = true;
                    jb.push(rest, pal.comment, true);
                    break;
                }
                continue;
            }

            let c = bytes[i] as char;

            // Strings
            if c == '"' && lang != Lang::Plain {
                let start = i;
                i += 1;
                while i < len {
                    if bytes[i] == b'\\' && i + 1 < len {
                        i += 2;
                        continue;
                    }
                    if bytes[i] == b'"' {
                        i += 1;
                        break;
                    }
                    i += 1;
                }
                let mut end = i.min(len);
                while end < len && !raw_line.is_char_boundary(end) {
                    end += 1;
                }
                i = end;
                jb.push(&raw_line[start..end], pal.string, false);
                continue;
            }

            // VHDL bit literal ('0') or attribute ('event)
            if lang == Lang::Vhdl && c == '\'' {
                if i + 2 < len && bytes[i + 2] == b'\'' {
                    jb.push(&raw_line[i..i + 3], pal.number, false);
                    i += 3;
                } else {
                    let start = i;
                    i += 1;
                    while i < len && (bytes[i].is_ascii_alphanumeric() || bytes[i] == b'_') {
                        i += 1;
                    }
                    jb.push(&raw_line[start..i], pal.macro_sys, false);
                }
                continue;
            }

            // Compiler directives / system tasks (`define, $display)
            if c_like && (c == '`' || c == '$') {
                let start = i;
                i += 1;
                while i < len && (bytes[i].is_ascii_alphanumeric() || bytes[i] == b'_') {
                    i += 1;
                }
                jb.push(&raw_line[start..i], pal.macro_sys, false);
                continue;
            }

            // Constraint flags (-nowarn, -site, -period)
            if matches!(lang, Lang::Pcf | Lang::Pdc | Lang::Xdc | Lang::Cst | Lang::Sdc | Lang::Tcl)
                && c == '-'
                && i + 1 < len
                && bytes[i + 1].is_ascii_alphabetic()
            {
                let start = i;
                i += 1;
                while i < len && (bytes[i].is_ascii_alphanumeric() || bytes[i] == b'_' || bytes[i] == b'-') {
                    i += 1;
                }
                jb.push(&raw_line[start..i], pal.macro_sys, false);
                continue;
            }

            // Memory files
            if lang == Lang::Hex && (c.is_ascii_hexdigit() || c == '@') {
                let start = i;
                i += 1;
                while i < len && (bytes[i].is_ascii_hexdigit() || bytes[i] == b'_') {
                    i += 1;
                }
                jb.push(&raw_line[start..i], if c == '@' { pal.macro_sys } else { pal.number }, false);
                continue;
            }

            // Numbers (8'hFF, 16'b1010_0011, '0, 3.14)
            if lang != Lang::Plain
                && (c.is_ascii_digit()
                    || (c_like
                        && c == '\''
                        && i + 1 < len
                        && matches!(bytes[i + 1], b'0' | b'1' | b'x' | b'X' | b'z' | b'Z' | b'b' | b'B' | b'h' | b'H' | b'd' | b'D' | b'o' | b'O' | b's' | b'S')))
            {
                let start = i;
                i += 1;
                while i < len {
                    let ch = bytes[i];
                    if ch.is_ascii_hexdigit()
                        || matches!(ch, b'_' | b'\'' | b'h' | b'H' | b'o' | b'O' | b'x' | b'X' | b'z' | b'Z' | b's' | b'S' | b'.')
                    {
                        i += 1;
                    } else {
                        break;
                    }
                }
                jb.push(&raw_line[start..i], pal.number, false);
                continue;
            }

            // Identifiers & keywords
            if c.is_ascii_alphabetic() || c == '_' {
                let start = i;
                i += 1;
                while i < len && (bytes[i].is_ascii_alphanumeric() || bytes[i] == b'_') {
                    i += 1;
                }
                let word = &raw_line[start..i];
                let col = match lang {
                    Lang::Verilog | Lang::SystemVerilog => {
                        if VERILOG_KW.contains(&word) {
                            pal.keyword
                        } else if VERILOG_TY.contains(&word) {
                            pal.ty
                        } else if LATTICE_PRIMS.contains(&word) {
                            pal.prim
                        } else {
                            pal.text
                        }
                    }
                    Lang::Vhdl => {
                        let wl = word.to_ascii_lowercase();
                        if VHDL_KW.contains(&wl.as_str()) {
                            pal.keyword
                        } else if VHDL_TY.contains(&wl.as_str()) {
                            pal.ty
                        } else if LATTICE_PRIMS.contains(&word) {
                            pal.prim
                        } else {
                            pal.text
                        }
                    }
                    Lang::Pcf | Lang::Lpf | Lang::Pdc | Lang::Xdc | Lang::Cst | Lang::Sdc => {
                        if CONS_KW.contains(&word.to_ascii_lowercase().as_str()) {
                            pal.keyword
                        } else {
                            pal.text
                        }
                    }
                    Lang::Tcl | Lang::Makefile => {
                        if TCL_MK_KW.contains(&word) {
                            pal.keyword
                        } else {
                            pal.text
                        }
                    }
                    Lang::Json => {
                        if matches!(word, "true" | "false" | "null") {
                            pal.keyword
                        } else {
                            pal.text
                        }
                    }
                    Lang::Config => {
                        if word.chars().all(|ch| ch.is_ascii_uppercase() || ch == '_' || ch.is_ascii_digit()) {
                            pal.keyword
                        } else {
                            pal.text
                        }
                    }
                    _ => pal.text,
                };
                jb.push(word, col, false);
                continue;
            }

            // Single character / punctuation
            let ch_len = raw_line[i..].chars().next().map(|ch| ch.len_utf8()).unwrap_or(1);
            let col = if lang != Lang::Plain
                && matches!(c, '(' | ')' | '[' | ']' | '{' | '}' | '<' | '>' | '=' | ';' | ':' | ',' | '+' | '-' | '*' | '&' | '|' | '^' | '~' | '!' | '?' | '@' | '#')
            {
                pal.punct
            } else {
                pal.text
            };
            jb.push(&raw_line[i..i + ch_len], col, false);
            i += ch_len;
        }
    }
    jb.finish()
}

// =========================================================================
// Tests
// =========================================================================

#[cfg(test)]
mod tests {
    use super::*;

    const CRC8_HEADER: &str = "module crc8 (input clk, input rst, input [7:0] din, input [2:0] sel, output reg [7:0] dout, output reg [7:0] par);\nendmodule\n";

    fn port<'a>(m: &'a ModuleHeader, n: &str) -> &'a PortDecl {
        m.ports.iter().find(|p| p.name == n).unwrap_or_else(|| panic!("no port {n}"))
    }

    #[test]
    fn one_line_ansi_header() {
        let mods = parse_verilog_modules(CRC8_HEADER);
        assert_eq!(mods.len(), 1);
        let m = &mods[0];
        assert_eq!(m.name, "crc8");
        let names: Vec<&str> = m.ports.iter().map(|p| p.name.as_str()).collect();
        assert_eq!(names, ["clk", "rst", "din", "sel", "dout", "par"]);
        assert_eq!(port(m, "din").width, Some(8));
        assert_eq!(port(m, "sel").width, Some(3));
        assert_eq!(port(m, "dout").dir, "out");
        assert_eq!(port(m, "dout").ty, "reg");
        assert_eq!(port(m, "clk").width, Some(1));
    }

    #[test]
    fn real_crc8_design_file() {
        let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../designs/crc8_hx1k/crc8.v");
        let Ok(code) = fs::read_to_string(&path) else { return };
        let mods = parse_verilog_modules(&code);
        let m = pick_top_module(&mods).expect("top");
        assert_eq!(m.name, "crc8");
        assert_eq!(m.ports.len(), 6);
        let tb = build_verilog_tb(m, false, "tb_crc8");
        assert!(tb.contains(".din"));
        assert!(tb.contains("reg  [7:0] din"), "{tb}");
    }

    #[test]
    fn parameterised_widths_and_shared_ranges() {
        let code = "module fifo #(parameter WIDTH = 16, parameter DEPTH = 32, localparam AW = $clog2(DEPTH)) (\n  input wire clk, rst_in,\n  input wire [WIDTH-1:0] wdata, wdata2,\n  output logic [AW:0] level, // comment, with comma\n  output [WIDTH/2-1:0] half\n);\nendmodule";
        let m = &parse_verilog_modules(code)[0];
        assert_eq!(m.params.len(), 3);
        assert!(m.params[2].local);
        assert_eq!(port(m, "rst_in").dir, "in");
        assert_eq!(port(m, "rst_in").width, Some(1));
        assert_eq!(port(m, "wdata").width, Some(16));
        assert_eq!(port(m, "wdata2").width, Some(16));
        assert_eq!(port(m, "wdata2").range.as_deref(), Some("[WIDTH-1:0]"));
        assert_eq!(port(m, "level").width, Some(6));
        assert_eq!(port(m, "half").width, Some(8));
        let tb = build_verilog_tb(m, false, "tb_fifo");
        assert!(tb.contains("localparam WIDTH = 16;"));
        assert!(tb.contains("[WIDTH-1:0]"));
        assert!(tb.contains(".WIDTH(WIDTH)"));
        assert!(!tb.contains(".AW(AW)"), "localparams must not be overridden");
        // rst_in is active-high
        assert!(tb.contains("rst_in = 1'b1;"));
        assert!(tb.contains("rst_in = 1'b0;"));
    }

    #[test]
    fn non_ansi_header_and_body_decls() {
        let code = "module old(a, b, y, clk);\n  parameter N = 4;\n  input clk;\n  input [N-1:0] a, b;\n  output reg [N:0] y;\n  always @(posedge clk) y <= a + b;\nendmodule\n";
        let m = &parse_verilog_modules(code)[0];
        let names: Vec<&str> = m.ports.iter().map(|p| p.name.as_str()).collect();
        assert_eq!(names, ["a", "b", "y", "clk"]);
        assert_eq!(port(m, "a").width, Some(4));
        assert_eq!(port(m, "b").width, Some(4));
        assert_eq!(port(m, "y").width, Some(5));
        assert_eq!(port(m, "y").dir, "out");
        assert_eq!(m.params[0].name, "N");
    }

    #[test]
    fn top_module_skips_instantiated_submodules() {
        let code = "module sub(input a, output y); assign y = a; endmodule\nmodule top(input clk, output q); sub u_sub (.a(clk), .y(q)); endmodule\n";
        let mods = parse_verilog_modules(code);
        assert_eq!(mods.len(), 2);
        assert_eq!(pick_top_module(&mods).unwrap().name, "top");
        let srcs = vec![
            ("sub.v".to_string(), "module sub(input a, output y); endmodule".to_string()),
            ("top.v".to_string(), "module top(input clk, output q);\n sub u0 (.a(clk), .y(q));\nendmodule".to_string()),
            ("tb_top.v".to_string(), "module tb_top; top dut(); endmodule".to_string()),
        ];
        assert_eq!(guess_top_module(&srcs), Some(("top".into(), "top.v".into())));
    }

    #[test]
    fn reset_polarity() {
        for n in ["rst", "reset", "rst_in", "rst_i", "reset_sync", "srst"] {
            assert!(!reset_is_active_low(n), "{n} should be active-high");
        }
        for n in ["rst_n", "rstn", "resetn", "reset_n", "nrst", "rst_b", "rst_ni", "rst_n_i", "areset_n"] {
            assert!(reset_is_active_low(n), "{n} should be active-low");
        }
        let m = &parse_verilog_modules("module m(input clk, input rst_n, output q); endmodule")[0];
        let tb = build_verilog_tb(m, false, "tb_m");
        assert!(tb.contains("rst_n = 1'b0;") && tb.contains("rst_n = 1'b1;"));
    }

    #[test]
    fn vhdl_entity_with_generics() {
        let code = "library ieee;\nentity ctr is\n  generic (WIDTH : integer := 12);\n  port (\n    clk, rst_in : in std_logic;\n    q : out std_logic_vector(WIDTH-1 downto 0) -- count\n  );\nend entity ctr;\narchitecture rtl of ctr is begin end architecture;\n";
        let ents = parse_vhdl_entities(code);
        assert_eq!(ents.len(), 1);
        let e = &ents[0];
        assert_eq!(e.name, "ctr");
        assert_eq!(e.generics[0].name, "WIDTH");
        assert_eq!(e.ports.len(), 3);
        assert_eq!(e.ports[2].width, Some(12));
        assert_eq!(e.ports[2].dir, "out");
        let tb = build_vhdl_tb(e, "tb_ctr");
        assert!(tb.contains("constant WIDTH : integer := 12;"));
        assert!(tb.contains("std_logic_vector(WIDTH-1 downto 0) := (others => '0')"));
        assert!(tb.contains("rst_in <= '1';"));
        assert!(tb.contains("generic map"));
    }

    #[test]
    fn eval_expressions() {
        let mut env = HashMap::new();
        env.insert("W".to_string(), 8);
        assert_eq!(eval_expr("W-1", &env), Some(7));
        assert_eq!(eval_expr("2*W + (W/2)", &env), Some(20));
        assert_eq!(eval_expr("$clog2(W*4)", &env), Some(5));
        assert_eq!(eval_expr("8'hFF", &env), Some(255));
        assert_eq!(eval_expr("2**4-1", &env), Some(15));
        assert_eq!(eval_expr("UNKNOWN-1", &env), None);
    }

    #[test]
    fn comment_toggle_preserves_line_endings() {
        let crlf = "a\r\n  b\r\nc";
        let t = toggle_comment_text(crlf, 1, 1, "// ");
        assert_eq!(t, "a\r\n  // b\r\nc");
        assert_eq!(toggle_comment_text(&t, 1, 1, "// "), crlf);
        // no trailing newline is added
        let lf = "x\ny";
        assert_eq!(toggle_comment_text(lf, 1, 1, "-- "), "x\n-- y");
        // multi-line keeps alignment at the minimum indent
        assert_eq!(toggle_comment_text("  a\n    b\n", 0, 1, "// "), "  // a\n  //   b\n");
    }

    #[test]
    fn duplicate_preserves_line_endings() {
        assert_eq!(duplicate_line_text("a\r\nb\r\n", 0), "a\r\na\r\nb\r\n");
        assert_eq!(duplicate_line_text("a\nb", 1), "a\nb\nb");
        assert_eq!(duplicate_line_text("a\r\nb", 1), "a\r\nb\r\nb");
    }

    #[test]
    fn crlf_round_trip() {
        let t = EditorTab::new("x.v", None, "a\r\nb\r\n", Lang::Verilog);
        assert!(t.crlf);
        assert_eq!(t.content, "a\nb\n");
        assert_eq!(t.disk_bytes(), b"a\r\nb\r\n");
    }

    #[test]
    fn unreadable_and_non_utf8_files_are_read_only() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_editor_test_{}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        let bad = dir.join("latin1.v");
        fs::write(&bad, b"// caf\xe9\nmodule m; endmodule\n").unwrap();
        let mut ed = CodeEditor::default();
        ed.open_file(&bad);
        let t = ed.active_tab().unwrap();
        assert!(t.read_only && !t.unreadable && t.notice.is_some());
        assert!(t.content.contains("module m"));
        ed.tabs[ed.active].dirty = true;
        ed.save_active();
        assert_eq!(fs::read(&bad).unwrap(), b"// caf\xe9\nmodule m; endmodule\n", "must not overwrite");

        let missing = dir.join("missing.v");
        ed.open_file(&missing);
        let t = ed.active_tab().unwrap();
        assert!(t.unreadable && t.read_only && t.content.is_empty());
        assert!(!ed.collect_custom_files().iter().any(|(n, _)| n == "missing.v"));
        assert!(ed.save_all().is_ok());
        assert!(!missing.exists());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn tab_badges_merge_duplicate_names_and_ignore_warnings() {
        let error = |path: &str, is_error| Diagnostic {
            file: path.to_string(), line: 1, col: 1, is_error, message: "test".into(),
        };
        let counts = tab_errors(&[
            error("src/Counter.SV", true),
            error("src/Counter.SV", true),
            error("other/counter.sv", true),
            error("other/counter.sv", false),
            error("src/ok.v", false),
        ]);
        assert_eq!(counts.len(), 1);
        assert_eq!(counts["counter.sv"], 3);
    }

    #[test]
    fn tab_switching_wraps_and_reveals_offscreen_files() {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        ctx.style_mut(|style| style.animation_time = 0.0);
        let mut ed = CodeEditor::default();
        ed.tabs = (0..30).map(|i| EditorTab::new(&format!("src_{i:02}.v"), None, "", Lang::Verilog)).collect();
        let draw = |ed: &mut CodeEditor, width: f32, cycle: Option<bool>| {
            let mut input = egui::RawInput {
                screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(width, 200.0))),
                ..Default::default()
            };
            if let Some(backwards) = cycle {
                input.modifiers = egui::Modifiers { ctrl: true, command: true, shift: backwards, ..Default::default() };
                for pressed in [true, false] {
                    input.events.push(egui::Event::Key {
                        key: egui::Key::Tab, physical_key: None, pressed, repeat: false, modifiers: input.modifiers,
                    });
                }
            }
            ctx.run(input, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| {
                    ed.handle_shortcuts(ui);
                    ed.tab_strip(ui);
                });
            })
        };
        let visible = |ed: &mut CodeEditor, width: f32, index: usize| {
            assert_eq!(ed.active, index);
            for _ in 0..5 { draw(ed, width, None); }
            let frame = draw(ed, width, None);
            let name = &ed.tabs[index].name;
            assert!(frame.shapes.iter().any(|s| matches!(&s.shape, Shape::Text(t)
                if t.galley.text() == name && s.clip_rect.contains_rect(t.visual_bounding_rect()))),
                "active tab {name} hidden at width {width}");
        };
        visible(&mut ed, 620.0, 0);
        draw(&mut ed, 620.0, Some(true));
        visible(&mut ed, 620.0, 29);
        visible(&mut ed, 270.0, 29);
        ed.tabs[2].name = "renamed_before_active_tab.v".into();
        ed.diagnostics.push(Diagnostic {
            file: "src_28.v".into(), line: 3, col: 1, is_error: true, message: "oops".into(),
        });
        visible(&mut ed, 270.0, 29);
        draw(&mut ed, 270.0, Some(false));
        visible(&mut ed, 270.0, 0);
        assert!(ed.tabs.iter().all(|tab| !tab.dirty));
    }

    #[test]
    fn open_tabs_menu_can_select_a_hidden_file() {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let mut ed = CodeEditor::default();
        ed.tabs = (0..12).map(|i| EditorTab::new(&format!("unit_{i}.v"), None, "", Lang::Verilog)).collect();
        let mut draw = |events| {
            let input = egui::RawInput {
                screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(420.0, 500.0))),
                events, ..Default::default()
            };
            ctx.run(input, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| ed.tab_strip(ui));
            })
        };
        let mut click = |label: &str| {
            draw(vec![]);
            let out = draw(vec![]);
            let pos = out.shapes.iter().find_map(|s| match &s.shape {
                Shape::Text(t) if t.galley.text() == label => Some(t.visual_bounding_rect().center()),
                _ => None,
            }).unwrap_or_else(|| panic!("missing {label}"));
            for pressed in [true, false] {
                draw(vec![egui::Event::PointerMoved(pos), egui::Event::PointerButton {
                    pos, button: egui::PointerButton::Primary, pressed, modifiers: egui::Modifiers::NONE,
                }]);
            }
        };
        click(icon::CARET_DOWN);
        click("unit_6.v");
        assert_eq!(ed.active, 6);
        assert_eq!(ed.tabs.len(), 12);
    }

    /// Steady egui layout and paint commands, excluding GPU presentation.
    #[test]
    #[ignore = "run in release mode with --nocapture for timings"]
    fn tab_strip_redraw_cost() {
        for (tabs, diagnostics) in [(8, 0), (8, 200), (48, 1000), (128, 3000)] {
            let ctx = egui::Context::default();
            theme::install_fonts(&ctx);
            theme::apply(&ctx, theme::ThemeMode::Dark, 1.0);
            let mut ed = CodeEditor::default();
            ed.tabs = (0..tabs).map(|i| {
                EditorTab::new(&format!("module_{i:04}.sv"), None, "", Lang::SystemVerilog)
            }).collect();
            ed.diagnostics = (0..diagnostics).map(|i| Diagnostic {
                file: format!("src/path/module_{:04}.sv", i % tabs),
                line: i, col: 1, is_error: i % 3 != 0, message: "test".to_string(),
            }).collect();
            let mut times = Vec::new();
            for frame in 0..41 {
                let start = std::time::Instant::now();
                let input = egui::RawInput {
                    screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(720.0, 440.0))),
                    ..Default::default()
                };
                let _ = ctx.run(input, |ctx| {
                    egui::CentralPanel::default().show(ctx, |ui| ed.tab_strip(ui));
                });
                if frame >= 10 { times.push(start.elapsed()); }
            }
            times.sort_unstable();
            println!("{tabs} tabs, {diagnostics} diagnostics, median {:?}", times[times.len() / 2]);
        }
    }

    #[test]
    fn closing_tabs_adjusts_active() {
        let mut ed = CodeEditor::default();
        ed.close_all();
        for n in ["a.v", "b.v", "c.v", "d.v"] {
            ed.tabs.push(EditorTab::new(n, None, "x", Lang::Verilog));
        }
        ed.active = 2; // c.v
        ed.close_tab_discard(0);
        assert_eq!(ed.tabs[ed.active].name, "c.v");
        ed.close_tab_discard(ed.active);
        assert_eq!(ed.tabs[ed.active].name, "d.v");
        ed.close_tab_discard(ed.active);
        assert_eq!(ed.tabs[ed.active].name, "b.v");
        // dirty tabs ask first
        ed.tabs[0].dirty = true;
        assert!(!ed.request_close_tab(0));
        assert_eq!(ed.tabs.len(), 1);
        assert!(ed.pending_close.is_some());
        // ids are unique
        let a = EditorTab::new("x", None, "", Lang::Plain).id;
        let b = EditorTab::new("x", None, "", Lang::Plain).id;
        assert_ne!(a, b);
    }

    #[test]
    fn dirty_queries_and_save_all() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_editor_save_{}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        let f = dir.join("a.v");
        fs::write(&f, "module a;\r\nendmodule\r\n").unwrap();
        let mut ed = CodeEditor::default();
        ed.close_all();
        ed.open_file(&f);
        assert!(!ed.any_dirty());
        ed.tabs[0].content.push_str("// x\n");
        ed.tabs[0].dirty = true;
        ed.new_tab("untitled.v", "", Lang::Verilog);
        assert_eq!(ed.dirty_names(), vec!["a.v".to_string(), "untitled.v".to_string()]);
        assert_eq!(ed.save_all(), Ok(1));
        assert_eq!(fs::read_to_string(&f).unwrap(), "module a;\r\nendmodule\r\n// x\r\n");
        assert_eq!(ed.dirty_names(), vec!["untitled.v".to_string()]);
        // reload
        fs::write(&f, "module b;\n").unwrap();
        assert!(ed.reload_file(&f));
        assert_eq!(ed.tabs[0].content, "module b;\n");
        ed.tabs[0].dirty = true;
        assert!(!ed.reload_file(&f));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn goto_opens_and_places_caret() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_editor_goto_{}", std::process::id()));
        let _ = fs::create_dir_all(dir.join("rtl"));
        let body: String = (1..=300).map(|i| format!("// line {i}\n")).collect();
        fs::write(dir.join("rtl").join("deep.v"), &body).unwrap();
        let mut ed = CodeEditor::default();
        ed.close_all();
        assert!(ed.goto("deep.v", 120, Some(&dir)));
        assert_eq!(ed.tabs.len(), 1);
        assert_eq!(ed.cursor_line_col(), Some((120, 1)));
        assert_eq!(ed.cursor_char_idx, line_starts_chars(&ed.tabs[0].content)[119]);
        assert!(ed.pending_jump.is_some());
        // focusing again doesn't open a second tab
        assert!(ed.goto(&dir.join("rtl").join("deep.v").display().to_string(), 5, None));
        assert_eq!(ed.tabs.len(), 1);
        assert!(!ed.goto("nope.v", 1, Some(&dir)));

        // Run frames: the caret is stored in the text edit state and the view scrolls.
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        theme::apply(&ctx, theme::ThemeMode::Dark, 1.0);
        ed.goto("deep.v", 250, None);
        for _ in 0..3 {
            run_frame(&ctx, &mut ed);
        }
        let id = egui::Id::new(("fpgaflow_editor_text", ed.tabs[0].id));
        let st = egui::TextEdit::load_state(&ctx, id).expect("state");
        let idx = st.cursor.char_range().unwrap().primary.index;
        assert_eq!(idx, line_starts_chars(&ed.tabs[0].content)[249]);
        assert!(ed.last_scroll_offset.y > 1000.0, "scrolled: {:?}", ed.last_scroll_offset);
        assert_eq!(ed.cursor_line, 250);
        let _ = fs::remove_dir_all(&dir);
    }

    fn run_frame(ctx: &egui::Context, ed: &mut CodeEditor) {
        let input = egui::RawInput {
            screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(1280.0, 800.0))),
            ..Default::default()
        };
        let _ = ctx.run(input, |ctx| {
            egui::CentralPanel::default().show(ctx, |ui| ed.ui(ui));
        });
    }

    #[test]
    fn editor_rebuilds_highlighting_for_a_new_font_atlas() {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let mut ed = CodeEditor::default();
        ed.new_tab("demo.v", "module demo(input wire a); endmodule", Lang::Verilog);
        for zoom in [1.0, 1.2, 1.0] {
            let previous = ed.hl.builds;
            ctx.set_zoom_factor(zoom);
            for _ in 0..3 {
                run_frame(&ctx, &mut ed);
            }
            assert!(ed.hl.builds > previous, "stale text at zoom {zoom}");
            let current = ctx.fonts(|f| Arc::downgrade(&f.texture_atlas()));
            assert!(ed.hl.atlas.ptr_eq(&current));
            let builds = ed.hl.builds;
            run_frame(&ctx, &mut ed);
            assert_eq!(ed.hl.builds, builds, "unexpected idle redraw at zoom {zoom}");
        }
    }

    #[test]
    fn wrapping_tracks_source_lines_offsets_and_jumps_without_editing_text() {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        theme::apply(&ctx, theme::ThemeMode::Dark, 1.0);
        let mut ed = CodeEditor::default();
        let needle = "long_token".repeat(42);
        let source = format!("// café {needle}\n\n").repeat(120);
        ed.new_tab("wrap.v", &source, Lang::Verilog);
        ed.tabs[ed.active].dirty = false;
        ed.wrap_lines = true;
        ed.show_find = true;
        ed.find_query = needle.clone();
        ed.diagnostics.push(Diagnostic {
            file: "wrap.v".into(), line: 201, col: 8, is_error: true, message: "test".into(),
        });
        ed.jump_to(ed.active, 201, Some((8, 8 + needle.len())), false, true);
        for _ in 0..5 {
            run_frame(&ctx, &mut ed);
        }
        assert_eq!(ed.find.matches.len(), 120);
        assert_eq!(ed.cursor_line, 201);
        let galley = ed.hl.galley.as_ref().unwrap();
        let starts = line_starts_chars(&source);
        let rows = &ed.hl.wrapped_rows;
        assert_eq!(rows.len(), galley.rows.len());
        assert!(rows.len() > starts.len() * 2);
        assert_eq!(rows.last(), Some(&(240, source.chars().count())));
        for &(line, offset) in rows {
            assert!(offset >= starts[line] && offset < starts.get(line + 1).copied().unwrap_or(usize::MAX));
        }
        let caret = galley.pos_from_ccursor(CCursor::new(starts[200] + 8 + needle.len()));
        assert!((0.0..700.0).contains(&(caret.top() - ed.last_scroll_offset.y)),
                "caret {caret:?}, scroll {:?}", ed.last_scroll_offset);
        assert_eq!(ed.last_scroll_offset.x, 0.0);
        let builds = ed.hl.builds;
        run_frame(&ctx, &mut ed);
        assert_eq!(builds, ed.hl.builds);
        let modifiers = egui::Modifiers::ALT;
        // Linux sends the letter as text after the key, and the file has the keyboard.
        let id = egui::Id::new(("fpgaflow_editor_text", ed.tabs[ed.active].id));
        ctx.memory_mut(|m| m.request_focus(id));
        run_frame(&ctx, &mut ed);
        let input = egui::RawInput {
            screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(1280.0, 800.0))),
            modifiers,
            events: vec![egui::Event::Key {
                key: egui::Key::Z, physical_key: None, pressed: true, repeat: false, modifiers,
            }, egui::Event::Text("z".into())],
            ..Default::default()
        };
        let _ = ctx.run(input, |ctx| {
            egui::CentralPanel::default().show(ctx, |ui| ed.ui(ui));
        });
        run_frame(&ctx, &mut ed);
        assert!(ctx.memory(|m| m.has_focus(id)));
        assert!(!ed.wrap_lines);
        assert!(ed.hl.wrapped_rows.is_empty());
        assert_eq!(ed.hl.galley.as_ref().unwrap().rows.len(), starts.len());
        assert_eq!(ed.tabs[ed.active].content, source);
        assert!(!ed.tabs[ed.active].dirty);
    }

    #[test]
    fn ui_smoke_both_themes_and_cached_highlighting() {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let mut ed = CodeEditor::default();
        let big: String = (0..10_000)
            .map(|i| format!("    assign w{i} = a[{i}] & \"str\\\u{e9}\" ; // caf\u{e9} {}\n", "x".repeat(i % 300)))
            .collect();
        ed.new_tab("big.v", &big, Lang::Verilog);
        ed.show_outline = true;
        ed.show_find = true;
        ed.find_query = "assign".into();
        ed.diagnostics.push(Diagnostic { file: "big.v".into(), line: 3, col: 1, is_error: true, message: "oops".into() });
        for mode in [theme::ThemeMode::Dark, theme::ThemeMode::Light] {
            theme::apply(&ctx, mode, 1.0);
            for _ in 0..3 {
                run_frame(&ctx, &mut ed);
            }
        }
        let builds = ed.hl.builds;
        for _ in 0..5 {
            run_frame(&ctx, &mut ed);
        }
        assert_eq!(ed.hl.builds, builds, "idle frames must reuse the cached galley");
        assert_eq!(ed.find.matches.len(), 10_000);
        theme::apply(&ctx, theme::ThemeMode::Dark, 1.0);
    }

    #[test]
    fn replace_button_changes_the_active_tab_only_and_undo_restores_it() {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let mut ed = CodeEditor::default();
        ed.close_all();
        ed.new_tab("long.v", "wire old; // old\n", Lang::Verilog);
        ed.new_tab("brief.v", "old\n", Lang::Verilog);
        ed.activate(0);
        ed.show_find = true;
        ed.show_replace = true;
        ed.find_query = "old".into();
        ed.replace_with = "new_name".into();
        let draw = |ed: &mut CodeEditor, events| {
            let input = egui::RawInput {
                screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(530.0, 460.0))),
                events, ..Default::default()
            };
            ctx.run(input, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| ed.ui(ui));
            })
        };
        let click = |ed: &mut CodeEditor, label: &str| {
            let frame = draw(ed, vec![]);
            let pos = frame.shapes.iter().find_map(|s| match &s.shape {
                Shape::Text(t) if t.galley.text() == label => Some(t.visual_bounding_rect().center()),
                _ => None,
            }).unwrap_or_else(|| panic!("missing {label}"));
            assert!(pos.x < 530.0);
            for pressed in [true, false] {
                draw(ed, vec![egui::Event::PointerMoved(pos), egui::Event::PointerButton {
                    pos, button: egui::PointerButton::Primary, pressed, modifiers: egui::Modifiers::NONE,
                }]);
            }
        };
        draw(&mut ed, vec![]);
        click(&mut ed, "brief.v");
        assert_eq!(ed.find.matches.len(), 1);
        click(&mut ed, "Replace all");
        assert_eq!(ed.tabs[0].content, "wire old; // old\n");
        assert_eq!(ed.tabs[1].content, "new_name\n");
        let command = |key| egui::Event::Key {
            key, physical_key: None, pressed: true, repeat: false, modifiers: egui::Modifiers::COMMAND,
        };
        draw(&mut ed, vec![command(egui::Key::Z)]);
        assert_eq!(ed.tabs[1].content, "old\n");
        draw(&mut ed, vec![command(egui::Key::Y)]);
        assert_eq!(ed.tabs[1].content, "new_name\n");
    }

    #[test]
    fn replace_all_reaches_the_end_and_is_undoable() {
        let ctx = egui::Context::default();
        let mut ed = CodeEditor::default();
        let text = "É foo FOO food\n".repeat(50_001);
        ed.new_tab("a.v", &text, Lang::Verilog);
        ed.refresh_doc();
        ed.find_query = "foo".into();
        ed.find_word = true;
        ed.replace_with = "résultat".into();
        ed.refresh_find();
        assert_eq!(ed.find.matches.len(), 100_002);
        ed.find_prev();
        assert_eq!(ed.sel.1, text.chars().count() - 6);
        ed.replace_all(&ctx);
        let tab = ed.active_tab().unwrap();
        assert_eq!(tab.content, "É résultat résultat food\n".repeat(50_001));
        assert!(ed.find.matches.is_empty());
        let id = egui::Id::new(("fpgaflow_editor_text", tab.id));
        let mut undo = egui::TextEdit::load_state(&ctx, id).unwrap().undoer();
        let now = (CCursorRange::default(), tab.content.clone());
        assert_eq!(undo.undo(&now).unwrap().1, text);
    }

    #[test]
    fn replacement_handles_shrinking_adjacent_and_identical_matches() {
        let ctx = egui::Context::default();
        let mut ed = CodeEditor::default();
        ed.new_tab("a.v", "abab ab abcd AB", Lang::Verilog);
        ed.tabs[ed.active].dirty = false;
        ed.tabs[ed.active].read_only = true;
        ed.find_query = "ab".into();
        ed.refresh_doc();
        ed.refresh_find();
        ed.replace_all(&ctx);
        assert!(!ed.tabs[ed.active].dirty);
        ed.tabs[ed.active].read_only = false;
        ed.replace_with = "ab".into();
        ed.find_case = true;
        ed.refresh_find();
        ed.replace_all(&ctx);
        assert!(!ed.tabs[ed.active].dirty);
        ed.replace_with.clear();
        ed.find_next(0);
        ed.replace_current(&ctx);
        assert_eq!(ed.sel, (0, 2));
        ed.replace_all(&ctx);
        assert_eq!(ed.tabs[ed.active].content, "  cd AB");
        assert!(ed.tabs[ed.active].dirty);
    }

    #[test]
    fn bulk_replace_cost() {
        let ctx = egui::Context::default();
        let mut ed = CodeEditor::default();
        let text = "assign data = data_in & en;\n".repeat(30000);
        ed.new_tab("bulk.v", &text, Lang::Verilog);
        ed.refresh_doc();
        ed.find_query = "data".into();
        ed.find_word = true;
        ed.replace_with = "bus_data".into();
        let start = std::time::Instant::now();
        ed.refresh_find();
        let lookup = start.elapsed();
        assert_eq!(ed.find.matches.len(), 30000);
        let start = std::time::Instant::now();
        ed.replace_all(&ctx);
        let replace = start.elapsed();
        assert_eq!(ed.active_tab().unwrap().content, "assign bus_data = data_in & en;\n".repeat(30000));
        println!("search {} ns, replace {} ns", lookup.as_nanos(), replace.as_nanos());
    }

    #[test]
    fn find_matches_positions() {
        let text = "Foo foo\nxfoo foo_bar FOO";
        let all = find_matches(text, "foo", false, false);
        assert_eq!(all.len(), 5);
        let words = find_matches(text, "foo", false, true);
        assert_eq!(words.len(), 3);
        let mut doc = DocCache::default();
        doc.rebuild(&EditorTab::new("a.v", None, text, Lang::Verilog));
        assert_eq!(doc.line_col(words[2].chars), (2, 14));
        let cased = find_matches(text, "foo", true, true);
        assert_eq!(cased.len(), 1);
        let uni = find_matches("é foo", "foo", true, false);
        assert_eq!(uni[0].chars, 2);
        assert_eq!(uni[0].byte, 3);
    }

    #[test]
    fn stale_completion_is_not_applied() {
        let mut ed = CodeEditor::default();
        ed.close_all();
        ed.new_tab("t.v", "alw\nkeep_me\n", Lang::Verilog);
        ed.cursor_char_idx = 3;
        ed.refresh_autocomplete(false);
        assert!(ed.ac_open);
        // caret moved without text change
        ed.cursor_char_idx = 11;
        ed.accept_completion(0);
        assert_eq!(ed.tabs[0].content, "alw\nkeep_me\n");
        // valid accept replaces only the prefix
        ed.cursor_char_idx = 3;
        ed.refresh_autocomplete(false);
        ed.accept_completion(0);
        assert!(ed.tabs[0].content.starts_with("always"));
        assert!(ed.tabs[0].content.ends_with("keep_me\n"));
    }

    #[test]
    fn another_completion_list_starts_at_its_first_entry() {
        let mut ed = CodeEditor::default();
        ed.close_all();
        ed.new_tab("t.v", "al\nas\n", Lang::Verilog);
        ed.cursor_char_idx = 2;
        ed.refresh_autocomplete(false);
        assert!(ed.ac_items.len() > 1, "{:?}", ed.ac_items);
        ed.ac_selected = 1;
        let chosen = ed.ac_items[1].label.clone();
        // The same word, asked for again: the entry stays marked.
        ed.refresh_autocomplete(true);
        assert_eq!(ed.ac_items[ed.ac_selected].label, chosen);
        // Another word, first with the list still open, then after it was closed.
        for open in [true, false] {
            ed.ac_selected = 1;
            ed.ac_open = open;
            ed.cursor_char_idx = if open { 5 } else { 2 };
            ed.refresh_autocomplete(false);
            assert!(ed.ac_open && ed.ac_items.len() > 1);
            assert_eq!(ed.ac_selected, 0);
            assert!(ed.ac_scroll_to_sel, "the list can still be scrolled to the old entry");
        }
    }

    #[test]
    fn typing_more_of_a_word_keeps_the_marked_completion() {
        let mut ed = CodeEditor::default();
        ed.close_all();
        ed.new_tab("t.v", "wire lane_a, lane_b, lane_c;\nlan", Lang::Verilog);
        ed.refresh_doc();
        ed.cursor_char_idx = ed.tabs[0].content.len();
        ed.refresh_autocomplete(false);
        let at = ed.ac_items.iter().position(|it| it.label == "lane_c").unwrap();
        ed.ac_selected = at;
        ed.tabs[0].content.push('e');
        ed.cursor_char_idx += 1;
        ed.refresh_autocomplete(false);
        assert_eq!(ed.ac_items[ed.ac_selected].label, "lane_c");
        // It is gone from the next list.
        ed.tabs[0].content.push_str("_b");
        ed.cursor_char_idx += 2;
        ed.refresh_autocomplete(false);
        assert!(!ed.ac_open || ed.ac_selected == 0);
    }

    #[test]
    fn hierarchical_symbol_candidates() {
        assert_eq!(symbol_candidates("u_core.u_alu.sum[3]"), vec!["sum", "u_alu", "u_core"]);
        assert_eq!(symbol_candidates("crc_reg[3]_SB_DFFR"), vec!["crc_reg"]);
        assert_eq!(symbol_candidates("\\top/u1/q_SB_DFF"), vec!["q_SB_DFF", "q", "u1", "top"]);
        assert!(symbol_candidates("$abc$123").is_empty());
        let mut ed = CodeEditor::default();
        ed.close_all();
        ed.new_tab("a.v", "module a(input x);\n  wire sum;\n  assign sum = x;\nendmodule\n", Lang::Verilog);
        assert!(ed.jump_to_symbol_definition("top.u_a.sum", &[]));
        assert_eq!(ed.cursor_line, 2);
        assert_eq!(ed.sel, (26, 29));
    }

    #[test]
    fn enter_in_go_to_line_moves_the_caret_and_keeps_the_text() {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let mut ed = CodeEditor::default();
        ed.new_tab("crc.v", CRC8_HEADER, Lang::Verilog);
        let draw = |ed: &mut CodeEditor, events| {
            let input = egui::RawInput {
                screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(900.0, 600.0))),
                events,
                ..Default::default()
            };
            let _ = ctx.run(input, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| ed.ui(ui));
            });
        };
        draw(&mut ed, vec![]);
        ed.show_goto = true;
        ed.goto_focus = true;
        draw(&mut ed, vec![]);
        draw(&mut ed, vec![egui::Event::Text("3".into())]);
        let enter = |pressed| egui::Event::Key {
            key: egui::Key::Enter, physical_key: None, pressed, repeat: false, modifiers: egui::Modifiers::NONE,
        };
        draw(&mut ed, vec![enter(true)]);
        draw(&mut ed, vec![enter(false)]);
        draw(&mut ed, vec![]);
        assert!(!ed.show_goto);
        assert_eq!(ed.tabs[ed.active].content, CRC8_HEADER);
        assert_eq!(ed.cursor_line, 3);
        // The editor has the focus, so the next Enter does add a line.
        draw(&mut ed, vec![enter(true)]);
        assert_eq!(ed.tabs[ed.active].content.len(), CRC8_HEADER.len() + 1);
    }

    #[test]
    fn clicking_a_port_selects_and_reveals_its_name_in_a_narrow_editor() {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let mut ed = CodeEditor::default();
        ed.new_tab("crc.v", CRC8_HEADER, Lang::Verilog);
        ed.show_outline = true;
        let mut draw = |events| {
            let input = egui::RawInput {
                screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(640.0, 460.0))),
                events,
                ..Default::default()
            };
            ctx.run(input, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| ed.ui(ui));
            })
        };
        draw(vec![]);
        let frame = draw(vec![]);
        let pos = frame.shapes.iter().find_map(|s| match &s.shape {
            Shape::Text(t) if t.galley.text() == "par" => Some(t.visual_bounding_rect().center()),
            _ => None,
        }).expect("port in Outline");
        for pressed in [true, false] {
            draw(vec![egui::Event::PointerMoved(pos), egui::Event::PointerButton {
                pos, button: egui::PointerButton::Primary, pressed, modifiers: egui::Modifiers::NONE,
            }]);
        }
        for _ in 0..3 { draw(vec![]); }
        assert_eq!(&CRC8_HEADER[ed.sel.0..ed.sel.1], "par");
        assert!(ed.last_scroll_offset.x > 0.0);
        assert_eq!(ed.doc.outline.as_ref().unwrap()[ed.doc.last_symbol.unwrap()].name, "par");
    }

    #[test]
    fn outline_selects_distinct_ports_on_the_same_line() {
        let text = "\u{2003}module m #(parameter W=4) (input [W-1:0] a, b, output logic a_ready);\n    input c, output d;\nendmodule";
        let symbols = extract_outline(text, Lang::SystemVerilog);
        let rows: Vec<_> = symbols.iter().map(|s| (s.kind, s.name.as_str())).collect();
        assert_eq!(rows, [("MOD","m"), ("IN","a"), ("IN","b"), ("OUT","a_ready"), ("IN","c"), ("OUT","d")]);
        let mut ed = CodeEditor::default();
        ed.new_tab("m.sv", text, Lang::SystemVerilog);
        ed.refresh_doc();
        assert!(ed.doc.outline.is_none());
        for (i, s) in symbols.iter().enumerate() {
            ed.jump_to(ed.active, s.line, Some(s.columns()), true, true);
            let (a, b) = ed.sel;
            assert_eq!(text.chars().skip(a).take(b - a).collect::<String>(), s.name);
            assert_eq!(current_symbol(&symbols, ed.cursor_line, ed.cursor_col - 1), Some(i));
        }
        assert_eq!(current_symbol(&symbols, 3, 0), None);
        // A same-length external edit moved a newline. The old line table must not be used.
        ed.tabs[ed.active].content = text.replacen(";\n    ", ";  \n  ", 1);
        ed.goto_line(2);
        assert_eq!(ed.cursor_char_idx, text.lines().next().unwrap().chars().count() + 3);
        let vhdl = extract_outline("  enable, clk : IN std_logic;\n  PROCESS(clk)", Lang::Vhdl);
        assert_eq!(vhdl.iter().map(|s| s.col).collect::<Vec<_>>(), [2, 10, 2]);
    }

    #[test]
    fn completion_blocks_follow_edits_and_token_boundaries() {
        let mut index = SymbolIndex::default();
        let mut text = "wire sample_a;\n".repeat(1800);
        text.push_str("sample_z");
        index.update(&text);
        assert!(index.blocks.len() >= 3);
        let first = index.blocks[0].text.as_ptr();
        let last = index.blocks.last().unwrap().text.as_ptr();
        // Split sample_a after its underscore, leaving sample_ as a valid name.
        let pos = index.blocks[0].text.len() + 12;
        text.insert_str(pos, " ß Sample_Middle ");
        index.update(&text);
        assert_eq!(index.blocks[0].text.as_ptr(), first);
        assert_eq!(index.blocks.last().unwrap().text.as_ptr(), last);
        let check = |index: &SymbolIndex, want: &[&str]| {
            let mut got = Vec::new();
            for block in &index.blocks {
                block.matches("sAmPLE", &mut got);
            }
            got.sort_unstable();
            got.dedup();
            assert_eq!(got, want);
        };
        check(&index, &["Sample_Middle", "sample_", "sample_a", "sample_z"]);
        text.push('z');
        index.update(&text);
        check(&index, &["Sample_Middle", "sample_", "sample_a", "sample_zz"]);
        index.update("sample_left\nsample_right");
        index.update("sample_leftsample_right");
        check(&index, &["sample_leftsample_right"]);
        index.update("");
        check(&index, &[]);
        let mut small = String::new();
        for _ in 0..100 {
            small.push_str("sample_x\n");
            index.update(&small);
        }
        assert_eq!(index.blocks.len(), 1);
    }

    #[test]
    fn completion_order_matches_open_tabs_after_an_edit_or_close() {
        let mut ed = CodeEditor::default();
        ed.close_all();
        ed.new_tab("a.v", "lane_B LANE_b lane_b lane_A lane_", Lang::Verilog);
        ed.new_tab("b.v", "lane_A lane_A2 lane_a lane_C", Lang::Verilog);
        let labels = |ed: &mut CodeEditor| ed.completions(Lang::Verilog, "lane_").into_iter().map(|s| s.label).collect::<Vec<_>>();
        assert_eq!(labels(&mut ed), ["LANE_b", "lane_A", "lane_A2", "lane_B", "lane_C", "lane_a", "lane_b"]);
        ed.tabs[1].content = "lane_D".into();
        assert_eq!(labels(&mut ed), ["LANE_b", "lane_A", "lane_B", "lane_D", "lane_b"]);
        ed.close_tab_discard(1);
        assert_eq!(labels(&mut ed), ["LANE_b", "lane_A", "lane_B", "lane_b"]);
        assert_eq!(ed.completions(Lang::Verilog, "ALWAYS")[0].kind, "SNIP");
        assert_eq!(ed.completions(Lang::Verilog, "$dis")[0].label, "$display");
        assert_eq!(word_before_char_idx("αβ lane_", 8), "lane_");
    }

    // Exercise the same refresh called after a keystroke, separate from egui layout.
    #[test]
    fn large_buffer_navigation_cost() {
        use std::time::Instant;
        let mut ed = CodeEditor::default();
        ed.close_all();
        for tab in 0..3 {
            let mut text = String::new();
            for i in 0..10_000 {
                text.push_str(&format!("wire lane_{tab}_{i:05};\n"));
            }
            ed.new_tab(&format!("block_{tab}.v"), &text, Lang::Verilog);
        }
        let mut lookup = Vec::new();
        let mut jump = Vec::new();
        let mut typing = Vec::new();
        ed.tabs[2].content.push_str("lane_1_099");
        ed.refresh_doc();
        for i in 0..23 {
            let start = Instant::now();
            ed.goto_line(9000 + i);
            std::hint::black_box(ed.cursor_char_idx);
            jump.push(start.elapsed().as_nanos());
            ed.cursor_char_idx = ed.tabs[2].content.len();
            let start = Instant::now();
            ed.refresh_autocomplete(false);
            lookup.push(start.elapsed().as_nanos());
            assert_eq!(ed.ac_items.len(), 24);
            assert_eq!(ed.ac_items[0].label, "lane_1_09900");
            let digit = (b'0' + (i % 10) as u8) as char;
            ed.tabs[2].content.push(digit);
            ed.cursor_char_idx += 1;
            let start = Instant::now();
            ed.refresh_autocomplete(false);
            typing.push(start.elapsed().as_nanos());
            assert_eq!(ed.ac_items.len(), 10);
            assert_eq!(ed.ac_items[9].label, format!("lane_1_099{digit}9"));
            ed.tabs[2].content.pop();
        }
        let median = |times: &mut Vec<u128>| {
            let samples = &mut times[2..];
            samples.sort_unstable();
            samples[samples.len() / 2]
        };
        println!("median ns for jump={} backspace={} type={}", median(&mut jump), median(&mut lookup), median(&mut typing));
    }

    #[test]
    fn outline_lists_one_line_header_ports() {
        let o = extract_outline(CRC8_HEADER, Lang::Verilog);
        assert_eq!(o[0].kind, "MOD");
        assert!(o.iter().any(|s| s.name == "din" && s.kind == "IN"));
        assert!(o.iter().any(|s| s.name == "par" && s.kind == "OUT"));
    }

    #[test]
    fn highlighter_preserves_text() {
        let src = "module m; // c\n  /* a\n b */ assign x = 8'hFF; \"q\\\u{e9}\"\n";
        let job = highlight_code(src, Lang::Verilog, SyntaxColors::current(), 13.0);
        assert_eq!(job.text, src);
        let covered: usize = job.sections.iter().map(|s| s.byte_range.len()).sum();
        assert_eq!(covered, src.len());
    }

    #[test]
    fn generate_testbench_saves_directly_into_project_dir_without_overwriting() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_tb_gen_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();

        let top_v = dir.join("counter.v");
        fs::write(&top_v, STARTER_VERILOG).unwrap();
        let top_vhd = dir.join("counter_vhdl.vhd");
        fs::write(&top_vhd, STARTER_VHDL).unwrap();

        let mut ed = CodeEditor::default();
        ed.close_all();
        ed.project_dir = Some(dir.clone());
        ed.open_file(&top_v);

        // First generation writes directly to project_dir/tb_counter.v and opens it clean.
        ed.generate_testbench_for_active();
        let tb1 = dir.join("tb_counter.v");
        assert!(tb1.is_file(), "tb_counter.v should be saved on disk");
        assert_eq!(ed.generated_tb.as_ref(), Some(&tb1));
        assert!(ed.take_saved_paths().contains(&tb1));
        let active = ed.active_tab().unwrap();
        assert_eq!(active.name, "tb_counter.v");
        assert_eq!(active.path.as_ref(), Some(&tb1));
        assert!(!active.dirty, "generated project testbench should be saved cleanly");
        assert!(active.content.contains("module tb_counter;"));

        // Mark tb_counter.v with custom text, switch back to counter.v, generate again:
        // must NOT overwrite tb_counter.v, instead writes tb_counter_2.v!
        fs::write(&tb1, "// user custom testbench\n").unwrap();
        ed.open_file(&top_v);
        ed.generate_testbench_for_active();
        let tb2 = dir.join("tb_counter_2.v");
        assert!(tb2.is_file(), "second generation should create tb_counter_2.v");
        assert_eq!(fs::read_to_string(&tb1).unwrap(), "// user custom testbench\n");
        let active2 = ed.active_tab().unwrap();
        assert_eq!(active2.name, "tb_counter_2.v");
        assert!(!active2.dirty);
        assert!(active2.content.contains("module tb_counter_2;"));
        assert!(active2.content.contains("$dumpvars(0, tb_counter_2);"));

        // VHDL testbench saves directly to tb_counter_vhdl.vhd.
        ed.open_file(&top_vhd);
        ed.generate_testbench_for_active();
        let tb_vhd = dir.join("tb_counter_vhdl.vhd");
        assert!(tb_vhd.is_file());
        assert!(fs::read_to_string(&tb_vhd).unwrap().contains("entity tb_counter_vhdl is"));

        // Without a project_dir, falls back to unsaved in-memory tab.
        let mut standalone = CodeEditor::default();
        standalone.project_dir = None;
        standalone.generate_testbench_for_active();
        assert!(standalone.active_tab().unwrap().path.is_none());
        assert!(standalone.active_tab().unwrap().dirty);

        // If tb_counter_3.v is a dangling symlink (when OS allows symlinks), create_new skips it cleanly.
        let tb3 = dir.join("tb_counter_3.v");
        let made_link = {
            #[cfg(unix)]
            {
                std::os::unix::fs::symlink(dir.join("missing_target.v"), &tb3).is_ok()
            }
            #[cfg(windows)]
            {
                std::os::windows::fs::symlink_file(dir.join("missing_target.v"), &tb3).is_ok()
            }
        };
        if made_link {
            ed.open_file(&top_v);
            ed.generate_testbench_for_active();
            let tb4 = dir.join("tb_counter_4.v");
            assert!(tb4.is_file(), "should skip dangling symlink tb_counter_3.v and create tb_counter_4.v");
            assert!(fs::read_to_string(&tb4).unwrap().contains("module tb_counter_4;"));
            assert!(!dir.join("missing_target.v").exists(), "dangling symlink target must never be created");
        }

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn write_project_file_preserves_bom_crlf_atomically_and_never_mutates_tab_on_failure() {
        let dir = std::env::temp_dir().join(format!("fpgaflow_atomic_save_{}", std::process::id()));
        let outside = std::env::temp_dir().join(format!("fpgaflow_atomic_out_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let _ = fs::remove_dir_all(&outside);
        fs::create_dir_all(&dir).unwrap();
        fs::create_dir_all(&outside).unwrap();

        let bom = b"\xEF\xBB\xBF";
        let initial = [bom.as_slice(), b"set_io clk 35\r\nset_io led 11\r\n"].concat();
        let pcf = dir.join("pins.pcf");
        fs::write(&pcf, &initial).unwrap();

        // 1. Clean open tab with BOM+CRLF: saving must NOT double-prepend BOM and must keep CRLF.
        let mut ed = CodeEditor::default();
        ed.close_all();
        ed.open_file(&pcf);
        assert!(ed.tabs[0].bom && ed.tabs[0].crlf && !ed.tabs[0].dirty);
        assert!(!ed.tabs[0].content.starts_with('\u{FEFF}'));
        ed.write_project_file(&dir, "pins.pcf", "set_io clk 35\nset_io led 37\n", None, None)
            .unwrap();
        let raw = fs::read(&pcf).unwrap();
        assert_eq!(raw, [bom.as_slice(), b"set_io clk 35\r\nset_io led 37\r\n"].concat());
        assert!(!raw[3..].starts_with(bom), "must never double-prepend UTF-8 BOM");
        assert!(!ed.tabs[0].dirty && ed.tabs[0].content == "set_io clk 35\nset_io led 37\n");

        // 2. Dirty open tab with BOM+CRLF: persists without double BOM and clears dirty.
        ed.tabs[0].content = "set_io clk 35\nset_io led 39\n".into();
        ed.tabs[0].dirty = true;
        ed.write_project_file(&dir, "pins.pcf", "\u{FEFF}set_io clk 35\nset_io led 40\n", None, None)
            .unwrap();
        let raw = fs::read(&pcf).unwrap();
        assert_eq!(raw, [bom.as_slice(), b"set_io clk 35\r\nset_io led 40\r\n"].concat());
        assert!(!ed.tabs[0].dirty && !ed.tabs[0].content.starts_with('\u{FEFF}'));

        // 3. Closed file on disk with BOM+CRLF: caller passes decoded (crlf, bom), preserves single BOM + CRLF.
        ed.close_all();
        let (decoded, crlf, had_bom) = read_text_file(&pcf).unwrap();
        assert!(crlf && had_bom && decoded.starts_with("set_io clk 35"));
        ed.write_project_file(&dir, "pins.pcf", "set_io clk 35\nset_io led 41\n", Some(crlf), Some(had_bom))
            .unwrap();
        let raw = fs::read(&pcf).unwrap();
        assert_eq!(raw, [bom.as_slice(), b"set_io clk 35\r\nset_io led 41\r\n"].concat());

        // 4. Forced write failure (destination is an existing directory): editor tab must stay UNMUTATED.
        let blocked = dir.join("blocked.pcf");
        fs::create_dir_all(&blocked).unwrap();
        ed.new_tab("blocked.pcf", "original unsaved text\n", Lang::Pcf);
        let rev_before = ed.revision;
        let err = ed.write_project_file(&dir, "blocked.pcf", "new text that fails\n", None, None);
        assert!(err.is_err(), "writing over a directory must fail");
        assert_eq!(ed.tabs[0].content, "original unsaved text\n", "tab content must not mutate on failed write");
        assert!(ed.tabs[0].dirty, "tab must remain dirty on failed write");
        assert!(ed.tabs[0].path.is_none(), "tab path must remain None on failed write");
        assert_eq!(ed.revision, rev_before);

        // 5. Path traversal and external/dangling symlinks are rejected.
        assert!(ed.write_project_file(&dir, "../escape.pcf", "bad\n", None, None).is_err());
        let ext_target = outside.join("secret.pcf");
        fs::write(&ext_target, "original external\n").unwrap();
        let ext_link = dir.join("ext_link.pcf");
        let dangling_link = dir.join("dangling_link.pcf");
        let made_links = {
            #[cfg(unix)]
            {
                std::os::unix::fs::symlink(&ext_target, &ext_link).is_ok()
                    && std::os::unix::fs::symlink(outside.join("nope.pcf"), &dangling_link).is_ok()
            }
            #[cfg(windows)]
            {
                std::os::windows::fs::symlink_file(&ext_target, &ext_link).is_ok()
                    && std::os::windows::fs::symlink_file(outside.join("nope.pcf"), &dangling_link).is_ok()
            }
        };
        if made_links {
            assert!(ed.write_project_file(&dir, "ext_link.pcf", "pwned\n", None, None).is_err());
            assert_eq!(fs::read_to_string(&ext_target).unwrap(), "original external\n");
            assert!(ed.write_project_file(&dir, "dangling_link.pcf", "pwned\n", None, None).is_err());
            assert!(!outside.join("nope.pcf").exists());
        }

        let _ = fs::remove_dir_all(&dir);
        let _ = fs::remove_dir_all(&outside);
    }
}
